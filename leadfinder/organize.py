#!/usr/bin/env python3
"""Наводит порядок в чатах с клиентами: архив и папки «Лиды» / «Не лиды».

    python organize.py --accounts leadfinder,acc2            # только показать
    python organize.py --accounts leadfinder,acc2 --apply    # разложить
    python organize.py --accounts leadfinder --apply --every 15   # повторять каждые 15 минут

Трогает только тех, кому уже ушло приветствие из data/outreach.json. Сообщений не пишет.
Согласился на показ: в «Лиды». Не ответил: в «Не лиды». Ответил, но не согласился: только в архиве.
"""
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
PERSONAL = {"личные", "личное", "personal"}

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
    if name.lower() in noticed or agreed(messages):
        return "Лиды"
    if not any(not ours for ours, _ in messages):
        return "Не лиды"
    return None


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
    for name, peers in full.items():
        old = by_title.get(name)
        keep = [p for p in (old.include_peers if old else []) if getattr(p, "user_id", None) not in ids]
        peers = (keep + peers)[:FOLDER_LIMIT]
        if not peers:                                   # пустую папку Telegram не принимает
            if old:
                await client(functions.messages.UpdateDialogFilterRequest(id=old.id))
            continue
        if old:
            old.include_peers = peers
            new = old
        else:
            free = next(i for i in range(2, 256) if i not in used_ids)
            used_ids.add(free)
            title = types.TextWithEntities(name, []) if hasattr(types, "TextWithEntities") else name
            new = types.DialogFilter(id=free, title=title, pinned_peers=[], include_peers=peers, exclude_peers=[])
        await client(functions.messages.UpdateDialogFilterRequest(id=new.id, filter=new))
    for title, f in by_title.items():                   # папка «Личные»: клиентам там не место
        if title.lower() in PERSONAL:
            f.exclude_archived = True
            f.include_peers = [p for p in f.include_peers if getattr(p, "user_id", None) not in ids]
            f.pinned_peers = [p for p in f.pinned_peers if getattr(p, "user_id", None) not in ids]
            await client(functions.messages.UpdateDialogFilterRequest(id=f.id, filter=f))


async def organize(account: str, apply: bool) -> None:
    st = outreach.OutreachState(finder.DATA / "outreach.json").load()
    now = datetime.now(rules.TASHKENT)
    mine = [r for r in st.sent.values() if (r.get("account") or "leadfinder") == account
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
        noticed = await bot_notices(client)
        dialogs = {}
        people = []
        async for d in client.iter_dialogs():
            e = d.entity
            if isinstance(e, types.User):
                if not e.bot and not e.is_self and e.id != 777000:
                    people.append(d)
                if e.username:
                    dialogs[e.username.lower()] = d
                if e.phone:
                    dialogs["+" + e.phone] = d
        wanted: dict[str, list] = {"Лиды": [], "Не лиды": []}
        clients = []
        for r in mine:
            d = dialogs.get(str(r["recipient"]).lower().lstrip("@"))
            if d is None:
                continue
            history = await client.get_messages(d.entity, limit=30)
            messages = [(bool(m.out), m.message or "") for m in reversed(history)]
            peer = await client.get_input_entity(d.entity)
            clients.append(peer)
            folder = folder_for(messages, d.entity.username or "", noticed)
            if folder:
                wanted[folder].append(peer)
            if apply and d.folder_id != 1:
                await client.edit_folder(peer, 1)
                await asyncio.sleep(0.5)
        # заведения из рассылки 10–11.12, которых нет в outreach.json: только в архив, папки не трогаем
        extra = finder.DATA / "archive_also.txt"
        if apply and account == "leadfinder" and extra.exists():
            old = {int(x) for x in extra.read_text(encoding="utf-8").split()}
            async for d in client.iter_dialogs():
                if d.entity.id in old and d.folder_id != 1:
                    await client.edit_folder(await client.get_input_entity(d.entity), 1)
                    await asyncio.sleep(0.5)
        log.info("%s: клиентов %d, в «Лиды» %d, в «Не лиды» %d%s", account, len(clients),
                 len(wanted["Лиды"]), len(wanted["Не лиды"]), "" if apply else " (только показ)")
        if apply and clients:
            await apply_folders(client, wanted, clients)
        if account == "leadfinder":                  # напоминания пишет только основной аккаунт
            try:
                records = {str(r["recipient"]).lower().lstrip("@"): r for r in st.sent.values()
                           if (r.get("account") or "leadfinder") == account}
                extra = finder.DATA / "archive_also.txt"
                ids = {int(x) for x in extra.read_text(encoding="utf-8").split()} if extra.exists() else set()
                await followup.process(client, people, records, ids, finder.DATA, apply)
            except Exception as e:
                log.warning("%s: напоминания не поставлены (%s: %s)", account, type(e).__name__, e)
    finally:
        await client.disconnect()


async def run(args) -> None:
    while True:
        from cloud_guard import guard
        guard()
        failures = []
        for account in finder.session_names(args.accounts):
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
