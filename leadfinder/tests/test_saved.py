import asyncio
import tempfile
import unittest
from pathlib import Path

import config
import outreach


class FakeClient:
    def __init__(self):
        self.sent = []

    async def send_message(self, peer, text, **kw):
        self.sent.append((peer, text))


class SavedListTests(unittest.TestCase):
    def test_line_format(self):
        it = {"venue": "  Кальян\nбар  Z lounge ", "recipients": ["boss", "@mgr"]}
        self.assertEqual(outreach.saved_line(it), "Кальян бар Z — @boss, @mgr")      # название до 3 слов

    def test_name_shortened_to_three_words(self):
        self.assertEqual(outreach.shorten_name("Пекарня Умидкина 🥨 Торт | Выпечки | Бенто | Ташкент"),
                         "Пекарня Умидкина Торт")
        self.assertEqual(outreach.shorten_name("«Chayxona_Buxoro» №1"), "Chayxona Buxoro 1")
        self.assertEqual(outreach.shorten_name("🥨🥨"), "без названия")

    def test_phone_is_solid(self):
        self.assertEqual(outreach.clean_phone("+998 90 123-45-67"), "+998901234567")
        it = {"venue": "Чайхана Бухара центр", "phones": ["+998901234567", "+998931112233"]}
        self.assertEqual(outreach.phone_line(it), "Чайхана Бухара центр — +998901234567, +998931112233")

    def test_chunks_do_not_split_lines(self):
        lines = [f"Заведение {i} — @user{i}" for i in range(500)]
        chunks = outreach.saved_messages(lines, limit=500)
        self.assertTrue(all(len(c) <= 500 for c in chunks))
        self.assertEqual("\n".join(chunks).split("\n"), lines)

    def test_sends_to_saved_once(self):
        items = [{"id": "a", "venue": "A", "recipients": ["a"]}, {"id": "b", "venue": "B", "recipients": ["b"]}]
        with tempfile.TemporaryDirectory() as d:
            st = outreach.OutreachState(Path(d) / "o.json")
            client = FakeClient()
            tel = [{"id": "tel:+998901112233", "venue": "Без юзера", "phones": ["+998901112233"]}]
            n = asyncio.run(outreach.send_to_saved(client, items, st, phone_items=tel))
            self.assertEqual(n, 3)
            self.assertEqual(client.sent, [("me", "Юзер для связи (2):\nA — @a\nB — @b"),
                                           ("me", "Только телефон (1):\nБез юзера — +998901112233")])
            self.assertEqual(asyncio.run(outreach.send_to_saved(client, items, st, phone_items=tel)), 0)
            self.assertEqual(len(client.sent), 2)                                          # повторно не шлём
            self.assertEqual(set(outreach.OutreachState(st.path).load().saved), {"a", "b", "tel:+998901112233"})


class StateMergeTests(unittest.TestCase):
    def test_running_sender_keeps_marks_written_by_plan(self):
        with tempfile.TemporaryDirectory() as d:
            sender = outreach.OutreachState(Path(d) / "o.json").load()
            plan = outreach.OutreachState(sender.path).load()
            plan.saved["new"] = "2026-12-13"
            plan.save()
            sender.sent["old"] = {"date": "2026-12-13"}
            sender.save()
            st = outreach.OutreachState(sender.path).load()
            self.assertEqual((set(st.saved), set(st.sent)), ({"new"}, {"old"}))


class PhoneDeliveryTests(unittest.TestCase):
    def test_phone_only_lead_is_greeted_by_number(self):
        from datetime import datetime
        from types import SimpleNamespace

        person = SimpleNamespace(first_name="Алишер", bot=False, deleted=False, is_self=False)

        class Client(FakeClient):
            def __init__(self):
                super().__init__()
                self.imported = []

            async def __call__(self, request):
                self.imported.append(request.contacts[0].phone)
                return SimpleNamespace(users=[person])

            async def get_messages(self, entity, limit=1, scheduled=False):
                return []

        item = outreach.make_item("Чайхана Бухара центр", "chan", [], ["Чайхана плов"], "только телефон",
                                  phones=["+998901234567"])
        self.assertEqual(item["id"], "tel:+998901234567")
        with tempfile.TemporaryDirectory() as d:
            st = outreach.OutreachState(Path(d) / "o.json")
            client = Client()
            now = datetime(2026, 12, 13, 12, 30, tzinfo=outreach.rules.TASHKENT)
            status = asyncio.run(outreach.deliver(client, item, st, now))
            self.assertEqual(status, "sent")
            self.assertEqual(client.imported, ["+998901234567"])
            self.assertEqual(client.sent[0][0], person)
            self.assertEqual(st.sent["tel:+998901234567"]["recipient"], "+998901234567")

    def test_number_not_in_telegram_is_marked_failed(self):
        from datetime import datetime
        from types import SimpleNamespace

        class Client(FakeClient):
            async def __call__(self, request):
                return SimpleNamespace(users=[])

        item = outreach.make_item("Кафе X", "chan", [], ["кафе"], "только телефон", phones=["+998900000000"])
        with tempfile.TemporaryDirectory() as d:
            st = outreach.OutreachState(Path(d) / "o.json")
            client = Client()
            now = datetime(2026, 12, 13, 18, 0, tzinfo=outreach.rules.TASHKENT)
            self.assertEqual(asyncio.run(outreach.deliver(client, item, st, now)), "failed")
            self.assertEqual(client.sent, [])


class SearchNoteTests(unittest.TestCase):
    def test_lists_start_with_the_account_that_searched(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "last_search.json"
            self.assertEqual(outreach.search_note(path), "")
            path.write_text('{"accounts": ["acc2"]}', encoding="utf-8")
            note = outreach.search_note(path)
            self.assertEqual(note, "acc2 успешно закончил поиск")
            path.write_text('{"accounts": ["acc2", "leadfinder"]}', encoding="utf-8")
            self.assertEqual(outreach.search_note(path), "acc2, основной аккаунт успешно закончили поиск")
            client = FakeClient()
            st = outreach.OutreachState(Path(d) / "o.json")
            items = [{"id": "a", "venue": "A", "recipients": ["a"]}]
            asyncio.run(outreach.send_to_saved(client, items, st, header=note))
            self.assertEqual(client.sent, [("me", "acc2 успешно закончил поиск\nЮзер для связи (1):\nA — @a")])


class RejectTests(unittest.TestCase):
    def test_long_ago_and_foreign_numbers_are_not_written(self):
        from datetime import datetime, timedelta
        from types import SimpleNamespace as N

        now = datetime(2026, 12, 13, 12, 0, tzinfo=outreach.rules.TASHKENT)
        Recently = type("UserStatusRecently", (), {})
        Empty = type("UserStatusEmpty", (), {})
        self.assertIsNone(outreach.reject_reason(N(status=Recently(), phone=None), now))
        self.assertIsNone(outreach.reject_reason(N(status=Recently(), phone="998901234567"), now))
        self.assertEqual(outreach.reject_reason(N(status=Recently(), phone="79001234567"), now), "номер чужой страны")
        for status in [None, Empty(), N(was_online=now - timedelta(days=60))]:
            self.assertEqual(outreach.reject_reason(N(status=status, phone=None), now), "был(а) давно")


class SessionsTests(unittest.TestCase):
    def test_session_names(self):
        import finder
        self.assertEqual(finder.session_names(None), ["leadfinder"])
        self.assertEqual(finder.session_names("leadfinder, acc2,acc3,acc2"), ["leadfinder", "acc2", "acc3"])
        for bad in ["outreach", "a b", "../x", ""]:
            with self.assertRaises(SystemExit):
                finder.session_names(bad if bad else " , ")

    def test_parser_accepts_sessions(self):
        import finder
        p = finder.build_parser()
        self.assertEqual(p.parse_args(["run", "--sessions", "a,b"]).sessions, "a,b")
        self.assertEqual(p.parse_args(["login", "--session", "acc2"]).session, "acc2")


class BlacklistTests(unittest.TestCase):
    def test_tiles_and_furniture_are_not_venues(self):
        for t in ["Optom_Kafel_Bukhara", "KAFEL BAZA ANDIJAN", "Andijon oshxona mebel", "Фаргона эски Бозор | Барахолка",
                  "Оборудование для ресторанов"]:
            self.assertTrue(config.TITLE_BLACKLIST.search(t), t)
        for t in ["Чайхана Бухара", "BUXORO MAKTABI oshxonasi", "Hookah Lounge Tashkent", "Кафе Ташкент"]:
            self.assertFalse(config.TITLE_BLACKLIST.search(t), t)


if __name__ == "__main__":
    unittest.main()
