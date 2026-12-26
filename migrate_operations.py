"""Run locally with LF_MODE=off. Encrypted COPY archive of every public table.
No worker startup or live Telegram actions. The archive is data-only, for an existing schema.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import uuid
import zlib
from psycopg import sql
from leadfinder import cloud_store as cloud,metrics

REQUIRED={"lf_blob","lf_snapshot","lf_reserved","ad_control","ad_dialog","ad_customer","ad_check"}


def backup(db,folder):
    folder.mkdir(mode=0o700,parents=True,exist_ok=False)
    tables=[r[0] for r in db.execute("""SELECT tablename FROM pg_tables WHERE schemaname='public'
                                     ORDER BY tablename""")]
    if not REQUIRED.issubset(tables):
        raise ValueError("Unexpected database")
    archive=str(uuid.uuid4())
    manifest={}
    with db.cursor() as cur:
        for idx,name in enumerate(tables):
            table=sql.Identifier("public",name)
            columns=[row[0] for row in db.execute("""SELECT column_name FROM information_schema.columns
                       WHERE table_schema='public' AND table_name=%s ORDER BY ordinal_position""",(name,))]
            count=db.execute(sql.SQL("SELECT count(*) FROM {}").format(table)).fetchone()[0]
            h=hashlib.sha256()
            parts=0
            with cur.copy(sql.SQL("COPY {} TO STDOUT WITH (FORMAT text)").format(table)) as stream:
                buf=bytearray()
                while True:
                    row=stream.read()
                    if row:
                        buf.extend(row)
                    if len(buf)>=1024*1024 or (not row and buf):
                        key=f"{idx}-{parts}"
                        h.update(buf)
                        (folder/key).write_bytes(cloud.seal(archive,key,zlib.compress(buf,1)))
                        buf.clear()
                        parts+=1
                    if not row:
                        break
            manifest[name]=dict(idx=idx,columns=columns,rows=count,parts=parts,digest=h.hexdigest())
    (folder/"archive").write_bytes(archive.encode()+cloud.seal(archive,"index",json.dumps(manifest).encode()))
    if verify(folder)!=manifest:
        raise RuntimeError("Backup verification failed")
    return manifest


def read_table(folder,archive,info):
    for i in range(info["parts"]):
        key=f"{info['idx']}-{i}"
        yield zlib.decompress(cloud.unpack(archive,key,(folder/key).read_bytes()))


def verify(folder):
    raw=(folder/"archive").read_bytes()
    archive=raw[:36].decode()
    manifest=json.loads(cloud.unpack(archive,"index",raw[36:]))
    for info in manifest.values():
        h=hashlib.sha256()
        rows=0
        for buf in read_table(folder,archive,info):
            h.update(buf)
            rows+=buf.count(b"\n")
        if h.hexdigest()!=info["digest"] or rows!=info["rows"]:
            raise RuntimeError("Archive contents incomplete")
    return manifest


def outreach(db):
    sid,raw=db.execute("SELECT id,manifest FROM lf_snapshot WHERE active FOR SHARE").fetchone()
    expected=json.loads(cloud.unpack(sid,"manifest",raw))
    if not cloud.REQUIRED.issubset(expected):
        raise ValueError("Incomplete active snapshot")
    buf=bytearray()
    for key,body in db.execute("""SELECT name,body FROM lf_blob WHERE snapshot=%s AND
              split_part(name,':',1)='outreach.json' ORDER BY name""",(sid,),binary=True):
        buf.extend(zlib.decompress(cloud.unpack(sid,key,body)))
    if hashlib.sha256(buf).hexdigest()!=expected["outreach.json"]:
        raise ValueError("Outreach mismatch")
    return json.loads(buf)


def migrate(folder,apply=False):
    if os.getenv("LF_MODE")!="off":
        raise RuntimeError("Stop the worker and set LF_MODE=off first")
    if Path(__file__).resolve().parent in folder.resolve().parents:
        raise RuntimeError("Archive must be outside the repository")
    with cloud.connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        raw=outreach(db)
        manifest=backup(db,folder)
        print("Verified encrypted data archive:",len(manifest),"tables")
        if not apply:
            return
        db.execute(Path(__file__).with_name("operations.sql").read_text("utf8"))
        metrics.ingest(db,raw)
        # Existing confirmed controls may contain only the slot time and greeting.
        # Attribute only a unique, exact recorded greeting; never infer missing niches.
        slots={}
        for ident,row in raw.get("sent",{}).items():
            if row.get("at") and row.get("text"):
                slots.setdefault((row["at"],row["text"]),[]).append(dict(row,id=ident))
        for key,body,confirmed in db.execute("SELECT customer,slot,confirmed FROM ad_control",binary=True):
            slot=json.loads(cloud.unpack(key.hex(),"slot",body))
            matches=slots.get((slot.get("at"),slot.get("text")),[])
            if len(matches)==1:
                metrics.contact(db,key,matches[0],confirmed,"")
                db.execute("UPDATE ad_control SET slot=%s WHERE customer=%s",
                    (cloud.seal(key.hex(),"slot",json.dumps(matches[0]).encode()),key))
        for name in REQUIRED:
            current=db.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier("public",name))).fetchone()[0]
            if current!=manifest[name]["rows"]:
                raise RuntimeError("Source counts changed")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("folder",type=Path)
    parser.add_argument("--apply",action="store_true")
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    if args.verify:
        print("Verified",len(verify(args.folder)),"tables")
    else:
        migrate(args.folder,args.apply)
