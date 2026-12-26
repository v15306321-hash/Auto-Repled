"""Score a daily review locally on the runner, using original Sound drum breaks."""
from datetime import date
from pathlib import Path
import random
import subprocess
import wave

import imageio_ffmpeg
import numpy as np

RATE = 48000
BEATS = {"drift": 120, "rush": 144}
# Scale degrees in natural minor. Each phrase starts on the tonic.
CHANGES = ((0, -2, -3, -2), (0, 2, -3, -1), (0, -3, -2, -2),
           (0, -2, 0, -1), (0, -1, -3, -2), (0, 0, -2, -1))
SCALE = (0, 2, 3, 5, 7, 8, 10)


def groove(day, niche, earlier):
    # Alternate the tempo between the two slots even on a resumed run.
    n = date.fromisoformat(day).toordinal()
    if earlier:
        return "drift" if groove(day, earlier[0], ()) == "rush" else "rush"
    atmospheric = niche in ("clinic", "home", "coffee", "bakery", "hotel", "travel", "beauty")
    return "rush" if atmospheric != (n % 4 == 0) else "drift"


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
    tonic = rng.randint(34, 39)
    changes = rng.choice(CHANGES)
    swing = rng.uniform(0.01, 0.04)
    color = rng.uniform(0.4, 1.6)
    wide = style == "rush"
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
            phase += 2.2 * (1 - np.exp(-36*t))
            sound = np.tanh((2 + color) * np.sin(phase) + .62 * np.sin(2*phase))
            sound *= np.exp(-.85*t)
            attack = .012
        elif kind == "chord":
            sound = sum(np.sin(k*phase*(1+.004*pan))/k for k in range(1, 6))
            sound += .6*np.sin(phase*.994)
            sound *= np.exp(-.55*t)
            attack = .075
        elif wide:
            # Two slightly detuned sets of harmonics with a soft attack.
            sound = sum((np.sin(k*phase) + np.sin(k*phase*1.007)) *
                        np.exp(-.52*k*t) / k for k in range(1, 9))
            sound = np.tanh(sound * color)
            attack = .029
        else:
            # Sliding octave, with the bright edge fading before the sub.
            phase += color * 4 * (1 - np.exp(-14*t))
            sound = np.sin(phase) + .8*np.sin(phase*.5)
            sound += np.sin(2*phase + 2*np.sin(phase)) * np.exp(-9*t)
            sound = np.tanh(sound*2) * np.exp(-2*t)
            attack = .009
        sound *= level * (1 - np.exp(-t / attack)) * np.clip((sustain + release - t) / release, 0, 1)**2
        bus = backing if kind == "bass" else keys
        bus[start:start+len(t)] += sound[:, None] * np.array([1-pan, 1+pan])

    loop = drums(style)
    # Short question and response. Keep an identifiable phrase inside each film.
    pattern = sorted(rng.sample([0, 3, 6, 8, 10, 12, 14], rng.randint(3, 4)))
    motifs = []
    for _ in range(2):
        degree = rng.choice([2, 4, 6])
        phrase = []
        for step in pattern:
            degree = rng.choice([x for x in (0, 2, 3, 4, 6, 7, 8) if 0 < abs(x-degree) <= 4])
            phrase.append((step, degree, rng.uniform(.75, 1.0)))
        motifs.append(phrase)
    bass = rng.choice([(0, 6, 10, 14), (0, 6, 9, 12)]) if wide else (0, 3, 6, 10, 12)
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
                 12 * (degree // 7) < 29), .55 if step else .72, .205, "bass")
        for i, degree in enumerate((2, 4, 6, 8)):
            note(pos + .05 + .013*i, root + degree, 1, 3.3, .038 if wide else .019, "chord", (i-1.5)*.28)
        if section != 6:
            for step, degree, velocity in motifs[bar % 2]:
                if drop and step >= 8:
                    continue
                if section in (3, 5) and step == pattern[-1]:
                    degree = 7
                if bar // 8 % 2 and step == pattern[0]:
                    degree = 4 if degree != 4 else 2
                note(pos + step/4 + (swing if step%2 else 0), root+degree, 2,
                     1.12 if wide else .79, .118*velocity, "lead", rng.uniform(-.14, .14))

    # Duck the synth layers on each downbeat.
    pulse = (1 - .62*np.exp(-np.arange(round(RATE*beat))/(RATE*.105))).astype(np.float32)
    keys *= np.resize(pulse, length)[:, None]
    for delay, gain in ((.75, .29), (1.5, .15), (2.25, .08)):
        shift = round(beat*delay*RATE)
        backing[shift:] += gain * keys[:-shift, ::-1]
    backing += keys
    # Gentle saturation. Final loudness and fades are applied at AAC export.
    with wave.open(str(path), "wb") as wav:
        wav.setparams((2, 2, RATE, length, "NONE", ""))
        wav.writeframes((np.tanh(1.55 * backing) * 30000).astype("<i2").tobytes())
