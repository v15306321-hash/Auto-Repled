"""Offline checkpoint compatibility and integrity checks."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import uuid
import zlib

import cloud_state
import cloud_store as cloud
import finder


class LocalBlobs:
    def __init__(self):
        self.rows = {}
        self.writes = 0

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def execute(self, sql, params):
        assert "DELETE FROM lf_blob" in sql
        for key in list(self.rows):
            if len(params) == 2 or int(key.split(":")[1]) >= params[2]:
                del self.rows[key]

    def executemany(self, sql, rows):
        assert 1 <= len(rows) <= 8
        for _, key, body in rows:
            self.rows[key] = body
            self.writes += 1


class BlockTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "state.json"
        self.sid = uuid.uuid4()
        self.db = LocalBlobs()
        self.secret = patch.dict(os.environ, LF_KEY=os.urandom(32).hex())
        self.secret.start()
        self.addCleanup(self.secret.stop)
        self.state = finder.State(self.path)
        self.state.candidates = {str(i): {"title": "Тест", "msgs": [{"text": "a\nb"}]} for i in range(96)}
        self.old = "missing"

    def save(self):
        cloud_state.write(self.state, self.path)
        self.db.writes = 0
        blocks = cloud.put(self.db, self.sid, self.path, state_hash=self.old)
        self.old = cloud.digest(self.path)
        cloud.save_index(self.path, self.sid, self.old, blocks)
        data = b"".join(zlib.decompress(cloud.unpack(self.sid, k, body))
                        for k, body in sorted(self.db.rows.items()))
        self.assertEqual(hashlib.sha256(data).hexdigest(), self.old)
        self.assertEqual(json.loads(data)["candidates"], self.state.candidates)
        return self.db.writes

    def test_legacy_and_incremental_and_shrink(self):
        self.path.write_bytes(b"x" * 2500000)
        cloud.put(self.db, self.sid, self.path)
        self.assertEqual(len(self.db.rows), 3)
        self.assertEqual(self.save(), 13)
        self.assertEqual(self.save(), 0)
        self.state.queries_done.add("новый запрос")
        self.state.candidates["82"]["title"] = "новое название"
        self.assertEqual(self.save(), 2)
        self.state.candidates = {"0": self.state.candidates["0"]}
        self.save()
        self.assertEqual(len(self.db.rows), 2)

    def test_stale_and_corrupt_index_force_full_write(self):
        full = self.save()
        self.old = "another generation"
        self.assertEqual(self.save(), full)
        self.path.with_suffix(".blocks").write_bytes(b"invalid")
        self.assertEqual(self.save(), full)
        self.sid = uuid.uuid4()
        self.assertEqual(self.save(), full)

    def test_new_channel_messages_stay_on_disk(self):
        from types import SimpleNamespace
        with tempfile.TemporaryFile() as self.state.spool:
            channel = SimpleNamespace(id=900, broadcast=True, title="X", username="test",
                                      access_hash=123)
            with patch.object(finder.config, "blacklisted", return_value=False):
                finder.add_channel(self.state, channel, "q", "food", None)
            channel = self.state.candidates["c900"]
            channel["msgs"] = [{"text": "тест" * 5000}]
            self.assertNotIn("msgs", dict(channel))
            self.assertLess(self.state.spool.tell(), 2000)
            cloud_state.write(self.state, self.path)
            restored = cloud_state.load(finder.State(self.path))
            try:
                self.assertEqual(restored.candidates["c900"].get("msgs"), channel.get("msgs"))
            finally:
                restored.spool.close()
