"""Настройки поиска. Города, ниши и пороги «ликвидности» меняются здесь."""
from __future__ import annotations

import re

# --- что считать «живым» каналом ---
LIVE_MAX_AGE_DAYS = 30      # тир A: последний собственный пост не старше N дней
LIVE_MIN_POSTS_60D = 4      # тир A: минимум постов за 60 дней
WEAK_MAX_AGE_DAYS = 60      # тир B: пишут реже
WEAK_MIN_POSTS_60D = 2
MIN_VENUE_SCORE = 2         # сколько разных «заведенческих» слов должно встретиться
MESSAGES_PER_CHANNEL = 40   # сколько последних постов читать у канала

# --- осторожность с Telegram ---
SEARCH_DELAY = (1.8, 3.2)   # пауза между поисковыми запросами, секунд
ENRICH_DELAY = (0.8, 1.6)   # пауза между каналами
MAX_FLOOD_WAIT = 1800       # дольше этого Telegram просим не ждать: останавливаемся

DEFAULT_CITIES = ["tashkent", "samarkand", "bukhara", "namangan", "andijan", "fergana"]
DEFAULT_NICHES = ["food"]

# Названия каналов, которые заведомо не заведения (новости, вакансии и т. п.).
TITLE_BLACKLIST = re.compile(
    r"новост|yangilik|xabar|вакан|\bish\b|ish\s?bor|работа\b|jobs?\b|знакомств|"
    r"реклама\b|reklama|казино|\bbet\b|обмен\b|курс валют|хокимлик|hokimlik",
    re.I,
)

# Города. queries — что подставляется в поиск Telegram, patterns — как узнать город в тексте.
CITIES = {
    "tashkent": {
        "name": "Ташкент",
        "queries": ["ташкент", "tashkent", "toshkent"],
        "patterns": [
            r"ташкент\w*", r"tashkent", r"toshkent", r"тошкент", r"чиланзар", r"chilonzor",
            r"юнусабад", r"yunusobod", r"мирабад", r"mirobod", r"сергели", r"sergeli",
            r"яккасарай", r"yakkasaroy", r"шайхантахур", r"shayxontohur", r"алмазар",
            r"olmazor", r"учтепа", r"uchtepa", r"яшнабад", r"yashnobod", r"бектемир",
            r"bektemir", r"мирзо.улу",
        ],
    },
    "samarkand": {
        "name": "Самарканд",
        "queries": ["самарканд", "samarkand", "samarqand"],
        "patterns": [r"самарканд\w*", r"samarkand", r"samarqand", r"самарқанд"],
    },
    "bukhara": {
        "name": "Бухара",
        "queries": ["бухара", "bukhara", "buxoro"],
        "patterns": [r"бухар[аеуы]\b", r"бухоро", r"bukhara", r"buxoro", r"bukhoro"],
    },
    "namangan": {
        "name": "Наманган",
        "queries": ["наманган", "namangan"],
        "patterns": [r"наманган\w*", r"namangan"],
    },
    "andijan": {
        "name": "Андижан",
        "queries": ["андижан", "andijan", "andijon"],
        "patterns": [r"андижан\w*", r"андижон", r"andijan", r"andijon"],
    },
    "fergana": {
        "name": "Фергана",
        "queries": ["фергана", "fergana", "fargona"],
        "patterns": [r"ферган\w*", r"farg.?ona", r"fergana", r"фарғона"],
    },
    "kokand": {
        "name": "Коканд",
        "queries": ["коканд", "kokand", "qoqon"],
        "patterns": [r"коканд\w*", r"qo.?qon", r"kokand"],
    },
    "nukus": {
        "name": "Нукус",
        "queries": ["нукус", "nukus"],
        "patterns": [r"нукус\w*", r"nukus"],
    },
    "urgench": {
        "name": "Ургенч / Хива",
        "queries": ["ургенч", "urgench", "хива", "khiva"],
        "patterns": [r"ургенч\w*", r"urgench", r"urganch", r"хив[аеуы]\b", r"xiva", r"khiva"],
    },
    "karshi": {
        "name": "Карши",
        "queries": ["карши", "qarshi"],
        "patterns": [r"карши\b", r"qarshi", r"karshi"],
    },
    "navoi": {
        "name": "Навои",
        "queries": ["навои", "navoiy"],
        "patterns": [r"навои\b", r"навоий", r"navoiy", r"navoi"],
    },
    "termez": {
        "name": "Термез",
        "queries": ["термез", "termiz"],
        "patterns": [r"термез\w*", r"termiz", r"termez"],
    },
    "jizzakh": {
        "name": "Джизак",
        "queries": ["джизак", "jizzax"],
        "patterns": [r"джизак\w*", r"jizzax", r"jizzakh", r"жиззах"],
    },
    "gulistan": {
        "name": "Гулистан",
        "queries": ["гулистан", "guliston"],
        "patterns": [r"гулистан\w*", r"guliston", r"gulistan"],
    },
}

# Ниши. words — что искать, keywords — признаки «настоящего» бизнеса этой ниши в тексте.
NICHES = {
    "food": {
        "label": "Заведения питания",
        "words": [
            "кафе", "ресторан", "чайхана", "кофейня", "кондитерская", "пекарня", "пиццерия",
            "суши", "бургерная", "шашлык", "плов", "лагман", "самса", "бар", "лаунж",
            "столовая", "доставка еды", "торты", "kafe", "restoran", "choyxona", "oshxona",
            "qahvaxona", "milliy taomlar", "kabob",
        ],
        "keywords": [
            "меню", "бронь", "бронир", "столик", "доставк", "заказ", "адрес", "режим работы",
            "работаем", "ресторан", "кафе", "чайхан", "кухн", "блюд", "шеф", "банкет", "плов",
            "завтрак", "обед", "ужин", "кофе", "десерт", "торт", "пицц", "суши", "шашлык",
            "лагман", "самса", "menyu", "buyurtma", "manzil", "ish vaqti", "restoran", "kafe",
            "oshxona", "yetkazib", "taom", "stol", "bron", "choyxona", "qahva",
        ],
    },
    "hotel": {
        "label": "Отели и гостевые дома",
        "words": [
            "отель", "гостиница", "хостел", "гостевой дом", "гест хаус", "бутик отель",
            "апартаменты", "hotel", "hostel", "guest house", "mehmonxona", "boutique hotel",
        ],
        "keywords": [
            "номер", "бронирован", "заезд", "check-in", "check in", "проживани", "ночь",
            "отель", "hostel", "guest", "mehmonxona", "xona", "rooms", "room", "трансфер",
            "экскурс", "завтрак", "reception", "ресепшн",
        ],
    },
    "beauty": {
        "label": "Салоны красоты",
        "words": [
            "салон красоты", "барбершоп", "маникюр", "ногти", "косметолог", "парикмахерская",
            "ресницы", "брови", "массаж", "spa", "beauty", "barbershop", "manikyur",
            "go'zallik salon",
        ],
        "keywords": [
            "запись", "мастер", "маникюр", "стрижк", "окрашивани", "ресниц", "брови", "массаж",
            "процедур", "услуги", "прайс", "адрес", "salon", "yozilish", "soch", "go'zallik",
            "beauty", "barber",
        ],
    },
    "clinic": {
        "label": "Клиники и стоматологии",
        "words": [
            "клиника", "стоматология", "медцентр", "лаборатория", "косметология",
            "klinika", "stomatologiya", "shifoxona", "medcenter",
        ],
        "keywords": [
            "запись на прием", "запись на приём", "прием", "приём", "врач", "лечение",
            "диагностик", "анализ", "услуги", "клиника", "стоматолог", "qabul", "shifokor",
            "davolash", "tahlil",
        ],
    },
    "auto": {
        "label": "Автосервисы и мойки",
        "words": [
            "автосервис", "автомойка", "шиномонтаж", "детейлинг", "автозапчасти",
            "avtoservis", "avtomoyka", "detailing",
        ],
        "keywords": [
            "ремонт", "запись", "диагностик", "замена", "масл", "шины", "мойка", "детейлинг",
            "запчаст", "avto", "ta'mirlash", "servis", "сервис",
        ],
    },
    "edu": {
        "label": "Учебные центры",
        "words": [
            "учебный центр", "курсы", "репетитор", "языковые курсы", "ielts", "o'quv markaz",
            "kurslar", "academy", "детский сад",
        ],
        "keywords": [
            "набор", "курс", "занятия", "преподавател", "группа", "урок", "запись",
            "расписание", "dars", "o'qituvchi", "ielts", "академи", "kurs",
        ],
    },
}
