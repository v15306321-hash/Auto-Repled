"""Encrypted, versioned Leadfinder state. Never bootstrap an empty worker."""
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import uuid
import zlib
from itertools import islice
from pathlib import Path
from contextlib import closing

if __package__:
    from . import quota
else:
    import quota
import certifi
import psycopg
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.exceptions import InvalidTag

ROOT = Path(__file__).resolve().parent / "data"
REQUIRED = {"state.json","autopilot.json","followups.json","outreach.json",
            "leadfinder.session","acc2.session","acc3.session","acc4.session"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS lf_reserved(tag bytea PRIMARY KEY, created timestamptz DEFAULT now());
CREATE TABLE IF NOT EXISTS lf_snapshot (
  id uuid PRIMARY KEY, created timestamptz DEFAULT now(), active boolean DEFAULT false,
  epoch uuid, manifest bytea NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS lf_one_active ON lf_snapshot(active) WHERE active;
CREATE TABLE IF NOT EXISTS lf_blob (
  snapshot uuid REFERENCES lf_snapshot(id), name text, body bytea NOT NULL,
  PRIMARY KEY(snapshot,name));
"""

class Guarded(psycopg.Connection):
    def __exit__(self,kind,value,tb):
        if isinstance(value,psycopg.Error):
            quota.observe_error(value)
        return super().__exit__(kind,value,tb)


def connect():
    quota.require_available()
    try:
        conn=Guarded.connect(os.environ["LF_DB"], sslmode="verify-full",
            sslrootcert=certifi.where(),connect_timeout=15,application_name="leadfinder")
    except psycopg.Error as exc:
        quota.observe_error(exc)
        raise
    quota.connection()
    return conn

def valid(name):
    return bool(re.fullmatch(r"[A-Za-z0-9_.-]+\.(?:json|txt|session)",name))

def cipher():
    return AESGCM(bytes.fromhex(os.environ["LF_KEY"]))

def seal(sid,name,payload):
    nonce=os.urandom(12)
    return nonce+cipher().encrypt(nonce,payload,f"{sid}/{name}".encode())

def unpack(sid,name,body):
    return cipher().decrypt(body[:12],body[12:],f"{sid}/{name}".encode())

def index_path(path):
    return path.with_suffix(".blocks") if path.name=="state.json" else path.with_name(path.name+".blocks")

def save_index(path,sid,checksum,blocks):
    # Local hint only. Never required for restore, never trusted across versions.
    try:
        raw=json.dumps([checksum,blocks]).encode()
        index_path(path).write_bytes(seal(sid,"blocks:"+path.name,raw))
    except OSError:
        pass

def previous_blocks(path,sid,checksum):
    from cryptography.exceptions import InvalidTag
    try:
        raw=index_path(path).read_bytes()
        old,blocks=json.loads(unpack(sid,"blocks:"+path.name,raw))
        if old==checksum:
            return blocks
    except (OSError,ValueError,InvalidTag):
        pass
    return []

def put(db,sid,path,*,state_hash=None,layer_name=None,hint=None):
    name=layer_name or path.name
    if layer_name and not re.fullmatch(r"lf-work-[0-9]{6}[.]json",name):
        raise ValueError("Invalid layer destination")
    incremental=bool(layer_name) or (state_hash is not None and name!="autopilot.json")
    previous=previous_blocks(hint or path,sid,state_hash) if incremental and state_hash else []
    blocks=[]
    if not previous and not layer_name:
        db.execute("DELETE FROM lf_blob WHERE snapshot=%s AND split_part(name,':',1)=%s",(sid,name))
    with path.open("rb") as f, db.cursor() as cursor:
        def parts():
            i=0
            while True:
                block=(f.readline(1048576) if incremental and (name=="state.json" or layer_name)
                       else f.read(32768 if incremental else 1048576))
                if not block and i:
                    break
                key=f"{name}:{i:06d}"
                if incremental:
                    blocks.append(hashlib.sha256(block).hexdigest())
                if i>=len(previous) or blocks[i]!=previous[i]:
                    yield sid,key,seal(sid,key,zlib.compress(block,3))
                i+=1
        rows=parts()
        while batch:=list(islice(rows,8)):
            quota.record("upload",sum(len(row[2])+96 for row in batch))
            cursor.executemany("""INSERT INTO lf_blob VALUES(%s,%s,%s)
                ON CONFLICT(snapshot,name) DO UPDATE SET body=excluded.body""",batch)
    if len(previous)>len(blocks) or (layer_name and not previous and state_hash):
        db.execute("""DELETE FROM lf_blob WHERE snapshot=%s AND split_part(name,':',1)=%s
                      AND split_part(name,':',2)::int >= %s""",(sid,name,len(blocks)))
    return blocks

def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

def validate(root,*,layered=False):
    import ijson
    if not REQUIRED.issubset(p.name for p in root.iterdir()):
        raise ValueError("Incomplete snapshot")
    for f in root.iterdir():
        if f.name=="state.json":
            with f.open("rb") as stream:
                counts=sum(1 for _ in ijson.kvitems(stream,"candidates",use_float=False))
            if not counts and not layered:
                raise ValueError("No candidates")
        elif f.suffix==".json":
            json.loads(f.read_bytes())
        elif f.suffix==".session":
            with closing(sqlite3.connect(f.resolve().as_uri()+"?mode=ro",uri=True)) as db:
                if db.execute("pragma integrity_check").fetchone()!=("ok",):
                    raise ValueError("Bad session")
                if f.name in REQUIRED and not db.execute("select 1 from sessions where length(auth_key)>0").fetchone():
                    raise ValueError("Missing authorization")

def stage(root):
    paths={p.name:p for p in root.iterdir() if p.is_file() and valid(p.name)}
    validate(root)
    sid=uuid.uuid4()
    manifest={name:digest(p) for name,p in paths.items()}
    with connect() as db:
        db.execute(SCHEMA)
        db.execute("INSERT INTO lf_snapshot(id,manifest) VALUES(%s,%s)",
                   (sid,seal(sid,"manifest",json.dumps(manifest).encode())))
        for name,path in paths.items():
            put(db,sid,path)
    print("Staged",sid,len(paths),flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        restore(sid,Path(tmp))
        if manifest!={p.name:digest(p) for p in Path(tmp).iterdir()}:
            raise ValueError("Roundtrip mismatch")
    print("Verified",sid)
    return sid

def update_layout(db,sid,checksum,blocks):
    # A small authenticated index. Its digest binds it to the same commit as lf_blob.
    if len(blocks)<2:
        return
    body=seal(sid,"layout",zlib.compress(json.dumps([checksum,blocks]).encode()))
    db.execute("""INSERT INTO lf_layout VALUES (%s,%s)
        ON CONFLICT(snapshot) DO UPDATE SET body=excluded.body""",(sid,body))
    quota.record("upload",len(body)+96)


def repair(db,sid,local,target,expected):
    """Only reuse bytes verified against the locked manifest. Fall back to restore()."""
    row=db.execute("SELECT body FROM lf_layout WHERE snapshot=%s",(sid,)).fetchone()
    if not row:
        return False
    quota.record("snapshot",len(row[0])+96)
    try:
        checksum,hashes=json.loads(zlib.decompress(unpack(sid,"layout",row[0])))
        if checksum!=expected or not isinstance(hashes,list) or not 1<len(hashes)<65536:
            return False
        missing={}
        with local.open("rb") as f:
            for i,h in enumerate(hashes):
                if hashlib.sha256(f.readline(1048576)).hexdigest()!=h:
                    missing[f"state.json:{i:06d}"]=h
        if len(missing)>min(len(hashes)//2,512):
            return False
        with target.open("xb") as dest,local.open("rb") as src:
            with db.cursor(name="repair_state",binary=True) as cur:
                if missing:
                    cur.itersize=8
                    cur.execute("SELECT name,body FROM lf_blob WHERE snapshot=%s AND name=ANY(%s) ORDER BY name",
                                (sid,list(missing)))
                for i,h in enumerate(hashes):
                    part=src.readline(1048576)
                    name=f"state.json:{i:06d}"
                    if name in missing:
                        got,body=cur.fetchone()
                        quota.record("snapshot",len(body)+64)
                        if got!=name:
                            raise ValueError("Unexpected block")
                        part=zlib.decompress(unpack(sid,got,body))
                    if hashlib.sha256(part).hexdigest()!=h:
                        raise ValueError("Invalid state block")
                    dest.write(part)
        if digest(target)!=expected:
            raise ValueError("Invalid state digest")
        save_index(target,sid,expected,hashes)
        return True
    except (InvalidTag,OSError,ValueError,TypeError,zlib.error):
        target.unlink(missing_ok=True)
        return False


def restore(sid,root,*,index=False,cache=None,layered=False):
    root.mkdir(parents=True,exist_ok=True)
    if any(root.iterdir()):
        raise RuntimeError("Refusing to overwrite existing data")
    with connect() as db:
        raw=db.execute("SELECT manifest FROM lf_snapshot WHERE id=%s FOR SHARE",(sid,)).fetchone()[0]
        manifest=json.loads(unpack(sid,"manifest",raw))
        if layered:
            import sys
            if __package__:
                from . import working_state
            else:
                import working_state
            expected,archive_size=working_state.select_files(db,sid,root,manifest,sys.modules[__name__])
        if cache is not None:
            # Only trust content matching the authenticated, locked database manifest.
            for name in list(manifest):
                if not valid(name):
                    raise ValueError("Unsafe path")
                local=cache/name
                if local.is_file() and not local.is_symlink() and digest(local)==manifest[name]:
                    os.link(local,root/name)
                    previous=index_path(local)
                    if previous.is_file() and not previous.is_symlink():
                        os.link(previous,index_path(root/name))
                    manifest.pop(name)
                elif (name=="state.json" and local.is_file() and not local.is_symlink() and index and
                      os.getenv("LF_REPAIR")!="off" and
                      db.execute("SELECT to_regclass('public.lf_layout')").fetchone()[0] and
                      repair(db,sid,local,root/name,manifest[name])):
                    manifest.pop(name)
        blocks={}
        with db.cursor(name="restore_files",binary=True) as cur:
            cur.itersize=16
            if manifest:
                cur.execute("""SELECT name,body FROM lf_blob WHERE snapshot=%s AND
                    split_part(name,':',1)=ANY(%s) ORDER BY name""",(sid,list(manifest)))
            order={}
            for key,body in cur if manifest else ():
                quota.record("snapshot",len(body)+64,buffered=True)
                name,number=key.rsplit(":",1)
                if not valid(name) or name not in manifest or int(number)!=order.get(name,0):
                    raise ValueError("Unexpected file or block")
                block=zlib.decompress(unpack(sid,key,body))
                if index:
                    blocks.setdefault(name,[]).append(hashlib.sha256(block).hexdigest())
                with (root/name).open("ab" if name in order else "xb") as f:
                    f.write(block)
                order[name]=int(number)+1
        quota.flush()
        sums=manifest.copy()
        for name in order:
            if digest(root/name)!=manifest.pop(name):
                raise ValueError("Corrupt data")
        if manifest:
            raise ValueError("Missing data")
    for name,parts in blocks.items():
        save_index(root/name,sid,sums[name],parts)
    if layered:
        working_state.finish(root,expected,sys.modules[__name__],sid)
    validate(root,layered=layered)
    if layered:
        return archive_size

def active(db,sid,epoch):
    row=db.execute("SELECT manifest FROM lf_snapshot WHERE id=%s AND active AND epoch=%s FOR UPDATE",
                   (sid,epoch)).fetchone()
    if not row:
        raise RuntimeError("Cloud generation inactive")
    quota.record("reads",len(row[0])*2)
    return json.loads(unpack(sid,"manifest",row[0]))

def identity():
    return uuid.UUID(os.environ["LF_ID"]),uuid.UUID(os.environ["LF_EPOCH"])

def check():
    sid,epoch=identity()
    with connect() as db:
        active(db,sid,epoch)

def checkpoint(path):
    if os.getenv("LF_EPOCH") and (path.name=="state.json" or path.name.startswith("lf-work-")):
        raise RuntimeError("Only the versioned writer can update live search state")
    if not os.environ.get("LF_EPOCH") or path.parent.resolve()!=ROOT or not valid(path.name):
        return
    sid,epoch=identity()
    with connect() as db:
        manifest=active(db,sid,epoch)
        h=digest(path)
        if manifest.get(path.name)==h:
            return
        blocks=put(db,sid,path,state_hash=manifest.get(path.name))
        if path.name=="state.json" and blocks and os.getenv("LF_REPAIR")!="off" and db.execute("SELECT to_regclass('public.lf_layout')").fetchone()[0]:
            update_layout(db,sid,h,blocks)
        if digest(path)!=h:
            raise RuntimeError("Concurrent write")
        manifest[path.name]=h
        db.execute("UPDATE lf_snapshot SET manifest=%s WHERE id=%s",
                   (seal(sid,"manifest",json.dumps(manifest).encode()),sid))
    if blocks:
        save_index(path,sid,h,blocks)

def claim(sid):
    epoch=uuid.uuid4()
    with connect() as db:
        db.execute(SCHEMA)
        row=db.execute("UPDATE lf_snapshot SET epoch=%s WHERE id=%s AND active RETURNING id",
                       (epoch,sid)).fetchone()
        if not row:
            raise RuntimeError("Cloud switch disabled")
    os.environ["LF_EPOCH"]=str(epoch)

if __name__=="__main__":
    import sys
    import shutil
    import subprocess

    if sys.argv[1:2]==["stage"]:
        stage(Path(sys.argv[2]))
    elif sys.argv[1:2]==["worker"]:
        sid=uuid.UUID(os.environ["LF_ID"])
        mode=os.environ["LF_MODE"]
        if mode=="live" and not all(os.getenv(k) for k in ("TG_API_ID","TG_API_HASH")):
            raise RuntimeError("Telegram configuration missing")
        os.umask(0o077)
        with tempfile.TemporaryDirectory(prefix="lf-") as tmp:
            work=Path(tmp)
            for src in ROOT.parent.glob("*.py"):
                shutil.copyfile(src,work/src.name)
            if mode=="live":
                print("LF worker admission starting",flush=True)
                while True:
                    try:
                        quota.admit()
                        break
                    except RuntimeError as exc:
                        if str(exc)!="Restart cooldown":
                            raise
                        import time
                        seconds=max(1,int(quota.marker("defer"))-int(time.time()))
                        print("LF worker cooldown seconds",seconds,flush=True)
                        time.sleep(seconds)
                print("LF worker admitted",flush=True)
                claim(sid)
            cache=Path(os.environ["LF_CACHE"]) if mode=="live" and os.getenv("LF_CACHE") else None
            if mode=="live":
                before=quota.view()["today"].get("snapshot",0)
                archived=restore(sid,work/"data",index=True,cache=cache,layered=True)
                with connect() as db:
                    quota.sync(db)
                status=quota.view()
                neon=status["resources"]["neon"]
                print("LF worker compact restore bytes",status["today"].get("snapshot",0)-before,
                      "archive",archived,"day",neon["day"],"limit",neon["limit"],flush=True)
            else:
                restore(sid,work/"data")
            if cache:
                # Parent owns the scratch directory. Keep only the validated workspace.
                old=cache.resolve() if cache.is_symlink() else None
                marker=cache.with_suffix(".new")
                marker.unlink(missing_ok=True)
                marker.symlink_to(work/"data",target_is_directory=True)
                marker.replace(cache)
                if old and old.parent.parent==work.parent and old.name=="data" and old.parent.name.startswith("lf-") and old.parent!=work:
                    shutil.rmtree(old.parent)
            print("LF restore verified",sid,flush=True)
            if mode=="verify":
                subprocess.run([sys.executable,"autopilot.py","--dry-run"],cwd=work,check=True)
                print("LF dry run OK",flush=True)
            elif mode=="live":
                check()
                # Replace the restore process instead of holding two Python
                # runtimes and two copies of the DB driver during preflight.
                os.chdir(work)
                os.execv(sys.executable,[sys.executable,"-u","cloud_guard.py","--launch"])
