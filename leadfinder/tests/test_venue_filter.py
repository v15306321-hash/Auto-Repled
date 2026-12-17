import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import outreach


class VenueLikeTests(unittest.TestCase):
    def test_football_and_legal_channels_are_not_venues(self):
        for title in ("БАРСЕЛОНА❤️BLAUGRANA", "ФК Ливерпуль", "Champions League • Лига Чемпионов",
                      "Правовая информация", "Инсайды от Фабрицио", "Lider_Hikers ⛰"):
            self.assertFalse(outreach.venue_like(title, "", ["тренировка, зал, расписание"], "fitness"), title)

    def test_real_venues_pass(self):
        self.assertTrue(outreach.venue_like("GYMKiDs Ташкент КЦ", "Фитнес для детей", [], "fitness"))
        self.assertTrue(outreach.venue_like("Yoga Space", "Студия йоги в Ташкенте", [], "fitness"))
        self.assertTrue(outreach.venue_like("Smile Dental", "Стоматология, красота улыбки, спа для дёсен", [], "dental"))
        self.assertTrue(outreach.venue_like("Чайхана Бухара", "", ["Плов и шашлык каждый день"], "food"))
        self.assertTrue(outreach.venue_like("Мир Обуви", "Обувь и сумки", [], "clothes"))

    def test_niche_word_is_required(self):
        # слова «тренер», «зал», «расписание» одни не делают канал фитнес-клубом
        self.assertFalse(outreach.venue_like("Новый канал", "Тренер, зал, расписание", ["тренер сегодня в зале"], "fitness"))

    def test_short_word_matches_whole_word_only(self):
        self.assertFalse(outreach.venue_like("Барселона", "", [], "food"))     # «бар» внутри слова не считается
        self.assertTrue(outreach.venue_like("Sky Village", "Лучший бар города", [], "food"))

    def test_repair_wholesale_labs_and_boards_are_not_shops(self):
        self.assertFalse(outreach.venue_like("Samsung Service", "ремонт телефонов, оптом запчасти", [], "phones"))
        self.assertFalse(outreach.venue_like("Ургенч SAMSUNG Сервис", "", [], "phones"))
        self.assertFalse(outreach.venue_like("Техника в Ташкенте", "смартфоны: продать или приобрести товар", [], "phones"))
        self.assertFalse(outreach.venue_like("Ulug'bek Dental", "Dental technician, лаборатория циркон", [], "dental"))
        self.assertFalse(outreach.venue_like("Coffeegear", "кофейные аксессуары для бариста", [], "food"))

    def test_fitness_needs_a_club_not_a_trainer_or_a_community(self):
        self.assertFalse(outreach.venue_like("Йога с Анной", "Хатха-йога, запись у тренера", [], "fitness"))
        self.assertFalse(outreach.venue_like("Единоборства", "Сообщество любителей MMA и тренировок", [], "fitness"))
        self.assertTrue(outreach.venue_like("Iron Gym", "Тренажерный зал, абонементы", [], "fitness"))
        self.assertTrue(outreach.venue_like("Fit Club", "Фитнес клуб в Ташкенте", [], "fitness"))

    def test_generic_online_shop_is_not_enough(self):
        self.assertFalse(outreach.venue_like("Фиалки", "Интернет магазин цветов", [], "clothes"))
        self.assertTrue(outreach.venue_like("Модный дом", "Интернет магазин, женская одежда", [], "clothes"))

    def test_beauty_and_alike_are_never_written_to(self):
        for title, about, niche in (("NAILS777", "Маникюр, ногти Ташкент", "beauty"),
                                    ("Ксения", "Шугаринг и ресницы", "food"),
                                    ("Barbershop 1", "Стрижки, барбер", None),
                                    ("Glow", "Интернет магазин косметики и одежды", "clothes"),
                                    ("Relax SPA", "Фитнес и массаж", "fitness")):
            self.assertFalse(outreach.venue_like(title, about, [], niche), title)
        self.assertTrue(outreach.venue_like("Fit Club", "Фитнес клуб, бассейн, массаж и спа", [], "fitness"))

    def test_news_word_in_a_real_clinic_title_is_fine(self):
        self.assertTrue(outreach.venue_like("HI DENTAL NEWS", "Стоматологическая клиника, имплантация", [], "dental"))

    def test_posts_alone_do_not_make_a_venue(self):
        self.assertFalse(outreach.venue_like("Канал", "О жизни", ["ресторан кафе плов шашлык"], "food"))

    def test_list_line_explains_what_the_client_does(self):
        item = outreach.make_item("Nails Studio", "ch", ["boss"], ["маникюр"], "", niche="beauty",
                                  about="Мастер маникюра, студия в Сергели. Запись открыта")
        line = outreach.saved_line(item)
        self.assertTrue(line.startswith("Nails Studio — @boss — салон красоты: Мастер маникюра"))
        self.assertLessEqual(len(line), 140)

    def test_unknown_niche_falls_back_to_food_words(self):
        self.assertTrue(outreach.venue_like("Вкусное кафе", "", [], None))
        self.assertFalse(outreach.venue_like("Что-то", "", [], None))


if __name__ == "__main__":
    unittest.main()
