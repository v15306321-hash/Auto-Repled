"""Telegram-native formatted messages. Never interpret owner text as markup."""
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import MessageEntity


def units(text):
    return len(text.encode("utf-16-le")) // 2


def capture(message, old, *, case=False):
    if message.media_group_id:
        raise ValueError("Пришлите одно фото или видео без альбома.")
    doc = dict(old)
    if message.photo:
        doc.update(kind="photo", file=message.photo[-1].file_id)
    elif message.video:
        doc.update(kind="video", file=message.video.file_id)
    elif not message.text:
        raise ValueError("Подойдут текст, фотография или видео.")
    text = message.text or message.caption
    if text:
        if not text.strip():
            raise ValueError("Нужен непустой текст.")
        entities = message.entities if message.text else message.caption_entities
        doc["text"] = text
        doc["entities"] = [e.model_dump(mode="json", exclude_none=True)
                           for e in entities or () if e.type != "bot_command"]
    if case and "text" in doc and units(doc["text"]) > 1000:
        raise ValueError("Оставьте до 1000 знаков для подписи. Номер кейса добавляется автоматически.")
    if doc.get("kind") and units(doc.get("text","")) > 1024:
        raise ValueError("Для фото или видео сократите подпись до 1024 знаков.")
    return doc


def rich(doc, default, number=None):
    if "text" not in doc:
        return default, None
    prefix = f"Кейс №{number}\n\n" if number is not None else ""
    entities = [MessageEntity(type="bold", offset=0, length=units(prefix.rstrip()))] if prefix else []
    for data in doc.get("entities", []):
        ent = MessageEntity.model_validate(data)
        entities.append(ent.model_copy(update={"offset": ent.offset + units(prefix)}))
    return prefix+doc["text"], entities


async def send(bot, chat, doc, default, markup=None, number=None, fallback_video=None):
    text, entities = rich(doc, default, number)
    kind = doc.get("kind") or ("video" if fallback_video else None)
    file = doc.get("file") or fallback_video
    if kind not in (None,"photo","video"):
        raise ValueError("Недопустимый тип вложения.")
    async def deliver(parts, keyboard):
        opts = dict(parse_mode="HTML" if parts is None else None, reply_markup=keyboard)
        if kind:
            opts.update(caption=text, caption_entities=parts)
            if kind=="photo":
                return await bot.send_photo(chat, file, **opts)
            return await bot.send_video(chat, file, supports_streaming=True, **opts)
        return await bot.send_message(chat, text, entities=parts, disable_web_page_preview=True, **opts)
    try:
        return await deliver(entities, markup)
    except TelegramBadRequest as exc:
        # Only an explicit API rejection can be retried safely.
        if "emoji" not in str(exc).lower():
            raise
        if entities:
            entities = [e for e in entities if e.type != "custom_emoji"]
        if markup:
            markup = markup.model_copy(update={"inline_keyboard": [
                [b.model_copy(update={"icon_custom_emoji_id": None}) for b in row]
                for row in markup.inline_keyboard]})
        return await deliver(entities, markup)
