"""Проверки чистой логики: ссылки, телефоны, город, ликвидность."""
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import analyze  # noqa: E402
import config  # noqa: E402

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)


def post(days_ago, text="", views=100, fwd=False, urls=None, mentions=None, phones=None):
    return {
        "id": days_ago, "date": (NOW - timedelta(days=days_ago)).isoformat(), "text": text,
        "views": views, "fwd": fwd, "urls": urls or [], "mentions": mentions or analyze.extract_mentions(text),
        "phones": phones or analyze.extract_phones(text),
    }


class UrlTests(unittest.TestCase):
    def test_extract(self):
        text = "Заказ: https://t.me/cafe_bot?start=1, сайт www.cafe.uz, инстаграм instagram.com/cafe.uz. Почта info@cafe.uz"
        urls = analyze.extract_urls(text)
        self.assertIn("https://t.me/cafe_bot?start=1", urls)
        self.assertIn("www.cafe.uz", urls)
        self.assertIn("instagram.com/cafe.uz", urls)
        self.assertFalse([u for u in urls if u.startswith("info@")])
        self.assertEqual(len(urls), 3)

    def test_classify(self):
        cases = {
            "https://t.me/cafe_bot": "bot",
            "https://t.me/cafeBot?start=abc": "bot",
            "https://t.me/mybot/app": "bot",
            "https://t.me/cafe": "telegram",
            "https://t.me/cafe/123": "telegram",
            "https://t.me/c/123/4": "telegram",
            "https://t.me/+AbCdEf": "telegram",
            "tg://resolve?domain=abcdbot": "bot",
            "https://instagram.com/cafe": "social",
            "https://maps.app.goo.gl/xyz": "map",
            "https://goo.gl/maps/xyz": "map",
            "https://yandex.uz/maps/10335/tashkent": "map",
            "https://2gis.uz/tashkent/firm/1": "map",
            "https://bit.ly/abc": "short",
            "https://linktr.ee/cafe": "hub",
            "https://wolt.com/ru/uzb/tashkent/restaurant/x": "aggregator",
            "https://telegra.ph/menu-12-01": "content",
            "cafe.uz": "site",
            "https://www.mycafe.uz/menu": "site",
            "mycafe.tilda.ws": "site",
        }
        for url, want in cases.items():
            self.assertEqual(analyze.classify_url(url)[0], want, url)

    def test_site_label_is_domain(self):
        self.assertEqual(analyze.classify_url("https://www.mycafe.uz/menu?x=1"), ("site", "mycafe.uz"))

    def test_summarize_marks_bot_mentions(self):
        res = analyze.summarize_links(["https://t.me/cafe"], ["order_bot", "manager"])
        self.assertEqual(res["bot"], ["@order_bot"])
        self.assertEqual(res["site"], [])


class PhoneTests(unittest.TestCase):
    def test_international(self):
        self.assertEqual(analyze.extract_phones("Тел: +998 90 123-45-67"), ["+998901234567"])
        self.assertEqual(analyze.extract_phones("998(71)207-97-77"), ["+998712079777"])
        self.assertEqual(analyze.extract_phones("+998901234567, +998 99 111 22 33"),
                         ["+998901234567", "+998991112233"])

    def test_local_only_with_hint(self):
        self.assertEqual(analyze.extract_phones("Бронь: 90 123 45 67"), ["+998901234567"])
        self.assertEqual(analyze.extract_phones("Цена 90 123 45 67"), [])

    def test_no_partial_match_inside_long_number(self):
        self.assertEqual(analyze.extract_phones("Тел +9989012345678901"), [])

    def test_dedupe(self):
        self.assertEqual(analyze.extract_phones("+998901234567\nтел 90 123 45 67"), ["+998901234567"])


class CityTests(unittest.TestCase):
    def test_title_wins(self):
        self.assertEqual(analyze.guess_city("Кафе Самарканд", "", []), "samarkand")

    def test_style_word_in_posts_does_not_beat_about(self):
        about = "Ресторан в центре Ташкента, Юнусабад"
        self.assertEqual(analyze.guess_city("Plov House", about, ["самаркандский плов"]), "tashkent")

    def test_unknown(self):
        self.assertIsNone(analyze.guess_city("Plov House", "вкусно", ["привет"]))

    def test_district_means_tashkent(self):
        self.assertEqual(analyze.guess_city("Cafe", "Чиланзар, 5 квартал", []), "tashkent")


class TierTests(unittest.TestCase):
    def test_tiers(self):
        self.assertEqual(analyze.tier_of(0, 4), "A")
        self.assertEqual(analyze.tier_of(30, 4), "A")
        self.assertEqual(analyze.tier_of(31, 10), "B")
        self.assertEqual(analyze.tier_of(10, 3), "B")
        self.assertEqual(analyze.tier_of(60, 2), "B")
        self.assertIsNone(analyze.tier_of(61, 10))
        self.assertIsNone(analyze.tier_of(5, 1))
        self.assertIsNone(analyze.tier_of(None, 0))


class ChannelTests(unittest.TestCase):
    def channel(self, msgs, about="Ресторан в Ташкенте. Бронь: +998 90 123-45-67", **kw):
        c = {"key": "c1", "username": "plovhouse", "title": "Plov House", "subs": 1200,
             "about": about, "msgs": msgs, "niches": ["food"], "city_hint": "tashkent"}
        c.update(kw)
        return analyze.analyze_channel(c, NOW, ["food"])

    def live_msgs(self):
        return [post(i * 3, "Новое меню! Обед, бронь столика по номеру", views=300 + i) for i in range(1, 9)]

    def test_live_clean_venue(self):
        row = self.channel(self.live_msgs())
        self.assertEqual(row["tier"], "A")
        self.assertTrue(row["clean"])
        self.assertEqual(row["city"], "tashkent")
        self.assertEqual(row["phones"], ["+998901234567"])
        self.assertGreaterEqual(row["venue_score"], 3)
        self.assertEqual(row["last_post"], (NOW - timedelta(days=3)).date().isoformat())
        self.assertEqual(row["posts_30d"], 8)
        self.assertGreater(row["score"], 100)

    def test_site_in_post_is_not_clean(self):
        msgs = self.live_msgs()
        msgs[0]["urls"] = ["https://plovhouse.uz/order"]
        row = self.channel(msgs)
        self.assertFalse(row["clean"])
        self.assertEqual(row["sites"], ["plovhouse.uz"])

    def test_bot_mention_is_not_clean(self):
        msgs = self.live_msgs()
        msgs[1]["mentions"] = ["plovhouse_bot"]
        row = self.channel(msgs)
        self.assertFalse(row["clean"])
        self.assertEqual(row["bots"], ["@plovhouse_bot"])

    def test_site_in_about_is_not_clean(self):
        row = self.channel(self.live_msgs(), about="Ташкент. Заказ на plovhouse.uz")
        self.assertFalse(row["clean"])

    def test_dead_channel(self):
        row = self.channel([post(200, "меню"), post(220, "меню")])
        self.assertIsNone(row["tier"])
        self.assertEqual(row["score"], 0.0)

    def test_forwards_do_not_count_as_activity(self):
        row = self.channel([post(i, "меню", fwd=True) for i in range(1, 10)])
        self.assertIsNone(row["tier"])
        self.assertEqual(row["last_post"], "")

    def test_contacts_exclude_own_name_and_bots(self):
        about = "Бронь: @manager_anvar, заказ @plovhouse_bot, канал @plovhouse"
        row = self.channel(self.live_msgs(), about=about)
        self.assertEqual(row["contacts"], ["manager_anvar"])

    def test_ranking_prefers_clean_and_fresh(self):
        good = self.channel(self.live_msgs())
        with_site = self.channel([dict(m, urls=["https://plovhouse.uz"]) for m in self.live_msgs()])
        weak = self.channel([post(45, "меню обед"), post(50, "меню обед")])
        self.assertGreater(good["score"], with_site["score"])
        self.assertGreater(with_site["score"], weak["score"] - 41)  # у слабого тир B
        self.assertEqual(weak["tier"], "B")


class AccountTests(unittest.TestCase):
    def test_alive_and_business(self):
        c = {"key": "u1", "username": "cafe_tashkent", "first_name": "Кафе", "last_name": "Ташкент",
             "status": "UserStatusRecently", "about": "Бронь столов", "biz_hours": True, "biz_address": "Ташкент, Мирабад"}
        row = analyze.analyze_account(c, NOW, ["food"])
        self.assertTrue(row["alive"])
        self.assertTrue(row["clean"])
        self.assertEqual(row["city"], "tashkent")

    def test_old_offline_is_not_alive(self):
        c = {"key": "u2", "username": "x", "status": "UserStatusOffline",
             "was_online": (NOW - timedelta(days=40)).isoformat()}
        self.assertFalse(analyze.analyze_account(c, NOW, ["food"])["alive"])
        c["was_online"] = (NOW - timedelta(days=3)).isoformat()
        self.assertTrue(analyze.analyze_account(c, NOW, ["food"])["alive"])


if __name__ == "__main__":
    unittest.main()
