"""Never archive a current lead. Only old post bodies go out of the hot snapshot."""
from datetime import datetime, timezone, timedelta
import hashlib
import json
import logging
import os
import re
import zlib

if __package__:
    from . import cloud_store as cloud, quota, config
else:
    import cloud_store as cloud
    import quota, config

MAX_BATCH=64
MAX_BYTES=320000

def old_posts(row,now):
    if (row.get("kind")!="channel" or not row.get("enriched") or row.get("error")
            or row.get("archive") or row.get("found_day")==quota.today()):
        return
    posts=row.get("msgs")
    if not posts:
        return
    try:
        dates=[datetime.fromisoformat(m["date"]) for m in posts]
        if max(dates)>=now-timedelta(days=max(90,config.WEAK_MAX_AGE_DAYS+1,config.LIVE_MAX_AGE_DAYS+1)):
            return
    except (KeyError,TypeError,ValueError):
        return
    return posts


def encode(sid,key,posts):
    raw=json.dumps([key,posts],ensure_ascii=False,separators=(",",":")).encode()
    tag=hashlib.sha256(raw).hexdigest()
    return tag,cloud.seal(sid,"history:"+tag,zlib.compress(raw,3))


def decode(sid,key,tag,body):
    raw=zlib.decompress(cloud.unpack(sid,"history:"+tag,body))
    stored,posts=json.loads(raw)
    if hashlib.sha256(raw).hexdigest()!=tag or key!=stored or not isinstance(posts,list):
        raise ValueError("History mismatch")
    return posts


def expand(db,sid,records):
    """Reconstruct archived posts for export/rollback, in bounded batches."""
    refs={c["archive"]:key for key,c in records.items() if c.get("archive")}
    if not refs:
        return {}
    rows=db.execute("SELECT tag,body FROM lf_history WHERE snapshot=%s AND tag=ANY(%s)",
                    (sid,list(refs))).fetchall()
    if len(rows)!=len(refs):
        raise ValueError("Incomplete archive")
    quota.record("snapshot",sum(len(b)+96 for _,b in rows))
    return {refs[t]:decode(sid,refs[t],t,b) for t,b in rows}


def compact(state):
    if not os.getenv("LF_RUNTIME") or os.getenv("LF_ARCHIVE")=="off" or quota.search_full():
        return 0
    if quota.marker("archived")==quota.today():
        return 0
    # An interrupted transaction must leave every original body in the working file.
    quota.marker("archived",quota.today())
    sid,epoch=cloud.identity()
    pending={}
    size=0
    now=datetime.now(timezone.utc)
    for key,row in state.candidates.items():
        posts=old_posts(row,now)
        if not posts:
            continue
        tag,body=encode(sid,key,posts)
        if len(body)>MAX_BYTES:
            continue
        if size+len(body)>MAX_BYTES:
            break
        pending[key]=(tag,body)
        size+=len(body)
        if len(pending)>=MAX_BATCH:
            break
    if not pending:
        return 0
    with cloud.connect() as db:
        cloud.active(db,sid,epoch)
        if db.execute("SELECT pg_database_size(current_database())").fetchone()[0] >= 800_000_000:
            return 0
        with db.cursor() as cur:
            cur.executemany("""INSERT INTO lf_history VALUES(%s,%s,%s)
                ON CONFLICT DO NOTHING""",[(sid,t,b) for t,b in pending.values()])
        quota.record("upload",size+len(pending)*128)
        check=expand(db,sid,{k:{"archive":v[0]} for k,v in pending.items()})
        if any(state.candidates[k].get("msgs")!=v for k,v in check.items()):
            raise ValueError("Archive roundtrip failed")
    for key,(tag,_) in pending.items():
        row=state.candidates[key]
        row["archive"]=tag
        row["archive_handles"]=sorted({h.lower() for m in check[key] if not m.get("fwd")
            for h in re.findall(r"(?i)(?:@|t\.me/)([a-z][a-z0-9_]{4,31})\b",m.get("text") or "")})
        row["msgs"]=[]
    return len(pending)


def maintain(state):
    try:
        return compact(state)
    except Exception as exc:
        logging.warning("Archive skipped (%s)",type(exc).__name__)
        return 0
