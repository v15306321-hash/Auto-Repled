"""Isolated, read-only LeadFinder worker for the Telegram Mini App."""
import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from telethon import TelegramClient
from telethon.sessions import StringSession

import analyze
import finder
import report


def connect(session):
    finder.load_env()
    return TelegramClient(session, int(os.environ["TG_API_ID"]), os.environ["TG_API_HASH"],
                          flood_sleep_threshold=90)


async def login():
    # Never print a live session into a hosting log or put it inside the checkout.
    path = Path.home() / ".leadfinder-mini-session"
    if path.exists():
        sys.exit(f"Файл уже существует: {path}")
    async with connect(StringSession()) as client:
        with open(path, "x", opener=lambda p, flags: os.open(p, flags, 0o600)) as f:
            f.write(client.session.save())
    print(f"Секрет LF_SESSION записан в {path}. Не публикуйте его.")


async def search(city, niche, limit, directory):
    state = finder.State(directory / "state.json")
    queries = finder.build_queries([city], [niche], max_queries=limit)
    client = connect(StringSession(os.environ["LF_SESSION"]))
    await client.connect()
    try:
        if not await client.is_user_authorized():
            sys.exit(3)
        await finder.discover(client, state, queries, with_accounts=False)
        await finder.enrich_pending(client, state, channel_limit=limit * 10, account_limit=0)
    finally:
        await client.disconnect()
    now = datetime.now(timezone.utc)
    rows = [analyze.analyze_channel(c, now, [niche]) for c in state.candidates.values()
            if c.get("enriched") and not c.get("error") and c.get("kind") == "channel"]
    leads = report.select_leads(rows, 100, [city])
    report.write_csv(directory / "leads.csv", leads, report.CHANNEL_COLUMNS)
    cards = [{k: row[k] for k in ("title", "handle", "subs", "posts_30d")} for row in leads]
    (directory / "result.json").write_text(json.dumps(dict(checked=len(rows), leads=cards)), "utf8")


if __name__ == "__main__":
    if sys.argv[1:] == ["login"]:
        asyncio.run(login())
    else:
        try:
            asyncio.run(search(sys.argv[1], sys.argv[2], int(sys.argv[3]), Path(sys.argv[4])))
        except finder.FloodTooLong:
            sys.exit(4)
