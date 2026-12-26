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

import certifi
import psycopg
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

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

def connect():
    return psycopg.connect(os.environ["LF_DB"], sslmode="verify-full",
        sslrootcert=certifi.where(),connect_timeout=15,application_name="leadfinder")

def valid(name):
    return bool(re.fullmatch(r"[A-Za-z0-9_.-]+\.(?:json|txt|session)",name))

def cipher():
    return AESGCM(bytes.fromhex(os.environ["LF_KEY"]))

def seal(sid,name,payload):
    nonce=os.urandom(12)
    return nonce+cipher().encrypt(nonce,payload,f"{sid}/{name}".encode())

def unpack(sid,name,body):
    return cipher().decrypt(body[:12],body[12:],f"{sid}/{name}".encode())

def save_index(path,sid,checksum,blocks):
    # Local hint only. Never required for restore, never trusted across versions.
    try:
        raw=json.dumps([checksum,blocks]).encode()
        path.with_suffix(".blocks").write_bytes(seal(sid,"state-index",raw))
    except OSError:
        pass

def previous_blocks(path,sid,checksum):
    from cryptography.exceptions import InvalidTag
    try:
        raw=path.with_suffix(".blocks").read_bytes()
        old,blocks=json.loads(unpack(sid,"state-index",raw))
        if old==checksum:
            return blocks
    except (OSError,ValueError,InvalidTag):
        pass
    return []

def put(db,sid,path,*,state_hash=None):
    name=path.name
    incremental=name=="state.json" and state_hash is not None
    previous=previous_blocks(path,sid,state_hash) if incremental else []
    blocks=[]
    if not previous:
        db.execute("DELETE FROM lf_blob WHERE snapshot=%s AND split_part(name,':',1)=%s",(sid,name))
    with path.open("rb") as f, db.cursor() as cursor:
        def parts():
            i=0
            while True:
                block=f.readline(1048576) if incremental else f.read(1048576)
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
            cursor.executemany("""INSERT INTO lf_blob VALUES(%s,%s,%s)
                ON CONFLICT(snapshot,name) DO UPDATE SET body=excluded.body""",batch)
    if len(previous)>len(blocks):
        db.execute("""DELETE FROM lf_blob WHERE snapshot=%s AND split_part(name,':',1)=%s
                      AND split_part(name,':',2)::int >= %s""",(sid,name,len(blocks)))
    return blocks

def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

def validate(root):
    import ijson
    if not REQUIRED.issubset(p.name for p in root.iterdir()):
        raise ValueError("Incomplete snapshot")
    for f in root.iterdir():
        if f.name=="state.json":
            with f.open("rb") as stream:
                counts=sum(1 for _ in ijson.kvitems(stream,"candidates",use_float=False))
            if not counts:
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

def restore(sid,root,*,index=False):
    root.mkdir(parents=True,exist_ok=True)
    if any(root.iterdir()):
        raise RuntimeError("Refusing to overwrite existing data")
    with connect() as db:
        raw=db.execute("SELECT manifest FROM lf_snapshot WHERE id=%s FOR SHARE",(sid,)).fetchone()[0]
        manifest=json.loads(unpack(sid,"manifest",raw))
        blocks=[]
        with db.cursor(name="restore_files",binary=True) as cur:
            cur.itersize=4
            cur.execute("SELECT name,body FROM lf_blob WHERE snapshot=%s ORDER BY name",(sid,))
            order={}
            for key,body in cur:
                name,number=key.rsplit(":",1)
                if not valid(name) or name not in manifest or int(number)!=order.get(name,0):
                    raise ValueError("Unexpected file or block")
                block=zlib.decompress(unpack(sid,key,body))
                if index and name=="state.json":
                    blocks.append(hashlib.sha256(block).hexdigest())
                with (root/name).open("ab" if name in order else "xb") as f:
                    f.write(block)
                order[name]=int(number)+1
        state_hash=manifest.get("state.json")
        for name in order:
            if digest(root/name)!=manifest.pop(name):
                raise ValueError("Corrupt data")
        if manifest:
            raise ValueError("Missing data")
    validate(root)
    if index and state_hash:
        save_index(root/"state.json",sid,state_hash,blocks)

def active(db,sid,epoch):
    row=db.execute("SELECT manifest FROM lf_snapshot WHERE id=%s AND active AND epoch=%s FOR UPDATE",
                   (sid,epoch)).fetchone()
    if not row:
        raise RuntimeError("Cloud generation inactive")
    return json.loads(unpack(sid,"manifest",row[0]))

def identity():
    return uuid.UUID(os.environ["LF_ID"]),uuid.UUID(os.environ["LF_EPOCH"])

def check():
    sid,epoch=identity()
    with connect() as db:
        active(db,sid,epoch)

def checkpoint(path):
    if not os.environ.get("LF_EPOCH") or path.parent.resolve()!=ROOT or not valid(path.name):
        return
    sid,epoch=identity()
    with connect() as db:
        manifest=active(db,sid,epoch)
        h=digest(path)
        if manifest.get(path.name)==h:
            return
        blocks=put(db,sid,path,state_hash=manifest.get(path.name))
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
                claim(sid)
            restore(sid,work/"data",index=mode=="live")
            print("LF restore verified",sid,flush=True)
            if mode=="verify":
                subprocess.run([sys.executable,"autopilot.py","--dry-run"],cwd=work,check=True)
                print("LF dry run OK",flush=True)
            elif mode=="live":
                check()
                subprocess.run([sys.executable,"cloud_guard.py"],cwd=work,check=True,timeout=210)
                check()
                os.chdir(work)
                os.execv(sys.executable,[sys.executable,"autopilot.py"])

