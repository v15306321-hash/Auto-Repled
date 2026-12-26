"""Read only small reporting files. Never return contacts or message bodies."""
import asyncio
import hashlib
import json
import time
import zlib
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=5))
ACCOUNTS = ("leadfinder", "acc2", "acc3", "acc4")
FILES = ("funnel.json", "autopilot.json", "outreach.json", "followups.json", "last_search.json",
         "organizer_check.json", "channel_delivery.json")
_lock = asyncio.Lock()
_cache = None


def read_snapshot():
    from leadfinder import cloud_store as store
    with store.connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        sid, raw = db.execute("SELECT id,manifest FROM lf_snapshot WHERE active").fetchone()
        manifest = json.loads(store.unpack(sid, "manifest", raw))
        buffers = {k: bytearray() for k in FILES if k in manifest}
        for key, body in db.execute("""SELECT name,body FROM lf_blob WHERE snapshot=%s
                AND split_part(name,':',1)=ANY(%s) ORDER BY name""", (sid, list(FILES))):
            store.quota.record("reports",len(body)*2)
            buffers[key.split(":")[0]].extend(zlib.decompress(store.unpack(sid, key, body)))
        for name, buf in buffers.items():
            if hashlib.sha256(buf).hexdigest() != manifest[name]:
                raise ValueError("Incomplete snapshot")
    return {k:json.loads(v) for k,v in buffers.items()}


def local(value):
    return datetime.fromisoformat(value).astimezone(TZ)


def stamp(value):
    return local(value).strftime("%d.%m %H:%M") if value else None


def summarize(files, days, now):
    outreach = files["outreach.json"]
    pilot = files["autopilot.json"]
    search = files.get("last_search.json", {})
    delivery = files.get("channel_delivery.json", {})
    check = files.get("organizer_check.json", {})
    start = (now.date() - timedelta(days=days-1)).isoformat() if days else ""
    def inside(date):
        return bool(date) and start <= date <= now.date().isoformat()
    def count(key):
        return sum(inside(r.get("date")) for r in outreach.get(key, {}).values())
    sent = [r for r in outreach["sent"].values() if inside(r.get("date"))]
    future = [local(r["at"]) for r in sent if r.get("scheduled") and local(r["at"]) > now]
    reminders = files.get("followups.json", {}).get("chats", {}).values()
    followed = sum(inside(local(r["sent_at"]).date().isoformat()) for r in reminders if r.get("sent_at"))
    rows = []
    for name in ACCOUNTS:
        row = search.get("rows", {}).get(name, {})
        rows.append(dict(name=name, greetings=sum((r.get("account") or "leadfinder")==name for r in sent),
                         done=row.get("done"), planned=row.get("planned"), channels=row.get("channels"),
                         users=row.get("users"), until=stamp(row.get("until")), status=row.get("status")))
    funnel = files.get("funnel.json", {})
    today = now.date().isoformat()
    daily = [r for r in outreach["sent"].values() if r.get("date")==today]
    summary = None
    if funnel.get("day")==today:
        summary = {k:funnel[k] for k in ("limit","language","off_topic","no_username","missing",
                    "other_failures","previous","candidates","leads","skipped") if type(funnel.get(k)) is int}
        summary.update(scheduled=len(daily), reserve=sum(bool(r.get("reserve")) for r in daily))
    return dict(funnel=summary, asOf=stamp(now.isoformat()), day=pilot["day"],
                steps={k:pilot["stages"].get(k,{}).get("status","pending") for k in ("search","plan","schedule")},
                greetings=len(sent), pending=len(future), immediate=sum(not r.get("scheduled") for r in sent),
                next=min(future).strftime("%d.%m %H:%M") if future else None,
                skipped=count("skipped"), failed=count("failed"), followed=followed,
                lastCheck=stamp(check.get("at")), checkErrors=len(check.get("failed",[])),
                rows=rows, searchDay=search.get("day"), refresh=search.get("refresh"),
                channelDay=delivery.get("day"), published=delivery.get("sent",0),
                parts=len(delivery.get("parts",[])), leads=len(delivery.get("ids",[])))


async def report(days):
    global _cache
    async with _lock:
        if not _cache or time.monotonic() >= _cache[0]:
            files = await asyncio.to_thread(read_snapshot)
            now = datetime.now(TZ)
            _cache = time.monotonic()+45, {d:summarize(files,d,now) for d in (0,1,7,30)}
        return _cache[1][days]
