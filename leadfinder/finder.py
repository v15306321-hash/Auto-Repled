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
import math
import os
import random
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from telethon import TelegramClient, errors, functions, types

import outreach_rules
import alerts
import analyze
import fsutil
import config
import report

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
OUT = BASE / "out"
UTC = timezone.utc
log = logging.getLogger("leadfinder")


async def sleep(seconds: float) -> None:
    """Пауза. Вынесена отдельно, чтобы тесты не ждали по-настоящему."""
    while seconds > 30:                          # долгую паузу делим: сторож должен видеть, что мы живы
        alerts.beat()
        await asyncio.sleep(30)
        seconds -= 30
    alerts.beat()
    await asyncio.sleep(seconds)


# сбои связи и самого Telegram: канал тут ни при чём, прочитаем в следующий раз
TRANSIENT = (errors.ServerError, errors.TimedOutError, ConnectionError, OSError, asyncio.TimeoutError)
# беды аккаунта: продолжать им бессмысленно
ACCOUNT_BROKEN = (errors.UnauthorizedError, errors.AuthKeyError, errors.FloodError)
MAX_TRANSIENT_IN_A_ROW = 10
READ_TIMEOUT = 180


class SearchBudget(Exception):
    """Only finish the current account, never bypass a hard pause."""


def budget_check(state):
    if getattr(state,"limits",None):
        import quota
        if quota.search_full(state.limits):
            raise SearchBudget()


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
            if os.getenv("LF_EPOCH"):
                import cloud_state
                return cloud_state.load(self)
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            self.daily = raw.get("daily")
            self.queries_done = set(raw.get("queries_done", []))
            self.candidates = raw.get("candidates", {})
        return self

    def save(self, force=False) -> None:
        if os.getenv("LF_EPOCH"):
            import cloud_state, cloud_store, time
            if not force and time.monotonic() - getattr(self, "_saved", -1000) < 900:
                return
            import working_state
            if not getattr(self,"layer",None) or getattr(self,"read_only_reserve",False):
                raise RuntimeError("No writable search layer")
            working_state.publish(self,cloud_store,cloud_state.write)
            self._saved = time.monotonic()
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({"queries_done": sorted(self.queries_done), "candidates": self.candidates, "daily": getattr(self, "daily", None)},
                       ensure_ascii=False),
            encoding="utf-8",
        )
        fsutil.replace_retrying(tmp, self.path)       # файл может держать антивирус или другой скрипт


# ---------------------------------------------------------------- обёртки над Telegram

async def tg_call(client, request, retries: int = 4):
    """Вызов API с ожиданием FloodWait (Telegram сам говорит, сколько подождать)."""
    for _ in range(retries):
        try:
            # после обрыва сети запрос может не вернуться никогда: выходим с ошибкой, поиск перезапустят
            result = await asyncio.wait_for(client(request), 120)
            alerts.beat()
            return result
        except errors.FloodWaitError as e:
            wait = int(e.seconds) + 2
            if wait > config.MAX_FLOOD_WAIT:
                raise FloodTooLong(wait) from e
            log.warning("Telegram просит подождать %s с, жду", wait)
            await sleep(wait)
    raise RuntimeError("слишком много FloodWait подряд")


async def read_messages(client, peer, limit: int) -> list:
    async def collect() -> list:
        out = []
        async for m in client.iter_messages(peer, limit=limit):
            alerts.beat()
            out.append(m)
        return out

    for _ in range(4):
        try:
            # после обрыва сети чтение может не закончиться никогда
            return await asyncio.wait_for(collect(), READ_TIMEOUT)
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
    opts={}
    if os.getenv("LF_RUNTIME"):
        from telethon.network.connection import ConnectionTcpFull
        import quota
        class Metered(ConnectionTcpFull):
            async def send(self,data):
                await super().send(data)
                quota.record("telegram",len(data)+12,buffered=True)
        opts["connection"]=Metered
    return TelegramClient(str(DATA / session), int(api_id), api_hash, flood_sleep_threshold=90,**opts)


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
    group = not getattr(ch, "broadcast", False)
    if group and (not getattr(ch, "megagroup", False) or getattr(ch, "forum", False)
                  or re.search(r"\b(чат|chat|барахолка|объявления)\b", ch.title or "", re.I)):
        return 0
    if getattr(ch, "scam", False) or getattr(ch, "fake", False) or getattr(ch, "access_hash", None) is None:
        return 0
    username = channel_username(ch)
    title = getattr(ch, "title", "") or ""
    if not username or config.blacklisted(title, niche):
        return 0
    key = f"c{ch.id}"
    c = state.candidates.get(key)
    new = c is None
    if new:
        c = state.candidates[key] = {
            "key": key, "kind": "channel", "group": group, "id": ch.id, "access_hash": ch.access_hash,
            "username": username, "title": title, "subs": getattr(ch, "participants_count", None),
            "found_day": os.getenv("LF_SEARCH_DAY"), "found_via": [], "niches": [], "city_hint": city, "enriched": False,
        }
        if hasattr(state, "spool"):
            # New channels must use the same disk-backed message storage as restored ones.
            from cloud_state import Candidate
            c = state.candidates[key] = Candidate(c, state.spool)
    if c.get("archive") and not c.get("msgs") and not c.get("error"):
        # Rediscovery schedules a fresh read on the owning account, never a blind greeting.
        c["enriched"]=False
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
            "last_name": getattr(u, "last_name", None), "found_day": os.getenv("LF_SEARCH_DAY"), "found_via": [], "niches": [],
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
    """(запрос, ниша, город). Страны по очереди (Узбекистан первым), внутри страны города чередуются,
    чтобы при остановке были охвачены все города страны."""
    order = {c: i for i, c in enumerate(config.COUNTRY_ORDER)}
    countries = sorted({config.country_of(ck) for ck in city_keys}, key=lambda c: order.get(c, len(order)))
    out: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    for country in countries:
        per_city: list[list[tuple[str, str, str]]] = []
        for ck in city_keys:
            if config.country_of(ck) != country:
                continue
            items = []
            for nk in niche_keys:
                for word in config.NICHES[nk]["words"]:
                    for cq in config.CITIES[ck]["queries"]:
                        items.append((f"{word} {cq}", nk, ck))
            per_city.append(items)
        for group in itertools.zip_longest(*per_city):
            for item in group:
                if item and item[0] not in seen:
                    seen.add(item[0])
                    out.append(item)
    return out[:max_queries] if max_queries else out


def todo_for_run(queries: list[tuple[str, str, str]], done: set[str], limit: int) -> list[tuple[str, str, str]]:
    """Невыполненные запросы на этот запуск, по порядку стран: следующая страна начинается только тогда,
    когда по предыдущей (сначала Узбекистан) все запросы выполнены."""
    todo = [q for q in queries if q[0] not in done]
    return todo[:limit] if limit else todo


def search_progress(event: str, completed: int, planned: int) -> None:
    """Report only fixed event labels and counts to the cloud supervisor."""
    fd = os.getenv("LF_PROGRESS_FD")
    if not fd or not os.getenv("LF_EPOCH") or event not in {"started", "response", "saved", "budget", "wait", "error", "complete"}:
        return
    try:
        os.write(int(fd), f"LF autopilot search {event} {completed}/{planned}\n".encode("ascii"))
    except (ValueError, OSError, OverflowError):
        pass


async def discover(client, state: State, queries, with_accounts: bool = True) -> None:
    progress = getattr(state, "progress", None)
    todo = queries if progress is not None else [q for q in queries if q[0] not in state.queries_done]
    log.info("Поисковых запросов: %d, ещё не выполнено: %d", len(queries), len(todo))
    live = progress is not None and os.getenv("LF_EPOCH")
    choice = None
    if live:
        import priority
    for i, (q, niche, city) in enumerate(todo, 1):
        budget_check(state)
        topic_id = None
        if live:
            if (i-1) % 5 == 0 or i == len(todo):
                choice = priority.poll(state.daily)
            (q,niche,city),topic_id = priority.pick(state.daily,progress,choice)
        res = await tg_call(client, functions.contacts.SearchRequest(q=q, limit=100))
        added_ch = sum(add_channel(state, ch, q, niche, city) for ch in getattr(res, "chats", None) or [])
        added_us = 0
        if with_accounts:
            added_us = sum(add_user(state, u, q, niche, city) for u in getattr(res, "users", None) or [])
        state.queries_done.add(q)
        if progress is not None:
            progress["done"] += 1
            if live and (i in (1, 10) or i % 100 == 0):
                search_progress("response", progress["done"], len(progress["tasks"]))
            progress["channels"] += added_ch
            progress["users"] += added_us
            if topic_id:
                counts = state.daily.setdefault("topics",{})
                counts[topic_id] = counts.get(topic_id,0)+1
                if counts[topic_id] == choice["limit"]:
                    state.save(force=True)
                    priority.poll(state.daily)
                    choice = None
        if live and i == 1:
            # Record the owner before the first durable per-account save.
            owner=next((k for k,v in state.daily["rows"].items() if v is progress),None)
            if owner:
                for c in state.candidates.values():
                    if c.get("found_day")==state.daily["day"]:
                        c.setdefault("account",owner)
            state.save(force=True)
            search_progress("saved", progress["done"], len(progress["tasks"]))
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
        "text": text[:600], "ru": outreach_rules.writes_russian([text]),
        "ru_version": outreach_rules.RU_EVIDENCE_VERSION,
        "views": getattr(m, "views", None),
        "fwd": bool(getattr(m, "fwd_from", None)),
        "urls": list(dict.fromkeys(urls)),
        "mentions": analyze.extract_mentions(text),
        "phones": analyze.extract_phones(text),
    }


_logo_budget = 8


async def logo_hint(client, c):
    global _logo_budget
    if (_logo_budget <= 0 or not os.getenv("LF_SEARCH_DAY") or not c.get("username")
            or not c.get("msgs")
            or (c.get("avatar_ru") and c.get("avatar_ru_version") == outreach_rules.RU_EVIDENCE_VERSION)
            or any(m.get("ru_version") == outreach_rules.RU_EVIDENCE_VERSION and m.get("ru") and not m.get("fwd") for m in c.get("msgs", []))
            or outreach_rules.writes_russian([c.get("title"), c.get("about")])
            or not (analyze.extract_mentions(c["about"]) or analyze.extract_phones(c["about"]))):
        return
    try:
        import avatar_text
        if not await asyncio.to_thread(avatar_text.model):
            return
        _logo_budget -= 1
        peer = types.InputPeerChannel(c["id"], c["access_hash"])
        data = await client.download_profile_photo(peer, file=bytes, download_big=False)
        if data:
            c["avatar_ru"] = await asyncio.to_thread(avatar_text.russian, data)
            c["avatar_ru_version"] = outreach_rules.RU_EVIDENCE_VERSION
    except errors.FloodWaitError as e:
        raise FloodTooLong(int(e.seconds)) from e
    except ACCOUNT_BROKEN + (errors.PeerFloodError,):
        raise
    except Exception as exc:
        log.info("OCR недоступен (%s)", type(exc).__name__)


async def enrich_channel(client, c: dict) -> None:
    full = await tg_call(client, functions.channels.GetFullChannelRequest(
        types.InputChannel(c["id"], c["access_hash"])))
    fc = full.full_chat
    c["about"] = getattr(fc, "about", "") or ""
    c["subs"] = getattr(fc, "participants_count", None) or c.get("subs")
    raw = await read_messages(client, types.InputPeerChannel(c["id"], c["access_hash"]),
                              config.MESSAGES_PER_CHANNEL)
    if c.get("group"):
        # Use only messages published as the group itself, never member messages.
        raw = [m for m in raw if getattr(getattr(m, "from_id", None), "channel_id", None) == c["id"]
               and not getattr(m, "fwd_from", None)]
    c["msgs"] = [d for d in (msg_to_dict(m) for m in raw if getattr(m, "date", None)) if d]
    if c.get("archive"):
        c["previous_archive"]=c.pop("archive")
    await logo_hint(client, c)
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


def mark_owner(state: State, known: set[str], account: str) -> None:
    """Запоминает, каким аккаунтом найден кандидат: access_hash годится только для него."""
    for key, c in state.candidates.items():
        if key not in known:
            c.setdefault("account", account)


async def enrich_pending(client, state: State, channel_limit: int, account_limit: int,
                         account: str | None = None) -> None:
    pending = [c for c in state.candidates.values()
               if not c.get("enriched") and c.get("account") in (None, account)]
    pending.sort(key=lambda c: (c["kind"] != "channel", -len(c.get("found_via", [])), c["key"]))
    channels = [c for c in pending if c["kind"] == "channel"][:channel_limit]
    accounts = [c for c in pending if c["kind"] == "user"][:account_limit]
    todo = channels + accounts
    log.info("Проверяю каналов: %d, аккаунтов: %d", len(channels), len(accounts))
    failures = 0
    for i, c in enumerate(todo, 1):
        budget_check(state)
        if getattr(state,"layer",None):
            import working_state
            if state.spool.seek(0,2)>=working_state.POST_LIMIT:
                break  # Carry incomplete enrichment to the next window.
        try:
            if c["kind"] == "channel":
                await enrich_channel(client, c)
            else:
                await enrich_user(client, c)
            failures = 0
        except FloodTooLong:
            raise
        except ACCOUNT_BROKEN:                       # иначе все каналы навсегда получили бы пометку об ошибке
            state.save()
            raise
        except TRANSIENT as e:
            failures += 1
            log.info("Не прочитал @%s (%s), вернусь к нему позже", c.get("username"), type(e).__name__)
            if failures >= MAX_TRANSIENT_IN_A_ROW:
                state.save()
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


def excluded_niche(c: dict) -> bool:
    """Канал из убранной ниши (салоны красоты и всё подобное)."""
    return bool(set(c.get("niches") or []) & set(config.EXCLUDED_NICHES)
                or config.BEAUTY.search(f"{c.get('title') or ''}\n{c.get('about') or ''}"))


async def snowball(client, state: State, niches: list[str], limit: int, account: str | None = None) -> int:
    """Рекомендации Telegram «похожие каналы» у живых каналов: так находятся соседи по нише."""
    if not hasattr(functions.channels, "GetChannelRecommendationsRequest"):
        return 0
    now = datetime.now(UTC)
    seeds = []
    for c in state.candidates.values():
        if c["kind"] == "channel" and c.get("enriched") and not c.get("rec_done") and not c.get("error") and c.get("account") in (None, account):
            if excluded_niche(c):
                continue                                  # от салонов красоты «похожие» тянут такие же салоны
            if analyze.analyze_channel(c, now, niches)["tier"] == "A":
                seeds.append(c)
    added = 0
    for c in seeds[:limit]:
        budget_check(state)
        try:
            res = await tg_call(client, functions.channels.GetChannelRecommendationsRequest(
                channel=types.InputChannel(c["id"], c["access_hash"])))
            for ch in getattr(res, "chats", None) or []:
                added += add_channel(state, ch, f"rec:@{c['username']}", (c.get("niches") or ["food"])[0],
                                     c.get("city_hint"))
        except FloodTooLong:
            raise
        except ACCOUNT_BROKEN:
            state.save()
            raise
        except TRANSIENT as e:
            log.info("Рекомендации для @%s не получил (%s), спрошу позже", c.get("username"), type(e).__name__)
            continue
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


def session_names(arg: str | None) -> list[str]:
    """Имена входов (аккаунтов) через запятую. Каждое имя — отдельный файл data/<имя>.session."""
    names = [n.strip() for n in (arg or "leadfinder").split(",") if n.strip()]
    bad = [n for n in names if not re.fullmatch(r"[A-Za-z0-9_-]+", n) or n in ("outreach", "watchdog")]
    if bad or not names:
        sys.exit("Имя входа: латиница, цифры, _ и -; имя outreach занято под рассылку. Неверно: " + ", ".join(bad or ["пусто"]))
    return list(dict.fromkeys(names))


def ask_password_visibly() -> str:
    """Пароль двухэтапной защиты с видимыми символами: скрытый ввод в консоли не у всех принимает вставку.
    Пустой Enter не пропускаем: Telethon принял бы его за просьбу прислать новый код."""
    while True:
        value = input("Password (visible on screen, press Enter after it): ").strip()
        if value:
            return value


async def cmd_login(args) -> None:
    client = make_client(session_names(getattr(args, "session", None))[0])
    # Код и пароль двухэтапной защиты спрашивает сам, в этом окне; номер можно передать через --phone.
    extra = {}
    if getattr(args, "phone", None):
        extra["phone"] = args.phone
    visible = getattr(args, "show_password", False)
    if visible:
        extra["password"] = ask_password_visibly
    await client.start(**extra)
    if visible and os.name == "nt":
        os.system("cls")            # убираем набранный пароль с экрана
    me = await client.get_me()
    name = " ".join(x for x in [me.first_name, me.last_name] if x) or "без имени"
    log.info("Вход выполнен: %s. Сессия сохранена в %s (не отправляйте эту папку никому).", name, DATA)
    await client.disconnect()


async def cmd_run(args) -> None:
    cities = resolve_cities(args.cities)
    extra = [w.strip() for w in (args.words or "").split(",") if w.strip()]
    niches = resolve_niches(args.niches, extra)
    state = State(DATA / "state.json").load()
    sessions = session_names(getattr(args, "sessions", None))
    queries = todo_for_run(build_queries(cities, niches), state.queries_done,
                           args.max_queries or config.SEARCH_QUERIES_PER_RUN)
    import daily
    day = os.getenv("LF_SEARCH_DAY")
    if day and os.getenv("LF_EPOCH"):
        import cold, working_state
        working_state.rotate(state,day)
        cold.maintain(state)
    batch = daily.begin(state, day, sessions, build_queries(cities, niches),
                        args.max_queries or config.SEARCH_QUERIES_PER_RUN) if day else None
    if batch:
        queries = [q for row in batch["rows"].values() for q in row["tasks"][row["done"]:]]
        search_progress("started", sum(r["done"] for r in batch["rows"].values()),
                        sum(len(r["tasks"]) for r in batch["rows"].values()))
    by_country: dict[str, int] = {}
    for q in queries:
        name = config.COUNTRIES.get(config.country_of(q[2]), {}).get("name", "?")
        by_country[name] = by_country.get(name, 0) + 1
    log.info("Запросов на этот запуск: %d (%s)", len(queries),
             ", ".join(f"{k} — {v}" for k, v in by_country.items()) or "все уже выполнены")
    used: list[str] = []                       # кто из аккаунтов закончил свою часть: пойдёт в шапку «Избранного»
    broken: dict[str, Exception] = {}
    worked = False
    for n, name in enumerate(sessions, 1):
        # Автопилот закрепляет задания на день. У ручного запуска остаётся динамическое распределение.
        row = batch["rows"][name] if batch else None
        if row and not daily.eligible(row):
            continue
        state.progress = row
        if batch and os.getenv("LF_RUNTIME"):
            import quota
            left=sum(v["status"] not in ("done","budget","wait") for v in batch["rows"].values())
            state.limits=quota.search_limits(quota.view(), left)
            if quota.search_full(state.limits):
                row.update(status="budget",ended=daily.now().isoformat())
                search_progress("budget", row["done"], len(row["tasks"]))
                continue
        client = make_client(name)
        try:
            await client.connect()
            if not await client.is_user_authorized():
                if row:
                    raise RuntimeError("Session unauthorized")
                log.warning("Вход %s не выполнен (python finder.py login --session %s), пропускаю.", name, name)
                continue
            if worked:
                await client.disconnect()
                log.info("Перерыв %d мин. перед следующим аккаунтом.", config.ACCOUNT_PAUSE // 60)
                await sleep(config.ACCOUNT_PAUSE)
                await client.connect()
            worked = True
            todo = [q for q in queries if q[0] not in state.queries_done]
            share = todo[:math.ceil(len(todo) / (len(sessions) - n + 1))]
            if row:
                share = row["tasks"][row["done"]:]
            log.info("Аккаунт %d из %d: %s, запросов на него: %d", n, len(sessions), name, len(share))
            known = set(state.candidates)
            try:
                await discover(client, state, share, with_accounts=not args.no_accounts)
                if batch and os.getenv("LF_EPOCH"):
                    import source_2gis
                    await source_2gis.discover(client, state, batch, cities, niches,
                                                finder=sys.modules[__name__],
                                                with_accounts=not args.no_accounts)
                mark_owner(state, known, name)
                await enrich_pending(client, state, args.max_channels,
                                     0 if args.no_accounts else args.max_accounts, name)
                if not args.no_snowball:
                    known = set(state.candidates)
                    if await snowball(client, state, niches, args.snowball_limit, name):
                        mark_owner(state, known, name)
                        await enrich_pending(client, state, args.max_channels, 0, name)
            finally:
                mark_owner(state, known, name)
            used.append(name)
            if row:
                row["status"] = "done"
            else:
                fsutil.write_text_atomic(DATA / "last_search.json", json.dumps({"accounts": used}))
        except SearchBudget:
            row["status"]="budget"
            log.info("%s: часть ресурсов оставлена для следующих этапов",name)
        except FloodTooLong as e:
            if row:
                daily.pause(row, e.seconds)
            log.warning("%s. Прогресс сохранён.%s", e,
                        " Передаю поиск следующему аккаунту." if n < len(sessions) else
                        " Запустите команду ещё раз позже.")
        except Exception as e:                 # один сломанный аккаунт не должен отменять поиск остальных
            if row:
                row["status"] = "error"
            broken[name] = e
            log.warning("Аккаунт %s: поиск не удался (%s: %s). Иду дальше.", name, type(e).__name__, e)
        finally:
            if row:
                row["ended"] = daily.now().isoformat()
                search_progress("complete" if row["status"] == "done" else row["status"],
                                row["done"], len(row["tasks"]))
                print("LF search", name, row["status"], row["done"], "/", len(row["tasks"]), flush=True)
            state.save(force=True)
            if batch and os.getenv("LF_EPOCH"):
                import priority
                priority.poll(batch)
            try:
                await client.disconnect()
            except Exception as e:
                log.warning("Аккаунт %s: не удалось отключиться (%s)", name, type(e).__name__)
    if batch:
        result = daily.finish(batch)
        if any(v["status"]=="budget" for v in batch["rows"].values()):
            state.save(force=True)
        if os.getenv("LF_EPOCH"):
            import priority
            choice = priority.poll(batch)
            result["topic"] = priority.describe(choice, {"counts":batch.get("topics",{})})
        if batch.get("2gis"):
            result["2gis"] = batch["2gis"]
        do_report(state, niches, cities, args)
        fsutil.write_text_atomic(DATA / "last_search.json", json.dumps(result))
        return
    if broken and not used:                    # не сработал никто: это неудача, автопилот повторит
        raise next(iter(broken.values()))
    if not worked:
        sys.exit("Ни один вход не выполнен: python finder.py login")
    if broken:
        alerts.notify("Поиск: часть аккаунтов не отработала: "
                      + ", ".join(f"{n} ({type(e).__name__})" for n, e in broken.items()))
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
    lg = sub.add_parser("login", help="войти в Telegram (один раз на аккаунт)")
    lg.add_argument("--session", default="leadfinder", help="имя входа; для дополнительных аккаунтов своё, например acc2")
    lg.add_argument("--phone", default=None, help="номер телефона аккаунта, чтобы не набирать его вручную")
    lg.add_argument("--show-password", action="store_true", help="показывать пароль при вводе")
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
    r.add_argument("--sessions", default="leadfinder",
                   help="аккаунты через запятую, по очереди, например leadfinder,acc2,acc3")
    r.add_argument("--max-queries", type=int, default=None,
                   help=f"сколько новых запросов за запуск (по умолчанию {config.SEARCH_QUERIES_PER_RUN})")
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
        if args.cmd == "run":
            with alerts.watch("Поиск", DATA):
                asyncio.run(handler(args))
        else:
            asyncio.run(handler(args))
    except KeyboardInterrupt:
        log.info("Остановлено. Прогресс сохранён, запустите команду снова, чтобы продолжить.")


if __name__ == "__main__":
    main()
