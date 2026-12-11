"""Правила приветствий: категория заведения, время отправки, язык, формулировка. Без сети."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

# Узбекистан: UTC+5 круглый год, перехода на летнее время нет.
TASHKENT = timezone(timedelta(hours=5))

# При равенстве очков побеждает категория, которая стоит раньше.
CATEGORY_ORDER = ["coffee", "asian", "bar", "national", "restaurant"]
CATEGORY_RU = {
    "coffee": "кофейня / пекарня",
    "asian": "паназиатская кухня",
    "bar": "бар / кальянная",
    "national": "национальная кухня",
    "restaurant": "ресторан (разная кухня)",
}

# Когда писать (местное время, час начала включительно, час конца не включительно).
WINDOWS = {
    "coffee": (9, 11),        # кофейня: утром
    "asian": (9, 11),         # паназиатская кухня: утром
    "national": (12, 14),     # национальная кухня: в обед
    "bar": (12, 14),          # бар и кальянная: тоже в обед
    "restaurant": (17, 19),   # обычный ресторан: вечером
}

_PATTERNS = {
    "coffee": [r"кофейн\w*", r"\bcoffee\b", r"\bкофе\b", r"espresso", r"капучино", r"\bлатте\b",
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
_UZ_APOS = re.compile(r"\b[oOgG][‘’ʻʼ'`´]")
_UZ_WORDS = {
    "va", "uchun", "bilan", "bizning", "bizda", "taom", "taomlar", "manzil", "buyurtma", "buyurtmalar",
    "yetkazib", "narxi", "mazali", "kelib", "vaqti", "soat", "gacha", "kuni", "yangi", "menyu",
    "xush", "kelibsiz", "bepul", "aksiya", "chegirma", "bron", "stol", "ochiq", "kunlik",
}


def post_language(text: str) -> str | None:
    """'uz', 'ru' или None, если текст слишком короткий или нейтральный (например, английский)."""
    letters = re.findall(r"[A-Za-zА-Яа-яЁёЎўҚқҒғҲҳ]", text or "")
    if len(letters) < 8:
        return None
    if len(_UZ_CYR.findall(text)) >= 2:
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
