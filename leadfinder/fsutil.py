"""Общее для файлов состояния: запись без порчи, копия раз в день, замок от второго запуска."""
from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path

log = logging.getLogger("leadfinder")


def write_text_atomic(path: Path, text: str) -> None:
    """Пишет файл целиком или никак: если ноутбук выключить посреди записи, старый файл уцелеет."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    replace_retrying(tmp, path)
    if os.getenv("LF_EPOCH"):
        from cloud_store import checkpoint
        checkpoint(path)


def replace_retrying(src: Path, dst: Path, attempts: int = 20, pause: float = 0.5) -> None:
    """os.replace, который переживает Windows: пока файл открыт другой программой (антивирус, поиск
    Windows, чтение из другого скрипта), заменить его нельзя. Ждём до 10 секунд, а не падаем."""
    for i in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(pause)


def quarantine(path: Path) -> None:
    """Отодвигает повреждённый файл, чтобы программа не спотыкалась о него вечно."""
    bad = path.with_name(f"{path.name}.broken-{datetime.now():%Y%m%d-%H%M%S}")
    try:
        os.replace(path, bad)
        log.warning("Файл %s повреждён, отложил его как %s", path.name, bad.name)
    except OSError:
        pass


def read_queue(path: Path) -> list:
    """Очередь неотправленных сообщений: список из файла, пустой, если файла нет или он испорчен."""
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        data = None
    if isinstance(data, list):
        return data
    quarantine(path)
    return []


def backup_daily(path: Path, keep: int = 14) -> None:
    """Одна копия файла в день в папке backup рядом с ним, храним последние keep."""
    if not path.exists():
        return
    folder = path.parent / "backup"
    copy = folder / f"{path.stem}-{datetime.now():%Y-%m-%d}{path.suffix}"
    if copy.exists():
        return
    try:
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, copy)
        for old in sorted(folder.glob(f"{path.stem}-*{path.suffix}"))[:-keep]:
            old.unlink()
    except OSError as e:
        log.warning("Не удалось сделать копию %s (%s)", path.name, type(e).__name__)


def acquire_lock(path: Path):
    """Замок на всё время работы программы. None: его уже держит другая."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(path, "a+")
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return None
    return fh
