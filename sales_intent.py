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
            "ru":"Если вам важно получать заявки из поиска, сайт может привести в ваш бот людей, которые ещё не знают о компании. Вам сейчас интереснее привлекать новых покупателей или увеличить долю заказов среди тех, кто уже обращается?",
            "en":"A website could bring people who find you through search to your existing bot. Would new enquiries help more, or would you like more orders from existing enquiries?",
            "uz":"Sayt qidiruvdan kelgan yangi mijozlarni mavjud botingizga yo‘naltirishi mumkin. Hozir yangi mijoz topish muhimroqmi yoki mavjud murojaatlardan ko‘proq buyurtma olishmi?",
        }[lang]
    return {
        "ru":"Я Влад, делаю сайты и Telegram-ботов для бизнеса. Как сейчас клиенты узнают о ваших предложениях и оставляют заявки?",
        "en":"I’m Vlad. I build websites and Telegram bots. How do your customers currently find out what you offer and get in touch?",
        "uz":"Men Vladman, bizneslar uchun sayt va Telegram botlar yarataman. Hozir mijozlaringiz qanday murojaat qilishadi?",
    }[lang]


# The initial greeting may have been sent hours before a deployment. Never infer
# a project request just because Telegram didn't replay the outbound message.
_GREETINGS = {
    "ru": r"здравствуй(?:те)?|здравствуйт|здра(?:вств)?сте|здраст[еьи]|здрасьте|привет(?:ствую(?: вас)?|ик)?|добрый (?:день|вечер)|доброго (?:дня|вечера)|доброе утро|доброй ночи|день добрый|вечер добрый|доброго времени суток|добрый|здравствуйте влад|добрый день влад|дд|здрасти",
    "en": r"hello(?: there)?|hi(?: there)?|hey|good (?:morning|afternoon|evening)",
    "uz": r"sal[oа]m(?: al[ea]ykum)?|ass?al[oа]m[uo]? al[ea][iy]kum|[vw]a ?al[ea][iy]kum (?:as)?salom|сал[оа]м|асс?ал[оая]м[уо]? [ао]л[ае][ий]кум|ва ?ал[ае]йкум (?:ас)?салом|яхши кун|xayrli (?:kun|tong|kech)",
}
_PURPOSE = {
    "ru": r"(?:а )?(?:вы кто|кто вы|кто это|кто пишет|с кем (?:я )?(?:говорю|общаюсь)|по какому (?:вопросу|поводу)|что (?:вы )?хотели|что хотели узнать|зачем (?:вы )?(?:пишете|написали)|слушаю(?: вас)?|я вас слушаю|что у вас)",
    "en": r"who (?:are you|is this)|what is this about|why are you messaging me",
    "uz": r"(?:siz )?kimsiz|kim bu|nima masalada|кимсиз|ким бу|нима масалада",
}


def opening(text):
    """Match the whole batch. A greeting followed by a real question goes through normal routing."""
    plain = " ".join(re.findall(r"[^\W_]+", text.casefold()))
    if not plain or len(plain) > 110:
        return None
    for lang, pattern in _GREETINGS.items():
        greet = rf"(?:{pattern})"
        if re.fullmatch(rf"{greet}(?: {greet})?",plain):
            return lang, "hello"
        if re.fullmatch(rf"(?:{greet} )?(?:{_PURPOSE[lang]})",plain):
            return lang, "purpose"
    return None


def introduction(lang, purpose=False):
    if purpose:
        return {
            "ru":"Я Влад из студии Avenue Digital. Мы делаем сайты и Telegram-ботов для бизнеса. Пишу познакомиться и узнать, как вы работаете с клиентами. Удобно немного пообщаться?",
            "uz":"Men Avenue Digital studiyasidan Vladman. Biz bizneslar uchun sayt va Telegram botlar yaratamiz. Tanishish uchun yozdim. Hozir gaplashish qulaymi?",
            "en":"I’m Vlad from Avenue Digital. We build websites and Telegram bots for businesses. I wanted to introduce myself. Is this a good time for a quick chat?",
        }[lang]
    return {
        "ru":"Меня зовут Влад, я из студии Avenue Digital. Мы помогаем бизнесу принимать заявки через сайты и Telegram-ботов. Хотел с вами познакомиться. Как к вам обращаться?",
        "uz":"Men Avenue Digital studiyasidan Vladman. Biz sayt va Telegram botlar orqali bizneslarga buyurtma qabul qilishda yordam beramiz. Tanishmoqchi edim. Sizga qanday murojaat qilay?",
        "en":"I’m Vlad from Avenue Digital. We build websites and Telegram bots that help businesses take enquiries and orders. I wanted to introduce myself. What should I call you?",
    }[lang]


def premature_pitch(answer):
    """Guard normal model responses as well as variations outside opening()."""
    return bool(re.search(
        r"как(?:ая|ую|ие|ой) (?:у вас )?(?:задач|проект|услуг)|что (?:вам )?нужно|"
        r"(?:нуж(?:ен|ны|на|но)|интересу(?:ет|ют)|хотите(?! (?:увидеть|посмотреть|взглянуть|сравнить|чтобы))|планируете|рассматриваете|насч[её]т)"
        r"[^.?!]{0,36}\b(?:сайт|лендинг|(?:telegram[ -]?)?бот|проект|разработк|мини[ -]?апп)\w*|"
        r"\b(?:сайт|бот|проект)\b[^.?!]{0,18}(?:нужен|интересует)|"
        r"what (?:do you need|project|task)|(?:do|would) you (?:need|want|like) (?:a |an )?(?:website|site|bot)|"
        r"(?:sayt|bot|сайт|бот)\b.{0,22}(?:kerakmi|керакми)",answer,re.I))


def identify(answer, lang):
    """Keep the studio name in the first answer even if the model skipped it."""
    if "avenue digital" in answer.casefold():
        return answer
    if lang == "ru" and re.search(r"\bВлад\b", answer):
        return re.sub(r"\bВлад\b", "Влад из Avenue Digital", answer, count=1)
    if lang == "en" and re.search(r"\bVlad\b", answer):
        return re.sub(r"\bVlad\b", "Vlad from Avenue Digital", answer, count=1)
    if lang == "uz" and "Vladman" in answer:
        return answer.replace("Vladman","Avenue Digital studiyasidan Vladman",1)
    start = {"ru":"Я Влад из студии Avenue Digital.", "en":"I’m Vlad from Avenue Digital.",
             "uz":"Men Avenue Digital studiyasidan Vladman."}[lang]
    rest = re.sub(r"^(?:добрый день|здравствуйте|привет|hello|hi|salom|assalomu alaykum)[.! ,]+\s*", "", answer,flags=re.I)
    return f"{start} {rest}"
