import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import autopilot
import outreach_rules as rules

TZ = rules.TASHKENT


class Clock:
    def __init__(self, y=2026, mo=12, d=17, h=0, mi=10):
        self.t = datetime(y, mo, d, h, mi, tzinfo=TZ)

    def __call__(self):
        return self.t

    def advance(self, **kw):
        self.t += timedelta(**kw)


class FakeOrganizer:
    def __init__(self):
        self.running, self.log = False, []

    def ensure_running(self):
        if not self.running:
            self.running = True
            self.log.append("start")

    def stop(self):
        if self.running:
            self.running = False
            self.log.append("stop")


class FakeRunner:
    """Выдаёт заранее заготовленные ответы (код, вывод) по названию скрипта."""

    def __init__(self, replies=None):
        self.replies, self.calls, self.organizer = replies or {}, [], None
        self.seen_running = []

    def __call__(self, cmd, timeout, log_path):
        script = cmd[0]
        self.calls.append(script)
        if self.organizer is not None:
            self.seen_running.append(self.organizer.running)
        queue = self.replies.get(script, [])
        if queue:
            return queue.pop(0)
        return 0, ""


def make(tmp, replies=None, clock=None, send=None):
    clock = clock or Clock()
    state = autopilot.DayState(Path(tmp) / "autopilot.json").load()
    organizer = FakeOrganizer()
    runner = FakeRunner(replies)
    runner.organizer = organizer
    sent = []
    notifier = autopilot.Notifier(Path(tmp) / "pending.json", send=send or sent.append)
    pilot = autopilot.Autopilot(state, organizer, notifier, runner, clock=clock)
    return pilot, runner, organizer, sent, clock, state


class DayFlowTests(unittest.TestCase):
    def test_new_day_runs_all_three_steps_in_order_then_idles(self):
        with tempfile.TemporaryDirectory() as tmp:
            pilot, runner, org, sent, clock, _ = make(tmp)
            results = [pilot.tick() for _ in range(5)]
            self.assertEqual(results, ["done:search", "done:plan", "done:schedule", "summary", "idle"])
            self.assertEqual(runner.calls, ["finder.py", "outreach.py", "outreach.py"])
            self.assertEqual(len(sent), 1)
            self.assertTrue(org.running)

    def test_organizer_is_off_while_a_step_runs_and_on_afterwards(self):
        with tempfile.TemporaryDirectory() as tmp:
            pilot, runner, org, *_ = make(tmp)
            org.running = True                                   # раскладка работала до начала дня
            for _ in range(5):
                pilot.tick()
            self.assertEqual(runner.seen_running, [False, False, False])
            self.assertEqual(org.log[0], "stop")
            self.assertTrue(org.running)

    def test_same_day_is_not_repeated_after_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            pilot, runner, *_ = make(tmp)
            for _ in range(5):
                pilot.tick()
            again, runner2, *_ = make(tmp, clock=pilot.clock)    # программу перезапустили в тот же день
            self.assertEqual(again.tick(), "idle")
            self.assertEqual(runner2.calls, [])

    def test_next_day_starts_over(self):
        with tempfile.TemporaryDirectory() as tmp:
            pilot, runner, _, sent, clock, _ = make(tmp)
            for _ in range(5):
                pilot.tick()
            clock.advance(days=1)
            self.assertEqual(pilot.tick(), "done:search")
            self.assertEqual(len(runner.calls), 4)

    def test_wake_up_late_morning_still_does_the_day(self):
        with tempfile.TemporaryDirectory() as tmp:
            pilot, runner, *_ = make(tmp, clock=Clock(h=9, mi=0))
            self.assertEqual(pilot.tick(), "done:search")
            self.assertEqual(pilot.tick(), "done:plan")


class FailureTests(unittest.TestCase):
    def test_failed_step_retries_after_ten_minutes(self):
        with tempfile.TemporaryDirectory() as tmp:
            pilot, runner, _, sent, clock, _ = make(tmp, {"finder.py": [(1, "Traceback")]})
            self.assertEqual(pilot.tick(), "retry:search")
            self.assertEqual(pilot.tick(), "done:plan")           # пока ждём повтор, идёт следующий шаг
            self.assertEqual(pilot.tick(), "done:schedule")
            self.assertEqual(pilot.tick(), "idle")
            clock.advance(minutes=11)
            self.assertEqual(pilot.tick(), "done:search")
            self.assertEqual(pilot.tick(), "summary")
            self.assertEqual(len(sent), 1)

    def test_three_failures_alert_and_move_on(self):
        with tempfile.TemporaryDirectory() as tmp:
            pilot, runner, _, sent, clock, state = make(tmp, {"finder.py": [(1, "x")] * 3})
            out = []
            for _ in range(12):
                out.append(pilot.tick())
                clock.advance(minutes=11)
            self.assertIn("failed:search", out)
            self.assertEqual(state.status("search"), "failed")
            self.assertEqual(runner.calls.count("finder.py"), 3)
            self.assertTrue(any("не получился" in s for s in sent))
            self.assertEqual(state.status("schedule"), "done")    # приветствия всё равно поставлены

    def test_hang_counts_as_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            pilot, runner, _, sent, clock, _ = make(tmp, {"finder.py": [(-1, "")] * 3})
            for _ in range(12):
                pilot.tick()
                clock.advance(minutes=11)
            self.assertTrue(any("завис" in s for s in sent))

    def test_interrupted_running_step_is_redone(self):
        with tempfile.TemporaryDirectory() as tmp:
            pilot, runner, _, _, clock, state = make(tmp)
            state.start_day("2026-12-17")
            state.update("search", status="running", attempts=1)  # компьютер выключили посреди шага
            again, runner2, *_ = make(tmp, clock=clock)
            self.assertEqual(again.tick(), "done:search")

    def test_flood_limit_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            pilot, runner, _, sent, *_ = make(
                tmp, {"outreach.py": [(0, "ok"), (0, "Аккаунт leadfinder ограничен: Telegram ограничил отправку")]})
            for _ in range(4):
                pilot.tick()
            self.assertTrue(any("ограничил основной аккаунт" in s for s in sent))


class BusyZoneTests(unittest.TestCase):
    def test_search_waits_during_followup_hours_but_greetings_do_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            pilot, runner, org, sent, clock, _ = make(tmp, clock=Clock(h=12, mi=30))
            self.assertEqual(pilot.tick(), "done:plan")
            self.assertEqual(pilot.tick(), "done:schedule")
            self.assertEqual(pilot.tick(), "idle")                # поиск ждёт, раскладка работает
            self.assertTrue(org.running)
            self.assertEqual(sent, [])                            # итог дня ещё рано
            clock.advance(hours=3, minutes=20)                    # 15:50
            self.assertEqual(pilot.tick(), "done:search")

    def test_busy_zone_bounds(self):
        d = datetime(2026, 12, 17, tzinfo=TZ)
        self.assertFalse(autopilot.in_busy_zone(d.replace(hour=11, minute=44)))
        self.assertTrue(autopilot.in_busy_zone(d.replace(hour=11, minute=45)))
        self.assertTrue(autopilot.in_busy_zone(d.replace(hour=15, minute=39)))
        self.assertFalse(autopilot.in_busy_zone(d.replace(hour=15, minute=40)))


class ExternalRunTests(unittest.TestCase):
    def test_does_not_start_a_step_that_is_already_running_by_hand(self):
        with tempfile.TemporaryDirectory() as tmp:
            pilot, runner, org, sent, clock, state = make(tmp)
            running = {"finder.py"}
            pilot.busy = lambda cmd: cmd[0] in running
            org.running = True
            self.assertEqual(pilot.tick(), "wait:search")
            self.assertEqual(pilot.tick(), "wait:search")
            self.assertEqual(runner.calls, [])
            self.assertTrue(org.running)                          # чужому шагу ничего не выключаем
            running.clear()                                       # ручной поиск закончился
            self.assertEqual(pilot.tick(), "done-external:search")
            self.assertEqual(pilot.tick(), "done:plan")           # дальше автопилот идёт сам
            self.assertEqual(runner.calls, ["outreach.py"])       # поиск повторно не запускался


class OrganizerTests(unittest.TestCase):
    class P:
        def __init__(self, alive=True):
            self.alive = alive

        def poll(self):
            return None if self.alive else 1

    def test_restarts_a_crashed_organizer_but_not_in_a_tight_loop(self):
        procs, now = [], [0.0]

        def popen():
            procs.append(self.P())
            return procs[-1]

        org = autopilot.Organizer(popen=popen, clock=lambda: now[0])
        org.ensure_running()
        org.ensure_running()
        self.assertEqual(len(procs), 1)                           # уже работает: второй не запускаем
        procs[0].alive = False
        now[0] = 30
        org.ensure_running()
        self.assertEqual(len(procs), 1)                           # упала сразу: подождём
        now[0] = 200
        org.ensure_running()
        self.assertEqual(len(procs), 2)

    def test_does_not_start_a_second_organizer_if_one_runs_by_hand(self):
        procs = []
        org = autopilot.Organizer(popen=lambda: procs.append(self.P()) or procs[-1], clock=lambda: 0.0,
                                  busy=lambda: True)
        org.ensure_running()
        self.assertEqual(procs, [])


class NotifierTests(unittest.TestCase):
    def test_message_survives_missing_connection(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []

            def flaky(text):
                calls.append(text)
                if len(calls) == 1:
                    raise OSError("нет сети")

            n = autopilot.Notifier(Path(tmp) / "p.json", send=flaky)
            n.post("раз")
            n.post("два")
            self.assertEqual(len(calls), 2)
            self.assertIn("раз", calls[1])
            self.assertIn("два", calls[1])
            n.flush()
            self.assertEqual(len(calls), 2)                       # доставлено, повторов нет


class SummaryTests(unittest.TestCase):
    def test_summary_text_has_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            pilot, runner, _, sent, *_ = make(tmp, {"outreach.py": [
                (0, "В «Избранное» отправлено заведений: 29 (сообщений: 2)"),
                (0, "Поставлено в отложенные: 24")]})
            for _ in range(4):
                pilot.tick()
            self.assertIn("новых заведений в списке 29", sent[0])
            self.assertIn("поставлено приветствий 24", sent[0])


class SafetyTests(unittest.TestCase):
    def test_autopilot_only_launches_known_scripts(self):
        for _key, _label, cmd, _t in autopilot.STAGES:
            self.assertIn(cmd[0], ("finder.py", "outreach.py"))
        schedule = dict((k, c) for k, _l, c, _t in autopilot.STAGES)["schedule"]
        self.assertEqual(schedule[schedule.index("--accounts") + 1], "leadfinder")   # пишет только основной
        self.assertEqual(schedule[schedule.index("--daily-limit") + 1], "25")
        self.assertIn("--send", schedule)

    def test_dry_run_changes_nothing_real(self):
        with tempfile.TemporaryDirectory() as tmp:
            pilot, *_ = make(tmp)
            pilot.dry_run = True
            pilot.runner = lambda *a: self.fail("в пробном режиме ничего не запускаем")
            for _ in range(3):
                pilot.tick()


if __name__ == "__main__":
    unittest.main()
