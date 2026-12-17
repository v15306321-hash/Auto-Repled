import asyncio
import random
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import followup
import outreach_rules as rules

TZ = rules.TASHKENT


def msg(i, out, text, day, hour):
    return NS(id=i, out=out, message=text, date=datetime(2026, 12, day, hour, 0, tzinfo=TZ))


class FakeClient:
    def __init__(self, history):
        self.history, self.sent, self.deleted = history, [], []

    async def get_messages(self, entity, limit=60):
        return list(reversed(self.history[entity.id]))          # новые первыми, как в Telethon

    async def send_message(self, entity, text, **kw):
        assert "schedule" not in kw, "напоминание не должно ставиться в отложенные"
        self.sent.append((entity.id, text))

    async def get_input_entity(self, x):
        return x

    async def __call__(self, request):
        self.deleted.append(request)


def dialog(uid, name, top):
    return NS(entity=NS(id=uid, username=f"u{uid}", phone=None), name=name, message=NS(id=top))


SAMPLE = "Вот пример нашей работы для вашей сферы:\nhttps://t.me/AvenueDigital/45"


class FlowTests(unittest.TestCase):
    def run_flow(self, history, now, apply=True, sleeper=None):
        d = Path(tempfile.mkdtemp())
        client = FakeClient(history)
        dialogs = [dialog(1, "Кафе Ромашка", 3)]
        records = {"u1": {"venue": "Кафе Ромашка", "category": "restaurant"}}
        slept = []
        shift = [0.0]

        async def sleep(sec):
            slept.append(sec)
            shift[0] += sec
            if sleeper:
                sleeper()

        asyncio.run(followup.process(client, dialogs, records, set(), d, apply, now=now,
                                     rng=random.Random(1), sleep=sleep,
                                     clock=lambda: now + timedelta(seconds=shift[0])))
        return client, d, slept

    def history(self):
        return {1: [msg(1, True, "Здравствуйте", 10, 10), msg(2, False, "Анна", 10, 11),
                    msg(3, True, SAMPLE, 11, 10)]}

    def test_sends_live_after_two_days_when_still_silent(self):
        now = datetime(2026, 12, 13, 11, 55, tzinfo=TZ)
        client, d, slept = self.run_flow(self.history(), now)
        self.assertEqual(len(client.sent), 1)
        self.assertIn("Добрый день Анна.", client.sent[0][1])
        self.assertIn("ваше кафе", client.sent[0][1])
        self.assertTrue(slept and slept[0] > 0)

    def test_nothing_before_the_two_days_pass(self):
        now = datetime(2026, 12, 12, 11, 55, tzinfo=TZ)
        client, _, _ = self.run_flow(self.history(), now)
        self.assertEqual(client.sent, [])

    def test_client_replied_while_waiting_gets_no_reminder(self):
        h = self.history()
        now = datetime(2026, 12, 13, 11, 55, tzinfo=TZ)
        client_ref = {}

        def reply():
            h[1].append(msg(4, False, "Давайте", 13, 12))

        client, d, _ = self.run_flow(h, now, sleeper=reply)
        self.assertEqual(client.sent, [])
        self.assertIn('"replied"', (d / "followups.json").read_text(encoding="utf-8"))

    def test_dry_run_sends_nothing_and_writes_nothing(self):
        now = datetime(2026, 12, 13, 11, 55, tzinfo=TZ)
        client, d, _ = self.run_flow(self.history(), now, apply=False)
        self.assertEqual(client.sent, [])
        self.assertFalse((d / "followups.json").exists())

    def test_never_twice(self):
        h = self.history()
        h[1].append(msg(4, True, followup.build_text("Анна", "ваше кафе"), 13, 12))
        client, _, _ = self.run_flow(h, datetime(2026, 12, 14, 11, 55, tzinfo=TZ))
        self.assertEqual(client.sent, [])


if __name__ == "__main__":
    unittest.main()
