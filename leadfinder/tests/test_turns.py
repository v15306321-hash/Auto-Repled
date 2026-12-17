import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import finder


class FakeClient:
    async def connect(self): pass
    async def disconnect(self): pass
    async def is_user_authorized(self): return True


class TurnsTests(unittest.TestCase):
    def test_each_account_takes_a_share_with_pause_between(self):
        data = Path(tempfile.mkdtemp())
        events = []

        async def discover(client, state, queries, with_accounts=True):
            events.append(len(queries))
            state.queries_done.update(q[0] for q in queries)

        async def nothing(*args, **kwargs):
            return 0

        async def pause(seconds):
            events.append(f"pause {seconds}")

        args = finder.build_parser().parse_args(["run", "--sessions", "a,b,c", "--max-queries", "10"])
        with mock.patch.multiple(finder, DATA=data, make_client=lambda name: FakeClient(), discover=discover,
                                 enrich_pending=nothing, snowball=nothing, sleep=pause,
                                 do_report=lambda *a: None):
            asyncio.run(finder.cmd_run(args))
        self.assertEqual(events, [4, "pause 300", 3, "pause 300", 3])
        self.assertIn('"c"', (data / "last_search.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()