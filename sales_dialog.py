"""Conversation decisions for Telegram Business. Only curated links leave the server."""
import re
import sales_intent as intent
from dataclasses import dataclass

# Specific niches, not the broader search categories. A lounge can also be a bakery.
PATTERNS = {
    "hookah": r"каль?ян\w*|hookah\w*|shisha|chilim\w*|qalyan\w*|кальянная",
    "bakery": r"пекарн\w*|кондитер\w*|bakery|qandolat\w*",
    "coffee": r"кофейн\w*|coffee\s*shop|qahvaxona\w*",
    "restaurant": r"ресторан\w*|кафе|restaurant|restoran\w*|kafe",
    "clothes": r"одежд\w*|стритвир\w*|streetwear|clothing|kiyim\w*",
    "phones": r"(?:магазин\w*|прода[еёю]\w*|продаж\w*|торгу\w*)\s+(?:б/у\s+)?(?:телефон\w*|смартфон\w*|айфон\w*|iphone\w*)|telefon\s+do.kon\w*|(?:sell(?:ing)?|sales? of|we sell)\s+(?:(?:new|used|mobile|cell|smart|refurbished)\s+)*(?:phones?|smartphones?|iphones?)|(?:phone|mobile) (?:shop|store)|telefon\w* sot\w*|телефон\w* сот\w*",
    "realty": r"недвижимост\w*|риелтор\w*|риэлтор\w*|real\s+estate|ko.chmas\s+mulk",
    "dental": r"стоматолог\w*|зубн\w+\s+клиник\w*|dentist\w*|dental|stomatolog\w*",
    "clinic": r"клиник\w*|медцентр\w*|медицинск\w+\s+центр\w*|clinic|klinika\w*",
    "fitness": r"фитнес\w*|тренаж[её]рн\w+\s+зал\w*|спортзал\w*|fitness|gym|fitnes\w*",
    "hotel": r"отел[ьяеюи]\w*|гостиниц\w*|hotel|mehmonxona\w*",
    "beauty": r"салон\w*\s+красоты|парикмахерск\w*|hair\s+salon|go.zallik\s+salon\w*",
    "wash": r"автомой\w*|мойк\w*\s+машин|car\s+wash|avtomoyka\w*",
    "auto": r"автосервис\w*|автомастерск\w*|авторемонт\w*|ремонт\w*\s+автомобил\w*|avtoservis\w*",
    "language": r"языков\w+\s+школ\w*|(?:курсы|школа)\s+(?:английского|языков)|language\s+school|ingliz\s+tili",
}

# External examples are reviewed video sets. Never put their URLs in the chat.
VIDEO_NICHES = frozenset(PATTERNS)
WORK = {
    "clothes": ("URBAN", 36, "сайт", "каталог одежды с размерами и корзиной"),
    "phones": ("TELEFON.UZB", 42, "сайт", "каталог подержанных смартфонов с характеристиками"),
    "realty": ("RENTUZ", 38, "сайт", "карточки объектов и связь с продавцом"),
    "bakery": ("Root’s Bakery", 45, "бот", "Telegram Mini App для заказа десертов"),
}


@dataclass(frozen=True)
class Example:
    name: str
    url: str
    cue: str
    own: bool


def example(niche, product, overrides, own_only=False):
    if product == "site" and niche in VIDEO_NICHES and not own_only:
        return Example("Видеообзоры", "", "", False)
    # Custom portfolio posts must be explicitly mapped to the exact sector and format.
    override = overrides.get(niche + "_" + product)
    if not override and niche in WORK and product == ("bot" if niche == "bakery" else "site"):
        override = overrides.get(niche)
    if niche and override and re.fullmatch(r"https://t\.me/AvenueDigital/[1-9]\d*", override, re.I):
        known = {str(v[1]):k for k,v in WORK.items()}
        post = override.rsplit("/",1)[1]
        if post not in known:
            return Example("Avenue Digital", override, "пример без дополнительных сведений", True)
    if niche in WORK:
        title, post, kind, hint = WORK[niche]
        if (kind == "бот") == (product == "bot"):
            return Example(title, f"https://t.me/AvenueDigital/{post}", hint, True)
    return None


def sector(text):
    found = {k for k,rx in PATTERNS.items() if re.search(r"\b(?:" + rx + r")\b", text, re.I)}
    if "dental" in found:
        found.discard("clinic")
    if found & {"bakery","coffee","hookah"}:
        found.discard("restaurant")
    if found and re.search(r"\b(?:не|not)\s+(?:у\s+нас\s+)?(?:\w+\s+)?(?:" + "|".join(PATTERNS.values()) + r")\b", text, re.I):
        return "unclear"
    return next(iter(found)) if len(found)==1 else ("unclear" if found else "")


def request(text):
    return bool(re.search(r"[?？]|\b(?:сколько|поч[её]м|когда|почему|како[йея]|какие|как|можно|можете|подскажите|расскажите|интересует|хочу узнать|цена|стоимость|сроки|нарх|qancha|necha|qanday|narxi|how much|can you)\b", text, re.I))


def wants_demo(text):
    if re.search(r"(?:у меня|у нас|пришлю|свой|наш|вот) (?:есть )?(?:пример|вариант|макет|референс)|хочу свой вариант",text,re.I):
        return False
    if re.search(r"\b(?:без примеров|не (?:хочу|нужны?) пример\w*|реквизиты)\b", text, re.I):
        return False
    return bool(re.search(
        r"^\s*пример(?:\s+для|\s+сайта|\s+работ|\s*[.!?]*$)|\b(?:портфолио|кейсы|примеры|видеообзор\w*|хочу пример|референсы|namuna\w*|ko.rsat\w*|portfolio|show me|examples?)\b"
        r"|\b(?:покаж\w*|скинь\w*|пришл\w*|отправьте|дайте|увидеть|посмотреть)\b"
        r".{0,45}\b(?:пример|работ\w*|кейс|референс|сайт\w*|демо|вариант\w*|видео|ролик\w*)\b"
        r"|\b(?:можно|есть|хочу)\s+(?:у вас )?(?:посмотреть )?(?:пример|демо|портфолио|видео)\b"
        r"|^\s*(?:да[ ,]+)?(?:покажите|покажи|скиньте|пришлите|высылайте|отправьте)[.! ]*$", text, re.I))


def refusal(text):
    return intent.decline(text)


def turn(msgs, previous, name):
    batch = []
    for m in reversed(msgs):
        if m["role"] != "user":
            break
        batch.append(m["content"])
    text = "\n".join(reversed(batch))
    niche = sector(text) or previous.get("niche") or sector(name or "")
    if not niche:
        for m in reversed(msgs[:-len(batch)]):
            if m["role"] == "user" and (niche := sector(m["content"])):
                break
    bot = re.search(r"\b(?:бот[ауыое]?|mini\s*app|мини[\s-]?апп\w*|bot\w*)\b", text, re.I)
    web = re.search(r"\b(?:сайт\w*|лендинг\w*|веб\w*|sayt\w*|website)\b",text,re.I)
    product = "both" if bot and web else "bot" if bot else "site" if web else previous.get("product","site")
    if intent.existing_bot(text) and not re.search(r"доработ|улучшить бот|переделать бот|upgrade",text,re.I):
        product = "site"
    stage = previous.get("stage")
    agree = re.match(r"^\s*(да\b|конечно|пожалуйста|интересно|давайте|хочу|высылайте|ок\b|хорошо|ha\b|mayli|yes\b)",text,re.I)
    demo = wants_demo(text) or (stage == "offer" and bool(agree)) or (stage == "niche" and bool(niche))
    already = previous.get("shown")
    if refusal(text):
        action = "stop"
    elif intent.seller(text) and not intent.purchase(text) and not wants_demo(text):
        action = "quiet" if previous.get("merchant") else "merchant"
    elif intent.overview(text) and not wants_demo(text):
        action = "reply"
    elif stage == "niche" and not niche and not request(text):
        action = "alternative"
    elif demo and already:
        action = "reply"
    elif demo:
        action = "show" if niche and niche!="unclear" and product!="both" else "clarify"
    elif re.fullmatch(r"\s*(?:спасибо|понял[а]?|ок|ясно|понятно|thanks?|ok(?:ay)?|rahmat|raxmat|рахмат|👍)[.! ]*",text,re.I):
        action = "quiet"
    elif intent.specific(text, previous) and not request(text):
        action = "handoff"
    else:
        action = "reply"
    return action, niche, product, text


def instructions(action, niche, product, item, previous):
    note = f"\nКонтекст программы. Код сферы {niche or 'не определена'}. "
    if previous.get("shown"):
        note += "Пример уже отправляли. Не предлагай ещё один. "
    if action == "merchant":
        note += ("Вас приняли за покупателя. Тактично поясни, что пишешь по поводу разработки сайта. "
                 "Ничего не покупай. Предложи конкретную пользу для их бизнеса и задай один вопрос. ")
    if previous.get("last_question"):
        note += f"Последний вопрос студии до ответа клиента — {previous['last_question']}. Не повторяй его. "
    if action == "alternative":
        return note + ("Проверенного примера под запрос нет. Не давай ссылок и не предлагай показ. "
                       "Скажи, что нет подходящего проекта для показа. Предложи адаптировать под них "
                       "понравившиеся функции сайта конкурента или создать дизайн с нуля. "
                       "Если нужен бот, говори только про бота. Спроси, что им ближе. [DETAIL]")
    if action == "clarify":
        return note + ("Уточни, нужен пример бота или сайта?" if product=="both" else
                       "Если сфера неясна, задай один вопрос о ней. Если сфера уже известна, а в подборке нет подходящего примера, предложи адаптировать функции сайта конкурента или свой дизайн с нуля, спроси, какой подход им ближе, добавь [NO_MATCH]. Без ссылок.")
    if item and not item.own:
        return note + ("Отправляются три видеообзора чужих сайтов по сфере клиента. "
                       "Подпись о том, что это сторонние примеры, система добавит сама. "
                       "Не выдумывай содержание видео. Коротко предложи сделать дизайн с нуля "
                       "или адаптировать идею под бизнес клиента, в том числе с сайта конкурента. "
                       "Закончи одним вопросом о выборе направления. Не упоминай стоимость. [DETAIL]")
    if item:
        origin = "работа Avenue Digital"
        note += (f"Пример согласован. Система САМА поставит перед ответом название и ссылку ({origin}, {item.name}). "
                 f"Проверенная деталь — {item.cue}. Не пиши ссылку или название повторно. "
                 "Свяжи один приём на примере с задачей человека, своими словами. ")
        note += "В конце один конкретный вопрос о предпочтении клиента. Без [OFFER]."
    return note


def valid(text, item=None, niche=""):
    if not text or len(text)>850 or re.search(r"[\[\]<>]|(?:https?|tg):|www\.|@\w+|\b[\w-]+\.[a-zа-я]{2,}\b",text,re.I):
        return False
    if re.search(r"ташкент|toshkent|tashkent|для заведений|из персонала|повторим любой|один в один|гарантиру\w* продаж|спросом|продаваемост|хорошо прода[еюё]|увелич\w* продаж|высок\w+ конверси|рост продаж|отлично прода|продажи выросли|гаранти\w+ результат",text,re.I):
        return False
    mentioned = sector(text)
    if mentioned and mentioned != niche and mentioned != "unclear":
        return False
    if not item and re.search(r"вот (?:наш|пример|ссылк)|смотрите по ссылке|вот как мы сделали",text,re.I):
        return False
    if item and not item.own and re.search(r"наш[аиему]?\s+(?:работ|проект|кейс|сайт|пример|дизайн)|мы (?:разработали|делали|сделали|создали)|bizning (?:ish|loyiha)|our (?:site|work|project)",text,re.I):
        return False
    return True
