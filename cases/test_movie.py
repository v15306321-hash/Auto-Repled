"""Offline timing check for both crops, including first and last frame."""
import subprocess
import unittest

import imageio_ffmpeg
import numpy as np

from . import movie


class MotionTests(unittest.TestCase):
    def test_duration(self):
        self.assertEqual(movie.duration_for([(250, 540, 4038)]), 16)
        self.assertEqual(movie.duration_for([(250, 540, 4962)]), 20)
        self.assertEqual(movie.duration_for([(250, 540, 27000)]), 32)

    def test_continuous_scroll(self):
        # A synthetic ramp encodes the crop position in each output pixel.
        for d in (10, 16, 20, 32):
            expr = movie.scroll(d)
            raw = subprocess.check_output([
                imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-f", "lavfi",
                "-i", f"nullsrc=s=2x240:r={movie.FPS}:d={d},format=gray,geq=lum=Y",
                "-vf", f"crop=2:2:0:'round(238*({expr}))'",
                "-pix_fmt", "gray", "-f", "rawvideo", "-"
            ], timeout=15)
            y = np.frombuffer(raw, np.uint8)[::4].astype(int)
            self.assertEqual(len(y), movie.FPS*d)
            self.assertEqual((y[0], y[-1]), (0, 238))
            self.assertTrue(np.all(np.diff(y) >= 0))
            # Advancing throughout every interior quarter-second.
            body = y[movie.FPS:-movie.FPS]
            self.assertTrue(np.all(body[15:] > body[:-15]))
