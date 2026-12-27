"""Private approval flow. No real Telegram or website calls in the test suite."""
import asyncio
from datetime import datetime,timedelta
import json
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock,patch
import uuid

import case_review as c
import test_operations as op
from cases import producer

DRAFT=dict(title="☕Кофейня – витрина",intro="Показали кофе и саму кофейню.",
           points=["Витрина с ценами","Адреса на карте","Как заказать кофе с собой"])


class ReviewRules(unittest.TestCase):
    def test_caption(self):
        text=c.caption(c.valid_draft(DRAFT),6)
        self.assertTrue(text.startswith("<b>Кейс №6</b>"))
        self.assertIn("<b>ЧТО СДЕЛАЛИ?</b>",text)
        self.assertEqual(text.count("✅"),3)
        self.assertIn("@nouvra",text)
        self.assertNotIn("Разбор дизайна",text)
        self.assertIn("&lt;",c.caption(dict(DRAFT,title="Кофе <3"),6))
        for x in ("Пишите @bad", "https://example.org", "Сделали сайт для кафе"):
            with self.assertRaises(ValueError):
                c.valid_draft(dict(DRAFT,intro=x))

    def test_producer_identity(self):
        claims=dict(repository=c.REPO,repository_id="1487757932",ref=c.REF,runner_environment="github-hosted",
           workflow_ref=c.REPO+"/.github/workflows/avenue-cases.yml@"+c.REF,event_name="schedule")
        self.assertTrue(c.check_claims(claims))
        for field in claims:
            self.assertFalse(c.check_claims(dict(claims,**{field:"unauthorized"})))

    def test_candidates(self):
        with patch.object(producer,"gallery",return_value=[]):
            plan=dict(hosts=["reboot.ru"],niches=["coffee"],recent=[])
            choices=list(producer.options(plan))
            self.assertTrue(choices)
            self.assertFalse(any(k=="coffee" or producer.host(url)=="reboot.ru" for k,url in choices))

    def test_not_owner(self):
        bot=AsyncMock()
        q=AsyncMock()
        q.from_user.id=111
        q.message.chat.id=111
        asyncio.run(c.Reviews(bot,123).callback(q))
        q.answer.assert_awaited_once()
        bot.send_video.assert_not_awaited()


@unittest.skipUnless(op.pgserver,"Local disposable PostgreSQL required")
class CaseFlow(unittest.TestCase):
    setUpClass=classmethod(op.Database.setUpClass.__func__)
    tearDownClass=classmethod(op.Database.tearDownClass.__func__)
    setUp=op.Database.setUp

    def test_owner_queue(self):
        clock=self.now.replace(hour=15)
        bot=AsyncMock()
        bot.get_chat_member.return_value=NS(can_post_messages=True)
        bot.send_video.return_value=NS(video=NS(file_id="stored"),message_id=41)
        svc=c.Reviews(bot,123)
        async def scenario():
            self.assertTrue(await svc.preview("example.ru","food",DRAFT,b"demo"))
            self.assertFalse(await svc.preview("example.ru","food",DRAFT,b"demo"))
            self.assertFalse(await svc.preview("two.ru","food",DRAFT,b"demo"))
            self.assertTrue(await svc.preview("two.ru","fitness",DRAFT,b"demo"))
            self.assertFalse(await svc.preview("three.ru","home",DRAFT,b"demo"))
            for call in bot.send_video.await_args_list:
                self.assertEqual(call.args[0],123)
            a,b=[row[0] for row in c.drafts()]
            await svc.choose(a,"plus2")
            self.assertEqual(bot.send_video.await_count,2)
            with self.assertRaises(ValueError):
                await svc.choose(b,"plus2")
            await svc.choose(a,"cancel")
            await svc.choose(a,"plus2")
            await svc.choose(b,"today")
            with self.assertRaises(ValueError):
                await svc.choose(b,"today")
            self.assertEqual(bot.send_video.await_count,3)
            self.assertEqual(bot.send_video.await_args.args,(c.CHANNEL,"stored"))
            self.assertIn("Кейс №6",bot.send_video.await_args.kwargs["caption"])
            with patch.object(c,"now",return_value=(clock+timedelta(days=2)).replace(hour=11)):
                await svc.choose(a,"due")
                self.assertEqual(bot.send_video.await_count,3)
            with patch.object(c,"now",return_value=clock+timedelta(days=2)):
                await svc.choose(a,"due")
                await svc.choose(a,"due")
                self.assertIn("Кейс №7",bot.send_video.await_args.kwargs["caption"])
                self.assertEqual(bot.send_video.await_count,4)
        with patch.object(c,"now",return_value=clock):
            asyncio.run(scenario())

    def test_skip_and_duplicate(self):
        k,_=c.reserve("example.ru","food",DRAFT)
        c.finish_preview(k,"id",99)
        c.decide(k,"skip",self.now)
        with self.assertRaises(ValueError):
            c.decide(k,"today",self.now)
        self.assertIsNone(c.reserve("example.ru","clinic",DRAFT))

    def test_no_second_post_or_automatic_retry(self):
        keys=[c.reserve(str(i)+".ru",str(i),DRAFT)[0] for i in range(2)]
        for k in keys:
            c.finish_preview(k,"id",4)
        c.decide(keys[0],"today",self.now)
        c.complete(keys[0],None)
        for k in keys:
            with self.assertRaises(ValueError):
                c.decide(k,"today",self.now)
        self.assertIsNone(c.due())

    def test_missed_date(self):
        k,_=c.reserve("example.ru","food",DRAFT)
        c.finish_preview(k,"id",3)
        c.decide(k,"plus2",self.now)
        with patch.object(c,"now",return_value=self.now+timedelta(days=3)):
            self.assertIsNone(c.due())
            self.assertEqual(c.drafts()[0][1],"pending")

    def test_spacing_and_pause(self):
        clock=self.now.replace(hour=15)
        with patch.object(c,"now",return_value=clock):
            a,b=[c.reserve(f"site{i}.ru",str(i),DRAFT)[0] for i in range(2)]
            for key in (a,b):
                c.finish_preview(key,"video",123)
            c.decide(a,"today",clock)
            c.complete(a,42)
            with self.assertRaises(ValueError):
                c.decide(b,"today",clock+timedelta(days=1))
            c.decide(b,"plus3",clock)
            self.assertEqual(c.due(),(b,clock.date()+timedelta(days=3)))
        for delta in (1,2,3,4,5):
            with patch.object(c,"now",return_value=clock+timedelta(days=delta)):
                self.assertEqual(c.plan()["ready"],delta==5)
                if delta==3:
                    self.assertIsNotNone(c.decide(b,"due",c.now()))
                    c.complete(b,43)
                if delta<5:
                    self.assertIsNone(c.reserve("late.ru","food",DRAFT))

    def test_edited_case_requires_current_revision(self):
        key,_=c.reserve("edit.example","coffee",DRAFT)
        c.finish_preview(key,"original",99)
        doc={"kind":"photo","file":"photo-id","text":"🔥 Пример","entities":[
            {"type":"custom_emoji","offset":0,"length":2,"custom_emoji_id":"234"}]}
        draft,video,no=c.editable(key,0,doc)
        self.assertEqual((video,draft["revision"]),("original",1))
        self.assertEqual(c.drafts()[0][-1],1)
        with self.assertRaises(ValueError):
            c.editable(key,0,{})
        with self.assertRaises(ValueError):
            c.decide(key,"today",self.now,0)
        c.decide(key,"plus2",self.now,1)
        with self.assertRaises(ValueError):
            c.editable(key,1,{})
        bot=AsyncMock()
        bot.get_chat_member.return_value=NS(can_post_messages=True)
        bot.send_photo.return_value=NS(message_id=456)
        with patch.object(c,"now",return_value=(self.now+timedelta(days=2)).replace(hour=12)):
            asyncio.run(c.Reviews(bot,123).choose(key,"due"))
        bot.send_video.assert_not_called()
        self.assertEqual(bot.send_photo.await_args.args,(c.CHANNEL,"photo-id"))
        kw=bot.send_photo.await_args.kwargs
        self.assertTrue(kw["caption"].endswith("🔥 Пример"))
        self.assertEqual(kw["caption_entities"][-1].custom_emoji_id,"234")
        self.assertIsNone(c.due())
