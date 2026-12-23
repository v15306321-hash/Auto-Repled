"""Правила приветствий: категория заведения, время отправки, язык, формулировка. Без сети."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

# Узбекистан: UTC+5 круглый год, перехода на летнее время нет.
TASHKENT = timezone(timedelta(hours=5))
# Часовые пояса стран поиска (без перехода на летнее время, кроме Молдовы: см. country_tz)
COUNTRY_UTC = {"uz": 5, "kz": 5, "kg": 6, "am": 4, "ge": 4, "md": 2}


def _last_sunday(year: int, month: int) -> datetime:
    day = datetime(year, month + 1, 1, tzinfo=timezone.utc) - timedelta(days=1)
    return day - timedelta(days=(day.weekday() + 1) % 7)


def country_tz(country: str | None, at: datetime | None = None) -> timezone:
    """Местное время заведения. Молдова летом (последнее воскресенье марта — октября) живёт по UTC+3."""
    hours = COUNTRY_UTC.get(country or "uz", 5)
    if country == "md":
        at = (at or datetime.now(timezone.utc)).astimezone(timezone.utc)
        start = _last_sunday(at.year, 3).replace(hour=1)
        end = _last_sunday(at.year, 10).replace(hour=1)
        if start <= at < end:
            hours = 3
    return timezone(timedelta(hours=hours))


def local_hour(at: datetime, country: str | None) -> int:
    return at.astimezone(country_tz(country, at)).hour

# При равенстве очков побеждает категория, которая стоит раньше.
CATEGORY_ORDER = ["coffee", "asian", "bar", "national", "restaurant"]
CATEGORY_RU = {
    "coffee": "кофейня / пекарня",
    "asian": "паназиатская кухня",
    "bar": "бар / кальянная",
    "national": "национальная кухня",
    "restaurant": "ресторан (разная кухня)",
    "clothes": "магазин одежды и вещей",
    "phones": "магазин смартфонов",
    "dental": "стоматология",
    "fitness": "фитнес-клуб / спортзал",
    "beauty": "салон красоты",
    "clinic": "медицинская клиника",
    "hotel": "гостиница / отель",
    "auto": "автосервис / мойка",
}

# Когда писать (местное время, час начала включительно, час конца не включительно).
WINDOWS = {
    "coffee": (17, 19),       # кофейня: вечером
    "asian": (9, 11),         # паназиатская кухня: утром
    "national": (12, 14),     # национальная кухня: в обед
    "bar": (9, 11),           # бар и кальянная: утром
    "restaurant": (12, 14),   # обычный ресторан: в обед
    "phones": (10, 12),       # магазин смартфонов: до обеда
    "clothes": (14, 17),      # магазин одежды: после обеда
    "dental": (10, 12),       # стоматология: утром, до основного потока пациентов
    "beauty": (12, 14),       # салон красоты: в обеденный перерыв
    "fitness": (15, 17),      # фитнес-клуб: днём, до вечернего наплыва
    "clinic": (10, 12),       # клиника: утром, как стоматология
    "hotel": (14, 16),        # гостиница: после выезда и уборки, до вечернего заезда
    "auto": (11, 13),         # автосервис: когда утренние машины уже приняты
}

_PATTERNS = {
    "coffee": [r"кофейн\w*", r"\bcoffee?\b", r"matcha|матча", r"americano|американо",r"\bкофе\b", r"espresso", r"капучино", r"\bлатте\b",
               r"qahvaxona", r"\bqahva\b", r"пекарн\w*", r"кондитерск\w*", r"bakery", r"выпечк\w*",
               r"круассан\w*", r"десерт\w*"],
    "asian": [r"суши", r"\bsushi\b", r"ролл\w*", r"\bwok\b", r"\bвок\b", r"рамен", r"ramen", r"лапш\w*",
              r"азиат\w*", r"корейск\w*", r"японск\w*", r"китайск\w*", r"тайск\w*", r"вьетнам\w*",
              r"кимчи", r"сашими", r"димсам", r"теппан\w*", r"teppanyaki", r"удон", r"\bpho\b"],
    "bar": [r"\bбар\b", r"\bbar\b", r"\bpub\b", r"\bпаб\b", r"лаунж\w*|лаундж\w*", r"lounge",
            r"кальян\w*", r"hookah", r"\bпиво\b|пивн\w*", r"коктейл\w*", r"cocktail", r"караоке"],
    "national": [r"чайхан\w*", r"choyxona", r"\bплов\w*", r"oshxona", r"\bош\b", r"национальн\w*",
                 r"milliy", r"узбекск\w*", r"шашлык\w*", r"kabob|kebab|кебаб\w*", r"лагман\w*",
                 r"самс\w*", r"манты", r"шурпа", r"нарын", r"тандыр\w*", r"\bказан\w*",
                 r"mastava|мастава", r"дымлям\w*|dimlama"],
}
_CATEGORY_RX = {k: [re.compile(p, re.I) for p in v] for k, v in _PATTERNS.items()}


def classify_category(texts: list[str]) -> str:
    """Категория заведения по названию, описанию и постам. Если ничего не подошло, это просто ресторан."""
    blob = "\n".join(t for t in texts if t)
    best, best_score = "restaurant", 0
    for cat in CATEGORY_ORDER:
        if cat == "restaurant":
            continue
        score = sum(min(len(rx.findall(blob)), 3) for rx in _CATEGORY_RX[cat])
        if score > best_score:
            best, best_score = cat, score
    return best


# ---------------------------------------------------------------- язык

_UZ_CYR = re.compile(r"[ЎўҚқҒғҲҳ]")
# казахские и киргизские буквы (в узбекской кириллице их нет): такой текст не русский
_KZ_KG = re.compile(r"[ӘәҢңӨөҰұҮүҺһІі]")
_UZ_APOS = re.compile(r"\b[oOgG][‘’ʻʼ'`´]")
_UZ_WORDS = {
    "va", "uchun", "bilan", "bizning", "bizda", "taom", "taomlar", "manzil", "buyurtma", "buyurtmalar",
    "yetkazib", "narxi", "mazali", "kelib", "vaqti", "soat", "gacha", "kuni", "yangi", "menyu",
    "xush", "kelibsiz", "bepul", "aksiya", "chegirma", "bron", "stol", "ochiq", "kunlik",
    "bor", "sotiladi", "orqali", "mahsulotlari", "viloyatlarga", "sifat", "jonatiladi", "xotira",
}
# Узбекский кириллицей часто пишут без ў, қ, ғ, ҳ: узнаём по частым словам.
_UZ_CYR_WORDS = {
    "ассалом", "ассалому", "алейкум", "алеком", "хурматли", "учун", "билан", "бор", "йук", "нархи", "сотилади",
    "буюртма", "заказга", "буса", "булса", "хамма", "хаммаси", "кулимизда", "саволлар", "харидорлар", "ва",
    "янги", "керак", "оламиз", "сотамиз", "манзил",
}


def post_language(text: str) -> str | None:
    """'uz', 'ru', 'other' (казахский, киргизский) или None, если текст слишком короткий или нейтральный (например, английский)."""
    letters = re.findall(r"[A-Za-zА-Яа-яЁёЎўҚқҒғҲҳ]", text or "")
    if len(letters) < 8:
        return None
    if len(_KZ_KG.findall(text)) >= 2:
        return "other"
    if len(_UZ_CYR.findall(text)) >= 2 or len(set(re.findall(r"[а-яё]+", text.lower())) & _UZ_CYR_WORDS) >= 2:
        return "uz"
    latin = sum(1 for ch in letters if ch.isascii())
    if latin / len(letters) >= 0.7:
        words = set(re.findall(r"[a-z]+", text.lower()))
        if len(words & _UZ_WORDS) >= 2 or _UZ_APOS.search(text):
            return "uz"
        return None
    return "ru"


def detect_language(texts: list[str]) -> str:
    """'uz', если канал целиком на узбекском; иначе 'ru'. Смешанные каналы приветствуем по-русски."""
    uz = ru = 0
    for t in texts:
        lang = post_language(t)
        if lang == "uz":
            uz += 1
        elif lang == "ru":
            ru += 1
    total = uz + ru
    if total == 0:
        return "ru"
    return "uz" if uz >= 2 and uz / total >= 0.8 else "ru"


# Ищем фрагмент даже внутри смешанного объявления. Один город или бренд не определяет язык.
_RU_HINT = re.compile(
    r"\b(?:доставк[аиуой]+|заказ(?:ать|ы|ов|а)?|бронировани[ея]|бронируйте|запис(?:ь|аться)|"
    r"скидк[аиу]|открыт[ыо]|открытие|бесплатно|здравствуйте|добро пожаловать|жд[её]м|"
    r"пишите|звоните|расписание|работаем|сегодня|завтра|новинки|наличии|подробнее|"
    r"записывайтесь|свободные|принимаем|приглашаем|стоимость|уточняйте|выбирайте|"
    r"пожалуйста|приходите|русский|по-русски|русском|поддержка|распродажа|цены)\b", re.I)


# Old binary hints were produced by a much looser rule. Only trust current
# evidence for a clipped post or OCR result whose text is unavailable.
RU_EVIDENCE_VERSION = 2
_RU_CONTEXT = re.compile(
    r"^(?:для|вас|вам|у|нас|нам|на|по|от|в|и|до|без|с|все|наш[иае]?|город[уеа]?|дому|"
    r"каждый|день|дня|меню|бронь|столов|столика|мест[ао]?|обед|прайс|блюда|сайт|"
    r"нов[ыоае]\w*|свеж\w*|часов|время|есть|да|можно|купить|продаж[аи]|ремонт|"
    r"гаранти[яией]+|замена|масла|запчасти|двигателя|товар\w*|услуг\w*|одежд\w*|"
    r"красоты|номер\w*|телефон\w*|квартир\w*|обучение|курс[ыа]?|язык\w*|"
    r"прода[её]м|любим\w*|врач\w*|клиент\w*|друзья|подарок|срок\w*|предложени\w*|"
    r"говорим|общаемся|отвечаем|рады|видеть|всем|добрый|вечер|подробности|личку)$")
_RU_FORM = re.compile(r"[а-яё]{3,}(?:ого|его|ыми|ими|иях|цию|аем|ите|йте|ется|ются|ать|ить|ская|ский|ые|ая|ую|ость|ения)$")
_RU_IGNORE = {"админ", "администратор", "контакт", "контакты", "тел", "телеграм",
              "ташкент", "узбекистан", "алматы", "самарканд", "кафе", "ресторан", "канал"}


def writes_russian(texts: list[str]) -> bool:
    """Require a Russian phrase, even in otherwise mixed-language posts."""
    for text in texts:
        clean = re.sub(r"(?:https?://|www\.|t\.me/)\S+|[@#]\w+", " ", (text or "").lower())
        # Never assemble evidence from separate titles, tags or unrelated posts.
        for line in re.split(r"[\n|/;!?•]+|[a-zўқғҳәңөұүһі]+", clean):
            words = re.findall(r"[а-яё]+", line)
            anchor = context = False
            seen = set()
            for w in words:
                if w in _UZ_CYR_WORDS:
                    anchor = context = False
                    seen.clear()
                    continue
                if w in _RU_IGNORE or w in seen:
                    continue
                seen.add(w)
                hint = bool(_RU_HINT.fullmatch(w))
                form = bool(_RU_FORM.fullmatch(w))
                known = bool(_RU_CONTEXT.fullmatch(w))
                if (anchor and (hint or form or known)) or (context and (hint or form)):
                    return True
                anchor |= hint or form
                context |= known
            if re.search(r"\b(?:бронь стол(?:ов|ика)|меню дня|добрый (?:день|вечер)|замена масла|"
                         r"ремонт (?:двигателя|телефонов)|в наличии|говорим по.русски|для заказа|"
                         r"каждый день|рады видеть|у нас есть|добро пожаловать)\b", line):
                return True
    return False


# ---------------------------------------------------------------- приветствия

# Порядок по кругу. Часть приветствий зависит от времени суток, «Здравствуйте» и «Приветствую» подходят всегда.
GREETING_ORDER = ["Здравствуйте", "Добрый день", "Приветствую", "Доброго дня", "Добрый вечер"]
GREETING_HOURS = {"Добрый день": (11, 17), "Доброго дня": (9, 17), "Добрый вечер": (17, 23)}
UZ_GREETINGS = ["Assalomu alaykum", "Salom"]


def greeting_valid(greeting: str, hour: int) -> bool:
    bounds = GREETING_HOURS.get(greeting)
    return True if bounds is None else bounds[0] <= hour < bounds[1]


def next_greeting(counter: int, hour: int) -> tuple[str, int]:
    """Следующее по кругу русское приветствие, подходящее к часу. Возвращает (текст, новый счётчик)."""
    n = len(GREETING_ORDER)
    for i in range(counter, counter + n):
        g = GREETING_ORDER[i % n]
        if greeting_valid(g, hour):
            return g, i + 1
    return GREETING_ORDER[0], counter + 1      # недостижимо: «Здравствуйте» подходит всегда


def next_uz_greeting(counter: int) -> tuple[str, int]:
    return UZ_GREETINGS[counter % len(UZ_GREETINGS)], counter + 1


# ---------------------------------------------------------------- расписание

def in_window(category: str, now: datetime) -> bool:
    start, end = WINDOWS.get(category, WINDOWS["restaurant"])
    return start <= now.hour < end


def next_window_start(category: str, now: datetime) -> datetime:
    """Ближайшее начало окна после now (если сейчас окно уже идёт, то завтрашнее)."""
    start, _ = WINDOWS.get(category, WINDOWS["restaurant"])
    today = now.replace(hour=start, minute=0, second=0, microsecond=0)
    return today if now < today else today + timedelta(days=1)


def window_label(category: str) -> str:
    start, end = WINDOWS.get(category, WINDOWS["restaurant"])
    return f"{start:02d}:00–{end:02d}:00"
