import tempfile
import unittest
from pathlib import Path

import alerts


class AlertTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.sent, self.now, self.online = [], 0.0, True

    def send(self, text):
        if not self.online:
            raise ConnectionError
        self.sent.append(text)

    def make(self):
        return alerts.Watch("Поиск", self.send, self.dir / "p.json", stale=600, clock=lambda: self.now)

    def test_one_message_per_hang(self):
        w = self.make()
        self.now = 700
        w.check()
        self.now = 900
        w.check()
        self.assertEqual(len(self.sent), 1)
        w.beat()
        self.now = 1600
        w.check()
        self.assertEqual(len(self.sent), 2)

    def test_waits_for_network(self):
        w = self.make()
        self.online, self.now = False, 700
        w.check()
        w.beat()
        self.online = True
        w.check()
        self.assertEqual(len(self.sent), 1)
        self.assertIn("завис", self.sent[0])

    def test_crash_is_reported_but_ctrl_c_is_not(self):
        with self.assertRaises(TimeoutError):
            with alerts.watch("Поиск", self.dir, send=self.send):
                raise TimeoutError
        self.assertIn("остановился с ошибкой", self.sent[0])
        with self.assertRaises(KeyboardInterrupt):
            with alerts.watch("Поиск", self.dir, send=self.send):
                raise KeyboardInterrupt
        self.assertEqual(len(self.sent), 1)


if __name__ == "__main__":
    unittest.main()