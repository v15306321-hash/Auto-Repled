import unittest
from datetime import datetime

import config
import organize
import outreach
import outreach_rules as rules


class FixedRng:
    def uniform(self, a, b):
        return a


class RussianOnlyTests(unittest.TestCase):
    def test_uzbek_channel_is_rejected(self):
        uz = "Bizning menyu: mazali taomlar va yetkazib berish"
        ru = "Свежая выпечка каждый день, доставка по городу"
        self.assertFalse(rules.writes_russian(["Kafe Uz", "", uz, uz]))
        self.assertTrue(rules.writes_russian(["Kafe Uz", "", uz, uz, ru]))
        self.assertFalse(rules.writes_russian([uz + " / Доставка"]))
        self.assertTrue(rules.writes_russian([uz + " / Доставка по городу"]))
        for noise in ("admin", "Админ", "Админ Ташкент", "Админ доставка", "Кафе Ромашка",
                      "Заказ", "Админ @rus доставка", "Нархи арзон админ", "Тезкор етказиб бериш",
                      "#доставка #заказ", "Доставка доставка", "Тошкент шахар буйлаб админ"):
            self.assertFalse(rules.writes_russian([uz, noise]), noise)
        self.assertFalse(rules.writes_russian(["Доставка","Заказ"]))
        for fragment in ("Заказы принимаем", "Доставка сегодня", "Пишите нам", "Ждём вас", "Скидки на одежду"):
            self.assertTrue(rules.writes_russian([uz + " " + fragment]), fragment)
        self.assertTrue(rules.writes_russian(["Кафе Ромашка", "", ru, ru, uz]))

    def test_shop_word_allowed_only_for_shops(self):
        self.assertTrue(config.blacklisted("Магазин Обуви", "food"))
        self.assertFalse(config.blacklisted("Магазин Обуви", "clothes"))


class SlotTests(unittest.TestCase):
    def test_limit_per_account_and_windows(self):
        now = datetime(2026, 12, 15, 2, 0, tzinfo=rules.TASHKENT)
        items = [{"id": str(i), "category": "restaurant"} for i in range(10)] + [{"id": "b", "category": "bar"}]
        slots = outreach.plan_slots(items, ["a", "b"], {}, now, 1, 3, rng=FixedRng())
        self.assertEqual(len(slots), 6)
        self.assertEqual(sorted(a for _, a, _ in slots).count("a"), 3)
        for at, _, item in slots:
            start, end = rules.WINDOWS[item["category"]]
            self.assertTrue(start <= at.hour < end)
        times = sorted(at for at, a, _ in slots if a == "a")
        self.assertTrue(all((y - x).total_seconds() >= outreach.GAP_SECONDS[0] for x, y in zip(times, times[1:])))


class FolderTests(unittest.TestCase):
    def test_folders(self):
        offer = (True, "Могу бесплатно показать пример своей работы")
        self.assertEqual(organize.folder_for([(True, "Здравствуйте")], "x", set()), "Не лиды")
        self.assertEqual(organize.folder_for([offer, (False, "Да, покажите")], "x", set()), "Лиды")
        self.assertEqual(organize.folder_for([offer, (False, "Нет, спасибо")], "x", set()), "Не лиды")
        self.assertEqual(organize.folder_for([(True, "Здравствуйте"), (False, "Да, здравствуйте")], "x", set()), "Не лиды")
        self.assertEqual(organize.folder_for([(False, "слушаю")], "Cafe_X", {"cafe_x"}), "Лиды")


if __name__ == "__main__":
    unittest.main()
