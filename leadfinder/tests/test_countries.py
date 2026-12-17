"""Новые страны поиска (Узбекистан первым) и новые ниши: клиники, гостиницы, автосервисы."""
import unittest
from datetime import datetime, timezone

import analyze
import config
import finder
import outreach
import outreach_rules as rules


class FixedRng:
    def uniform(self, a, b):
        return a


class SearchOrderTests(unittest.TestCase):
    def test_uzbekistan_goes_first_and_country_order_is_kept(self):
        qs = finder.build_queries(["almaty", "tashkent", "yerevan", "samarkand"], ["food"])
        countries = [config.country_of(c) for _, _, c in qs]
        self.assertEqual(countries[0], "uz")
        first_foreign = countries.index("kz")
        self.assertEqual(set(countries[:first_foreign]), {"uz"})
        self.assertEqual(set(countries[first_foreign:]), {"kz", "am"})
        self.assertLess(countries.index("kz"), countries.index("am"))

    def test_next_country_only_after_uzbekistan_is_done(self):
        qs = finder.build_queries(["tashkent", "almaty"], ["auto"])
        uz = {q for q, _, c in qs if c == "tashkent"}
        todo = finder.todo_for_run(qs, set(), 5)
        self.assertTrue(all(c == "tashkent" for _, _, c in todo))
        todo = finder.todo_for_run(qs, uz, 5)
        self.assertTrue(todo and all(c == "almaty" for _, _, c in todo))

    def test_per_run_limit(self):
        qs = finder.build_queries(config.DEFAULT_CITIES, config.DEFAULT_NICHES)
        self.assertEqual(len(finder.todo_for_run(qs, set(), 100)), 100)

    def test_every_city_has_country_and_osh_is_not_searched(self):
        for key, city in config.CITIES.items():
            self.assertIn(city["country"], config.COUNTRY_ORDER, key)
        self.assertEqual(config.CITIES["osh"]["queries"], [])          # «ош» — это ещё и плов
        self.assertEqual(config.DEFAULT_CITIES[0], "tashkent")

    def test_city_detection(self):
        self.assertEqual(analyze.guess_city("Кафе Алматы", "", []), "almaty")
        self.assertEqual(analyze.guess_city("Hotel Batumi", "", []), "batumi")
        self.assertEqual(analyze.guess_city("Плов центр", "Лучший ош в городе", []), None)


class NicheTests(unittest.TestCase):
    def test_new_niches_are_searched_beauty_is_not(self):
        for n in ("clinic", "hotel", "auto"):
            self.assertIn(n, config.DEFAULT_NICHES)
        self.assertNotIn("beauty", config.DEFAULT_NICHES)
        self.assertNotIn("косметология", config.NICHES["clinic"]["words"])

    def test_auto_service_passes_gate(self):
        self.assertTrue(outreach.venue_like("Автосервис Мотор", "Ремонт двигателя, замена масла", [], "auto"))
        self.assertTrue(outreach.venue_like("Detailing Pro", "Автомойка и детейлинг, сервис", [], "auto"))
        # продажа машин и автошкола — не автосервис
        self.assertFalse(outreach.venue_like("Автосалон", "Продажа авто, автосервис", [], "auto"))
        # для других ниш ремонт по-прежнему отсекается
        self.assertFalse(outreach.venue_like("Кафе", "ремонт кофемашин", [], "food"))

    def test_clinic_and_hotel_gate(self):
        self.assertTrue(outreach.venue_like("Клиника Здоровье", "Медицинский центр, массаж и УЗИ", [], "clinic"))
        self.assertFalse(outreach.venue_like("Клиника косметологии", "уколы красоты", [], "clinic"))
        self.assertTrue(outreach.venue_like("Hotel Ararat", "Отель в центре Еревана, СПА", [], "hotel"))
        self.assertFalse(outreach.venue_like("Врач Иванова", "лечение, консультации", [], "clinic"))

    def test_categories_have_windows(self):
        for n in ("clinic", "hotel", "auto"):
            self.assertIn(n, config.OWN_CATEGORY)
            self.assertIn(n, rules.WINDOWS)
            self.assertIn(n, rules.CATEGORY_RU)


class PhoneTests(unittest.TestCase):
    def test_foreign_numbers(self):
        self.assertEqual(analyze.extract_phones("Тел: +7 701 234-56-78"), ["+77012345678"])
        self.assertEqual(analyze.extract_phones("+7 916 123 45 67"), [])            # Россия
        self.assertEqual(analyze.extract_phones("+996 555 123 456"), ["+996555123456"])
        self.assertEqual(analyze.extract_phones("+374 91 234567 и +995 599 12 34 56"),
                         ["+37491234567", "+995599123456"])
        self.assertEqual(analyze.extract_phones("+373 69 123 456"), ["+37369123456"])
        self.assertEqual(analyze.extract_phones("Бронь: +7 701 234 56 78"), ["+77012345678"])

    def test_local_phone(self):
        for p in ("+998901234567", "+77012345678", "+996555123456", "+37491234567", "+995599123456", "+37369123456"):
            self.assertTrue(outreach.local_phone(p), p)
        self.assertFalse(outreach.local_phone("+79161234567"))


class LocalTimeTests(unittest.TestCase):
    def test_moldova_summer_and_winter(self):
        self.assertEqual(rules.country_tz("md", datetime(2026, 7, 1, tzinfo=timezone.utc)).utcoffset(None).seconds, 3 * 3600)
        self.assertEqual(rules.country_tz("md", datetime(2026, 12, 1, tzinfo=timezone.utc)).utcoffset(None).seconds, 2 * 3600)
        self.assertEqual(rules.local_hour(datetime(2026, 12, 18, 12, tzinfo=rules.TASHKENT), "kg"), 13)

    def test_window_is_local(self):
        now = datetime(2026, 12, 18, 2, 0, tzinfo=rules.TASHKENT)
        items = [{"id": "md", "category": "coffee", "country": "md"},
                 {"id": "kg", "category": "coffee", "country": "kg"}]
        slots = outreach.plan_slots(items, ["a"], {}, now, 1, 5, rng=FixedRng())
        hours = {it["id"]: rules.local_hour(at, it["country"]) for at, _, it in slots}
        self.assertEqual(hours, {"md": 17, "kg": 17})          # вечером по местному времени

    def test_kazakh_text_is_not_russian(self):
        kz = "Біз сізді күтеміз! Мәзір және бағалар"
        self.assertEqual(rules.post_language(kz), "other")
        self.assertFalse(rules.writes_russian(["Кафе", "", kz, kz, "Ждём вас каждый день"]))


class PriorityTests(unittest.TestCase):
    def test_uzbek_leads_first_and_city_in_saved_line(self):
        kz = outreach.make_item("Кафе Алма", "@alma", ["alma"], ["x"], "", niche="food", city="almaty")
        uz = outreach.make_item("Кафе Тош", "@tosh", ["tosh"], ["x"], "", niche="food", city="tashkent")
        items = sorted([kz, uz], key=outreach.country_rank)
        self.assertEqual([i["country"] for i in items], ["uz", "kz"])
        self.assertIn("🇰🇿 Алматы", outreach.saved_line(kz))
        self.assertNotIn("🇺🇿", outreach.saved_line(uz))


class ReplaceRetryTests(unittest.TestCase):
    def test_busy_file_is_retried_not_fatal(self):
        import os
        import tempfile
        from pathlib import Path
        from unittest import mock

        import fsutil
        real, calls = os.replace, []

        def flaky(src, dst):
            calls.append(1)
            if len(calls) < 3:
                raise PermissionError("файл открыт другой программой")
            real(src, dst)

        with tempfile.TemporaryDirectory() as d, mock.patch("fsutil.os.replace", flaky), \
                mock.patch("fsutil.time.sleep", lambda s: None):
            path = Path(d) / "state.json"
            fsutil.write_text_atomic(path, "{}")
            self.assertEqual(path.read_text(encoding="utf-8"), "{}")
        self.assertEqual(len(calls), 3)


if __name__ == "__main__":
    unittest.main()
