#!/usr/bin/env python3
"""Поиск ликвидных заведений в Telegram. Только чтение.

Скрипт ничего не отправляет, не вступает в каналы и не добавляет контакты:
он ищет публичные каналы, как строка поиска в Telegram, и читает их последние посты.

    python finder.py login                    # один раз: вход в Telegram
    python finder.py run --cities default     # поиск, проверка, отчёт
    python finder.py report --top 100         # пересобрать таблицы без запросов в сеть
    python finder.py status                   # сколько уже найдено и проверено
"""
from __future__ import annotations

import argparse
import asyncio
import itertools
import json
import logging
import os
import random
import sys
from datetime import datetime, timezone
from pathlib import Path

from telethon import TelegramClient, errors, functions, types

import analyze
import config
import report

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
OUT = BASE / "out"
UTC = timezone.utc
log = logging.getLogger("leadfinder")


async def sleep(seconds: float) -> None:
    """Пауза. Вынесена отдельно, чтобы тесты не ждали по-настоящему."""
    await asyncio.sleep(seconds)


class FloodTooLong(Exception):
    """Telegram просит подождать слишком долго: сохраняем прогресс и останавливаемся."""

    def __init__(self, seconds: int):
        super().__init__(f"Telegram просит подождать {seconds} с")
        self.seconds = seconds


# ---------------------------------------------------------------- состояние

class State:
    """Всё найденное хранится в data/state.json: поиск можно прерывать и продолжать."""

    def __init__(self, path: Path):
        self.path = path
        self.queries_done: set[str] = set()
        self.candidates: dict[str, dict] = {}

    def load(self) -> "State":
        if self.path.exists():
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            self.queries_done = set(raw.get("queries_done", []))
            self.candidates = raw.get("candidates", {})
        return self

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({"queries_done": sorted(self.queries_done), "candidates": self.candidates},
                       ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(tmp, self.path)


# ---------------------------------------------------------------- обёртки над Telegram

async def tg_call(client, request, retries: int = 4):
    """Вызов API с ожиданием FloodWait (Telegram сам говорит, сколько подождать)."""
    for _ in range(retries):
        try:
            return await client(request)
        except errors.FloodWaitError as e:
            wait = int(e.seconds) + 2
            if wait > config.MAX_FLOOD_WAIT:
                raise FloodTooLong(wait) from e
            log.warning("Telegram просит подождать %s с, жду", wait)
            await sleep(wait)
    raise RuntimeError("слишком много FloodWait подряд")


async def read_messages(client, peer, limit: int) -> list:
    for _ in range(4):
        try:
            out = []
            async for m in client.iter_messages(peer, limit=limit):
                out.append(m)
            return out
        except errors.FloodWaitError as e:
            wait = int(e.seconds) + 2
            if wait > config.MAX_FLOOD_WAIT:
                raise FloodTooLong(wait) from e
            log.warning("Telegram просит подождать %s с, жду", wait)
            await sleep(wait)
    raise RuntimeError("слишком много FloodWait подряд")


def make_client(session: str = "leadfinder") -> TelegramClient:
    load_env()
    api_id, api_hash = os.environ.get("TG_API_ID"), os.environ.get("TG_API_HASH")
    if not api_id or not api_hash:
        sys.exit("Заполните TG_API_ID и TG_API_HASH в файле leadfinder/.env (см. README).")
    DATA.mkdir(parents=True, exist_ok=True)
    return TelegramClient(str(DATA / session), int(api_id), api_hash, flood_sleep_threshold=90)


def load_env() -> None:
    f = BASE / ".env"
    if not f.exists():
        return
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


# ---------------------------------------------------------------- кандидаты

def channel_username(ch) -> str | None:
    u = getattr(ch, "username", None)
    if u:
        return u
    for un in getattr(ch, "usernames", None) or []:
        if getattr(un, "active", False) and getattr(un, "username", None):
            return un.username
    return None


def add_channel(state: State, ch, query: str, niche: str, city: str | None) -> int:
    """Добавляет публичный канал в кандидаты. Возвращает 1, если канал новый."""
    if not getattr(ch, "broadcast", False):          # группы и чаты не берём: это не «витрина» заведения
        return 0
    if getattr(ch, "scam", False) or getattr(ch, "fake", False) or getattr(ch, "access_hash", None) is None:
        return 0
    username = channel_username(ch)
    title = getattr(ch, "title", "") or ""
    if not username or config.TITLE_BLACKLIST.search(title):
        return 0
    key = f"c{ch.id}"
    c = state.candidates.get(key)
    new = c is None
    if new:
        c = state.candidates[key] = {
            "key": key, "kind": "channel", "id": ch.id, "access_hash": ch.access_hash,
            "username": username, "title": title, "subs": getattr(ch, "participants_count", None),
            "found_via": [], "niches": [], "city_hint": city, "enriched": False,
        }
    if query not in c["found_via"]:
        c["found_via"].append(query)
    if niche not in c["niches"]:
        c["niches"].append(niche)
    return 1 if new else 0


def add_user(state: State, u, query: str, niche: str, city: str | None) -> int:
    """Личный аккаунт, похожий на заведение (по имени). Боты и удалённые пропускаем."""
    if getattr(u, "bot", False) or getattr(u, "deleted", False) or getattr(u, "is_self", False):
        return 0
    username = getattr(u, "username", None)
    if not username or getattr(u, "access_hash", None) is None:
        return 0
    name = " ".join(x for x in [getattr(u, "first_name", None), getattr(u, "last_name", None)] if x)
    words = config.NICHES.get(niche, {}).get("words", [])
    probe = f"{name} {username}".lower()
    if not any(w.lower() in probe for w in words):
        return 0
    key = f"u{u.id}"
    c = state.candidates.get(key)
    new = c is None
    if new:
        c = state.candidates[key] = {
            "key": key, "kind": "user", "id": u.id, "access_hash": u.access_hash,
            "username": username, "title": name, "first_name": getattr(u, "first_name", None),
            "last_name": getattr(u, "last_name", None), "found_via": [], "niches": [],
            "city_hint": city, "enriched": False,
        }
    if query not in c["found_via"]:
        c["found_via"].append(query)
    if niche not in c["niches"]:
        c["niches"].append(niche)
    return 1 if new else 0


# ---------------------------------------------------------------- поиск

def resolve_cities(arg: str) -> list[str]:
    if arg == "default":
        return list(config.DEFAULT_CITIES)
    if arg == "all":
        return list(config.CITIES)
    keys = [k.strip() for k in arg.split(",") if k.strip()]
    bad = [k for k in keys if k not in config.CITIES]
    if bad:
        sys.exit(f"Неизвестные города: {', '.join(bad)}. Доступны: {', '.join(config.CITIES)}")
    return keys


def resolve_niches(arg: str, extra_words: list[str]) -> list[str]:
    keys = [k.strip() for k in arg.split(",") if k.strip()]
    bad = [k for k in keys if k not in config.NICHES]
    if bad:
        sys.exit(f"Неизвестные ниши: {', '.join(bad)}. Доступны: {', '.join(config.NICHES)}")
    if extra_words:
        config.NICHES["custom"] = {"label": "Свои слова", "words": extra_words, "keywords": extra_words}
        keys.append("custom")
    return keys


def build_queries(city_keys: list[str], niche_keys: list[str],
                  max_queries: int | None = None) -> list[tuple[str, str, str]]:
    """(запрос, ниша, город). Города чередуются, чтобы при остановке были охвачены все."""
    per_city: list[list[tuple[str, str, str]]] = []
    for ck in city_keys:
        items = []
        for nk in niche_keys:
            for word in config.NICHES[nk]["words"]:
                for cq in config.CITIES[ck]["queries"]:
                    items.append((f"{word} {cq}", nk, ck))
        per_city.append(items)
    out: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    for group in itertools.zip_longest(*per_city):
        for item in group:
            if item and item[0] not in seen:
                seen.add(item[0])
                out.append(item)
    return out[:max_queries] if max_queries else out


async def discover(client, state: State, queries, with_accounts: bool = True) -> None:
    todo = [q for q in queries if q[0] not in state.queries_done]
    log.info("Поисковых запросов: %d, ещё не выполнено: %d", len(queries), len(todo))
    for i, (q, niche, city) in enumerate(todo, 1):
        res = await tg_call(client, functions.contacts.SearchRequest(q=q, limit=100))
        added_ch = sum(add_channel(state, ch, q, niche, city) for ch in getattr(res, "chats", None) or [])
        added_us = 0
        if with_accounts:
            added_us = sum(add_user(state, u, q, niche, city) for u in getattr(res, "users", None) or [])
        state.queries_done.add(q)
        if i % 10 == 0 or i == len(todo):
            state.save()
            chans = sum(1 for c in state.candidates.values() if c["kind"] == "channel")
            log.info("Запросов %d/%d, каналов-кандидатов %d (последний запрос «%s»: +%d, +%d аккаунтов)",
                     i, len(todo), chans, q, added_ch, added_us)
        await sleep(random.uniform(*config.SEARCH_DELAY))
    state.save()


# ---------------------------------------------------------------- чтение каналов

def msg_to_dict(m) -> dict | None:
    """Сообщение Telegram в лёгкий словарь для хранения. Служебные сообщения пропускаем."""
    text = getattr(m, "message", None) or ""
    if not text and not getattr(m, "media", None):
        return None
    urls = analyze.extract_urls(text)
    for ent in getattr(m, "entities", None) or []:
        u = getattr(ent, "url", None)
        if u:
            urls.append(u)
    markup = getattr(m, "reply_markup", None)
    for row in getattr(markup, "rows", None) or []:
        for b in getattr(row, "buttons", None) or []:
            u = getattr(b, "url", None)
            if u:
                urls.append(u)
    return {
        "id": m.id,
        "date": analyze.parse_dt(m.date).isoformat(),
        "text": text[:600],
        "views": getattr(m, "views", None),
        "fwd": bool(getattr(m, "fwd_from", None)),
        "urls": list(dict.fromkeys(urls)),
        "mentions": analyze.extract_mentions(text),
        "phones": analyze.extract_phones(text),
    }


async def enrich_channel(client, c: dict) -> None:
    full = await tg_call(client, functions.channels.GetFullChannelRequest(
        types.InputChannel(c["id"], c["access_hash"])))
    fc = full.full_chat
    c["about"] = getattr(fc, "about", "") or ""
    c["subs"] = getattr(fc, "participants_count", None) or c.get("subs")
    raw = await read_messages(client, types.InputPeerChannel(c["id"], c["access_hash"]),
                              config.MESSAGES_PER_CHANNEL)
    c["msgs"] = [d for d in (msg_to_dict(m) for m in raw if getattr(m, "date", None)) if d]
    c["enriched"] = True


async def enrich_user(client, c: dict) -> None:
    full = await tg_call(client, functions.users.GetFullUserRequest(
        types.InputUser(c["id"], c["access_hash"])))
    fu = full.full_user
    user = next((u for u in getattr(full, "users", []) if u.id == c["id"]), None)
    c["about"] = getattr(fu, "about", "") or ""
    status = getattr(user, "status", None)
    c["status"] = type(status).__name__ if status is not None else "UserStatusEmpty"
    was = getattr(status, "was_online", None)
    c["was_online"] = analyze.parse_dt(was).isoformat() if was else None
    c["biz_hours"] = bool(getattr(fu, "business_work_hours", None))
    loc = getattr(fu, "business_location", None)
    c["biz_address"] = (getattr(loc, "address", "") or "") if loc else ""
    c["enriched"] = True


async def enrich_pending(client, state: State, channel_limit: int, account_limit: int) -> None:
    pending = [c for c in state.candidates.values() if not c.get("enriched")]
    pending.sort(key=lambda c: (c["kind"] != "channel", -len(c.get("found_via", [])), c["key"]))
    channels = [c for c in pending if c["kind"] == "channel"][:channel_limit]
    accounts = [c for c in pending if c["kind"] == "user"][:account_limit]
    todo = channels + accounts
    log.info("Проверяю каналов: %d, аккаунтов: %d", len(channels), len(accounts))
    for i, c in enumerate(todo, 1):
        try:
            if c["kind"] == "channel":
                await enrich_channel(client, c)
            else:
                await enrich_user(client, c)
        except FloodTooLong:
            raise
        except Exception as e:                       # один сбойный канал не должен ронять весь запуск
            c["error"] = type(e).__name__
            c["enriched"] = True
            log.info("Пропускаю @%s: %s", c.get("username"), c["error"])
        if i % 25 == 0 or i == len(todo):
            state.save()
            log.info("Проверено %d/%d", i, len(todo))
        await sleep(random.uniform(*config.ENRICH_DELAY))
    state.save()


async def snowball(client, state: State, niches: list[str], limit: int) -> int:
    """Рекомендации Telegram «похожие каналы» у живых каналов: так находятся соседи по нише."""
    if not hasattr(functions.channels, "GetChannelRecommendationsRequest"):
        return 0
    now = datetime.now(UTC)
    seeds = []
    for c in state.candidates.values():
        if c["kind"] == "channel" and c.get("enriched") and not c.get("rec_done") and not c.get("error"):
            if analyze.analyze_channel(c, now, niches)["tier"] == "A":
                seeds.append(c)
    added = 0
    for c in seeds[:limit]:
        try:
            res = await tg_call(client, functions.channels.GetChannelRecommendationsRequest(
                channel=types.InputChannel(c["id"], c["access_hash"])))
            for ch in getattr(res, "chats", None) or []:
                added += add_channel(state, ch, f"rec:@{c['username']}", (c.get("niches") or ["food"])[0],
                                     c.get("city_hint"))
        except FloodTooLong:
            raise
        except Exception as e:
            log.info("Рекомендации для @%s недоступны: %s", c.get("username"), type(e).__name__)
        c["rec_done"] = True
        await sleep(random.uniform(*config.ENRICH_DELAY))
    state.save()
    log.info("Через «похожие каналы» найдено новых: %d", added)
    return added


# ---------------------------------------------------------------- команды

def setup_logging() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S")
    root = logging.getLogger("leadfinder")
    root.setLevel(logging.INFO)
    if not root.handlers:
        for h in (logging.StreamHandler(), logging.FileHandler(OUT / "run.log", encoding="utf-8")):
            h.setFormatter(fmt)
            root.addHandler(h)


async def cmd_login(_args) -> None:
    client = make_client()
    await client.start()            # телефон, код и пароль двухэтапной защиты спрашивает сам, в этом окне
    me = await client.get_me()
    name = " ".join(x for x in [me.first_name, me.last_name] if x) or "без имени"
    log.info("Вход выполнен: %s. Сессия сохранена в %s (не отправляйте эту папку никому).", name, DATA)
    await client.disconnect()


async def cmd_run(args) -> None:
    cities = resolve_cities(args.cities)
    extra = [w.strip() for w in (args.words or "").split(",") if w.strip()]
    niches = resolve_niches(args.niches, extra)
    state = State(DATA / "state.json").load()
    client = make_client()
    await client.connect()
    try:
        if not await client.is_user_authorized():
            sys.exit("Сначала выполните вход: python finder.py login")
        queries = build_queries(cities, niches, args.max_queries)
        await discover(client, state, queries, with_accounts=not args.no_accounts)
        await enrich_pending(client, state, args.max_channels, 0 if args.no_accounts else args.max_accounts)
        if not args.no_snowball:
            if await snowball(client, state, niches, args.snowball_limit):
                await enrich_pending(client, state, args.max_channels, 0)
    except FloodTooLong as e:
        log.warning("%s. Прогресс сохранён: запустите команду ещё раз позже.", e)
    finally:
        state.save()
        await client.disconnect()
    do_report(state, niches, cities, args)


def do_report(state: State, niches: list[str], cities: list[str], args) -> None:
    text = report.build(state.candidates, OUT, niches, top=args.top, cities=cities,
                        per_city_cap=getattr(args, "per_city", None))
    log.info("\n%s\nТаблицы лежат в %s", text, OUT)


async def cmd_report(args) -> None:
    state = State(DATA / "state.json").load()
    cities = resolve_cities(args.cities)
    niches = resolve_niches(args.niches, [w.strip() for w in (args.words or "").split(",") if w.strip()])
    do_report(state, niches, cities, args)


async def cmd_status(_args) -> None:
    state = State(DATA / "state.json").load()
    chans = [c for c in state.candidates.values() if c["kind"] == "channel"]
    users = [c for c in state.candidates.values() if c["kind"] == "user"]
    log.info("Запросов выполнено: %d", len(state.queries_done))
    log.info("Каналов найдено: %d, проверено: %d, с ошибкой: %d", len(chans),
             sum(1 for c in chans if c.get("enriched")), sum(1 for c in chans if c.get("error")))
    log.info("Аккаунтов найдено: %d, проверено: %d", len(users), sum(1 for c in users if c.get("enriched")))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Поиск ликвидных заведений в Telegram (только чтение)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("login", help="войти в Telegram (один раз)")
    sub.add_parser("status", help="сколько найдено и проверено")

    def common(sp):
        sp.add_argument("--cities", default="default",
                        help="default, all или список через запятую: " + ", ".join(config.CITIES))
        sp.add_argument("--niches", default=",".join(config.DEFAULT_NICHES),
                        help="список через запятую: " + ", ".join(config.NICHES))
        sp.add_argument("--words", default="", help="свои слова для поиска через запятую")
        sp.add_argument("--top", type=int, default=100, help="сколько лидов в итоговой таблице")
        sp.add_argument("--per-city", type=int, default=None, help="не больше N лидов из одного города")

    r = sub.add_parser("run", help="поиск, проверка и отчёт")
    common(r)
    r.add_argument("--max-queries", type=int, default=None, help="ограничить число поисковых запросов")
    r.add_argument("--max-channels", type=int, default=1500, help="сколько каналов проверить за запуск")
    r.add_argument("--max-accounts", type=int, default=150, help="сколько личных аккаунтов проверить")
    r.add_argument("--no-accounts", action="store_true", help="не искать личные аккаунты заведений")
    r.add_argument("--no-snowball", action="store_true", help="не искать «похожие каналы»")
    r.add_argument("--snowball-limit", type=int, default=150, help="у скольких живых каналов спрашивать похожие")
    rp = sub.add_parser("report", help="пересобрать таблицы из сохранённых данных")
    common(rp)
    return p


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    setup_logging()
    handler = {"login": cmd_login, "run": cmd_run, "report": cmd_report, "status": cmd_status}[args.cmd]
    try:
        asyncio.run(handler(args))
    except KeyboardInterrupt:
        log.info("Остановлено. Прогресс сохранён, запустите команду снова, чтобы продолжить.")


if __name__ == "__main__":
    main()
