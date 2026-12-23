"""Правила приветствий, план и отправка по расписанию (с подставным клиентом и часами)."""
import asyncio
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from telethon import errors  # noqa: E402

import outreach  # noqa: E402
import outreach_rules as rules  # noqa: E402

TZ = rules.TASHKENT


class CategoryTests(unittest.TestCase):
    def cat(self, *texts):
        return rules.classify_category(list(texts))

    def test_categories(self):
        self.assertEqual(self.cat("Чайхана", "плов, шашлык, лагман"), "national")
        self.assertEqual(self.cat("Coffee House", "кофейня и десерты"), "coffee")
        self.assertEqual(self.cat("Суши Мастер", "роллы, рамен, wok"), "asian")
        self.assertEqual(self.cat("Smoke Lounge", "кальян, коктейли, караоке"), "bar")
        self.assertEqual(self.cat("Ресторан Версаль", "европейская кухня, банкеты"), "restaurant")

    def test_bar_is_a_whole_word(self):
        self.assertNotEqual(self.cat("Барбекю дом", "барбекю"), "bar")
        self.assertEqual(self.cat("Night Bar"), "bar")

    def test_unknown_defaults_to_restaurant(self):
        self.assertEqual(self.cat("Привет", "новости"), "restaurant")

    def test_windows_follow_the_rules(self):
        self.assertEqual(rules.WINDOWS["coffee"], (17, 19))
        self.assertEqual(rules.WINDOWS["asian"], (9, 11))
        self.assertEqual(rules.WINDOWS["national"], (12, 14))
        self.assertEqual(rules.WINDOWS["bar"], (9, 11))
        self.assertEqual(rules.WINDOWS["restaurant"], (12, 14))

    def test_in_window_and_next_start(self):
        t = datetime(2026, 12, 14, 12, 30, tzinfo=TZ)
        self.assertTrue(rules.in_window("national", t))
        self.assertFalse(rules.in_window("coffee", t))
        self.assertEqual(rules.next_window_start("coffee", t), datetime(2026, 12, 14, 17, 0, tzinfo=TZ))
        self.assertEqual(rules.next_window_start("bar", t), datetime(2026, 12, 15, 9, 0, tzinfo=TZ))


class LanguageTests(unittest.TestCase):
    UZ = "Bugun yangi menyu va mazali taomlar! Buyurtma uchun bizga yozing, manzil: Chilonzor"
    UZ2 = "Bizning kafe soat 10 dan 23 gacha ochiq. Stol bron qilish uchun qo'ng'iroq qiling"
    RU = "Сегодня новое меню и вкусные блюда! Для заказа пишите нам, адрес: Чиланзар"

    def test_pure_uzbek_latin(self):
        self.assertEqual(rules.detect_language([self.UZ, self.UZ2, self.UZ]), "uz")

    def test_uzbek_cyrillic(self):
        t = "Бугун янги меню ва мазали таомлар! Буюртма учун бизга ёзинг, ҳамма учун қулай нархлар"
        self.assertEqual(rules.detect_language([t, t, t]), "uz")

    def test_russian_and_mixed_are_russian(self):
        self.assertEqual(rules.detect_language([self.RU] * 4), "ru")
        self.assertEqual(rules.detect_language([self.UZ, self.UZ2, self.RU, self.RU]), "ru")

    def test_nothing_to_judge_defaults_to_russian(self):
        self.assertEqual(rules.detect_language([]), "ru")
        self.assertEqual(rules.detect_language(["Open daily from 10 to 23, welcome to our restaurant"]), "ru")


class GreetingTests(unittest.TestCase):
    def test_only_allowed_greetings(self):
        allowed = {"Здравствуйте", "Добрый день", "Приветствую", "Доброго дня", "Добрый вечер"}
        self.assertEqual(set(rules.GREETING_ORDER), allowed)

    def test_time_of_day(self):
        self.assertFalse(rules.greeting_valid("Добрый вечер", 12))
        self.assertTrue(rules.greeting_valid("Добрый вечер", 18))
        self.assertFalse(rules.greeting_valid("Добрый день", 9))
        self.assertTrue(rules.greeting_valid("Добрый день", 13))
        self.assertTrue(rules.greeting_valid("Здравствуйте", 3))
        self.assertTrue(rules.greeting_valid("Приветствую", 22))

    def test_rotation_in_the_morning_skips_day_and_evening(self):
        counter, seen = 0, []
        for _ in range(6):
            g, counter = rules.next_greeting(counter, 9)
            seen.append(g)
        self.assertEqual(seen, ["Здравствуйте", "Приветствую", "Доброго дня",
                                "Здравствуйте", "Приветствую", "Доброго дня"])

    def test_rotation_at_lunch_and_evening(self):
        counter, seen = 0, []
        for _ in range(5):
            g, counter = rules.next_greeting(counter, 12)
            seen.append(g)
        self.assertEqual(seen, ["Здравствуйте", "Добрый день", "Приветствую", "Доброго дня", "Здравствуйте"])
        counter, seen = 0, []
        for _ in range(4):
            g, counter = rules.next_greeting(counter, 18)
            seen.append(g)
        self.assertEqual(seen, ["Здравствуйте", "Приветствую", "Добрый вечер", "Здравствуйте"])

    def test_uzbek_rotation(self):
        a, c = rules.next_uz_greeting(0)
        b, c = rules.next_uz_greeting(c)
        d, _ = rules.next_uz_greeting(c)
        self.assertEqual([a, b, d], ["Assalomu alaykum", "Salom", "Assalomu alaykum"])


# ---------------------------------------------------------------- план

def dt(days_ago):
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()


def posts(text, n=8):
    return [{"id": i, "date": dt(i * 3), "text": text, "views": 200, "fwd": False, "urls": [],
             "mentions": [], "phones": []} for i in range(1, n + 1)]


def channel(key, username, title, about, text, **extra):
    c = {"key": key, "kind": "channel", "enriched": True, "username": username, "title": title, "about": about,
         "subs": 900, "niches": ["food"], "city_hint": "tashkent", "msgs": posts(text)}
    c.update(extra)
    return c


CANDIDATES = {
    "c1": channel("c1", "plovhouse", "Plov House Ташкент", "Чайхана: плов, шашлык. Бронь: @plov_admin",
                  "Новое меню: плов, лагман, шашлык. Бронь столика и заказ"),
    "c2": channel("c2", "milliytaom", "Milliy Taom Toshkent", "Milliy taomlar. Buyurtma uchun: @uz_admin",
                  "Bugun yangi menyu va mazali taomlar! Buyurtma uchun bizga yozing, manzil: Chilonzor"),
    "c3": channel("c3", "coffeeplaza", "Coffee Plaza Ташкент", "Кофейня, десерты. Бронь: @coffee_admin",
                  "Кофе и десерты, меню дня, заказ и бронь столика"),
    "c4": channel("c4", "nocontact", "Cafe Tashkent", "Кафе в Ташкенте", "Меню дня, обед, бронь столика и заказ"),
    "c5": channel("c5", "withsite", "Site Cafe Ташкент", "Кафе. Сайт: sitecafe.uz. Бронь: @site_admin",
                  "Меню дня, обед, бронь столика и заказ"),
    "u1": {"key": "u1", "kind": "user", "enriched": True, "username": "cafe_info_tk", "first_name": "Кафе",
           "last_name": "Ташкент", "status": "UserStatusRecently", "about": "Бронь столов, обед",
           "biz_hours": True, "biz_address": "Ташкент, Мирабад", "niches": ["food"], "city_hint": "tashkent"},
}


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.items, self.stats = outreach.build_plan(CANDIDATES, ["food"], ["tashkent"], 100, datetime.now(TZ))
        self.by_id = {i["id"]: i for i in self.items}

    def test_who_gets_a_greeting(self):
        self.assertEqual(set(self.by_id), {"plov_admin", "coffee_admin", "cafe_info_tk"})
        self.assertEqual(self.stats["not_russian"], 1)       # узбекоязычным не пишем
        self.assertEqual(self.stats["no_contact"], 1)         # канал без контакта
        self.assertNotIn("site_admin", self.by_id)            # у заведения есть сайт

    def test_ignore_legacy_flags(self):
        from copy import deepcopy
        c = deepcopy(CANDIDATES["c2"])
        c["avatar_ru"] = True
        for post in c["msgs"]:
            post.update(ru=True)
        def plan():
            return outreach.build_plan({"c2":c}, ["food"], ["tashkent"], 100, datetime.now(TZ))[0]
        self.assertFalse(plan())
        c["avatar_ru_version"] = rules.RU_EVIDENCE_VERSION
        self.assertEqual(plan()[0]["id"],"uz_admin")
        c["avatar_ru"] = False
        c["msgs"][0]["ru_version"] = rules.RU_EVIDENCE_VERSION
        self.assertTrue(plan())
        c["msgs"][0]["fwd"] = True
        self.assertFalse(plan())

    def test_categories_languages_and_context(self):
        self.assertEqual(self.by_id["plov_admin"]["category"], "national")
        self.assertEqual(self.by_id["plov_admin"]["lang"], "ru")
        self.assertIn("@plov_admin", self.by_id["plov_admin"]["context"])
        self.assertEqual(self.by_id["coffee_admin"]["category"], "coffee")

    def test_already_greeted_and_skip_list_are_excluded(self):
        items, _ = outreach.build_plan(CANDIDATES, ["food"], ["tashkent"], 100, datetime.now(TZ),
                                       skip={"@PLOV_admin"}, done={"uz_admin"})
        self.assertEqual({i["id"] for i in items}, {"coffee_admin", "cafe_info_tk"})

    def test_decorate_adds_example_inside_the_window(self):
        rows = outreach.decorate(self.items, {"ru": 0, "uz": 0})
        by = {r["id"]: r for r in rows}
        self.assertEqual(by["plov_admin"]["window"], "12:00–14:00")
        self.assertEqual(by["coffee_admin"]["window"], "17:00–19:00")


# ---------------------------------------------------------------- отправка

def person(name):
    return SimpleNamespace(first_name=name, bot=False, deleted=False, is_self=False)


class FakeClock:
    def __init__(self, start):
        self.now = start
        self.sleeps = 0

    def __call__(self):
        return self.now

    async def sleep(self, seconds):
        self.sleeps += 1
        if self.sleeps > 400:
            raise AssertionError("цикл не завершается")
        self.now += timedelta(seconds=seconds)


class FakeRng:
    @staticmethod
    def uniform(a, b):
        return a


class FakeTelegram:
    def __init__(self, clock, people, history=(), flood_on=None):
        self.clock, self.people, self.history, self.flood_on = clock, people, set(history), flood_on
        self.sent = []

    async def get_entity(self, name):
        if name not in self.people:
            raise ValueError("нет такого")
        return self.people[name]

    async def get_messages(self, entity, limit=1, scheduled=False):
        if scheduled:
            return []
        return ["старое сообщение"] if entity.first_name in self.history else []

    async def send_message(self, entity, text):
        if self.flood_on and entity.first_name == self.flood_on:
            raise errors.PeerFloodError(request=None)
        self.sent.append((entity.first_name, text, self.clock.now))


def item(recipient, category, lang="ru", recipients=None):
    return {"id": recipient.lower(), "venue": recipient, "source": "@x", "recipients": recipients or [recipient],
            "category": category, "lang": lang, "context": ""}


class SendTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.st = outreach.OutreachState(Path(self.tmp.name) / "outreach.json")
        self._orig = outreach.sleep
        self.clock = FakeClock(datetime(2026, 12, 14, 9, 30, tzinfo=TZ))     # понедельник, 09:30

        async def fake_sleep(s):
            await self.clock.sleep(s)

        outreach.sleep = fake_sleep

    def tearDown(self):
        outreach.sleep = self._orig
        self.tmp.cleanup()

    def run_loop(self, plan, tg, limit=15):
        asyncio.run(outreach.run_loop(tg, plan, self.st, limit, now_fn=self.clock,
                                      sleep_fn=self.clock.sleep, rng=FakeRng))

    def test_each_category_goes_out_in_its_window_with_a_fitting_greeting(self):
        people = {n: person(n) for n in ["coffee", "plov", "bar", "resto", "uz"]}
        tg = FakeTelegram(self.clock, people)
        plan = [item("resto", "restaurant"), item("plov", "national"), item("coffee", "coffee"),
                item("bar", "bar"), item("uz", "restaurant", lang="uz")]
        self.run_loop(plan, tg)
        windows = {"coffee": (17, 19), "plov": (12, 14), "bar": (9, 11), "resto": (12, 14), "uz": (12, 14)}
        self.assertEqual({n for n, _, _ in tg.sent}, set(people))
        for name, text, at in tg.sent:
            lo, hi = windows[name]
            self.assertTrue(lo <= at.hour < hi, f"{name} в {at}")
            if name == "uz":
                self.assertIn(text, rules.UZ_GREETINGS)
            else:
                self.assertTrue(rules.greeting_valid(text, at.hour), f"{text} в {at.hour} ч")
        order = [n for n, _, _ in tg.sent]
        self.assertEqual(order[0], "bar")                       # утро
        self.assertEqual(set(order[1:4]), {"plov", "resto", "uz"})  # обед
        self.assertEqual(order[4:], ["coffee"])                 # вечер
        self.assertEqual(len(self.st.sent), 5)

    def test_greetings_rotate_instead_of_repeating(self):
        people = {n: person(n) for n in ["a", "b", "c", "d"]}
        tg = FakeTelegram(self.clock, people)
        self.clock.now = datetime(2026, 12, 14, 12, 0, tzinfo=TZ)
        self.run_loop([item(n, "national") for n in "abcd"], tg)
        texts = [t for _, t, _ in tg.sent]
        self.assertEqual(texts, ["Здравствуйте", "Добрый день", "Приветствую", "Доброго дня"])

    def test_daily_limit_moves_the_rest_to_the_next_day(self):
        people = {n: person(n) for n in ["a", "b", "c"]}
        tg = FakeTelegram(self.clock, people)
        self.clock.now = datetime(2026, 12, 14, 12, 0, tzinfo=TZ)
        self.run_loop([item(n, "national") for n in "abc"], tg, limit=2)
        days = [at.date().isoformat() for _, _, at in tg.sent]
        self.assertEqual(days, ["2026-12-14", "2026-12-14", "2026-12-15"])

    def test_peer_flood_stops_the_day(self):
        people = {n: person(n) for n in ["a", "b", "c"]}
        tg = FakeTelegram(self.clock, people, flood_on="b")
        self.clock.now = datetime(2026, 12, 14, 12, 0, tzinfo=TZ)
        plan = [item(n, "national") for n in "abc"]
        with self.assertRaises(AssertionError):             # b блокируется, цикл ждёт завтра и снова упирается в b
            self.run_loop(plan, tg)
        self.assertEqual([n for n, _, _ in tg.sent], ["a"])
        self.assertIsNotNone(self.st.blocked_date)
        self.assertEqual({a.date().isoformat() for _, _, a in tg.sent}, {"2026-12-14"})

    def test_existing_conversation_is_skipped_and_never_greeted(self):
        people = {n: person(n) for n in ["old", "new"]}
        tg = FakeTelegram(self.clock, people, history={"old"})
        self.clock.now = datetime(2026, 12, 14, 12, 0, tzinfo=TZ)
        self.run_loop([item("old", "national"), item("new", "national")], tg)
        self.assertEqual([n for n, _, _ in tg.sent], ["new"])
        self.assertEqual(self.st.skipped["old"]["reason"], "уже есть переписка")

    def test_channel_or_bot_as_contact_falls_back_to_the_next_name(self):
        people = {"some_channel": SimpleNamespace(title="Канал", broadcast=True),
                  "helper_bot": SimpleNamespace(first_name="Бот", bot=True, deleted=False, is_self=False),
                  "manager": person("manager")}
        tg = FakeTelegram(self.clock, people)
        self.clock.now = datetime(2026, 12, 14, 12, 0, tzinfo=TZ)
        self.run_loop([item("some_channel", "national", recipients=["some_channel", "helper_bot", "ghost", "manager"])], tg)
        self.assertEqual([n for n, _, _ in tg.sent], ["manager"])
        self.assertEqual(self.st.sent["some_channel"]["recipient"], "manager")

    def test_nobody_found_is_marked_failed(self):
        tg = FakeTelegram(self.clock, {})
        self.clock.now = datetime(2026, 12, 14, 12, 0, tzinfo=TZ)
        self.run_loop([item("ghost", "national")], tg)
        self.assertEqual(tg.sent, [])
        self.assertIn("ghost", self.st.failed)

    def test_state_survives_restart_and_nobody_is_greeted_twice(self):
        people = {n: person(n) for n in ["a", "b"]}
        tg = FakeTelegram(self.clock, people)
        self.clock.now = datetime(2026, 12, 14, 12, 0, tzinfo=TZ)
        plan = [item("a", "national"), item("b", "national")]
        self.run_loop(plan[:1], tg)
        self.st.save()
        st2 = outreach.OutreachState(self.st.path).load()
        self.assertEqual(st2.counters, self.st.counters)
        self.assertIn("a", st2.done_recipients())
        items, _ = outreach.build_plan(CANDIDATES, ["food"], ["tashkent"], 100, datetime.now(TZ),
                                       done=st2.done_recipients() | {"plov_admin"})
        self.assertNotIn("plov_admin", {i["id"] for i in items})


class SafetyTests(unittest.TestCase):
    def test_run_without_send_never_connects(self):
        called = []
        orig = outreach.finder.make_client
        outreach.finder.make_client = lambda *a, **k: called.append(1) or (_ for _ in ()).throw(AssertionError("подключение"))
        try:
            args = outreach.build_parser().parse_args(["run"])
            self.assertFalse(args.send)
            self.assertEqual(args.daily_limit, outreach.DEFAULT_DAILY_LIMIT)
            with tempfile.TemporaryDirectory() as d:
                outreach.DATA, outreach.OUT = Path(d), Path(d)
                asyncio.run(outreach.cmd_run(args))
        finally:
            outreach.finder.make_client = orig
            outreach.DATA, outreach.OUT = outreach.finder.DATA, outreach.finder.OUT
        self.assertEqual(called, [])


if __name__ == "__main__":
    unittest.main()
