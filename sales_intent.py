"""Evidence for decisions in Business chats. Never treat a model tag alone as a lead."""
import re

_UZ = str.maketrans({"ў":"o", "қ":"q", "ғ":"g", "ҳ":"h", "й":"y", "я":"ya",
                     "ю":"yu", "ш":"sh", "ч":"ch", "х":"x", "ж":"j", "ц":"s",
                     **dict(zip("абвгдезиклмнопрстуфэ", "abvgdeziklmnoprstufe"))})


def words(text):
    text = re.sub(r"https?://\S+|@\w+", " ", text.lower())
    text = re.sub("[‘’ʻʼʼ'´\x60ьъ]", "", text).translate(_UZ)
    return re.findall("[a-z]+", re.sub(r"([a-z])\1{2,}",r"\1",text))


def near(word, targets):
    """One substitution, omission, extra character or swapped neighbours."""
    for ref in targets:
        if word == ref:
            return True
        if len(ref) < 4 or abs(len(word)-len(ref)) > 1:
            continue
        a,b = sorted((word,ref), key=len)
        if len(a) < len(b):
            if any(a == b[:i]+b[i+1:] for i in range(len(b))):
                return True
        else:
            diff = [i for i in range(len(a)) if a[i] != b[i]]
            if len(diff) == 1:
                return True
            if len(diff) == 2:
                i,j = diff
                if j == i+1 and a[i]==b[j] and a[j]==b[i]:
                    return True
    return False


def decline(text):
    lower = re.sub(r"\s+"," ",text.casefold())
    cleaned = re.sub(r"не (?:надо|нужен|нужн[оаы]?|хочу) (?:авторск|индивидуальн|шаблон|пример|видео|бота?,? (?:а )?(?:нужен )?сайт)\w*", "", lower)
    if re.search(r"\b(?:не (?:интерес\w*|надо|нужн[оаы]?|нужен|пишите|беспокойте|актуально|присылайте|отправляйте)|"
                 r"неинтересно|отказываюсь|нет[ ,]+спасибо|не актуал\w*|отстан\w*|отпишите меня|отпишите нас|не беспокоить|"
                 r"not interested|no thanks|no thank you|do not (?:contact|message|need)|don.t (?:need|contact|message)|stop (?:messaging|texting)|"
                 r"leave me alone|go away|fuck (?:off|you|u)|fuckin[g]? (?:off|idiot)|f[ *]+ck (?:off|you)|"
                 r"piss off|shut up|asshole|bitch|иди(?:те)? (?:на|в) ?(?:хуй|жопу)|нахуй|пош[её]л|заеб\w*|"
                 r"сук[аи]|мудак|долбо[её]б\w*|yozmang|yozma|bezovta qilmang|bor yo.qol|siktir|dalbayob)\b",cleaned):
        return True
    if re.fullmatch(r"[\W_]*(?:нет|no|nope|отказ|идиот|fuck|f\W*u\W*c\W*k(?:\W*(?:off|you|u))?|бля\w*|stop)[\W_]*",cleaned):
        return True
    tokens = words(text)
    if not tokens:
        return False
    # Short negative answers only. "Yo'q, sayt kerak" asks for a site.
    if tokens[0] in {"yoq","yok","yuq","yuk","yo","yoqku"} and all(
            w in {"raxmat","rahmat","rakhmat","aka","oka","bizga","menga","manga","sizga","yoq","yok","yo","yuk"}
            for w in tokens[1:]):
        return True
    if "shablon" in tokens and any(w in tokens for w in ("individual","maxsus","dizayn")):
        return False
    for i,w in enumerate(tokens):
        if len(w) > 20:
            continue
        if near(w, ("kerakmas","keremas","kermas","kereymas","kerakmasdi","qiziqmayman","qiziqmaymiz","qiziqmadim","xohlamayman","hohlamayman","yozmang","yozmen","yozma","yoqol","bezovtaqilmang")):
            return True
        if near(w, ("kerak","kere","ker","xojat","hojat","zarur","qiziq","qiziqarli","lozim","shart","bezovta")):
            if any(near(t, ("emas","mas","emaz","yoq","yok","qilmang","qime","qilma")) for t in tokens[i+1:i+3]):
                return True
    return False


def seller(text):
    """A merchant's own price sheet/auto-reply is not a request for our price."""
    return bool(re.search(
        r"остатк[иа]|наличи[еи].{0,30}(?:склад|товар|цвет|размер)|наш[аиу]?\s+(?:прайс|цен[аы]|ассортимент)|"
        r"для заказа|что (?:хотите|будете) (?:заказ|куп)|что вас интересует|как (?:вам|могу вам) помочь|чем (?:могу|можем) (?:вам )?помочь|"
        r"спасибо за (?:обращение|ваш заказ)|price list|in stock|how can (?:we|i) help|narxlar|qoldiq|buyurtma uchun|"
        r"(?:прайс|цена|стоимость|нарх|narxi?).{0,30}\d|(?:\d[\d ,.]*\s*(?:сум|руб|so.m|usd|₽|\$).{0,90}){2}",
        text,re.I|re.S))


def existing_bot(text):
    return bool(re.search(r"\b(?:(?:у (?:нас|меня)|есть|имеется|уже).{0,25}\bбот\b|бот (?:уже )?(?:у (?:нас|меня) )?есть|"
                          r"(?:have|got) (?:an? |our )?(?:telegram )?bot|bot(?:imiz|im)? bor)\b",text,re.I))


def overview(text):
    return bool(re.search(r"что (?:вы |ты )?(?:може(?:те|шь)|предложи\w*|делае\w*)|чем (?:вы |ты )?(?:занима|може)|"
                          r"what (?:do|can) you|how can you|nima (?:qila|taklif)|что за услуг", text,re.I))


def purchase(text):
    return bool(re.search(
        r"(?:хочу|хотим|нуж(?:на?|но|ен)|интересует|сделайте|закажем|заказать|разработать|ищем|рассчита\w*|сколько стоит)"
        r".{0,35}\b(?:сайт|бот|лендинг|каталог|интернет.магазин|разработк|дизайн|мини.?апп|приложени)\w*|"
        r"\b(?:сайт|бот|лендинг|каталог)\b.{0,15}(?:нужен|хочу заказать|интересует)|"
        r"(?:i|we) (?:want|need|would like).{0,30}\b(?:website|site|bot|landing page)|"
        r"\b(?:sayt|bot|сайт|бот)\w* (?:kerek?|kerak|керак|кере|qilib ber)\b|"
        r"как (?:мне |нам )?(?:заказать|оформить) (?:сайт|бот|разработку)|(?:заинтересован|интересует) (?:в )?разработк\w*|"
        r"готов\w* (?:заказать|начинать|приступить|обсудить)|хочу заказать|давайте (?:начн[её]м|обсудим|оформим)|"
        r"пришлите (?:кп|договор|предложение)|давайте созвонимся|(?:пере)?звоните мне|позвоните|свяжитесь со мной|"
        r"созвонимся|call me|let.s (?:start|talk)|bog.laning|menga telefon qiling", text,re.I))


def specific(text, previous):
    if overview(text) or (seller(text) and not purchase(text)) or (existing_bot(text) and not purchase(text)):
        return False
    if purchase(text):
        return True
    if re.search(r"\b(?:у нас|у меня|сейчас|уже|пока|принимаем|работаем|вед[её]м|через|we use|we have|bizda|orqali)\b",text,re.I) and not re.search(
            r"нужн|хотим|хочу|добав|на сайт|would like|we want|need|kerak",text,re.I):
        return False
    if not (previous.get("shown") or previous.get("stage") in ("scope","format","design")):
        return False
    return bool(re.search(
        r"брон[ьи]|брониров|(?:онлайн[ -]?)?запись|заявк|обратн\w* связ|выбор зал|корзин|фильтр|"
        r"при[её]м оплат|оплат[ау] (?:на сайте|онлайн|картой)|рассрочк|интеграц|подключи|калькулятор|"
        r"форм[ау] (?:связи|для|заказа)|онлайн.заказ|по размер|по врачам|(?:хотим|хочу|нужен) как|"
        r"сроки разработки|дополнительн\w* скидк|условия оплат|договор на разработку|запустит[ье]|booking|appointment|checkout|"
        r"order form|shopping cart|online payment|onlayn (?:yozilish|tolov)|band qilish|buyurtma olish",text,re.I))


def language(text, default):
    if re.search(r"\b(?:i|we|sell|selling|phones?|have|what|hello|how|can you|website|hi|thanks|our)\b",text,re.I):
        return "en"
    if re.search(r"\b(?:salom|assalom\w*|sotaman|sotamiz|qanday|bor|bizda|siz|menda|nima|menga|manga|narx\w*|rahmat|raxmat|сотаман|сотамиз|бизда|салом)\b",text,re.I):
        return "uz"
    return default


def fallback(lang, action, niche, has_bot):
    """When the model mistakes a greeting for a handoff, clarify once."""
    if action == "merchant":
        return {
            "ru":"Здравствуйте! Я Влад, обращаюсь по поводу сайта для вашего бизнеса, покупать ничего не планировал. Как сейчас клиенты узнают, что у вас есть в наличии?",
            "en":"Hi, I’m Vlad. I’m reaching out about building a website for your business. Would it help if customers could check your latest stock in an online catalogue?",
            "uz":"Assalomu alaykum! Men Vladman, bizneslar uchun sayt yarataman. Xaridorlar mavjud mahsulotlarni katalogda ko‘ra olsa, sizga qulay bo‘larmidi?",
        }[lang]
    if niche == "phones":
        return {
            "ru":"Я Влад, делаю сайты. Для телефонов можно собрать каталог с фильтрами по модели, памяти и состоянию. Показать, как это может выглядеть? [OFFER]",
            "en":"I’m Vlad. I build websites. Your customers could compare phones by model, storage and condition before messaging you. Would you like to see a few examples? [OFFER]",
            "uz":"Men Vladman, sayt yarataman. Mijozlaringiz telefonlarni modeli, xotirasi va holati bo‘yicha solishtira olishadi. Misollarni ko‘rsataymi? [OFFER]",
        }[lang]
    if has_bot:
        return {
            "ru":"Можно оставить ваш бот для общения, а на сайте показать предложение и направлять в бот уже с выбранной услугой или товаром. Что сейчас чаще всего спрашивают клиенты?",
            "en":"A website could help visitors choose what they need before they contact your existing bot. What do customers ask about most?",
            "uz":"Saytda mijoz avval kerakli variantni tanlab, keyin mavjud botingizga o‘tishi mumkin. Mijozlar ko‘proq nima haqida so‘rashadi?",
        }[lang]
    return {
        "ru":"Я Влад, делаю сайты и Telegram-ботов для бизнеса. Как сейчас клиенты узнают о ваших предложениях и оставляют заявки?",
        "en":"I’m Vlad. I build websites and Telegram bots. How do your customers currently find out what you offer and get in touch?",
        "uz":"Men Vladman, bizneslar uchun sayt va Telegram botlar yarataman. Hozir mijozlaringiz qanday murojaat qilishadi?",
    }[lang]
