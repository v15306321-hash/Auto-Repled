"""Synthetic channels, no network or credential use."""
from datetime import datetime
import os
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock,patch
from telethon import types

import inspections as audit
import outreach
import quota
import site_check as web

ABOUT="Ресторан в Ташкенте. Доставка еды на дом. Оформить заказ t.me/testcafebot\nУправляющий @testperson\nhttps://testcafe.uz"
POSTS=[f"Сегодня заказ от {x} в @testcafebot https://testcafe.uz" for x in range(4)]


class Evidence(unittest.TestCase):
    def test_official_links_only(self):
        self.assertEqual(audit.order_bot(ABOUT,POSTS),"testcafebot")
        self.assertEqual(audit.website(ABOUT,POSTS),"https://testcafe.uz")
        for about in (ABOUT+" @othersbot",ABOUT+" Реклама",ABOUT.replace("bot\n","bot?start=ref\n"),
                      "Заказ @botfather", "Заказ https://evil.tld/t.me/testcafebot",
                      "Бот @testcafebot\nДля заказа позвоните"):
            self.assertIsNone(audit.order_bot(about,POSTS))
        for posts in (POSTS[:1],POSTS[:1]*3,["Реклама "+p for p in POSTS]):
            self.assertIsNone(audit.order_bot(ABOUT,posts))
        self.assertIsNone(audit.website(ABOUT+" https://example.org",POSTS))
        self.assertIsNone(audit.website("https://t.me/testcafebot",POSTS))

    def test_channel_eligibility(self):
        now=datetime.now(quota.TZ)
        row=dict(id=1,kind="channel",enriched=True,username="testcafe",title="Ресторан тестовой кухни",
                 about=ABOUT,msgs=[dict(date=now.isoformat(),text=p) for p in POSTS])
        self.assertEqual([x["kind"] for x in audit.candidate(row,now,set())],["bot","site"])
        buttons=[dict(m,text=f"Меню {i}. Оформите заказ",urls=["https://t.me/testcafebot"])
                 for i,m in enumerate(row["msgs"])]
        self.assertEqual([x["kind"] for x in audit.candidate(dict(row,msgs=buttons),now,set())],["bot"])
        self.assertEqual(audit.candidate(row,now,{"testperson"}),[])
        self.assertEqual(audit.candidate(dict(row,group=True),now,set()),[])
        row["msgs"]=[dict(m,fwd=True) for m in row["msgs"]]
        self.assertEqual(audit.candidate(row,now,set()),[])

    def test_slots_global_cap(self):
        now=datetime(2027,1,1,2,tzinfo=quota.TZ)
        counts={("leadfinder","2027-01-01"):27,("unconfirmed","2027-01-01"):2}
        items=[dict(id=str(n),category="restaurant") for n in range(10)]
        slots=outreach.plan_slots(items,["a","b","c","d"],counts,now,1,30)
        self.assertEqual(len(slots),1)

    def test_budget_report_includes_all_four(self):
        import channel_report, daily
        from pathlib import Path
        state=NS(daily=None,queries_done=set(),path=Path("state.json"))
        names=["leadfinder","acc2","acc3","acc4"]
        batch=daily.begin(state,quota.today(),names,[(str(i),"n","c") for i in range(12)],12)
        for row in batch["rows"].values():
            self.assertTrue(daily.eligible(row))
            row.update(status="budget",ended=daily.now().isoformat())
            self.assertFalse(daily.eligible(row))
        result=channel_report.summary(daily.finish(batch),quota.today(),0,0)
        self.assertIn("резерв",result)
        for name in names:
            self.assertIn(name,result)

    def test_destinations(self):
        for url in ("https://127.0.0.1","file:///etc/passwd","https://a.uz/checkout",
                    "https://a.uz@b.uz","https://a.uz/?buy=1","https://b.uz/","https://a.uz:4321/"):
            self.assertFalse(web.safe(url,"a.uz"))
        for ip in ("127.0.0.1","10.0.0.1","169.254.169.254","::1","::ffff:127.0.0.1","224.1.1.1"):
            self.assertFalse(web.public(ip))
        self.assertTrue(web.safe("https://www.a.uz/menu","a.uz"))

    def test_repeated_outages_only(self):
        err=("404","https://testcafe.uz/menu","Меню",[])
        data={}
        for t in (0,60,10800):
            self.assertEqual(web.verdict(data,err,t)[0],"waiting")
        self.assertEqual(data["checks"],2)
        self.assertEqual(web.verdict(dict(data),("ok",err[1],"",["нет viewport"]),86400)[0],"reachable")
        self.assertEqual(web.verdict(dict(data),("unknown",err[1],"",[]),86400)[0],"unchecked")
        self.assertEqual(web.verdict(dict(data),("404","https://testcafe.uz","Главная",[]),86400)[0],"unknown")
        self.assertEqual(web.verdict(data,err,86400)[0],"review")


class ReadOnlySites(unittest.IsolatedAsyncioTestCase):
    async def test_external_redirect_and_denials_are_inconclusive(self):
        from unittest.mock import MagicMock
        url="https://testcafe.uz"
        for status in (302,401,403,429):
            session=MagicMock()
            session.get.return_value.__aenter__.return_value=NS(status=status,headers={"Location":"https://other.uz"})
            result=await web.fetch(session,url,"testcafe.uz")
            self.assertEqual(result[0],"unknown")
            session.get.assert_called_once_with(url,allow_redirects=False)

    async def test_checkout_timeout_does_not_discredit_homepage(self):
        page=web.Page()
        page.feed('<a href="/menu">Меню</a><a href="https://other.uz/order">Заказ</a>')
        url="https://testcafe.uz"
        with patch.object(web,"fetch",new_callable=AsyncMock,side_effect=[("ok",url,page),TimeoutError()]) as get:
            status,_,_,_=await web.observe(url)
            self.assertEqual(status,"ok")
            self.assertEqual(get.await_count,2)
            self.assertEqual(get.await_args.args[1],url+"/menu")


class Telegram(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        now=datetime.now(quota.TZ)
        self.now=now
        for p in (patch.dict(os.environ,LF_SELF_BOT="99999"),patch("cloud_guard.guard"),
                  patch("cloud_guard.reserve"),patch.object(audit,"datetime",wraps=datetime),
                  patch.object(quota,"search_full",return_value=False)):
            p.start()
            self.addCleanup(p.stop)
        audit.datetime.now.return_value=now.replace(hour=11)
        self.channel=types.Channel(id=1,title="Cafe",photo=types.ChatPhotoEmpty(),date=now,broadcast=True,username="testcafe")
        self.peer=types.User(id=2,username="testcafebot",bot=True)
        self.data=dict(source="testcafe",channel=1,target="testcafebot",day=quota.today())
        self.client=AsyncMock()
        self.client.get_entity.side_effect=lambda name: self.peer if name==self.data["target"] else self.channel
        self.client.return_value=NS(full_chat=NS(about=ABOUT))
        self.history=[]
        self.scheduled=[]
        self.posts=[NS(message=t,peer_id=types.PeerChannel(1),fwd_from=None,date=now) for t in POSTS]
        self.client.get_messages.side_effect=lambda peer,**k: self.posts if peer is self.channel else (
            self.scheduled if k.get("scheduled") else self.history)
        self.client.send_message.return_value=NS(id=10,date=now)

    async def check(self):
        return (await audit.verify_bot(self.client,self.data))[0]

    async def test_preexisting_scheduled_and_person_are_off_limits(self):
        self.scheduled.append(1)
        self.assertEqual(await self.check(),"existing")
        self.scheduled.clear()
        self.history.append(1)
        self.assertEqual(await self.check(),"existing")
        self.history.clear()
        self.peer.bot=False
        self.assertEqual(await self.check(),"unknown")
        self.client.send_message.assert_not_called()

    async def test_revalidate_identity_and_evidence(self):
        self.channel.id=55
        self.assertEqual(await self.check(),"unknown")
        self.channel.id=1
        self.peer.id=99999
        self.assertEqual(await self.check(),"unknown")
        self.peer.id=2
        for post in self.posts:
            post.fwd_from=True
        self.assertEqual(await self.check(),"unknown")
        self.client.send_message.assert_not_called()

    async def test_single_start_and_delayed_media(self):
        self.assertEqual(await self.check(),"waiting")
        self.history.append(NS(out=True,message="/start",id=10))
        with patch("time.time",return_value=self.now.timestamp()+610):
            self.assertEqual(await self.check(),"waiting")
        self.history.append(NS(out=False,message="",id=11,sender_id=2,action=None,media=True))
        with patch("time.time",return_value=self.now.timestamp()+4400):
            self.assertEqual(await self.check(),"answered")
        self.client.send_message.assert_awaited_once_with(self.peer,"/start")

    async def test_two_silent_checks_never_resend(self):
        self.assertEqual(await self.check(),"waiting")
        self.history.append(NS(out=True,message="/start",id=10))
        for seconds,result in ((30,"waiting"),(650,"waiting"),(4200,"waiting"),(4300,"review")):
            with patch("time.time",return_value=self.now.timestamp()+seconds):
                self.assertEqual(await self.check(),result)
        self.history.append(NS(out=True,message="Вопрос",id=11))
        self.assertEqual(await self.check(),"existing")
        self.client.send_message.assert_awaited_once()
        self.client.delete_dialog.assert_not_called()
