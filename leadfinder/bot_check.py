"""Limited /start checks, run between organizer passes using the same owner session."""
import asyncio
import json
import os
import re
import time
from collections import Counter
from pathlib import Path

import ijson
from telethon import functions, types
import client_store as store
import cloud_guard

HANDLE = re.compile(r"(?<![\w./])(?:https?://)?(?:www\.)?(?:t\.me/|telegram\.me/|@)([a-z][a-z0-9_]{4,31})\b",re.I)
SYSTEM = {"botfather","spambot","stickersbot","wallet","walletbot","premiumbot",
          "controllerbot","manybot","combot","grouphelpbot","rosebot","likebot","votebot"}


def handles(text):
    return {x.lower() for x in HANDLE.findall(text or "")}


def bots(text):
    return {x for x in handles(text) if x.endswith("bot") and x not in SYSTEM}


def public_text(msg):
    value = (getattr(msg,"message",None) or "")[:2400]
    for entity in getattr(msg,"entities",[]) or []:
        value += " "+(getattr(entity,"url","") or "")
    for row in getattr(getattr(msg,"reply_markup",None),"rows",[]) or []:
        for button in row.buttons:
            value += " "+(getattr(button,"url","") or "")
    return value.strip()


def choose(profile,description,posts,explicit):
    """Ambiguous or isolated references must not trigger contact with a third party."""
    counts = Counter()
    for text in [profile,description,*posts]:
        counts.update(bots(text))
    primary = bots(profile) | bots(description)
    repeated = {x for x,n in counts.items() if n>=2}
    selected = primary | repeated
    if explicit:
        selected = set(counts) & set(explicit)
    return (next(iter(selected)) if len(selected)==1 else ""),dict(counts)


def source_for(data):
    """For older schedules, only recover a channel with a matching title AND contact."""
    user = str(data.get("username") or "").lower()
    path = Path("data/outreach.json")
    if not path.exists():
        return ""
    matches = [r for r in json.loads(path.read_text(encoding="utf8")).get("sent",{}).values()
               if (r.get("peer_id")==data["chat"] or
                   (not r.get("peer_id") and user and str(r.get("recipient","")).lower().lstrip("@")==user))]
    if len(matches)!=1:
        return ""
    r = matches[0]
    if r.get("source"):
        return str(r["source"]).lstrip("@").lower()
    if not user or not Path("data/state.json").exists():
        return ""
    found = set()
    with open("data/state.json","rb") as f:
        for _,c in ijson.kvitems(f,"candidates",use_float=True):
            if c.get("kind")=="channel" and c.get("title")==r.get("venue") and c.get("username"):
                contacts = handles(c.get("about") or "") | set(c.get("archive_handles",[]))
                for msg in c.get("msgs") or []:
                    if not msg.get("fwd"):
                        contacts.update(handles(msg.get("text")))
                if user in contacts:
                    found.add(c["username"].lower())
    return next(iter(found)) if len(found)==1 else ""


async def evidence(client,data):
    target = data.get("username") or data["chat"]
    person = await client.get_entity(target)
    if not isinstance(person,types.User) or person.id!=data["chat"] or person.bot:
        return ""
    info = await client(functions.users.GetFullUserRequest(person))
    profile = info.full_user.about or ""
    personal = getattr(info.full_user,"personal_channel_id",None)
    channel = next((c for c in info.chats if personal and c.id==personal),None)
    if not channel:
        source = await asyncio.to_thread(source_for,data)
        names = {x for x in handles(profile) if not x.endswith("bot")}
        if not source and len(names)==1:
            source = next(iter(names))
        if source and re.fullmatch("[a-z][a-z0-9_]{4,31}",source) and source!=str(target).lower():
            try:
                candidate = await client.get_entity(source)
                if isinstance(candidate,types.Channel) and candidate.username and not candidate.scam and not candidate.fake:
                    channel = candidate
            except (ValueError,TypeError):
                pass
    description,posts,logo = "",[], ""
    if channel and isinstance(channel,types.Channel) and not channel.scam and not channel.fake:
        full = await client(functions.channels.GetFullChannelRequest(channel))
        about = full.full_chat.about or ""
        own = [public_text(m) for m in await client.get_messages(channel,limit=20)
               if not getattr(m,"fwd_from",None) and (not channel.megagroup or m.sender_id==person.id)]
        refs = set().union(*(handles(t) for t in [about,*own]))
        if channel.id==personal or str(channel.username or "").lower() in handles(profile) or (person.username or "").lower() in refs:
            description,posts = about,own
            data["source"] = channel.username or ""
            # Logos can inform the niche. OCR alone is never authority to start a bot.
            try:
                import avatar_text
                if channel.photo and await asyncio.to_thread(avatar_text.model):
                    image = await client.download_profile_photo(channel,file=bytes,download_big=False)
                    if image:
                        logo = await asyncio.to_thread(avatar_text.read_logo,image)
            except Exception:
                pass
    name,counts = choose(profile,description,posts,data.get("explicit"))
    data["mentions"] = counts
    data["context"] = "\n".join(t[:250] for t in [profile,description,logo,*posts[:9]] if t)[:2900]
    return name


async def review(client,data):
    """Only count actual incoming messages. Do not clear old dialogs or other outgoing messages."""
    peer = await client.get_entity(data["handle"])
    if not isinstance(peer,types.User) or peer.id!=data["bot_id"] or not peer.bot:
        return "unknown"
    rows = list(await client.get_messages(peer,limit=60))
    start_id = data["start_id"]
    ours = [m for m in rows if m.out]
    if not any(m.id==start_id and m.out and m.message=="/start" for m in rows):
        return "unknown"
    answers = [m for m in rows if not m.out and m.id>start_id and m.sender_id==peer.id
               and not getattr(m,"action",None)]
    if not answers and time.time()<data["start_at"]+600:
        return "waiting"
    if answers:
        data["reply_at"] = min(m.date.timestamp() for m in answers)
        data["features"] = " ".join(public_text(m)[:350] for m in answers[:2])[:700]
    safe = (len(rows)<60 and len(ours)==1 and all(m.id>=start_id for m in rows)
            and not await client.get_messages(peer,limit=1,scheduled=True))
    if safe:
        cloud_guard.guard()
        try:
            await client.delete_dialog(peer,revoke=False)
            data["cleared"] = True
        except Exception:
            data["cleared"] = False
    return "answered" if answers else "silent"


async def start_verified_bot(client,peer):
    """Only send a plain /start to a verified bot after the caller reserved the check."""
    if (not isinstance(peer,types.User) or not peer.bot or peer.deleted or peer.scam or peer.fake
            or not peer.username or peer.username.lower() in SYSTEM):
        raise ValueError("Unverified bot")
    return await client.send_message(peer,"/start")


async def start(client,jid,key,data):
    name = await evidence(client,data)
    if not name:
        return "unknown" if data.get("explicit") else "clarify"
    peer = await client.get_entity(name)
    if (not isinstance(peer,types.User) or not peer.bot or peer.deleted or peer.scam or peer.fake or
            (peer.username or "").lower()!=name or peer.id==data.get("own_bot")):
        return "clarify"
    if await client.get_messages(peer,limit=1) or await client.get_messages(peer,limit=1,scheduled=True):
        return "existing"
    if not store.current(jid):
        return "cancelled"
    data.update(bot_id=peer.id,handle=name)
    # A durable reservation survives an interrupted send. Never retry an uncertain /start.
    cloud_guard.reserve("client-bot-check",peer.id,int(time.time()//86400))
    cloud_guard.guard()
    msg = await start_verified_bot(client,peer)
    data.update(start_id=msg.id,start_at=msg.date.timestamp())
    store.update(jid,key,data,"waiting",max(1,data["start_at"]+600-time.time()))
    return "waiting"


async def process(job,shared=None):
    jid,key,data,cancelled,age,status = job
    if cancelled and not data.get("start_id"):
        store.update(jid,key,data,"done")
        return
    if not data.get("start_id") and (age>240 or status!="new"):
        store.update(jid,key,data,"ready")
        return
    import finder
    accounts = json.loads(Path("account_map.json").read_text(encoding="utf8"))
    session = accounts.get(str(data["owner"]))
    if session not in ("outreach","leadfinder","acc2","acc3","acc4"):
        store.update(jid,key,data,"ready")
        return
    reuse = shared is not None and shared[0]==session
    client = shared[1] if reuse else finder.make_client(session)
    original = client.flood_sleep_threshold
    client.flood_sleep_threshold = 0
    try:
        if not reuse:
            await client.connect()
        me = await client.get_me()
        if not me or me.id!=data["owner"]:
            result = "unknown"
        elif data.get("start_id"):
            result = await review(client,data)
            if result=="waiting":
                store.update(jid,key,data,"waiting",max(1,data["start_at"]+600-time.time()))
        else:
            result = await start(client,jid,key,data)
    finally:
        client.flood_sleep_threshold = original
        if not reuse:
            await client.disconnect()
    if result!="waiting":
        data["result"] = result
        store.update(jid,key,data,"ready")


async def tick(shared=None):
    if not os.getenv("LF_EPOCH") or not store.wakefile().exists():
        return
    try:
        store.wakefile().unlink(missing_ok=True)
        cloud_guard.guard()
        job = store.due()
        if not job:
            return
        try:
            await asyncio.wait_for(process(job,shared),timeout=85)
            print("LF customer check step complete",flush=True)
        except Exception as exc:
            jid,key,data,_,age,_ = job
            print("LF customer check step",type(exc).__name__,flush=True)
            if data.get("start_id") and age<1500:
                store.update(jid,key,data,"waiting",60)
            else:
                data["result"]="unknown"
                store.update(jid,key,data,"ready")
    except Exception as exc:
        print("LF customer check unavailable",type(exc).__name__,flush=True)
