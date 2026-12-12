"""Original stereo cues for the three edits. All times in seconds."""

import wave

import numpy as np

RATE = 48000
TAU = 2 * np.pi


def score(path, name, duration):
    random = np.random.default_rng(173)
    t = np.arange(round(duration * RATE)) / RATE
    channels = []
    for side in (-1, 1):
        mix = np.zeros_like(t)
        noise = random.normal(size=len(t))
        high = np.diff(noise, prepend=0)

        def note(start, midi, volume, decay, pan=0, attack=0.008):
            # A soft attack, a detuned pair and an inharmonic tine.
            begin = round(start * RATE)
            u = t[: min(len(t) - begin, round((attack + decay * 6) * RATE))]
            p = TAU * 440 * 2 ** ((midi - 69) / 12) * u
            body = 0.72 * np.sin(p) + 0.28 * np.sin((1 + side * 0.0019) * p)
            body += 0.24 * np.exp(-3 * u) * np.sin(2.006 * p) + 0.13 * np.exp(-9 * u) * np.sin(4.09 * p)
            env = np.minimum(u / attack, 1) * np.exp(-u / decay)
            mix[begin : begin + len(u)] += volume * (1 + side * pan) * env * body

        def hit(start, strength, bass=False):
            begin = round(start * RATE)
            u = t[: min(len(t) - begin, RATE // 2)]
            part = mix[begin : begin + len(u)]
            if bass:
                part += (
                    strength
                    * np.sin(TAU * (53 * u - 1.7 * np.exp(-u * 64)))
                    * np.exp(-u * 14)
                    * np.minimum(1000 * u, 1)
                )
            else:
                part += strength * high[begin : begin + len(u)] * np.exp(-u * 120)

        if name == "paris":
            # A sparse rising phrase opens into a sustained chord above the roofs.
            for at, pitch, level in [
                (0.28, 62, 0.13),
                (1.42, 69, 0.085),
                (1.875, 65, 0.1),
                (2.85, 76, 0.042),
                (3.5, 38, 0.25),
                (3.55, 57, 0.095),
                (4.5, 62, 0.08),
                (5.6, 64, 0.073),
                (6.8, 34, 0.19),
                (6.84, 53, 0.08),
                (7.3, 69, 0.062),
                (8.4, 72, 0.07),
                (9.25, 41, 0.14),
                (9.32, 64, 0.083),
                (10.35, 65, 0.06),
                (12.12, 74, 0.085),
            ]:
                note(at, pitch, level, 1.28 if pitch > 48 else 2.25, 0.23 * np.sin(at * 3))
                note(at + 0.28, pitch, 0.21 * level, 1.36, -0.29 * np.sin(at * 3), 0.064)
            for at, keys in [(2.1, [50, 57, 64]), (5.5, [46, 53, 60]), (8, [41, 57, 64, 72])]:
                for key in keys:
                    note(at, key, 0.069, 2.5, 0.21 * np.sin(key), 1.6)
            air = np.convolve(noise, np.ones(320) / 320, mode="same")
            mix += air * (
                0.23
                + 0.84 * np.exp(-(((t - 3.5 - side * 0.2) / 0.84) ** 2))
                + 0.55 * np.exp(-(((t - 10.7) / 1.6) ** 2))
            )
            mix *= 1 - 0.7 * np.clip((t - 11.55) / 0.45, 0, 1)
        elif name == "mono":
            for at in [0.64, 0.84, 0.99, 1.12, 1.24, 1.36, 1.49, 1.64, 1.85]:
                hit(at, 0.054)
                note(at, 85, 0.052, 0.027, 0.12, 0.001)
            for i in range(34):
                at = 2.5 + i * 0.25
                if i % 8 in (0, 3, 6):
                    hit(at, 0.39, True)
                    note(at, [38, 41, 43, 36, 38][i // 8], 0.22, 0.17)
                if i % 4 == 2:
                    hit(at, 0.092)
                hit(at + 0.123, 0.021)
            for i, pitch in enumerate([69, 72, 74, 65, 67, 69, 62, 65, 69, 72, 76, 74, 81, 79]):
                at = 2.5 + i * 0.5 + (i % 2) * 0.125
                note(at, pitch, 0.14, 0.18, 0.33 * (-1) ** i)
                note(at + 0.185, pitch, 0.05, 0.15, -0.23 * (-1) ** i)
            for at, pitch in [(8, 74), (8.25, 81), (10, 69), (10.25, 72), (10.5, 74)]:
                note(at, pitch, 0.154, 0.46)
        else:
            for i in range(20):
                note(0.15 + i * 0.5, [53, 60, 69, 65, 50, 57, 65, 64][i % 8], 0.082, 0.31, 0.25 * (-1) ** i)
            for at in (1.88, 4.06, 8.25, 9.06):
                hit(at, 0.047)
                note(at, 83, 0.101, 0.07)
            for i, pitch in enumerate([62, 69, 76]):
                note(9.89 + 0.095 * i, pitch, 0.13, 0.45)
        channels.append(mix * np.clip(np.minimum(t / 0.08, (duration - t) / 0.58), 0, 1))
    samples = np.stack(channels, axis=1)
    with wave.open(str(path), "wb") as stream:
        stream.setparams((2, 2, RATE, 0, "NONE", ""))
        stream.writeframes((samples * (28000 / np.max(np.abs(samples)))).astype("<i2").tobytes())
