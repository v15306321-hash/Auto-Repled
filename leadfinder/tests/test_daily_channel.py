import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch, AsyncMock, Mock

import daily
import cloud_state
import channel_report as report
import finder
import outreach

DAY="2026-12-23"
NAMES=["leadfinder","acc2","acc3","acc4"]
TASKS=[(str(i),"n","c") for i in range(12)]

class DailyTests(unittest.TestCase):
    def test_resume_and_rotate(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"state.json"
            st=finder.State(p)
            st.queries_done={t[0] for t in TASKS}
            b=daily.begin(st,DAY,NAMES,TASKS,8)
            self.assertTrue(b["refresh"])
            r=b["rows"]["acc2"]
            daily.eligible(r)
            r["done"]=1
            daily.pause(r,86400)
            cloud_state.write(st,p)
            fresh=cloud_state.load(finder.State(p))
            try:
                same=daily.begin(fresh,DAY,NAMES,[],0)
                self.assertEqual(same["rows"]["acc2"]["done"],1)
                self.assertFalse(daily.eligible(same["rows"]["acc2"]))
                with self.assertRaises(RuntimeError):
                    daily.finish(same)
                nxt=daily.begin(fresh,"2026-12-24",NAMES,TASKS,8)
                current = {x[0] for r in same["rows"].values() for x in r["tasks"]}
                following = {x[0] for r in nxt["rows"].values() for x in r["tasks"]}
                self.assertEqual(len(current | following),12)
                self.assertFalse(daily.eligible(nxt["rows"]["acc2"]))
            finally:
                fresh.spool.close()

    def test_retry_preserves_accounts_and_cooldown(self):
        calls=[]
        async def discover(client,state,queries,**kwargs):
            calls.append((client.name,len(queries)))
            for q in queries:
                state.queries_done.add(q[0])
                state.progress["done"]+=1
                if client.name=="acc2":
                    raise finder.FloodTooLong(70000)
                if client.name=="acc3" and len(calls)==3:
                    raise ConnectionError()
        def fake(name):
            return NS(name=name,connect=AsyncMock(),disconnect=AsyncMock(),
                      is_user_authorized=AsyncMock(return_value=True))
        args=finder.build_parser().parse_args(["run","--sessions",",".join(NAMES),"--no-snowball"])
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,LF_SEARCH_DAY=DAY), patch.multiple(
                finder, DATA=Path(d), make_client=fake, build_queries=lambda *a:TASKS, sleep=AsyncMock(),
                enrich_pending=AsyncMock(),discover=discover, do_report=Mock()):
            with self.assertRaises(RuntimeError):
                asyncio.run(finder.cmd_run(args))
            result=Path(d)/"last_search.json"
            self.assertFalse(result.exists())
            asyncio.run(finder.cmd_run(args))
            self.assertEqual(calls,list(zip(NAMES,[3]*4))+[("acc3",2)])
            data=json.loads(result.read_text())
            msg=report.summary(data,DAY,0,0)
            for name in NAMES:
                self.assertIn(name,msg)
            self.assertIn("10/12",msg)
            self.assertIn("пауза Telegram",msg)
            with self.assertRaises(ValueError):
                report.summary(data,"2026-12-24",0,0)

    def test_delivery_recovery_and_no_saved_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)
            client=NS(send_message=AsyncMock(),get_messages=AsyncMock())
            st=NS(saved={},save=Mock())
            args=(client,path,st,"Отчёт",["Список"],["1"],DAY)
            with patch.object(report,"destination",side_effect=PermissionError()):
                with self.assertRaises(PermissionError):
                    asyncio.run(outreach.publish(*args))
            client.send_message.assert_not_awaited()
            with patch.object(report,"destination",return_value=NS(id=99)):
                client.send_message.side_effect=[None,ConnectionError()]
                with self.assertRaises(ConnectionError):
                    asyncio.run(outreach.publish(*args))
                client.get_messages.return_value=[NS(raw_text=client.send_message.call_args.args[1])]
                asyncio.run(outreach.publish(*args))
                asyncio.run(outreach.publish(*args))
                self.assertEqual(client.send_message.await_count,2)
                self.assertEqual(st.saved,{"1":DAY})
                self.assertEqual(client.send_message.call_args.args[0].id,99)
