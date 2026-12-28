"""Read a complete, pre-reviewed album. Never send a partial set or an external URL."""
import asyncio
from hashlib import sha256
from aiogram.types import BufferedInputFile, InputMediaVideo
from leadfinder import cloud_store

VERSION = "web01"
_gate = asyncio.Semaphore(1)
_cache = {}


def load(niche):
    with cloud_store.connect() as db:
        db.execute("SET TRANSACTION READ ONLY")
        rows = db.execute("""
            SELECT position, source_name, digest, content FROM public.lf_demo_video
            WHERE edition=%s AND niche=%s ORDER BY position LIMIT 4
        """, (VERSION, niche), binary=True).fetchall()
    if [row[0] for row in rows] != [1,2,3] or len({r[2] for r in rows}) != 3:
        raise ValueError("No complete set")
    cloud_store.quota.record("video",sum(len(row[3]) for row in rows))
    files = []
    for pos, name, digest, data in rows:
        if len(data) > 8000000 or data[4:8] != b"ftyp" or sha256(data).hexdigest()!=digest:
            raise ValueError("Invalid video")
        files.append(BufferedInputFile(data, filename=f"Design-{pos}.mp4"))
    return files


def cache_tag(bot_id, niche, digests):
    import json
    return sha256(json.dumps([bot_id,VERSION,niche,digests]).encode()).hexdigest()


def lookup(bot_id,niche):
    import json
    with cloud_store.connect() as db:
        rows=db.execute("""SELECT position,digest FROM lf_demo_video
            WHERE edition=%s AND niche=%s ORDER BY position LIMIT 4""",(VERSION,niche)).fetchall()
        if [row[0] for row in rows]!=[1,2,3] or len(set(x[1] for x in rows))!=3:
            raise ValueError("No complete set")
        tag=cache_tag(bot_id,niche,[x[1] for x in rows])
        row=db.execute("SELECT body FROM lf_album_cache WHERE tag=%s",(tag,)).fetchone()
    if row:
        cloud_store.quota.record("reads",len(row[0])+256)
        ids=json.loads(cloud_store.unpack(tag,"album",row[0]))
        if isinstance(ids,list) and len(ids)==3 and all(isinstance(v,str) and v for v in ids) and len(set(ids))==3:
            return tag,ids
    return tag,None


def persist(tag,ids):
    import json
    body=cloud_store.seal(tag,"album",json.dumps(ids).encode())
    with cloud_store.connect() as db:
        db.execute("""INSERT INTO lf_album_cache(tag,body) VALUES (%s,%s)
             ON CONFLICT(tag) DO UPDATE SET body=excluded.body""",(tag,body))


def invalid_reference(exc):
    from aiogram.exceptions import TelegramBadRequest
    return isinstance(exc,TelegramBadRequest) and any(x in str(exc).lower() for x in
        ("wrong file identifier","invalid file id","file_id_invalid","file_reference_expired"))


async def send(bot, conn_id, chat_id, niche, caption, active):
    import logging
    async with _gate:
        import os
        key=(bot.id, VERSION, niche)
        ids=_cache.get(key)
        if not ids and os.getenv("LF_ALBUM_CACHE")!="off":
            try:
                _,ids=await asyncio.to_thread(lookup,bot.id,niche)
            except Exception as exc:
                # A missing table or damaged cache must not prevent validated original uploads.
                logging.warning("Album cache unavailable (%s)",type(exc).__name__)
        for attempt in range(2):
            files=ids or await asyncio.to_thread(load,niche)
            if not active():
                return False
            album=[InputMediaVideo(media=f,supports_streaming=True,caption=caption if i==0 else None)
                   for i,f in enumerate(files)]
            try:
                sent=await bot.send_media_group(chat_id=chat_id,business_connection_id=conn_id,
                                               media=album,request_timeout=110)
            except Exception as exc:
                if attempt or not ids or not invalid_reference(exc):
                    raise
                _cache.pop(key,None)
                ids=None
                continue
            if len(sent)==3 and all(m.video for m in sent):
                received=[m.video.file_id for m in sent]
                if len(set(received))==3:
                    _cache[key]=received
                    if not ids and os.getenv("LF_ALBUM_CACHE")!="off":
                        try:
                            tag=cache_tag(bot.id,niche,[sha256(f.data).hexdigest() for f in files])
                            await asyncio.to_thread(persist,tag,received)
                        except Exception as exc:
                            logging.warning("Album already delivered, cache write skipped (%s)",type(exc).__name__)
            return True
