#!/usr/bin/env python3
"""Приветствия потенциальным клиентам по расписанию.

Писать первым умеет только живой аккаунт, а не бот (Telegram запрещает ботам начинать чат).
Поэтому приветствие отправляет этот скрипт от имени вашего аккаунта, а когда клиент ответит,
подключается бот автоответчика, как и раньше.

    python outreach.py login           # вход аккаунтом, с которого пойдут приветствия
    python outreach.py plan            # кому, когда и что будет отправлено (ничего не отправляет)
    python outreach.py run --send      # отправлять по расписанию; без --send только показывает план

Правила (outreach_rules.py): кофейни и паназиатская кухня утром, национальная кухня, бары и кальянные
в обед, остальные рестораны вечером (время Ташкента); приветствия идут по кругу и зависят от времени суток;
если канал целиком на узбекском, приветствие узбекское. Отправка ограничена числом в день.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

from telethon import errors

import analyze
import config
import finder
import outreach_rules as rules
import report

log = logging.getLogger("leadfinder")
DATA, OUT = finder.DATA, finder.OUT

DEFAULT_DAILY_LIMIT = 15           # осторожно: Telegram не любит много сообщений незнакомым людям
GAP_SECONDS = (90, 300)            # пауза между приветствиями
MAX_FLOOD_WAIT = 900               # если Telegram просит ждать дольше, останавливаемся до завтра

PLAN_COLUMNS = [
    ("venue", "Заведение"),
    ("source", "Канал или аккаунт"),
    ("recipients", "Кому писать"),
    ("category_ru", "Категория"),
    ("lang_ru", "Язык"),
    ("window", "Когда (Ташкент)"),
    ("example", "Пример приветствия"),
    ("context", "Откуда контакт"),
]


async def sleep(seconds: float) -> None:
    """Пауза. Вынесена отдельно, чтобы тесты не ждали по-настоящему."""
    await asyncio.sleep(seconds)


# ---------------------------------------------------------------- состояние

class OutreachState:
    """Что уже отправлено. Хранится в data/outreach.json, чтобы никому не писать дважды."""

    def __init__(self, path: Path):
        self.path = path
        self.sent: dict[str, dict] = {}
        self.failed: dict[str, dict] = {}
        self.skipped: dict[str, dict] = {}
        self.counters = {"ru": 0, "uz": 0}
        self.blocked_date: str | None = None

    def load(self) -> "OutreachState":
        if self.path.exists():
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            self.sent = raw.get("sent", {})
            self.failed = raw.get("failed", {})
            self.skipped = raw.get("skipped", {})
            self.counters = raw.get("counters", self.counters)
            self.blocked_date = raw.get("blocked_date")
        return self

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({
            "sent": self.sent, "failed": self.failed, "skipped": self.skipped,
            "counters": self.counters, "blocked_date": self.blocked_date,
        }, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def done_ids(self) -> set[str]:
        return set(self.sent) | set(self.failed) | set(self.skipped)

    def done_recipients(self) -> set[str]:
        out: set[str] = set()
        for d in (self.sent, self.failed, self.skipped):
            for rec in d.values():
                out.add((rec.get("recipient") or "").lower())
        return out

    def sent_on(self, date: str) -> int:
        return sum(1 for r in self.sent.values() if r.get("date") == date)


# ---------------------------------------------------------------- план

def context_line(c: dict, name: str) -> str:
    """Строка из описания или поста, где упомянут контакт: по ней видно, чей это @username."""
    needle = "@" + name.lower()
    sources = [c.get("about") or ""] + [m.get("text") or "" for m in c.get("msgs") or [] if not m.get("fwd")]
    for text in sources:
        for line in text.splitlines():
            if needle in line.lower():
                return " ".join(line.split())[:120]
    return ""


def make_item(venue: str, source: str, recipients: list[str], texts: list[str], context: str) -> dict:
    category = rules.classify_category(texts)
    lang = rules.detect_language([t for t in texts[1:] if t])
    return {
        "id": recipients[0].lower(), "venue": venue, "source": source, "recipients": recipients,
        "category": category, "lang": lang, "context": context,
    }


def build_plan(candidates: dict, niches: list[str], cities: list[str] | None, top: int,
               now: datetime, skip: set[str] | frozenset = frozenset(),
               done: set[str] | frozenset = frozenset()) -> tuple[list[dict], dict]:
    """Кому писать: лучшие живые заведения без сайта и бота, у которых есть живой контакт."""
    seen = {s.lower().lstrip("@") for s in skip} | {d.lower() for d in done}
    stats = {"leads": 0, "no_contact": 0, "accounts": 0}
    items: list[dict] = []

    channels = [c for c in candidates.values() if c.get("kind") == "channel" and c.get("enriched")]
    rows = [analyze.analyze_channel(c, now, niches) for c in channels]
    leads = report.select_leads(rows, top, cities)
    stats["leads"] = len(leads)
    for row in leads:
        c = candidates[row["key"]]
        recipients = [u for u in row["contacts"] if u.lower() not in seen]
        if not recipients:
            stats["no_contact"] += 1
            continue
        seen.update(u.lower() for u in recipients)
        own = [m.get("text") or "" for m in c.get("msgs") or [] if not m.get("fwd")]
        texts = [f"{c.get('title', '')}\n{c.get('about', '')}"] + [c.get("about") or ""] + own
        items.append(make_item(row["title"] or row["handle"], row["handle"], recipients, texts,
                               context_line(c, recipients[0])))

    for c in candidates.values():
        if c.get("kind") != "user" or not c.get("enriched") or not c.get("username"):
            continue
        row = analyze.analyze_account(c, now, niches)
        if not (row["alive"] and row["clean"] and (row["biz_hours"] or row["biz_address"] or row["venue_score"] >= 1)):
            continue
        if c["username"].lower() in seen:
            continue
        seen.add(c["username"].lower())
        stats["accounts"] += 1
        texts = [f"{row['name']}\n{c.get('about', '')}\n{row['biz_address']}", c.get("about") or ""]
        items.append(make_item(row["name"] or row["handle"], row["handle"], [c["username"]], texts, "личный аккаунт заведения"))
    return items, stats


def decorate(items: list[dict], counters: dict) -> list[dict]:
    """Добавляет к плану читаемые поля и пример приветствия (в порядке плана, для показа)."""
    ru, uz = counters["ru"], counters["uz"]
    rows = []
    for it in items:
        start = rules.WINDOWS[it["category"]][0]
        if it["lang"] == "uz":
            example, uz = rules.next_uz_greeting(uz)
        else:
            example, ru = rules.next_greeting(ru, start)
        rows.append(dict(it, category_ru=rules.CATEGORY_RU[it["category"]],
                         lang_ru="узбекский" if it["lang"] == "uz" else "русский",
                         window=rules.window_label(it["category"]), example=example))
    return rows


def load_skip() -> set[str]:
    f = DATA / "outreach_skip.txt"
    if not f.exists():
        return set()
    return {ln.strip().lstrip("@").lower() for ln in f.read_text(encoding="utf-8").splitlines() if ln.strip()}


# ---------------------------------------------------------------- отправка

def is_person(entity) -> bool:
    """Живой человек (не канал, не бот, не удалённый, не вы сами)."""
    return (hasattr(entity, "first_name") and not getattr(entity, "bot", False)
            and not getattr(entity, "deleted", False) and not getattr(entity, "is_self", False))


def seconds_to_tomorrow(now: datetime) -> float:
    tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=10, second=0, microsecond=0)
    return (tomorrow - now).total_seconds()


async def deliver(client, item: dict, st: OutreachState, now: datetime) -> str:
    """Одно приветствие. Возвращает: sent, failed, skipped, blocked или retry."""
    today = now.date().isoformat()
    try:
        entity, chosen = None, None
        for name in item["recipients"]:
            try:
                ent = await client.get_entity(name)
            except (errors.UsernameNotOccupiedError, errors.UsernameInvalidError, ValueError):
                continue
            if is_person(ent):
                entity, chosen = ent, name
                break
        if entity is None:
            st.failed[item["id"]] = {"recipient": item["recipients"][0], "reason": "нет такого человека", "date": today}
            return "failed"
        if await client.get_messages(entity, limit=1):
            st.skipped[item["id"]] = {"recipient": chosen, "reason": "уже есть переписка", "date": today}
            return "skipped"
        counters = dict(st.counters)
        if item["lang"] == "uz":
            text, counters["uz"] = rules.next_uz_greeting(counters["uz"])
        else:
            text, counters["ru"] = rules.next_greeting(counters["ru"], now.hour)
        await client.send_message(entity, text)
    except errors.PeerFloodError:
        st.blocked_date = today
        log.warning("Telegram ограничил отправку незнакомым людям. На сегодня останавливаюсь.")
        return "blocked"
    except errors.FloodWaitError as e:
        if int(e.seconds) > MAX_FLOOD_WAIT:
            st.blocked_date = today
            log.warning("Telegram просит подождать %s с. На сегодня останавливаюсь.", e.seconds)
            return "blocked"
        log.warning("Telegram просит подождать %s с, жду", e.seconds)
        await sleep(int(e.seconds) + 2)
        return "retry"
    except (errors.UserPrivacyRestrictedError, errors.UserIsBlockedError, errors.InputUserDeactivatedError) as e:
        st.failed[item["id"]] = {"recipient": item["recipients"][0], "reason": type(e).__name__, "date": today}
        return "failed"
    except errors.RPCError as e:
        st.failed[item["id"]] = {"recipient": item["recipients"][0], "reason": type(e).__name__, "date": today}
        return "failed"
    st.counters = counters
    st.sent[item["id"]] = {"recipient": chosen, "venue": item["venue"], "text": text, "category": item["category"],
                           "lang": item["lang"], "at": now.isoformat(), "date": today}
    log.info("Отправлено @%s (%s): «%s»", chosen, item["venue"], text)
    return "sent"


async def run_loop(client, plan: list[dict], st: OutreachState, daily_limit: int,
                   now_fn=None, sleep_fn=None, rng=None) -> None:
    now_fn = now_fn or (lambda: datetime.now(rules.TASHKENT))
    sleep_fn = sleep_fn or sleep
    rng = rng or random
    while True:
        now = now_fn()
        today = now.date().isoformat()
        pending = [p for p in plan if p["id"] not in st.done_ids()]
        if not pending:
            log.info("Все приветствия из плана обработаны.")
            return
        if st.blocked_date == today or st.sent_on(today) >= daily_limit:
            log.info("На сегодня всё (%d из %d). Жду завтра.", st.sent_on(today), daily_limit)
            await sleep_fn(min(seconds_to_tomorrow(now), 3600))
            continue
        due = [p for p in pending if rules.in_window(p["category"], now)]
        if not due:
            nxt = min(rules.next_window_start(p["category"], now) for p in pending)
            wait = max(60.0, (nxt - now).total_seconds()) + rng.uniform(0, 900)
            log.info("Сейчас нет подходящего окна, жду (ближайшее начало около %s)", nxt.strftime("%d.%m %H:%M"))
            await sleep_fn(min(wait, 3600))
            continue
        status = await deliver(client, due[0], st, now)
        st.save()
        if status in ("sent", "failed", "skipped"):
            await sleep_fn(rng.uniform(*GAP_SECONDS) if status == "sent" else 3)


# ---------------------------------------------------------------- команды

def _args_plan(args, state: finder.State, st: OutreachState):
    cities = finder.resolve_cities(args.cities)
    niches = finder.resolve_niches(args.niches, [])
    now = datetime.now(rules.TASHKENT)
    items, stats = build_plan(state.candidates, niches, cities, args.top, now,
                              skip=load_skip(), done=st.done_recipients())
    return items, stats


def print_plan(items: list[dict], stats: dict, st: OutreachState) -> None:
    rows = decorate(items, st.counters)
    report.write_csv(OUT / "outreach_plan.csv", rows, PLAN_COLUMNS)
    by_cat: dict[str, int] = {}
    for r in rows:
        by_cat[r["category_ru"]] = by_cat.get(r["category_ru"], 0) + 1
    log.info("В плане приветствий: %d (лидов %d, без живого контакта %d, личных аккаунтов %d)",
             len(rows), stats["leads"], stats["no_contact"], stats["accounts"])
    for cat, n in sorted(by_cat.items(), key=lambda kv: -kv[1]):
        log.info("  %s: %d", cat, n)
    for r in rows[:15]:
        log.info("  %s -> @%s | %s | %s | «%s»", r["venue"], r["recipients"][0], r["category_ru"], r["window"], r["example"])
    log.info("Полный план: %s", OUT / "outreach_plan.csv")


async def cmd_login(_args) -> None:
    client = finder.make_client("outreach")
    await client.start()
    me = await client.get_me()
    log.info("Вход выполнен: %s. Приветствия будут уходить от этого аккаунта.",
             " ".join(x for x in [me.first_name, me.last_name] if x) or "без имени")
    await client.disconnect()


async def cmd_plan(args) -> None:
    state = finder.State(DATA / "state.json").load()
    st = OutreachState(DATA / "outreach.json").load()
    items, stats = _args_plan(args, state, st)
    print_plan(items, stats, st)


async def cmd_run(args) -> None:
    state = finder.State(DATA / "state.json").load()
    st = OutreachState(DATA / "outreach.json").load()
    items, stats = _args_plan(args, state, st)
    print_plan(items, stats, st)
    if not args.send:
        log.info("Это только план. Чтобы начать отправку, добавьте --send (лимит в день: %d).", args.daily_limit)
        return
    client = finder.make_client("outreach")
    await client.connect()
    try:
        if not await client.is_user_authorized():
            sys.exit("Сначала выполните вход: python outreach.py login")
        log.info("Отправка включена. Не больше %d в день, окна по времени Ташкента. Остановить: Ctrl+C.", args.daily_limit)
        await run_loop(client, items, st, args.daily_limit)
    finally:
        st.save()
        await client.disconnect()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Приветствия потенциальным клиентам по расписанию")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("login", help="войти аккаунтом, с которого пойдут приветствия")
    for name, helptext in (("plan", "показать план, ничего не отправляя"), ("run", "отправлять по расписанию")):
        sp = sub.add_parser(name, help=helptext)
        sp.add_argument("--cities", default="default")
        sp.add_argument("--niches", default=",".join(config.DEFAULT_NICHES))
        sp.add_argument("--top", type=int, default=100)
        if name == "run":
            sp.add_argument("--send", action="store_true", help="действительно отправлять")
            sp.add_argument("--daily-limit", type=int, default=DEFAULT_DAILY_LIMIT)
    return p


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    finder.setup_logging()
    handler = {"login": cmd_login, "plan": cmd_plan, "run": cmd_run}[args.cmd]
    try:
        asyncio.run(handler(args))
    except KeyboardInterrupt:
        log.info("Остановлено. Отправленное сохранено, повторный запуск продолжит с того же места.")


if __name__ == "__main__":
    main()
