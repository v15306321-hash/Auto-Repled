"""Уведомление в «Избранное», если поиск или рассылка зависли или упали.

Сторож работает отдельным потоком: даже если основной код застрял на запросе к Telegram, он это заметит.
Пока интернета нет, сообщение лежит в data/alerts_pending.json и уходит, когда связь вернётся.
Если выключить ноутбук или закрыть окно, сторож выключится вместе с программой и ничего не пришлёт.
"""
from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from fsutil import read_queue, write_text_atomic

log = logging.getLogger("leadfinder")
STALE_SECONDS = 600                # столько без единого шага считаем зависанием
CHECK_SECONDS = 60

_current: "Watch | None" = None


def beat() -> None:
    """Отметка «программа жива». Без сторожа (тесты, разовые команды) ничего не делает."""
    if _current:
        _current.beat()


class Watch:
    def __init__(self, name: str, send, pending: Path, stale: float = STALE_SECONDS, clock=time.monotonic):
        self.name, self.send, self.pending = name, send, pending
        self.stale, self.clock = stale, clock
        self.last = clock()
        self.alerted = False

    def beat(self) -> None:
        self.last = self.clock()
        self.alerted = False

    def queue(self, text: str) -> None:
        """Ставит сообщение в очередь на отправку и пробует отправить сразу."""
        stamp = datetime.now().strftime("%d.%m %H:%M")
        self._store(self._load() + [f"⚠️ {stamp}: {text}"])
        self.flush()

    def check(self) -> None:
        if not self.alerted and self.clock() - self.last > self.stale:
            self.alerted = True
            minutes = int((self.clock() - self.last) // 60)
            self.queue(f"{self.name} завис: нет движения уже {minutes} мин.")
        else:
            self.flush()

    def flush(self) -> bool:
        messages = self._load()
        if not messages:
            return True
        try:
            self.send("\n".join(messages))
        except Exception as e:                        # нет связи: попробуем на следующей проверке
            log.warning("Не удалось отправить уведомление (%s), повторю", type(e).__name__)
            return False
        self._store([])
        return True

    def _load(self) -> list[str]:
        return read_queue(self.pending)

    def _store(self, messages: list[str]) -> None:
        write_text_atomic(self.pending, json.dumps(messages, ensure_ascii=False))


def notify(text: str) -> None:
    """Сообщение в «Избранное» из работающего поиска или рассылки. Без сторожа ничего не делает."""
    if _current:
        _current.queue(text)


def _auth_key(path: Path):
    try:
        db = sqlite3.connect(path, timeout=10)
        try:
            row = db.execute("select auth_key from sessions").fetchone()
        finally:
            db.close()
    except sqlite3.Error:
        return None
    return row[0] if row else None


def refresh_copy(src: Path, copy: Path) -> None:
    """Копия входа для сторожа. Делается заново, если в основной аккаунт вошли заново: со старой
    копией уведомления молча перестали бы уходить."""
    if not src.exists():
        return
    key = _auth_key(src)
    if copy.exists() and (key is None or key == _auth_key(copy)):
        return
    source, target = sqlite3.connect(src), sqlite3.connect(copy)
    try:
        with target:
            source.backup(target)
    finally:
        source.close()
        target.close()


def send_to_saved(text: str) -> None:
    """Пишет в «Избранное» основного аккаунта через отдельную копию его входа."""
    import finder

    refresh_copy(finder.DATA / "leadfinder.session", finder.DATA / "watchdog.session")

    async def go() -> None:
        client = finder.make_client("watchdog")
        await client.connect()
        try:
            if not await client.is_user_authorized():
                raise RuntimeError("вход основного аккаунта больше не действует")
            await client.send_message("me", text)
        finally:
            await client.disconnect()

    async def limited() -> None:
        await asyncio.wait_for(go(), 90)

    asyncio.run(limited())


@contextmanager
def watch(name: str, data: Path, send=send_to_saved, retry_minutes: int = 60):
    """Следит за блоком кода: зависание и падение уходят в «Избранное». Ctrl+C не считается."""
    global _current
    w = Watch(name, send, data / f"alerts_pending_{len(name)}.json")
    stop = threading.Event()

    def loop() -> None:
        w.flush()
        while not stop.wait(CHECK_SECONDS):
            w.check()

    thread = threading.Thread(target=loop, daemon=True)
    _current = w
    thread.start()
    try:
        yield w
    except Exception as e:
        stop.set()
        thread.join(120)
        w.queue(f"{name} остановился с ошибкой: {type(e).__name__}.")
        for _ in range(retry_minutes):
            if w.flush():
                break
            time.sleep(60)
        raise
    finally:
        stop.set()
        _current = None
