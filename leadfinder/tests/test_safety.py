"""Проверки защит: ошибки Telegram не губят лидов, нет двойных сообщений, стоп действительно стоп."""
import asyncio
import csv
import sqlite3
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from telethon import errors  # noqa: E402

import alerts  # noqa: E402
import autopilot  # noqa: E402
import finder  # noqa: E402
import followup  # noqa: E402
import fsutil  # noqa: E402
import outreach  # noqa: E402
import outreach_rules as rules  # noqa: E402
import report  # noqa: E402

TZ = rules.TASHKENT


def tmpdir() -> Path:
    return Path(tempfile.mkdtemp())


def person(name="Имя"):
    return NS(first_name=name, bot=False, deleted=False, is_self=False)


def lead(name="a", category="national"):
    return {"id": name, "venue": name, "source": "@x", "recipients": [name], "phones": [],
            "category": category, "lang": "ru", "context": ""}


class Telegram:
    """Клиент, у которого можно сломать любой шаг отправки."""

    def __init__(self, fail_get=None, fail_send=None, queued=(), authorized=True):
        self.fail_get, self.fail_send, self.queued, self.authorized = fail_get, fail_send, queued, authorized
        self.sent, self.connected = [], False

    async def connect(self):
        self.connected = True

    async def disconnect(self):
        pass

    async def is_user_authorized(self):
        return self.authorized

    async def get_entity(self, name):
        if self.fail_get:
            raise self.fail_get
        return person(name)

    async def get_messages(self, entity, limit=1, scheduled=False):
        return ["в очереди"] if scheduled and entity.first_name in self.queued else []

    async def send_message(self, entity, text, schedule=None):
        if self.fail_send:
            raise self.fail_send
        self.sent.append((entity.first_name, text, schedule))


def deliver(client, st, item=None, now=None):
    now = now or datetime(2026, 12, 18, 12, 30, tzinfo=TZ)
    return asyncio.run(outreach.deliver(client, item or lead(), st, now))


class DeliveryErrorTests(unittest.TestCase):
    def setUp(self):
        self.st = outreach.OutreachState(tmpdir() / "outreach.json")

    def test_revoked_login_does_not_burn_leads(self):
        client = Telegram(fail_get=errors.AuthKeyUnregisteredError(request=None))
        self.assertEqual(deliver(client, self.st), "auth")
        self.assertEqual((self.st.failed, self.st.skipped, self.st.sent), ({}, {}, {}))

    def test_telegram_server_error_keeps_the_lead_in_queue(self):
        client = Telegram(fail_send=errors.RpcCallFailError(request=None))
        self.assertEqual(deliver(client, self.st), "error")
        self.assertNotIn("a", self.st.done_ids())

    def test_recipient_refusal_is_final(self):
        client = Telegram(fail_send=errors.UserPrivacyRestrictedError(request=None))
        self.assertEqual(deliver(client, self.st), "failed")
        self.assertIn("a", self.st.done_ids())

    def test_peer_flood_pauses_the_account_for_two_days(self):
        client = Telegram(fail_send=errors.PeerFloodError(request=None))
        self.assertEqual(deliver(client, self.st), "blocked")
        self.st.save()
        again = outreach.OutreachState(self.st.path).load()
        day = datetime(2026, 12, 18, 9, 0, tzinfo=TZ)
        self.assertEqual(again.paused_until("leadfinder", day + timedelta(days=1)), "2026-12-20")
        self.assertIsNone(again.paused_until("leadfinder", day + timedelta(days=2)))
        self.assertIsNone(again.paused_until("acc2", day))
        again.cooldown, again.blocked_date = {}, None
        again.save(lift_pauses=True)
        self.assertEqual(outreach.OutreachState(self.st.path).load().cooldown, {})

    def test_already_scheduled_greeting_is_not_repeated(self):
        client = Telegram(queued={"a"})
        self.assertEqual(deliver(client, self.st), "skipped")
        self.assertEqual(client.sent, [])

    def test_state_file_gets_a_daily_backup(self):
        self.st.sent["a"] = {"date": "2026-12-18"}
        self.st.save()
        self.st.save()
        self.assertEqual(len(list((self.st.path.parent / "backup").glob("outreach-*.json"))), 1)


class ScheduleCommandTests(unittest.TestCase):
    """Тот самый путь, которым ходит автопилот: outreach.py schedule --send."""

    def run_schedule(self, data, client, leads, limit=30):
        async def no_wait(_seconds):
            pass

        args = outreach.build_parser().parse_args(["schedule", "--send", "--daily-limit", str(limit)])
        with mock.patch.object(outreach, "DATA", data), mock.patch.object(outreach, "sleep", no_wait), \
                mock.patch.object(outreach, "_args_plan", lambda a, s, st: (
                    [x for x in leads if x["id"] not in st.done_ids()], {"phone_only": [], "not_russian": 0})), \
                mock.patch.object(finder, "make_client", lambda name: client):
            asyncio.run(outreach.cmd_schedule(args))
        return outreach.OutreachState(data / "outreach.json").load()

    def test_fill_from_archive_and_repeat(self):
        data, client = tmpdir(), Telegram(queued=["b"])
        with mock.patch.object(outreach, "datetime", frozen(datetime(2026, 12, 18, 1, tzinfo=TZ))):
            self.run_schedule(data, client, [lead("a")], 2)
            rows = [lead("b"), dict(lead("c"), reserve=True), dict(lead("d"), reserve=True)]
            st = self.run_schedule(data, client, rows, 2)
            self.run_schedule(data, client, rows, 2)
        self.assertEqual(set(st.sent), {"a", "c"})
        self.assertTrue(st.sent["c"]["reserve"])
        self.assertEqual(len(client.sent), 2)
        self.assertGreaterEqual(abs((client.sent[0][2]-client.sent[1][2]).total_seconds()), min(outreach.GAP_SECONDS))

    def test_schedules_once_and_never_again(self):
        data, client = tmpdir(), Telegram()
        leads = [lead("a", "coffee"), lead("b", "bar")]
        with mock.patch.object(outreach, "datetime", frozen(datetime(2026, 12, 18, 1, 0, tzinfo=TZ))):
            st = self.run_schedule(data, client, leads)
            self.run_schedule(data, client, leads)
        self.assertEqual(sorted(n for n, _, _ in client.sent), ["a", "b"])
        self.assertTrue(all(at is not None for _, _, at in client.sent))
        self.assertEqual(set(st.sent), {"a", "b"})

    def test_logged_out_account_is_a_failure_not_a_quiet_success(self):
        with self.assertRaises(SystemExit):
            with mock.patch.object(outreach, "datetime", frozen(datetime(2026, 12, 18, 1, 0, tzinfo=TZ))):
                self.run_schedule(tmpdir(), Telegram(authorized=False), [lead()])

    def test_paused_account_does_not_even_connect(self):
        data, client = tmpdir(), Telegram()
        st = outreach.OutreachState(data / "outreach.json")
        st.cooldown = {"leadfinder": "2026-12-20"}
        st.save()
        with mock.patch.object(outreach, "datetime", frozen(datetime(2026, 12, 18, 1, 0, tzinfo=TZ))):
            self.run_schedule(data, client, [lead()])
        self.assertFalse(client.connected)

    def test_second_sender_is_refused(self):
        data = tmpdir()
        lock = fsutil.acquire_lock(data / "send.lock")
        try:
            with mock.patch.object(outreach, "DATA", data), mock.patch.object(finder, "OUT", data), \
                    mock.patch.object(finder, "make_client", lambda name: self.fail("подключения быть не должно")):
                with self.assertRaises(SystemExit):
                    outreach.main(["schedule", "--send"])
        finally:
            lock.close()


def frozen(moment):
    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment
    return Frozen


class SlotTests(unittest.TestCase):
    def test_daily_limit_goes_to_the_best_leads_not_to_the_earliest_window(self):
        items = [lead("coffee", "coffee"), lead("bar1", "bar"), lead("bar2", "bar")]
        now = datetime(2026, 12, 18, 1, 0, tzinfo=TZ)
        slots = outreach.plan_slots(items, ["leadfinder"], {}, now, 1, 2)
        self.assertEqual({it["id"] for _, _, it in slots}, {"coffee", "bar1"})

    def test_times_stay_in_windows_and_apart(self):
        items = [lead(f"l{i}", c) for i, c in enumerate(["restaurant", "coffee", "bar", "phones", "clothes"] * 8)]
        now = datetime(2026, 12, 18, 1, 0, tzinfo=TZ)
        slots = outreach.plan_slots(items, ["leadfinder"], {}, now, 1, 25)
        self.assertEqual(len(slots), 25)
        times = [at for at, _, _ in slots]
        self.assertEqual(times, sorted(times))
        self.assertGreaterEqual(min(b - a for a, b in zip(times, times[1:])), timedelta(seconds=90))
        for at, _, it in slots:
            start, end = rules.WINDOWS[it["category"]]
            self.assertTrue(start <= at.hour < end, (at, it["category"]))


class SearchSafetyTests(unittest.TestCase):
    def pending(self):
        state = finder.State(tmpdir() / "state.json")
        for i in range(3):
            state.candidates[f"c{i}"] = {"key": f"c{i}", "kind": "channel", "id": i, "access_hash": 1,
                                         "username": f"ch{i}", "found_via": []}
        return state

    def enrich(self, state, failure):
        async def broken(client, c):
            raise failure

        async def no_wait(_s):
            pass

        with mock.patch.object(finder, "enrich_channel", broken), mock.patch.object(finder, "sleep", no_wait):
            asyncio.run(finder.enrich_pending(None, state, 10, 0))

    def test_network_trouble_does_not_drop_channels_for_good(self):
        state = self.pending()
        self.enrich(state, ConnectionError())
        self.assertFalse(any(c.get("enriched") for c in state.candidates.values()))

    def test_broken_login_stops_instead_of_marking_everything(self):
        state = self.pending()
        with self.assertRaises(errors.UserDeactivatedBanError):
            self.enrich(state, errors.UserDeactivatedBanError(request=None))
        self.assertFalse(any(c.get("error") for c in state.candidates.values()))

    def test_one_dead_account_does_not_cancel_the_others(self):
        data, searched, notes = tmpdir(), [], []

        class Client:
            def __init__(self, name):
                self.name = name

            async def connect(self):
                if self.name == "a":
                    raise ConnectionError("нет связи")

            async def disconnect(self):
                pass

            async def is_user_authorized(self):
                return True

        async def discover(client, state, queries, with_accounts=True):
            searched.append(client.name)

        async def nothing(*a, **k):
            return 0

        args = finder.build_parser().parse_args(["run", "--sessions", "a,b", "--max-queries", "4"])
        with mock.patch.multiple(finder, DATA=data, make_client=Client, discover=discover, enrich_pending=nothing,
                                 snowball=nothing, sleep=nothing, do_report=lambda *a: None), \
                mock.patch.object(alerts, "notify", notes.append):
            asyncio.run(finder.cmd_run(args))
        self.assertEqual(searched, ["b"])
        self.assertIn("a (ConnectionError)", notes[0])


class FollowupSafetyTests(unittest.TestCase):
    def test_reminder_sent_by_the_bot_counts(self):
        text = "Добрый день! Не забыли про моё предложение? Если нет — буду рад сотрудничеству."
        self.assertTrue(followup.already_followed([(True, text, datetime.now(TZ))]))

    def test_one_blocked_client_does_not_hold_up_the_rest(self):
        sample = "Вот пример нашей работы для вашей сферы:\nhttps://t.me/AvenueDigital/45"

        def msg(i, out, text, day):
            return NS(id=i, out=out, message=text, date=datetime(2026, 12, day, 10, 0, tzinfo=TZ))

        class Client:
            sent = []

            async def get_messages(self, entity, limit=60):
                return [msg(2, True, sample, 11), msg(1, False, "Да", 10)]

            async def send_message(self, entity, text):
                if entity.id == 1:
                    raise errors.UserIsBlockedError(request=None)
                self.sent.append(entity.id)

        dialogs = [NS(entity=NS(id=i, username=f"u{i}", phone=None), name=f"Кафе {i}", message=NS(id=2))
                   for i in (1, 2)]
        records = {f"u{i}": {"venue": f"Кафе {i}", "category": "restaurant"} for i in (1, 2)}
        now, shift, data = datetime(2026, 12, 13, 11, 59, tzinfo=TZ), [0.0], tmpdir()

        async def sleep(seconds):
            shift[0] += seconds

        for _ in range(2):              # два круга раскладки
            asyncio.run(followup.process(Client(), dialogs, records, set(), data, True, now=None, sleep=sleep,
                                         clock=lambda: now + timedelta(seconds=shift[0])))
            shift[0] += 900
        state = followup.load(data / "followups.json")["chats"]
        self.assertEqual(state["1"]["error"], "UserIsBlockedError")
        self.assertEqual(Client.sent, [2])


class ReportTests(unittest.TestCase):
    def test_formula_from_a_channel_title_is_defused_in_excel(self):
        path = tmpdir() / "x.csv"
        report.write_csv(path, [{"t": '=HYPERLINK("http://evil","жми")', "h": "@channel", "p": ["+998901234567"]}],
                         [("t", "Название"), ("h", "Канал"), ("p", "Телефоны")])
        with path.open(encoding="utf-8-sig", newline="") as f:
            row = list(csv.DictReader(f, delimiter=report.CSV_DELIMITER))[0]
        self.assertTrue(row["Название"].startswith("'="))
        self.assertEqual((row["Канал"], row["Телефоны"]), ("@channel", "+998901234567"))


class AutopilotSafetyTests(unittest.TestCase):
    def test_stop_survives_the_half_hourly_restart(self):
        data = tmpdir()
        with mock.patch.object(autopilot, "DATA", data), mock.patch.object(autopilot, "OUT", data), \
                mock.patch.object(autopilot, "acquire_lock", lambda p: self.fail("остановленный не запускается")):
            autopilot.main(["stop"])
            autopilot.run_forever()
            autopilot.run_forever()
            self.assertTrue((data / autopilot.PAUSE_FILE).exists())
            autopilot.main(["start"])
            self.assertFalse((data / autopilot.PAUSE_FILE).exists())

    def test_stop_interrupts_a_running_step(self):
        started = time.monotonic()
        with mock.patch.object(autopilot, "POLL_SECONDS", 1):
            code, _ = autopilot.run_command(["-c", "import time; time.sleep(60)"], 120, tmpdir() / "s.log",
                                            stop=lambda: True)
        self.assertEqual(code, autopilot.STOPPED)
        self.assertLess(time.monotonic() - started, 40)

    def test_step_timeout_still_works(self):
        with mock.patch.object(autopilot, "POLL_SECONDS", 1):
            code, _ = autopilot.run_command(["-c", "import time; time.sleep(60)"], 2, tmpdir() / "s.log")
        self.assertEqual(code, -1)

    def pilot(self, replies):
        calls, posted = [], []

        def runner(cmd, timeout, log_path):
            calls.append(cmd[:2])
            return replies.get(cmd[1], (0, ""))

        data = tmpdir()
        organizer = NS(stop=lambda: None, ensure_running=lambda: None)
        moment = datetime(2026, 12, 18, 1, 0, tzinfo=TZ)
        pilot = autopilot.Autopilot(autopilot.DayState(data / "a.json"), organizer,
                                    autopilot.Notifier(data / "p.json", send=posted.append), runner,
                                    clock=lambda: moment)
        return pilot, calls, posted

    def test_hand_run_preview_does_not_cancel_todays_greetings(self):
        pilot, calls, _ = self.pilot({})
        pilot.tick(), pilot.tick()                                  # поиск и список
        running = [True]
        pilot.busy = lambda cmd: running[0]                         # кто-то вручную смотрит расписание
        self.assertEqual(pilot.tick(), "wait:schedule")
        running[0] = False
        self.assertEqual(pilot.tick(), "done:schedule")
        self.assertIn(["outreach.py", "schedule"], calls)

    def test_long_flood_wait_is_reported_too(self):
        pilot, _, posted = self.pilot({"schedule": (0, "Аккаунт leadfinder ограничен Telegram")})
        for _ in range(3):
            pilot.tick()
        self.assertTrue(any("ограничил основной аккаунт" in p for p in posted))

    def test_broken_notice_file_does_not_block_the_day(self):
        pilot, _, _ = self.pilot({})
        pilot.notifier.path.write_text("{не json", encoding="utf-8")
        self.assertEqual(pilot.tick(), "done:search")
        self.assertTrue(list(pilot.notifier.path.parent.glob("p.json.broken-*")))


class WatchdogCopyTests(unittest.TestCase):
    def session(self, path, key):
        db = sqlite3.connect(path)
        with db:
            db.execute("create table if not exists sessions (auth_key blob)")
            db.execute("delete from sessions")
            db.execute("insert into sessions values (?)", (key,))
        db.close()

    def test_copy_follows_a_new_login(self):
        folder = tmpdir()
        src, copy = folder / "main.session", folder / "watchdog.session"
        self.session(src, b"old")
        alerts.refresh_copy(src, copy)
        self.session(src, b"new")
        alerts.refresh_copy(src, copy)
        self.assertEqual(alerts._auth_key(copy), b"new")


if __name__ == "__main__":
    unittest.main()
