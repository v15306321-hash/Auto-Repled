"""Run with python -m unittest cases.test_music after installing cases/requirements.txt."""
from datetime import date, timedelta
from pathlib import Path
import tempfile
import unittest
import wave

from . import music


class MusicTests(unittest.TestCase):
    def test_pair_contrasts_even_after_restart(self):
        for n in range(14):
            day = str(date(2026, 12, 26) + timedelta(days=n))
            for first in ("coffee", "fitness"):
                a = music.groove(day, first, [])
                b = music.groove(day, "auto", [first])
                self.assertEqual({music.BEATS[a], music.BEATS[b]}, {120, 144})

    def test_exact_score_length_and_repeatability(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "score.wav"

            def render(host):
                music.score(path, 9, host, "2026-12-26", "coffee", [])
                with wave.open(str(path)) as wav:
                    self.assertEqual(wav.getnframes(), 9 * music.RATE)
                    self.assertEqual(wav.getnchannels(), 2)
                    return wav.readframes(wav.getnframes())

            a = render("first.example")
            self.assertEqual(a, render("first.example"))
            self.assertNotEqual(a, render("second.example"))

    def test_all_breaks_decode(self):
        for name, bpm in music.BEATS.items():
            self.assertEqual(music.drums(name).shape, (music.RATE*480//bpm, 2))
