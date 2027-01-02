"""Автопилот: каждый новый день сам запускает поиск, список в канал и приветствия,
а между этими шагами держит включённой раскладку чатов и живые напоминания.

Запуск: python autopilot.py            (работает, пока ноутбук включён; лишний запуск сам закроется)
        python autopilot.py status     (что сделано сегодня)
        python autopilot.py stop       (остановить; сам не запустится, пока не скажете start)
        python autopilot.py start      (снять остановку)
        python autopilot.py --dry-run  (только показать, что бы он запустил, ничего не делая)

Что делает за день (время Ташкента, новый день начинается в 00:00):
  1. поиск       finder.py run на всех четырёх аккаунтах
  2. список      outreach.py plan: новые заведения и отчёт в канал
  3. приветствия outreach.py schedule: до 30 штук с основного аккаунта в отложенные сообщения
Каждый шаг идёт отдельным процессом. Упал или завис шаг: повтор через 10 минут, после трёх неудач
служебное уведомление. Незавершённый поиск блокирует публикацию. Пока идёт шаг, раскладка чатов выключена
(у неё и у шага один и тот же вход в Telegram), потом включается снова.
Тяжёлый поиск не начинается с 11:45 до 15:40: в это время раскладка отправляет живые напоминания.
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import outreach_rules as rules
from fsutil import acquire_lock, quarantine, read_queue, write_text_atomic

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
OUT = HERE / "out"
TZ = rules.TASHKENT
log = logging.getLogger("autopilot")

ACCOUNTS = "leadfinder,acc2,acc3,acc4"
DAILY_LIMIT = 30
TICK_SECONDS = 30
RETRY_MINUTES = 10
MAX_ATTEMPTS = 3
ORGANIZER_RESTART_SECONDS = 120
POLL_SECONDS = 5                                # как часто во время шага смотрим, не попросили ли остановиться
STOPPED = -2                                    # код шага, прерванного командой stop
PAUSE_FILE = "autopilot.paused"                 # пока он лежит, автопилот не запускается
OLD_STOP_FILE = "autopilot.stop"                # эту просьбу понимает ещё не перезапущенная прежняя версия
BUSY_FROM, BUSY_TO = (11, 45), (15, 40)         # в это время поиск не начинаем: идут напоминания

STAGES = [
    ("search", "поиск", ["finder.py", "run", "--sessions", ACCOUNTS], 10 * 3600),
    ("plan", "список в канал", ["outreach.py", "plan"], 3600),
    ("schedule", "приветствия", ["outreach.py", "schedule", "--accounts", "leadfinder", "--days", "1",
                                 "--daily-limit", str(DAILY_LIMIT), "--send"], 2 * 3600),
]
ORGANIZER = ["organize.py", "--accounts", ACCOUNTS, "--apply", "--every", "15"]


def now_tashkent() -> datetime:
    return datetime.now(TZ)


def in_busy_zone(now: datetime) -> bool:
    minutes = now.hour * 60 + now.minute
    return BUSY_FROM[0] * 60 + BUSY_FROM[1] <= minutes < BUSY_TO[0] * 60 + BUSY_TO[1]


# ---------------------------------------------------------------- состояние дня

class DayState:
    """data/autopilot.json: что уже сделано сегодня. Новый день начинает с чистого листа."""

    def __init__(self, path: Path):
        self.path = path
        self.day = ""
        self.stages: dict[str, dict] = {}
        self.summary_sent = False

    def load(self) -> "DayState":
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except ValueError:
                quarantine(self.path)           # испорченный файл не должен навсегда останавливать автопилот
                return self
            self.day = raw.get("day", "")
            self.stages = raw.get("stages", {})
            self.summary_sent = raw.get("summary_sent", False)
        return self

    def save(self) -> None:
        write_text_atomic(self.path, json.dumps(
            {"day": self.day, "stages": self.stages, "summary_sent": self.summary_sent}, ensure_ascii=False, indent=1))

    def start_day(self, day: str) -> bool:
        if self.day == day:
            return False
        self.day, self.stages, self.summary_sent = day, {}, False
        self.save()
        return True

    def status(self, name: str) -> str:
        st = self.stages.get(name, {}).get("status", "pending")
        return "pending" if st == "running" else st          # застрявший «running» после сбоя: делаем заново

    def attempts(self, name: str) -> int:
        return self.stages.get(name, {}).get("attempts", 0)

    def retry_at(self, name: str) -> datetime | None:
        raw = self.stages.get(name, {}).get("retry_at")
        return datetime.fromisoformat(raw) if raw else None

    def update(self, name: str, **fields) -> None:
        self.stages.setdefault(name, {}).update(fields)
        self.save()


# ---------------------------------------------------------------- процессы

def python_exe() -> str:
    """Обычный python.exe из того же окружения (pythonw не даёт собрать вывод)."""
    exe = Path(sys.executable)
    candidate = exe.with_name("python.exe")
    return str(candidate if candidate.exists() else exe)


def child_env() -> dict:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def run_command(args: list[str], timeout: float, log_path: Path, stop=lambda: False) -> tuple[int, str]:
    """Запускает шаг, пишет его вывод в файл. Возвращает (код, вывод). По таймауту убивает шаг (код -1),
    по команде stop тоже (код STOPPED)."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    with open(log_path, "wb") as fh:
        env = child_env()
        # Keep normal child output private. Only the cloud finder receives a
        # separate descriptor for aggregate progress, never for general logging.
        progress_fd = None
        if os.name == "posix" and args[:2] == ["finder.py", "run"] and env.get("LF_EPOCH"):
            try:
                progress_fd = os.dup(1)
                env["LF_PROGRESS_FD"] = str(progress_fd)
            except OSError:
                pass
        try:
            extra = {"pass_fds": (progress_fd,)} if progress_fd is not None else {}
            proc = subprocess.Popen([python_exe(), *args], cwd=HERE, stdout=fh, stderr=subprocess.STDOUT,
                                    env=env, creationflags=flags, **extra)
        finally:
            if progress_fd is not None:
                os.close(progress_fd)
        deadline = time.monotonic() + timeout
        while True:
            try:
                code = proc.wait(max(0.05, min(POLL_SECONDS, deadline - time.monotonic())))
                break
            except subprocess.TimeoutExpired:
                if stop():
                    kill_tree(proc)
                    code = STOPPED
                    break
                if time.monotonic() >= deadline:
                    kill_tree(proc)
                    code = -1
                    break
    return code, log_path.read_text(encoding="utf-8", errors="replace")


def external_running(cmd: list[str]) -> bool:
    """Идёт ли уже такой же шаг, запущенный не автопилотом (например, вручную из терминала)."""
    if os.name != "nt":
        return False
    ps = "Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | ForEach-Object { $_.CommandLine }"
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                             timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    return any(all(part in line for part in cmd[:2]) and "autopilot.py" not in line for line in out.splitlines())


def kill_tree(proc: subprocess.Popen) -> None:
    """На Windows у python из venv есть дочерний процесс: убиваем всё дерево."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
    else:
        proc.kill()
    try:
        proc.wait(30)
    except subprocess.TimeoutExpired:
        pass


class Organizer:
    """Раскладка чатов и живые напоминания: отдельный процесс, который автопилот включает и выключает."""

    def __init__(self, popen=None, clock=time.monotonic, busy=None):
        self.proc = None
        self.started = None
        self.popen = popen or self._popen
        self.clock = clock
        self.busy = busy or (lambda: False)                  # уже запущена чужая раскладка

    def _popen(self):
        fh = open(OUT / "autopilot_organize.log", "ab")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        return subprocess.Popen([python_exe(), *ORGANIZER], cwd=HERE, stdout=fh, stderr=subprocess.STDOUT,
                                env=child_env(), creationflags=flags)

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def ensure_running(self) -> None:
        if self.running():
            return
        if self.started is not None and self.clock() - self.started < ORGANIZER_RESTART_SECONDS:
            return                                           # упала сразу после запуска: не крутимся в цикле
        if self.busy():
            return                                           # раскладку уже запустили вручную: второй не нужен
        self.started = self.clock()
        self.proc = self.popen()
        log.info("Раскладка чатов включена")

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            kill_tree(self.proc)
            log.info("Раскладка чатов выключена на время шага")
        self.proc = None
        self.started = None


# ---------------------------------------------------------------- сообщения в «Избранное»

class Notifier:
    """Сообщения себе в «Избранное». Нет связи: лежат в data/autopilot_pending.json до следующей попытки."""

    def __init__(self, path: Path, send=None):
        self.path, self.send = path, send

    def _sender(self):
        if self.send:
            return self.send
        import alerts
        return alerts.send_to_saved

    def post(self, text: str) -> None:
        pending = read_queue(self.path)
        pending.append(text)
        write_text_atomic(self.path, json.dumps(pending, ensure_ascii=False))
        self.flush()

    def flush(self) -> None:
        pending = read_queue(self.path)
        if not pending:
            return
        try:
            self._sender()("\n\n".join(pending))
        except Exception as e:                                # нет связи: повторим на следующем круге
            log.warning("Не удалось написать в «Избранное» (%s), повторю", type(e).__name__)
            return
        write_text_atomic(self.path, "[]")


def grab(pattern: str, text: str) -> int | None:
    found = re.findall(pattern, text)
    return int(found[-1]) if found else None


def day_summary(state: DayState, outputs: dict[str, str]) -> str:
    lines = [f"🤖 Автопилот, {state.day}"]
    names = {key: label for key, label, _, _ in STAGES}
    for key, _label, _cmd, _t in STAGES:
        st = state.status(key)
        mark = {"done": "готово", "failed": "не получилось"}.get(st, "не запускался")
        extra = ""
        if key == "plan" and st == "done":
            n = grab(r"отправлено заведений: (\d+)", outputs.get(key, ""))
            extra = f": новых заведений в списке {n}" if n is not None else ""
        if key == "schedule" and st == "done":
            n = grab(r"Поставлено в отложенные: (\d+)", outputs.get(key, ""))
            extra = f": поставлено приветствий {n}" if n is not None else ""
            if "на паузе" in outputs.get(key, ""):
                extra += " (аккаунт на паузе после ограничения Telegram)"
        lines.append(f"• {names[key]}: {mark}{extra}")
    return "\n".join(lines)


# ---------------------------------------------------------------- сам автопилот

class Autopilot:
    def __init__(self, state: DayState, organizer, notifier, runner, clock=now_tashkent, dry_run=False, busy=None):
        self.state, self.organizer, self.notifier = state, organizer, notifier
        self.runner, self.clock, self.dry_run = runner, clock, dry_run
        self.busy = busy or (lambda cmd: False)              # идёт ли этот шаг, запущенный не нами
        self.outputs: dict[str, str] = {}

    def next_stage(self, now: datetime):
        for key, label, cmd, timeout in STAGES:
            if self.state.status(key) in ("done", "failed"):
                continue
            if key != "search" and self.state.status("search") != "done":
                return None
            wait = self.state.retry_at(key)
            if wait and now < wait:
                return None
            if key == "search" and in_busy_zone(now):
                return None
            return key, label, cmd, timeout
        return None

    def tick(self) -> str:
        """Один круг: что-то одно делает и возвращает, что именно (для журнала и тестов)."""
        now = self.clock()
        if os.getenv("LF_RUNTIME"):
            import quota
            if quota.paused():
                self.organizer.stop()
                return "budget"
        if self.state.start_day(now.date().isoformat()):
            log.info("Новый день %s: начинаю с поиска", self.state.day)
        self.notifier.flush()
        stage = self.next_stage(now)
        if stage is None:
            if not self.state.summary_sent and all(self.state.status(k) in ("done", "failed") for k, *_ in STAGES):
                self.state.summary_sent = True
                self.state.save()
                self.notifier.post(day_summary(self.state, self.outputs))
                return "summary"
            self.organizer.ensure_running()
            return "idle"
        key, label, cmd, timeout = stage
        if self.dry_run:
            log.info("[пробный запуск] выполнил бы шаг «%s»: %s", label, " ".join(cmd))
            self.state.update(key, status="done", attempts=self.state.attempts(key) + 1)
            return "dry:" + key
        if self.busy(cmd):                                    # тот же шаг уже идёт сам: ждём, не мешаем
            self.state.update(key, external=True)
            return "wait:" + key
        if self.state.stages.get(key, {}).get("external"):    # он шёл не от нас и закончился
            self.state.update(key, external=False)
            # Процесс мог завершиться с ошибкой. Возобновляем свой сохранённый пакет.
        if os.getenv("LF_EPOCH"):
            from cloud_store import check
            check()
        self.organizer.stop()
        attempt = self.state.attempts(key) + 1
        self.state.update(key, status="running", attempts=attempt, started=now.isoformat())
        log.info("Шаг «%s», попытка %d", label, attempt)
        code, output = self.runner(cmd, timeout, OUT / f"autopilot_{key}.log")
        self.outputs[key] = output
        if code == STOPPED:
            self.state.update(key, status="pending", attempts=attempt - 1)
            log.info("Шаг «%s» прерван по команде stop", label)
            return "stopped:" + key
        if code == 0:
            self.state.update(key, status="done", finished=self.clock().isoformat(), retry_at=None)
            log.info("Шаг «%s» готов", label)
            if key == "schedule" and ("ограничил" in output or "ограничен" in output):
                self.notifier.post("⚠️ Автопилот: Telegram ограничил основной аккаунт, рассылка остановлена и встала "
                                   "на паузу. Проверьте @SpamBot. Снять паузу раньше: python outreach.py resume.")
            if key == "schedule" and "больше не действует" in output:
                self.notifier.post("⚠️ Автопилот: вход для рассылки больше не действует. "
                                   "Войдите заново: python outreach.py login")
            return "done:" + key
        why = "завис (таймаут)" if code == -1 else f"ошибка (код {code})"
        if attempt >= MAX_ATTEMPTS:
            self.state.update(key, status="failed", retry_at=None)
            if key == "search":
                self.state.update("plan", status="failed", reason="search")
                self.state.update("schedule", status="failed", reason="search")
            self.notifier.post(f"⚠️ Автопилот: шаг «{label}» не получился {attempt} раза подряд: {why}. "
                               "Проверьте журнал выполнения.")
            return "failed:" + key
        self.state.update(key, status="retry", retry_at=(self.clock() + timedelta(minutes=RETRY_MINUTES)).isoformat())
        log.warning("Шаг «%s»: %s, повтор через %d мин", label, why, RETRY_MINUTES)
        return "retry:" + key


# ---------------------------------------------------------------- запуск

def keep_awake() -> None:
    """Просит Windows не засыпать от простоя, пока автопилот работает (закрытая крышка и ручной сон сильнее)."""
    if os.name == "nt":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)


def setup_logging() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(message)s", "%d.%m %H:%M:%S")
    log.setLevel(logging.INFO)
    if not log.handlers:
        handlers = [logging.FileHandler(OUT / "autopilot.log", encoding="utf-8")]
        if sys.stdout and sys.stdout.isatty():
            handlers.append(logging.StreamHandler())
        for h in handlers:
            h.setFormatter(fmt)
            log.addHandler(h)


def cmd_status() -> None:
    state = DayState(DATA / "autopilot.json").load()
    if (DATA / PAUSE_FILE).exists():
        print("Остановлен вами. Включить снова: python autopilot.py start")
    print(f"День: {state.day or 'ещё не запускался'}")
    for key, label, _cmd, _t in STAGES:
        info = state.stages.get(key, {})
        print(f"  {label}: {state.status(key)}, попыток {info.get('attempts', 0)}, закончен {info.get('finished', '-')}")


def run_forever(dry_run: bool = False) -> None:
    setup_logging()
    if dry_run:                    # пробный режим: свои файлы, ничего не запускает и никуда не пишет
        state = DayState(DATA / "autopilot.dryrun.json")
        state.day = ""
        organizer = type("NoOrganizer", (), {"stop": lambda s: None, "ensure_running": lambda s: None})()
        notifier = Notifier(DATA / "autopilot_pending.dryrun.json", send=lambda text: log.info("[пробный запуск] в «Избранное» ушло бы:\n%s", text))
        pilot = Autopilot(state, organizer, notifier, run_command, dry_run=True)
        for _ in range(10):
            if pilot.tick() == "summary":
                break
        for f in (state.path, notifier.path):
            f.unlink(missing_ok=True)
        return
    paused = DATA / PAUSE_FILE
    if paused.exists():            # Windows запускает нас каждые полчаса: остановленный должен оставаться таким
        print("Автопилот остановлен вами. Включить снова: python autopilot.py start")
        return
    lock = acquire_lock(DATA / "autopilot.lock")
    if lock is None:
        print("Автопилот уже запущен.")
        return
    (DATA / OLD_STOP_FILE).unlink(missing_ok=True)
    state = DayState(DATA / "autopilot.json").load()
    organizer = Organizer(busy=lambda: external_running(ORGANIZER))

    def runner(cmd: list[str], timeout: float, log_path: Path) -> tuple[int, str]:
        os.environ["LF_SEARCH_DAY"] = state.day
        def stop():
            if os.getenv("LF_RUNTIME") and cmd[0]=="finder.py":
                import quota
                return paused.exists() or quota.paused()
            return paused.exists()
        return run_command(cmd, timeout, log_path, stop=stop)

    pilot = Autopilot(state, organizer, Notifier(DATA / "autopilot_pending.json"), runner,
                      busy=external_running)
    log.info("Автопилот запущен")
    try:
        while not paused.exists():
            keep_awake()
            try:
                action = pilot.tick()
                if os.getenv("LF_EPOCH") and action != getattr(pilot, "reported_action", None):
                    if action=="budget" and os.getenv("LF_RUNTIME"):
                        import quota
                        usage=quota.view()
                        reasons=[k for k,r in usage["resources"].items()
                                 if r["day"]>=r["limit"] or r["month"]>=r["cap"]]
                        if usage["today"].get("rss",0)>=400000000:
                            reasons.append("rss")
                        if usage["today"].get("tmp",0)>=500000000:
                            reasons.append("tmp")
                        print("LF autopilot budget", ",".join(reasons) or "pause",flush=True)
                    else:
                        print("LF autopilot", action, flush=True)
                    pilot.reported_action = action
            except Exception:                                 # любой сбой не должен убивать автопилот
                if os.getenv("LF_EPOCH"):
                    print("LF autopilot error",type(sys.exc_info()[1]).__name__,flush=True)
                log.exception("Сбой в круге автопилота, продолжаю")
            time.sleep(TICK_SECONDS)
    finally:
        organizer.stop()
        log.info("Автопилот остановлен")


def main(argv: list[str] | None = None) -> None:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["status"]:
        cmd_status()
    elif args[:1] == ["stop"]:
        DATA.mkdir(parents=True, exist_ok=True)
        for name in (PAUSE_FILE, OLD_STOP_FILE):
            (DATA / name).write_text("stop", encoding="utf-8")
        print("Автопилот остановится в течение минуты и не запустится, пока не выполните: python autopilot.py start")
    elif args[:1] == ["start"]:
        for name in (PAUSE_FILE, OLD_STOP_FILE):
            (DATA / name).unlink(missing_ok=True)
        print("Остановка снята: Windows запустит автопилот в течение получаса (сразу: python autopilot.py).")
    else:
        run_forever(dry_run="--dry-run" in args)


if __name__ == "__main__":
    main()
