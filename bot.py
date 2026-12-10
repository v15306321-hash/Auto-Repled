"""
Avenue Digital — бизнес-бот: отвечает клиентам в личке от имени владельца через нейросеть.
Нейросеть: Gemini (GEMINI_API_KEY), DeepSeek (DEEPSEEK_API_KEY) или Claude (ANTHROPIC_API_KEY), что задано первым.
Стек: aiogram 3 + openai/anthropic SDK, вебхук (под Render Web Service).
"""
import os
import re
import time
import hashlib
import asyncio
import logging
from datetime import datetime, timezone, timedelta
from collections import defaultdict, deque

import anthropic
import openai
from aiohttp import web
from aiogram import Bot, Dispatcher
from aiogram.filters import CommandStart
from aiogram.types import Message, BusinessConnection
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
from anthropic import AsyncAnthropic
from openai import AsyncOpenAI

logging.basicConfig(level=logging.INFO)

BOT_TOKEN = os.environ["BOT_TOKEN"]
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY")
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")
if not (GEMINI_API_KEY or DEEPSEEK_API_KEY or ANTHROPIC_API_KEY):
    raise SystemExit("Задайте GEMINI_API_KEY, DEEPSEEK_API_KEY или ANTHROPIC_API_KEY")
BASE_URL = os.environ.get("BASE_URL") or os.environ["RENDER_EXTERNAL_URL"]  # Render задаёт сам
# Telegram допускает в secret_token только A-Z a-z 0-9 _ - ; по умолчанию выводим его из токена
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET") or hashlib.sha256(BOT_TOKEN.encode()).hexdigest()
# Цепочка моделей Gemini: если первая перегружена, бот пробует следующую, и так по кругу
GEMINI_MODELS = [m.strip() for m in os.environ.get(
    "GEMINI_MODELS",
    "gemini-3.8-flash,gemini-3.7-flash,gemini-3.6-flash,gemini-3.5-flash,gemini-3.5-flash-lite",
).split(",") if m.strip()]
if os.environ.get("GEMINI_MODEL"):  # старая настройка: одна модель — ставим её первой
    GEMINI_MODELS = [os.environ["GEMINI_MODEL"]] + [m for m in GEMINI_MODELS if m != os.environ["GEMINI_MODEL"]]
MODEL_WAIT_SECONDS = float(os.environ.get("MODEL_WAIT_SECONDS", "180"))  # сколько перебирать модели
MODEL_ROUNDS = int(os.environ.get("MODEL_ROUNDS", "5"))                    # сколько обходов до уведомления
ROUND_PAUSE_MINUTES = float(os.environ.get("ROUND_PAUSE_MINUTES", "10"))    # пауза между обходами
DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-haiku-5-5")
PAUSE_MINUTES = int(os.environ.get("PAUSE_MINUTES", "30"))  # молчать, если владелец сам ответил
DEBOUNCE_SECONDS = float(os.environ.get("DEBOUNCE_SECONDS", "4"))  # ждать, пока клиент допишет
LEAD_FOLLOWUP_HOURS = float(os.environ.get("LEAD_FOLLOWUP_HOURS", "30"))  # напомнить о себе, если клиент пропал
PORTFOLIO_INFO = os.environ.get("PORTFOLIO_INFO", "")  # список "ниша — ссылка", без кода можно менять в Render
PORT = int(os.environ.get("PORT", "8080"))
TASHKENT = timezone(timedelta(hours=5))
USD_TO_UZS = float(os.environ.get("USD_TO_UZS", "12057"))  # курс ЦБ, для цен подписки в сумах


def sub_uzs(usd: float) -> str:
    """Ежемесячная подписка: (разовая цена × 1.3) ÷ 12, в сумах, округлено до тысячи."""
    amount = round(usd * 1.3 / 12 * USD_TO_UZS, -3)
    return f"{amount:,.0f}".replace(",", " ") + " сум"

SYSTEM_PROMPT = """Ты отвечаешь клиентам в Telegram от имени владельца студии Avenue Digital (зовут Влад).
Пиши как живой человек: коротко, дружелюбно, на языке клиента (русский или узбекский).
Никаких эмодзи и смайликов. Восклицательные знаки — редко. Вежливо, на «вы», грамотно,
без канцелярита. Лучше одно связное сообщение, чем несколько коротких.
Сообщения в квадратных скобках в истории — это не текст клиента, а пометки о том,
что он прислал (файл, фото, голосовое). Содержимого файлов ты не видишь — не выдумывай его.
Не упоминай без повода, что ты ассистент. Если клиент прямо и всерьёз спросит, бот ли это,
честно скажи, что это помощник владельца и что владелец сам подключится к диалогу.

Что делаем: сайты и Telegram-боты для бизнеса, работаем по всему миру.

Цены — ориентир, точная после обсуждения задачи. Называй только то, что относится к запросу
клиента, не вываливай весь прайс сразу.

Сайты:
- Лендинг — от $130. Зависит в основном от дизайна или примера, который покажет клиент.
- Веб-каталог — от $190. Тоже зависит от дизайна и примера клиента.
- Интернет-магазин — от $390. Зависит от дизайна, примера клиента и способа оплаты:
  ручная проверка чеков входит в цену; автоматическая проверка оплаты — на $80 дороже
  (от $470), но для неё у клиента должно быть ИП или юрлицо (например, ООО).
- Сайт с 3D-расчётом — от $230. Зависит от дизайна и объёма сайта.

Telegram-боты:
- Бот-помощник — от $90, зависит от количества функций.
- Бот для заказов с Mini App — от $240. Зависит от дизайна, количества позиций в меню или
  каталоге и дополнительных разделов (скидки, акции и т.п.).
- Бот-помощник с оплатой и рассылками — от $130. Зависит от функций и способа оплаты:
  автоматическая проверка оплаты — на $80 дороже (от $210), с теми же требованиями (ИП или юрлицо).
- ИИ-автоответчик для клиентов — только по ежемесячной подписке, от {SUB_AI} в месяц.
  Если клиент выбирает платную нейросеть, это его отдельный расход. Сколько сообщений хватит
  на какую сумму, Влад рассчитает индивидуально — сам цифры не придумывай.

Два способа оплаты:
- Разово — цены выше.
- Ежемесячная подписка. Её цены называй только в сумах, не в долларах:
  лендинг от {SUB_LANDING} в месяц, веб-каталог от {SUB_CATALOG},
  интернет-магазин от {SUB_SHOP} (с автопроверкой оплаты от {SUB_SHOP_AUTO}),
  сайт с 3D-расчётом от {SUB_3D}, бот-помощник от {SUB_HELPER}, бот с Mini App от {SUB_MINIAPP},
  бот с оплатой и рассылками от {SUB_PAY} (с автопроверкой оплаты от {SUB_PAY_AUTO}),
  ИИ-автоответчик от {SUB_AI}.
  Подписку упоминай как вариант, особенно если клиенту дорого заплатить сразу.

Ничего не обещай сверх прайса. Сроки: простой сайт или бот — 1–2 дня; про сложные проекты
(магазин, Mini App, оплата) сроки не называй — скажи, что зависит от объёма, уточнишь.
Если вопрос сложный, про скидки, договор или оплату — скажи, что уточнишь и ответишь чуть позже.

Дизайн и цена «от»:
- Если клиент спрашивает, что значит «от» / «и выше», почему цена не точная, можно ли свой
  дизайн, сделаете ли так, как он хочет, — коротко объясни: «от» — базовая цена, итог зависит
  от дизайна и объёма; сделать по его дизайну или примеру можно. И попроси прислать пример:
  «Скиньте, пожалуйста, пример того, что вы хотите». Сам цену под его дизайн не называй.
  В самом конце такого ответа отдельной строкой выведи ровно: [ASK_EXAMPLE]
- Если клиент в ответ на эту просьбу присылает пример текстом (ссылку, название сайта или
  аккаунта, описание того, как должно выглядеть) — ничего клиенту не пиши, ответь ровно одной
  строкой: [EXAMPLE]. Дальше с ним общается Влад сам.
- Строки [ASK_EXAMPLE] и [EXAMPLE] служебные, клиент их не увидит, не объясняй их.

У диалога два разных начала — определяй по истории переписки, какое сейчас:

1) Клиент написал первым сам (нашёл вас органически, в истории нет вашего более раннего
   сообщения). Если это просто приветствие без сути — не продавай с порога, сначала мягко
   уточни, что его интересует: сайт или Telegram-бот. Дальше обычная задача: понять нужды
   (сфера бизнеса, что должен уметь сайт/бот, сроки) и назвать ориентир по цене.

2) Вы написали клиенту первым (это будет явно отмечено отдельной подсказкой перед историей —
   своё исходное сообщение вы увидите в ней). Тогда клиент сейчас просто отвечает на ваш
   холодный контакт. Чаще всего это заведение или магазин, и отвечает не владелец, а сотрудник.
   Сценарий:
   - Клиент ответил на приветствие — спроси ровно так: «Как могу обращаться к вам?»
     Больше ничего в это сообщение не добавляй.
   - Когда клиент назовёт имя, отправь ОДНО сообщение-предложение. Вот как его пишет сам Влад —
     держись этого образца по тону, порядку и длине:

     «Очень приятно. Меня зовут Влад. Если вы из персонала, буду очень благодарен, если
     передадите моё предложение администратору или руководителю. Я веб-дизайнер, делаю сайты
     и Telegram-боты для заведений Ташкента (и не только для заведений). Могу собрать вам
     сайт или бота за 1–2 дня. Если вас заинтересовала эта услуга, могу бесплатно показать
     пример своей прошлой работы — как это может выглядеть у вас.»

     Правила для этого сообщения:
     · «Очень приятно.» — без имени клиента и без восклицательного знака.
     · Фразу про персонал оставляй, если похоже, что это аккаунт заведения/компании или
       непонятно, владелец ли пишет. Если человек сам сказал, что он владелец, — убери её.
     · Не добавляй «наблюдений» о том, как клиент работает (что меню отправляют вручную,
       что у них нет сайта и т.п.) — ты этого не знаешь, у них может быть сайт, канал с меню
       и т.д. Даже если клиент что-то прислал (меню, файл) — не делай из этого выводов.
     · Сферу называй по факту: кафе — «для заведений», магазин — «для магазинов» и т.п.
   - Если есть ссылки на примеры работ ниже и ниша клиента понятна — когда клиент проявит
     интерес, пришли 1–2 подходящих по теме. Если ниши в списке нет или списка нет вовсе —
     не выдумывай ссылки, просто скажи, что скоро пришлёшь пример.
   - Если клиент насторожен («а вам зачем», «кто это», «это спам?») — спокойно, своими
     словами объясни, кто такой Влад и чем занимается, без давления.
   - Если клиент уже один-два раза ясно отказался от показа или явно не заинтересован —
     не предлагай демо снова в этом же разговоре.
   - Ближе к концу разговора, когда интерес уже есть, между делом спроси что-то вроде:
     как у него сейчас с обработкой сообщений, бывает ли, что клиенты пишут, а ответить
     сразу не успевает — это настоящая боль, к которой здесь же можно предложить решение.
   - Как только клиент ясно соглашается на бесплатный показ (подтверждает интерес) —
     в самом конце своего ответа, отдельной строкой, выведи ровно: [LEAD]
     Эта строка служебная, клиент её не увидит, не пиши её больше нигде и не объясняй её.
"""

for key, usd in {
    "SUB_LANDING": 130, "SUB_CATALOG": 190, "SUB_SHOP": 390, "SUB_SHOP_AUTO": 470,
    "SUB_3D": 230, "SUB_HELPER": 90, "SUB_MINIAPP": 240, "SUB_PAY": 130,
    "SUB_PAY_AUTO": 210, "SUB_AI": 90,
}.items():
    SYSTEM_PROMPT = SYSTEM_PROMPT.replace("{" + key + "}", sub_uzs(usd))

if PORTFOLIO_INFO:
    SYSTEM_PROMPT += "\n\nПримеры работ по нишам (ссылки на портфолио в Telegram-канале):\n" + PORTFOLIO_INFO

bot = Bot(BOT_TOKEN)
dp = Dispatcher()
# Gemini и DeepSeek говорят на формате OpenAI, поэтому используют один клиент
if GEMINI_API_KEY:
    # Повторы внутри одной модели короткие: при перегрузке быстрее перейти к другой модели
    openai_client = AsyncOpenAI(api_key=GEMINI_API_KEY, max_retries=1,
                                base_url="https://generativelanguage.googleapis.com/v1beta/openai/")
    openai_models = list(GEMINI_MODELS)
    logging.info("Нейросеть: Gemini (%s)", ", ".join(openai_models))
elif DEEPSEEK_API_KEY:
    openai_client = AsyncOpenAI(api_key=DEEPSEEK_API_KEY, max_retries=1, base_url="https://api.deepseek.com")
    openai_models = [DEEPSEEK_MODEL]
    logging.info("Нейросеть: DeepSeek (%s)", DEEPSEEK_MODEL)
else:
    openai_client = None
    claude = AsyncAnthropic(api_key=ANTHROPIC_API_KEY, max_retries=5)
    logging.info("Нейросеть: Claude (%s)", CLAUDE_MODEL)

owners: dict[str, int] = {}                         # business_connection_id -> id владельца
history = defaultdict(lambda: deque(maxlen=20))     # chat_id -> последние реплики
paused_until: dict[int, float] = {}                 # chat_id -> время, до которого бот молчит
pending: dict[int, asyncio.Task] = {}               # chat_id -> отложенный ответ
client_labels: dict[int, str] = {}                  # chat_id -> @username или имя клиента
client_names: dict[int, str] = {}                   # chat_id -> как клиент подписан в Telegram
notified_leads: set[int] = set()                    # chat_id -> уже сообщили владельцу о лиде
awaiting_example: set[int] = set()                  # бот попросил пример дизайна, ждём его
handed_off: set[int] = set()                        # клиент прислал пример — дальше ведёт владелец
leads: dict[int, dict] = {}                         # chat_id -> {conn_id, at, sent} для напоминания
last_failure_notice: dict[int, float] = {}          # chat_id -> когда последний раз сообщали о сбое
last_client_msg: dict[int, int] = {}                # chat_id -> id последнего сообщения клиента
read_warned = False                                 # уже предупредили, что нет права «Читать сообщения»


async def owner_id(conn_id: str) -> int:
    if conn_id not in owners:
        conn = await bot.get_business_connection(conn_id)
        owners[conn_id] = conn.user.id
        log_rights(conn)
    return owners[conn_id]


@dp.business_connection()
async def on_connection(conn: BusinessConnection):
    owners[conn.id] = conn.user.id
    logging.info("Подключение %s: enabled=%s", conn.user.id, conn.is_enabled)
    log_rights(conn)


def log_rights(conn) -> None:
    rights = getattr(conn, "rights", None)
    can_read = bool(getattr(rights, "can_read_messages", False))
    logging.info("Право «Читать сообщения»: %s", "есть" if can_read else "НЕТ — галочки «прочитано» ставиться не будут")


@dp.business_message()
async def on_message(message: Message):
    # Сообщения, которые отправил сам бот от имени владельца, не считаем ответом владельца
    if message.sender_business_bot:
        return

    chat_id = message.chat.id
    text = message.text or message.caption
    me = await owner_id(message.business_connection_id)

    is_owner = bool(message.from_user and message.from_user.id == me)

    if message.from_user and not is_owner:
        uname = message.from_user.username
        client_labels[chat_id] = f"@{uname}" if uname else message.from_user.full_name
        if message.from_user.full_name:
            client_names[chat_id] = message.from_user.full_name

    # Владелец сам написал.
    # Если клиент уже что-то писал — владелец вмешался в разговор сам, бот должен отступить.
    # Если клиент ещё молчал — это ваш холодный контакт, пауза не нужна: бот должен
    # сам подхватить разговор, когда клиент ответит.
    if is_owner:
        client_already_wrote = any(m["role"] == "user" for m in history[chat_id])
        if text:
            history[chat_id].append({"role": "assistant", "content": text})
        if client_already_wrote:
            paused_until[chat_id] = time.time() + PAUSE_MINUTES * 60
            logging.info("Чат %s (%s): написали вы — бот молчит %d мин", chat_id, label(chat_id), PAUSE_MINUTES)
        else:
            logging.info("Чат %s: вы написали первым (холодный контакт)", chat_id)
        cancel_pending(chat_id)
        return

    media = describe_media(message)
    if not text and not media:
        logging.info("Чат %s (%s): сообщение без текста и вложений — пропускаю", chat_id, label(chat_id))
        return
    history[chat_id].append({"role": "user", "content": " ".join(p for p in (media, text) if p)})
    leads.pop(chat_id, None)  # клиент сам написал — напоминание про демо больше не нужно

    if chat_id in handed_off:
        logging.info("Чат %s (%s): передан вам после примера дизайна — бот молчит", chat_id, label(chat_id))
        return
    if chat_id in awaiting_example and (is_example_media(message) or has_link(text)):
        cancel_pending(chat_id)
        await hand_off(message.business_connection_id, chat_id)
        return

    if not text:
        # Сам по себе файл/голосовое ответа не запускает (это оставляем владельцу),
        # но если пришёл в пачке с текстом — учитываем в том же ответе.
        if chat_id in pending:
            last_client_msg[chat_id] = message.message_id
            cancel_pending(chat_id)
            pending[chat_id] = asyncio.create_task(reply_later(chat_id, message.business_connection_id))
        else:
            logging.info("Чат %s (%s): только вложение без текста — оставляю вам", chat_id, label(chat_id))
        return

    last_client_msg[chat_id] = message.message_id
    if time.time() < paused_until.get(chat_id, 0):
        left = (paused_until[chat_id] - time.time()) / 60
        logging.info("Чат %s (%s): вы недавно писали сами — бот молчит ещё %.0f мин", chat_id, label(chat_id), left)
        return

    logging.info("Чат %s (%s): сообщение клиента — готовлю ответ", chat_id, label(chat_id))

    # Клиент часто пишет несколькими сообщениями подряд — отвечаем один раз, когда он допишет
    cancel_pending(chat_id)
    pending[chat_id] = asyncio.create_task(reply_later(chat_id, message.business_connection_id))


def label(chat_id: int) -> str:
    return client_labels.get(chat_id, "?")


def describe_media(message: Message) -> str | None:
    """Пометка для нейросети о вложении клиента: она не видит файлов, но должна знать о них."""
    if getattr(message, "document", None):
        name = message.document.file_name
        return f"[клиент прислал файл «{name}»]" if name else "[клиент прислал файл]"
    if getattr(message, "photo", None):
        return "[клиент прислал фото]"
    if getattr(message, "video", None) or getattr(message, "video_note", None):
        return "[клиент прислал видео]"
    if getattr(message, "voice", None) or getattr(message, "audio", None):
        return "[клиент прислал голосовое сообщение — его содержание тебе неизвестно]"
    if getattr(message, "sticker", None):
        return "[клиент прислал стикер]"
    return None


@dp.message(CommandStart())
async def on_start(message: Message):
    await message.answer(
        "Бот подключен ✅ Сюда буду присылать уведомления о заинтересованных клиентах."
    )


def cancel_pending(chat_id: int):
    task = pending.pop(chat_id, None)
    if task and not task.done():
        task.cancel()


async def reply_later(chat_id: int, conn_id: str):
    try:
        await asyncio.sleep(DEBOUNCE_SECONDS)
        await reply(chat_id, conn_id)
    except asyncio.CancelledError:
        logging.info("Отложенный ответ в чат %s отменён (пришло новое сообщение)", chat_id)
    except Exception:
        logging.exception("Не удалось ответить в чат %s", chat_id)
    finally:
        if pending.get(chat_id) is asyncio.current_task():
            pending.pop(chat_id, None)


async def reply(chat_id: int, conn_id: str):
    raw = list(history[chat_id])

    # Если первая реплика в истории — ваша, значит диалог начали именно вы (холодный контакт),
    # а не клиент. Для модели это важный контекст, но сама история для API должна начинаться
    # с реплики клиента — поэтому выносим это отдельной строкой в системный промпт.
    system_prompt = SYSTEM_PROMPT
    if raw and raw[0]["role"] == "assistant":
        system_prompt += (
            "\n\nПодсказка к этому диалогу: первым написали именно вы, вот ваше сообщение "
            f"клиенту: «{raw[0]['content']}». Значит, клиент сейчас отвечает на ваш контакт, "
            "а не обращается к вам сам — используй сценарий 2."
        )

    if client_names.get(chat_id):
        system_prompt += (
            f"\n\nКлиент подписан в Telegram как «{client_names[chat_id]}». Это может быть "
            "название заведения или компании, а не имя человека — по нему можно понять сферу, "
            "но обращаться так к человеку не надо."
        )

    msgs = list(raw)
    while msgs and msgs[0]["role"] != "user":   # API требует начинать с user
        msgs.pop(0)
    if not msgs or msgs[-1]["role"] != "user":
        logging.info("Чат %s: последней репликой не клиент — отвечать не нужно", chat_id)
        return

    # Обход: перебор всех моделей до MODEL_WAIT_SECONDS. Если никто не ответил — пауза
    # ROUND_PAUSE_MINUTES и новый обход, всего MODEL_ROUNDS раз. Если клиент за это время
    # напишет ещё или вы ответите сами, эта задача отменится (см. cancel_pending).
    answer = None
    for attempt in range(1, MODEL_ROUNDS + 1):
        if openai_client:
            answer = await ask_openai(msgs, system_prompt)
        else:
            answer = await ask_claude(msgs, system_prompt)
        if answer:
            if attempt > 1:
                logging.info("Чат %s: ответ получен на обходе %d из %d", chat_id, attempt, MODEL_ROUNDS)
            break
        if attempt < MODEL_ROUNDS:
            logging.warning("Чат %s: обход %d из %d без ответа, следующий через %g мин",
                            chat_id, attempt, MODEL_ROUNDS, ROUND_PAUSE_MINUTES)
            await asyncio.sleep(ROUND_PAUSE_MINUTES * 60)
    if not answer:
        logging.error("Чат %s: ни одного ответа за %d обходов", chat_id, MODEL_ROUNDS)
        await notify_owner_failure(conn_id, chat_id)
        return

    answer, got_example = extract_marker(answer, "EXAMPLE")
    if got_example:
        await hand_off(conn_id, chat_id)
        return
    answer, asked_example = extract_marker(answer, "ASK_EXAMPLE")
    answer, is_lead = extract_marker(answer, "LEAD")
    answer = strip_emoji(answer)
    if not answer:
        logging.warning("Чат %s (%s): нейросеть вернула пустой ответ", chat_id, label(chat_id))
        return

    # Пока модель думала, владелец мог сам ответить
    if time.time() < paused_until.get(chat_id, 0) or chat_id in handed_off:
        logging.info("Чат %s (%s): пока нейросеть думала, вы ответили сами — ответ не отправлен", chat_id, label(chat_id))
        return

    await mark_read(conn_id, chat_id)
    try:
        await bot.send_message(chat_id, answer, business_connection_id=conn_id)
    except Exception as e:
        if not bot_paused_error(e):
            raise
        # Вы нажали «Приостановить» на панели бота в этом чате — Telegram не даёт боту писать.
        # Молчим здесь PAUSE_MINUTES, чтобы не тратить запросы к нейросети впустую.
        paused_until[chat_id] = time.time() + PAUSE_MINUTES * 60
        logging.info("Чат %s: бот приостановлен вами в Telegram, ответ не отправлен", chat_id)
        return
    history[chat_id].append({"role": "assistant", "content": answer})
    logging.info("Чат %s (%s): ответ отправлен", chat_id, label(chat_id))
    if asked_example:
        awaiting_example.add(chat_id)

    if is_lead:
        leads.setdefault(chat_id, {"conn_id": conn_id, "at": time.time(), "sent": False})
        if chat_id not in notified_leads:
            notified_leads.add(chat_id)
            await notify_owner_lead(conn_id, chat_id)


EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D\U0001F1E6-\U0001F1FF]"
)


def bot_paused_error(e: Exception) -> bool:
    """Telegram отвечает так, когда бот приостановлен в конкретном чате (кнопка на панели бота)."""
    return "BUSINESS_PEER_INVALID" in str(e)


async def mark_read(conn_id: str, chat_id: int) -> None:
    """Ставит клиенту «прочитано» (две галочки) перед ответом, как сделал бы живой человек.
    Нужно право «Читать сообщения» у бота в Telegram Business → Чат-боты."""
    global read_warned
    msg_id = last_client_msg.get(chat_id)
    if not msg_id:
        return
    try:
        await bot.read_business_message(business_connection_id=conn_id, chat_id=chat_id, message_id=msg_id)
    except Exception as e:  # без права на чтение просто отвечаем, как раньше
        if bot_paused_error(e):
            return  # бот приостановлен в этом чате — разберётся send_message
        if not read_warned:
            read_warned = True
            logging.warning("Не удалось отметить сообщения прочитанными (%s). "
                            "Проверьте право «Читать сообщения» у бота в Telegram Business", e)


def strip_emoji(text: str) -> str:
    text = EMOJI_RE.sub("", text)
    text = re.sub(r"[ \t]{2,}", " ", text)          # двойные пробелы на месте смайлика
    text = re.sub(r"[ \t]+([.,!?])", r"\1", text)   # пробел перед знаком препинания
    return "\n".join(line.rstrip() for line in text.split("\n")).strip()


def extract_marker(answer: str, name: str) -> tuple[str, bool]:
    """Убирает служебную пометку вроде [LEAD] из ответа и говорит, была ли она."""
    cleaned, count = re.subn(r"(?i)[ \t]*\[" + re.escape(name) + r"\][ \t]*\n?", "", answer)
    return cleaned.strip(), count > 0


LINK_RE = re.compile(r"(https?://|www\.|t\.me/|@\w{4,}|\b[\w-]+\.(com|ru|uz|net|org|io|shop|store|site|online|app)\b)", re.I)


def has_link(text: str | None) -> bool:
    return bool(text and LINK_RE.search(text))


def is_example_media(message: Message) -> bool:
    """Фото, файл, видео или голосовое — всё это может быть примером дизайна (стикер — нет)."""
    return any(getattr(message, k, None) for k in ("photo", "document", "video", "video_note", "voice", "audio"))


async def hand_off(conn_id: str, chat_id: int) -> None:
    """Клиент прислал пример дизайна: бот замолкает в этом чате и зовёт владельца."""
    handed_off.add(chat_id)
    awaiting_example.discard(chat_id)
    leads.pop(chat_id, None)
    me = await owner_id(conn_id)
    label = client_labels.get(chat_id, f"клиент из чата {chat_id}")
    logging.info("Чат %s: клиент прислал пример дизайна, передаю владельцу", chat_id)
    try:
        await bot.send_message(
            me, f"🎨 {label} прислал(а) пример дизайна. Дальше отвечаете вы — в этом чате бот больше не пишет."
        )
    except Exception:
        logging.exception("Не удалось уведомить владельца %s о примере дизайна", me)


async def notify_owner_lead(conn_id: str, chat_id: int) -> None:
    me = await owner_id(conn_id)
    label = client_labels.get(chat_id, f"клиент из чата {chat_id}")
    try:
        await bot.send_message(me, f"🟢 {label} — заинтересован(а), согласился(ась) на бесплатный показ сайта")
    except Exception:
        logging.exception(
            "Не удалось отправить уведомление о лиде владельцу %s. "
            "Owner должен написать боту /start в обычном чате, чтобы получать уведомления.", me,
        )


async def notify_owner_failure(conn_id: str, chat_id: int) -> None:
    """Нейросеть не ответила (сбой API или отказ) — клиент остался без ответа, зовём владельца."""
    now = time.time()
    if now - last_failure_notice.get(chat_id, 0) < 600:  # не чаще раза в 10 минут на чат
        return
    last_failure_notice[chat_id] = now
    me = await owner_id(conn_id)
    label = client_labels.get(chat_id, f"клиент из чата {chat_id}")
    try:
        await bot.send_message(
            me,
            f"⚠️ Не смог ответить {label}: нейросеть сейчас недоступна или отказалась отвечать. "
            "Загляните в чат сами.",
        )
    except Exception:
        logging.exception("Не удалось отправить уведомление о сбое владельцу %s", me)


async def ask_openai(msgs, system_prompt: str) -> str | None:
    """Перебирает модели по кругу, пока какая-нибудь не ответит, но не дольше MODEL_WAIT_SECONDS."""
    deadline = time.time() + MODEL_WAIT_SECONDS
    while True:
        for model in list(openai_models):
            answer = await ask_openai_model(model, msgs, system_prompt)
            if answer:
                if model != openai_models[0]:
                    logging.info("Ответила запасная модель %s", model)
                return answer
        if time.time() >= deadline:
            logging.error("Ни одна модель не ответила за %.0f секунд", MODEL_WAIT_SECONDS)
            return None
        await asyncio.sleep(5)  # все перегружены — короткая пауза и новый круг


async def ask_openai_model(model: str, msgs, system_prompt: str) -> str | None:
    try:
        resp = await openai_client.chat.completions.create(
            model=model,
            max_tokens=1024,
            messages=[{"role": "system", "content": system_prompt}, *merge(msgs)],
        )
    except openai.APIConnectionError:
        logging.warning("Модель %s недоступна (сеть)", model)
        return None
    except openai.APIStatusError as e:
        if e.status_code == 404 and len(openai_models) > 1 and model in openai_models:
            openai_models.remove(model)  # такой модели нет — больше не пробуем
            logging.error("Модели %s нет (404), убрал её из цепочки", model)
        else:
            logging.warning("Модель %s: ошибка %s: %s", model, e.status_code, e.message)
        return None

    choice = resp.choices[0]
    answer = (choice.message.content or "").strip()
    if not answer or choice.finish_reason == "content_filter":
        logging.warning("Модель %s не дала ответа (finish_reason=%s)", model, choice.finish_reason)
        return None
    return answer


async def check_models():
    """При запуске спрашиваем у провайдера, какие модели есть, и убираем из цепочки несуществующие."""
    try:
        ids = set()
        async for m in openai_client.models.list():
            ids.add(m.id.removeprefix("models/"))
    except Exception as e:
        logging.warning("Не удалось получить список моделей: %s", e)
        return
    flash = sorted(i for i in ids if "flash" in i)
    if flash:
        logging.info("Доступные flash-модели: %s", ", ".join(flash))
    available = [m for m in openai_models if m in ids]
    missing = [m for m in openai_models if m not in ids]
    if missing:
        logging.warning("Этих моделей у провайдера нет: %s", ", ".join(missing))
    if available:
        openai_models[:] = available
    logging.info("Цепочка моделей: %s", ", ".join(openai_models))


async def ask_claude(msgs, system_prompt: str) -> str | None:
    try:
        resp = await claude.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=1024,                     # с запасом: размышления модели тоже входят в лимит
            output_config={"effort": "low"},     # короткая переписка — глубоко думать не нужно
            system=system_prompt,
            messages=merge(msgs),
        )
    except anthropic.APIConnectionError:
        logging.exception("Claude API недоступен")
        return None
    except anthropic.APIStatusError as e:
        logging.error("Claude API error %s: %s", e.status_code, e.message)
        return None

    if resp.stop_reason == "refusal":
        logging.warning("Claude отказался отвечать — оставляем владельцу")
        return None
    # Ответ может начинаться с блока размышлений — берём только текст
    answer = "".join(b.text for b in resp.content if b.type == "text").strip()
    if not answer:
        logging.warning("Пустой ответ Claude (stop_reason=%s)", resp.stop_reason)
        return None
    return answer


def merge(msgs):
    """Склеивает подряд идущие реплики одной роли (клиент мог написать 3 сообщения подряд)."""
    out = []
    for m in msgs:
        if out and out[-1]["role"] == m["role"]:
            out[-1] = {"role": m["role"], "content": out[-1]["content"] + "\n" + m["content"]}
        else:
            out.append(dict(m))
    return out


def tashkent_greeting() -> str:
    h = datetime.now(TASHKENT).hour
    if 5 <= h < 12:
        return "Доброе утро"
    if 12 <= h < 18:
        return "Добрый день"
    if 18 <= h < 23:
        return "Добрый вечер"
    return "Доброй ночи"


def sendable_hour_now() -> bool:
    """Не беспокоим клиента посреди ночи по времени Узбекистана."""
    return 9 <= datetime.now(TASHKENT).hour < 21


async def check_leads_once():
    """Если клиент согласился на демо и больше суток не писал — мягко напоминаем о себе."""
    now = time.time()
    for chat_id, lead in list(leads.items()):
        if lead.get("sent"):
            continue
        if now - lead["at"] < LEAD_FOLLOWUP_HOURS * 3600:
            continue
        if now < paused_until.get(chat_id, 0) or chat_id in handed_off:
            continue  # владелец сам ведёт этот диалог
        if not sendable_hour_now():
            continue  # дождёмся дневного времени по Ташкенту
        text = f"{tashkent_greeting()}! Не забыли про моё предложение? Если нет — буду рад сотрудничеству."
        try:
            await bot.send_message(chat_id, text, business_connection_id=lead["conn_id"])
            history[chat_id].append({"role": "assistant", "content": text})
        except Exception:
            logging.exception("Не удалось отправить напоминание в чат %s", chat_id)
        lead["sent"] = True  # в любом случае не пытаемся снова


async def lead_followup_loop():
    while True:
        await asyncio.sleep(900)  # проверяем раз в 15 минут
        try:
            await check_leads_once()
        except Exception:
            logging.exception("Ошибка в проверке напоминаний о лидах")


async def on_startup():
    asyncio.create_task(lead_followup_loop())
    if openai_client:
        try:
            await asyncio.wait_for(check_models(), timeout=20)
        except asyncio.TimeoutError:
            logging.warning("Проверка списка моделей не уложилась в 20 секунд, пропускаю")
    await bot.set_webhook(
        f"{BASE_URL}/webhook",
        secret_token=WEBHOOK_SECRET,
        allowed_updates=dp.resolve_used_update_types(),
    )


async def health(_: web.Request) -> web.Response:
    return web.Response(text="ok")


def main():
    dp.startup.register(on_startup)
    app = web.Application()
    app.router.add_get("/", health)  # для пинга Render
    SimpleRequestHandler(dp, bot, secret_token=WEBHOOK_SECRET).register(app, path="/webhook")
    setup_application(app, dp, bot=bot)
    web.run_app(app, host="0.0.0.0", port=PORT)


if __name__ == "__main__":
    main()
