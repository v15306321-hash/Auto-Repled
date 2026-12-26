"""Fact journal. No message bodies or public usernames in rollups."""
from datetime import datetime
import hmac
import os
import re

if __package__:
    from . import cloud_store as cloud, quota, config
else:
    import cloud_store as cloud
    import quota, config


def token(value):
    return hmac.digest(bytes.fromhex(os.environ["LF_KEY"]),str(value).encode(),"sha256")


def niche(row):
    # category can be just a scheduling window, e.g. cafe or evening.
    return row.get("niche") or (row.get("category") if row.get("category") in config.OWN_CATEGORY else "unknown")


def event(db,kind,ident,day,n="unknown",v="",account=""):
    key=token((kind,ident))
    return db.execute("""WITH fresh AS (
        INSERT INTO lf_metric(eid,day,niche,variant,kind,account) VALUES(%s,%s,%s,%s,%s,%s)
        ON CONFLICT DO NOTHING RETURNING day,niche,variant,kind)
        INSERT INTO lf_day SELECT day,niche,variant,kind,1 FROM fresh
        ON CONFLICT(day,niche,variant,kind) DO UPDATE SET n=lf_day.n+1 RETURNING n""",
        (key,day,n,v,kind,account)).fetchone() is not None


def facts(db,kind,ident,row):
    day=row["date"]
    account=row.get("account","")
    n=niche(row)
    if kind=="sent":
        v=row.get("variant") or row.get("text","")
        event(db,"scheduled" if row.get("scheduled") else "direct",ident,day,n,v,account)
        if not row.get("scheduled"):
            event(db,"sent",ident,day,n,v,account)
    else:
        event(db,kind,ident,day,n,"",account)


def ingest(db,raw):
    for kind in ("sent","failed","skipped"):
        for ident,row in raw.get(kind,{}).items():
            if row.get("date"):
                facts(db,kind,ident,row)


def save_batch(kind,items,day):
    if not os.getenv("LF_EPOCH") or not items:
        return
    with cloud.connect() as db:
        for row in items:
            facts(db,kind,row["id"],dict(row,date=day))


def restriction(db,day,account,reason,identifier):
    eid=token(("limit",identifier))
    if event(db,"restriction",identifier,day,account=account):
        db.execute("""INSERT INTO lf_limits VALUES(%s,%s,%s,%s,ARRAY(
            SELECT niche FROM lf_metric WHERE kind='sent' AND account=%s AND day<=%s
            ORDER BY day DESC,recorded DESC LIMIT 5))""",(eid,day,account,reason,account,day))


def contact(db,key,slot,confirmed,chat):
    # Slot id matches outreach.json, including reservations sent to a fallback contact.
    v=slot.get("variant") or slot.get("text","")
    label=slot.get("venue") or slot.get("recipient") or str(chat)
    n=niche(slot)
    day=slot.get("date") or datetime.fromisoformat(slot["at"]).astimezone(quota.TZ).date()
    account=slot.get("account","")
    actual=confirmed or slot.get("scheduled") is False
    db.execute("""INSERT INTO lf_contact AS c(customer,label,niche,variant,account,sent,last_at)
          VALUES(%s,%s,%s,%s,%s,%s,%s)
          ON CONFLICT(customer) DO UPDATE SET sent=coalesce(c.sent,excluded.sent),
          niche=CASE WHEN c.niche='unknown' THEN excluded.niche ELSE c.niche END""",
          (key,cloud.seal(key.hex(),"label",label.encode()),n,v,account,day if actual else None,slot["at"]))
    if actual:
        event(db,"sent",slot.get("id") or key.hex(),day,n,v,account)


def signal(db,key,kind,at=None,mid=None):
    at=at or datetime.now(quota.TZ)
    day=at.astimezone(quota.TZ).date()
    row=db.execute("SELECT niche,variant,account,sent,stage FROM lf_contact WHERE customer=%s FOR UPDATE",(key,)).fetchone()
    if not row:
        return
    n,v,account,sent,stage=row
    if kind=="refusal" and stage=="refused":
        return
    if kind=="inbound":
        if event(db,"inbound",(key,mid),day,n,v,account):
            db.execute("UPDATE lf_contact SET last_at=greatest(last_at,%s) WHERE customer=%s",(at,key))
        kind="reply"
    if kind in ("offered","interested") and stage=="refused":
        return
    if event(db,kind,key,day,n,v,account) and sent and kind in ("reply","interested","offered"):
        event(db,"cohort_"+kind,key,sent,n,v,account)
    new={"interested":"interested","offered":"offered","refusal":"refused","stop":"refused"}.get(kind)
    if new and (new=="refused" or stage=="cold" or (new=="offered" and stage=="interested")):
        db.execute("""UPDATE lf_contact SET stage=%s,
                    follow=CASE WHEN %s='refused' THEN NULL ELSE coalesce(follow,%s::date+1) END
                    WHERE customer=%s""",(new,new,day,key))


def incoming(db,key,text,at,mid):
    signal(db,key,"inbound",at,mid)
    if re.search(r"(?i)\b(стоп|stop|не пишите|больше не пишите|yozmang)\b",text or ""):
        signal(db,key,"stop",at)
    elif re.fullmatch(r"(?i)\s*(?:нет[ ,]+)?(?:нет[ ,]+спасибо|не нужно|не интересует|не надо|неинтересно|не нужен|kerak emas|керак эмас|not interested)[. !,]*",text or ""):
        signal(db,key,"refusal",at)
