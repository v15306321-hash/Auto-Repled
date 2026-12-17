"""Напоминание тем, кому отправили пример, а они молчат.

Через 2 дня после примера в окне 12:00–15:30 каждому уходит одно сообщение: в разное время,
с паузой между людьми. Заранее в отложенные не ставим: клиент мог ответить за это время,
поэтому прямо перед отправкой чат читается ещё раз. Нужно, чтобы ноутбук был включён.
Пишет только с основного аккаунта и только тем, кому пример ушёл из нашего диалога.
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import re
from datetime import datetime, timedelta
from pathlib import Path

from telethon import errors, functions

import outreach_rules as rules
from fsutil import write_text_atomic

log = logging.getLogger("leadfinder")

WAIT_DAYS = 2
WINDOW = (12 * 60, 15 * 60 + 30)           # минуты от полуночи: с 12:00 до 15:30
MIN_GAP = timedelta(minutes=6)             # между двумя напоминаниями не меньше
HORIZON = timedelta(minutes=16)            # ждём в этом запуске тех, чей час наступит скоро
LATE = timedelta(minutes=20)               # опоздали больше: назначаем новое время
MARK = "Если вы ещё не забыли про моё предложение"
TEXT = ("Добрый день{name}. " + MARK + " то для следующего этапа мне нужен ваш ответ: "
        "Будем ли мы продвигать {thing} вперёд.")
SAMPLE = re.compile(r"t\.me/avenuedigital|вот пример нашей работы|кейс\s*№", re.I)
# и это напоминание, и то, что раньше слал сам автоответчик («Не забыли про моё предложение?»)
REMINDED = re.compile(r"забыли про мо[её] предложение", re.I)

# Что не бывает именем, если клиент написал одно слово
NOT_NAMES = {
    "здравствуйте", "здраствуйте", "здравствуй", "добрый", "доброе", "доброго", "привет", "приветствую",
    "спасибо", "благодарим", "благодарю", "хорошо", "отлично", "понятно", "конечно", "передали",
    "передала", "передам", "передал", "менеджер", "администратор", "хостес", "директор", "взаимно",
    "обращайтесь", "слушаю", "слушаем", "ассалому", "салам", "салом", "нет", "да", "ок", "окей",
    "мы", "вы", "ваше", "ваш", "если", "как", "что", "кто", "чем", "это", "всего", "всем", "пишите",
    "аха", "ага", "угу", "ладно", "ясно", "ну", "так", "вот", "тут", "там", "тогда", "сейчас", "можно",
}


def local(dt: datetime) -> datetime:
    return dt.astimezone(rules.TASHKENT)


def sample_time(messages: list[tuple[bool, str, datetime]]) -> datetime | None:
    """Когда мы первый раз отправили пример (messages: наше ли, текст, время; от старых к новым)."""
    for ours, text, at in messages:
        if ours and SAMPLE.search(text or ""):
            return at
    return None


def is_silent(messages: list[tuple[bool, str, datetime]], sample_at: datetime) -> bool:
    return not any(not ours and at > sample_at for ours, _, at in messages)


def already_followed(messages: list[tuple[bool, str, datetime]]) -> bool:
    return any(ours and REMINDED.search(text or "") for ours, text, _ in messages)


def due_date(sample_at: datetime):
    return local(sample_at).date() + timedelta(days=WAIT_DAYS)


def extract_name(texts: list[str]) -> str:
    """Имя человека из его ответов: «меня зовут Анна», «Это Анна», просто «Анна». Не нашли — пусто."""
    for raw in texts[:10]:
        t = " ".join((raw or "").split())
        m = re.search(r"(?<!\w)(?i:меня зовут|мен[яи]\s+зовут|я|это)\s+([А-ЯЁ][а-яё]{2,14})\b", t)
        if m and m.group(1).lower() not in NOT_NAMES:
            return m.group(1)
        words = re.findall(r"[A-Za-zА-Яа-яЁё]+", t)
        if 1 <= len(words) <= 2 and len(t) <= 28 and not t.endswith("?") \
                and re.fullmatch(r"[А-ЯЁ][а-яё]{2,14}", words[0]) and words[0].lower() not in NOT_NAMES \
                and (len(words) == 1 or words[1].lower() in NOT_NAMES or words[1].lower() in
                     {"менеджер", "администратор", "хостес"}):
            return words[0]
        m = re.match(r"^([А-ЯЁ][а-яё]{2,14})\s+(?:Чем|чем|Что|Слушаю)\b", t)
        if m and m.group(1).lower() not in NOT_NAMES:
            return m.group(1)
    return ""


_BY_NAME = [
    (r"кофейн|coffee?\b|кофе\b|qahva", "вашу кофейню"),
    (r"пекарн|bakery|кондитерск", "вашу пекарню"),
    (r"чайхан|choyxona", "вашу чайхану"),
    (r"бистро|bistro", "ваше бистро"),
    (r"кафе|cafe|kafe|oshxona|ошхона", "ваше кафе"),
    (r"ресторан|restor|restaur|brasserie|grill|steak", "ваш ресторан"),
    (r"\bбар\b|\bbar\b|\bpub\b|паб\b", "ваш бар"),
    (r"суши|sushi|wok|вок\b", "ваш ресторан"),
]
_BY_CATEGORY = {
    "coffee": "вашу кофейню", "asian": "ваш ресторан", "bar": "ваше заведение", "national": "ваше заведение",
    "restaurant": "ваше заведение", "clothes": "ваш магазин", "phones": "ваш магазин",
    "dental": "вашу стоматологию", "fitness": "ваш фитнес-клуб", "beauty": "ваш салон красоты",
}


def business_phrase(category: str | None, venue: str) -> str:
    """«ваш ресторан», «ваше кафе», «вашу кофейню»: тип бизнеса в винительном падеже."""
    if category in ("clothes", "phones", "dental", "fitness", "beauty"):
        return _BY_CATEGORY[category]
    for rx, phrase in _BY_NAME:
        if re.search(rx, venue or "", re.I):
            return phrase
    return _BY_CATEGORY.get(category or "", "ваше заведение")


def build_text(name: str, thing: str) -> str:
    return TEXT.format(name=(" " + name) if name else "", thing=thing)


def assign_slots(due: list, now: datetime, taken: list[datetime], rng=random) -> list[datetime]:
    """По времени на каждого. due: самые ранние даты, когда можно писать (в порядке очереди).
    Окно 12:00–15:30, между сообщениями не меньше MIN_GAP; не влезло — на следующий день."""
    taken = list(taken)
    out = []
    for first in due:
        day = max(first, now.date())
        while True:
            begin = datetime(day.year, day.month, day.day, tzinfo=rules.TASHKENT) + timedelta(minutes=WINDOW[0])
            end = datetime(day.year, day.month, day.day, tzinfo=rules.TASHKENT) + timedelta(minutes=WINDOW[1])
            t = max(begin + timedelta(seconds=rng.uniform(0, 240)), now + timedelta(minutes=2))
            while t <= end:
                clash = [x for x in taken if abs(x - t) < MIN_GAP]
                if not clash:
                    break
                t = max(clash) + MIN_GAP + timedelta(seconds=rng.uniform(0, 360))
            if t <= end:
                out.append(t)
                taken.append(t)
                break
            day += timedelta(days=1)
    return out


# ---------------------------------------------------------------- Telegram

def load(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"chats": {}}


def save(path: Path, data: dict) -> None:
    write_text_atomic(path, json.dumps(data, ensure_ascii=False, indent=1))


def read_overrides(path: Path) -> dict:
    """data/followup_names.json: {"id чата": "Имя"}; пустая строка — писать без имени."""
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


async def fresh(client, entity) -> list[tuple[bool, str, datetime]]:
    history = await client.get_messages(entity, limit=60)
    return [(bool(m.out), m.message or "", m.date) for m in reversed(history)]


async def process(client, dialogs: list, records: dict, extra_ids: set[int], data_dir: Path, apply: bool,
                  now: datetime | None = None, rng=random, sleep=asyncio.sleep, clock=None) -> list[dict]:
    """dialogs — чаты с людьми; records: {ник или телефон в нижнем регистре: запись из outreach.json}."""
    clock = clock or (lambda: datetime.now(rules.TASHKENT))
    now = now or clock()
    path = data_dir / "followups.json"
    state = load(path)
    chats = state["chats"]
    names = read_overrides(data_dir / "followup_names.json")
    plan: list[dict] = []

    # Раньше напоминания ставились в отложенные. Теперь так не делаем: снимаем, что осталось.
    for uid, v in chats.items():
        if v.get("status") == "scheduled":
            if apply:
                try:
                    await client(functions.messages.DeleteScheduledMessagesRequest(
                        peer=await client.get_input_entity(int(uid)), id=[v["msg_id"]]))
                    log.info("Снято отложенное напоминание: %s", v.get("venue"))
                except Exception as ex:
                    log.warning("Не удалось снять отложенное напоминание %s: %s", v.get("venue"), ex)
                    continue
                v["status"] = None
                v.pop("at", None)
                v.pop("msg_id", None)

    entities = {}
    for d in dialogs:
        e = d.entity
        uid = str(e.id)
        rec = records.get((e.username or "").lower()) or records.get("+" + (e.phone or "")) or {}
        if not rec and e.id not in extra_ids:
            continue
        info = chats.get(uid, {})
        if info.get("status") in ("done", "replied"):
            continue
        top = d.message.id if d.message else 0
        if info.get("top") != top:
            msgs = await fresh(client, e)
            await asyncio.sleep(0.3)
            sample_at = sample_time(msgs)
            info.update(top=top, sample_at=sample_at.isoformat() if sample_at else None,
                        followed=already_followed(msgs),
                        silent=bool(sample_at) and is_silent(msgs, sample_at),
                        name=extract_name([t for ours, t, _ in msgs if not ours]),
                        venue=rec.get("venue") or d.name, category=rec.get("category"))
        chats[uid] = info
        entities[uid] = e
        if info.get("followed"):
            info["status"] = "done"
            continue
        if not info.get("sample_at"):
            continue
        if not info["silent"]:
            info["status"] = "replied"
            continue
        first = due_date(datetime.fromisoformat(info["sample_at"]))
        planned = info.get("at") and info.get("status") == "planned"
        if planned and datetime.fromisoformat(info["at"]) >= now - LATE:
            slot = datetime.fromisoformat(info["at"])         # время уже назначено, оставляем
        else:
            slot = None
        name = names.get(uid, info.get("name", ""))
        plan.append({"uid": uid, "entity": e, "venue": info["venue"], "first": first, "at": slot,
                     "text": build_text(name, business_phrase(info.get("category"), info["venue"])),
                     "name": name, "sample_at": info["sample_at"]})

    keep = [p for p in plan if p["at"]]
    taken = [p["at"] for p in keep]
    new = sorted((p for p in plan if not p["at"]), key=lambda p: p["first"])
    for p, at in zip(new, assign_slots([p["first"] for p in new], now, taken, rng)):
        p["at"] = at
        chats[p["uid"]].update(status="planned", at=at.isoformat())
    plan = sorted(keep + new, key=lambda p: p["at"])
    for p in plan:
        log.info("Напоминание: %s в %s (пример был %s)\n    «%s»", p["venue"], p["at"].strftime("%d.%m %H:%M"),
                 local(datetime.fromisoformat(p["sample_at"])).strftime("%d.%m"), p["text"])
    if not apply:
        return plan
    save(path, state)

    # Отправка: ждём время каждого, перед отправкой читаем чат ещё раз
    if state.get("paused") == local(clock()).date().isoformat():
        log.info("Напоминания на сегодня остановлены после ограничения Telegram")
        return plan
    for p in plan:
        if p["at"] > clock() + HORIZON:
            break
        wait = (p["at"] - clock()).total_seconds()
        if wait > 0:
            await sleep(wait)
        info = chats[p["uid"]]
        try:
            msgs = await fresh(client, p["entity"])
            sample_at = sample_time(msgs)
            if already_followed(msgs):
                info["status"] = "done"
            elif not sample_at or not is_silent(msgs, sample_at):
                info["status"] = "replied"
                log.info("Клиент ответил, напоминание не нужно: %s", p["venue"])
            else:
                await client.send_message(p["entity"], p["text"])
                info.update(status="done", sent_at=clock().isoformat(), text=p["text"])
                log.info("Напоминание отправлено: %s", p["venue"])
        except (errors.FloodError, errors.PeerFloodError, errors.UnauthorizedError, errors.AuthKeyError) as ex:
            # беда аккаунта: не повторяем это каждые 15 минут
            state["paused"] = local(clock()).date().isoformat()
            log.warning("Telegram не даёт писать (%s), напоминания на сегодня остановлены", type(ex).__name__)
            save(path, state)
            break
        except (errors.BadRequestError, errors.ForbiddenError) as ex:
            # этому человеку написать нельзя (заблокировал, удалился): остальных это не должно задерживать
            info.update(status="done", error=type(ex).__name__)
            log.warning("Напоминание не отправить: %s (%s)", p["venue"], type(ex).__name__)
        except errors.RPCError as ex:
            log.warning("Сбой Telegram (%s), напомню позже: %s", type(ex).__name__, p["venue"])
        save(path, state)
    return plan
