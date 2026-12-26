"""No account, external download or audio synthesis required."""
from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch

from . import music


class MusicTests(unittest.TestCase):
    def test_bundled_cycle(self):
        from datetime import date, timedelta
        with patch.dict(os.environ, {}, clear=True):
            days = [str(date(2026, 12, 27)+timedelta(days=n)) for n in range(11)]
            pairs = [(music.select(day, 0), music.select(day, 1)) for day in days]
            items = [music.local_file(f) for pair in pairs[:10] for f in pair]
            self.assertEqual(len(set(items)), 20)
            self.assertEqual(pairs[0], pairs[10])
            self.assertEqual(pairs[4][1], music.select(days[4], 1))

    def test_no_generated_fallback(self):
        with patch.dict(os.environ, CASE_AUDIO_DIR=""):
            self.assertIsNone(music.select("2026-12-26", 0))
        with self.assertRaises(ValueError):
            music.local_file("https://example.org/track.mp3")

    def test_no_reuse_in_pair(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, CASE_AUDIO_DIR=d):
            first=Path(d)/"one.mp4"
            first.write_bytes(b"fixture")
            (Path(d)/"playlist.txt").write_bytes(b"ignored")
            self.assertEqual(music.select("2026-12-26", 0), first)
            self.assertIsNone(music.select("2026-12-26", 1))

    def test_rotation_and_restart(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, CASE_AUDIO_DIR=d):
            for n in range(7):
                (Path(d)/f"track{n}.mp3").write_bytes(b"fixture")
            first = [music.select(f"2026-12-{26+i//2}", i%2) for i in range(7)]
            self.assertEqual(len(set(first)),7)
            self.assertEqual(music.select("2026-12-28", 1),first[5])
