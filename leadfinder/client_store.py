"""Encrypted business conversations and the bridge to the isolated Telegram worker."""
import asyncio
import hmac
import json
import logging
import os
import tempfile
import uuid
from pathlib import Path
try:
    from . import cloud_store as cloud, metrics
except ImportError:  # copied into the standalone worker directory
    import cloud_store as cloud
    import metrics


def enabled():
    return os.getenv("LF_MODE") == "live" and bool(os.getenv("LF_DB") and os.getenv("LF_KEY"))


def customer(owner, chat):
    key = bytes.fromhex(os.environ["LF_KEY"])
    return hmac.digest(key, f"client:{int(owner)}:{int(chat)}".encode(), "sha256")


def pack(key, label, value):
    return cloud.seal(key.hex(),label,json.dumps(value,ensure_ascii=False).encode())


def unpack(key, label, value):
    return json.loads(cloud.unpack(key.hex(),label,value)) if value else {}


def append(owner,chat,event,role,content,origin,read=False):
    key = customer(owner,chat)
    event = str(event or uuid.uuid4())
    with cloud.connect() as db:
        profile = db.execute("""INSERT INTO public.ad_customer(customer) VALUES (%s)
            ON CONFLICT(customer) DO UPDATE SET updated_at=now() RETURNING profile""",(key,)).fetchone()[0]
        body = pack(key,event,dict(role=role,content=content,origin=origin))
        inserted = db.execute("""INSERT INTO public.ad_dialog(customer,event_key,body)
            VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING seq""",(key,event,body)).fetchone()
        if not inserted:
            return False,{},[]
        if origin in ("client","owner"):
            db.execute("""UPDATE public.ad_check SET cancelled=true WHERE customer=%s AND status<>'done'
                          AND NOT cancelled""",(key,))
        rows = transcript(db,key) if read else []
        return True,unpack(key,"profile",profile),rows


def transcript(db,key):
    records = []
    for event,body in db.execute("SELECT event_key,body FROM public.ad_dialog WHERE customer=%s ORDER BY seq",(key,)):
        cloud.quota.record("reads",len(body)*2,buffered=True)
        item = unpack(key,event,body)
        records.append(dict(role=item["role"],content=item["content"]))
    return records


def history(key):
    with cloud.connect() as db:
        return transcript(db,key)


def save(owner,chat,profile):
    key = customer(owner,chat)
    with cloud.connect() as db:
        db.execute("""INSERT INTO public.ad_customer(customer,profile) VALUES(%s,%s)
            ON CONFLICT(customer) DO UPDATE SET profile=excluded.profile,updated_at=now()""",
            (key,pack(key,"profile",profile)))
        if profile.get("qualified") or profile.get("shown"):
            metrics.signal(db,key,"interested")
        if profile.get("shown"):
            metrics.signal(db,key,"offered")
        if profile.get("stop_reason")=="stop":
            metrics.signal(db,key,"refusal")


def wakefile():
    return Path(os.getenv("LF_RUNTIME") or tempfile.gettempdir()) / ("avenue-check-"+os.environ["LF_ID"])


def enqueue(data):
    key = customer(data["owner"],data["chat"])
    jid = uuid.uuid4()
    with cloud.connect() as db:
        db.execute("SELECT customer FROM public.ad_customer WHERE customer=%s FOR UPDATE",(key,))
        if data.get("event"):
            last = db.execute("SELECT event_key FROM public.ad_dialog WHERE customer=%s ORDER BY seq DESC LIMIT 1",(key,)).fetchone()
            if not last or last[0]!=str(data["event"]):
                return False
        db.execute("""INSERT INTO public.ad_check(id,customer,payload,status)
            VALUES(%s,%s,%s,'new') ON CONFLICT DO NOTHING""",(jid,key,pack(key,str(jid),data)))
    wakefile().touch()
    return True


def due():
    with cloud.connect() as db:
        row = db.execute("""SELECT id,customer,payload,status,cancelled,extract(epoch from now()-created)
            FROM public.ad_check WHERE status IN ('new','waiting','checking') AND due<=now()
            ORDER BY due LIMIT 1 FOR UPDATE SKIP LOCKED""").fetchone()
        if not row:
            return None
        jid,key,body,status,cancelled,age = row
        db.execute("""UPDATE public.ad_check SET status='checking',due=now()+interval '3 minutes'
            WHERE id=%s""",(jid,))
        return jid,key,unpack(key,str(jid),body),cancelled,float(age),status


def update(jid,key,data,status,delay=0):
    with cloud.connect() as db:
        db.execute("""UPDATE public.ad_check SET payload=%s,status=%s,due=now()+%s*interval '1 second'
                 WHERE id=%s AND status='checking'""",(pack(key,str(jid),data),status,delay,jid))
    wakefile().with_suffix(".changed").touch()


def current(jid):
    with cloud.connect() as db:
        return bool(db.execute("""SELECT 1 FROM public.ad_check WHERE id=%s AND NOT cancelled
                 AND status IN ('checking','ready')""",(jid,)).fetchone())


def results():
    with cloud.connect() as db:
        # Never report a timeout if the check could not even start.
        db.execute("""UPDATE public.ad_check SET status='ready' WHERE status='new'
            AND created<now()-interval '4 minutes'""")
        rows = db.execute("""SELECT id,customer,payload,status,cancelled,extract(epoch from due-now()),
            created<now()-interval '45 minutes' FROM public.ad_check WHERE status<>'done'""").fetchall()
        ready,waits = [],[]
        for jid,key,body,status,cancelled,seconds,expired in rows:
            if status=="ready":
                if cancelled or expired:
                    db.execute("UPDATE public.ad_check SET status='done' WHERE id=%s",(jid,))
                else:
                    ready.append((jid,key,unpack(key,str(jid),body)))
            elif seconds<=0:
                wakefile().touch()
                waits.append(120)
            else:
                waits.append(float(seconds)+1)
        return min(waits,default=None),ready


def claim_delivery(jid):
    with cloud.connect() as db:
        return bool(db.execute("""UPDATE public.ad_check SET status='done' WHERE id=%s AND
              status='ready' AND NOT cancelled RETURNING id""",(jid,)).fetchone())


async def safe(func,*args):
    if enabled():
        try:
            return await asyncio.to_thread(func,*args)
        except Exception as exc:
            logging.warning("Customer store %s failed (%s)",func.__name__,type(exc).__name__)
    return None


# A client's username and a greeting by themselves do not establish automation ownership.
REMINDER = "Добрый день! Удалось посмотреть примеры? Если захотите обсудить какой-то из вариантов, я на связи."


def matches(slot,text,when):
    from datetime import datetime
    return (text==slot.get("text") and bool(slot.get("at")) and
            abs((when-datetime.fromisoformat(slot["at"])).total_seconds())<=90)


def register(owner,chat,slot,confirmed=False,mid=None):
    key=customer(owner,chat)
    with cloud.connect() as db:
        db.execute("""INSERT INTO public.ad_control(customer,slot,confirmed,greeting_id) VALUES(%s,%s,%s,%s)
            ON CONFLICT(customer) DO UPDATE SET confirmed=ad_control.confirmed OR excluded.confirmed,
            greeting_id=coalesce(ad_control.greeting_id,excluded.greeting_id)""",
            (key,pack(key,"slot",slot),confirmed,mid))
        metrics.contact(db,key,slot,confirmed,chat)


def access(owner,chat,outgoing,mid,text,when):
    key=customer(owner,chat)
    with cloud.connect() as db:
        row=db.execute("""SELECT slot,confirmed,manual,closed,greeting_id,reminder_id,reminder_pending
                   FROM public.ad_control WHERE customer=%s FOR UPDATE""",(key,)).fetchone()
        if not row or row[2] or row[3]:
            return "skip"
        slot,ok,_,_,greeting,reminder,pending=row
        cloud.quota.marker("dirty","1")
        if not outgoing:
            if ok:
                metrics.incoming(db,key,text,when,mid)
                refused=db.execute("SELECT stage='refused' FROM lf_contact WHERE customer=%s",(key,)).fetchone()
                if refused and refused[0]:
                    db.execute("UPDATE ad_check SET cancelled=true WHERE customer=%s AND status<>'done'",(key,))
                    return "skip"
            return "client" if ok else "skip"
        if mid==greeting or (greeting is None and matches(unpack(key,"slot",slot),text,when)):
            db.execute("UPDATE public.ad_control SET confirmed=true,greeting_id=%s WHERE customer=%s",(mid,key))
            metrics.contact(db,key,unpack(key,"slot",slot),True,chat)
            return "greeting"
        if mid==reminder or (pending and abs((when-pending).total_seconds())<120 and text==REMINDER):
            return "reminder"
        db.execute("UPDATE public.ad_control SET manual=true WHERE customer=%s",(key,))
        db.execute("UPDATE public.ad_check SET cancelled=true WHERE customer=%s AND status<>'done'",(key,))
        return "manual"


def flag(key,field):
    if field not in ("manual","closed","blocked"):
        raise ValueError("Invalid control flag")
    with cloud.connect() as db:
        db.execute(f"UPDATE public.ad_control SET {field}=true WHERE customer=%s",(key,))
        db.execute("UPDATE public.ad_check SET cancelled=true WHERE customer=%s AND status<>'done'",(key,))


def controls():
    with cloud.connect() as db:
        return {k:dict(manual=manual,closed=closed,blocked=blocked,greeting=greeting,reminder=rid,at=at,
                       qualified=bool(profile and unpack(k,"profile",profile).get("qualified")),
                       stopped=refused or bool(profile and unpack(k,"profile",profile).get("stopped")),refused=refused)
                for k,manual,closed,blocked,greeting,rid,at,profile,refused in db.execute("""
                 SELECT customer,manual,closed,blocked,greeting_id,reminder_id,reminder_at,profile,coalesce(stage='refused',false)
                 FROM public.ad_control LEFT JOIN public.ad_customer USING(customer) LEFT JOIN lf_contact USING(customer)""")}


def permitted(key):
    with cloud.connect() as db:
        return bool(db.execute("""SELECT 1 FROM public.ad_control
            WHERE customer=%s AND confirmed AND NOT manual AND NOT closed
            AND NOT EXISTS(SELECT 1 FROM lf_contact c WHERE c.customer=ad_control.customer AND c.stage='refused')""",(key,)).fetchone())


def reserve_reminder(key):
    with cloud.connect() as db:
        return bool(db.execute("""UPDATE public.ad_control SET reminder_pending=now() WHERE customer=%s
           AND confirmed AND NOT manual AND NOT closed AND NOT blocked AND reminder_id IS NULL
           AND reminder_pending IS NULL
           AND NOT EXISTS(SELECT FROM lf_contact c WHERE c.customer=ad_control.customer AND c.stage IN ('paid','refused'))
           AND NOT EXISTS(SELECT FROM lf_cash f WHERE f.customer=ad_control.customer AND f.kind='income')
           RETURNING customer""",(key,)).fetchone())


def reminded(key,mid,at):
    with cloud.connect() as db:
        db.execute("""UPDATE public.ad_control SET reminder_id=%s,reminder_at=%s WHERE customer=%s""",(mid,at,key))


def folder_signals(rows):
    if rows:
        with cloud.connect() as db:
            for key,kind,at in rows:
                metrics.signal(db,key,kind,at)
