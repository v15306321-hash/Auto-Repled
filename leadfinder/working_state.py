"""Copy-on-write search state. The encrypted legacy snapshot stays immutable.

Only the newest segment is writable. Its complete query ledger and Telegram
waits follow it across rotations. Outreach/peer reservations are independent.
"""
from datetime import date
import json
import re
import zlib

BASE = "state.json"
PREFIX = "lf-work-"
HEADER_MAX = 4 * 1048576
ROTATE_AT = 24 * 1048576
POST_LIMIT = 12 * 1048576
RECORD = re.compile(rb'(?:[,{]\s*)"([cu]\d{1,22})"\s*:\s*(?=\{)')


def name_for(seq):
    if not 1 <= seq <= 999999:
        raise ValueError("Invalid search segment")
    return f"{PREFIX}{seq:06d}.json"


def latest(manifest):
    if BASE not in manifest:
        raise ValueError("Original state absent")
    names = sorted(k for k in manifest if k.startswith(PREFIX))
    if names != [name_for(n + 1) for n in range(len(names))]:
        raise ValueError("Broken search segment sequence")
    return len(names)


def origin(manifest, seq):
    if not seq:
        return dict(version=1, base=manifest[BASE], seq=0, parent=manifest[BASE])
    parent = manifest[name_for(seq-1)] if seq > 1 else manifest[BASE]
    return dict(version=1, base=manifest[BASE], seq=seq, parent=parent)


def header(parts):
    # Both cloud writers put daily + queries_done before candidates. No empty
    # fallback for an unsupported format, incomplete header or decryption error.
    buf = bytearray()
    for block in parts:
        buf.extend(block)
        if len(buf) > HEADER_MAX:
            break
        match = re.search(rb',\s*"candidates"\s*:\s*\{', buf)
        if match:
            record = json.loads(buf[:match.start()] + b'}')
            if not isinstance(record.get("queries_done"), list) or "daily" not in record:
                break
            if not all(isinstance(q, str) for q in record["queries_done"]):
                break
            if record["daily"] is not None and not isinstance(record["daily"], dict):
                break
            return record
    raise ValueError("Search ledger missing or incomplete")


def block(db, sid, name, number, cloud):
    key = f"{name}:{number:06d}"
    row = db.execute("SELECT body FROM lf_blob WHERE snapshot=%s AND name=%s", (sid,key)).fetchone()
    if not row:
        raise ValueError("Missing search block")
    cloud.quota.record("snapshot", len(row[0])+64)
    return zlib.decompress(cloud.unpack(sid,key,row[0]))


def select_files(db, sid, root, manifest, cloud):
    """Only the live restore uses this filter. Full exports keep every file."""
    seq = latest(manifest)
    # A partial restore still requires a contiguous, nonempty legacy archive.
    n, first, last, size = db.execute("""
        SELECT count(*),min(name),max(name),sum(pg_column_size(body))
        FROM lf_blob WHERE snapshot=%s AND name ~ '^state[.]json:[0-9]{6}$'
        """,(sid,)).fetchone()
    if not n or first != "state.json:000000" or last != f"state.json:{n-1:06d}" or not size:
        raise ValueError("Incomplete search archive")
    expected = origin(manifest, seq)
    if not seq:
        info = header(block(db,sid,BASE,i,cloud) for i in range(min(n,64)))
        if set(info) != {"daily","queries_done"}:
            raise ValueError("Unexpected legacy ledger")
        # Preserve the entire authenticated schedule, cursor, done queries
        # and account waits. Candidates stay in the read-only legacy layer.
        info.update(layer=expected,candidates={})
        (root/BASE).write_text(json.dumps(info,ensure_ascii=False),encoding="utf8")
    del manifest[BASE]
    for i in range(1,seq):
        del manifest[name_for(i)]
    return expected, size


def finish(root, expected, cloud, sid):
    seq = expected["seq"]
    if seq:
        src = root/name_for(seq)
        src.replace(root/BASE)
        # Index authentication includes the local filename. Re-seal the
        # validated list under state.json instead of renaming the envelope.
        hint = cloud.index_path(src)
        if hint.exists():
            digest = cloud.digest(root/BASE)
            hashes = cloud.previous_blocks(src,sid,digest)
            if hashes:
                cloud.save_index(root/BASE,sid,digest,hashes)
            hint.unlink(missing_ok=True)
    with (root/BASE).open("rb") as stream:
        info = header(iter(lambda:stream.read(65536), b""))
    if info.get("layer") != expected:
        raise ValueError("Wrong parent for active search segment")


def rotate(state, day):
    if not getattr(state,"layer",None) or not state.layer["seq"]:
        return
    if (state.daily or {}).get("day") == day or (state.path.stat().st_size < ROTATE_AT and state.spool.seek(0,2)<POST_LIMIT):
        return
    # A previously committed segment is retained, never overwritten with a
    # subset. Keep unfinished records in the active queue for enrichment.
    state.candidates = {k:v for k,v in state.candidates.items() if not v.get("enriched")}
    # Pending rows may still point at the original spool. Copy their payloads
    # before releasing storage used by completed candidates.
    import tempfile
    from cloud_state import Candidate
    spool=tempfile.TemporaryFile()
    for key,row in state.candidates.items():
        state.candidates[key]=Candidate(row.materialize() if hasattr(row, "materialize") else dict(row),spool)
    state.spool.close()
    state.spool=spool
    state.new_segment = True


def publish(state, cloud, writer):
    """CAS on active epoch, parent and last committed digest, in one transaction."""
    if getattr(state,"read_only_reserve",False):
        raise RuntimeError("Reserve is read-only")
    sid,epoch = cloud.identity()
    path = state.path
    if path.parent.resolve()!=cloud.ROOT or path.name!=BASE:
        raise ValueError("Wrong live search path")
    old = state.layer
    seq = old["seq"]
    roll = not seq or getattr(state,"new_segment",False)
    target = seq + int(roll)
    key = name_for(target)
    tmp = path.with_suffix(".partial")
    # Metadata and the new file are constructed before taking the row lock.
    if roll:
        state.layer = dict(old, seq=target, parent=state.committed if seq else old["base"])
    try:
        writer(state,tmp)
        digest = cloud.digest(tmp)
        with cloud.connect() as db:
            manifest = cloud.active(db,sid,epoch)
            if latest(manifest)!=seq or origin(manifest,seq)!=old:
                raise RuntimeError("Stale search generation")
            if seq and manifest[name_for(seq)]!=state.committed:
                raise RuntimeError("Stale search writer")
            if not roll and digest==state.committed:
                tmp.unlink()
                return
            if roll and db.execute("SELECT 1 FROM lf_blob WHERE snapshot=%s AND split_part(name,':',1)=%s LIMIT 1",
                                   (sid,key)).fetchone():
                raise RuntimeError("Unexpected existing search segment")
            blocks = cloud.put(db,sid,tmp,state_hash=None if roll else state.committed,
                               layer_name=key,hint=path)
            if not blocks or cloud.digest(tmp)!=digest:
                raise RuntimeError("Incomplete search checkpoint")
            manifest[key] = digest
            db.execute("UPDATE lf_snapshot SET manifest=%s WHERE id=%s AND active AND epoch=%s",
                       (cloud.seal(sid,"manifest",json.dumps(manifest).encode()),sid,epoch))
        tmp.replace(path)
    except BaseException:
        state.layer=old
        tmp.unlink(missing_ok=True)
        raise
    state.committed=digest
    state.new_segment=False
    cloud.save_index(path,sid,digest,blocks)


def window_records(raw):
    """Only complete, independently identifiable candidate objects in a window."""
    decoder = json.JSONDecoder()
    # A cut UTF-8 sequence can occur at window boundaries, never inside a row.
    data = raw.decode("utf8","surrogateescape")
    pattern = re.compile(RECORD.pattern.decode("ascii"))
    pos=0
    while True:
        match=pattern.search(data,pos)
        if not match:
            return
        try:
            rec,end=decoder.raw_decode(data,match.end())
        except json.JSONDecodeError:
            return
        key=match[1]
        if (isinstance(rec,dict) and rec.get("key")==key
                and str(rec.get("id"))==key[1:]
                and rec.get("kind")==("channel" if key[0]=="c" else "user")):
            yield key,rec
        pos=end


def supplement(state, day, cloud):
    """Rotate a bounded read-only reserve at plan time, shared by scheduling."""
    if not getattr(state,"layer",None) or cloud.quota.paused():
        return
    sid,epoch=cloud.identity()
    day=date.fromisoformat(day).isoformat()
    target=state.path.parent/("reserve-"+day+"-"+str(state.layer["seq"])+".cache")
    tag="reserve:"+day+":"+state.layer["base"]+":"+str(state.layer["seq"])
    if target.exists():
        records=json.loads(zlib.decompress(cloud.unpack(sid,tag,target.read_bytes())))
    else:
        records={}
        ordinal=date.fromisoformat(day).toordinal()
        with cloud.connect() as db:
            manifest=cloud.active(db,sid,epoch)
            seq=latest(manifest)
            if origin(manifest,seq)!=state.layer or (seq and manifest[name_for(seq)]!=state.committed):
                raise RuntimeError("Outdated reserve generation")
            sources=[BASE]
            if seq>1:
                sources.insert(0,name_for(1+ordinal%(seq-1)))
            for name in sources:
                # Limit data fetched before it leaves Postgres. No contact IDs
                # or query text appear in the telemetry.
                n=db.execute("""SELECT count(*) FROM lf_blob WHERE snapshot=%s
                               AND split_part(name,':',1)=%s""",(sid,name)).fetchone()[0]
                if not n:
                    raise ValueError("Missing reserve")
                count=4 if name==BASE else 48
                start=(ordinal%((n+count-1)//count))*count
                keys=[f"{name}:{i:06d}" for i in range(start,min(n,start+count+2))]
                remaining=cloud.quota.view()["resources"]["neon"]
                room=min(4000000,remaining["limit"]-remaining["day"]-2000000,
                         remaining["cap"]-remaining["month"]-2000000)
                if room<=0:
                    break
                rows=db.execute("""WITH sized AS (
                    SELECT name, sum(pg_column_size(body)+96) OVER (ORDER BY name) AS total
                    FROM lf_blob WHERE snapshot=%s AND name=ANY(%s))
                    SELECT b.name,b.body FROM lf_blob b JOIN sized USING(name)
                    WHERE b.snapshot=%s AND sized.total<=%s ORDER BY b.name""",
                    (sid,keys,sid,int(room))).fetchall()
                cloud.quota.record("snapshot",sum(len(b)+96 for _,b in rows))
                buf=bytearray()
                for i,(key,body) in enumerate(rows):
                    if key!=keys[i]:
                        raise ValueError("Invalid reserve sequence")
                    buf.extend(zlib.decompress(cloud.unpack(sid,key,body)))
                    if len(buf)>=5242880:
                        break
                for key,row in window_records(buf):
                    if row.get("enriched") and not row.get("error") and key not in state.candidates:
                        records.setdefault(key,row)
                del buf,rows
        raw=json.dumps(records,ensure_ascii=False,separators=(",",":")).encode()
        tmp=target.with_suffix(".partial")
        tmp.write_bytes(cloud.seal(sid,tag,zlib.compress(raw,1)))
        tmp.replace(target)
        for old in target.parent.glob("reserve-????-??-??-*.cache"):
            if old!=target:
                old.unlink(missing_ok=True)
    from cloud_state import Candidate
    for key,row in records.items():
        if key not in state.candidates:
            state.candidates[key]=Candidate(row,state.spool)
    state.read_only_reserve=True
