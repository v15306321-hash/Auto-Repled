"""
Avenue Digital — бизнес-бот: отвечает клиентам в личке от имени владельца через нейросеть.
Нейросеть: Gemini (GEMINI_API_KEY), DeepSeek (DEEPSEEK_API_KEY) или Claude (ANTHROPIC_API_KEY), что задано первым.
Стек: aiogram 3 + openai/anthropic SDK, вебхук (под Render Web Service).
"""
import os
import time
import hashlib
import asyncio
import logging
from collections import defaultdict, deque

import anthropic
import openai
from aiohttp import web
from aiogram import Bot, Dispatcher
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
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-haiku-5-5")
PAUSE_MINUTES = int(os.environ.get("PAUSE_MINUTES", "30"))  # молчать, если владелец сам ответил
DEBOUNCE_SECONDS = float(os.environ.get("DEBOUNCE_SECONDS", "4"))  # ждать, пока клиент допишет
PORT = int(os.environ.get("PORT", "8080"))

SYSTEM_PROMPT = """Ты отвечаешь клиентам в Telegram от имени владельца студии Avenue Digital.
Пиши как живой человек: коротко, дружелюбно, на языке клиента (русский или узбекский), можно 1–2 эмодзи.
Не упоминай без повода, что ты ассистент. Если клиент прямо и всерьёз спросит, бот ли это,
честно скажи, что это помощник владельца и что владелец сам подключится к диалогу.

Что делаем: сайты и Telegram-боты для бизнеса, работаем по всему миру.
Цены (ориентир, точная — после обсуждения задачи):
- Сайт для бизнеса — от $230
- Telegram-бот — от $200
- Бот для заказов с Telegram Mini App — $500
Чем больше функций, тем дороже.

Задача: понять, что нужно клиенту (сфера бизнеса, что должен уметь сайт/бот, сроки),
назвать ориентир по цене и предложить обсудить детали.
Если вопрос сложный, про скидки, договор или оплату — скажи, что уточнишь и ответишь чуть позже.
Ничего не обещай сверх прайса и не выдумывай сроки."""

bot = Bot(BOT_TOKEN)
dp = Dispatcher()
# Gemini и DeepSeek говорят на формате OpenAI, поэтому используют один клиент
if GEMINI_API_KEY:
    openai_client = AsyncOpenAI(api_key=GEMINI_API_KEY,
                                base_url="https://generativelanguage.googleapis.com/v1beta/openai/")
    openai_model = GEMINI_MODEL
    logging.info("Нейросеть: Gemini (%s)", GEMINI_MODEL)
elif DEEPSEEK_API_KEY:
    openai_client = AsyncOpenAI(api_key=DEEPSEEK_API_KEY, base_url="https://api.deepseek.com")
    openai_model = DEEPSEEK_MODEL
    logging.info("Нейросеть: DeepSeek (%s)", DEEPSEEK_MODEL)
else:
    openai_client = None
    claude = AsyncAnthropic(api_key=ANTHROPIC_API_KEY)
    logging.info("Нейросеть: Claude (%s)", CLAUDE_MODEL)

owners: dict[str, int] = {}                         # business_connection_id -> id владельца
history = defaultdict(lambda: deque(maxlen=20))     # chat_id -> последние реплики
paused_until: dict[int, float] = {}                 # chat_id -> время, до которого бот молчит
pending: dict[int, asyncio.Task] = {}               # chat_id -> отложенный ответ


async def owner_id(conn_id: str) -> int:
    if conn_id not in owners:
        conn = await bot.get_business_connection(conn_id)
        owners[conn_id] = conn.user.id
    return owners[conn_id]


@dp.business_connection()
async def on_connection(conn: BusinessConnection):
    owners[conn.id] = conn.user.id
    logging.info("Подключение %s: enabled=%s", conn.user.id, conn.is_enabled)


@dp.business_message()
async def on_message(message: Message):
    # Сообщения, которые отправил сам бот от имени владельца, не считаем ответом владельца
    if message.sender_business_bot:
        return

    chat_id = message.chat.id
    text = message.text or message.caption
    me = await owner_id(message.business_connection_id)

    # Владелец сам написал — запоминаем и даём ему вести диалог
    if message.from_user and message.from_user.id == me:
        if text:
            history[chat_id].append({"role": "assistant", "content": text})
        paused_until[chat_id] = time.time() + PAUSE_MINUTES * 60
        cancel_pending(chat_id)
        return

    if not text:
        return  # голосовые/стикеры оставляем владельцу

    history[chat_id].append({"role": "user", "content": text})
    if time.time() < paused_until.get(chat_id, 0):
        return

    # Клиент часто пишет несколькими сообщениями подряд — отвечаем один раз, когда он допишет
    cancel_pending(chat_id)
    pending[chat_id] = asyncio.create_task(reply_later(chat_id, message.business_connection_id))


def cancel_pending(chat_id: int):
    task = pending.pop(chat_id, None)
    if task and not task.done():
        task.cancel()


async def reply_later(chat_id: int, conn_id: str):
    try:
        await asyncio.sleep(DEBOUNCE_SECONDS)
        await reply(chat_id, conn_id)
    except asyncio.CancelledError:
        pass
    except Exception:
        logging.exception("Не удалось ответить в чат %s", chat_id)
    finally:
        if pending.get(chat_id) is asyncio.current_task():
            pending.pop(chat_id, None)


async def reply(chat_id: int, conn_id: str):
    msgs = list(history[chat_id])
    while msgs and msgs[0]["role"] != "user":   # API требует начинать с user
        msgs.pop(0)
    if not msgs or msgs[-1]["role"] != "user":
        return

    answer = await ask_openai(msgs) if openai_client else await ask_claude(msgs)
    if not answer:
        return

    # Пока модель думала, владелец мог сам ответить
    if time.time() < paused_until.get(chat_id, 0):
        return

    await bot.send_message(chat_id, answer, business_connection_id=conn_id)
    history[chat_id].append({"role": "assistant", "content": answer})


async def ask_openai(msgs) -> str | None:
    try:
        resp = await openai_client.chat.completions.create(
            model=openai_model,
            max_tokens=1024,
            messages=[{"role": "system", "content": SYSTEM_PROMPT}, *merge(msgs)],
        )
    except openai.APIConnectionError:
        logging.exception("Модель недоступна (сеть)")
        return None
    except openai.APIStatusError as e:
        logging.error("Ошибка API %s: %s | %s", e.status_code, e.message, getattr(e, "body", ""))
        return None

    choice = resp.choices[0]
    answer = (choice.message.content or "").strip()
    if not answer or choice.finish_reason == "content_filter":
        logging.warning("Модель не дала ответа (finish_reason=%s)", choice.finish_reason)
        return None
    return answer


async def ask_claude(msgs) -> str | None:
    try:
        resp = await claude.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=1024,                     # с запасом: размышления модели тоже входят в лимит
            output_config={"effort": "low"},     # короткая переписка — глубоко думать не нужно
            system=SYSTEM_PROMPT,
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


async def on_startup():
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
