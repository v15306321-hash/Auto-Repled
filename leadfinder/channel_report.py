"""Private channel publication. No invite import and no fallback to a personal chat."""
import os
from datetime import datetime
from telethon import functions, types
from outreach_rules import TASHKENT

async def destination(client):
    code = os.environ["LF_REPORT_INVITE"].strip()
    result = await client(functions.messages.CheckChatInviteRequest(code))
    if not isinstance(result, types.ChatInviteAlready):
        raise PermissionError("Membership required")
    chat = result.chat
    if not isinstance(chat, types.Channel) or not chat.broadcast:
        raise ValueError("Expected broadcast channel")
    if not chat.creator and not getattr(chat.admin_rights, "post_messages", False):
        raise PermissionError("Posting permission required")
    return chat

def clock(value):
    return datetime.fromisoformat(value).astimezone(TASHKENT).strftime("%d.%m %H:%M")

def summary(data, day, users, phones):
    rows = data["rows"]
    if day != data.get("day") or not data.get("ended") or set(rows) != {"leadfinder","acc2","acc3","acc4"}:
        raise ValueError("No completed search for this date")
    done = sum(r["done"] for r in rows.values())
    total = sum(r["planned"] for r in rows.values())
    lines = [f"📊 Поиск за {day} · Ташкент", f'{clock(data["started"])} — {clock(data["ended"])}',
             ("Повторная проверка" if data["refresh"] else "Новые запросы") + f" · {done}/{total}"]
    if any(r["status"]=="budget" for r in rows.values()):
        lines.append("Дневной поиск закрыт досрочно. Оставлен резерв на отчёт и приветствия.")
    for name, r in rows.items():
        if r["status"] == "done" and r["done"] == r["planned"]:
            status = "готово" if r["planned"] else "нет запросов"
        elif r["status"] == "budget":
            status = "сокращено по бюджету" if r["done"] else "нет бюджета на новые запросы"
        elif r["status"] == "wait" and r["until"]:
            status = "пауза Telegram до " + clock(r["until"])
        else:
            raise ValueError("Unfinished account")
        times = f' · {clock(r["started"])} — {clock(r["ended"])}' if r.get("started") else ""
        lines.extend(["", f"{name} · {status}{times}",
                      f'Запросы {r["done"]}/{r["planned"]} · попыток {r["attempts"]}',
                      f'Новые каналы {r["channels"]} · профили {r["users"]}'])
    topic = data.get("topic")
    if topic:
        lines.append(f'Приоритет · {topic["city"]} · {topic["niche"]} · {topic["done"]}/{topic["limit"]}')
    if total > done:
        lines.append(f"Из-за ограничений пропущено запросов: {total-done}")
    lines.extend(["", f"Новых заведений в списке: {users+phones}",
                  f"С юзернеймом {users} · только телефон {phones}"])
    return "\n".join(lines)
