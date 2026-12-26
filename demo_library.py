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


async def send(bot, conn_id, chat_id, niche, caption, active):
    async with _gate:
        key = (bot.id, VERSION, niche)
        files = _cache.get(key)
        if not files:
            files = await asyncio.to_thread(load, niche)
        if not active():
            return False
        album = [InputMediaVideo(media=f, supports_streaming=True, caption=caption if i==0 else None)
                 for i,f in enumerate(files)]
        try:
            sent = await bot.send_media_group(chat_id=chat_id, business_connection_id=conn_id,
                                              media=album, request_timeout=110)
        except Exception:
            _cache.pop(key,None)
            raise
        if len(sent)==3 and all(m.video for m in sent):
            _cache[key] = [m.video.file_id for m in sent]
        return True
