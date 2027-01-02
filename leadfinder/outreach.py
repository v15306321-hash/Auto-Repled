#!/usr/bin/env python3
"""Приветствия потенциальным клиентам по расписанию.

Писать первым умеет только живой аккаунт, а не бот (Telegram запрещает ботам начинать чат).
Поэтому приветствие отправляет этот скрипт от имени вашего аккаунта, а когда клиент ответит,
подключается бот автоответчика, как и раньше.

    python outreach.py login           # вход аккаунтом, с которого пойдут приветствия
    python outreach.py plan            # кому, когда и что будет отправлено (ничего не отправляет)
    python outreach.py run --send      # отправлять по расписанию; без --send только показывает план

Правила (outreach_rules.py): бары, кальянные и паназиатская кухня утром, национальная кухня и
остальные рестораны в обед, кофейни и пекарни вечером (время Ташкента); приветствия идут по кругу и зависят от времени суток;
если нет признаков русского, пропускаем. Отправка ограничена числом в день.
"""
from __future__ import annotations

import argparse
import os
import asyncio
import json
import logging
import random
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

from telethon import errors, functions, types

import alerts
import analyze
import config
import finder
import fsutil
import outreach_rules as rules
import report

log = logging.getLogger("leadfinder")
DATA, OUT = finder.DATA, finder.OUT

DEFAULT_DAILY_LIMIT = 30           # осторожно: Telegram не любит много сообщений незнакомым людям
GAP_SECONDS = (90, 300)            # пауза между приветствиями
MAX_FLOOD_WAIT = 900               # если Telegram просит ждать дольше, останавливаемся до завтра
PEER_FLOOD_PAUSE_DAYS = 2          # после ограничения за спам аккаунт не пишет сегодня и завтра
MAX_ERRORS_IN_A_ROW = 5            # столько сбоев Telegram подряд: прекращаем, а не долбимся дальше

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
    while seconds > 30:                          # долгую паузу делим: сторож должен видеть, что мы живы
        alerts.beat()
        await asyncio.sleep(30)
        seconds -= 30
    alerts.beat()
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
        self.saved: dict[str, str] = {}          # что уже отправлено в «Избранное»
        self.cooldown: dict[str, str] = {}       # аккаунт -> дата, до которой он не пишет

    def load(self) -> "OutreachState":
        if self.path.exists():
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            self.saved = raw.get("saved", {})
            self.sent = raw.get("sent", {})
            self.failed = raw.get("failed", {})
            self.skipped = raw.get("skipped", {})
            self.counters = raw.get("counters", self.counters)
            self.blocked_date = raw.get("blocked_date")
            self.cooldown = raw.get("cooldown", {})
        return self

    def save(self, lift_pauses: bool = False) -> None:
        """lift_pauses: записать паузы как есть (команда resume), а не объединять с тем, что в файле."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            # пока идёт отправка (run), другой запуск (plan) мог дописать файл: чужие записи не затираем
            disk = json.loads(self.path.read_text(encoding="utf-8"))
            for name in ("sent", "failed", "skipped", "saved"):
                setattr(self, name, {**disk.get(name, {}), **getattr(self, name)})
            self.counters = {k: max(v, disk.get("counters", {}).get(k, 0)) for k, v in self.counters.items()}
            if not lift_pauses:
                self.blocked_date = max(filter(None, (self.blocked_date, disk.get("blocked_date"))), default=None)
                other = disk.get("cooldown", {})
                self.cooldown = {a: max(other.get(a, ""), self.cooldown.get(a, ""))
                                 for a in set(other) | set(self.cooldown)}
            fsutil.backup_daily(self.path)     # этот файл помнит, кому уже писали: теряться он не должен
        fsutil.write_text_atomic(self.path, json.dumps({
            "sent": self.sent, "failed": self.failed, "skipped": self.skipped,
            "counters": self.counters, "blocked_date": self.blocked_date, "saved": self.saved,
            "cooldown": self.cooldown,
        }, ensure_ascii=False, indent=1))

    def paused_until(self, account: str, now: datetime) -> str | None:
        """Дата, до которой аккаунт не пишет после ограничения Telegram, или None."""
        until = self.cooldown.get(account, "")
        return until if now.date().isoformat() < until else None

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

_WORD_RX: dict[str, re.Pattern] = {}
GENERIC_WORDS = {"интернет магазин", "online shop", "mobile shop", "gadget"}
EXTRA_STEMS = {"fitness": ["йог", "yoga"]}                # «йоги», «йогу» и т. п.


def _word_rx(niche: str) -> re.Pattern:
    """Слова ниши как начала слов («кофейн» ловит «кофейня», «кофейни»); короткие («бар») только целиком."""
    if niche not in _WORD_RX:
        parts = []
        for w in config.NICHES[niche]["words"]:
            w = w.lower()
            if w in GENERIC_WORDS:
                continue                                  # «интернет магазин» подходит к чему угодно: фиалки, кофемолки
            if len(w) <= 3:
                parts.append(f"(?<!\\w){re.escape(w)}(?!\\w)")
            else:                                         # без последней буквы: «обувь» ловит «обуви», «йога» ловит «йоги»
                parts.append(f"(?<!\\w){re.escape(w[:-1] if len(w) >= 5 else w)}")
        parts += [f"(?<!\\w){re.escape(s)}" for s in EXTRA_STEMS.get(niche, [])]
        _WORD_RX[niche] = re.compile("|".join(parts))
    return _WORD_RX[niche]


def venue_like(title: str, about: str, posts: list[str], niche: str | None) -> bool:
    """Это заведение своей ниши, которому есть смысл писать? Поиск «похожих каналов» приносит футбольные паблики,
    юристов, доски объявлений, ремонт и сообщества. Нужно, чтобы:
    1) в названии, описании и постах не было чужих тем (футбол, юристы, вакансии и т. п.);
    2) по названию и описанию не было видно ремонт, опт, лабораторию, объявления, сообщество;
    3) слово своей ниши стояло в названии или описании (одних постов мало: в них мелькает что угодно);
    4) фитнес — только клуб, зал или студия, а не отдельный тренер."""
    head = f"{title}\n{about}".lower()
    full = "\n".join([head] + posts).lower()
    if niche in config.EXCLUDED_NICHES:
        return False
    # у фитнеса, клиник и гостиниц «массаж» или «спа» в описании обычное дело, там смотрим только название
    if config.BEAUTY.search(title if niche in ("fitness", "dental", "clinic", "hotel") else head):
        return False
    if config.NON_VENUE.search(full):
        return False
    if niche == "auto":                                   # у автосервиса ремонт и «сервис» в названии — норма
        if config.ANTI_VENUE_AUTO.search(head):
            return False
    elif config.ANTI_VENUE.search(head) or config.ANTI_TITLE.search(title or ""):
        return False
    niche = niche if niche in config.NICHES and "words" in config.NICHES[niche] else "food"
    rx = _word_rx(niche)
    if niche == "fitness" and not config.FITNESS_CLUB.search(head):
        return False
    return bool(rx.search(head))


def context_line(c: dict, name: str) -> str:
    """Строка из описания или поста, где упомянут контакт: по ней видно, чей это @username."""
    needle = "@" + name.lower()
    sources = [c.get("about") or ""] + [m.get("text") or "" for m in c.get("msgs") or [] if not m.get("fwd")]
    for text in sources:
        for line in text.splitlines():
            if needle in line.lower():
                return " ".join(line.split())[:120]
    return ""


def make_item(venue: str, source: str, recipients: list[str], texts: list[str], context: str,
              phones: list[str] | None = None, niche: str | None = None, about: str = "",
              city: str | None = None) -> dict:
    """Лид. Если юзера нет (recipients пуст), id строится по номеру: писать будем по телефону."""
    category = niche if niche in config.OWN_CATEGORY else rules.classify_category(texts)
    lang = "ru"                                   # пишем только тем, с кем можно говорить по-русски
    ident = recipients[0].lower() if recipients else "tel:" + (phones or [""])[0]
    return {
        "id": ident, "venue": venue, "source": source, "recipients": recipients, "phones": phones or [],
        "niche": niche, "category": category, "lang": lang, "context": context, "about": " ".join((about or "").split())[:160],
        "city": city, "country": config.country_of(city),
    }


def country_rank(item: dict) -> int:
    """Узбекистан первым, остальные страны по очереди из config.COUNTRY_ORDER."""
    country = item.get("country") or "uz"
    return config.COUNTRY_ORDER.index(country) if country in config.COUNTRY_ORDER else len(config.COUNTRY_ORDER)


def contact_label(item: dict) -> str:
    """Как назвать контакт в логе и таблице: @юзер или номер."""
    return "@" + item["recipients"][0] if item.get("recipients") else (item.get("phones") or ["?"])[0]


def build_plan(candidates: dict, niches: list[str], cities: list[str] | None, top: int,
               now: datetime, skip: set[str] | frozenset = frozenset(),
               done: set[str] | frozenset = frozenset()) -> tuple[list[dict], dict]:
    """Кому писать: лучшие живые заведения без сайта и бота, у которых есть живой контакт."""
    seen = {s.lower().lstrip("@") for s in skip} | {d.lower() for d in done}
    stats = {"leads": 0, "no_contact": 0, "accounts": 0, "phone_only": [], "not_russian": 0}
    # Сначала кандидаты текущего поиска, затем ранее найденные без предыдущего контакта.
    today = now.astimezone(rules.TASHKENT).date().isoformat()
    def language(c, texts):
        return (rules.writes_russian(texts)
                or (c.get("avatar_ru_version") == rules.RU_EVIDENCE_VERSION and c.get("avatar_ru"))
                or any(m.get("ru_version") == rules.RU_EVIDENCE_VERSION and m.get("ru")
                       and not m.get("fwd") for m in c.get("msgs") or []))
    seen_phones: set[str] = {d for d in seen if d.startswith("+") or d.startswith("tel:")}
    seen_phones |= {d[4:] for d in seen if d.startswith("tel:")}
    items: list[dict] = []

    channels = [c for c in candidates.values() if c.get("kind") == "channel" and c.get("enriched")]
    rows = [analyze.analyze_channel(c, now, niches) for c in channels]
    # берём все: уже обработанные и «не заведения» отсеются ниже, и обрезать список до отсева нельзя,
    # иначе со временем верх списка займут те, кому уже писали, а новые туда не попадут
    leads = report.select_leads(rows, len(rows), cities)
    stats["leads"] = len(leads)
    leads.sort(key=lambda row: candidates[row["key"]].get("found_day") != today)
    for row in leads:
        c = candidates[row["key"]]
        if row["handle"].lstrip("@").lower() in seen:         # сам канал в списке пропуска или уже обработан
            continue
        own_posts = [m.get("text") or "" for m in c.get("msgs") or [] if not m.get("fwd")]
        if not venue_like(c.get("title") or "", c.get("about") or "", own_posts, row["niche"]):
            stats["off_topic"] = stats.get("off_topic", 0) + 1
            continue
        recipients = [u for u in row["contacts"] if u.lower() not in seen]
        if not recipients:
            stats["no_contact"] += 1
            phones = [clean_phone(p) for p in row.get("phones") or []]
            phones = [p for p in phones if local_phone(p) and p not in seen_phones]
            if phones and not row["contacts"]:        # юзера нет совсем, но можно написать по номеру
                own = [m.get("text") or "" for m in c.get("msgs") or [] if not m.get("fwd")]
                texts = [f"{c.get('title', '')}\n{c.get('about', '')}"] + [c.get("about") or ""] + own
                if not language(c, texts):
                    stats["not_russian"] += 1
                    continue
                seen_phones.update(phones)
                stats["phone_only"].append(make_item(row["title"] or row["handle"], row["handle"], [], texts,
                                                     "только телефон", phones=phones, niche=row["niche"],
                                                     about=c.get("about") or "", city=row["city"]))
            continue
        own = [m.get("text") or "" for m in c.get("msgs") or [] if not m.get("fwd")]
        texts = [f"{c.get('title', '')}\n{c.get('about', '')}"] + [c.get("about") or ""] + own
        if not language(c, texts):
            stats["not_russian"] += 1
            continue
        seen.update(u.lower() for u in recipients)
        items.append(make_item(row["title"] or row["handle"], row["handle"], recipients, texts,
                               context_line(c, recipients[0]), niche=row["niche"], about=c.get("about") or "",
                               city=row["city"]))

    for c in sorted(candidates.values(), key=lambda x: x.get("found_day") != today):
        if c.get("kind") != "user" or not c.get("enriched") or not c.get("username"):
            continue
        row = analyze.analyze_account(c, now, niches)
        if not (row["alive"] and row["clean"] and (row["biz_hours"] or row["biz_address"] or row["venue_score"] >= 1)):
            continue
        if c["username"].lower() in seen:
            continue
        if not venue_like(row["name"] or "", c.get("about") or "", [], row["niche"]):
            stats["off_topic"] = stats.get("off_topic", 0) + 1
            continue
        seen.add(c["username"].lower())
        stats["accounts"] += 1
        texts = [f"{row['name']}\n{c.get('about', '')}\n{row['biz_address']}", c.get("about") or ""]
        if not language(c, texts):
            stats["not_russian"] += 1
            continue
        items.append(make_item(row["name"] or row["handle"], row["handle"], [c["username"]], texts,
                               "личный аккаунт заведения", niche=row["niche"], about=c.get("about") or "",
                               city=row["city"]))
    sources = {"@" + str(c.get("username") or "").lower() for c in candidates.values()
               if c.get("found_day") == today}
    for item in items + stats["phone_only"]:
        item["reserve"] = item["source"].lower() not in sources
    items.sort(key=country_rank)                      # стабильно: внутри страны порядок по качеству сохраняется
    stats["phone_only"].sort(key=country_rank)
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


async def find_by_phone(client, phone: str, venue: str):
    """Находит человека в Telegram по номеру. Для этого номер добавляется в ваши контакты под коротким
    названием заведения: так ответ клиента сразу видно, от кого он. Возвращает человека или None."""
    res = await client(functions.contacts.ImportContactsRequest([types.InputPhoneContact(
        client_id=random.randrange(1, 1 << 62), phone=phone,
        first_name=shorten_name(venue), last_name="")]))
    for user in res.users:
        if is_person(user):
            return user
    return None


LOCAL_PREFIXES = ("+998", "+77", "+996", "+374", "+995", "+373")


def local_phone(phone: str) -> bool:
    """Номера стран, где ищем: Узбекистан, Казахстан, Кыргызстан, Армения, Грузия, Молдова."""
    return clean_phone(phone).startswith(LOCAL_PREFIXES)


def reject_reason(user, now: datetime) -> str | None:
    """Почему этому человеку не пишем: иностранный номер или «был(а) давно». None: писать можно."""
    phone = getattr(user, "phone", None)
    if phone and not local_phone(phone):
        return "номер чужой страны"
    if not hasattr(user, "status"):
        return None
    status = user.status
    was = getattr(status, "was_online", None)
    if status is None or type(status).__name__ == "UserStatusEmpty" or (was and now - was > timedelta(days=30)):
        return "был(а) давно"
    return None


async def deliver(client,item,st,now,at=None,account="leadfinder"):
    result=await _deliver(client,item,st,now,at,account)
    rec=getattr(st,result,{}).get(item["id"]) if result in ("failed","skipped","sent") else None
    if rec:
        rec.update(niche=item.get("niche"),account=account)
    if os.getenv("LF_EPOCH") and (rec or result in ("blocked","error")):
        import metrics
        def save():
            with metrics.cloud.connect() as db:
                if rec:
                    metrics.facts(db,result,item["id"],rec)
                elif result=="blocked" and st.blocked_date:
                    metrics.restriction(db,now.date(),account,"Ограничение Telegram",(account,str(now.date()),item["id"]))
                else:
                    metrics.event(db,"error",(str(now),item["id"]),now.date(),metrics.niche(item),account=account)
        try:
            await asyncio.to_thread(save)
        except Exception as exc:
            log.warning("LF metric deferred: %s",type(exc).__name__)
    return result


async def _deliver(client, item: dict, st: OutreachState, now: datetime,
                  at: datetime | None = None, account: str = "leadfinder") -> str:
    """Одно приветствие. С at сообщение ставится в отложенные на это время: дальше его отправит сам
    Telegram, даже если ноутбук выключен. Возвращает: sent, failed, skipped, retry, blocked (аккаунт
    ограничен), auth (вход больше не действует) или error (сбой: лид остаётся в очереди)."""
    today = (at or now).date().isoformat()
    try:
        entity, chosen, rejected = None, None, None
        for name in item["recipients"]:
            try:
                ent = await client.get_entity(name)
            except (errors.UsernameNotOccupiedError, errors.UsernameInvalidError, ValueError):
                continue
            if is_person(ent):
                reason = reject_reason(ent, now)
                if reason:
                    rejected = (name, reason)
                    continue
                entity, chosen = ent, name
                break
        if entity is None and not item["recipients"]:
            for phone in filter(local_phone, item["phones"]):  # юзера нет: ищем человека по номеру телефона
                found = await find_by_phone(client, phone, item["venue"])
                if found is not None:
                    reason = reject_reason(found, now)
                    if reason:
                        rejected = (phone, reason)
                        continue
                    entity, chosen = found, phone
                    break
        if entity is None and rejected:
            st.skipped[item["id"]] = {"recipient": rejected[0], "reason": rejected[1], "date": today}
            log.info("Пропущен %s (%s): %s", rejected[0], item["venue"], rejected[1])
            return "skipped"
        if entity is None:
            st.failed[item["id"]] = {"recipient": contact_label(item).lstrip("@"), "reason": "нет такого человека", "date": today}
            return "failed"
        peer_id=getattr(entity,"id",None)
        if peer_id is not None and any(str(r.get("peer_id"))==str(peer_id) for r in st.sent.values()):
            st.skipped[item["id"]]={"recipient":chosen,"reason":"контакт зарезервирован","date":today}
            return "skipped"
        if await client.get_messages(entity, limit=1):
            st.skipped[item["id"]] = {"recipient": chosen, "reason": "уже есть переписка", "date": today}
            return "skipped"
        # отложенные в обычной переписке не видны: без этой проверки после сбоя приветствие ушло бы дважды
        if await client.get_messages(entity, limit=1, scheduled=True):
            st.skipped[item["id"]] = {"recipient": chosen, "reason": "уже стоит в отложенных", "date": today}
            return "skipped"
        counters = dict(st.counters)
        if item["lang"] == "uz":
            text, counters["uz"] = rules.next_uz_greeting(counters["uz"])
        else:
            text, counters["ru"] = rules.next_greeting(counters["ru"], rules.local_hour(at or now, item.get("country")))
        from cloud_guard import reserve, AlreadyReserved, DayFull
        try:
            if os.getenv("LF_EPOCH"):
                import quota
                if quota.paused():
                    return "blocked"
                occupied=sum(r.get("date")==today for r in st.sent.values())
                reserve("greeting",getattr(entity,"id",chosen),day=today,occupied=occupied,
                        limit=getattr(st,"daily_limit",30))
            else:
                reserve("greeting",getattr(entity,"id",chosen))
        except DayFull:
            log.info("Свободных мест на сегодня нет, включая неподтверждённые операции")
            return "blocked"
        except AlreadyReserved:
            st.skipped[item["id"]] = {"recipient": chosen, "reason": "контакт зарезервирован", "date": today}
            return "skipped"
        if at:
            await client.send_message(entity, text, schedule=at)
        else:
            await client.send_message(entity, text)
    except errors.PeerFloodError:
        st.blocked_date = today
        st.cooldown[account] = (now + timedelta(days=PEER_FLOOD_PAUSE_DAYS)).date().isoformat()
        log.warning("Telegram ограничил отправку незнакомым людям. На сегодня останавливаюсь.")
        return "blocked"
    except errors.FloodWaitError as e:
        if int(e.seconds) > MAX_FLOOD_WAIT:
            st.blocked_date = today
            st.cooldown[account] = ((now + timedelta(seconds=int(e.seconds))).date() + timedelta(days=1)).isoformat()
            log.warning("Telegram просит подождать %s с. На сегодня останавливаюсь.", e.seconds)
            return "blocked"
        log.warning("Telegram просит подождать %s с, жду", e.seconds)
        await sleep(int(e.seconds) + 2)
        return "retry"
    # Дальше порядок важен. Сначала беды самого аккаунта: лида не трогаем, он ни при чём
    except (errors.UnauthorizedError, errors.AuthKeyError) as e:
        log.error("Вход %s больше не действует (%s): войдите заново", account, type(e).__name__)
        return "auth"
    except (errors.FloodError, errors.UserBannedInChannelError, errors.UserRestrictedError) as e:
        st.blocked_date = today
        st.cooldown[account] = (now + timedelta(days=PEER_FLOOD_PAUSE_DAYS)).date().isoformat()
        log.warning("Telegram ограничил аккаунт %s (%s). На сегодня останавливаюсь.", account, type(e).__name__)
        return "blocked"
    except (errors.ScheduleTooMuchError, errors.ScheduleDateTooLateError) as e:
        log.warning("Telegram не принимает отложенные сообщения (%s), на сегодня хватит", type(e).__name__)
        return "blocked"
    # потом отказ по конкретному человеку: второй раз пробовать незачем
    except (errors.BadRequestError, errors.ForbiddenError) as e:
        st.failed[item["id"]] = {"recipient": contact_label(item).lstrip("@"), "reason": type(e).__name__, "date": today}
        return "failed"
    except errors.RPCError as e:                 # сбой на стороне Telegram: попробуем в другой раз
        log.warning("Сбой Telegram (%s) на %s, оставляю в очереди", type(e).__name__, contact_label(item))
        return "error"
    st.counters = counters
    st.sent[item["id"]] = {"id":item["id"], "variant":text, "niche":item.get("niche"), "recipient": chosen, "venue": item["venue"], "text": text, "category": item["category"],
                           "source": item.get("source",""), "peer_id": getattr(entity,"id",None),
                           "lang": item["lang"], "at": (at or now).isoformat(), "date": today, "account": account,
                           "scheduled": bool(at), "reserve": bool(item.get("reserve"))}
    if os.getenv("LF_EPOCH"):
        try:
            import client_store
            me=await client.get_me()
            await asyncio.to_thread(client_store.register,me.id,entity.id,st.sent[item["id"]])
        except Exception as exc:
            log.warning("Registry deferred to organizer (%s)",type(exc).__name__)
    log.info("Отправлено %s (%s): «%s»", ("@" + chosen) if item["recipients"] else chosen, item["venue"], text)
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
        if st.blocked_date == today or st.paused_until("leadfinder", now) or st.sent_on(today) >= daily_limit:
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
        if status == "auth":
            return
        if status == "error":
            await sleep_fn(rng.uniform(*GAP_SECONDS))
        if status in ("sent", "failed", "skipped"):
            await sleep_fn(rng.uniform(*GAP_SECONDS) if status == "sent" else 3)


# ---------------------------------------------------------------- отложенные сообщения

def account_counts(st: OutreachState) -> dict[tuple[str, str], int]:
    """(аккаунт, дата) -> сколько приветствий уже отправлено или поставлено в отложенные."""
    out: dict[tuple[str, str], int] = {}
    for r in st.sent.values():
        key = (r.get("account") or "leadfinder", r.get("date"))
        out[key] = out.get(key, 0) + 1
    return out


def free_time(busy: list[datetime], start: datetime, rng=random) -> datetime:
    """Ближайшее время не раньше start, отстоящее от уже занятых хотя бы на паузу из GAP_SECONDS."""
    gap = timedelta(seconds=rng.uniform(*GAP_SECONDS))
    at = start
    while True:
        near = [t for t in busy if abs(t - at) < gap]
        if not near:
            return at
        at = max(near) + gap


def plan_slots(items: list[dict], accounts: list[str], counts: dict, now: datetime, days: int,
               limit: int, rng=random, occupied=None) -> list[tuple[datetime, str, dict]]:
    """Расписание: (время, аккаунт, лид). Дневной лимит достаётся лидам по порядку списка (лучшие
    первыми), а время каждому подбирается в окне его категории. Не больше limit в день на аккаунт,
    всего до 30 в день, между сообщениями одного аккаунта пауза GAP_SECONDS."""
    left = list(items)
    used = dict(counts)
    busy = {a: list((occupied or {}).get(a, [])) for a in accounts}
    slots: list[tuple[datetime, str, dict]] = []
    for day in range(days):
        date = now + timedelta(days=day)
        key = date.date().isoformat()
        booked=sum(n for (_,d),n in used.items() if d==key)
        for item in list(left):
            if booked>=30:
                break
            able = sorted((a for a in accounts if used.get((a, key), 0) < limit),
                          key=lambda a: used.get((a, key), 0))
            if not able:
                break
            start, end = rules.WINDOWS[item["category"]]
            # окно по местному времени заведения в тот же календарный день (Бишкек на час впереди Ташкента,
            # Кишинёв на 2–3 часа позади: ночью по Ташкенту там ещё вчера, поэтому дату берём ташкентскую)
            tz = rules.country_tz(item.get("country"), date)
            begin = datetime(date.year, date.month, date.day, start, tzinfo=tz).astimezone(date.tzinfo)
            finish = datetime(date.year, date.month, date.day, end, tzinfo=tz).astimezone(date.tzinfo)
            first = max(begin + timedelta(seconds=rng.uniform(0, 300)), now + timedelta(minutes=5))
            for acc in able:
                at = free_time(busy[acc], first, rng)
                if at < finish and at.date() == date.date():
                    booked+=1
                    slots.append((at, acc, item))
                    busy[acc].append(at)
                    used[(acc, key)] = used.get((acc, key), 0) + 1
                    left.remove(item)
                    break
    return sorted(slots, key=lambda s: s[0])


def sender_session(account: str) -> str:
    """Основной аккаунт рассылает через копию входа outreach, остальные через свой вход."""
    return "outreach" if account == "leadfinder" else account


def booked_times(st):
    busy = {}
    for r in st.sent.values():
        if r.get("at"):
            busy.setdefault(r.get("account") or "leadfinder", []).append(datetime.fromisoformat(r["at"]))
    return busy


def save_funnel(st, stats, items, day, limit):
    key = day.isoformat()
    sent = [r for r in st.sent.values() if r.get("date") == key]
    failed = [r for r in st.failed.values() if r.get("date") == key]
    numbers = dict(day=key, limit=limit, scheduled=len(sent), reserve=sum(bool(r.get("reserve")) for r in sent),
                   missing=sum(r.get("reason") == "нет такого человека" for r in failed),
                   other_failures=sum(r.get("reason") != "нет такого человека" for r in failed),
                   skipped=sum(r.get("date")==key for r in st.skipped.values()),
                   candidates=len(items), previous=sum(bool(i.get("reserve")) for i in items),
                   language=stats.get("not_russian",0), off_topic=stats.get("off_topic",0),
                   no_username=stats.get("no_contact",0), leads=stats.get("leads",0))
    fsutil.write_text_atomic(DATA / "funnel.json",json.dumps(numbers))


async def cmd_schedule(args) -> None:
    state = finder.State(DATA / "state.json").load()
    st = OutreachState(DATA / "outreach.json").load()
    items, stats = _args_plan(args, state, st)
    st.daily_limit=args.daily_limit
    items = sorted(items + stats["phone_only"], key=lambda x: x.get("reserve",False))
    accounts = finder.session_names(args.accounts)
    now = datetime.now(rules.TASHKENT)
    for acc in list(accounts):                   # аккаунту на паузе лидов не отдаём: они достанутся другим дням
        until = st.paused_until(acc, now)
        if until:
            log.warning("Аккаунт %s на паузе после ограничения Telegram до %s. Снять раньше: python outreach.py resume",
                        acc, until)
            accounts.remove(acc)
    counts=account_counts(st)
    if os.getenv("LF_EPOCH") and args.send:
        import cloud_store
        with cloud_store.connect() as db:
            reserved=db.execute("""SELECT day,count(*) FROM lf_greeting_budget WHERE day>=%s
                AND day<%s GROUP BY day""",(now.date(),now.date()+timedelta(days=args.days)))
            for day,n in reserved:
                counts["unconfirmed",day.isoformat()]=max(0,n-st.sent_on(day.isoformat()))
    slots = plan_slots(items, accounts, counts, now, args.days, args.daily_limit,
                       occupied=booked_times(st))
    log.info("Русскоязычных в очереди: %d (отсеяно не на русском: %d). В расписание на %d дн.: %d",
             len(items), stats["not_russian"], args.days, len(slots))
    for at, acc, item in slots:
        log.info("  %s %s -> %s (%s)", at.strftime("%d.%m %H:%M"), acc, contact_label(item), item["venue"])
    if not args.send:
        log.info("Это только расписание. Чтобы поставить сообщения в отложенные, добавьте --send.")
        return
    total = 0
    attempted = {item["id"] for _, _, item in slots}
    save_funnel(st, stats, items, now.date(), args.daily_limit)
    broken: list[str] = []                       # аккаунты, у которых что-то сломано: вход или сеть Telegram
    for acc in accounts:
        mine = [(at, item) for at, a, item in slots if a == acc]
        if not mine:
            continue
        client = finder.make_client(sender_session(acc))
        await client.connect()
        try:
            if not await client.is_user_authorized():
                log.warning("Вход %s не выполнен, пропускаю", acc)
                broken.append(acc)
                continue
            failures = 0
            while mine:
                at, item = mine.pop(0)
                day = at.date()
                if account_counts(st).get((acc,day.isoformat()),0) >= args.daily_limit:
                    continue
                before = st.blocked_date
                for _attempt in range(2):          # после короткого FloodWait пробуем того же ещё раз
                    current = datetime.now(rules.TASHKENT)
                    if at < current + timedelta(minutes=2):
                        busy = booked_times(st).get(acc,[]) + [t for t,_ in mine]
                        at = free_time(busy,current+timedelta(minutes=2))
                    local = at.astimezone(rules.country_tz(item.get("country"),at))
                    start, end = rules.WINDOWS[item["category"]]
                    if at.date()!=day or not start <= local.hour < end:
                        status = "expired"
                        break
                    status = await deliver(client, item, st, datetime.now(rules.TASHKENT), at=at, account=acc)
                    if status != "retry":
                        break
                if status in ("blocked", "auth"):
                    st.blocked_date = before      # ограничили этот аккаунт, остальные продолжают
                    if status == "auth":
                        broken.append(acc)
                    else:
                        log.warning("Аккаунт %s ограничен Telegram, его расписание остановлено", acc)
                    break
                st.save()
                total += status == "sent"
                if status in ("failed", "skipped", "expired") and args.days==1:
                    excluded = attempted | st.done_ids()
                    remaining = [x for x in items if x["id"] not in excluded]
                    busy = booked_times(st)
                    busy.setdefault(acc,[]).extend(t for t,_ in mine)
                    current = datetime.now(rules.TASHKENT)
                    if current.date() == now.date():
                        counts = account_counts(st)
                        key = (acc,day.isoformat())
                        counts[key] = counts.get(key,0)+len(mine)
                        extra = plan_slots(remaining,[acc],counts,current,1,args.daily_limit,occupied=busy)
                        if extra:
                            t,_,replacement = extra[0]
                            attempted.add(replacement["id"])
                            mine.append((t,replacement))
                failures = failures + 1 if status == "error" else 0
                if failures >= MAX_ERRORS_IN_A_ROW:
                    log.warning("Аккаунт %s: %d сбоев Telegram подряд, останавливаюсь", acc, failures)
                    broken.append(acc)
                    break
                await sleep(random.uniform(15, 40))   # не ставим всё залпом
        finally:
            st.save()
            await client.disconnect()
    save_funnel(st, stats, items, now.date(), args.daily_limit)
    log.info("Поставлено в отложенные: %d", total)
    if os.getenv("LF_EPOCH") and not broken:
        try:
            import inspections
            await asyncio.to_thread(inspections.prepare,state.candidates,st,load_skip())
        except Exception as exc:
            log.warning("Проверка дополнительных источников отложена (%s)",type(exc).__name__)
    if broken and not total:                      # пусть автопилот увидит неудачу, повторит и предупредит
        sys.exit(f"Приветствия не поставлены, проверьте вход и связь: {', '.join(broken)}")


# ---------------------------------------------------------------- команды

def _args_plan(args, state: finder.State, st: OutreachState):
    cities = finder.resolve_cities(args.cities)
    niches = finder.resolve_niches(args.niches, [])
    now = datetime.now(rules.TASHKENT)
    if getattr(state,"layer",None) and os.getenv("LF_EPOCH"):
        import working_state, cloud_store
        working_state.supplement(state, os.getenv("LF_SEARCH_DAY") or now.date().isoformat(), cloud_store)
    items, stats = build_plan(state.candidates, niches, cities, args.top, now,
                              skip=load_skip(), done=st.done_recipients())
    # второй номер или юзер того же заведения: ему уже писали, узнаём по названию
    greeted = {shorten_name(r.get("venue") or "").lower() for r in st.sent.values()}
    seen: set[str] = set(greeted)

    def fresh(rows: list[dict]) -> list[dict]:
        out = []
        for it in rows:
            if it["id"] in excluded:
                continue
            name = shorten_name(it.get("venue") or "").lower()
            if name not in seen:
                seen.add(name)
                out.append(it)
        return out

    excluded = st.done_ids()
    ordered = fresh(sorted(items + stats["phone_only"], key=lambda x: x.get("reserve",False)))
    items = [x for x in ordered if x["recipients"]]
    stats["phone_only"] = [x for x in ordered if not x["recipients"]]
    return items, stats


SAVED_CHUNK = 3800                 # лимит Telegram 4096 знаков на сообщение, берём с запасом


def shorten_name(name: str, words: int = 3) -> str:
    """Название заведения до трёх слов: без эмодзи, кавычек и разделителей вроде «|»."""
    cleaned = re.sub(r"[^\w'’ʻʼ`\s]", " ", name or "")
    short = " ".join(cleaned.replace("_", " ").split()[:words])
    return short or "без названия"


def clean_phone(phone: str) -> str:
    """Номер полностью слитно: +998901234567, без пробелов и скобок."""
    digits = re.sub(r"\D", "", phone or "")
    return "+" + digits if digits else ""


def what_they_do(item: dict) -> str:
    """Пояснение к строке списка: категория и начало описания канала, чтобы было видно, чем занимается клиент."""
    about = (item.get("about") or "").strip()
    if not about:
        return ""
    return f" — {rules.CATEGORY_RU.get(item.get('category'), 'заведение')}: {about[:90]}"


def saved_line(item: dict) -> str:
    """Одна строка списка: «Название заведения (до 3 слов) — @юзер — чем занимается»."""
    users = ", ".join("@" + u.lstrip("@") for u in item["recipients"])
    return f"{shorten_name(item.get('venue') or '')} — {users}{where(item)}{what_they_do(item)}"


def where(item: dict) -> str:
    """Для заведений не из Узбекистана: флаг и город, чтобы сразу было видно, откуда клиент."""
    country = item.get("country") or "uz"
    if country == "uz":
        return ""
    city = config.CITIES.get(item.get("city") or "", {}).get("name", "")
    return f" — {config.COUNTRIES.get(country, {}).get('flag', '')} {city}".rstrip()


def phone_line(item: dict) -> str:
    """Строка для заведений без юзера: «Название — +998901234567 — чем занимается»."""
    return f"{shorten_name(item.get('venue') or '')} — {', '.join(item['phones'])}{where(item)}{what_they_do(item)}"


def saved_messages(lines: list[str], limit: int = SAVED_CHUNK) -> list[str]:
    """Склеивает строки столбиком в сообщения не длиннее limit, не разрывая строку."""
    out: list[str] = []
    cur = ""
    for line in lines:
        line = line[:limit]
        if cur and len(cur) + 1 + len(line) > limit:
            out.append(cur)
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur:
        out.append(cur)
    return out


def search_note(path: Path) -> str:
    """Шапка списков: какой аккаунт закончил поиск. Пусто, если это неизвестно."""
    if not path.exists():
        return ""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return ""                                 # испорченная пометка не должна ронять список
    names = ["основной аккаунт" if n == "leadfinder" else n for n in raw.get("accounts", [])]
    if not names:
        return ""
    return f"{', '.join(names)} успешно {'закончил' if len(names) == 1 else 'закончили'} поиск"


async def send_to_saved(client, items: list[dict], st: OutreachState, resend: bool = False,
                        phone_items: list[dict] | None = None, header: str = "") -> int:
    """Отправляет списки в «Избранное» (чат с самим собой): сначала с юзером, затем только с телефоном.
    Только новые лиды, которых там ещё не было."""
    fresh = [it for it in items if resend or it["id"] not in st.saved]
    fresh_tel = [it for it in phone_items or [] if resend or it["id"] not in st.saved]
    if not fresh and not fresh_tel:
        log.info("В «Избранное» отправлять нечего: все лиды из плана уже там (--resend чтобы повторить).")
        return 0
    chunks: list[str] = []
    if fresh:
        chunks += saved_messages([f"Юзер для связи ({len(fresh)}):"] + [saved_line(it) for it in fresh])
    if fresh_tel:
        chunks += saved_messages([f"Только телефон ({len(fresh_tel)}):"] + [phone_line(it) for it in fresh_tel])
    fresh = fresh + fresh_tel
    if header:
        chunks = [f"{header}\n{text}" for text in chunks]
    for i, text in enumerate(chunks, 1):
        while True:
            try:
                await client.send_message("me", text, link_preview=False)
                break
            except errors.FloodWaitError as e:
                if int(e.seconds) > MAX_FLOOD_WAIT:
                    log.warning("Telegram просит подождать %s с, остановился", e.seconds)
                    return 0
                await sleep(int(e.seconds) + 2)
        if i < len(chunks):
            await sleep(1.5)
    for it in fresh:
        st.saved[it["id"]] = datetime.now(rules.TASHKENT).date().isoformat()
    st.save()
    log.info("В «Избранное» отправлено заведений: %d (сообщений: %d)", len(fresh), len(chunks))
    return len(fresh)


def print_plan(items: list[dict], stats: dict, st: OutreachState, csv: bool = False) -> None:
    rows = decorate(items, st.counters)
    if csv:
        report.write_csv(OUT / "outreach_plan.csv", rows, PLAN_COLUMNS)
    by_cat: dict[str, int] = {}
    for r in rows:
        by_cat[r["category_ru"]] = by_cat.get(r["category_ru"], 0) + 1
    log.info("В плане приветствий: %d (лидов %d, без живого контакта %d, личных аккаунтов %d)",
             len(rows), stats["leads"], stats["no_contact"], stats["accounts"])
    for cat, n in sorted(by_cat.items(), key=lambda kv: -kv[1]):
        log.info("  %s: %d", cat, n)
    for r in rows[:15]:
        log.info("  %s -> %s | %s | %s | «%s»", r["venue"], contact_label(r), r["category_ru"], r["window"], r["example"])
    if csv:
        log.info("Полный план: %s", OUT / "outreach_plan.csv")


async def cmd_login(_args) -> None:
    client = finder.make_client("outreach")
    await client.start()
    me = await client.get_me()
    log.info("Вход выполнен: %s. Приветствия будут уходить от этого аккаунта.",
             " ".join(x for x in [me.first_name, me.last_name] if x) or "без имени")
    await client.disconnect()


async def publish(client, directory, state, header, chunks, ids, day):
    from cloud_guard import guard
    from fsutil import write_text_atomic
    from channel_report import destination
    chat = await destination(client)
    path = directory / "channel_delivery.json"
    queue = json.loads(path.read_text("utf8")) if path.exists() else {}
    if queue.get("day") != day:
        queue = dict(day=day, channel=chat.id, parts=[header]+chunks, ids=ids, sent=0)
        write_text_atomic(path, json.dumps(queue,ensure_ascii=False))
    if queue["channel"] != chat.id:
        raise ValueError("Channel changed during publication")
    parts = queue["parts"]
    while queue["sent"] < len(parts):
        i = queue["sent"]
        marker = f'#LF_{day.replace("-", "")}_{i+1}_{len(parts)}'
        message = marker+"\n"+parts[i]
        if queue.get("retry_at",0) > datetime.now(rules.TASHKENT).timestamp():
            raise RuntimeError("Report channel cooldown")
        guard()
        if queue.get("pending") == i:
            recent = await client.get_messages(chat,limit=100)
            if not any((m.raw_text or "").strip() == message.strip() for m in recent):
                raise RuntimeError("Unconfirmed report delivery, review before retry")
        else:
            queue["pending"] = i
            write_text_atomic(path, json.dumps(queue,ensure_ascii=False))
            try:
                await client.send_message(chat,message,parse_mode=None,link_preview=False)
            except errors.FloodWaitError as exc:
                queue.pop("pending")
                queue["retry_at"] = datetime.now(rules.TASHKENT).timestamp()+exc.seconds+2
                write_text_atomic(path, json.dumps(queue,ensure_ascii=False))
                raise
        queue.pop("pending",None)
        queue["sent"] += 1
        write_text_atomic(path, json.dumps(queue,ensure_ascii=False))
    for key in queue["ids"]:
        state.saved[key] = day
    state.save()
    return len(queue["ids"])

async def cmd_plan(args) -> None:
    state = finder.State(DATA / "state.json").load()
    st = OutreachState(DATA / "outreach.json").load()
    items, stats = _args_plan(args, state, st)
    print_plan(items + stats["phone_only"], stats, st, csv=args.csv)
    if args.no_saved:
        return
    client = finder.make_client("outreach")
    await client.connect()
    try:
        if not await client.is_user_authorized():
            sys.exit("Сначала выполните вход: python outreach.py login")
        import os, channel_report
        day = os.environ.get("LF_SEARCH_DAY") or datetime.now(rules.TASHKENT).date().isoformat()
        result = json.loads((DATA / "last_search.json").read_text("utf8"))
        fresh = [it for it in items if args.resend or it["id"] not in st.saved]
        phones = [it for it in stats["phone_only"] if args.resend or it["id"] not in st.saved]
        if os.getenv("LF_EPOCH"):
            import metrics
            await asyncio.to_thread(metrics.save_batch,"found",fresh+phones,day)
        header = channel_report.summary(result, day, len(fresh), len(phones))
        chunks = []
        if fresh:
            chunks += saved_messages(["Юзер для связи"] + [saved_line(it) for it in fresh], limit=1900)
        if phones:
            chunks += saved_messages(["Только телефон"] + [phone_line(it) for it in phones], limit=1900)
        count = await publish(client, DATA, st, header, chunks,
                                             [it["id"] for it in fresh+phones], day)
        log.info("В канал отправлено заведений: %d", count)
    finally:
        st.save()
        await client.disconnect()


async def reconnect(client, wait: float = 60) -> None:
    """После сна ноутбука сеть появляется не сразу: пробуем снова, а не зависаем и не падаем."""
    while True:
        try:
            await asyncio.wait_for(client.connect(), wait)
            return
        except (OSError, asyncio.TimeoutError) as e:
            log.warning("Нет связи с Telegram (%s), пробую снова через минуту", type(e).__name__)
            await sleep(wait)


async def cmd_run(args) -> None:
    state = finder.State(DATA / "state.json").load()
    st = OutreachState(DATA / "outreach.json").load()
    items, stats = _args_plan(args, state, st)
    items = items + stats["phone_only"]                  # заведения без юзера: пишем по номеру телефона
    print_plan(items, stats, st, csv=args.csv)
    if not args.send:
        log.info("Это только план. Чтобы начать отправку, добавьте --send (лимит в день: %d).", args.daily_limit)
        return
    client = finder.make_client("outreach")
    await client.connect()

    async def idle(seconds: float) -> None:
        """В долгих паузах отключаемся от Telegram, чтобы не мешать другим программам с этим же входом."""
        if seconds > 120:
            await client.disconnect()
            await sleep(seconds)
            await reconnect(client)
        else:
            await sleep(seconds)

    try:
        if not await client.is_user_authorized():
            sys.exit("Сначала выполните вход: python outreach.py login")
        log.info("Отправка включена. Не больше %d в день, окна по времени Ташкента. Остановить: Ctrl+C.", args.daily_limit)
        await run_loop(client, items, st, args.daily_limit, sleep_fn=idle)
    finally:
        st.save()
        await client.disconnect()


async def cmd_resume(_args) -> None:
    st = OutreachState(DATA / "outreach.json").load()
    if not st.cooldown and not st.blocked_date:
        log.info("Пауз нет.")
        return
    log.info("Снимаю паузы: %s", ", ".join(f"{a} до {d}" for a, d in st.cooldown.items()) or st.blocked_date)
    st.cooldown, st.blocked_date = {}, None
    st.save(lift_pauses=True)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Приветствия потенциальным клиентам по расписанию")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("login", help="войти аккаунтом, с которого пойдут приветствия")
    sub.add_parser("resume", help="снять паузу после ограничения Telegram (сначала проверьте @SpamBot)")
    for name, helptext in (("plan", "показать план, ничего не отправляя"), ("run", "отправлять по расписанию"),
                           ("schedule", "поставить приветствия в отложенные сообщения Telegram")):
        sp = sub.add_parser(name, help=helptext)
        sp.add_argument("--cities", default="default")
        sp.add_argument("--niches", default=",".join(config.DEFAULT_NICHES))
        sp.add_argument("--top", type=int, default=100)
        sp.add_argument("--csv", action="store_true", help="дополнительно записать out/outreach_plan.csv")
        if name == "plan":
            sp.add_argument("--no-saved", action="store_true", help="не отправлять список в «Избранное»")
            sp.add_argument("--resend", action="store_true", help="отправить в «Избранное» весь список заново")
        if name == "schedule":
            sp.add_argument("--accounts", default="leadfinder", help="с каких аккаунтов писать, через запятую")
            sp.add_argument("--days", type=int, default=1, help="на сколько дней вперёд расставить")
        if name in ("run", "schedule"):
            sp.add_argument("--send", action="store_true", help="действительно отправлять")
            sp.add_argument("--daily-limit", type=int, default=DEFAULT_DAILY_LIMIT)
    return p


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    finder.setup_logging()
    handler = {"login": cmd_login, "plan": cmd_plan, "run": cmd_run, "schedule": cmd_schedule,
               "resume": cmd_resume}[args.cmd]
    try:
        if args.cmd in ("run", "schedule") and args.send:
            lock = fsutil.acquire_lock(DATA / "send.lock")     # две рассылки разом напишут людям дважды
            if lock is None:
                sys.exit("Другая рассылка уже идёт. Дождитесь её конца.")
            with alerts.watch("Рассылка", DATA):
                asyncio.run(handler(args))
        else:
            asyncio.run(handler(args))
    except KeyboardInterrupt:
        log.info("Остановлено. Отправленное сохранено, повторный запуск продолжит с того же места.")


if __name__ == "__main__":
    main()
