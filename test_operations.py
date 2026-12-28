"""No Telegram traffic. PostgreSQL tests create a disposable local instance only."""
import json
import os
from pathlib import Path
import tempfile
from datetime import datetime,timedelta
import unittest
from unittest.mock import patch
import uuid
import psycopg
import operations as ops
from leadfinder import quota,metrics,cloud_store as cloud,client_store as store

try:
    import pgserver
except ImportError:
    pgserver=None


class Rules(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        env=patch.dict(os.environ,LF_RUNTIME=d.name,LF_ID=str(uuid.uuid4()),LF_KEY=os.urandom(32).hex())
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(quota.flush)

    def test_dates(self):
        now=ops.parse_date("2027-01-02")
        for mode,size,minus in (("1",1,0),("yesterday",1,1),("before",1,2),("7",7,0),("30",30,0)):
            a,b,p=ops.period({"period":mode},now)
            self.assertEqual((b-a).days,size-1)
            self.assertEqual((now-b).days,minus)
            self.assertEqual((a-p).days,size)
        self.assertEqual(ops.period(dict(period="custom",start="2026-12-31",end="2027-01-02"),now)[2],
                         ops.parse_date("2026-12-28"))
        self.assertIsNone(ops.period({"period":"all"},now)[2])

    def test_category_and_input(self):
        self.assertEqual(metrics.niche({"category":"cafe"}),"unknown")
        self.assertEqual(metrics.niche({"category":"dental"}),"dental")
        for s in ("NaN","Inf","-1","1.9901","0","1E1000"):
            with self.assertRaises(ValueError):
                ops.amount(s)

    def test_budget_split(self):
        info=quota.view()
        self.assertAlmostEqual(quota.search_limits(info,4)["render"],quota.DAILY["render"]*.2)
        quota.record("upload",int(quota.DAILY["render"]*.8))
        self.assertTrue(quota.search_full())
        self.assertFalse(quota.paused())
        info["resources"]["render"].update(day=40,month=quota.MONTH["render"]-10)
        self.assertAlmostEqual(quota.search_limits(info,1)["render"],40)

    def test_cost_and_pause(self):
        self.assertEqual([quota.delay(n) for n in range(1,6)],[600,1800,3600,3600,3600])
        quota.record("upload",53000000)
        self.assertEqual(quota.level(quota.view()),80)
        quota.record("telegram",13000000)
        self.assertTrue(quota.paused())
        with patch.object(quota,"today",return_value="2035-01-02"):
            self.assertFalse(quota.paused())

    def test_offline_restart_budget(self):
        import cloud_supervisor
        for i in range(5):
            cloud_supervisor.failed_attempt()
            self.assertFalse(quota.marker("stop"))
        cloud_supervisor.failed_attempt()
        self.assertEqual(quota.marker("stop"),quota.today())

    def test_24_hour_meter_simulation(self):
        # A deterministic input trace, not a prediction of production traffic.
        from datetime import timezone
        now=datetime.now(timezone.utc).timestamp()
        quota.record("snapshot",51000000)
        for h in range(24):
            with patch("time.time",return_value=now+h*3600):
                quota.connection()
                quota.record("upload",750000)
                quota.record("telegram",550000)
                quota.record("reports",100000)
                quota.record("video",500000)
        info=quota.view()
        self.assertEqual(info["resources"]["render"]["day"],31320000)
        self.assertEqual(info["resources"]["neon"]["day"],65520000)
        self.assertEqual(info["resources"]["cu"]["day"],0.5)
        self.assertFalse(quota.paused())

    def test_quota_short_circuit(self):
        quota.observe_error(Exception("Your account has exceeded the quota"))
        with patch.object(cloud.Guarded,"connect") as connect:
            with self.assertRaises(ConnectionError):
                cloud.connect()
            connect.assert_not_called()


@unittest.skipUnless(pgserver,"Install pgserver in an isolated test environment")
class Database(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.server=pgserver.get_server(Path(cls.tmp.name)/"db")
        cls.uri=cls.server.get_uri()

    @classmethod
    def tearDownClass(cls):
        cls.server.cleanup()
        cls.tmp.cleanup()

    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env=patch.dict(os.environ,LF_RUNTIME=folder.name,LF_ID=str(uuid.uuid4()),LF_KEY=os.urandom(32).hex())
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(quota.flush)
        mock=patch.object(cloud,"connect",side_effect=lambda:psycopg.connect(self.uri,connect_timeout=5))
        mock.start()
        self.addCleanup(mock.stop)
        with cloud.connect() as db:
            db.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
            db.execute(cloud.SCHEMA)
            for p in ("customer.sql","operations.sql","operations.sql"):
                db.execute(Path(__file__).with_name(p).read_text("utf8"))
        self.day=quota.today()
        self.now=datetime.now(quota.TZ)
        self.key=store.customer(5,9)
        self.rec=dict(id="sample",date=self.day,at=self.now.isoformat(),category="cafe",
                      niche="food",account="leadfinder",text="Привет",scheduled=True,venue="Тест")
        self.cash=dict(op="cash",kind="income",amount="120.75",customer=self.key.hex(),date=self.day,
                       source="outreach",service="Сайт",currency="USD",request=str(uuid.uuid4()))

    def active_cloud(self):
        sid=uuid.UUID(os.environ["LF_ID"])
        epoch=uuid.uuid4()
        env=patch.dict(os.environ,LF_EPOCH=str(epoch))
        env.start()
        self.addCleanup(env.stop)
        with cloud.connect() as db:
            db.execute("INSERT INTO lf_snapshot(id,active,epoch,manifest) VALUES(%s,true,%s,%s)",
                       (sid,epoch,cloud.seal(sid,"manifest",b"{}")))
        return sid

    def test_inspection_limits_and_review(self):
        from leadfinder import inspections as audit
        self.active_cloud()
        rows=[dict(channel=n,target=f"unique{n}bot",kind="bot") for n in range(6)]
        audit.queue(rows,self.now.date())
        audit.queue(rows,self.now.date())
        jobs=[audit.claim() for i in range(6)]
        self.assertEqual(sum(bool(job) for job in jobs),3)
        jid,data=jobs[0]
        audit.finish(jid,data,"review")
        counts,items=audit.dashboard()
        self.assertEqual(counts["limit"],3)
        self.assertEqual(items[0][0],jid.hex)
        counts,items=audit.dashboard("verified",jid.hex,"verified")
        self.assertEqual(items[0][1]["target"],data["target"])
        with cloud.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM lf_reserved").fetchone()[0],0)
            db.execute("UPDATE lf_inspection SET touched=now()-interval '30 minutes' WHERE status='running'")
        self.assertIsNone(audit.claim())
        self.assertEqual(audit.dashboard()[0]["unknown"],2)

    def test_archive_verified_roundtrip_and_failure(self):
        from types import SimpleNamespace
        from leadfinder import cold
        sid=self.active_cloud()
        posts=[dict(date=(self.now-timedelta(days=120)).isoformat(),text="Доставка @testbot")]
        state=SimpleNamespace(candidates=dict(a=dict(kind="channel",enriched=True,msgs=posts),
                  b=dict(kind="channel",enriched=True,msgs=[dict(date=self.now.isoformat())])))
        with patch.object(cold,"expand",side_effect=ValueError("test mismatch")):
            self.assertEqual(cold.maintain(state),0)
        self.assertEqual(state.candidates["a"]["msgs"],posts)
        quota.marker("archived","")
        self.assertEqual(cold.compact(state),1)
        self.assertNotIn("archive",state.candidates["b"])
        self.assertEqual(state.candidates["a"]["archive_handles"],["testbot"])
        with cloud.connect() as db:
            self.assertEqual(cold.expand(db,sid,state.candidates),dict(a=posts))

    def test_repair_only_bad_blocks(self):
        sid=self.active_cloud()
        root=Path(os.environ["LF_RUNTIME"])
        path=root/"state.json"
        path.write_bytes(b"one\ntwo\nthree\nfour\n")
        expected=cloud.digest(path)
        with cloud.connect() as db:
            blocks=cloud.put(db,sid,path,state_hash="old")
            cloud.update_layout(db,sid,expected,blocks)
            path.write_bytes(b"one\ntwo\nbroken\nfour\n")
            db.execute("DELETE FROM lf_blob WHERE name='state.json:000000'")
            self.assertTrue(cloud.repair(db,sid,path,root/"fixed",expected))
            self.assertEqual(cloud.digest(root/"fixed"),expected)
            db.execute("UPDATE lf_layout SET body=%s",(b"corrupt"*5,))
            self.assertFalse(cloud.repair(db,sid,path,root/"bad",expected))
            self.assertFalse((root/"bad").exists())

    def test_greeting_last_slot_survives_uncertain_send(self):
        import sys
        from leadfinder import cloud_guard
        self.active_cloud()
        with patch.dict(sys.modules,cloud_store=cloud):
            cloud_guard.reserve("greeting",123,day=self.day,occupied=29)
            with self.assertRaises(cloud_guard.DayFull):
                cloud_guard.reserve("greeting",456,day=self.day,occupied=29)
            tomorrow=(self.now+timedelta(days=1)).date().isoformat()
            with self.assertRaises(cloud_guard.AlreadyReserved):
                cloud_guard.reserve("greeting",123,day=tomorrow)
            cloud_guard.reserve("greeting",456,day=tomorrow)

    def test_album_cache_after_restart(self):
        import demo_library as demo
        with cloud.connect() as db:
            db.execute("""CREATE TABLE lf_demo_video(edition text,niche text,position integer,digest text)""")
            for n in (1,2,3):
                db.execute("INSERT INTO lf_demo_video VALUES(%s,'food',%s,%s)",(demo.VERSION,n,str(n)))
        tag,ids=demo.lookup(88,"food")
        self.assertIsNone(ids)
        demo.persist(tag,["abc","xyz","rst"])
        demo._cache.clear()
        self.assertEqual(demo.lookup(88,"food")[1],["abc","xyz","rst"])
        self.assertIsNone(demo.lookup(89,"food")[1])
        with cloud.connect() as db:
            db.execute("UPDATE lf_demo_video SET digest='replaced' WHERE position=2")
        self.assertIsNone(demo.lookup(88,"food")[1])

    def test_funnel_cash_and_follow(self):
        with cloud.connect() as db:
            for _ in range(2):
                metrics.ingest(db,dict(sent={"sample":self.rec},failed={"x":dict(date=self.day)}))
                metrics.facts(db,"found","sample",self.rec)
        store.register(5,9,self.rec)
        row=ops.request({})["current"]["total"]
        self.assertEqual((row["sent"],row["scheduled"]),(0,1))
        for _ in range(2):
            self.assertEqual(store.access(5,9,True,7,"Привет",self.now),"greeting")
            self.assertEqual(store.access(5,9,False,8,"Есть вопрос",self.now),"client")
            store.save(5,9,dict(shown=True))
        data=ops.request({})["current"]
        self.assertEqual([data["total"][k] for k in ("found","sent","reply","interested","offered","inbound","failed")],[1]*7)
        self.assertEqual(data["variants"][0]["replyRate"],100)
        self.assertTrue(data["variants"][0]["small"])
        self.assertEqual(ops.request(dict(op="clients"))["clients"][0]["label"],"Тест")
        ops.request(dict(op="status",customer=self.key.hex(),stage="thinking",note="позже",follow=self.day))
        for _ in range(2):
            ops.request(self.cash)
        ops.request(dict(self.cash,request=str(uuid.uuid4()),kind="expense",amount="20"))
        self.assertFalse(ops.request(dict(op="clients"))["clients"])
        data=ops.request(dict(period="all"))["current"]
        self.assertEqual(data["finance"][0]["profit"],"100.75")
        self.assertEqual(data["variants"][0]["paid"],1)
        ops.request(dict(self.cash,id=self.cash["request"],amount="90"))
        self.assertEqual(ops.request({})["current"]["finance"][0]["profit"],"70.00")
        self.assertEqual(len(ops.request(dict(op="ledger"))["entries"]),2)
        ops.request(dict(op="delete",id=self.cash["request"]))
        self.assertEqual(ops.request(dict(op="clients"))["clients"][0]["note"],"позже")
        store.access(5,9,False,10,"больше не пишите",self.now)
        self.assertFalse(store.permitted(self.key))
        self.assertFalse(ops.request(dict(op="clients"))["clients"])
        self.assertTrue(store.controls()[self.key]["refused"])
        self.assertEqual(ops.request({})["current"]["total"]["stop"],1)
        self.assertIn("Отправлено 1",ops.evening())
        self.assertIsNone(ops.evening())

    def test_budget_restarts(self):
        quota.record("snapshot",420)
        for i in range(6):
            quota.admit()
            self.assertEqual(int(quota.marker("attempt")),i+1)
            if i==0:
                with self.assertRaisesRegex(RuntimeError,"cooldown"):
                    quota.admit()
            with cloud.connect() as db:
                db.execute("UPDATE lf_runs SET at=now()-interval '2 hours'")
        with self.assertRaisesRegex(RuntimeError,"cap"):
            quota.admit()
        with cloud.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM lf_usage").fetchone()[0],1)

    def test_deadline(self):
        with cloud.connect() as db:
            db.execute("INSERT INTO ad_customer(customer) VALUES(%s)",(self.key,))
        self.assertEqual(store.results(),(None,[]))
        store.enqueue(dict(owner=5,chat=9))
        self.assertEqual(store.results()[0],120)
        jid,key,data,*_=store.due()
        store.update(jid,key,data,"waiting",600)
        self.assertGreater(store.results()[0],590)
        self.assertTrue(store.wakefile().with_suffix(".changed").exists())

    def test_restart_reads_only_missing_files(self):
        sid=uuid.uuid4()
        root=Path(self.tmp.name)/str(sid)
        old=root/"old"
        old.mkdir(parents=True)
        (old/"state.json").write_bytes(b'{"candidates":{"k":{}}}')
        (old/"outreach.json").write_text("{}")
        with cloud.connect() as db:
            manifest={p.name:cloud.digest(p) for p in old.iterdir()}
            db.execute("INSERT INTO lf_snapshot(id,manifest) VALUES(%s,%s)",
                       (sid,cloud.seal(sid,"manifest",json.dumps(manifest).encode())))
            for p in old.iterdir():
                cloud.put(db,sid,p)
        with patch.object(cloud,"REQUIRED",set(manifest)):
            cloud.restore(sid,root/"a",cache=old,index=True)
            self.assertEqual(quota.view()["today"].get("snapshot",0),0)
            (old/"outreach.json").write_text("corrupt")
            cloud.restore(sid,root/"b",cache=old,index=True)
            self.assertEqual((root/"b"/"outreach.json").read_text(),"{}")
            self.assertGreater(quota.view()["today"]["snapshot"],0)

    def test_verified_archive(self):
        from migrate_operations import backup,verify
        from cryptography.exceptions import InvalidTag
        root=Path(self.tmp.name)/str(uuid.uuid4())
        with cloud.connect() as db:
            db.execute("INSERT INTO lf_reserved(tag) VALUES(%s)",(os.urandom(32),))
            info=backup(db,root)
        self.assertEqual(info["lf_reserved"]["rows"],1)
        block=next(root.glob("*-0"))
        block.write_bytes(block.read_bytes()[:-1]+b"x!")
        with self.assertRaises(InvalidTag):
            verify(root)

    def test_no_duplicate_events_across_days(self):
        yesterday=self.now-timedelta(days=1)
        rec=dict(self.rec,at=yesterday.isoformat(),date=str(yesterday.date()),scheduled=False)
        store.register(5,9,rec,True,7)
        store.access(5,9,False,8,"Добрый день",self.now)
        self.assertEqual(ops.request({})["current"]["total"]["reply"],1)
        self.assertEqual(ops.request({})["previous"]["total"]["replyRate"],100)
        with cloud.connect() as db:
            metrics.restriction(db,self.day,"leadfinder","PeerFlood","same")
            metrics.restriction(db,self.day,"leadfinder","PeerFlood","same")
        self.assertEqual(ops.request({})["limits"][0]["previous"],["food"])
        self.assertEqual(ops.request({})["current"]["total"]["restriction"],1)

    def test_multi_currency(self):
        store.register(5,9,self.rec,True,1)
        ops.request(self.cash)
        ops.request(dict(self.cash,amount="500",kind="expense",currency="UZS",request=str(uuid.uuid4())))
        results=ops.request({})["current"]["finance"]
        self.assertEqual({r["currency"]:r["profit"] for r in results},{"USD":"120.75","UZS":"-500.00"})

    def test_migration_preserves_active_snapshot(self):
        import migrate_operations as migration
        import zlib
        sid=uuid.uuid4()
        raw=json.dumps(dict(sent={"sample":self.rec},skipped={"x":{"date":self.day}})).encode()
        manifest=dict.fromkeys(cloud.REQUIRED,"fixture")
        manifest["outreach.json"]=migration.hashlib.sha256(raw).hexdigest()
        reservation=os.urandom(32)
        with cloud.connect() as db:
            db.execute("INSERT INTO lf_reserved(tag) VALUES(%s)",(reservation,))
            db.execute("INSERT INTO lf_snapshot(id,active,manifest) VALUES(%s,true,%s)",
                       (sid,cloud.seal(sid,"manifest",json.dumps(manifest).encode())))
            name="outreach.json:000000"
            db.execute("INSERT INTO lf_blob VALUES(%s,%s,%s)",(sid,name,cloud.seal(sid,name,zlib.compress(raw))))
        folder=Path(self.tmp.name)/str(uuid.uuid4())
        with patch.dict(os.environ,LF_MODE="off"):
            migration.migrate(folder,True)
        with cloud.connect() as db:
            self.assertEqual(db.execute("SELECT tag FROM lf_reserved").fetchone()[0],reservation)
            self.assertEqual(migration.outreach(db)["sent"]["sample"],self.rec)
        self.assertEqual(ops.request({})["current"]["total"]["skipped"],1)

    def test_greeting_and_refusal_guards(self):
        store.register(5,9,self.rec,True,7)
        self.assertEqual(store.access(5,9,False,9,"Бот не нужен, а сколько стоит сайт?",self.now),"client")
        ops.request(self.cash)
        self.assertFalse(store.reserve_reminder(self.key))
        self.assertEqual(store.access(5,9,False,10,"Нет, спасибо",self.now),"skip")
        self.assertFalse(store.permitted(self.key))

    def test_summary_matches_source(self):
        with cloud.connect() as db:
            for i in range(50):
                sample=dict(self.rec,scheduled=False,variant="А" if i<30 else "Б")
                metrics.facts(db,"sent",str(i),sample)
                metrics.facts(db,"sent",str(i),sample)
        t=ops.request({})["current"]
        self.assertEqual(t["total"]["sent"],50)
        self.assertEqual({r["variant"]:(r["sent"],r["small"]) for r in t["variants"]},
                         {"А":(30,False),"Б":(20,True)})
