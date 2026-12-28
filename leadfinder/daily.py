"""Daily search ledger, persisted in the same checkpoint as the candidates."""
from datetime import datetime, timedelta
from outreach_rules import TASHKENT

def now():
    return datetime.now(TASHKENT)

def begin(state, day, names, catalog, limit):
    prev = getattr(state, "daily", None) or {}
    if prev.get("day") == day:
        if list(prev["rows"]) != names:
            raise RuntimeError("Session list changed during search")
        return prev
    fresh = [q for q in catalog if q[0] not in state.queries_done]
    cursor = prev.get("cursor", 0)
    import random
    pool = list(fresh)
    random.Random(day).shuffle(pool)
    if not fresh and catalog:
        cursor %= len(catalog)
        mixed = list(catalog)
        random.Random('Leadfinder rotation v1').shuffle(mixed)
        pool = mixed[cursor:] + mixed[:cursor]
    batch = pool[:limit] if limit else pool
    if not fresh:
        cursor += len(batch)
    random.Random(day).shuffle(batch)
    rows = {}
    for i, name in enumerate(names):
        count = (len(batch) + len(names) - i - 1) // (len(names) - i)
        until = prev.get("rows", {}).get(name, {}).get("until")
        rows[name] = dict(tasks=batch[:count], done=0, channels=0, users=0,
                          status="pending", until=until, attempts=0)
        batch = batch[count:]
    state.daily = dict(day=day, rows=rows, cursor=cursor, refresh=not fresh,
                       started=now().isoformat())
    return state.daily

def eligible(row):
    if row["status"] in ("done","budget"):
        return False
    if row["until"] and datetime.fromisoformat(row["until"]) > now():
        row["status"] = "wait"
        return False
    row.update(status="running", until=None, attempts=row["attempts"]+1)
    row.setdefault("started", now().isoformat())
    return True

def pause(row, seconds):
    row.update(status="wait", until=(now()+timedelta(seconds=seconds)).isoformat())

def finish(batch):
    rows = batch["rows"]
    if not rows or any(r["status"] not in ("done","wait","budget") for r in rows.values()):
        raise RuntimeError("Unfinished search")
    if not any(r["status"] in ("done","budget") or r["done"] for r in rows.values()):
        raise RuntimeError("No account completed any work")
    return dict(day=batch["day"], started=batch["started"], ended=now().isoformat(),
                refresh=batch["refresh"], accounts=[n for n,r in rows.items() if r["status"]=="done"],
                rows={n:dict({k:v for k,v in r.items() if k!="tasks"}, planned=len(r["tasks"]))
                      for n,r in rows.items()})
