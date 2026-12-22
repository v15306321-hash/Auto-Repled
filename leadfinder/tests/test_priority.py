import asyncio
import os
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch, AsyncMock, Mock
import finder
import priority
import daily


class Priorities(unittest.TestCase):
    def setUp(self):
        self.topic = dict(id="p",city="almaty",niche="food",limit=7)
        self.state = NS(queries_done=set(), candidates={},save=Mock())
        self.tasks = [(str(i),"x","y") for i in range(40)]
        self.batch = daily.begin(self.state,"2026-12-23",list("abcd"),self.tasks,40)

    def test_switch_after_five_and_resume(self):
        poll = Mock(side_effect=[None,self.topic,self.topic,self.topic,self.topic,self.topic,self.topic,self.topic])
        seen=[]
        async def telegram(client,req):
            seen.append(req.q)
            return NS(chats=[],users=[])
        with patch.dict(os.environ,LF_EPOCH="test"),patch.object(priority,"poll",poll), \
                patch.object(finder,"tg_call",telegram),patch.object(finder,"sleep",AsyncMock()):
            for name in "ab":
                self.state.progress = self.batch["rows"][name]
                asyncio.run(finder.discover(None,self.state,list(self.state.progress["tasks"])))
        self.assertEqual(len(seen),20)
        self.assertTrue(all(x.isdecimal() for x in seen[:5]+seen[12:]))
        self.assertEqual(seen[5:12],[q[0] for q in priority.choices("almaty","food")[:7]])
        self.assertEqual(self.batch["topics"],{"p":7})
        self.assertEqual(len(set(seen)),20)
        self.assertEqual(self.state.progress["done"],10)
        self.assertNotIn("topics",daily.begin(self.state,"2026-12-24",list("abcd"),self.tasks,40))

    def test_swap_no_duplicate(self):
        a,b = [self.batch["rows"][i] for i in "ab"]
        b["tasks"][4]=priority.choices("almaty","food")[0]
        original=a["tasks"][0]
        task,_=priority.pick(self.batch,a,self.topic)
        self.assertEqual(b["tasks"][4],original)
        self.assertEqual(sum(row["tasks"].count(task) for row in self.batch["rows"].values()),1)
        a["done"]=1
        self.assertEqual(priority.pick(self.batch,a,None),(a["tasks"][1],None))
        self.assertNotEqual(priority.pick(self.batch,a,self.topic)[0],task)
