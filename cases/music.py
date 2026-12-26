"""Score a daily review locally on the runner, using original Sound drum breaks."""
from datetime import date
from pathlib import Path
import random
import subprocess
import wave

import imageio_ffmpeg
import numpy as np

RATE = 48000
BEATS = {"pulse": 120, "pocket": 96, "step": 120}
# Scale degrees in natural minor. Each phrase starts on the tonic.
CHANGES = ((0, -2, -3, -2), (0, 2, -3, -1), (0, -3, -2, -2),
           (0, -2, 0, -1), (0, -1, -3, -2), (0, 0, -2, -1))
SCALE = (0, 2, 3, 5, 7, 8, 10)


def groove(day, niche, earlier):
    # Alternate the tempo between the two slots even on a resumed run.
    n = date.fromisoformat(day).toordinal()
    mellow = (n % 3 != 0 if niche in ("clinic", "home", "coffee", "bakery", "hotel")
              else n % 4 == 0)
    if earlier:
        mellow = groove(day, earlier[0], ()) != "pocket"
    return "pocket" if mellow else ("pulse", "step")[n % 2]


def drums(style):
    src = Path(__file__).with_name("beats") / (style + ".opus")
    raw = subprocess.check_output([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error",
        "-i", str(src), "-ar", str(RATE), "-ac", "2", "-f", "f32le", "-"], timeout=20)
    loop = np.frombuffer(raw, "<f4").reshape(-1, 2)
    if len(loop) != RATE * 480 // BEATS[style] or loop.std() < 0.005:
        raise ValueError("Invalid two-bar drum break")
    return loop * (0.115 / loop.std())


def score(path, seconds, host, day, niche, earlier):
    style = groove(day, niche, earlier)
    rng = random.Random(f"{day}/{niche}/{host}")
    beat = 60 / BEATS[style]
    tonic = rng.randint(33, 40)
    changes = rng.choice(CHANGES)
    swing = rng.uniform(0.04, 0.085)
    color = rng.uniform(0.4, 1.6)
    # Rotate the lead timbre independently of the drum sound.
    voice = (date.fromisoformat(day).toordinal() + 2 * len(earlier)) % 5
    length = round(seconds * RATE)
    backing = np.zeros((length, 2), np.float32)
    keys = np.zeros_like(backing)

    def note(at, degree, octaves, beats, level, kind, pan=0):
        start = round(at * beat * RATE)
        if start >= length:
            return
        sustain = beats * beat
        release = {"bass": .045, "chord": .32, "lead": .16}[kind]
        t = np.arange(min(length - start, round((sustain + release) * RATE))) / RATE
        midi = tonic + SCALE[degree % 7] + 12 * (octaves + degree // 7)
        phase = 2 * np.pi * 440 * 2 ** ((midi - 69) / 12) * t
        if kind == "bass":
            sound = np.tanh(1.55 * np.sin(phase) + .4 * np.sin(2 * phase))
            sound *= np.exp(-1.7 * t)
            attack = .009
        elif kind == "chord":
            sound = (np.sin(phase) + .6 * np.sin(phase * 1.003) +
                     .2 * np.sin(phase * 2)) * np.exp(-2.1 * t)
            attack = .025
        else:
            attack = .004
            if voice in (0, 3):  # dark detuned synth, a short octave underneath
                sound = .58 * (np.sin(phase) + np.sin(.994 * phase)) + .55 * np.sin(.5 * phase)
                sound = np.tanh(1.55 * sound) * np.exp(-4*t)
                attack = .012
            elif voice in (1, 4):  # muted picked string
                phase += .32 * (1 - np.exp(-55*t))
                sound = sum(np.sin(k*phase) * np.exp(-k*3.5*t) / k for k in range(1, 7))
                sound += .46 * np.sin(.5*phase) * np.exp(-7*t)
            else:  # electric keys
                mod = color * np.exp(-15*t) * np.sin(phase)
                sound = (np.sin(phase + mod) + .32 * np.sin(phase * 1.004)) * np.exp(-5*t)
        sound *= level * (1 - np.exp(-t / attack)) * np.clip((sustain + release - t) / release, 0, 1)**2
        bus = backing if kind == "bass" else keys
        bus[start:start+len(t)] += sound[:, None] * np.array([1-pan, 1+pan])

    loop = drums(style)
    # Short question and response. Keep an identifiable phrase inside each film.
    pattern = sorted(rng.sample([0, 2, 3, 5, 6, 7, 9, 10, 12, 14], rng.randint(4, 6)))
    motifs = []
    for _ in range(2):
        degree = rng.choice([2, 4, 6])
        phrase = []
        for step in pattern:
            degree = rng.choice([x for x in (0, 2, 3, 4, 6, 7, 8) if 0 < abs(x-degree) <= 4])
            phrase.append((step, degree, rng.uniform(.75, 1.0)))
        motifs.append(phrase)
    bass = rng.choice([(0, 3, 6, 10, 14), (0, 6, 9, 12), (0, 2, 7, 10, 15)])
    for bar, start in enumerate(range(0, length, len(loop)//2)):
        pos = bar * 4
        section = bar % 8
        offset = (bar % 2) * (len(loop)//2)
        size = min(length-start, len(loop)//2)
        root = changes[bar % 4]
        ending = start + 1.1 * RATE >= length
        if ending:
            note(pos, 0, 1, 2, .14, "chord")
            note(pos, 4, 2, 2, .10, "lead")
            break
        # Leave air before the melody comes back in.
        drop = section == 7
        if drop:
            size = min(size, len(loop)//4)
        backing[start:start+size] += loop[offset:offset+size]
        for step in bass[:1] if drop else bass:
            degree = root + (4 if step >= 12 and bar % 2 else 0)
            note(pos + step/4 + .04, degree, int(tonic + SCALE[degree % 7] +
                 12 * (degree // 7) < 29), .44 if step else .70, .19, "bass")
        for i, degree in enumerate((2, 4, 6, 8)):
            note(pos + .05 + .013*i, root + degree, 1, 1.8, .036, "chord", (i-1.5)*.28)
        if section != 6:
            for step, degree, velocity in motifs[bar % 2]:
                if drop and step >= 8:
                    continue
                if section in (3, 5) and step == pattern[-1]:
                    degree = 7
                if bar // 8 % 2 and step == pattern[0]:
                    degree = 4 if degree != 4 else 2
                note(pos + step/4 + (swing if step%2 else 0), root+degree, 2,
                     .52, .096*velocity, "lead", rng.uniform(-.14, .14))

    for delay, gain in ((.75, .21), (1.5, .09)):
        shift = round(beat*delay*RATE)
        backing[shift:] += gain * keys[:-shift, ::-1]
    backing += keys
    # Gentle saturation. Final loudness and fades are applied at AAC export.
    with wave.open(str(path), "wb") as wav:
        wav.setparams((2, 2, RATE, length, "NONE", ""))
        wav.writeframes((np.tanh(1.55 * backing) * 30000).astype("<i2").tobytes())
