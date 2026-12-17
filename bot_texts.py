"""Тексты меню для клиентов на языках стран, где мы ищем клиентов, и на русском. Только данные, без логики."""

# код языка -> (флаг, название на этом языке)
LANGS = {
    "ru": ("🇷🇺", "Русский"),
    "uz": ("🇺🇿", "O‘zbekcha"),
    "kk": ("🇰🇿", "Қазақша"),
    "ky": ("🇰🇬", "Кыргызча"),
    "hy": ("🇦🇲", "Հայերեն"),
    "ka": ("🇬🇪", "ქართული"),
    "ro": ("🇲🇩", "Română"),
}

CHOOSE_LANG = ("🌐 Выберите язык · Tilni tanlang · Тілді таңдаңыз · Тилди тандаңыз · "
               "Ընտրեք լեզուն · აირჩიეთ ენა · Alegeți limba")

# Цены в долларах (разовая оплата). Подписка: (цена × 1,3) ÷ 12 в месяц.
# key: (раздел, эмодзи, цена от, только подписка)
ITEMS = {
    "landing": ("sites", "🚀", 130, False),
    "catalog": ("sites", "🗂", 190, False),
    "shop": ("sites", "🛒", 390, False),
    "site3d": ("sites", "🧊", 230, False),
    "helper": ("bots", "🤝", 90, False),
    "miniapp": ("bots", "📱", 240, False),
    "paybot": ("bots", "💸", 130, False),
    "ai": ("bots", "🧠", 90, True),
}

T = {
    "ru": {
        "welcome": "Здравствуйте! Это бот студии Avenue Digital: мы делаем сайты и Telegram-боты для бизнеса. "
                   "Здесь можно посмотреть цены, способы оплаты и оставить заявку.",
        "btn_prices": "💰 Прайс-лист", "btn_pay": "💳 Оплата", "btn_examples": "🎨 Примеры работ",
        "btn_order": "📝 Оставить заявку", "btn_contact": "💬 Написать Владу", "btn_lang": "🌐 Язык",
        "btn_back": "⬅️ Назад", "btn_menu": "🏠 Меню", "btn_order_item": "✅ Заказать",
        "btn_how_pay": "💳 Как оплатить", "btn_paid": "🧾 Я оплатил(а) — отправить чек",
        "prices_title": "Цены — ориентир «от»: итог зависит от дизайна и объёма задачи. Выберите раздел:",
        "cat_sites": "🌐 Сайты", "cat_bots": "🤖 Telegram-боты", "cat_sub": "🔁 Подписка",
        "from": "от {p}", "once": "разово", "per_month": "в месяц", "sub_only": "только по подписке",
        "or_sub": "или подписка", "sub_text": "Ежемесячная подписка: вместо оплаты сразу — равные платежи "
                   "каждый месяц (стоимость × 1,3, разделённая на 12 месяцев). Удобно, если не хочется "
                   "платить всю сумму сразу.",
        "pay_title": "Как можно оплатить:\n1) Разово — по ценам из прайс-листа.\n"
                     "2) Ежемесячная подписка — равные платежи каждый месяц.",
        "pay_details": "Реквизиты:", "pay_no_details": "Реквизиты Влад пришлёт, когда вы обсудите задачу.",
        "receipt_ask": "Пришлите, пожалуйста, фото или скриншот чека одним сообщением.",
        "receipt_need_photo": "Нужно фото или файл чека. Если передумали, нажмите «Меню».",
        "receipt_got": "Спасибо! Чек передан Владу, он проверит и подтвердит оплату.",
        "paid_ok": "✅ Оплата подтверждена. Спасибо!",
        "paid_no": "Не получилось подтвердить оплату по этому чеку. Влад свяжется с вами.",
        "order_done": "Спасибо! Заявка передана, Влад напишет вам в ближайшее время.",
        "order_wait": "Заявку уже получили, Влад скоро напишет.",
        "msg_forwarded": "Передал ваше сообщение Владу, ответ придёт сюда.",
        "examples_text": "Наши работы собраны в канале:",
        "names": {"landing": "Лендинг", "catalog": "Веб-каталог", "shop": "Интернет-магазин",
                  "site3d": "Сайт с 3D-расчётом", "helper": "Бот-помощник", "miniapp": "Бот с Mini App для заказов",
                  "paybot": "Бот с оплатой и рассылками", "ai": "ИИ-автоответчик"},
        "desc": {"landing": "Одностраничный сайт: о вас, услуги или меню, контакты и кнопка заявки. "
                            "Цена зависит в основном от дизайна.",
                 "catalog": "Каталог товаров или услуг с фото и ценами.",
                 "shop": "Каталог, корзина и оформление заказа. Ручная проверка чеков входит в цену, "
                         "автоматическая проверка оплаты — на $80 дороже (нужно ИП или юрлицо).",
                 "site3d": "Сайт с 3D-моделью и расчётом стоимости.",
                 "helper": "Отвечает на частые вопросы, показывает услуги и цены, принимает заявки.",
                 "miniapp": "Меню или каталог прямо в Telegram: корзина и заказ в пару нажатий.",
                 "paybot": "Приём оплаты и рассылки клиентам. Автоматическая проверка оплаты — на $80 дороже "
                           "(нужно ИП или юрлицо).",
                 "ai": "Нейросеть отвечает вашим клиентам в Telegram круглосуточно."},
    },
    "uz": {
        "welcome": "Assalomu alaykum! Bu Avenue Digital studiyasining boti: biznes uchun saytlar va Telegram-botlar "
                   "yaratamiz. Bu yerda narxlar va to‘lov usullari bilan tanishib, ariza qoldirishingiz mumkin.",
        "btn_prices": "💰 Narxlar", "btn_pay": "💳 To‘lov", "btn_examples": "🎨 Ishlarimiz",
        "btn_order": "📝 Ariza qoldirish", "btn_contact": "💬 Vladga yozish", "btn_lang": "🌐 Til",
        "btn_back": "⬅️ Orqaga", "btn_menu": "🏠 Menyu", "btn_order_item": "✅ Buyurtma berish",
        "btn_how_pay": "💳 Qanday to‘lash", "btn_paid": "🧾 To‘ladim — chekni yuborish",
        "prices_title": "Narxlar taxminiy: yakuniy narx dizayn va ish hajmiga bog‘liq. Bo‘limni tanlang:",
        "cat_sites": "🌐 Saytlar", "cat_bots": "🤖 Telegram-botlar", "cat_sub": "🔁 Obuna",
        "from": "{p} dan", "once": "bir martalik", "per_month": "oyiga", "sub_only": "faqat obuna asosida",
        "or_sub": "yoki obuna", "sub_text": "Oylik obuna: hammasini birdaniga to‘lash o‘rniga har oy teng "
                   "to‘lov (narx × 1,3, 12 oyga bo‘lingan). Butun summani birdaniga to‘lashni istamasangiz qulay.",
        "pay_title": "To‘lov usullari:\n1) Bir martalik — narxlar ro‘yxati bo‘yicha.\n"
                     "2) Oylik obuna — har oy teng to‘lovlar.",
        "pay_details": "Rekvizitlar:", "pay_no_details": "Rekvizitlarni Vlad vazifani kelishib olganingizdan keyin yuboradi.",
        "receipt_ask": "Iltimos, chekning rasmi yoki skrinshotini bitta xabarda yuboring.",
        "receipt_need_photo": "Chekning rasmi yoki fayli kerak. Fikringiz o‘zgargan bo‘lsa, «Menyu»ni bosing.",
        "receipt_got": "Rahmat! Chek Vladga yuborildi, u tekshirib, to‘lovni tasdiqlaydi.",
        "paid_ok": "✅ To‘lov tasdiqlandi. Rahmat!",
        "paid_no": "Bu chek bo‘yicha to‘lovni tasdiqlab bo‘lmadi. Vlad siz bilan bog‘lanadi.",
        "order_done": "Rahmat! Ariza yuborildi, Vlad tez orada sizga yozadi.",
        "order_wait": "Ariza allaqachon qabul qilingan, Vlad tez orada yozadi.",
        "msg_forwarded": "Xabaringiz Vladga yuborildi, javob shu yerga keladi.",
        "examples_text": "Ishlarimiz kanalda:",
        "names": {"landing": "Lending", "catalog": "Veb-katalog", "shop": "Internet-do‘kon",
                  "site3d": "3D-hisobli sayt", "helper": "Yordamchi bot", "miniapp": "Mini App buyurtma boti",
                  "paybot": "To‘lov va xabar tarqatish boti", "ai": "Sun’iy intellekt avtojavobchi"},
        "desc": {"landing": "Bir sahifali sayt: siz haqingizda, xizmatlar yoki menyu, kontaktlar va ariza tugmasi. "
                            "Narx asosan dizaynga bog‘liq.",
                 "catalog": "Rasm va narxlari bilan tovar yoki xizmatlar katalogi.",
                 "shop": "Katalog, savat va buyurtma rasmiylashtirish. Cheklarni qo‘lda tekshirish narxga kiradi, "
                         "to‘lovni avtomatik tekshirish $80 qimmatroq (YaTT yoki yuridik shaxs kerak).",
                 "site3d": "3D-model va narx hisoblagichli sayt.",
                 "helper": "Ko‘p beriladigan savollarga javob beradi, xizmat va narxlarni ko‘rsatadi, ariza qabul qiladi.",
                 "miniapp": "Menyu yoki katalog to‘g‘ridan-to‘g‘ri Telegramda: savat va buyurtma bir necha bosishda.",
                 "paybot": "To‘lov qabul qilish va mijozlarga xabar tarqatish. To‘lovni avtomatik tekshirish "
                           "$80 qimmatroq (YaTT yoki yuridik shaxs kerak).",
                 "ai": "Sun’iy intellekt mijozlaringizga Telegramda kecha-kunduz javob beradi."},
    },
    "kk": {
        "welcome": "Сәлеметсіз бе! Бұл Avenue Digital студиясының боты: бизнеске арналған сайттар мен "
                   "Telegram-боттар жасаймыз. Мұнда бағаларды, төлем тәсілдерін көріп, өтінім қалдыра аласыз.",
        "btn_prices": "💰 Бағалар", "btn_pay": "💳 Төлем", "btn_examples": "🎨 Жұмыстарымыз",
        "btn_order": "📝 Өтінім қалдыру", "btn_contact": "💬 Владқа жазу", "btn_lang": "🌐 Тіл",
        "btn_back": "⬅️ Артқа", "btn_menu": "🏠 Мәзір", "btn_order_item": "✅ Тапсырыс беру",
        "btn_how_pay": "💳 Қалай төлеу", "btn_paid": "🧾 Төледім — чекті жіберу",
        "prices_title": "Бағалар бағдар ретінде: соңғы баға дизайн мен жұмыс көлеміне байланысты. Бөлімді таңдаңыз:",
        "cat_sites": "🌐 Сайттар", "cat_bots": "🤖 Telegram-боттар", "cat_sub": "🔁 Жазылым",
        "from": "{p} бастап", "once": "бір реттік", "per_month": "айына", "sub_only": "тек жазылыммен",
        "or_sub": "немесе жазылым", "sub_text": "Ай сайынғы жазылым: бірден төлеудің орнына әр ай сайын тең "
                   "төлем (баға × 1,3, 12 айға бөлінген). Бүкіл соманы бірден төлегіңіз келмесе, ыңғайлы.",
        "pay_title": "Төлеу тәсілдері:\n1) Бір реттік — баға тізімі бойынша.\n"
                     "2) Ай сайынғы жазылым — әр ай сайын тең төлемдер.",
        "pay_details": "Деректемелер:", "pay_no_details": "Деректемелерді Влад тапсырманы талқылағаннан кейін жібереді.",
        "receipt_ask": "Чектің фотосын немесе скриншотын бір хабарламамен жіберіңіз.",
        "receipt_need_photo": "Чектің фотосы немесе файлы керек. Ойыңыз өзгерсе, «Мәзір» батырмасын басыңыз.",
        "receipt_got": "Рахмет! Чек Владқа жіберілді, ол тексеріп, төлемді растайды.",
        "paid_ok": "✅ Төлем расталды. Рахмет!",
        "paid_no": "Бұл чек бойынша төлемді растау мүмкін болмады. Влад сізбен хабарласады.",
        "order_done": "Рахмет! Өтінім жіберілді, Влад жақын арада жазады.",
        "order_wait": "Өтінім қабылданды, Влад жақында жазады.",
        "msg_forwarded": "Хабарламаңыз Владқа жіберілді, жауап осында келеді.",
        "examples_text": "Жұмыстарымыз арнада:",
        "names": {"landing": "Лендинг", "catalog": "Веб-каталог", "shop": "Интернет-дүкен",
                  "site3d": "3D-есептеуі бар сайт", "helper": "Көмекші бот", "miniapp": "Mini App тапсырыс боты",
                  "paybot": "Төлем және тарату боты", "ai": "ЖИ-автожауап беруші"},
        "desc": {"landing": "Бір беттік сайт: сіз туралы, қызметтер немесе мәзір, байланыс және өтінім батырмасы. "
                            "Баға негізінен дизайнға байланысты.",
                 "catalog": "Фото және бағалары бар тауарлар немесе қызметтер каталогы.",
                 "shop": "Каталог, себет және тапсырыс рәсімдеу. Чектерді қолмен тексеру бағаға кіреді, "
                         "төлемді автоматты тексеру $80 қымбатырақ (ЖК немесе заңды тұлға керек).",
                 "site3d": "3D-моделі және баға есептеуі бар сайт.",
                 "helper": "Жиі қойылатын сұрақтарға жауап береді, қызметтер мен бағаларды көрсетеді, өтінім қабылдайды.",
                 "miniapp": "Мәзір немесе каталог тікелей Telegram-да: себет және тапсырыс бірнеше басумен.",
                 "paybot": "Төлем қабылдау және клиенттерге хабар тарату. Төлемді автоматты тексеру $80 қымбатырақ "
                           "(ЖК немесе заңды тұлға керек).",
                 "ai": "Нейрожелі клиенттеріңізге Telegram-да тәулік бойы жауап береді."},
    },
    "ky": {
        "welcome": "Саламатсызбы! Бул Avenue Digital студиясынын боту: бизнес үчүн сайттарды жана "
                   "Telegram-ботторду жасайбыз. Бул жерден бааларды, төлөө жолдорун көрүп, өтүнмө калтырсаңыз болот.",
        "btn_prices": "💰 Баалар", "btn_pay": "💳 Төлөм", "btn_examples": "🎨 Иштерибиз",
        "btn_order": "📝 Өтүнмө калтыруу", "btn_contact": "💬 Владга жазуу", "btn_lang": "🌐 Тил",
        "btn_back": "⬅️ Артка", "btn_menu": "🏠 Меню", "btn_order_item": "✅ Буйрутма берүү",
        "btn_how_pay": "💳 Кантип төлөө", "btn_paid": "🧾 Төлөдүм — чекти жөнөтүү",
        "prices_title": "Баалар болжолдуу: акыркы баа дизайнга жана иштин көлөмүнө жараша. Бөлүмдү тандаңыз:",
        "cat_sites": "🌐 Сайттар", "cat_bots": "🤖 Telegram-боттор", "cat_sub": "🔁 Жазылуу",
        "from": "{p} баштап", "once": "бир жолку", "per_month": "айына", "sub_only": "жазылуу менен гана",
        "or_sub": "же жазылуу", "sub_text": "Айлык жазылуу: баарын бир жолу төлөөнүн ордуна ар ай сайын бирдей "
                   "төлөм (баа × 1,3, 12 айга бөлүнгөн). Бүт сумманы бир жолу төлөгүңүз келбесе, ыңгайлуу.",
        "pay_title": "Төлөө жолдору:\n1) Бир жолку — баа тизмеси боюнча.\n"
                     "2) Айлык жазылуу — ар ай сайын бирдей төлөмдөр.",
        "pay_details": "Реквизиттер:", "pay_no_details": "Реквизиттерди Влад тапшырманы талкуулагандан кийин жөнөтөт.",
        "receipt_ask": "Чектин сүрөтүн же скриншотун бир билдирүү менен жөнөтүңүз.",
        "receipt_need_photo": "Чектин сүрөтү же файлы керек. Оюңуз өзгөрсө, «Меню» баскычын басыңыз.",
        "receipt_got": "Рахмат! Чек Владга жөнөтүлдү, ал текшерип, төлөмдү ырастайт.",
        "paid_ok": "✅ Төлөм ырасталды. Рахмат!",
        "paid_no": "Бул чек боюнча төлөмдү ырастай алган жокпуз. Влад сиз менен байланышат.",
        "order_done": "Рахмат! Өтүнмө жөнөтүлдү, Влад жакын арада жазат.",
        "order_wait": "Өтүнмө кабыл алынды, Влад жакында жазат.",
        "msg_forwarded": "Билдирүүңүз Владга жөнөтүлдү, жооп ушул жерге келет.",
        "examples_text": "Иштерибиз каналда:",
        "names": {"landing": "Лендинг", "catalog": "Веб-каталог", "shop": "Интернет-дүкөн",
                  "site3d": "3D-эсептөөсү бар сайт", "helper": "Жардамчы бот", "miniapp": "Mini App буйрутма боту",
                  "paybot": "Төлөм жана жөнөтүү боту", "ai": "ЖИ-автожоопчу"},
        "desc": {"landing": "Бир барактуу сайт: сиз жөнүндө, кызматтар же меню, байланыш жана өтүнмө баскычы. "
                            "Баасы негизинен дизайнга жараша.",
                 "catalog": "Сүрөттөрү жана баалары бар товарлардын же кызматтардын каталогу.",
                 "shop": "Каталог, себет жана буйрутма тариздөө. Чектерди кол менен текшерүү баага кирет, "
                         "төлөмдү автоматтык текшерүү $80 кымбатыраак (ЖИ же юридикалык жак керек).",
                 "site3d": "3D-модели жана баа эсептөөсү бар сайт.",
                 "helper": "Көп берилген суроолорго жооп берет, кызматтарды жана бааларды көрсөтөт, өтүнмө кабыл алат.",
                 "miniapp": "Меню же каталог түз эле Telegram'да: себет жана буйрутма бир нече басуу менен.",
                 "paybot": "Төлөм кабыл алуу жана кардарларга билдирүү жөнөтүү. Төлөмдү автоматтык текшерүү "
                           "$80 кымбатыраак (ЖИ же юридикалык жак керек).",
                 "ai": "Нейротармак кардарларыңызга Telegram'да күнү-түнү жооп берет."},
    },
    "hy": {
        "welcome": "Բարև Ձեզ։ Սա Avenue Digital ստուդիայի բոտն է. մենք ստեղծում ենք կայքեր և Telegram-բոտեր "
                   "բիզնեսի համար։ Այստեղ կարող եք տեսնել գները, վճարման եղանակները և թողնել հայտ։",
        "btn_prices": "💰 Գներ", "btn_pay": "💳 Վճարում", "btn_examples": "🎨 Մեր աշխատանքները",
        "btn_order": "📝 Թողնել հայտ", "btn_contact": "💬 Գրել Վլադին", "btn_lang": "🌐 Լեզու",
        "btn_back": "⬅️ Հետ", "btn_menu": "🏠 Մենյու", "btn_order_item": "✅ Պատվիրել",
        "btn_how_pay": "💳 Ինչպես վճարել", "btn_paid": "🧾 Վճարել եմ — ուղարկել կտրոնը",
        "prices_title": "Գները մոտավոր են. վերջնական գինը կախված է դիզայնից և աշխատանքի ծավալից։ Ընտրեք բաժինը՝",
        "cat_sites": "🌐 Կայքեր", "cat_bots": "🤖 Telegram-բոտեր", "cat_sub": "🔁 Բաժանորդագրություն",
        "from": "{p}-ից", "once": "միանվագ", "per_month": "ամսական", "sub_only": "միայն բաժանորդագրությամբ",
        "or_sub": "կամ բաժանորդագրություն", "sub_text": "Ամսական բաժանորդագրություն. միանգամից վճարելու փոխարեն՝ "
                   "ամեն ամիս հավասար վճարումներ (գինը × 1,3՝ բաժանված 12 ամսի)։ Հարմար է, եթե չեք ցանկանում "
                   "ամբողջ գումարը միանգամից վճարել։",
        "pay_title": "Վճարման եղանակները՝\n1) Միանվագ՝ գնացուցակով։\n2) Ամսական բաժանորդագրություն՝ "
                     "ամեն ամիս հավասար վճարումներ։",
        "pay_details": "Վավերապայմաններ՝", "pay_no_details": "Վավերապայմանները Վլադը կուղարկի առաջադրանքը "
                                                             "քննարկելուց հետո։",
        "receipt_ask": "Խնդրում ենք ուղարկել կտրոնի լուսանկարը կամ սքրինշոթը մեկ հաղորդագրությամբ։",
        "receipt_need_photo": "Անհրաժեշտ է կտրոնի լուսանկար կամ ֆայլ։ Եթե մտափոխվել եք, սեղմեք «Մենյու»։",
        "receipt_got": "Շնորհակալություն։ Կտրոնը փոխանցվել է Վլադին, նա կստուգի և կհաստատի վճարումը։",
        "paid_ok": "✅ Վճարումը հաստատված է։ Շնորհակալություն։",
        "paid_no": "Այս կտրոնով վճարումը չհաջողվեց հաստատել։ Վլադը կկապվի Ձեզ հետ։",
        "order_done": "Շնորհակալություն։ Հայտը փոխանցված է, Վլադը շուտով կգրի Ձեզ։",
        "order_wait": "Հայտն արդեն ստացել ենք, Վլադը շուտով կգրի։",
        "msg_forwarded": "Ձեր հաղորդագրությունը փոխանցվել է Վլադին, պատասխանը կգա այստեղ։",
        "examples_text": "Մեր աշխատանքները ալիքում են՝",
        "names": {"landing": "Լենդինգ", "catalog": "Վեբ-կատալոգ", "shop": "Առցանց խանութ",
                  "site3d": "3D հաշվարկով կայք", "helper": "Օգնական բոտ", "miniapp": "Պատվերների բոտ Mini App-ով",
                  "paybot": "Վճարումներով և նամակագրությամբ բոտ", "ai": "ԱԲ ավտոպատասխանիչ"},
        "desc": {"landing": "Մեկ էջանոց կայք՝ Ձեր մասին, ծառայություններ կամ մենյու, կոնտակտներ և հայտի կոճակ։ "
                            "Գինը հիմնականում կախված է դիզայնից։",
                 "catalog": "Ապրանքների կամ ծառայությունների կատալոգ՝ լուսանկարներով և գներով։",
                 "shop": "Կատալոգ, զամբյուղ և պատվերի ձևակերպում։ Կտրոնների ձեռքով ստուգումը ներառված է գնի մեջ, "
                         "վճարման ավտոմատ ստուգումը $80-ով թանկ է (անհրաժեշտ է ԱՁ կամ իրավաբանական անձ)։",
                 "site3d": "Կայք 3D մոդելով և արժեքի հաշվարկով։",
                 "helper": "Պատասխանում է հաճախ տրվող հարցերին, ցույց է տալիս ծառայություններն ու գները, ընդունում հայտեր։",
                 "miniapp": "Մենյու կամ կատալոգ անմիջապես Telegram-ում՝ զամբյուղ և պատվեր մի քանի սեղմումով։",
                 "paybot": "Վճարումների ընդունում և նամակագրություն հաճախորդներին։ Վճարման ավտոմատ ստուգումը "
                           "$80-ով թանկ է (անհրաժեշտ է ԱՁ կամ իրավաբանական անձ)։",
                 "ai": "Արհեստական բանականությունը պատասխանում է Ձեր հաճախորդներին Telegram-ում շուրջօրյա։"},
    },
    "ka": {
        "welcome": "გამარჯობა! ეს არის Avenue Digital-ის სტუდიის ბოტი: ვქმნით საიტებს და Telegram-ბოტებს "
                   "ბიზნესისთვის. აქ შეგიძლიათ ნახოთ ფასები, გადახდის გზები და დატოვოთ განაცხადი.",
        "btn_prices": "💰 ფასები", "btn_pay": "💳 გადახდა", "btn_examples": "🎨 ჩვენი ნამუშევრები",
        "btn_order": "📝 განაცხადის დატოვება", "btn_contact": "💬 მიწერეთ ვლადს", "btn_lang": "🌐 ენა",
        "btn_back": "⬅️ უკან", "btn_menu": "🏠 მენიუ", "btn_order_item": "✅ შეკვეთა",
        "btn_how_pay": "💳 როგორ გადავიხადო", "btn_paid": "🧾 გადავიხადე — ქვითრის გაგზავნა",
        "prices_title": "ფასები საორიენტაციოა: საბოლოო ფასი დამოკიდებულია დიზაინსა და სამუშაოს მოცულობაზე. "
                        "აირჩიეთ განყოფილება:",
        "cat_sites": "🌐 საიტები", "cat_bots": "🤖 Telegram-ბოტები", "cat_sub": "🔁 გამოწერა",
        "from": "{p}-დან", "once": "ერთჯერადად", "per_month": "თვეში", "sub_only": "მხოლოდ გამოწერით",
        "or_sub": "ან გამოწერა", "sub_text": "ყოველთვიური გამოწერა: ერთბაშად გადახდის ნაცვლად — ყოველთვიური "
                   "თანაბარი გადახდები (ფასი × 1,3, გაყოფილი 12 თვეზე). მოსახერხებელია, თუ არ გსურთ მთელი "
                   "თანხის ერთბაშად გადახდა.",
        "pay_title": "გადახდის გზები:\n1) ერთჯერადად — ფასების სიის მიხედვით.\n"
                     "2) ყოველთვიური გამოწერა — ყოველთვიური თანაბარი გადახდები.",
        "pay_details": "რეკვიზიტები:", "pay_no_details": "რეკვიზიტებს ვლადი გამოგიგზავნით დავალების განხილვის შემდეგ.",
        "receipt_ask": "გთხოვთ, გამოგზავნოთ ქვითრის ფოტო ან სქრინშოტი ერთი შეტყობინებით.",
        "receipt_need_photo": "საჭიროა ქვითრის ფოტო ან ფაილი. თუ გადაიფიქრეთ, დააჭირეთ «მენიუ»-ს.",
        "receipt_got": "გმადლობთ! ქვითარი გადაეცა ვლადს, ის შეამოწმებს და დაადასტურებს გადახდას.",
        "paid_ok": "✅ გადახდა დადასტურებულია. გმადლობთ!",
        "paid_no": "ამ ქვითრით გადახდის დადასტურება ვერ მოხერხდა. ვლადი დაგიკავშირდებათ.",
        "order_done": "გმადლობთ! განაცხადი გადაცემულია, ვლადი მალე მოგწერთ.",
        "order_wait": "განაცხადი უკვე მივიღეთ, ვლადი მალე მოგწერთ.",
        "msg_forwarded": "თქვენი შეტყობინება გადაეცა ვლადს, პასუხი აქ მოვა.",
        "examples_text": "ჩვენი ნამუშევრები არხშია:",
        "names": {"landing": "ლენდინგი", "catalog": "ვებ-კატალოგი", "shop": "ონლაინ მაღაზია",
                  "site3d": "საიტი 3D გაანგარიშებით", "helper": "დამხმარე ბოტი", "miniapp": "შეკვეთების ბოტი Mini App-ით",
                  "paybot": "ბოტი გადახდებით და დაგზავნით", "ai": "AI ავტომოპასუხე"},
        "desc": {"landing": "ერთგვერდიანი საიტი: თქვენ შესახებ, მომსახურება ან მენიუ, კონტაქტები და განაცხადის "
                            "ღილაკი. ფასი ძირითადად დიზაინზეა დამოკიდებული.",
                 "catalog": "საქონლის ან მომსახურების კატალოგი ფოტოებითა და ფასებით.",
                 "shop": "კატალოგი, კალათა და შეკვეთის გაფორმება. ქვითრების ხელით შემოწმება ფასში შედის, "
                         "გადახდის ავტომატური შემოწმება $80-ით ძვირია (საჭიროა ი/მ ან იურიდიული პირი).",
                 "site3d": "საიტი 3D მოდელით და ღირებულების გაანგარიშებით.",
                 "helper": "პასუხობს ხშირ კითხვებს, აჩვენებს მომსახურებას და ფასებს, იღებს განაცხადებს.",
                 "miniapp": "მენიუ ან კატალოგი პირდაპირ Telegram-ში: კალათა და შეკვეთა რამდენიმე დაჭერით.",
                 "paybot": "გადახდების მიღება და კლიენტებისთვის დაგზავნა. გადახდის ავტომატური შემოწმება "
                           "$80-ით ძვირია (საჭიროა ი/მ ან იურიდიული პირი).",
                 "ai": "ხელოვნური ინტელექტი თქვენს კლიენტებს Telegram-ში ეპასუხება დღე-ღამის განმავლობაში."},
    },
    "ro": {
        "welcome": "Bună ziua! Acesta este botul studioului Avenue Digital: creăm site-uri și boți Telegram pentru "
                   "afaceri. Aici puteți vedea prețurile, modalitățile de plată și puteți lăsa o cerere.",
        "btn_prices": "💰 Prețuri", "btn_pay": "💳 Plată", "btn_examples": "🎨 Lucrările noastre",
        "btn_order": "📝 Lasă o cerere", "btn_contact": "💬 Scrie-i lui Vlad", "btn_lang": "🌐 Limba",
        "btn_back": "⬅️ Înapoi", "btn_menu": "🏠 Meniu", "btn_order_item": "✅ Comandă",
        "btn_how_pay": "💳 Cum plătesc", "btn_paid": "🧾 Am plătit — trimit bonul",
        "prices_title": "Prețurile sunt orientative: prețul final depinde de design și de volumul lucrării. "
                        "Alegeți secțiunea:",
        "cat_sites": "🌐 Site-uri", "cat_bots": "🤖 Boți Telegram", "cat_sub": "🔁 Abonament",
        "from": "de la {p}", "once": "o singură dată", "per_month": "pe lună", "sub_only": "doar prin abonament",
        "or_sub": "sau abonament", "sub_text": "Abonament lunar: în loc să plătiți totul deodată — plăți egale în "
                   "fiecare lună (prețul × 1,3, împărțit la 12 luni). Comod dacă nu doriți să achitați toată suma deodată.",
        "pay_title": "Cum puteți plăti:\n1) O singură dată — după lista de prețuri.\n"
                     "2) Abonament lunar — plăți egale în fiecare lună.",
        "pay_details": "Rechizite:", "pay_no_details": "Rechizitele vi le trimite Vlad după ce discutați sarcina.",
        "receipt_ask": "Vă rugăm să trimiteți o fotografie sau o captură de ecran a bonului într-un singur mesaj.",
        "receipt_need_photo": "Este nevoie de o fotografie sau un fișier al bonului. Dacă v-ați răzgândit, apăsați „Meniu”.",
        "receipt_got": "Mulțumim! Bonul a fost transmis lui Vlad, el va verifica și va confirma plata.",
        "paid_ok": "✅ Plata a fost confirmată. Mulțumim!",
        "paid_no": "Nu am putut confirma plata după acest bon. Vlad vă va contacta.",
        "order_done": "Mulțumim! Cererea a fost transmisă, Vlad vă va scrie în curând.",
        "order_wait": "Am primit deja cererea, Vlad vă va scrie în curând.",
        "msg_forwarded": "Mesajul a fost transmis lui Vlad, răspunsul va veni aici.",
        "examples_text": "Lucrările noastre sunt pe canal:",
        "names": {"landing": "Landing page", "catalog": "Catalog web", "shop": "Magazin online",
                  "site3d": "Site cu calcul 3D", "helper": "Bot asistent", "miniapp": "Bot de comenzi cu Mini App",
                  "paybot": "Bot cu plăți și mesaje în masă", "ai": "Robot de răspuns cu IA"},
        "desc": {"landing": "Site de o pagină: despre dvs., servicii sau meniu, contacte și buton de cerere. "
                            "Prețul depinde în principal de design.",
                 "catalog": "Catalog de produse sau servicii cu fotografii și prețuri.",
                 "shop": "Catalog, coș și plasarea comenzii. Verificarea manuală a bonurilor e inclusă în preț, "
                         "verificarea automată a plății costă cu $80 mai mult (e nevoie de întreprinzător sau firmă).",
                 "site3d": "Site cu model 3D și calculul costului.",
                 "helper": "Răspunde la întrebările frecvente, arată serviciile și prețurile, primește cereri.",
                 "miniapp": "Meniu sau catalog direct în Telegram: coș și comandă din câteva atingeri.",
                 "paybot": "Primirea plăților și mesaje către clienți. Verificarea automată a plății costă cu $80 "
                           "mai mult (e nevoie de întreprinzător sau firmă).",
                 "ai": "Inteligența artificială le răspunde clienților dvs. în Telegram non-stop."},
    },
}
