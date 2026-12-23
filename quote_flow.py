"""Business conversations: separate the design decision from an actual quote."""
import re
import pricing

PRICE = re.compile(r"\bцен[ауыеой]|прайс|стоимос|скольк[оа](?!\s+(?:дней|времени|часов|недель|вы|вам))|поч[её]м|\bстоит\b|расцен|бюджет|во что обойд|по деньгам|narx|nech pul|qancha|price|how much|cost\b",re.I)
BASE = re.compile(r"шаблон\w*|типово\w+|стандартн\w*|готов\w+ (?:дизайн|решени|вариант)|без (?:своего |авторского |уникального )?дизайна|без индивидуальн|не (?:важен|нужен) (?:авторский )?дизайн|(?:авторский )?дизайн (?:мне |нам )?не (?:важен|нужен)|template|shablon|tayyor dizayn",re.I)
CUSTOM = re.compile(r"не (?:хочу |нужен |надо )?шаблон|без шаблон|индивидуальн|авторск|с нуля|придумай|придумаете|сами (?:сдела|разработ|придум)|на ваш(?:е|у)? (?:вкус|усмотрение)|доверя\w* вам|вам доверя|свой дизайн|сво[йюеё] (?:вариант|пример|макет)|собственн\w+ дизайн|референс|как (?:у конкурента|на сайте|в примере|вот здесь)|по пример|по образц|похож\w* на|сделайте (?:так|сами)|вот (?:сайт|пример|вариант)|вариант ?[123]|custom design|o.zingiz|individual dizayn",re.I)
AMOUNT = re.compile(r"[$€₽₸₾֏]|\d[\d ,.]*\s*(?:руб|сом|сум|so.m|usd|долл|тыс|евро|тенге|млн)|\d{2,}|доллар|тысяч|сотен|\b(?:сто|двести|триста|четыреста|пятьсот|шестьсот|семьсот|восемьсот|девятьсот)\b",re.I)
SERVICES = (
    ("shop", r"интернет[ -]?магазин|онлайн[ -]?магазин|^\s*магазин[.! ]*$|корзин|online store|onlayn do.kon"),
    ("catalog", r"(?:сайт[ -]?)?каталог|katalog|catalog"),
    ("landing", r"лендинг|одностранич|одн[ау] страниц|1 страниц|bir sahifa|landing"),
    ("site3d", r"3[dд]"),
)

def service(text, state):
    keys = [key for key,pattern in SERVICES if re.search(pattern,text,re.I)]
    if len(keys)>1:
        return ""
    return keys[0] if keys else state.get("service","")


def decision(text, previous, product, has_file=False):
    if product == "bot" and not previous.get("design") and not has_file:
        return ""
    choosing = previous.get("design") == "choose"
    if choosing and re.fullmatch(r"\s*(?:первый|1|готов(?:ый|ую|ое)|на готовой основе|обычный|стандарт|неважно|не важно|тайёр|tayyor)\s*(?:вариант|основу)?[.! ]*",text,re.I):
        return "base"
    if choosing and re.fullmatch(r"\s*(?:второй|третий|2|3|сами|на ваш выбор|придумайте сами|как у них)[.! ]*",text,re.I):
        return "custom"
    if re.search(r"не (?:хочу |нужен |надо )?шаблон|шаблон (?:не |мне не )|без шаблон",text,re.I):
        return "custom"
    if has_file or (re.search(r"https?://|www\.",text,re.I) and re.search("пример|дизайн|сайт|такой|так же|хочу|стоимость|цен",text,re.I)):
        return "custom"
    if re.search(r"дизайн (?:мне |нам )?не ?(?:нужен|важен|принципиален)|без авторского|без индивидуального", text, re.I):
        return "base"
    if BASE.search(text) and re.search(r"\b(?:или|либо|что такое|что значит|чем отличается|в ч[её]м разница)\b",text,re.I):
        return "choose"
    if re.search(r"(?:у меня|у нас|свой|собственный|наш|есть свой|вот) (?:есть )?(?:вариант|пример|макет|референс)|хочу свой вариант|пришлю пример|сделайте сами|придумайте сами|предложите свой дизайн",text,re.I):
        return "custom"
    if re.search(r"с нуля|доверяю вам|придумайте|по референсу|по моему макету",text,re.I):
        return "custom"
    if BASE.search(text):
        return "base"
    if previous.get("design") and re.search(r"сво[йёе]|собственн|есть пример|готовый пример|по моему|по нашему|(вы|придумайте) сами|вам виднее|доверя|на ваше|ссылк|из интернета|по сайту|пришл[юе]|на ваш выбор|конкурент", text,re.I):
        return "custom"
    if (CUSTOM.search(text) and (previous.get("design") or previous.get("shown") or re.search(r"сайт|дизайн|референс|лендинг|макет|по образц|придумайте|доверяю вам|на ваш вкус|как у конкурента|website",text,re.I))) or (previous.get("shown") and re.search(r"^\s*№?[123][.! ]*$|\b(?:первый|второй|третий|первого|второго|третьего)\b",text,re.I)):
        return "custom"
    if previous.get("design") == "base" and (PRICE.search(text) or service(text, previous)):
        return "base"
    if PRICE.search(text):
        return "choose"
    return ""


def language(text, saved):
    if re.search(r"\b(?:qancha|narx\w*|salom|shablon\w*|dizayn\w*|nech|sayt\w*)\b",text,re.I):
        return "uz"
    if re.search(r"\b(?:how much|price|template|custom design|cost|website)\b",text,re.I):
        return "en"
    return "ru" if re.search("[а-яё]",text,re.I) else saved if saved in ("en","uz") else "ru"


def message(choice, kind, lang, currency_lang=None, latest=""):
    if choice == "custom":
        if lang == "ru" and re.search(r"вот (?:ссылк|пример|сайт)|https?://|\[REFERENCE_FILE\]|понравился|как на фото",latest,re.I):
            return "Спасибо за ориентир. Посмотрим, как адаптировать это под вашу задачу, и чуть позже вернёмся с расчётом."
        if lang == "ru" and re.search(r"довер|придум|на ваш|с нуля", latest, re.I):
            return "Тогда возьмём разработку дизайна на себя. Оценим объём работы и чуть позже напишем вам стоимость."
        if lang == "ru" and re.search(r"пришлю|у меня есть|у нас есть|свой пример|есть пример|свой вариант|из интернета", latest, re.I):
            return "Пришлите ссылку или скриншот, когда будет удобно. Посмотрим детали и чуть позже вернёмся к вам с расчётом."
        return {"ru":"Понял, здесь лучше оценить дизайн и объём работы вместе. Чуть позже всё посчитаем и вернёмся к вам со стоимостью.",
                "uz":"Tushunarli. Dizayn va ish hajmini ko‘rib chiqib, birozdan so‘ng narxini hisoblab sizga yozamiz.",
                "en":"Thanks, that helps. We’ll review the design and scope and get back to you with an estimate a little later."}[lang]
    if choice == "choose":
        if lang == "ru" and kind:
            title = {"landing":"лендинга","catalog":"каталога","shop":"магазина","site3d":"сайта"}[kind]
            return f"У {title} стоимость во многом зависит от дизайна. На готовой основе работаем по базовому прайсу. Вам ближе такой вариант, свой пример или разработка с нуля?"
        return {"ru":"Стоимость во многом зависит от дизайна. Для готового шаблона действует базовый прайс, а индивидуальный дизайн оцениваем отдельно. Вам ближе готовая основа, пример из интернета или дизайн с нуля?",
                "uz":"Narx ko‘p jihatdan dizaynga bog‘liq. Sizga tayyor shablon, yoqqan saytingizga o‘xshash yechim yoki noldan yaratilgan dizayn ma’qulmi?",
                "en":"The cost depends largely on the design. Would you prefer a template, a design inspired by a site you like, or something created from scratch?"}[lang]
    if kind not in dict(SERVICES):
        return {"ru":"Для готового дизайна ориентируемся на базовый прайс. Вам нужна одна страница, каталог или магазин с корзиной?",
                "uz":"Tayyor dizayn uchun asosiy tariflarimiz amal qiladi. Bir sahifali sayt, katalog yoki savatli do‘kon kerakmi?",
                "en":"Our standard rates apply to a template. Do you need a landing page, a catalogue or a shop with a cart?"}[lang]
    amount = pricing.service(kind, currency_lang or ("uz" if lang=="uz" else "ru"))["once"]
    name = {"landing":"Лендинг","catalog":"Веб-каталог","shop":"Интернет-магазин","site3d":"Сайт с 3D-расчётом"}[kind]
    return {"ru":f"{name} на готовой основе — {amount}. Что для вас самое важное в его работе?",
            "uz":f"Tayyor dizayndagi shu sayt uchun narx {amount}. Sizga eng muhim funksiya qaysi?",
            "en":f"The standard version starts at {amount.removeprefix('от ')}. Which feature matters most to you?"}[lang]
