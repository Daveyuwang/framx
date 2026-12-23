"""Tests for the check of the sound itself: a cut that stops it while it is still loud."""
import subprocess
from pathlib import Path

import numpy as np

from framx import lessons, media, sound, sound_checks, voice
from tests.helpers import IsolatedTestCase


class TestSoundStops(IsolatedTestCase):
    """Sound that a cut stops while it is still loud, in a file framx did not render. The sound is PCM, so each stop
    stays as abrupt as the cut made it."""

    def file(self, y: np.ndarray, name: str) -> Path:
        out = self.media_dir / f"{name}.mov"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x22313f:s=320x180:r=30",
                        "-f", "f32le", "-ar", str(sound.RATE), "-ac", "1", "-i", "-", "-shortest", "-c:v", "libx264",
                        "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le", str(out)],
                       input=y.astype(np.float32).tobytes(), check=True)
        return out

    @staticmethod
    def tone(*parts) -> np.ndarray:
        """A 1 kHz tone in parts of (seconds, dBFS) or (seconds, dBFS at the start, dBFS at the end), None for digital
        silence. Every 5 ms holds whole cycles, so each 5 ms the check measures has the level asked for."""
        out = []
        for seconds, a, *b in parts:
            n = round(seconds * sound.RATE)
            level = 10 ** (np.linspace(a, b[0] if b else a, n) / 20) if a is not None else np.zeros(n)
            out.append(np.sqrt(2) * level * np.sin(2 * np.pi * 1000 * np.arange(n) / sound.RATE))
        return np.concatenate(out)

    def test_a_cut_on_a_fading_tail_passes_and_one_that_stops_loud_sound_is_flagged(self):
        """A narrated line in a room with a 0.8 s reverb tail, cut once and joined to the next line after 15 ms of
        digital silence, as a render joins two clips. Cut on the room's tail in the pause after "tool.", where the
        sound is still loud enough that 0.4.0 took the stop for a word cut off, the stop is found and passes as a faded
        tail. Cut just after the loudest 5 ms of the line past its first 0.2 s, inside a word, it is flagged. The voice
        is fixed: each voice speaks the line with its own timing and loudness."""
        if "Samantha" not in voice.voices("en"):
            self.skipTest("the Samantha voice is not installed on this Mac")
        lines = voice.narrate("We spent the whole summer building this tool. It reads every caption on the screen.",
                              self.media_dir / "talk.wav", voice="Samantha")["lines"]
        dry = sound.decode(str(self.media_dir / "talk.wav"))[:, 0].astype(np.float64)
        rate, hop = sound.RATE, int(0.005 * sound.RATE)
        rng = np.random.default_rng(1)
        ir = rng.standard_normal(int(0.96 * rate)) * np.exp(-6.9 * np.arange(int(0.96 * rate)) / rate / 0.8)
        y = np.r_[dry, np.zeros(int(0.3 * rate))]
        n = len(y) + len(ir)
        y += 0.6 * np.fft.irfft(np.fft.rfft(dry, n) * np.fft.rfft(ir / np.sqrt(np.sum(ir ** 2)), n), n)[:len(y)]
        y += 1e-3 * rng.standard_normal(len(y))
        y *= 0.5 / np.abs(y).max()
        env = 20 * np.log10(np.sqrt((y[:len(y) // hop * hop].reshape(-1, hop) ** 2).mean(axis=1)) + 1e-9)
        level = np.median(env[env > -45])  # the check's voice level: 0.4.0 flagged abrupt stops within 12 dB of it
        end, after = round(lines[0]["e"] / 0.005), round(lines[1]["s"] / 0.005)
        tail = max(k for k in range(end - 20, after) if env[k - 1] > level - 12)  # the latest such stop in the pause
        loud = 40 + int(np.argmax(env[40:end])) + 1  # the check leaves out the first 0.1 s
        cut = lambda k, name: self.file(np.r_[y[:k * hop], np.zeros(int(0.015 * rate)), y[(after - 20) * hop:]], name)

        tailed = cut(tail, "tail")
        self.assertEqual(sound_checks.sound_problems(tailed, None), [])
        stop, = [s for s in sound_checks.stops(sound_checks.envelope(sound.decode(str(tailed)))) if abs(s[0] - tail * 0.005) <= 0.011]
        self.assertGreaterEqual(stop[1], sound_checks.FADED)  # judged: it falls far enough from its peak
        self.assertLessEqual(stop[2], sound_checks.RISEN)  # and nothing starts again just before it
        found = sound_checks.sound_problems(cut(loud, "loud"), None)
        self.assertEqual(len(found), 1, found)
        self.assertAlmostEqual(found[0]["at"], loud * 0.005, delta=0.011)
        self.assertIn("stops abruptly", found[0]["detail"])
        self.assertIn("while it is still loud", found[0]["detail"])
        self.assertEqual(lessons.kind(found[0]["detail"]), "clipped_word")

    def test_a_loud_stop_soon_after_one_that_passes_is_judged_on_its_own(self):
        """A word fades from -10 to -30 dBFS and is cut at 1.35 s; after 15 ms of digital silence, a 0.15 s piece of the
        next word is cut while still at -14 dBFS. The first stop ends a faded tail and passes. The second, 0.165 s
        later, stops loud sound just after the join's silence and is reported."""
        y = self.tone((0.3, None), (0.7, -21), (0.35, -10, -30), (0.015, None), (0.15, -14), (0.5, None))
        found = sound_checks.sound_problems(self.file(y, "pieces"), None)
        self.assertEqual([round(p["at"], 2) for p in found], [1.51], found)
        self.assertIn("still loud, after digital silence in the 0.2 s before", found[0]["detail"])

    def test_a_loud_stop_is_described_past_the_level_that_passes(self):
        """A stop 11.7 dB below its peak fails the 12 dB that passes, and one 6.2 dB above the quietest moment before it
        fails the 6 dB that passes: the message gives 11 and 7, not the 12 and 6 that pass."""
        fell = self.tone((0.3, None), (0.7, -16), (0.1, -10), (0.1, -10, -21.7), (0.2, -21.7), (0.6, None))
        rose = self.tone((0.3, None), (0.7, -16), (0.2, -30), (0.05, -23.8), (0.55, None))
        found = [sound_checks.sound_problems(self.file(y, name), None) for y, name in ((fell, "fell"), (rose, "rose"))]
        self.assertEqual([len(f) for f in found], [1, 1], found)
        self.assertIn("still loud, 11 dB below its peak in the half second before", found[0][0]["detail"])
        self.assertIn("still loud, 7 dB above a quieter moment in the 0.2 s before", found[1][0]["detail"])
