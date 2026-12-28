#!/usr/bin/env python3
"""Раскладывает исключительно чаты рассылки по папкам «Лиды» и «Не лиды»."""
from __future__ import annotations

import argparse
import asyncio
import logging
import re
from datetime import datetime

from telethon import functions, types

import finder
import followup
import outreach
import outreach_rules as rules

log = logging.getLogger("leadfinder")
FOLDER_LIMIT = 100                     # без Premium в одной папке не больше 100 чатов
CONNECT_TIMEOUT = 60                   # после сна ноутбука подключение может не вернуться никогда
ACCOUNT_TIMEOUT = 4 * 3600             # дольше не бывает даже с напоминаниями (окно 12:00–15:30)


YES = re.compile(r"(?<!\w)(да|давайте|давай|покажите|покажи|скиньте|скинь|пришлите|отправьте|интересно|можно|"
                 r"хорошо|конечно|жду|ок|окей|ha|mayli|yuboring|tashlang)(?!\w)", re.I)
NO = re.compile(r"(?<!\w)(не надо|не нужно|не интересно|неинтересно|не интересует|нет|спасибо не|yo'?q|kerak emas)(?!\w)",
                re.I)


def agreed(messages: list[tuple[bool, str]]) -> bool:
    """messages: (наше ли, текст) от старых к новым. Согласие — положительный ответ после того,
    как мы предложили показать пример."""
    offered = False
    for ours, text in messages:
        if ours:
            offered = offered or "пример" in text.lower()
        elif offered:
            if NO.search(text):
                return False
            if YES.search(text):
                return True
    return False


def folder_for(messages: list[tuple[bool, str]], name: str, noticed: set[str]) -> str | None:
    if messages and not messages[-1][0] and NO.search(messages[-1][1]):
        return "Не лиды"
    if name.lower() in noticed or agreed(messages):
        return "Лиды"
    return "Не лиды"


async def bot_notices(client) -> set[str]:
    """Юзеры из уведомлений автоответчика «… согласился(ась) на бесплатный показ»."""
    out: set[str] = set()
    async for m in client.iter_messages(None, search="согласился", limit=300):
        text = m.message or ""
        if "бесплатный показ" in text:
            out.update(u.lower() for u in re.findall(r"@(\w{4,})", text))
    return out


def title_of(f) -> str:
    t = getattr(f, "title", "")
    return getattr(t, "text", t) or ""


async def apply_folders(client, wanted: dict[str, list], clients: list) -> None:
    res = await client(functions.messages.GetDialogFiltersRequest())
    filters = list(getattr(res, "filters", res))
    by_title = {title_of(f): f for f in filters if hasattr(f, "include_peers")}
    used_ids = {getattr(f, "id", 0) for f in filters}
    ids = {p.user_id for p in clients}
    full: dict[str, list] = {}
    for name, peers in wanted.items():
        for i in range(0, max(len(peers), 1), FOLDER_LIMIT):
            full[name if i == 0 else f"{name} {i // FOLDER_LIMIT + 1}"] = peers[i:i + FOLDER_LIMIT]
    for title in by_title:
        if re.fullmatch(r"(?:Лиды|Не лиды) [0-9]+",title):
            full.setdefault(title,[])
    for name, peers in full.items():
        old = by_title.get(name)
        keep = [p for p in (old.include_peers if old else []) if getattr(p, "user_id", None) not in ids]
        peers = (keep + peers)[:FOLDER_LIMIT]
        if not peers:                                   # пустую папку Telegram не принимает
            if old and not old.pinned_peers and not old.exclude_peers and old.include_peers and all(getattr(p,"user_id",None) in ids for p in old.include_peers):
                await client(functions.messages.UpdateDialogFilterRequest(id=old.id))
            continue
        if old:
            if old.include_peers==peers:
                continue
            old.include_peers = peers
            new = old
        else:
            free = next(i for i in range(2, 256) if i not in used_ids)
            used_ids.add(free)
            title = types.TextWithEntities(name, []) if hasattr(types, "TextWithEntities") else name
            new = types.DialogFilter(id=free, title=title, pinned_peers=[], include_peers=peers, exclude_peers=[])
        await client(functions.messages.UpdateDialogFilterRequest(id=new.id, filter=new))


async def organize(account: str, apply: bool) -> None:
    st = outreach.OutreachState(finder.DATA / "outreach.json").load()
    now = datetime.now(rules.TASHKENT)
    mine = [dict(r,id=ident) for ident,r in st.sent.items() if (r.get("account") or "leadfinder") == account
            and datetime.fromisoformat(r["at"]) <= now]
    if not mine:
        log.info("%s: клиентов пока нет", account)
        return
    client = finder.make_client(outreach.sender_session(account))
    await asyncio.wait_for(client.connect(), CONNECT_TIMEOUT)
    try:
        if not await client.is_user_authorized():
            log.warning("Вход %s не выполнен, пропускаю", account)
            return
        import managed_threads as threads
        import client_store as store
        import os
        if not os.getenv("LF_EPOCH") or not store.enabled():
            return
        owner=(await client.get_me()).id
        controls=await asyncio.to_thread(store.controls)
        dialogs={}
        async for d in client.iter_dialogs():
            e=d.entity
            if not isinstance(e,types.User) or e.bot or e.is_self or e.id==777000:
                continue
            dialogs[e.id]=d
            if e.username:
                dialogs[e.username.lower()]=d
            if e.phone:
                dialogs["+"+e.phone]=d
        wanted={"Лиды":[],"Не лиды":[]}
        clients=[]
        signals=[]
        seen=set()
        can_remind=True
        for index,r in enumerate(mine):
            if apply and index%15==0:
                import bot_check
                await bot_check.tick((outreach.sender_session(account),client))
            d=dialogs.get(r.get("peer_id") or str(r["recipient"]).lower().lstrip("@"))
            if not d or d.entity.id in seen:
                continue
            seen.add(d.entity.id)
            key=store.customer(owner,d.entity.id)
            ctl=controls.get(key,{})
            if ctl.get("manual") or ctl.get("closed"):
                continue
            try:
                rows=await threads.history(client,d.entity)
                if not threads.validate(rows,r,ctl):
                    if apply and ctl and rows and ctl.get("greeting")==rows[0].id:
                        await asyncio.to_thread(store.flag,key,"manual")
                    continue
                if apply and not ctl.get("greeting"):
                    await asyncio.to_thread(store.register,owner,d.entity.id,r,True,rows[0].id)
                if apply:
                    result=await threads.act(client,owner,d.entity,r,key,ctl,rows,now,can_remind)
                    if result=="deleted":
                        continue
                    if result=="sent":
                        can_remind=False
                peer=await client.get_input_entity(d.entity)
                clients.append(peer)
                folder=threads.classify(rows,ctl)
                wanted[folder].append(peer)
                incoming=[m for m in rows if not m.out]
                if incoming:
                    signals.append((key,"reply",incoming[0].date))
                    if folder=="Лиды":
                        signals.append((key,"interested",incoming[-1].date))
                    elif threads.NO.fullmatch((incoming[-1].message or "").strip(" .!,")):
                        signals.append((key,"refusal",incoming[-1].date))
            except (asyncio.TimeoutError,ValueError):
                continue
        if apply and clients:
            await asyncio.to_thread(store.folder_signals,signals)
            await apply_folders(client,wanted,clients)
        print("LF organized",account,len(wanted["Лиды"]),len(wanted["Не лиды"]),flush=True)
    finally:
        await client.disconnect()


async def run(args) -> None:
    import os
    checks = bool(os.getenv("LF_EPOCH") and args.apply and args.every)
    if checks:
        import bot_check,inspections
        print("LF customer check worker ready",flush=True)
    while True:
        if checks:
            import quota,client_store
            key=datetime.now(rules.TASHKENT)
            slot=f"{key.date()}-{key.hour//6}"
            if quota.marker("folders")==slot and not quota.marker("dirty"):
                await bot_check.tick()
                await inspections.tick()
                await asyncio.sleep(10)
                continue
            quota.marker("folders",slot)
            quota.marker("dirty","")
        from cloud_guard import guard
        guard()
        failures = []
        for account in finder.session_names(args.accounts):
            if checks:
                await bot_check.tick()
            try:
                await asyncio.wait_for(organize(account, args.apply), ACCOUNT_TIMEOUT)
            except Exception as e:                  # один аккаунт не должен останавливать остальные
                failures.append(account)
                log.warning("%s: не удалось разложить чаты (%s: %s)", account, type(e).__name__, e)
        import os
        if os.getenv("LF_EPOCH"):
            import cloud_store
            from datetime import timezone
            path = cloud_store.ROOT / "organizer_check.json"
            import json
            path.write_text(json.dumps({"at":datetime.now(timezone.utc).isoformat(),"failed":failures}),encoding="utf8")
            cloud_store.checkpoint(path)
        if not args.every:
            return
        if checks:
            until = asyncio.get_running_loop().time() + args.every * 60
            while asyncio.get_running_loop().time() < until:
                await bot_check.tick()
                await inspections.tick()
                await asyncio.sleep(10)
        else:
            await asyncio.sleep(args.every * 60)


def main() -> None:
    p = argparse.ArgumentParser(description="Архив и папки для чатов с клиентами")
    p.add_argument("--accounts", default="leadfinder")
    p.add_argument("--apply", action="store_true", help="действительно менять архив и папки")
    p.add_argument("--every", type=int, default=0, help="повторять каждые N минут")
    finder.setup_logging()
    try:
        asyncio.run(run(p.parse_args()))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
