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
ACCOUNT_PAUSE = 300         # перерыв между аккаунтами при поиске, секунд
# Сколько новых запросов делать за один ночной поиск на все аккаунты (~3 с на запрос). Остальное — завтра.
SEARCH_QUERIES_PER_RUN = 2400

# Страны по очереди: пока по Узбекистану остались невыполненные запросы, другие страны не ищем.
COUNTRY_ORDER = ["uz", "kz", "kg", "am", "ge", "md"]
COUNTRIES = {
    "uz": {"name": "Узбекистан", "flag": "🇺🇿"},
    "kz": {"name": "Казахстан", "flag": "🇰🇿"},
    "kg": {"name": "Кыргызстан", "flag": "🇰🇬"},
    "am": {"name": "Армения", "flag": "🇦🇲"},
    "ge": {"name": "Грузия", "flag": "🇬🇪"},
    "md": {"name": "Молдова", "flag": "🇲🇩"},
}
# с 18.12: клиники, гостиницы, автосервисы
DEFAULT_NICHES = ["food", "clothes", "phones", "dental", "fitness", "clinic", "hotel", "auto"]
# С 17.12 пользователь убрал салоны красоты и всё подобное: непродуктивная ниша. Не ищем и не пишем.
EXCLUDED_NICHES = ("beauty",)
# по названию и описанию: салоны, барбершопы, мастера ногтей и ресниц, косметика, массаж, спа, тату
BEAUTY = re.compile(
    r"салон\w* красот|студи\w* красот|beauty (salon|studio|bar|room)|go.?zallik|гўзаллик|маникюр|педикюр|manikyur|"
    r"ногт|(?<!\w)nails?|ресниц|(?<!\w)lash|бровист|(?<!\w)бров|brow(?!s)|шугаринг|депиляц|эпиляц|косметолог|"
    r"косметик|cosmet|парикмахер|барбер|barber|стрижк|визажист|макияж|makeup|make.?up|тату|tattoo|массаж|massage|"
    r"(?<!\w)spa(?!\w)|(?<!\w)спа(?!\w)|солярий|перманент",
    re.I)
SHOP_NICHES = ("clothes", "phones")
SERVICE_NICHES = ("dental", "fitness", "beauty", "clinic", "hotel", "auto")
# ниши со своей категорией: еду по названию не угадываем
OWN_CATEGORY = SHOP_NICHES + SERVICE_NICHES

# Названия каналов, которые заведомо не заведения (новости, вакансии и т. п.).
TITLE_BLACKLIST = re.compile(
    r"новост|yangilik|xabar|вакан|\bish\b|ish\s?bor|работа\b|jobs?\b|знакомств|"
    r"реклама\b|reklama|казино|\bbet\b|обмен\b|курс валют|хокимлик|hokimlik|"
    # «кафе» ловит «кафель»: плитка, мебель, барахолки и оптовики — не заведения
    r"кафел|kafel|плитк|мебел|mebel|барахолк|santex|сантех|\bоптом\b|optom|магазин|недвижим|nedvizh|"
    r"оборудовани|jihozlar",
    re.I,
)

# Для магазинов слово «магазин» в названии — как раз то, что нужно.
SHOP_BLACKLIST = re.compile(
    r"новост|yangilik|xabar|вакан|\bish\b|ish\s?bor|работа\b|jobs?\b|знакомств|"
    r"реклама\b|reklama|казино|\bbet\b|обмен\b|курс валют|хокимлик|hokimlik|барахолк",
    re.I,
)


# Темы, которые заведением не бывают: футбольные и спортивные фанатские каналы, юристы, «инсайды», походы.
# Их приносит поиск «похожих каналов»; в плане приветствий такие каналы отсекаются по названию и описанию.
NON_VENUE = re.compile(
    r"футбол|football|(?<!\w)фк(?!\w)|\bfc\b|лиг[аи] чемпион|champions league|premier league|премьер.?лиг|"
    r"(?<!\w)апл(?!\w)|барселон|barcelona|реал мадрид|real madrid|ливерпул|liverpool|манчестер|manchester|"
    r"атлетико|милан\b|ювентус|juventus|трансфер|сборная|"
    r"инсайд|insider|правов|юридич|адвокат|нотариус|hikers|хайкинг|походы|"
    r"каталонск|сепаратист|политик|геополитик|gvardiya|гвардия|"
    r"медицинский канал|учебные материалы|благотворительн|лейкоз|срочный сбор|"
    r"вакансии|аренда помещени|ищешь мастеров|сдать кабинет|продать салон",
    re.I,
)


# Название и описание, по которым видно: это не заведение своей ниши, а ремонт, оптовик, доска объявлений,
# сообщество или лаборатория. Проверяются только название и описание, посты не берём.
ANTI_VENUE = re.compile(
    r"ремонт|запчаст|оптом|объявлен|продавай|покупай|продать или приобрести|кофемашин|кофемолк|для бариста|"
    r"лаборатор|technic[ia]+n|зубной техник|одноразов|барахолк|комьюнити|community|сообществ|паблик|"
    r"клуб любителей|школа единоборств|единоборств|секция",
    re.I,
)
ANTI_TITLE = re.compile(r"сервис|service", re.I)
# для автосервисов ремонт и запчасти — их работа, а не повод отсеять
ANTI_VENUE_AUTO = re.compile(
    r"объявлен|продавай|покупай|продать или приобрести|барахолк|комьюнити|community|сообществ|паблик|"
    r"клуб любителей|авторынок|авто ?продаж|продажа авто|автосалон|такси|автошкол|оптом",
    re.I,
)
# фитнес-клуб или зал: одного слова «тренер» или «йога» мало, нужен сам клуб, зал или студия
FITNESS_CLUB = re.compile(
    r"фитнес|fitness|gym|спортзал|спорт.?зал|тренажёр|тренажер|кроссфит|crossfit|бассейн|пилатес|pilates|"
    r"(йог|yoga).{0,40}(студи|клуб|центр)|(студи|клуб|центр).{0,40}(йог|yoga)|"
    r"танц\w* студи|студи\w* танц", re.I)


def blacklisted(title: str, niche: str | None) -> bool:
    return bool((SHOP_BLACKLIST if niche in OWN_CATEGORY else TITLE_BLACKLIST).search(title or ""))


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
    # ---- Казахстан
    "almaty": {"country": "kz", "name": "Алматы", "queries": ["алматы", "almaty"],
               "patterns": [r"алмат\w*", r"алма.?ат\w*", r"almaty"]},
    "astana": {"country": "kz", "name": "Астана", "queries": ["астана", "astana"],
               "patterns": [r"астан[аеуы]\b", r"astana"]},
    "shymkent": {"country": "kz", "name": "Шымкент", "queries": ["шымкент", "shymkent"],
                 "patterns": [r"шымкент\w*", r"чимкент\w*", r"shymkent"]},
    "karaganda": {"country": "kz", "name": "Караганда", "queries": ["караганда", "karaganda"],
                  "patterns": [r"караганд\w*", r"qaraghandy", r"karaganda"]},
    "aktobe": {"country": "kz", "name": "Актобе", "queries": ["актобе", "aktobe"],
               "patterns": [r"актобе", r"ақтөбе", r"aktobe", r"aqtobe"]},
    "taraz": {"country": "kz", "name": "Тараз", "queries": ["тараз", "taraz"],
              "patterns": [r"тараз\w*", r"taraz"]},
    "pavlodar": {"country": "kz", "name": "Павлодар", "queries": ["павлодар", "pavlodar"],
                 "patterns": [r"павлодар\w*", r"pavlodar"]},
    "oskemen": {"country": "kz", "name": "Усть-Каменогорск", "queries": ["усть-каменогорск", "oskemen"],
                "patterns": [r"усть.?каменогорск\w*", r"[оө]скемен", r"oskemen", r"ust.?kamenogorsk"]},
    "atyrau": {"country": "kz", "name": "Атырау", "queries": ["атырау", "atyrau"],
               "patterns": [r"атырау", r"atyrau"]},
    "kostanay": {"country": "kz", "name": "Костанай", "queries": ["костанай", "kostanay"],
                 "patterns": [r"костана\w*", r"kostanay", r"qostanay"]},
    "kyzylorda": {"country": "kz", "name": "Кызылорда", "queries": ["кызылорда", "kyzylorda"],
                  "patterns": [r"кызылорд\w*", r"қызылорд\w*", r"kyzylorda", r"qyzylorda"]},
    "uralsk": {"country": "kz", "name": "Уральск", "queries": ["уральск", "uralsk"],
               "patterns": [r"уральск\w*", r"uralsk"]},
    "aktau": {"country": "kz", "name": "Актау", "queries": ["актау", "aktau"],
              "patterns": [r"актау", r"ақтау", r"aktau", r"aqtau"]},
    "turkestan": {"country": "kz", "name": "Туркестан", "queries": ["туркестан", "turkistan"],
                  "patterns": [r"туркестан\w*", r"turkistan\b", r"turkestan"]},
    # ---- Кыргызстан («Ош» в поиск не ставим: так в Узбекистане называют плов)
    "bishkek": {"country": "kg", "name": "Бишкек", "queries": ["бишкек", "bishkek"],
                "patterns": [r"бишкек\w*", r"bishkek"]},
    "osh": {"country": "kg", "name": "Ош", "queries": [],
            "patterns": [r"г\.\s?ош\b", r"город\w* ош\b", r"\bв оше\b", r"ошск\w*", r"osh city", r"osh,? kyrgyz"]},
    "karakol": {"country": "kg", "name": "Каракол", "queries": ["каракол", "karakol"],
                "patterns": [r"каракол\w*", r"karakol"]},
    "jalalabad": {"country": "kg", "name": "Джалал-Абад", "queries": ["джалал-абад", "jalal-abad"],
                  "patterns": [r"джалал.?абад\w*", r"жалал.?абад\w*", r"jalal.?abad"]},
    "tokmok": {"country": "kg", "name": "Токмок", "queries": ["токмок", "tokmok"],
               "patterns": [r"токмо[кг]\w*", r"tokmo[kg]"]},
    # ---- Армения
    "yerevan": {"country": "am", "name": "Ереван", "queries": ["ереван", "yerevan"],
                "patterns": [r"ереван\w*", r"yerevan", r"երևան"]},
    "gyumri": {"country": "am", "name": "Гюмри", "queries": ["гюмри", "gyumri"],
               "patterns": [r"гюмри", r"gyumri", r"գյումրի"]},
    "vanadzor": {"country": "am", "name": "Ванадзор", "queries": ["ванадзор", "vanadzor"],
                 "patterns": [r"ванадзор\w*", r"vanadzor"]},
    # ---- Грузия
    "tbilisi": {"country": "ge", "name": "Тбилиси", "queries": ["тбилиси", "tbilisi"],
                "patterns": [r"тбилис\w*", r"tbilisi", r"თბილის"]},
    "batumi": {"country": "ge", "name": "Батуми", "queries": ["батуми", "batumi"],
               "patterns": [r"батуми", r"batumi", r"ბათუმ"]},
    "kutaisi": {"country": "ge", "name": "Кутаиси", "queries": ["кутаиси", "kutaisi"],
                "patterns": [r"кутаис\w*", r"kutaisi", r"ქუთაის"]},
    "rustavi": {"country": "ge", "name": "Рустави", "queries": ["рустави", "rustavi"],
                "patterns": [r"рустави", r"rustavi"]},
    # ---- Молдова
    "chisinau": {"country": "md", "name": "Кишинёв", "queries": ["кишинев", "chisinau"],
                 "patterns": [r"кишин[её]в\w*", r"chi[sș]in[aă]u", r"kishinev"]},
    "balti": {"country": "md", "name": "Бельцы", "queries": ["бельцы", "balti"],
              "patterns": [r"бельц\w*", r"b[aă]l[tț]i\b"]},
    "tiraspol": {"country": "md", "name": "Тирасполь", "queries": ["тирасполь", "tiraspol"],
                 "patterns": [r"тираспол\w*", r"tiraspol"]},
    "bender": {"country": "md", "name": "Бендеры", "queries": ["бендеры"],
               "patterns": [r"бендер[ыа]\w*", r"tighina"]},
    "comrat": {"country": "md", "name": "Комрат", "queries": ["комрат", "comrat"],
               "patterns": [r"комрат\w*", r"comrat"]},
}
for _c in CITIES.values():
    _c.setdefault("country", "uz")

# Все города, Узбекистан первым: из них берутся лиды для списка и приветствий
DEFAULT_CITIES = [k for country in COUNTRY_ORDER for k, c in CITIES.items() if c["country"] == country]


def country_of(city: str | None) -> str:
    return CITIES.get(city or "", {}).get("country", "uz")

# Ниши. words — что искать, keywords — признаки «настоящего» бизнеса этой ниши в тексте.
NICHES = {
    "food": {
        "label": "Заведения питания",
        "words": [
            "кафе", "ресторан", "чайхана", "кофейня", "кондитерская", "пекарня", "пиццерия",
            "суши", "бургерная", "шашлык", "плов", "лагман", "самса", "бар", "лаунж",
            "столовая", "доставка еды", "торты", "kafe", "restoran", "choyxona", "oshxona",
            "qahvaxona", "milliy taomlar", "kabob",
            "кальянная", "кальян", "hookah", "qalyan", "hookah lounge", "кальян бар",
            # для более широкого поиска
            "фастфуд", "бистро", "донер", "шаурма", "гриль", "стейк хаус", "cafe", "restaurant",
            "coffee", "lounge bar", "shisha", "milliy oshxona",
            # как заведения сами пишут в названиях (в том числе «restoraunt» и «coffe»)
            "restoraunt", "resto-bar", "lounge", "bakery", "lavash", "fast-food", "bistro", "coffe",
            "matcha", "americano", "sushi", "wok",
            "somsa", "shashlik", "burger", "pizza", "doner", "pitseriya", "shirinliklar", "чайная", "мороженое", "bubble tea",
        ],
        "keywords": [
            "меню", "бронь", "бронир", "столик", "доставк", "заказ", "адрес", "режим работы",
            "работаем", "ресторан", "кафе", "чайхан", "кухн", "блюд", "шеф", "банкет", "плов",
            "завтрак", "обед", "ужин", "кофе", "десерт", "торт", "пицц", "суши", "шашлык",
            "лагман", "самса", "menyu", "buyurtma", "manzil", "ish vaqti", "restoran", "kafe",
            "oshxona", "yetkazib", "taom", "stol", "bron", "choyxona", "qahva",
            "кальян", "hookah", "qalyan", "лаунж", "lounge",
            "bakery", "bistro", "coffe", "lavash", "fast food", "fast-food", "matcha", "americano",
            "sushi", "wok",
            "somsa", "shashlik", "burger", "pizza", "doner", "pitseriya", "shirinliklar", "чайная", "мороженое", "bubble tea",
        ],
    },
    "clothes": {
        "label": "Онлайн-магазины одежды и вещей",
        "words": [
            "магазин одежды", "одежда", "женская одежда", "мужская одежда", "детская одежда",
            "обувь", "сумки", "бутик", "шоурум", "showroom", "интернет магазин", "online shop",
            "kiyim", "аксессуары",
        ],
        "keywords": [
            "размер", "в наличии", "под заказ", "доставк", "заказ", "цена", "одежд", "обув",
            "сумк", "плать", "костюм", "коллекц", "новинк", "kiyim", "narxi", "razmer",
        ],
    },
    "phones": {
        "label": "Магазины смартфонов",
        "words": [
            "смартфоны", "телефоны", "iphone", "айфон", "samsung", "бу телефоны", "бу айфон",
            "мобильные телефоны", "gadget", "гаджеты", "telefon", "telefonlar", "mobile shop",
        ],
        "keywords": [
            "iphone", "айфон", "samsung", "redmi", "xiaomi", "смартфон", "телефон", "гарант",
            "trade", "рассрочк", "б/у", "новый", "память", "аккумулятор", "telefon", "gb", "гб",
        ],
    },
    "dental": {
        "label": "Стоматологии",
        "words": [
            "стоматология", "стоматологическая клиника", "стоматолог", "зубной врач", "имплантация зубов",
            "виниры", "ортодонт", "брекеты", "отбеливание зубов", "детская стоматология", "dental",
            "dental clinic", "stomatologiya", "stomatolog", "tish shifokori", "tish davolash",
        ],
        "keywords": [
            "стоматолог", "зуб", "имплант", "виниры", "брекет", "ортодонт", "кариес", "пломб",
            "протезирован", "отбеливани", "запись на приём", "запись на прием", "врач", "консультаци",
            "dental", "tish", "stomatolog", "implant", "qabul",
        ],
    },
    "fitness": {
        "label": "Фитнес-клубы и спортзалы",
        "words": [
            "фитнес", "фитнес клуб", "спортзал", "тренажерный зал", "тренажёрный зал", "йога",
            "кроссфит", "бассейн", "пилатес", "персональный тренер", "танцы студия", "fitness",
            "gym", "fitness club", "sport zal", "trenajor zal", "yoga studio", "crossfit",
        ],
        "keywords": [
            "тренер", "тренировк", "абонемент", "зал", "фитнес", "групповые", "расписание", "йога",
            "кроссфит", "бассейн", "пробное занятие", "gym", "fitness", "trener", "abonement",
            "mashg'ulot", "yoga",
        ],
    },
    "hotel": {
        "label": "Отели и гостевые дома",
        "words": [
            "отель", "гостиница", "хостел", "гостевой дом", "гест хаус", "бутик отель", "апарт отель",
            "мини отель", "база отдыха", "санаторий", "hotel", "hostel", "guest house", "guesthouse",
            "mehmonxona", "boutique hotel",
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
            "go'zallik salon", "салон", "nail studio", "lash", "brow", "студия красоты",
            "наращивание ресниц", "окрашивание волос", "hair salon", "beauty salon", "barber",
        ],
        "keywords": [
            "запись", "мастер", "маникюр", "стрижк", "окрашивани", "ресниц", "брови", "массаж",
            "процедур", "услуги", "прайс", "адрес", "salon", "yozilish", "soch", "go'zallik",
            "beauty", "barber",
        ],
    },
    "clinic": {
        "label": "Медицинские клиники",
        # без стоматологий (своя ниша), лабораторий и косметологии (салоны красоты не ищем)
        "words": [
            "клиника", "частная клиника", "медицинский центр", "медцентр", "медицинская клиника",
            "детская клиника", "диагностический центр", "мрт", "klinika", "shifoxona", "tibbiyot markazi",
            "medical center", "clinic", "medcenter",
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
            "автосервис", "автомойка", "шиномонтаж", "детейлинг", "автомастерская", "кузовной ремонт",
            "автоэлектрик", "тонировка", "развал схождение", "замена масла",
            "avtoservis", "avtomoyka", "detailing", "car wash", "car service",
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
