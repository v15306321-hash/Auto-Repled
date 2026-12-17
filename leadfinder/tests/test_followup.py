import random
import sys
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
import followup
import outreach
import outreach_rules as rules

TZ = rules.TASHKENT


def at(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=TZ)


class SampleTests(unittest.TestCase):
    def test_sample_by_link_and_by_case_text(self):
        msgs = [(True, "Здравствуйте", at(10, 9)), (False, "Добрый день", at(10, 10)),
                (True, "Вот пример нашей работы для вашей сферы:\nhttps://t.me/AvenueDigital/45", at(10, 11))]
        self.assertEqual(followup.sample_time(msgs), at(10, 11))
        msgs = [(True, "Кейс №5 Root's Bakery", at(11, 10, 30))]
        self.assertEqual(followup.sample_time(msgs), at(11, 10, 30))
        self.assertIsNone(followup.sample_time([(True, "Здравствуйте", at(10, 9))]))

    def test_silent_only_if_no_reply_after_sample(self):
        sample = at(10, 11)
        before = [(False, "Отлично, давайте", at(10, 10)), (True, "ссылка t.me/AvenueDigital/45", sample)]
        self.assertTrue(followup.is_silent(before, sample))
        self.assertFalse(followup.is_silent(before + [(False, "Посмотрим", at(10, 12))], sample))

    def test_due_date_is_two_days_later(self):
        self.assertEqual(followup.due_date(at(10, 23)), date(2026, 12, 12))

    def test_already_followed(self):
        self.assertTrue(followup.already_followed([(True, followup.build_text("Анна", "ваш бар"), at(13, 12))]))
        self.assertFalse(followup.already_followed([(False, followup.MARK, at(13, 12))]))


class TextTests(unittest.TestCase):
    def test_text_with_and_without_name(self):
        self.assertEqual(
            followup.build_text("Эльвира", "ваш ресторан"),
            "Добрый день Эльвира. Если вы ещё не забыли про моё предложение то для следующего этапа "
            "мне нужен ваш ответ: Будем ли мы продвигать ваш ресторан вперёд.")
        self.assertTrue(followup.build_text("", "ваше кафе").startswith("Добрый день. Если вы ещё"))

    def test_business_phrase(self):
        p = followup.business_phrase
        self.assertEqual(p("phones", "iPhone Market"), "ваш магазин")
        self.assertEqual(p("dental", "Smile"), "вашу стоматологию")
        self.assertEqual(p("fitness", "Fit"), "ваш фитнес-клуб")
        self.assertEqual(p("beauty", "Glam"), "ваш салон красоты")
        self.assertEqual(p("restaurant", "Cafe Nika"), "ваше кафе")
        self.assertEqual(p("restaurant", "Сыроварня"), "ваше заведение")
        self.assertEqual(p("coffee", "Coffee Joy"), "вашу кофейню")
        self.assertEqual(p(None, "Zaytoon Restaurant"), "ваш ресторан")
        self.assertEqual(p(None, "Что-то"), "ваше заведение")

    def test_names(self):
        n = followup.extract_name
        self.assertEqual(n(["Здравствуйте", "Эльвира Чем могу помочь?"]), "Эльвира")
        self.assertEqual(n(["Добрый вечер", "Адиба"]), "Адиба")
        self.assertEqual(n(["Спасибо что обратились. Меня зовут Севара, чем я могу вам помочь?"]), "Севара")
        self.assertEqual(n(["Здравствуйте", "Николай менеджер"]), "Николай")
        self.assertEqual(n(["Добрый вечер", "Передали руководству", "Хорошо", "Спасибо"]), "")
        self.assertEqual(n(["Здравствуйте!", "Менеджер."]), "")
        self.assertEqual(n(["Аха", "Ладно"]), "")


class SlotTests(unittest.TestCase):
    def test_slots_inside_window_and_apart(self):
        rng = random.Random(1)
        now = at(16, 8)
        slots = followup.assign_slots([date(2026, 12, 14)] * 12, now, [], rng)
        self.assertEqual(len(slots), 12)
        for s in slots:
            self.assertTrue(12 * 60 <= s.hour * 60 + s.minute <= 15 * 60 + 30, s)
        ordered = sorted(slots)
        for a, b in zip(ordered, ordered[1:]):
            if a.date() == b.date():
                self.assertGreaterEqual(b - a, followup.MIN_GAP)

    def test_overflow_goes_to_next_day(self):
        rng = random.Random(2)
        slots = followup.assign_slots([date(2026, 12, 16)] * 40, at(16, 8), [], rng)
        self.assertEqual({s.date() for s in slots}, {date(2026, 12, 16), date(2026, 12, 17)})

    def test_late_in_the_day_starts_tomorrow(self):
        slots = followup.assign_slots([date(2026, 12, 14)], at(16, 15, 29), [], random.Random(3))
        self.assertEqual(slots[0].date(), date(2026, 12, 17))

    def test_not_before_due_date(self):
        slots = followup.assign_slots([date(2026, 12, 19)], at(16, 8), [], random.Random(4))
        self.assertEqual(slots[0].date(), date(2026, 12, 19))

    def test_respects_already_taken(self):
        taken = [at(16, 12, 3)]
        slots = followup.assign_slots([date(2026, 12, 16)], at(16, 8), taken, random.Random(5))
        self.assertGreaterEqual(abs(slots[0] - taken[0]), followup.MIN_GAP)


class NicheTests(unittest.TestCase):
    def test_new_niches_have_everything(self):
        self.assertNotIn("beauty", config.DEFAULT_NICHES)         # убрана пользователем 17.12
        for niche in ("dental", "fitness"):
            self.assertIn(niche, config.DEFAULT_NICHES)
            self.assertIn(niche, config.NICHES)
            self.assertIn(niche, rules.CATEGORY_RU)
            self.assertIn(niche, rules.WINDOWS)
            item = outreach.make_item("X", "x", ["x"], ["кафе ресторан"], "", niche=niche)
            self.assertEqual(item["category"], niche)
        self.assertFalse(config.blacklisted("Магазин красоты", "beauty"))


if __name__ == "__main__":
    unittest.main()
