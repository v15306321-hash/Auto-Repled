"""Shared local budget meter. No connection is opened by the sampling loop."""
import atexit
import os
import sqlite3
import threading
import time
import uuid
from collections import Counter
from contextlib import closing,contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

TZ=timezone(timedelta(hours=5))
DAILY={"render":64516000,"neon":129032000,"cu":80/31}
MONTH={"render":2000000000,"neon":4000000000,"cu":80}
pending=Counter()
lock=threading.RLock()


def today():
    return datetime.now(TZ).date().isoformat()


def runtime():
    return Path(os.environ["LF_RUNTIME"])


@contextmanager
def local():
    with closing(sqlite3.connect(runtime()/"meter.sqlite", timeout=8)) as db,db:
        db.execute("CREATE TABLE IF NOT EXISTS meter(day text,k text,v integer,PRIMARY KEY(day,k))")
        db.execute("CREATE TABLE IF NOT EXISTS flags(k text PRIMARY KEY,v text)")
        yield db


def get(db,k,default=""):
    row=db.execute("SELECT v FROM flags WHERE k=?",(k,)).fetchone()
    return row[0] if row else default


def put(db,k,v):
    db.execute("INSERT OR REPLACE INTO flags VALUES(?,?)",(k,str(v)))


def marker(k,v=None):
    if not os.getenv("LF_RUNTIME"):
        return ""
    with local() as db:
        if v is not None:
            put(db,k,v)
        return get(db,k)


def record(kind,n,buffered=False):
    if not os.getenv("LF_RUNTIME") or not n:
        return
    with lock:
        pending[today(),kind]+=int(n)
        due=not buffered or pending[today(),kind]>=512000
    if due:
        flush()


def flush():
    if not pending or not os.getenv("LF_RUNTIME"):
        return
    with local() as db:
        with lock:
            rows=[(d,k,pending.pop((d,k),0)) for d,k in list(pending)]
        db.executemany("""INSERT INTO meter VALUES(?,?,?)
            ON CONFLICT(day,k) DO UPDATE SET v=v+excluded.v""",rows)


atexit.register(flush)


def observe_error(exc):
    msg=str(exc).lower()
    if ("quota" in msg and "exceed" in msg) or any(t in msg for t in ("exceeded the quota","quota exceeded","exceeded its quota",
                              "exceeded your quota","exceeded the compute","exceeded the data transfer",
                              "http 402","payment required","exceeded the monthly","quota has been exceeded")) or (
            getattr(exc,"sqlstate",None)=="53000" and ("quota" in msg or "limit" in msg)):
        now=datetime.now(timezone.utc)
        end=(now.replace(day=1,hour=0,minute=0,second=0,microsecond=0)+timedelta(days=32)).replace(day=1)
        marker("until",int(end.timestamp()))


def blocked():
    return float(marker("until") or 0)>time.time()


def require_available():
    if blocked():
        raise ConnectionError("Neon monthly quota pause")


def connection():
    if not os.getenv("LF_RUNTIME"):
        return
    now=int(time.time())
    with local() as db:
        last=int(get(db,"connected","0"))
        put(db,"connected",now)
        # Union of estimated five-minute active windows, at the minimum 0.25 CU.
        db.execute("""INSERT INTO meter VALUES(?,'seconds',?) ON CONFLICT(day,k)
                   DO UPDATE SET v=v+excluded.v""",(today(),min(300,max(0,now-last))))
    record("connections",5000)


def working_memory(cgroup=Path("/sys/fs/cgroup"),proc=Path("/proc")):
    """Use container working set, not shared library pages times N processes."""
    try:
        cap=int((cgroup/"memory.max").read_text())
        current=int((cgroup/"memory.current").read_text())
        stats=dict(line.split() for line in (cgroup/"memory.stat").read_text().splitlines())
        inactive=int(stats["inactive_file"])
        if 0<cap<=1024**3 and 0<=inactive<current:
            return current-inactive, "cgroup"
    except (OSError,KeyError,ValueError):
        pass
    total=0
    source="pss"
    for folder in proc.glob("[0-9]*"):
        try:
            pss=next(s for s in (folder/"smaps_rollup").read_text().splitlines() if s.startswith("Pss:"))
            total+=int(pss.split()[1])*1024
        except (OSError,StopIteration,ValueError,IndexError):
            try:
                status=(folder/"status").read_text().splitlines()
                total+=sum(int(s.split()[1])*1024 for s in status if s.startswith("VmRSS:"))
                source="rss-fallback"
            except (OSError,ValueError,IndexError):
                pass
    return total,source


def sample():
    try:
        lines=Path("/proc/net/dev").read_text().splitlines()[2:]
        tx=sum(int(row.split(":")[1].split()[8]) for row in lines if row.split(":")[0].strip()!="lo")
        with local() as db:
            before=int(get(db,"tx",str(tx)))
            put(db,"tx",tx)
        record("tx",max(0,tx-before))
    except (OSError,IndexError,ValueError):
        pass
    try:
        rss,method=working_memory()
        tmp=sum(p.stat().st_size for p in Path("/tmp").rglob("*") if p.is_file() and not p.is_symlink())
        # TemporaryFile spools on Linux are unlinked while still consuming space.
        seen=set()
        for fd in Path("/proc").glob("[0-9]*/fd/*"):
            try:
                name=os.readlink(fd)
                if name.startswith("/tmp/") and name.endswith(" (deleted)") and name not in seen:
                    tmp+=fd.stat().st_size
                    seen.add(name)
            except OSError:
                pass
        with local() as db:
            if not get(db,"method") or (rss>=400000000 and get(db,"peak_day")!=today()):
                print("LF worker memory",method,rss,"tmp",tmp,flush=True)
                put(db,"method",method)
                if rss>=400000000:
                    put(db,"peak_day",today())
            for k,n in (("rss",rss),("tmp",tmp)):
                db.execute("INSERT INTO meter VALUES(?,?,?) ON CONFLICT(day,k) DO UPDATE SET v=max(v,excluded.v)",(today(),k,n))
    except OSError:
        pass


def amounts(row):
    return dict(render=max(row["tx"],row["upload"]+row["telegram"]+row["connections"]),
                neon=row["snapshot"]+row["legacy_restore"]+row["video"]+row["reports"]+row["connections"]+row["reads"],
                cu=round(row["seconds"]/14400,5))


def daily_cap(day,resource):
    # Approved one-day allowance for the transition from a full legacy restore.
    if day=="2027-01-02" and resource=="neon":
        return 195000000
    return DAILY[resource]


def view():
    flush()
    day=today()
    daily,month=Counter(),Counter()
    with local() as db:
        for d,k,v in db.execute("SELECT day,k,v FROM meter WHERE day>=?",(day[:7]+"-01",)):
            # Old container high-water marks are not current RSS/disk usage.
            # Traffic counters still accumulate across all generations.
            if k in ("base:rss","base:tmp"):
                continue
            k=k.removeprefix("base:")
            if k in ("rss","tmp"):
                month[k]=max(month[k],v)
                if d==day:
                    daily[k]=max(daily[k],v)
            else:
                month[k]+=v
                if d==day:
                    daily[k]+=v
    now=datetime.now(TZ)
    elapsed=max((now.hour*60+now.minute)/1440,1/24)
    data={}
    for k,n in amounts(daily).items():
        m=amounts(month)[k]
        data[k]=dict(day=n,month=m,cap=MONTH[k],limit=daily_cap(day,k),
                     days=round(max(0,MONTH[k]-m)*elapsed/n,1) if n else None)
    return dict(resources=data,today=dict(daily),month=dict(month),pause=blocked(),
                until=marker("until"),day=day)


def level(info):
    ratio=max(max(r["day"]/r["limit"],r["month"]/r["cap"]) for r in info["resources"].values())
    return 100 if ratio>=1 else 80 if ratio>=.8 else 0


def paused():
    if not os.getenv("LF_RUNTIME"):
        return False
    return blocked() or marker("pause")==today() or level(view())>=100


def sync(db):
    # Absolute counts by runtime ID make retries idempotent. Never count a previous runtime twice.
    from psycopg.types.json import Jsonb
    with local() as cache:
        cache.execute("BEGIN IMMEDIATE")
        uid=get(cache,"uid") or str(uuid.uuid4())
        put(cache,"uid",uid)
        since=(datetime.now(TZ)-timedelta(days=1)).date().isoformat()
        for day, in cache.execute("SELECT DISTINCT day FROM meter WHERE day>=? AND k NOT LIKE 'base:%'",(since,)):
            row=dict(cache.execute("SELECT k,v FROM meter WHERE day=? AND k NOT LIKE 'base:%'",(day,)))
            if row:
                db.execute("""INSERT INTO lf_usage(day,worker,counts) VALUES(%s,%s,%s)
                            ON CONFLICT(day,worker) DO UPDATE SET counts=excluded.counts""",(day,uid,Jsonb(row)))
        if not get(cache,"loaded"):
            for d,k,v in db.execute("""SELECT day,key,sum(value::bigint) FROM lf_usage,
                 jsonb_each_text(counts) WHERE worker<>%s AND day>=%s GROUP BY day,key""",
                 (uid,today()[:7]+"-01")):
                cache.execute("INSERT OR REPLACE INTO meter VALUES(?,?,?)",(d.isoformat(),"base:"+k,int(v)))
            # The Jan 2 legacy worker finished a full restore before its next
            # meter sync. Carry only the unreported part of that measured load.
            # A separate meter field survives restarts without rewriting history.
            if today()=="2027-01-02":
                booked=cache.execute("""SELECT coalesce(sum(v),0) FROM meter
                        WHERE day=? AND k IN ('base:snapshot','base:legacy_restore','legacy_restore')""",
                        (today(),)).fetchone()[0]
                if booked<146424068:
                    cache.execute("""INSERT INTO meter(day,k,v) VALUES(?,'legacy_restore',?)
                                ON CONFLICT(day,k) DO UPDATE SET v=v+excluded.v""",
                                (today(),146424068-booked))
            put(cache,"loaded",1)
        put(cache,"synced",int(time.time()))


def delay(n):
    return (600,1800,3600)[min(max(n-1,0),2)]


def admit():
    if __package__:
        from . import cloud_store as cloud
    else:
        import cloud_store as cloud
    sid=uuid.UUID(os.environ["LF_ID"])
    with cloud.connect() as db:
        sync(db)
        db.execute("SELECT pg_advisory_xact_lock(hashtext(%s))",(str(sid),))
        count,last=db.execute("SELECT count(*),max(at) FROM lf_runs WHERE snapshot=%s AND day=%s",
                              (sid,today())).fetchone()
        if count>=6:
            marker("stop",today())
            raise RuntimeError("Daily restart cap")
        if last:
            wait=last.timestamp()+delay(count)-time.time()
            if wait>0:
                marker("defer",int(time.time()+wait+1))
                raise RuntimeError("Restart cooldown")
        if paused():
            marker("stop",today())
            raise RuntimeError("Daily budget reached")
        db.execute("INSERT INTO lf_runs(snapshot,day) VALUES(%s,%s)",(sid,today()))
        marker("started_day",today())
        marker("attempt",count+1)


def search_limits(info, remaining=1):
    """Split remaining search capacity across accounts, preserving the final 20%."""
    limits={}
    for k,r in info["resources"].items():
        available=min(r["limit"],max(0,r["cap"]-r["month"]+r["day"]))
        ceiling=available*.8
        limits[k]=min(ceiling,r["day"]+max(0,ceiling-r["day"])/max(1,remaining))
    return limits


def search_full(limits=None):
    if not os.getenv("LF_RUNTIME"):
        return False
    info=view()
    caps=limits or search_limits(info)
    return (info["pause"] or marker("pause")==today() or
            any(r["day"]>=caps[k] for k,r in info["resources"].items()))
