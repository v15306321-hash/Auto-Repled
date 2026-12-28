"""One optional, date-scoped override for the normal four-account queue."""
import json
import logging
import os
import uuid
import zlib
from datetime import datetime, timedelta, timezone

if __package__:
    from . import config, cloud_store as store
else:
    import config
    import cloud_store as store

TZ = timezone(timedelta(hours=5))


def choices(city, niche):
    words = config.NICHES[niche]["words"]
    places = config.CITIES[city]["queries"]
    return list(dict.fromkeys((f"{w} {c}", niche, city) for w in words for c in places))


def read(db, sid, day):
    return db.execute("SELECT choice, progress FROM lf_daily_topic WHERE snapshot=%s AND day=%s",
                      (sid,day)).fetchone() or (None, None)


def describe(choice, info):
    if not choice:
        return None
    return dict(city=config.CITIES[choice["city"]]["name"], niche=config.NICHES[choice["niche"]]["label"],
                limit=choice["limit"], done=(info or {}).get("counts",{}).get(choice["id"],0))


def request(action, city=None, niche=None, limit=None, date=None):
    today = datetime.now(TZ).date()
    sid = uuid.UUID(os.environ["LF_ID"])
    with store.connect() as db:
        row = db.execute("""SELECT b.body FROM lf_snapshot s JOIN lf_blob b ON b.snapshot=s.id
                           WHERE s.id=%s AND s.active AND b.name='autopilot.json:000000'""",(sid,)).fetchone()
        if not row:
            raise ValueError("Автопилот отключён.")
        pilot = json.loads(zlib.decompress(store.unpack(sid,"autopilot.json:000000",row[0])))
        current, info = read(db,sid,today)
        stage = pilot["stages"].get("search",{}).get("status") if pilot["day"]==str(today) else None
        closed = stage in ("done","failed") or (info is not None and info["remaining"]==0)
        day = today + timedelta(days=int(closed))
        if action!="status":
            if date and date!=str(day):
                raise ValueError("Дата поиска изменилась. Откройте «Поиск» заново.")
            if action=="search":
                if city not in config.CITIES or niche not in config.DEFAULT_NICHES or niche in config.EXCLUDED_NICHES:
                    raise ValueError("Проверьте город и нишу.")
                if not str(limit).isdecimal() or len(str(limit))>4 or not 1<=int(limit)<=config.SEARCH_QUERIES_PER_RUN:
                    raise ValueError("Укажите число от 1 до дневного лимита.")
                available = len(choices(city,niche))
                if int(limit)>available:
                    raise ValueError(f"Для этой темы доступно {available} разных запросов. Уменьшите число.")
                if not closed and info and int(limit)>info["remaining"]:
                    raise ValueError(f'На сегодня осталось {info["remaining"]} запросов.')
                value = json.dumps(dict(city=city,niche=niche,limit=int(limit),id=uuid.uuid4().hex))
            elif action=="cancel":
                value = None
            else:
                raise ValueError("Неизвестная команда.")
            db.execute("""INSERT INTO lf_daily_topic(snapshot,day,choice) VALUES(%s,%s,%s::jsonb)
                       ON CONFLICT(snapshot,day) DO UPDATE SET choice=excluded.choice""",(sid,day,value))
        choice, stats = read(db,sid,day)
        selected = describe(choice, stats)
        label = "завтра" if closed else "сегодня"
        budget = config.SEARCH_QUERIES_PER_RUN
        left = (stats or {}).get("remaining",budget)
        if selected:
            message = (f'{selected["city"]} · {selected["niche"]} · '
                       f'{selected["done"]} из {selected["limit"]} · {label}')
            phase = "done" if selected["done"]>=selected["limit"] else "running"
        else:
            phase = "idle"
            message = "Автопилот выбирает запросы автоматически."
        return dict(day=str(day), tomorrow=bool(closed), remaining=left, budget=budget,
                    phase=phase, message=message, selected=selected,
                    previous=describe(current,info) if closed else None)


def sync(batch):
    sid,epoch=store.identity()
    info = dict(counts=batch.get("topics",{}),
                remaining=sum(len(r["tasks"])-r["done"] for r in batch["rows"].values()
                              if r["status"] not in ("done","wait","budget")))
    with store.connect() as db:
        store.active(db,sid,epoch)
        return db.execute("""INSERT INTO lf_daily_topic(snapshot,day,progress) VALUES(%s,%s,%s::jsonb)
                            ON CONFLICT(snapshot,day) DO UPDATE SET progress=excluded.progress
                            RETURNING choice""",(sid,batch["day"],json.dumps(info))).fetchone()[0]


def poll(batch):
    try:
        return sync(batch)
    except Exception as exc:
        logging.warning("Topic unavailable (%s), using regular queue",type(exc).__name__)
        return None


def pick(batch, row, choice):
    """Swap rather than insert. Already completed slots never move."""
    slot = row["done"]
    original = row["tasks"][slot]
    if not choice or batch.get("topics",{}).get(choice["id"],0) >= choice["limit"]:
        return original, None
    rows = list(batch["rows"].values())
    seen = {q[0] for r in rows for q in r["tasks"][:r["done"]]}
    for task in choices(choice["city"],choice["niche"]):
        if task[0] in seen:
            continue
        for r in rows:
            for j in range(r["done"],len(r["tasks"])):
                if r["tasks"][j][0]==task[0]:
                    r["tasks"][j]=original
                    break
            else:
                continue
            break
        row["tasks"][slot]=task
        return task, choice["id"]
    return original, None
