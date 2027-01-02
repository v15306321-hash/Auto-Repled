"""Offline regression tests using a synthetic encrypted snapshot, no real accounts."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid
import zlib

import cloud_state
import cloud_store as cloud
import working_state as working
import quota


class DB:
    def __init__(self):
        self.rows={}
        self.reads=[]
        self.manifest={}
        self.writes=0
        self.fail=False

    def __enter__(self):
        self.saved=(self.rows.copy(),self.manifest.copy())
        return self

    def __exit__(self,err,*args):
        if err:
            self.rows,self.manifest=self.saved

    def cursor(self,**kw):
        return Cursor(self)

    def execute(self,sql,params):
        if "SELECT count(*),min" in sql:
            keys=sorted(k for k in self.rows if k.startswith("state.json:"))
            row=(len(keys),keys[0],keys[-1],sum(len(self.rows[k]) for k in keys))
        elif "SELECT body FROM lf_blob" in sql:
            key=params[1]
            self.reads.append(key)
            row=(self.rows[key],)
        elif "SELECT count(*) FROM lf_blob" in sql:
            row=(sum(k.startswith(params[1]+":") for k in self.rows),)
        elif "WITH sized AS" in sql:
            self.reads.extend(params[1])
            return SimpleNamespace(fetchall=lambda:[(k,self.rows[k]) for k in params[1]])
        elif "SELECT 1 FROM lf_blob" in sql:
            row=None
        elif "SELECT manifest FROM lf_snapshot" in sql:
            row=(cloud.seal(self.sid,"manifest",json.dumps(self.manifest).encode()),)
        elif "UPDATE lf_snapshot" in sql:
            if self.fail:
                raise RuntimeError("simulated interrupted transaction")
            self.manifest=json.loads(cloud.unpack(self.sid,"manifest",params[0]))
            row=None
        elif "DELETE FROM lf_blob" in sql:
            assert len(params)==3 and params[1].startswith(working.PREFIX)
            for k in list(self.rows):
                if k.startswith(params[1]+":") and int(k.split(":")[1])>=params[2]:
                    del self.rows[k]
            row=None
        else:
            raise AssertionError(sql)
        return SimpleNamespace(fetchone=lambda:row)


class Cursor:
    def __init__(self,db):
        self.db=db

    def __enter__(self):
        return self

    def __exit__(self,*args):
        pass

    def execute(self,sql,params):
        self.keys=sorted(k for k in self.db.rows if k.split(":")[0] in params[1])

    def __iter__(self):
        for k in self.keys:
            self.db.reads.append(k)
            yield k,self.db.rows[k]

    def executemany(self,sql,rows):
        for sid,key,body in rows:
            assert key.startswith(working.PREFIX)
            self.db.writes+=1
            self.db.rows[key]=body


class LayerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()
        self.db=DB()
        self.sid=self.db.sid=uuid.uuid4()
        for ctx in (patch.dict(os.environ, {"LF_KEY":os.urandom(32).hex(), "LF_EPOCH":str(uuid.uuid4()),
                                            "LF_ID":str(self.sid)},clear=True),
                    patch.object(cloud,"connect",return_value=self.db),
                    patch.object(cloud,"REQUIRED",{"state.json","outreach.json"}),
                    patch.object(cloud,"ROOT",self.root)):
            ctx.start()
            self.addCleanup(ctx.stop)
        self.daily={"day":"2027-01-01","rows":{"example":{"done":3,"until":"2027-01-04T00:00:00+05:00"}}}
        self.base={"daily":self.daily,"queries_done":["test","тест"],"candidates":{
            "c7":{"key":"c7","id":7,"kind":"channel","msgs":[{"text":"x"*6000}],"enriched":True}}}
        self.archive("state.json",self.base,512)
        self.archive("outreach.json",{"sent":{"synthetic":{"date":"2027-01-01"}}},512)
        self.old=self.db.rows.copy()

    def archive(self,name,data,size):
        raw=json.dumps(data,ensure_ascii=False).encode()
        self.db.manifest[name]=hashlib.sha256(raw).hexdigest()
        for i in range(0,len(raw),size):
            key=f"{name}:{i//size:06d}"
            self.db.rows[key]=cloud.seal(self.sid,key,zlib.compress(raw[i:i+size]))

    def restore(self):
        d=self.root/uuid.uuid4().hex
        cloud.ROOT=d
        cloud.restore(self.sid,d,index=True,layered=True)
        self.assertIn("synthetic",json.loads((d/"outreach.json").read_bytes())["sent"])
        obj=cloud_state.load(SimpleNamespace(path=d/"state.json",candidates={}))
        self.addCleanup(obj.spool.close)
        return obj

    def test_restart_progress_without_rewriting_archive(self):
        state=self.restore()
        self.assertEqual(set(self.db.reads),{"state.json:000000","outreach.json:000000"})
        self.assertEqual(state.daily,self.daily)
        self.assertEqual(state.queries_done,{"test","тест"})
        state.queries_done.add("additional")
        state.candidates["c8"]={"key":"c8","kind":"channel","id":8,"msgs":[{"text":"abc"}]}
        working.publish(state,cloud,cloud_state.write)
        self.db.reads.clear()
        again=self.restore()
        self.assertFalse(any(k.startswith("state.json:") for k in self.db.reads))
        self.assertEqual(again.candidates["c8"].get("msgs"),[{"text":"abc"}])
        self.assertIn("additional",again.queries_done)
        self.assertEqual(again.daily,self.daily)
        self.db.writes=0
        again.daily["rows"]["example"]["done"]+=1
        working.publish(again,cloud,cloud_state.write)
        self.assertEqual(self.db.writes,1)
        self.assertEqual(self.restore().daily["rows"]["example"]["done"],4)
        self.assertTrue(all(self.db.rows[k]==v for k,v in self.old.items()))

    def test_fail_closed_and_rollback(self):
        state=self.restore()
        self.db.fail=True
        with self.assertRaises(RuntimeError):
            working.publish(state,cloud,cloud_state.write)
        self.assertEqual(self.db.rows,self.old)
        self.assertEqual(state.layer["seq"],0)
        self.db.fail=False
        working.publish(state,cloud,cloud_state.write)
        previous=self.db.rows.copy()
        stale=cloud_state.load(SimpleNamespace(path=state.path,candidates={}))
        self.addCleanup(stale.spool.close)
        state.queries_done.add("new")
        working.publish(state,cloud,cloud_state.write)
        stale.queries_done.add("stale")
        with self.assertRaises(RuntimeError):
            working.publish(stale,cloud,cloud_state.write)
        self.assertIn("new", self.restore().queries_done)
        self.assertTrue(all(self.db.rows[k]==v for k,v in self.old.items()))

    def test_bad_tag_and_missing_archive_block(self):
        self.db.rows["state.json:000000"]=b"0"*70
        with self.assertRaises(cloud.InvalidTag):
            self.restore()
        self.db.rows=self.old.copy()
        del self.db.rows["state.json:000003"]
        with self.assertRaises(ValueError):
            self.restore()

    def test_active_layer_corruption_does_not_bootstrap(self):
        state=self.restore()
        working.publish(state,cloud,cloud_state.write)
        self.db.rows[working.name_for(1)+":000000"]=b"x"*40
        with self.assertRaises(cloud.InvalidTag):
            self.restore()

    def test_rotation_keeps_preceding_segments_and_waits(self):
        state=self.restore()
        state.candidates={"c1":{"enriched":True},"c2":{"enriched":False,"msgs":[{"text":"test"}]}}
        working.publish(state,cloud,cloud_state.write)
        prior=self.db.rows.copy()
        with patch.object(working,"ROTATE_AT",1):
            working.rotate(state,"2027-01-01")
            self.assertIn("c1",state.candidates)
            working.rotate(state,"2027-01-02")
            self.addCleanup(state.spool.close)
        working.publish(state,cloud,cloud_state.write)
        again=self.restore()
        self.assertEqual(again.layer["seq"],2)
        self.assertEqual(again.daily,self.daily)
        self.assertEqual(again.candidates["c2"].get("msgs"),[{"text":"test"}])
        self.assertTrue(all(self.db.rows[k]==v for k,v in prior.items()))

    def test_header_and_windows(self):
        raw=json.dumps(self.base,ensure_ascii=False).encode()
        self.assertEqual(working.header([raw[:8],raw[8:120],raw[120:]])["daily"],self.daily)
        self.assertEqual(dict(working.window_records(raw)),self.base["candidates"])
        self.assertEqual(dict(working.window_records(raw[:-200])),{})
        with self.assertRaises(ValueError):
            working.header([b'{"candidates":{}}'])
        with self.assertRaises(ValueError):
            working.latest({"state.json":"x","lf-work-000002.json":"y"})
        with self.assertRaises(RuntimeError):
            cloud.checkpoint(self.root/"state.json")

    def test_reserve_cached_no_reupload_or_duplicate(self):
        self.base["candidates"]["c7"]["msgs"]=[{"text":"hello"}]
        self.db.rows={k:v for k,v in self.db.rows.items() if not k.startswith("state.json:")}
        self.archive("state.json",self.base,512)
        state=self.restore()
        with patch.object(quota,"view",return_value=dict(resources={"neon":
                dict(limit=129032000,day=2500000,cap=4000000000,month=150000000)})):
            working.supplement(state,"2027-01-02",cloud)
            self.assertEqual(state.candidates["c7"].get("msgs"),[{"text":"hello"}])
            self.assertTrue(state.read_only_reserve)
            self.db.reads.clear()
            working.supplement(state,"2027-01-02",cloud)
            self.assertEqual(self.db.reads,[])
            self.assertEqual(len(state.candidates),1)
            with self.assertRaises(RuntimeError):
                working.publish(state,cloud,cloud_state.write)

    def test_temporary_budget(self):
        self.assertEqual(quota.daily_cap("2027-01-02","neon"),195000000)
        self.assertEqual(quota.daily_cap("2027-01-03","neon"),129032000)
        self.assertEqual(quota.daily_cap("2027-01-02","render"),64516000)
        self.assertEqual(quota.MONTH["neon"],4000000000)


class Guards(unittest.TestCase):
    def test_reserving_same_peer_twice_or_exceeding_30_fails(self):
        import cloud_guard
        seen=set()
        budget=set()
        class GuardDB:
            def __enter__(self):
                return self
            def __exit__(self,*args):
                pass
            def execute(self,sql,args):
                row=None
                if "count(*) FROM lf_greeting_budget" in sql:
                    row=(len(budget),)
                elif "INSERT INTO lf_greeting_budget" in sql:
                    budget.add(args)
                elif "INSERT INTO lf_reserved" in sql:
                    if args not in seen:
                        seen.add(args)
                        row=args
                elif "pg_advisory_xact_lock" not in sql:
                    raise AssertionError(sql)
                return SimpleNamespace(fetchone=lambda:row)
        with patch.dict(os.environ,{"LF_EPOCH":str(uuid.uuid4()),"LF_ID":str(uuid.uuid4()),
                                    "LF_KEY":os.urandom(32).hex()},clear=True), \
                patch.object(cloud,"connect",return_value=GuardDB()),patch.object(cloud,"active"):
            day="2027-01-02"
            cloud_guard.reserve("greeting",1,day=day)
            with self.assertRaises(cloud_guard.AlreadyReserved):
                cloud_guard.reserve("greeting",1,day=day)
            for i in range(2,31):
                cloud_guard.reserve("greeting",i,day=day)
            with self.assertRaises(cloud_guard.DayFull):
                cloud_guard.reserve("greeting",31,day=day,limit=50)
            self.assertEqual(len(seen),30)
            self.assertEqual(len(budget),30)

    def test_carryover_is_billed_once(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{"LF_RUNTIME":tmp},clear=True), \
                patch.object(quota,"today",return_value="2027-01-02"):
            class MeterDB:
                def __init__(self,booked):
                    self.booked=booked
                def execute(self,sql,params):
                    if "jsonb_each_text" in sql:
                        from datetime import date
                        return [(date(2027,1,2),k,v) for k,v in self.booked.items()]
                    return []
            db=MeterDB({})
            quota.sync(db)
            quota.record("snapshot",2700000)
            quota.sync(db)
            self.assertEqual(quota.view()["resources"]["neon"]["day"],149124068)
            with tempfile.TemporaryDirectory() as restarted, patch.dict(os.environ,{"LF_RUNTIME":restarted}):
                quota.sync(MeterDB({"legacy_restore":146424068,"snapshot":2700000}))
                self.assertEqual(quota.view()["resources"]["neon"]["day"],149124068)
            with tempfile.TemporaryDirectory() as synced, patch.dict(os.environ,{"LF_RUNTIME":synced}):
                quota.sync(MeterDB({"snapshot":146524068}))
                self.assertEqual(quota.view()["resources"]["neon"]["day"],146524068)

    def test_memory_guard_uses_single_container_working_set(self):
        with tempfile.TemporaryDirectory() as path:
            root=Path(path)
            (root/"memory.max").write_text("536870912")
            (root/"memory.current").write_text("441000000")
            (root/"memory.stat").write_text("inactive_file 21000000\n")
            self.assertEqual(quota.working_memory(root,root),(420000000,"cgroup"))
            (root/"memory.max").write_text("max")
            for i in ("1","2"):
                (root/i).mkdir()
                (root/i/"smaps_rollup").write_text("Pss: 120000 kB\n")
                (root/i/"status").write_text("VmRSS: 230000 kB\n")
            self.assertEqual(quota.working_memory(root,root),(240000*1024,"pss"))
            (root/"2"/"smaps_rollup").unlink()
            self.assertEqual(quota.working_memory(root,root),(350000*1024,"rss-fallback"))
