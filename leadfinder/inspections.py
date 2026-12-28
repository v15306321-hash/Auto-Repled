"""Owner-only shortlist. A review is never a greeting or a sign of interest."""
import asyncio
import hmac
import json
import logging
import os
import re
import time
import uuid
from datetime import datetime, timedelta
from urllib.parse import urlsplit

if __package__:
    from . import cloud_store as cloud,quota
else:
    import cloud_store as cloud
    import quota

ORDER = re.compile(r"\b(?:заказ|запис[ьа]|запиш|брон[ьи]|заброни|купить|доставк|заявк|получить консультац|buyurtma|band qilish|yozilish|book now|place an order)",re.I)
AD = re.compile(r"реклам|спонсор|партн[её]р|розыгрыш|розигрыш|#ad\b|reklama|конкурс|голосован",re.I)
IGNORE = {"botfather","spambot","stickersbot","wallet","walletbot","premiumbot","vote","grouphelpbot","controllerbot","commentsbot","likebot","manybot","rosebot","combot","votebot"}
HANDLE = re.compile(r"(?i)(?<![\w./])(?:https?://)?(?:t\.me/|telegram\.me/|@)([a-z][a-z0-9_]{4,31})\b")
LIMITS={"site":20,"bot":3}


def order_bot(about,posts):
    """One service bot explicitly linked by the company and corroborated in its own posts."""
    def names(t):
        return {x.lower() for x in HANDLE.findall(t) if x.lower().endswith("bot")}
    linked=names(about)
    if len(linked)!=1 or AD.search(about):
        return None
    bot=next(iter(linked))
    def direct(t):
        if AD.search(t) or names(t)!=linked or re.search(r"(?i)(?:не работает|старый бот|не используйте|чужой бот)",t):
            return False
        if re.search(r"(?i)(?:t\.me/|telegram\.me/)"+re.escape(bot)+r"[?/#]",t):
            return False
        lines=t.splitlines()
        for index,line in enumerate(lines):
            # A dedicated bot link immediately below an order instruction is also explicit.
            if (index and line.strip().lower() in ("@"+bot,"https://t.me/"+bot,"t.me/"+bot)
                    and ORDER.search(lines[index-1]) and not HANDLE.search(lines[index-1])):
                return True
            if not ORDER.search(line):
                continue
            for m in HANDLE.finditer(line):
                if m.group(1).lower()==bot and re.fullmatch(r"(?:\s.*|[.,!)]*)",line[m.end():]):
                    return True
        return False
    if bot in IGNORE or not direct(about):
        return None
    matching={" ".join(t.casefold().split()) for t in posts if direct(t)}
    return bot if len(matching)>=2 else None


def website(about,posts):
    import analyze
    def refs(t):
        found={}
        for link in analyze.extract_urls(t):
            if analyze.classify_url(link)[0]!="site":
                continue
            try:
                p=urlsplit(link if "://" in link else "https://"+link)
                if p.scheme not in ("http","https") or not p.hostname or p.username or p.password or p.port:
                    continue
                host=p.hostname.lower()
                if not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,24}",host):
                    continue
                if p.query or p.fragment or len(p.path)>160:
                    continue
                found[host.removeprefix("www.")]=p.geturl()
            except ValueError:
                continue
        return found
    links=refs(about)
    if len(links)!=1 or AD.search(about):
        return None
    host,url=next(iter(links.items()))
    if sum(host in refs(post) for post in set(posts) if not AD.search(post))<2:
        return None
    return url


def candidate(row,now,skip):
    import analyze, config, outreach, outreach_rules as rules, report
    if (row.get("kind")!="channel" or not row.get("username") or not row.get("enriched")
            or row.get("error") or row.get("group") or row["username"].lower() in skip):
        return []
    about=row.get("about") or ""
    if not about or not ("." in about or "bot" in about.lower()):
        return []
    own=[m for m in row.get("msgs") or [] if not m.get("fwd")]
    posts=[m.get("text") or "" for m in own]
    if not posts or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{4,31}",row["username"]):
        return []
    recent=[]
    for m in own:
        if 0<=(now-analyze.parse_dt(m["date"])).days<=60:
            text=m.get("text") or ""
            links=[u for u in m.get("urls") or [] if u and u not in text]
            recent.append(text+("\n"+"\n".join(links) if links else ""))
    links={"bot":order_bot(about,recent),"site":website(about,recent)}
    if not any(links.values()):
        return []
    title=row.get("title") or ""
    info=analyze.analyze_channel(row,now,config.DEFAULT_NICHES)
    # Ignore only the site/bot exclusion. Retain all the business and language gates.
    if (not report.select_leads([dict(info,clean=True)],1,None)
            or not outreach.venue_like(title,about,posts,info["niche"])
            or not (rules.writes_russian([title+"\n"+about,about]+posts)
                    or (row.get("avatar_ru_version")==rules.RU_EVIDENCE_VERSION and row.get("avatar_ru"))
                    or any(m.get("ru_version")==rules.RU_EVIDENCE_VERSION and m.get("ru") for m in own))):
        return []
    if info["clean"]:
        return []
    contacts={t.lower() for t in info["contacts"]}
    phones={outreach.clean_phone(p) for p in info["phones"]}
    if (not contacts and not any(outreach.local_phone(p) for p in phones)) or (contacts|phones)&skip:
        return []
    return [dict(company=title[:120],source=row["username"],channel=row["id"],niche=info["niche"],
                 kind=kind,target=target,checks=0)
            for kind,target in links.items() if target and target not in skip]


def tag(value):
    return hmac.digest(bytes.fromhex(os.environ["LF_KEY"]),str(value).casefold().encode(),"sha256")


def pack(jid,data):
    return cloud.seal(jid,"inspection",json.dumps(data,ensure_ascii=False).encode())


def unpack(jid,body):
    quota.record("reads",len(body)+128)
    return json.loads(cloud.unpack(jid,"inspection",body))


def queue(rows,day):
    if not rows or quota.search_full():
        return
    with cloud.connect() as db:
        cloud.active(db,*cloud.identity())
        total=db.execute("SELECT count(*) FROM lf_inspection WHERE created=%s",(day,)).fetchone()[0]
        for d in rows:
            if total>=20:
                break
            jid=uuid.uuid4()
            raw=pack(jid,d)
            result=db.execute("""INSERT INTO lf_inspection(id,source,target,kind,created,status,payload,due)
                  VALUES(%s,%s,%s,%s,%s,'new',%s,now())
                  ON CONFLICT(kind,source,target) DO UPDATE SET id=excluded.id,
                      created=excluded.created,status='new',payload=excluded.payload,due=now(),touched=now()
                  WHERE lf_inspection.status IN ('limit','new') AND lf_inspection.created<excluded.created""",
                  (jid,tag(d["channel"]),tag(d["target"]),d["kind"],day,raw))
            total+=result.rowcount
            quota.record("upload",len(raw)+200,buffered=True)
    quota.marker("inspect_next","0")
    quota.marker("inspect_due",time.time())


def prepare(candidates,st,skip):
    """Local, bounded rotation after scheduling. External checks run only during idle periods."""
    if not os.getenv("LF_EPOCH") or os.getenv("LF_INSPECT")=="off" or quota.search_full():
        return
    import outreach
    now=datetime.now(quota.TZ)
    seen={t.lower().lstrip("@").removeprefix("tel:") for t in skip|st.done_recipients()|st.done_ids()}
    venues={outreach.shorten_name(r.get("venue") or "").lower() for r in st.sent.values()}
    seen.update((r.get("source") or "").lower().lstrip("@") for r in st.sent.values())
    rows=[]
    used=set()
    eligible=[k for k,c in candidates.items() if c.get("kind")=="channel" and c.get("enriched")
              and not c.get("archive") and not c.get("group") and c.get("username") and c.get("about")
              and (("bot" in c["about"].lower() and ORDER.search(c["about"])) or
                   re.search(r"(?i)\b(?!t\.me\b|telegram\.me\b)[a-z0-9-]+\.[a-z]{2,24}\b",c["about"]))]
    fresh=sorted(k for k in eligible if candidates[k].get("found_day")==now.date().isoformat())
    eligible=sorted(set(eligible)-set(fresh))
    start=(now.date().toordinal()*500)%max(1,len(eligible))
    for i,key in enumerate((fresh+eligible[start:]+eligible[:start])[:500]):
        if i%50==0 and quota.search_full():
            return
        c=candidates[key]
        if outreach.shorten_name(c.get("title") or "").lower() in venues:
            continue
        try:
            for d in candidate(c,now,seen):
                if d["target"] not in used:
                    rows.append(d)
                    used.add(d["target"])
        except (KeyError,ValueError,TypeError):
            continue
        if len(rows)>=20:
            break
    queue(rows[:20],now.date())


def take(db,kind,limit):
    return bool(db.execute("""INSERT INTO lf_inspection_budget VALUES (%s,%s,1)
        ON CONFLICT(day,kind) DO UPDATE SET n=lf_inspection_budget.n+1
        WHERE lf_inspection_budget.n < %s RETURNING n""",(quota.today(),kind,limit)).fetchone())


def claim():
    with cloud.connect() as db:
        cloud.active(db,*cloud.identity())
        db.execute("""UPDATE lf_inspection SET status='unknown' WHERE status='running'
                     AND touched<now()-interval '10 minutes'""")
        today=datetime.now(quota.TZ).date()
        row=db.execute("""SELECT id,payload,status FROM lf_inspection
            WHERE (status='waiting' OR (status='new' AND created=%s))
            AND due<=now() AND created>=%s
            ORDER BY status DESC,due,id FOR UPDATE SKIP LOCKED LIMIT 1""",
            (today,today-timedelta(days=5))).fetchone()
        if not row:
            due=db.execute("""SELECT extract(epoch from min(due)) FROM lf_inspection
                WHERE status='waiting' AND created>=%s""",(today-timedelta(days=5),)).fetchone()[0]
            quota.marker("inspect_due",float(due or 0))
            return
        jid,raw,stage=row
        data=unpack(jid,raw)
        kind=data["kind"]
        if stage=="new":
            if not take(db,"new_"+kind,LIMITS[kind]):
                db.execute("""UPDATE lf_inspection SET status='limit' WHERE status='new'
                    AND kind=%s AND created=%s""",(kind,today))
                quota.marker("inspect_due",time.time())
                quota.marker("inspect_next",time.time()+30)
                return
            data["day"]=today.isoformat()
        db.execute("UPDATE lf_inspection SET status='running',touched=now() WHERE id=%s",(jid,))
        return jid,data


def finish(jid,data,status,delay=0):
    body=pack(jid,data)
    with cloud.connect() as db:
        cloud.active(db,*cloud.identity())
        db.execute("""UPDATE lf_inspection SET status=%s,payload=%s,touched=now(),
           due=now()+%s*interval '1 second' WHERE id=%s AND status='running'""",
           (status,body,delay,jid))
        earliest=db.execute("""SELECT extract(epoch from min(due)) FROM lf_inspection
            WHERE (status='waiting' AND created>=%s) OR (status='new' AND created=%s)""",
            (datetime.now(quota.TZ).date()-timedelta(days=5),quota.today())).fetchone()[0]
    quota.marker("inspect_due",float(earliest or 0))
    quota.record("upload",len(body)+180)


async def verify_bot(client,d):
    from telethon import functions,types
    import bot_check,cloud_guard
    channel=await client.get_entity(d["source"])
    if (not isinstance(channel,types.Channel) or channel.id!=d["channel"] or not channel.broadcast
            or channel.fake or channel.scam or (channel.username or "").lower()!=d["source"].lower()):
        return "unknown",0
    about=(await client(functions.channels.GetFullChannelRequest(channel))).full_chat.about or ""
    rows=await client.get_messages(channel,limit=20)
    posts=[bot_check.public_text(m) for m in rows if not m.fwd_from and getattr(m.peer_id,"channel_id",None)==channel.id
           and (datetime.now(quota.TZ)-m.date).days<=60]
    if order_bot(about,posts)!=d["target"]:
        return "unknown",0
    peer=await client.get_entity(d["target"])
    if (not isinstance(peer,types.User) or not peer.bot or peer.deleted or peer.scam or peer.fake
            or (peer.username or "").lower()!=d["target"] or str(peer.id)==os.getenv("LF_SELF_BOT")):
        return "unknown",0
    if d.get("start_id"):
        if peer.id!=d["peer"]:
            return "unknown",0
        history=await client.get_messages(peer,limit=30)
        if not any(m.id==d["start_id"] and m.out and m.message=="/start" for m in history):
            return "unknown",0
        if any(m.out and m.id!=d["start_id"] for m in history):
            return "existing",0
        if any(not m.out and m.sender_id==peer.id and m.id>d["start_id"] and not m.action for m in history):
            return "answered",0
        if any(not m.out and not m.action for m in history):
            return "unknown",0
        age=time.time()-d["start_at"]
        if age<600:
            return "waiting",max(1,601-age)
        if not d.get("first_silence"):
            d["first_silence"]=time.time()
            return "waiting",3600
        if time.time()-d["first_silence"]<3600:
            return "waiting",3600
        d["issue"]="После /start ответа не было при двух проверках с интервалом не менее часа. Нужна независимая проверка приёма заказов."
        return "review",0
    if await client.get_messages(peer,limit=1) or await client.get_messages(peer,limit=1,scheduled=True):
        return "existing",0
    if quota.search_full() or not os.getenv("LF_SELF_BOT","").isdigit() or d.get("day")!=quota.today():
        return "unknown",0
    # A second process or a renamed bot must not trigger another /start, even after a timeout.
    cloud_guard.reserve("prospect-start",peer.id)
    cloud_guard.guard()
    now=datetime.now(quota.TZ)
    if d["day"]!=now.date().isoformat() or (now.hour==23 and now.minute==59) or quota.search_full():
        return "unknown",0
    msg=await bot_check.start_verified_bot(client,peer)
    d.update(peer=peer.id,start_id=msg.id,start_at=msg.date.timestamp())
    return "waiting",601


async def inspect_bot(data):
    import finder,outreach
    from telethon import errors
    now=datetime.now(quota.TZ)
    state_path=outreach.DATA/"outreach.json"
    if not state_path.is_file():
        return "unknown",0
    st=outreach.OutreachState(state_path).load()
    if st.blocked_date==quota.today() or st.paused_until("leadfinder",now):
        return "unknown",0
    if not data.get("start_id"):
        skip=outreach.load_skip()|st.done_recipients()
        skip.update((rec.get("source") or "").lower().lstrip("@") for rec in st.sent.values())
        if data["source"].lower() in skip or data["target"] in skip:
            return "existing",0
    client=finder.make_client("leadfinder")
    client.flood_sleep_threshold=0
    try:
        await client.connect()
        if not await client.is_user_authorized():
            return "unknown",0
        return await verify_bot(client,data)
    except (errors.FloodWaitError,errors.PeerFloodError) as exc:
        quota.marker("inspect_after",time.time()+max(86400,getattr(exc,"seconds",0)))
        return "unknown",0
    finally:
        await client.disconnect()


async def tick():
    if not os.getenv("LF_EPOCH") or os.getenv("LF_INSPECT")=="off":
        return
    now=time.time()
    if now<max(float(quota.marker(k) or 0) for k in ("inspect_next","inspect_after")):
        return
    # Read the timer locally. After restart, recover due jobs during an active Neon window.
    due=float(quota.marker("inspect_due") or 0)
    if (not (0<due<=now) and now-float(quota.marker("connected") or 0)>120) or quota.search_full():
        return
    quota.marker("inspect_next",now+30)
    try:
        job=await asyncio.to_thread(claim)
        if not job:
            due=float(quota.marker("inspect_due") or 0)
            quota.marker("inspect_next",max(now+30,min(now+1800,due)) if due else now+1800)
            return
        jid,data=job
        try:
            from site_check import inspect_site
            fn=inspect_bot if data["kind"]=="bot" else inspect_site
            status,delay=await asyncio.wait_for(fn(data),timeout=35)
        except Exception as exc:
            logging.warning("Inspection inconclusive (%s)",type(exc).__name__)
            status,delay="unknown",0
        await asyncio.to_thread(finish,jid,data,status,delay)
    except Exception as exc:
        quota.marker("inspect_next",now+1800)
        logging.warning("Inspection deferred (%s)",type(exc).__name__)

def dashboard(view="review",key=None,decision=None):
    if view not in ("review","verified","visual"):
        raise ValueError("Unknown inspection view")
    with cloud.connect() as db:
        if decision in ("verified","dismissed") and key:
            allowed=("review","reachable") if decision=="verified" else ("review","reachable","verified")
            db.execute("""UPDATE lf_inspection SET status=%s,touched=now()
                WHERE id=%s AND status=ANY(%s) AND touched>=now()-interval '3 days'""",
                (decision,uuid.UUID(key),list(allowed)))
        counts=dict(db.execute("""SELECT status,count(*) FROM lf_inspection
            WHERE touched>=now()-interval '3 days' GROUP BY status""").fetchall())
        status="reachable" if view=="visual" else view
        rows=db.execute("""SELECT id,payload,touched FROM lf_inspection
            WHERE status=%s AND touched>=now()-interval '3 days'
            ORDER BY touched DESC,id LIMIT 30""",(status,)).fetchall()
    return counts,[(jid.hex,unpack(jid,body),at.astimezone(quota.TZ)) for jid,body,at in rows]
