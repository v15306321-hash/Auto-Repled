"""Manage only conversations with a verified scheduled greeting, never a personal chat."""
import asyncio
import re
from datetime import timedelta
from telethon import errors, types
import cloud_guard
import client_store as store

SAMPLE = re.compile(r"три сторонних сайта|three external sites|namuna uchun uchta|t\.me/avenuedigital/|вот пример нашей работы",re.I)
INTEREST = re.compile(r"нуж(?:ен|на|ны) (?:сайт|бот|лендинг)|хочу заказать|готов\w* обсудить|позвоните|как заказать|need a (?:website|bot)|sayt kerak",re.I)
NO = re.compile(r"не (?:надо|нужно|нужен|интересно|интересует|пишите)|неинтересно|нет[ ,]+спасибо|ker[ae]k? ?(?:e?mas)|керак ?эмас|not interested|no thanks",re.I)


def validate(rows,record,control):
    """rows in chronological order. Require the real beginning, also before every destructive action."""
    if not rows or control.get("manual") or control.get("closed"):
        return False
    first=rows[0]
    if not first.out or not store.matches(record,first.message,first.date):
        return False
    if control.get("greeting") not in (None,first.id):
        return False
    return all(not m.out or getattr(m,"via_business_bot_id",None)
               or (m.id==control.get("reminder") and m.message==store.REMINDER) for m in rows[1:])


def classify(rows,control):
    if control.get("refused"):
        return "Не лиды"
    replies=[m.message or "" for m in rows if not m.out]
    if (replies and NO.search(replies[-1])) or (control.get("stopped") and not control.get("qualified")):
        return "Не лиды"
    if control.get("qualified") or any(INTEREST.search(t) for t in replies):
        return "Лиды"
    if any(re.search(r"покажите|пришлите пример|можно пример|show me|namuna",t,re.I) for t in replies):
        return "Лиды"
    return "Не лиды"


def decision(rows,control,entity,now):
    if control.get("manual") or control.get("closed") or not rows:
        return ""
    if entity.deleted or control.get("blocked"):
        return "delete"
    if control.get("reminder"):
        if (rows[-1].id==control["reminder"] and rows[-1].out and rows[-1].message==store.REMINDER
                and not getattr(rows[-1],"reactions",None) and control.get("at")
                and now-control["at"]>=timedelta(days=30) and now-rows[-1].date>=timedelta(days=30)):
            return "delete"
        return ""
    if control.get("stopped") or control.get("qualified"):
        return ""
    samples=[m for m in rows if m.out and SAMPLE.search(m.message or "") and getattr(m,"via_business_bot_id",None)]
    if not samples:
        return ""
    last=samples[-1]
    after=[m for m in rows if m.id>=last.id]
    if any(not m.out or getattr(m,"reactions",None) or
           (m.id!=last.id and (not last.grouped_id or last.grouped_id!=m.grouped_id)) for m in after):
        return ""
    if timedelta(days=2)<=now-last.date<=timedelta(days=3) and 10<=now.hour<20:
        return "remind"
    return ""


async def history(client,entity):
    latest=list(await client.get_messages(entity,limit=121))
    if len(latest)>120:
        return []
    return list(reversed(latest))


async def act(client,owner,entity,record,key,control,rows,now,can_remind):
    action=decision(rows,control,entity,now)
    if not action or (action=="remind" and not can_remind):
        return ""
    fresh=await history(client,entity)
    if not validate(fresh,record,control) or decision(fresh,control,entity,now)!=action:
        return ""
    if await client.get_messages(entity,limit=1,scheduled=True):
        return ""
    if not await asyncio.to_thread(store.permitted,key):
        return ""
    cloud_guard.guard()
    if action=="delete":
        # Local history only. Never remove the other party's copy.
        if not isinstance(entity,types.User) or entity.bot or entity.is_self:
            return ""
        latest=await client.get_messages(entity,limit=1)
        if not latest or latest[0].id!=fresh[-1].id or getattr(latest[0],"reactions",None):
            return ""
        await client.delete_dialog(entity,revoke=False)
        await asyncio.to_thread(store.flag,key,"closed")
        return "deleted"
    if not await asyncio.to_thread(store.reserve_reminder,key):
        return ""
    try:
        sent=await client.send_message(entity,store.REMINDER)
    except errors.UserIsBlockedError:
        await asyncio.to_thread(store.flag,key,"blocked")
        return ""
    await asyncio.to_thread(store.reminded,key,sent.id,sent.date)
    return "sent"
