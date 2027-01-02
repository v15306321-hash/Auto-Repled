"""Daily, non-identifying counters for the cloud analyst. No model calls here."""
import asyncio
import json
import logging
from datetime import datetime, timedelta

import mailing_panel as mail

CLIENT_KEYS = ("new_chats", "msg_in", "replies", "failures", "leads", "orders", "paid",
               "price_views", "pay_views", "questions", "bot_users")
STATES = {"pending", "running", "wait", "retry", "done", "failed", "error", "budget"}
SOURCE_STATES = {"reserved", "already_reserved", "monthly_repeat", "reservation_error", "budget", "api_error", "telegram_wait", "telegram_error", "done"}


def numbers(row, keys):
    return {key: row[key] for key in keys if type(row.get(key)) is int and row[key] >= 0}


def aggregate(files, clients, now):
    """Backfill recorded activity only. Never invent past search results or zero days."""
    today = now.date().isoformat()
    recent = {(now.date()-timedelta(days=i)).isoformat() for i in range(90)}
    days = {today: {}}
    outreach = files["outreach.json"]
    for key, label in (("sent","scheduled"), ("skipped","skipped"), ("failed","failed")):
        for rec in outreach.get(key, {}).values():
            day = rec.get("date")
            if day not in recent:
                continue
            row = days.setdefault(day, {}).setdefault("outreach",
                dict(scheduled=0, skipped=0, failed=0, missing=0, existing_dialog=0, duplicate=0))
            row[label] += 1
            if key == "failed" and rec.get("reason") == "нет такого человека":
                row["missing"] += 1
            if key == "skipped":
                if rec.get("reason") == "уже есть переписка":
                    row["existing_dialog"] += 1
                if rec.get("reason") in ("уже стоит в отложенных","контакт зарезервирован"):
                    row["duplicate"] += 1
    for day in recent.intersection(clients):
        days.setdefault(day, {})["bot"] = numbers(clients[day], CLIENT_KEYS)
    report = mail.summarize(files, 1, now)
    current = days[today]
    current["sender_paused"] = outreach.get("cooldown", {}).get("leadfinder", "") > today
    current["pending_at_capture"] = report["pending"]
    current["scheduled"] = report["greetings"]
    current["followed"] = report["followed"]
    if report["day"] == today:
        current["steps"] = {k:v for k,v in report["steps"].items() if v in STATES}
    if report["searchDay"] == today:
        accounts = {}
        for row in report["rows"]:
            a = numbers(row, ("planned","done","channels","users"))
            if row["status"] in STATES:
                a["status"] = row["status"]
            accounts[row["name"]] = a
        current["accounts"] = accounts
        source = files.get("last_search.json", {}).get("2gis")
        if isinstance(source, dict) and source.get("status") in SOURCE_STATES:
            current["source_2gis"] = dict(numbers(source, ("requests", "lookup_attempts", "added")), status=source["status"])
    if report["channelDay"] == today:
        current["channel"] = numbers(report, ("parts","published","leads"))
    if report["funnel"] is not None:
        current["funnel"] = report["funnel"]
    check = files.get("organizer_check.json", {}).get("at")
    if check and mail.local(check).date() == now.date():
        current["check_errors"] = report["checkErrors"]
    return days


def collect(clients):
    from leadfinder import cloud_store
    files = mail.read_snapshot()
    now = datetime.now(mail.TZ)
    days = aggregate(files, clients, now)
    with cloud_store.connect() as db:
        db.execute("SET LOCAL statement_timeout = '10s'")
        with db.cursor() as cur:
            cur.executemany("""
              INSERT INTO public.lf_audit_daily AS a (day, metrics, captured_at)
              VALUES (%s, %s::jsonb, %s)
              ON CONFLICT (day) DO UPDATE SET metrics=a.metrics || excluded.metrics,
                captured_at=excluded.captured_at
              WHERE a.captured_at <= excluded.captured_at AND
                (a.metrics IS DISTINCT FROM (a.metrics || excluded.metrics)
                 OR a.day = (excluded.captured_at AT TIME ZONE 'Asia/Tashkent')::date)
            """, [(day,json.dumps(days[day]),now) for day in sorted(days)])
    logging.info("LF audit counters saved %s", now.date())


async def run(memory):
    # One snapshot at boot, then evenings. Retry transient outages without blocking Telegram.
    last = None
    while True:
        now = datetime.now(mail.TZ)
        slot = (now.date(), now.hour)
        delay = 300
        if last is None or (now.hour in (20,21,22,23) and last != slot):
            try:
                clients = {k:numbers(v, CLIENT_KEYS) for k,v in memory.get("client_stats",{}).items()}
                await asyncio.to_thread(collect, clients)
                last = slot
            except Exception as exc:
                logging.warning("LF audit unavailable (%s)", type(exc).__name__)
                delay = 600
        await asyncio.sleep(delay)
