"""Сквозная проверка с подставным клиентом Telegram: поиск, чтение, FloodWait, отчёты, возобновление."""
import asyncio
import csv
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from telethon import errors  # noqa: E402

import config  # noqa: E402
import finder  # noqa: E402
import report  # noqa: E402

NOW = datetime.now(timezone.utc)


def chan(cid, username, title, broadcast=True, **kw):
    d = dict(id=cid, access_hash=cid * 7, username=username, usernames=None, title=title,
             broadcast=broadcast, megagroup=not broadcast, scam=False, fake=False, participants_count=None)
    d.update(kw)
    return SimpleNamespace(**d)


def msg(mid, days_ago, text, views=200, fwd=False, entities=None, buttons=None):
    markup = None
    if buttons:
        markup = SimpleNamespace(rows=[SimpleNamespace(buttons=[SimpleNamespace(url=u) for u in buttons])])
    return SimpleNamespace(id=mid, date=NOW - timedelta(days=days_ago), message=text, media=None,
                           entities=entities or [], reply_markup=markup, views=views,
                           fwd_from=SimpleNamespace() if fwd else None)


def live_posts(cid, extra_entities=None, buttons=None):
    out = [msg(cid * 100 + i, i * 3, "Меню дня, обед и бронь столика", entities=extra_entities if i == 1 else None,
               buttons=buttons if i == 2 else None) for i in range(1, 9)]
    out.append(SimpleNamespace(id=cid * 100 + 99, date=NOW, message="", media=None, entities=[],
                               reply_markup=None, views=None, fwd_from=None))   # служебное сообщение
    return out


CHANNELS = {
    1: chan(1, "plovhouse", "Plov House Ташкент"),
    2: chan(2, "sitecafe", "Site Cafe Ташкент"),
    3: chan(3, "deadcafe", "Dead Cafe Ташкент"),
    4: chan(4, "repostcafe", "Repost Cafe Ташкент"),
    5: chan(5, "tashkentnews", "Новости Ташкента"),
    6: chan(6, "cafechat", "Cafe chat Ташкент", broadcast=False),
    7: chan(7, "botcafe", "Bot Cafe Ташкент"),
    8: chan(8, "samarkandplov", "Plov Самарканд"),
}
ABOUT = {1: "Ресторан в Ташкенте. Бронь +998 90 123-45-67", 2: "Ташкент. Заказ: sitecafe.uz", 3: "Ташкент",
         4: "Ташкент", 7: "Ташкент", 8: "Самарканд, плов. Бронь: +998 91 555-44-33"}
SUBS = {1: 1200, 2: 900, 3: 400, 4: 300, 7: 700, 8: 650}
MSGS = {
    1: live_posts(1),
    2: live_posts(2, extra_entities=[SimpleNamespace(url="https://sitecafe.uz/menu")]),
    3: [msg(31, 200, "меню"), msg(32, 230, "обед")],
    4: [msg(40 + i, i, "меню обед", fwd=True) for i in range(1, 10)],
    7: live_posts(7, buttons=["https://t.me/botcafe_bot/app"]),
    8: live_posts(8),
}
USER = SimpleNamespace(id=50, access_hash=350, username="cafe_tashkent_info", first_name="Кафе", last_name="Ташкент",
                       bot=False, deleted=False, is_self=False,
                       status=type("UserStatusRecently", (), {})())
BOT_USER = SimpleNamespace(id=51, access_hash=351, username="cafe_bot", first_name="Кафе", last_name="Бот",
                           bot=True, deleted=False, is_self=False)


class FakeClient:
    def __init__(self, flood_seconds=None):
        self.calls = []
        self.flood_seconds = flood_seconds

    async def __call__(self, request):
        name = type(request).__name__
        self.calls.append(name)
        if name == "SearchRequest":
            if self.flood_seconds is not None:
                seconds, self.flood_seconds = self.flood_seconds, None
                raise errors.FloodWaitError(request=None, capture=seconds)
            chats = list(CHANNELS.values()) if "ташкент" in request.q or "tashkent" in request.q else [CHANNELS[8]]
            return SimpleNamespace(chats=chats, users=[USER, BOT_USER], results=[], my_results=[])
        if name == "GetFullChannelRequest":
            cid = request.channel.channel_id
            return SimpleNamespace(full_chat=SimpleNamespace(about=ABOUT.get(cid, ""), participants_count=SUBS.get(cid)))
        if name == "GetFullUserRequest":
            return SimpleNamespace(
                full_user=SimpleNamespace(about="Бронь столов", business_work_hours=object(),
                                          business_location=SimpleNamespace(address="Ташкент, Мирабад")),
                users=[USER])
        if name == "GetChannelRecommendationsRequest":
            return SimpleNamespace(chats=[chan(9, "similarplov", "Similar Plov Ташкент")])
        raise AssertionError(f"неожиданный вызов {name}")

    async def iter_messages(self, peer, limit=None):
        for m in MSGS.get(peer.channel_id, [])[:limit]:
            yield m


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.sleeps = []

        async def fake_sleep(s):
            self.sleeps.append(s)

        self._orig_sleep = finder.sleep
        finder.sleep = fake_sleep
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        finder.sleep = self._orig_sleep
        self.tmp.cleanup()

    def run_all(self, client=None, state=None):
        client = client or FakeClient()
        state = state or finder.State(self.dir / "state.json")
        queries = finder.build_queries(["tashkent", "samarkand"], ["food"], max_queries=6)

        async def go():
            await finder.discover(client, state, queries)
            await finder.enrich_pending(client, state, 100, 100)

        asyncio.run(go())
        return client, state

    def test_official_group_posts_only(self):
        from unittest.mock import patch, AsyncMock
        official = msg(1, 1, "x"*650 + " Доставка сегодня")
        official.from_id = SimpleNamespace(channel_id=1)
        member = msg(2, 1, "пишите @private")
        c = dict(id=1, access_hash=7, group=True, username="sample")
        with patch.object(finder,"read_messages",AsyncMock(return_value=[member, official])):
            asyncio.run(finder.enrich_channel(FakeClient(),c))
        self.assertEqual(len(c["msgs"]),1)
        self.assertTrue(c["msgs"][0]["ru"])
        self.assertNotIn("private",str(c))

    def test_end_to_end(self):
        client, state = self.run_all()
        keys = set(state.candidates)
        self.assertIn("c1", keys)
        self.assertNotIn("c5", keys)        # заголовок «Новости» отсеян
        self.assertNotIn("c6", keys)        # группа, не канал
        self.assertIn("u50", keys)
        self.assertNotIn("u51", keys)       # бот
        c1 = state.candidates["c1"]
        self.assertEqual(len(c1["msgs"]), 8)  # служебное сообщение отброшено
        self.assertEqual(c1["subs"], 1200)

        out = self.dir / "out"
        text = report.build(state.candidates, out, ["food"], top=100,
                            cities=["tashkent", "samarkand"], now=NOW)
        self.assertIn("Каналов проанализировано", text)
        with (out / "leads_top.csv").open(encoding="utf-8-sig") as f:
            top = list(csv.DictReader(f, delimiter=report.CSV_DELIMITER))
        handles = [r["Канал"] for r in top]
        self.assertIn("@plovhouse", handles)
        self.assertIn("@samarkandplov", handles)
        for bad in ("@sitecafe", "@deadcafe", "@repostcafe", "@botcafe"):
            self.assertNotIn(bad, handles)
        plov = next(r for r in top if r["Канал"] == "@plovhouse")
        self.assertEqual(plov["Тир"], "A")
        self.assertEqual(plov["Телефоны"], "+998901234567")
        self.assertEqual(plov["Город"], "tashkent")
        with (out / "leads_all_live.csv").open(encoding="utf-8-sig") as f:
            live = [r["Канал"] for r in csv.DictReader(f, delimiter=report.CSV_DELIMITER)]
        self.assertIn("@sitecafe", live)     # живой, но с сайтом: в общем списке есть
        self.assertIn("@botcafe", live)
        self.assertNotIn("@deadcafe", live)
        with (out / "leads_accounts.csv").open(encoding="utf-8-sig") as f:
            acc = list(csv.DictReader(f, delimiter=report.CSV_DELIMITER))
        self.assertEqual([r["Аккаунт"] for r in acc], ["@cafe_tashkent_info"])

    def test_resume_does_not_repeat_queries(self):
        client, state = self.run_all()
        state.save()
        searches = client.calls.count("SearchRequest")
        self.assertGreater(searches, 0)
        client2, _ = self.run_all(state=finder.State(self.dir / "state.json").load())
        self.assertEqual(client2.calls.count("SearchRequest"), 0)
        self.assertEqual(client2.calls.count("GetFullChannelRequest"), 0)

    def test_floodwait_is_waited_out(self):
        client, state = self.run_all(client=FakeClient(flood_seconds=3))
        self.assertIn(5, self.sleeps)       # 3 секунды от Telegram + запас 2
        self.assertIn("c1", state.candidates)

    def test_floodwait_too_long_stops_cleanly(self):
        client = FakeClient(flood_seconds=config.MAX_FLOOD_WAIT + 100)
        state = finder.State(self.dir / "state.json")
        queries = finder.build_queries(["tashkent"], ["food"], max_queries=3)
        with self.assertRaises(finder.FloodTooLong):
            asyncio.run(finder.discover(client, state, queries))

    def test_broken_channel_does_not_stop_run(self):
        class Broken(FakeClient):
            async def iter_messages(self, peer, limit=None):
                if peer.channel_id == 1:
                    raise errors.ChannelPrivateError(request=None)
                async for m in super().iter_messages(peer, limit):
                    yield m

        client, state = self.run_all(client=Broken())
        self.assertEqual(state.candidates["c1"]["error"], "ChannelPrivateError")
        self.assertTrue(state.candidates["c2"]["enriched"])

    def test_snowball_adds_and_enriches_neighbours(self):
        client, state = self.run_all()
        added = asyncio.run(finder.snowball(client, state, ["food"], limit=10))
        self.assertEqual(added, 1)
        self.assertIn("c9", state.candidates)
        self.assertIn("rec:@plovhouse", state.candidates["c9"]["found_via"])

    def test_build_queries_interleaves_cities(self):
        qs = finder.build_queries(["tashkent", "bukhara"], ["food"], max_queries=4)
        self.assertEqual({q[2] for q in qs}, {"tashkent", "bukhara"})
        self.assertEqual(len({q[0] for q in qs}), 4)


class ReadOnlyTests(unittest.TestCase):
    def test_source_never_writes_to_telegram(self):
        forbidden = ["send_message", "send_file", "SendMessageRequest", "SendMediaRequest", "JoinChannelRequest",
                     "ImportContactsRequest", "AddContactRequest", "forward_messages", "ForwardMessagesRequest",
                     "delete_messages", "edit_message", "join_chat", "InviteToChannelRequest", "LeaveChannelRequest",
                     "ReportRequest", "BlockRequest"]
        base = Path(__file__).resolve().parent.parent
        for f in base.glob("*.py"):
            src = f.read_text(encoding="utf-8")
            # Писать умеет только outreach.py, и только простым send_message (приветствие).
            # ImportContactsRequest: только чтобы найти человека по номеру телефона, когда у заведения нет юзера.
            allowed = {"send_message", "ImportContactsRequest"} if f.name == "outreach.py" else set()
            if f.name == "alerts.py":            # только уведомления самому себе, в «Избранное»
                self.assertEqual(src.count("send_message"), src.count('send_message("me",'))
                allowed = {"send_message"}
            if f.name == "followup.py":          # напоминание: одно отложенное сообщение, и только так
                self.assertEqual(src.count("send_message("), 1)
                self.assertIn('send_message(p["entity"], p["text"])', src)
                allowed = {"send_message"}
            if f.name == "bot_check.py":
                self.assertEqual(src.count("send_message("), 1)
                self.assertIn('send_message(peer,"/start")', src)
                self.assertEqual(src.count("delete_dialog("), 1)
                self.assertIn("delete_dialog(peer,revoke=False)", src)
                allowed = {"send_message"}
            if f.name=="managed_threads.py":
                self.assertEqual(src.count("send_message("),1)
                self.assertIn("send_message(entity,store.REMINDER)",src)
                self.assertEqual(src.count("delete_dialog("),1)
                self.assertIn("delete_dialog(entity,revoke=False)",src)
                allowed={"send_message"}
            for token in forbidden:
                if token in allowed:
                    continue
                self.assertNotIn(token, src, f"{f.name} содержит {token}")


if __name__ == "__main__":
    unittest.main()
