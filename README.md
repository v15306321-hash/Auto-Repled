# Avenue Digital — автоответчик в Telegram

Бот отвечает клиентам в личных сообщениях **от имени владельца** через Telegram Business и нейросеть: Gemini, DeepSeek или Claude.
Если владелец сам пишет в чат, бот замолкает в этом чате на `PAUSE_MINUTES` минут.

## Как это работает
- Клиент пишет вам в личку, Telegram передаёт сообщение боту (режим Business), бот отвечает от вашего имени.
- Если клиент пишет несколько сообщений подряд, бот ждёт `DEBOUNCE_SECONDS` и отвечает на всё одним сообщением.
- Голосовые и стикеры бот пропускает: на них отвечаете вы сами.
- История переписки хранится в памяти (последние 20 реплик на чат) и сбрасывается при перезапуске.

## Запуск
1. **@BotFather**: создайте бота, затем `Bot Settings → Business Mode → Turn on`.
2. **Render**: New → Blueprint → выберите этот репозиторий (настройки возьмутся из `render.yaml`).
   Укажите переменные:
   - `BOT_TOKEN`: токен от BotFather
   - `GEMINI_API_KEY`: ключ из Google AI Studio (aistudio.google.com)
     (или `DEEPSEEK_API_KEY` с platform.deepseek.com, или `ANTHROPIC_API_KEY` с console.anthropic.com)
   Если задано несколько ключей, бот выбирает в порядке: Gemini, DeepSeek, Claude.
3. **Telegram** (нужен Premium): `Настройки → Telegram для бизнеса → Чат-боты` → введите @username бота
   и разрешите ему отвечать на сообщения.

`BASE_URL` задавать не нужно: на Render бот берёт адрес из `RENDER_EXTERNAL_URL`.

## Переменные окружения
| Переменная | По умолчанию | Что делает |
|---|---|---|
| `BOT_TOKEN` | — | токен бота |
| `GEMINI_API_KEY` | — | ключ Gemini; если задан, бот отвечает через Gemini |
| `GEMINI_MODEL` | `gemini-2.5-flash` | модель Gemini |
| `DEEPSEEK_API_KEY` | — | ключ DeepSeek; используется, если нет ключа Gemini |
| `ANTHROPIC_API_KEY` | — | ключ Claude; используется, если нет ключей Gemini и DeepSeek |
| `DEEPSEEK_MODEL` | `deepseek-chat` | модель DeepSeek |
| `BASE_URL` | `RENDER_EXTERNAL_URL` | публичный адрес сервиса |
| `WEBHOOK_SECRET` | выводится из токена | секрет вебхука (`A-Z a-z 0-9 _ -`) |
| `CLAUDE_MODEL` | `claude-haiku-5-5` | модель Claude |
| `PAUSE_MINUTES` | `30` | сколько молчать после ответа владельца |
| `DEBOUNCE_SECONDS` | `4` | сколько ждать, пока клиент допишет |

## Тариф Render
На бесплатном тарифе сервис засыпает через 15 минут без запросов. Первое сообщение после простоя
его будит (до минуты задержки), а история диалогов при этом теряется. Чтобы бот отвечал сразу,
выберите тариф Starter.
