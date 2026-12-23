"""Sound sync: J-cuts, L-cuts, pinned audio cues, sample-accurate mixing, captions and handoffs."""
import json
import subprocess
import tempfile
import threading
import wave
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path

import numpy as np

from framx import (app, briefing, capcheck, captioning, checks, export, lessons, media, memory, render, review, self_review,
                   sound, spoken_words, timeline, timeline_checks)
from tests.helpers import IsolatedTestCase, make_index, make_music, sample_words


def _pcm_video(path: Path, duration: float, audio_filter: str | None = "sine=f=440:r=48000",
               fps: int | str = 30, size: str = "160x90") -> Path:
    """Tiny PCM-audio MOV (or silent MOV when audio_filter is None) for sample-exact tests."""
    args = [media.ffmpeg(), "-v", "error", "-y",
            "-f", "lavfi", "-i", f"color=c=0x203040:s={size}:r={fps}:d={duration:.4f}"]
    if audio_filter is not None:
        args += ["-f", "lavfi", "-i", f"{audio_filter}:d={duration:.4f}",
                 "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                 "-c:a", "pcm_s16le", "-ar", str(sound.RATE), "-ac", "2", "-shortest", str(path)]
    else:
        args += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-an", str(path)]
    subprocess.run(args, check=True)
    return path


def _click_wav(path: Path, duration: float = 0.5, peak_at: float = 0.05) -> Path:
    """Stereo 48 kHz WAV with a single crisp 2 ms cosine-windowed impulse peaking at `peak_at` seconds."""
    sr = sound.RATE
    n = int(round(duration * sr))
    x = np.zeros(n, np.float32)
    center = int(round(peak_at * sr))
    half = sr // 1000  # 1 ms each side, well clear of the 5 ms start ramp when peak_at >= 0.02
    a, b = max(0, center - half), min(n, center + half + 1)
    k = np.arange(a, b) - center
    x[a:b] = (0.8 * np.cos(0.5 * np.pi * k / half) ** 2).astype(np.float32)
    stereo = np.stack([x, x], axis=1)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes((np.clip(stereo, -1, 1) * 32767).astype(np.int16).tobytes())
    return path


class SoundSyncMedia(IsolatedTestCase):
    """Shared tiny synthetic media created once for the module."""

    @classmethod
    def setUpClass(cls):
        cls._media = tempfile.TemporaryDirectory(prefix="framx-sound-sync-")
        d = Path(cls._media.name)
        cls.steady = _pcm_video(d / "steady.mov", 4.0, "sine=f=440:r=48000", fps=30)
        cls.low = _pcm_video(d / "low.mov", 4.0, "sine=f=300:r=48000", fps=30)
        cls.high = _pcm_video(d / "high.mov", 4.0, "sine=f=900:r=48000", fps=30)
        cls.ntsc = _pcm_video(d / "ntsc.mov", 4.0, "sine=f=440:r=48000", fps="30000/1001")
        cls.silent_vid = _pcm_video(d / "silent.mov", 3.0, None, fps=30)
        cls.click = _click_wav(d / "click.wav", duration=0.4, peak_at=0.05)
        cls.music = make_music(d / "beat.wav", duration=6.0, bpm=120.0)
        cls.narr = _pcm_video(d / "narr.mov", 4.0, "sine=f=520:r=48000", fps=30)
        cls.still = d / "still.png"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi",
                        "-i", "color=c=0x304050:s=160x90:d=0.1", "-frames:v", "1", str(cls.still)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls._media.cleanup()


class TestPinSync(SoundSyncMedia):

    def test_pinned_click_moves_by_exact_samples_on_12_frame_trim_while_music_and_narration_hold(self):
        # Two clips at 30 fps; clip 1 is trimmed by 12 frames (0.400 s = 19,200 samples).
        # The pinned click on clip 2 moves by -19,200 samples; music beat samples stay fixed; narration plays once.
        def build(clip1_out: float, include_only: str = "all") -> dict:
            audio = []
            if include_only in ("all", "click"):
                audio.append({"source": str(self.click), "pin": {"source": str(self.high), "at": 1.2, "sync": 0.05}})
            if include_only in ("all", "music"):
                audio.append({"source": str(self.music), "role": "music", "start": 0.0, "in": 0.0, "gain": 0.0})
            if include_only in ("all", "narr"):
                audio.append({"source": str(self.narr), "role": "voice", "start": 0.2, "in": 0.0, "end": 2.2})
            return timeline.normalize({
                "size": "160x90", "fps": 30, "captions": False, "loudness": None,
                "video": [
                    {"source": str(self.low), "in": 0.0, "out": clip1_out, "mute": True},
                    {"source": str(self.high), "in": 0.5, "out": 2.5, "mute": True},
                ],
                "audio": audio,
            })

        # 1. Pinned click single-track stem moves by exactly -12 frames (-19,200 samples).
        n_before = build(2.0, "click")
        n_after = build(1.6, "click")
        self.assertEqual(n_before["audio"][0]["role"], "effect")
        self.assertIsNone(n_before["audio"][0]["under"])
        self.assertFalse(n_before["audio"][0]["lost"])
        self.assertEqual(n_before["audio"][0]["anchor"]["clip"], 1)
        self.assertAlmostEqual(n_before["audio"][0]["anchor"]["resolved_at"], 2.7, places=6)
        self.assertAlmostEqual(n_after["audio"][0]["anchor"]["resolved_at"], 2.3, places=6)

        x_before = sound.mix(n_before)[0][:, 0]
        x_after = sound.mix(n_after)[0][:, 0]
        peak_before = int(np.argmax(np.abs(x_before)))
        peak_after = int(np.argmax(np.abs(x_after)))
        self.assertEqual(peak_before, round(2.7 * sound.RATE))
        self.assertEqual(peak_after, round(2.3 * sound.RATE))
        self.assertEqual(peak_before - peak_after, 12 * sound.RATE // 30)

        # 2. Music stem stays on the output clock: exact sample equality across the shared length.
        m_before = sound.mix(build(2.0, "music"))[0]
        m_after = sound.mix(build(1.6, "music"))[0]
        shared = min(len(m_before), len(m_after)) - sound.RATE // 100  # exclude final 5 ms fade-out
        self.assertTrue(np.array_equal(m_before[:shared], m_after[:shared]))

        # 3. Narration stem plays once from 0.2 s to 2.2 s with no gap and no doubling.
        v_after = sound.mix(build(1.6, "narr"))[0][:, 0]
        start_s, end_s = round(0.2 * sound.RATE), round(2.2 * sound.RATE)
        self.assertEqual(float(np.abs(v_after[:start_s]).max()), 0.0)
        self.assertEqual(float(np.abs(v_after[end_s:]).max()), 0.0)
        steady = float(np.abs(v_after[start_s + 480:start_s + 960]).max())
        self.assertGreater(steady, 0.05)
        for ms in range(210, 2190, 20):
            lvl = float(np.abs(v_after[round(ms / 1000 * sound.RATE):round((ms + 5) / 1000 * sound.RATE)]).max())
            self.assertGreater(lvl, 0.9 * steady)
            self.assertLess(lvl, 1.1 * steady)

        # 4. Combined timeline keeps 1:1 track indexing and exact stats alignment.
        both = build(1.6, "all")
        self.assertEqual(len(both["audio"]), 3)
        _, stats = sound.mix(both)
        self.assertEqual(len(stats["tracks"]), 3)

    def test_pin_keeps_sub_millisecond_precision_at_ntsc_fps(self):
        # 29.97 fps (30000/1001): 12 frames = 0.4004 s = 19,219.2 samples (not a 1 ms multiple).
        fps = Fraction(30000, 1001)
        def make_n(frames_first: int) -> dict:
            return timeline.normalize({
                "size": "160x90", "fps": "30000/1001", "captions": False, "loudness": None,
                "video": [
                    {"source": str(self.ntsc), "in": 0.0, "out": float(frames_first / fps), "mute": True},
                    {"source": str(self.high), "in": 0.5, "out": 2.5, "mute": True},
                ],
                "audio": [{"source": str(self.click), "pin": {"source": str(self.high), "at": 1.2, "sync": 0.05}}],
            })

        n1, n2 = make_n(60), make_n(48)
        t1 = float(Fraction(n1["video"][1]["start"], 1) / fps + Fraction("0.7"))
        t2 = float(Fraction(n2["video"][1]["start"], 1) / fps + Fraction("0.7"))
        self.assertAlmostEqual(n1["audio"][0]["anchor"]["resolved_at"], t1, places=6)
        self.assertAlmostEqual(n2["audio"][0]["anchor"]["resolved_at"], t2, places=6)
        p1 = int(np.argmax(np.abs(sound.mix(n1)[0][:, 0])))
        p2 = int(np.argmax(np.abs(sound.mix(n2)[0][:, 0])))
        self.assertLessEqual(abs(p1 - round(t1 * sound.RATE)), 1)
        self.assertLessEqual(abs(p2 - round(t2 * sound.RATE)), 1)
        self.assertEqual(p1 - p2, round((t1 - t2) * sound.RATE))

    def test_pin_head_trim_speed_reverse_until_and_duplicate_clip_note(self):
        # Head trim when start_exact < 0: sync=0.25 at output 0.10 -> start=0, in=0.15; cue transient lands at 0.10 s.
        click25 = _click_wav(self.media_dir / "click25.wav", duration=0.5, peak_at=0.25)
        n_head = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [{"source": str(self.high), "in": 1.0, "out": 2.5, "mute": True}],
            "audio": [{"source": str(click25), "pin": {"source": str(self.high), "at": 1.1, "sync": 0.25}}],
        })
        a = n_head["audio"][0]
        self.assertFalse(a["lost"])
        self.assertEqual(a["start"], 0.0)
        self.assertAlmostEqual(a["in"], 0.15, places=6)
        peak = int(np.argmax(np.abs(sound.mix(n_head)[0][:, 0])))
        self.assertLessEqual(abs(peak - round(0.1 * sound.RATE)), 2)

        # Speed & reverse on pinned clip: in=1.0, out=3.0, speed=2, reverse=True -> at=1.5 plays at (3.0-1.5)/2 = 0.75 s.
        n_rev = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [{"source": str(self.high), "in": 1.0, "out": 3.0, "speed": 2, "reverse": True, "mute": True}],
            "audio": [{"source": str(self.click), "pin": {"source": str(self.high), "at": 1.5, "sync": 0.05}}],
        })
        self.assertAlmostEqual(n_rev["audio"][0]["anchor"]["resolved_at"], 0.75, places=6)
        self.assertAlmostEqual(n_rev["audio"][0]["start"], 0.70, places=6)

        # `until` inside the same clip ends at t_until; `until` past clip end clamps to clip end with note.
        n_until = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [
                {"source": str(self.high), "in": 0.5, "out": 1.5, "mute": True},
                {"source": str(self.low), "in": 0.0, "out": 1.5, "mute": True},
            ],
            "audio": [
                {"source": str(self.steady), "pin": {"source": str(self.high), "at": 0.7, "until": 1.2}},
                {"source": str(self.steady), "pin": {"source": str(self.high), "at": 0.7, "until": 2.0}},
            ],
        })
        self.assertAlmostEqual(n_until["audio"][0]["start"], 0.2, places=6)
        self.assertAlmostEqual(n_until["audio"][0]["end"], 0.7, places=6)
        self.assertIsNone(n_until["audio"][0]["anchor"]["note"])
        self.assertAlmostEqual(n_until["audio"][1]["end"], 1.0, places=6)
        self.assertIn("clamped", n_until["audio"][1]["anchor"]["note"])

        # Duplicate moment across two clips: first clip wins with a note.
        n_dup = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [
                {"source": str(self.high), "in": 0.5, "out": 1.5, "mute": True},
                {"source": str(self.high), "in": 0.5, "out": 1.5, "mute": True},
            ],
            "audio": [{"source": str(self.click), "pin": {"source": str(self.high), "at": 1.0, "sync": 0.05}}],
        })
        self.assertEqual(n_dup["audio"][0]["anchor"]["clip"], 0)
        self.assertIn("2 clips", n_dup["audio"][0]["anchor"]["note"])

    def test_trimmed_away_moment_yields_lost_true_and_silence(self):
        n = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [
                {"source": str(self.low), "in": 0.0, "out": 1.0, "mute": True},
                {"source": str(self.high), "in": 1.5, "out": 2.5, "mute": True},
            ],
            "audio": [
                {"source": str(self.click), "pin": {"source": str(self.high), "at": 0.8, "sync": 0.05}},
                {"source": str(self.narr), "role": "voice", "pin": {"source": str(self.high), "at": 0.8}},
            ],
        })
        self.assertEqual(len(n["audio"]), 2)
        for a in n["audio"]:
            self.assertTrue(a["lost"])
            self.assertEqual(a["start"], 0.0)
            self.assertEqual(a["end"], 0.0)
            self.assertTrue(a["anchor"]["lost"])
            self.assertIsNone(a["anchor"]["clip"])
            self.assertIn("does not play", a["anchor"]["reason"])
        mixed, stats = sound.mix(n)
        self.assertEqual(float(np.abs(mixed).max()), 0.0)
        self.assertEqual(len(stats["tracks"]), 2)
        self.assertTrue(all(t.get("lost") for t in stats["tracks"]))
        # Lost voice track produces no speech spans.
        make_index(self.narr, sample_words())
        self.assertEqual(spoken_words.speech_of(n), [])

    def test_profile_music_defaults_skip_pinned_tracks_and_snap_resolves_before_pin(self):
        # Save profile music defaults (duck, music_fade, music under) and verify with_defaults leaves pinned effect alone.
        memory.set_defaults("promo", {"duck": True, "music_fade": 1.5, "music": 16.0})
        tl = {
            "size": "160x90", "fps": 30, "captions": False, "purpose": "promo", "snap": "beats",
            "video": [
                {"source": str(self.low), "in": 0.0, "out": 1.12, "mute": True},
                {"source": str(self.high), "in": 0.5, "out": 2.2, "mute": True},
            ],
            "audio": [
                {"source": str(self.click), "pin": {"source": str(self.high), "at": 1.2, "sync": 0.05}},
                {"source": str(self.music), "start": 0.0, "in": 0.0},
            ],
        }
        defaulted, applied = render.with_defaults(tl, memory.defaults("promo"))
        pinned_req = defaulted["audio"][0]
        self.assertNotIn("duck", pinned_req)
        self.assertNotIn("fade_out", pinned_req)
        self.assertNotIn("under", pinned_req)
        self.assertIn("duck", defaulted["audio"][1])
        self.assertEqual(applied.get("music_fade"), 1.5)

        # Normalize with snap="beats": pinned track is ignored by beat_marks and resolves to clip 2's post-snap time.
        n = timeline.normalize(defaulted)
        self.assertIsNotNone(n["snap"])
        c2 = n["video"][1]
        expected_at = float(Fraction(c2["start"], 1) / Fraction(30) + Fraction("1.2") - Fraction(str(c2["in"])))
        self.assertAlmostEqual(n["audio"][0]["anchor"]["resolved_at"], expected_at, places=6)
        self.assertEqual(n["audio"][0]["role"], "effect")
        self.assertIsNone(n["audio"][0]["duck"])
        self.assertIsNone(n["audio"][0]["under"])


class TestSplitEdits(SoundSyncMedia):

    def test_j_cut_and_l_cut_crossfades_hold_level_and_place_audio_accurately(self):
        # Same steady 440 Hz tone split with J-cut and L-cut: 5 ms crossfade holds level within [-1 dB, +2 dB].
        for kind, v_clips, edge_ms in [
            ("j_cut", [{"source": str(self.steady), "in": 0.0, "out": 1.0},
                       {"source": str(self.steady), "in": 1.0, "out": 2.0, "j_cut": 0.4}], 600),
            ("l_cut", [{"source": str(self.steady), "in": 0.0, "out": 1.0, "l_cut": 0.4},
                       {"source": str(self.steady), "in": 1.0, "out": 2.0}], 1400),
        ]:
            with self.subTest(kind=kind):
                n = timeline.normalize({"size": "160x90", "fps": 30, "captions": False, "loudness": None, "video": v_clips})
                self.assertEqual(timeline.sound_runs(n), [[0], [1]])
                x = sound.mix(n)[0][:, 0]
                peak = lambda t: float(np.abs(x[round(t * sound.RATE):round(t * sound.RATE) + 48]).max())
                steady = peak(0.2)
                levels = [peak(t / 1000) / steady for t in range(edge_ms - 25, edge_ms + 25)]
                self.assertLess(max(levels), 10 ** (2 / 20))
                self.assertGreater(min(levels), 10 ** (-1 / 20))

        # Distinct frequencies (300 Hz vs 900 Hz): verify which clip sounds during the overhang window.
        def dominant_hz(x_slice: np.ndarray) -> float:
            spec = np.abs(np.fft.rfft(x_slice))
            freqs = np.fft.rfftfreq(len(x_slice), 1 / sound.RATE)
            return float(freqs[int(np.argmax(spec))])

        n_j = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [{"source": str(self.low), "in": 0.0, "out": 1.0},
                      {"source": str(self.high), "in": 1.0, "out": 2.0, "j_cut": 0.4}],
        })
        xj = sound.mix(n_j)[0][:, 0]
        self.assertAlmostEqual(dominant_hz(xj[round(0.2 * sound.RATE):round(0.4 * sound.RATE)]), 300.0, delta=15.0)
        self.assertAlmostEqual(dominant_hz(xj[round(0.7 * sound.RATE):round(0.9 * sound.RATE)]), 900.0, delta=15.0)

        n_l = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [{"source": str(self.low), "in": 0.0, "out": 1.0, "l_cut": 0.4},
                      {"source": str(self.high), "in": 1.0, "out": 2.0}],
        })
        xl = sound.mix(n_l)[0][:, 0]
        self.assertAlmostEqual(dominant_hz(xl[round(1.1 * sound.RATE):round(1.3 * sound.RATE)]), 300.0, delta=15.0)
        self.assertAlmostEqual(dominant_hz(xl[round(1.6 * sound.RATE):round(1.8 * sound.RATE)]), 900.0, delta=15.0)

    def test_l_cut_and_j_cut_under_muted_or_silent_neighbours(self):
        # L-cut under a muted sped-up cutaway and J-cut under a muted reversed cutaway, plus color/title cards.
        n_l = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [
                {"source": str(self.low), "in": 0.0, "out": 1.0, "l_cut": 0.4},
                {"source": str(self.high), "in": 0.0, "out": 2.0, "speed": 2.0, "mute": True},
            ],
        })
        xl = np.abs(sound.mix(n_l)[0][:, 0])
        self.assertGreater(float(xl[round(1.1 * sound.RATE):round(1.35 * sound.RATE)].mean()), 0.05)
        self.assertEqual(float(xl[round(1.42 * sound.RATE):].max()), 0.0)

        n_j = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [
                {"color": "#101014", "duration": 1.0},
                {"source": str(self.high), "in": 1.0, "out": 2.0, "j_cut": 0.4},
            ],
        })
        xj = np.abs(sound.mix(n_j)[0][:, 0])
        self.assertEqual(float(xj[:round(0.58 * sound.RATE)].max()), 0.0)
        self.assertGreater(float(xj[round(0.65 * sound.RATE):round(0.95 * sound.RATE)].mean()), 0.05)

        # Middle clip carrying both j_cut and l_cut over silent cards on either side.
        n_both = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [
                {"color": "#101014", "duration": 1.0},
                {"source": str(self.steady), "in": 1.0, "out": 2.0, "j_cut": 0.3, "l_cut": 0.3},
                {"title": ["End"], "duration": 1.0},
            ],
        })
        xb = np.abs(sound.mix(n_both)[0][:, 0])
        self.assertEqual(float(xb[:round(0.68 * sound.RATE)].max()), 0.0)
        self.assertGreater(float(xb[round(0.75 * sound.RATE):round(2.25 * sound.RATE)].mean()), 0.05)
        self.assertEqual(float(xb[round(2.32 * sound.RATE):].max()), 0.0)

    def test_captions_and_words_json_follow_l_cut_and_j_cut(self):
        # low.mov words: Hello (0.30-0.55), world. (0.68-1.05), Build (1.70-1.95), fast. (2.10-2.50)
        make_index(self.low, sample_words())
        make_index(self.high, [
            {"w": "Lead", "s": 0.65, "e": 0.90, "on": 0.63, "off": 0.92, "cut_after": 0.95, "cut_db": -60.0, "p": 0.95},
            {"w": "in.", "s": 1.15, "e": 1.45, "on": 1.13, "off": 1.48, "cut_after": 1.55, "cut_db": -60.0, "p": 0.95},
        ])

        # L-cut: picture cuts at 0.80 (mid-"world."), l_cut=0.5 extends sound to 1.30 -> "world." kept, no clipped finding.
        out_l = self.root / "lcut.mp4"
        res_l = render.render_timeline({
            "size": "320x180", "fps": 30, "captions": True,
            "video": [
                {"source": str(self.low), "in": 0.2, "out": 0.8, "l_cut": 0.5},
                {"color": "#101014", "duration": 1.0},
            ],
        }, out_l, dry_run=True)
        self.assertEqual([f for f in res_l["clipped"] if "cuts into" in f], [])
        words_l = json.loads(Path(res_l["words"]["path"]).read_text())["words"]
        self.assertEqual([w["w"] for w in words_l], ["Hello", "world."])
        self.assertAlmostEqual(words_l[1]["s"], 0.48, places=2)  # 0.0 + (0.68 - 0.20)
        cues_l = [t for _, _, t in captioning.plain(captioning.caption_cues(res_l["timeline"], spoken_words.speech_of(res_l["timeline"]))[0])]
        self.assertTrue(any("world." in t for t in cues_l))

        # J-cut: clip 1 (low, 0.2-1.2 -> 1.0 s) has its end trimmed by clip 2's j_cut=0.45 (to 0.75, dropping "world."
        # and clipping at 0.75), while clip 2 (high, 1.0-1.6, j_cut=0.45 -> sound starts at 0.55) brings in "Lead".
        out_j = self.root / "jcut.mp4"
        res_j = render.render_timeline({
            "size": "320x180", "fps": 30, "captions": True,
            "video": [
                {"source": str(self.low), "in": 0.2, "out": 1.2},
                {"source": str(self.high), "in": 1.0, "out": 1.6, "j_cut": 0.45},
            ],
        }, out_j, dry_run=True)
        words_j = json.loads(Path(res_j["words"]["path"]).read_text())["words"]
        by_word = {w["w"]: w for w in words_j}
        self.assertIn("Hello", by_word)
        self.assertNotIn("world.", by_word)  # trimmed by clip 2's j_cut
        self.assertIn("Lead", by_word)       # heard during clip 2's j_cut overhang
        self.assertIn("in.", by_word)
        # "Lead" at source 0.65 plays at output (1.0 - 0.45) + (0.65 - 0.55) = 0.65 s (before clip 2's picture at 1.0 s).
        self.assertAlmostEqual(by_word["Lead"]["s"], 0.65, places=2)
        # Clipped-word check runs at the moved edge (0.75 cuts into "world." 0.66-1.12 on clip 1).
        self.assertTrue(any("world." in m for m in res_j["clipped"]))

    def test_mid_word_l_cut_continuation_track_has_no_false_clipped_word_and_keeps_word(self):
        make_index(self.steady, sample_words())
        # Clip 1 ends at 0.80 (inside "world." 0.66-1.12); audio 1 continues from 0.80 at t=0.60 across a cutaway,
        # ending cleanly in the pause at source 1.40 (t=1.20, between "world." 1.12 and "Build" 1.68).
        for label, audio_entry in [
            ("absolute", {"source": str(self.steady), "role": "voice", "start": 0.6, "in": 0.8, "end": 1.2}),
            ("pinned", {"source": str(self.steady), "role": "voice", "in": 0.8,
                        "pin": {"source": str(self.steady), "at": 0.8}}),
        ]:
            with self.subTest(mode=label):
                out = self.root / f"handoff-{label}.mp4"
                res = render.render_timeline({
                    "size": "320x180", "fps": 30, "captions": True,
                    "video": [
                        {"source": str(self.steady), "in": 0.2, "out": 0.8},
                        {"color": "#101014", "duration": 0.6},
                    ],
                    "audio": [audio_entry],
                }, out, dry_run=True)
                n = res["timeline"]
                self.assertEqual([f for f in timeline_checks.timeline_findings(n) if f["kind"] == "clipped_word"], [])
                words = json.loads(Path(res["words"]["path"]).read_text())["words"]
                self.assertEqual([w["w"] for w in words], ["Hello", "world."])
                self.assertAlmostEqual(words[1]["s"], 0.48, places=2)
                cues = [t for _, _, t in captioning.plain(captioning.caption_cues(n, spoken_words.speech_of(n))[0])]
                self.assertIn("Hello world.", cues)

        # If the voice track is shifted out of sync (not a continuation), both clipped edges are still reported.
        shifted = timeline.normalize({
            "size": "320x180", "fps": 30, "captions": True,
            "video": [
                {"source": str(self.steady), "in": 0.2, "out": 0.8},
                {"color": "#101014", "duration": 1.5},
            ],
            "audio": [{"source": str(self.steady), "role": "voice", "start": 1.0, "in": 0.8, "end": 1.8}],
        })
        clipped = [f for f in timeline_checks.timeline_findings(shifted) if f["kind"] == "clipped_word"]
        self.assertEqual(len(clipped), 2)

    def test_preview_pcm_cache_key_reacts_to_j_cut_and_l_cut(self):
        base = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [{"source": str(self.low), "in": 0.0, "out": 1.0},
                      {"source": str(self.high), "in": 1.0, "out": 2.0}],
        })
        with_j = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [{"source": str(self.low), "in": 0.0, "out": 1.0},
                      {"source": str(self.high), "in": 1.0, "out": 2.0, "j_cut": 0.3}],
        })
        with_l = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [{"source": str(self.low), "in": 0.0, "out": 1.0, "l_cut": 0.3},
                      {"source": str(self.high), "in": 1.0, "out": 2.0}],
        })
        p0, _, m0 = sound.preview_pcm(base, self.root)
        pj, _, mj = sound.preview_pcm(with_j, self.root)
        pl, _, ml = sound.preview_pcm(with_l, self.root)
        self.assertEqual((m0, mj, ml), ("full mix", "full mix", "full mix"))
        self.assertNotEqual(p0.read_bytes(), pj.read_bytes())
        self.assertNotEqual(p0.read_bytes(), pl.read_bytes())
        self.assertNotEqual(pj.read_bytes(), pl.read_bytes())
        # Second call for the same j_cut timeline hits the cache.
        _, _, mj2 = sound.preview_pcm(with_j, self.root)
        self.assertEqual(mj2, "cached full mix")


class TestValidationAndAdditivity(SoundSyncMedia):

    def test_normalize_adds_no_new_keys_without_j_cut_l_cut_or_pin(self):
        n = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False,
            "video": [{"source": str(self.low), "in": 0.0, "out": 1.0},
                      {"source": str(self.high), "in": 1.0, "out": 2.0}],
            "audio": [{"source": str(self.music), "start": 0.0, "end": 2.0}],
        })
        for c in n["video"]:
            self.assertNotIn("j_cut", c)
            self.assertNotIn("l_cut", c)
        for a in n["audio"]:
            self.assertNotIn("anchor", a)
            self.assertNotIn("lost", a)

    def test_j_cut_and_l_cut_refusals(self):
        v1 = {"source": str(self.low), "in": 1.0, "out": 2.0}
        v2 = {"source": str(self.high), "in": 1.0, "out": 2.0}
        cases = [
            ("non-clip color", [{"color": "#101014", "duration": 1.0, "l_cut": 0.3}, v2], "not a colour clip"),
            ("non-clip image", [{"image": str(self.still), "duration": 1.0, "l_cut": 0.3}, v2], "not an image"),
            ("non-clip freeze", [{"source": str(self.low), "at": 0.5, "duration": 1.0, "l_cut": 0.3}, v2], "not a held frame"),
            ("muted clip", [{**v1, "mute": True, "l_cut": 0.3}, v2], 'remove "mute"'),
            ("silent source", [{"source": str(self.silent_vid), "in": 0.5, "out": 1.5, "l_cut": 0.3}, v2], "has no audio stream"),
            ("zero", [v1, {**v2, "j_cut": 0}], "above 0 and at most 5"),
            ("negative", [v1, {**v2, "j_cut": -0.2}], "above 0 and at most 5"),
            ("over 5", [v1, {**v2, "j_cut": 5.5}], "above 0 and at most 5"),
            ("bool", [v1, {**v2, "j_cut": True}], "give a number"),
            ("string", [v1, {**v2, "j_cut": "half"}], "give a number"),
            ("j_cut on clip 1", [{**v1, "j_cut": 0.3}, v2], "no clip before clip 1"),
            ("l_cut on last clip", [v1, {**v2, "l_cut": 0.3}], "last clip"),
            ("j_cut past in", [v1, {"source": str(self.high), "in": 0.2, "out": 1.2, "j_cut": 0.5}], "only 0.2 s available"),
            ("l_cut past end", [{"source": str(self.low), "in": 2.5, "out": 3.8, "l_cut": 0.5}, v2], "past the end"),
            ("own speed", [v1, {**v2, "speed": 1.5, "j_cut": 0.3}], "speed 1 and forward"),
            ("own reverse", [v1, {**v2, "reverse": True, "j_cut": 0.3}], "speed 1 and forward"),
            ("sounding prev speed", [{**v1, "speed": 2.0}, {**v2, "j_cut": 0.2}], "speed 1 and forward playback on clip 1"),
            ("sounding prev reverse", [{**v1, "reverse": True}, {**v2, "j_cut": 0.2}], "speed 1 and forward playback on clip 1"),
            ("sounding next speed", [{**v1, "l_cut": 0.2}, {**v2, "speed": 2.0}], "speed 1 and forward playback on clip 2"),
            ("sounding next reverse", [{**v1, "l_cut": 0.2}, {**v2, "reverse": True}], "speed 1 and forward playback on clip 2"),
            ("transition on j_cut", [v1, {**v2, "j_cut": 0.3, "transition": {"type": "fade", "duration": 0.2}}], "straight cut"),
            ("transition on l_cut", [{**v1, "l_cut": 0.3}, {**v2, "transition": {"type": "fade", "duration": 0.2}}], "straight cut"),
            ("both l_cut and j_cut", [{**v1, "l_cut": 0.3}, {**v2, "j_cut": 0.3}], "both \"l_cut\" on video clip 1 and \"j_cut\""),
            ("j_cut >= prev len", [{"source": str(self.low), "in": 0.0, "out": 0.5}, {**v2, "j_cut": 0.5}], "not shorter than video clip 1"),
            ("l_cut >= next len", [{**v1, "l_cut": 0.5}, {"source": str(self.high), "in": 0.0, "out": 0.5}], "not shorter than video clip 2"),
            ("l_cut >= muted next len", [{**v1, "l_cut": 1.0}, {"color": "#101014", "duration": 1.0}], "not shorter than video clip 2"),
            ("combined leaves <= 0 on sounding middle",
             [{**v1, "l_cut": 0.6}, {"source": str(self.steady), "in": 1.0, "out": 2.0}, {**v2, "j_cut": 0.4}],
             "leave no sound on video clip 2"),
            ("combined overlaps on muted middle",
             [{**v1, "l_cut": 0.6}, {"color": "#101014", "duration": 1.0}, {**v2, "j_cut": 0.5}],
             "overlap over video clip 2"),
        ]
        for label, video, expected in cases:
            with self.subTest(case=label):
                with self.assertRaises(ValueError) as ctx:
                    timeline.normalize({"size": "160x90", "fps": 30, "captions": False, "video": video})
                self.assertIn(expected, str(ctx.exception))
                if label in ("non-clip color", "non-clip image", "non-clip freeze", "silent source"):
                    self.assertNotIn('"mute"', str(ctx.exception))

    def test_pin_refusals(self):
        v = [{"source": str(self.high), "in": 0.0, "out": 2.0}]
        good_pin = {"source": str(self.high), "at": 1.0}
        cases = [
            ("not a dict", {"source": str(self.click), "pin": "1.0"}, "pin: give"),
            ("missing source", {"source": str(self.click), "pin": {"at": 1.0}}, "pin: give"),
            ("missing at", {"source": str(self.click), "pin": {"source": str(self.high)}}, "pin: give"),
            ("unknown key", {"source": str(self.click), "pin": {**good_pin, "offset": 0.1}}, "not offset"),
            ("relative source", {"source": str(self.click), "pin": {"source": "high.mov", "at": 1.0}}, "absolute path"),
            ("negative at", {"source": str(self.click), "pin": {"source": str(self.high), "at": -1}}, "at least 0"),
            ("bool at", {"source": str(self.click), "pin": {"source": str(self.high), "at": False}}, "give a number"),
            ("sync < in", {"source": str(self.click), "in": 0.2, "pin": {**good_pin, "sync": 0.1}}, "at or after the track's in"),
            ("sync > duration", {"source": str(self.click), "pin": {**good_pin, "sync": 5.0}}, "past the end"),
            ("until <= at", {"source": str(self.click), "pin": {**good_pin, "until": 1.0}}, "must come after at"),
            ("start with pin", {"source": str(self.click), "start": 0.0, "pin": good_pin}, 'do not give "start" or "end"'),
            ("end with pin", {"source": str(self.click), "end": 1.0, "pin": good_pin}, 'do not give "start" or "end"'),
            ("role music with pin", {"source": str(self.click), "role": "music", "pin": good_pin}, 'cannot be used with role "music"'),
        ]
        for label, audio_entry, expected in cases:
            with self.subTest(case=label):
                with self.assertRaises(ValueError) as ctx:
                    timeline.normalize({"size": "160x90", "fps": 30, "captions": False, "video": v, "audio": [audio_entry]})
                self.assertIn(expected, str(ctx.exception))

        # role "music" with pin is also refused when snap="beats" is set.
        with self.assertRaises(ValueError) as ctx:
            timeline.normalize({
                "size": "160x90", "fps": 30, "captions": False, "snap": "beats", "video": v,
                "audio": [{"source": str(self.music), "role": "music", "pin": good_pin}],
            })
        self.assertIn('role "music"', str(ctx.exception))


class TestSoundSyncIntegration(SoundSyncMedia):

    def test_describe_and_dry_run_report_show_splits_pins_notes_and_keep_plain_timelines_identical(self):
        plain = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False,
            "video": [{"source": str(self.low), "in": 0.0, "out": 1.0},
                      {"source": str(self.high), "in": 1.0, "out": 2.0}],
            "audio": [{"source": str(self.music), "start": 0.0, "end": 2.0, "gain": 0.0}],
        })
        self.assertEqual(timeline.describe(plain), "\n".join([
            "2.00 s, 160x90 at 30 fps: 2 video clips, 0 overlays, 1 audio tracks",
            "  1. 0.00-1.00 low.mov [0-1]",
            "  2. 1.00-2.00 high.mov [1-2]",
            "  audio 1. 0.00-2.00 beat.wav from its 0 s (music), +0 dB",
        ]))

        res = render.render_timeline({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [
                {"source": str(self.low), "in": 0.0, "out": 1.0, "l_cut": 0.4},
                {"color": "#101014", "duration": 1.0},
                {"source": str(self.high), "in": 1.0, "out": 2.0, "j_cut": 0.3, "l_cut": 0.25},
                {"source": str(self.high), "in": 1.0, "out": 2.0, "mute": True},
            ],
            "audio": [
                {"source": str(self.click), "pin": {"source": str(self.high), "at": 1.4, "sync": 0.05}},
                {"source": str(self.steady), "pin": {"source": str(self.low), "at": 0.4, "until": 1.5}},
                {"source": str(self.click), "pin": {"source": str(self.low), "at": 2.5}},
            ],
        }, self.root / "dry.mp4", dry_run=True)
        text = render.report(res)
        self.assertIn("  1. 0.00-1.00 low.mov [0-1], L-cut 0.40 s", text)
        self.assertIn("  3. 2.00-3.00 high.mov [1-2], J-cut 0.30 s, L-cut 0.25 s", text)
        self.assertIn("  audio 1. 2.35-2.75 click.wav from its 0 s (effect), +0 dB, "
                      "pinned to video clip 3 at 1.40 s of high.mov (sync at 2.40 s); "
                      "source moment 1.4 s plays in 2 clips (video clips 3, 4); pinned to video clip 3", text)
        self.assertIn("  audio 2. 0.40-1.00 steady.mov from its 0 s (effect), +0 dB, "
                      "pinned to video clip 1 at 0.40 s of low.mov; "
                      "until 1.5 s is outside video clip 1 (0-1 s), clamped to clip end 1.00 s", text)
        self.assertIn("  audio 3. click.wav (effect), lost (moment 2.50 s of low.mov is not in the cut)", text)
        self.assertIn("problems to fix before you hand it over (1):", text)
        self.assertIn("audio 3: click.wav is muted because low.mov at 2.5 s does not play in any clip", text)

        # Lost cue whose moment plays in a clip, but finishes before 0.00 s of the timeline.
        short = _click_wav(self.root / "short.wav", duration=0.2, peak_at=0.1)
        early = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False,
            "video": [{"source": str(self.high), "in": 1.0, "out": 2.0, "mute": True}],
            "audio": [{"source": str(short), "pin": {"source": str(self.high), "at": 1.0, "sync": 0.2}}],
        })
        self.assertIn("lost (moment 1.00 s of high.mov: cue finishes before 0.00 s of the timeline)", timeline.describe(early))

    def test_check_video_emits_cue_lost_finding_and_checks_moved_jl_edges(self):
        self.assertEqual(checks.TIERS["cue_lost"], "clip")
        self.assertIn("cue_lost", lessons.READS)
        make_index(self.low, sample_words())
        make_index(self.high, [
            {"w": "Lead", "s": 0.65, "e": 0.90, "on": 0.63, "off": 0.92, "cut_after": 0.95, "cut_db": -60.0, "p": 0.95},
            {"w": "in.", "s": 1.15, "e": 1.45, "on": 1.13, "off": 1.48, "cut_after": 1.55, "cut_db": -60.0, "p": 0.95},
        ])
        out = self.root / "checked.mp4"
        res = render.render_timeline({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [
                {"source": str(self.low), "in": 0.2, "out": 1.2},
                {"source": str(self.high), "in": 1.0, "out": 1.6, "j_cut": 0.45},
            ],
            "audio": [
                {"source": str(self.click), "pin": {"source": str(self.high), "at": 0.2, "sync": 0.05}},
            ],
        }, out)
        findings = timeline_checks.timeline_findings(res["timeline"])
        lost = [f for f in findings if f["kind"] == "cue_lost"]
        self.assertEqual(len(lost), 1)
        self.assertEqual(lost[0]["title"], "Sound cue lost its moment")
        self.assertEqual(lost[0]["track"], {"kind": "audio", "index": 0})
        self.assertIsNone(lost[0]["at"])
        self.assertIn("high.mov at 0.2 s", lost[0]["detail"])
        self.assertIn("re-pin", lost[0]["detail"])
        # Clipped-word check runs cleanly on the moved J-cut sound edge (0.75 cuts into "world." on clip 1).
        clipped = [f for f in findings if f["kind"] == "clipped_word"]
        self.assertEqual(len(clipped), 1)
        self.assertIn("world.", clipped[0]["detail"])

        # Full check_video surfaces cue_lost as an acceptable clip-tier finding.
        checked = capcheck.check_video(out, use_cloud=False)
        cue_findings = [f for f in checked["findings"] if f["kind"] == "cue_lost"]
        self.assertEqual(len(cue_findings), 1)
        self.assertEqual(cue_findings[0]["scopes"], ["clip"])
        text = checks.as_text(checked)
        self.assertTrue(text.startswith("NOT READY:"))
        self.assertIn("audio 1: click.wav is muted because high.mov at 0.2 s", text)

    def test_export_fcpxml_and_otio_connect_pins_write_jl_split_audio_and_skip_lost_cues(self):
        click25 = _click_wav(self.root / "click25.wav", duration=0.5, peak_at=0.25)
        out = self.root / "exported.mp4"
        render.render_timeline({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [
                {"source": str(self.low), "in": 0.0, "out": 1.0, "l_cut": 0.4},
                {"source": str(self.high), "in": 1.0, "out": 2.5},
                {"source": str(self.steady), "in": 1.0, "out": 2.2, "j_cut": 0.3},
            ],
            "audio": [
                # Pinned inside clip 2 (high.mov at 1.85 s -> output 1.85 s, sync 0.05 -> starts at 1.80 s inside clip 2).
                {"source": str(self.click), "pin": {"source": str(self.high), "at": 1.85, "sync": 0.05}},
                # Pinned to clip 3 (steady.mov at 1.05 s -> output 2.55 s, sync 0.25 -> starts at 2.30 s, before clip 3!).
                {"source": str(click25), "pin": {"source": str(self.steady), "at": 1.05, "sync": 0.25}},
                # Lost cue: skipped in both FCPXML and OTIO, reported in notes.
                {"source": str(self.click), "pin": {"source": str(self.high), "at": 0.1}},
            ],
        }, out)
        r = export.export(out)
        sec = lambda s: Fraction(s[:-1])

        # FCPXML assertions.
        root = ET.parse(r["fcpxml"]).getroot()
        clips = [e for e in root.find("library/event/project/sequence/spine") if e.tag != "transition"]
        self.assertEqual(len(clips), 3)
        # Split audio attributes on all three sounding clips.
        self.assertEqual((sec(clips[0].get("audioStart")), sec(clips[0].get("audioDuration"))), (Fraction(0), Fraction(7, 5)))
        self.assertEqual((sec(clips[1].get("audioStart")), sec(clips[1].get("audioDuration"))), (Fraction(7, 5), Fraction(4, 5)))
        self.assertEqual((sec(clips[2].get("audioStart")), sec(clips[2].get("audioDuration"))), (Fraction(7, 10), Fraction(3, 2)))
        # Audio 1 connects directly to its declared spine clip (clip 2).
        a1 = clips[1].find("asset-clip[@lane='-1']")
        self.assertIsNotNone(a1)
        self.assertEqual(sec(a1.get("offset")), Fraction(1) + Fraction(4, 5))  # clip 2 local start 1s + (1.80s - 1.0s)
        self.assertIsNone(clips[0].find("asset-clip[@lane='-1']"))
        # Audio 2 starts at 2.30 s (before clip 3 at 2.50 s), so it connects to clip 2 with a non-negative local offset.
        a2 = clips[1].find("asset-clip[@lane='-2']")
        self.assertIsNotNone(a2)
        self.assertGreaterEqual(sec(a2.get("offset")), sec(clips[1].get("start")))
        self.assertIsNone(clips[2].find("asset-clip[@lane='-2']"))
        # Lost audio 3 is omitted.
        self.assertIsNone(root.find(".//*[@lane='-3']"))

        # OTIO assertions.
        tl = json.loads(Path(r["otio"]).read_text())
        tracks = tl["tracks"]["children"]
        self.assertEqual([t["name"] for t in tracks], ["V1", "A1", "A2", "A3"])
        v1 = tracks[0]["children"]
        a1_track = tracks[1]["children"]
        self.assertEqual(v1[0]["metadata"]["framx"], {"l_cut": 0.4})
        self.assertEqual(a1_track[0]["metadata"]["framx"], {"l_cut": 0.4})
        self.assertNotIn("framx", v1[1]["metadata"])
        self.assertEqual(v1[2]["metadata"]["framx"], {"j_cut": 0.3})
        self.assertEqual(tracks[2]["metadata"]["framx"]["pin"], {"source": str(self.high.resolve()), "at": 1.85, "sync": 0.05})
        self.assertEqual(tracks[2]["metadata"]["framx"]["anchor"]["clip"], 1)
        self.assertEqual(tracks[2]["children"][-1]["metadata"]["framx"]["anchor"]["clip"], 1)
        self.assertEqual(tracks[3]["metadata"]["framx"]["anchor"]["clip"], 2)

        # Notes cover split edits, fallback-connected cue, and skipped lost cue.
        notes = "\n".join(r["notes"])
        self.assertIn("Split edits (clip 1 (L-cut 0.40 s), clip 3 (J-cut 0.30 s))", notes)
        self.assertIn("Audio track 2 (click25.wav) is pinned to clip 3 but starts outside", notes)
        self.assertIn("Audio track 3 (click.wav) is left out because its pinned cue was lost", notes)

    def test_review_state_and_edited_timeline_preserve_and_clean_splits_and_pins(self):
        out = self.root / "app.mp4"
        render.render_timeline({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [
                {"source": str(self.low), "in": 0.0, "out": 1.2, "l_cut": 0.4},
                {"source": str(self.high), "in": 1.0, "out": 2.2},
                {"source": str(self.steady), "in": 1.0, "out": 2.2, "j_cut": 0.3},
            ],
            "audio": [
                {"source": str(self.click), "pin": {"source": str(self.high), "at": 1.5, "sync": 0.05}},
                {"source": str(self.click), "pin": {"source": str(self.high), "at": 0.1}},
            ],
        }, out)
        st = review.state(str(out))
        self.assertEqual(st["clips"][0]["l_cut"], 0.4)
        self.assertNotIn("j_cut", st["clips"][0])
        self.assertNotIn("j_cut", st["clips"][1])
        self.assertNotIn("l_cut", st["clips"][1])
        self.assertEqual(st["clips"][2]["j_cut"], 0.3)
        self.assertEqual(st["audio"][0]["pin"], {"source": str(self.high.resolve()), "at": 1.5, "sync": 0.05})
        self.assertEqual(st["audio"][0]["anchor"]["clip"], 1)
        self.assertFalse(st["audio"][0]["lost"])
        self.assertTrue(st["audio"][1]["lost"])
        self.assertEqual(st["audio"][1]["pin"]["at"], 0.1)

        rec = review.record(out)
        edited = lambda clips, audio=None: review._edited_timeline(
            rec, {"settings": st["settings"], "clips": clips, **({"audio": audio} if audio is not None else {})}, lambda p: None)

        # Unchanged save keeps j_cut, l_cut and pin; passing start/end without unpinning never overwrites pin.
        tl_keep = edited([{"i": 0}, {"i": 1}, {"i": 2}],
                         [{"i": 0, "fade_out": 0, "gain": 0, "start": 9.9, "end": 10.5}, {"i": 1, "fade_out": 0, "gain": 0}])
        self.assertEqual(tl_keep["video"][0]["l_cut"], 0.4)
        self.assertEqual(tl_keep["video"][2]["j_cut"], 0.3)
        self.assertIn("pin", tl_keep["audio"][0])
        self.assertNotIn("start", tl_keep["audio"][0])
        self.assertNotIn("end", tl_keep["audio"][0])
        timeline.normalize(tl_keep)

        # Explicit unpin drops pin and applies start/end.
        tl_unpin = edited([{"i": 0}, {"i": 1}, {"i": 2}],
                          [{"i": 0, "pin": None, "start": 0.5, "end": 0.9, "gain": 0}])
        self.assertNotIn("pin", tl_unpin["audio"][0])
        self.assertEqual((tl_unpin["audio"][0]["start"], tl_unpin["audio"][0]["end"]), (0.5, 0.9))
        timeline.normalize(tl_unpin)

        # Reordering clip 0 (l_cut) to last and clip 2 (j_cut) to first drops invalid overhangs safely.
        tl_reordered = edited([{"i": 2}, {"i": 1}, {"i": 0}])
        self.assertNotIn("j_cut", tl_reordered["video"][0])
        self.assertNotIn("l_cut", tl_reordered["video"][2])
        timeline.normalize(tl_reordered)

        # Adding a transition on a split cut drops the overhang safely.
        tl_tr = edited([{"i": 0}, {"i": 1, "transition": {"type": "fade", "d": 0.2}},
                        {"i": 2, "transition": {"type": "fade", "d": 0.2}}])
        self.assertNotIn("l_cut", tl_tr["video"][0])
        self.assertNotIn("j_cut", tl_tr["video"][2])
        timeline.normalize(tl_tr)

        # Splitting clips keeps j_cut only on first half and l_cut only on last half.
        tl_split = edited([
            {"i": 0, "in": 0.0, "out": 0.6, "l_cut": 0.4}, {"i": 0, "in": 0.6, "out": 1.2, "l_cut": 0.4},
            {"i": 1},
            {"i": 2, "in": 1.0, "out": 1.6, "j_cut": 0.3}, {"i": 2, "in": 1.6, "out": 2.2, "j_cut": 0.3},
        ])
        self.assertNotIn("l_cut", tl_split["video"][0])
        self.assertEqual(tl_split["video"][1]["l_cut"], 0.4)
        self.assertEqual(tl_split["video"][3]["j_cut"], 0.3)
        self.assertNotIn("j_cut", tl_split["video"][4])
        timeline.normalize(tl_split)

        # Trimming clip 2 too short for clip 1's l_cut, or clip 3's in past its j_cut handle, drops cleanly.
        tl_trim = edited([{"i": 0}, {"i": 1, "in": 1.0, "out": 1.35}, {"i": 2, "in": 0.1, "out": 1.2}])
        self.assertNotIn("l_cut", tl_trim["video"][0])
        self.assertNotIn("j_cut", tl_trim["video"][2])
        timeline.normalize(tl_trim)

        # Explicit user-edited invalid split is preserved by _splits() so timeline.normalize() rejects it.
        tl_bad_j = edited([{"i": 0}, {"i": 1, "in": 0.2, "out": 1.2, "j_cut": 1.0}, {"i": 2}])
        self.assertEqual(tl_bad_j["video"][1]["j_cut"], 1.0)
        with self.assertRaises(ValueError):
            timeline.normalize(tl_bad_j)

        # Unpinning a cue that became lost after removing its owner clip with start=0 succeeds cleanly.
        tl_unpin_lost = edited([{"i": 0}], [{"i": 0, "pin": None, "start": 0, "gain": 0}])
        self.assertEqual(tl_unpin_lost["audio"][0]["start"], 0.0)
        self.assertNotIn("end", tl_unpin_lost["audio"][0])
        n_unpin_lost = timeline.normalize(tl_unpin_lost)
        self.assertEqual(n_unpin_lost["audio"][0]["start"], 0.0)

        # Full save: trimming clip 1 moves the pinned cue on clip 2 by the trim delta and preserves pin.
        review.save(str(out), {
            "settings": st["settings"],
            "clips": [{"i": 0, "in": 0.0, "out": 0.8}, {"i": 1}, {"i": 2}],
            "audio": [{"i": 0, "fade_out": 0, "gain": 0, "pin": st["audio"][0]["pin"]}],
        }, threading.Lock())
        st2 = review.state(str(out))
        self.assertEqual(st2["clips"][0]["l_cut"], 0.4)
        self.assertEqual(st2["clips"][2]["j_cut"], 0.3)
        self.assertAlmostEqual(st2["audio"][0]["start"], 1.25, places=3)  # 0.8 + (1.5 - 1.0) - 0.05
        self.assertEqual(st2["audio"][0]["pin"], st["audio"][0]["pin"])

    def test_self_review_choices_skips_swap_and_pace_for_pinned_and_split_clips(self):
        frames = [5, 35, 65, 95]
        # Baseline: two muted clips offer frame, fit, swap, pace.
        plain = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False,
            "video": [
                {"source": str(self.low), "in": 0.0, "out": 1.0, "mute": True},
                {"source": str(self.high), "in": 0.5, "out": 1.5, "mute": True},
            ],
        })
        self.assertEqual(self_review.choices(plain, frames)["v1"]["moves"], ["frame", "fit", "swap", "pace"])

        # Pinned cue on clip 2 (or clip 1) blocks swap and pace on the pair while keeping frame and fit.
        for pin_src, pin_at in ((self.low, 0.5), (self.high, 1.0)):
            pinned = timeline.normalize({
                "size": "160x90", "fps": 30, "captions": False,
                "video": [
                    {"source": str(self.low), "in": 0.0, "out": 1.0, "mute": True},
                    {"source": str(self.high), "in": 0.5, "out": 1.5, "mute": True},
                ],
                "audio": [{"source": str(self.click), "pin": {"source": str(pin_src), "at": pin_at, "sync": 0.05}}],
            })
            self.assertEqual(self_review.choices(pinned, frames)["v1"]["moves"], ["frame", "fit"])

        # Neighbouring l_cut overhanging into a muted pair (or j_cut overhanging from after) blocks swap and pace.
        with_l = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False,
            "video": [
                {"source": str(self.steady), "in": 0.0, "out": 1.0, "l_cut": 0.3},
                {"source": str(self.low), "in": 0.0, "out": 1.0, "mute": True},
                {"source": str(self.high), "in": 0.5, "out": 1.5, "mute": True},
            ],
        })
        self.assertEqual(self_review.choices(with_l, frames)["v2"]["moves"], ["frame", "fit"])

        with_j = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False,
            "video": [
                {"source": str(self.low), "in": 0.0, "out": 1.0, "mute": True},
                {"source": str(self.high), "in": 0.5, "out": 1.5, "mute": True},
                {"source": str(self.steady), "in": 1.0, "out": 2.0, "j_cut": 0.3},
            ],
        })
        self.assertEqual(self_review.choices(with_j, frames)["v1"]["moves"], ["frame", "fit"])

        # Direct j_cut or l_cut on a clip also blocks swap and pace.
        direct = {**plain, "video": [dict(plain["video"][0], l_cut=0.2), dict(plain["video"][1])]}
        self.assertEqual(self_review.choices(direct, frames)["v1"]["moves"], ["frame", "fit"])

        # Lost cue still anchored to clip 1 (finished before 0.00 s) also blocks swap and pace so swapping cannot revive it.
        short = _click_wav(self.root / "sr-short.wav", duration=0.2, peak_at=0.1)
        lost_early = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False,
            "video": [
                {"source": str(self.high), "in": 1.0, "out": 2.0, "mute": True},
                {"source": str(self.low), "in": 0.0, "out": 1.0, "mute": True},
            ],
            "audio": [{"source": str(short), "pin": {"source": str(self.high), "at": 1.0, "sync": 0.2}}],
        })
        self.assertTrue(lost_early["audio"][0]["lost"])
        self.assertEqual(lost_early["audio"][0]["anchor"]["clip"], 0)
        self.assertEqual(self_review.choices(lost_early, frames)["v1"]["moves"], ["frame", "fit"])


class TestSoundSyncRegressions(SoundSyncMedia):

    def test_sound_runs_keeps_reframed_pair_merged_with_far_edge_splits_and_straddling_word(self):
        make_index(self.steady, [
            {"w": "Before", "s": 1.20, "e": 1.60, "on": 1.18, "off": 1.62, "cut_after": 1.70, "cut_db": -60.0, "p": 0.95},
            {"w": "straddle", "s": 1.80, "e": 2.20, "on": 1.78, "off": 2.22, "cut_after": 2.30, "cut_db": -60.0, "p": 0.95},
            {"w": "after.", "s": 2.40, "e": 2.80, "on": 2.38, "off": 2.82, "cut_after": 2.90, "cut_db": -60.0, "p": 0.95},
        ])
        pair = [
            {"source": str(self.steady), "in": 1.0, "out": 2.0, "focus": [0.3, 0.5]},
            {"source": str(self.steady), "in": 2.0, "out": 3.0, "focus": [0.7, 0.5]},
        ]
        # 1. Trailing l_cut on run[1] before a muted cutaway keeps [[0, 1], [2]], no seam dropout, no clipped_word.
        n_trail = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": True, "loudness": None,
            "video": [pair[0], {**pair[1], "l_cut": 0.5}, {"color": "#101014", "duration": 1.0}],
        })
        self.assertEqual(timeline.sound_runs(n_trail), [[0, 1], [2]])
        x = sound.mix(n_trail)[0][:, 0]
        peak = lambda t: float(np.abs(x[round(t * sound.RATE):round(t * sound.RATE) + 48]).max())
        steady = peak(0.5)
        seam_levels = [peak(t / 1000) / steady for t in range(980, 1020)]
        self.assertGreater(min(seam_levels), 10 ** (-1 / 20))
        self.assertEqual([f for f in timeline_checks.timeline_findings(n_trail) if f["kind"] == "clipped_word"], [])
        cues = [t for _, _, t in captioning.plain(captioning.caption_cues(n_trail, spoken_words.speech_of(n_trail))[0])]
        self.assertEqual(cues, ["Before straddle after."])

        # 2. All other far-edge split placements keep the reframed pair merged too.
        n_lead = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False,
            "video": [{"color": "#101014", "duration": 1.0}, {**pair[0], "j_cut": 0.4}, pair[1]],
        })
        self.assertEqual(timeline.sound_runs(n_lead), [[0], [1, 2]])
        n_prev_l = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False,
            "video": [{"source": str(self.low), "in": 0.0, "out": 1.0, "l_cut": 0.4}, *pair],
        })
        self.assertEqual(timeline.sound_runs(n_prev_l), [[0], [1, 2]])
        n_next_j = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False,
            "video": [*pair, {"source": str(self.high), "in": 1.0, "out": 2.0, "j_cut": 0.4}],
        })
        self.assertEqual(timeline.sound_runs(n_next_j), [[0, 1], [2]])

    def test_splits_cannot_cross_adjacent_far_edge_transitions_and_eof_frame_rounding(self):
        s = {"source": str(self.steady), "in": 0.0, "out": 1.0}
        # Far-edge transition collisions are refused with a message naming the transition.
        for label, video in [
            ("l_cut into next transition", [{**s, "l_cut": 0.5}, s, {**s, "transition": {"type": "fade", "duration": 0.8}}]),
            ("j_cut into prev transition", [s, {**s, "transition": {"type": "fade", "duration": 0.8}}, {"source": str(self.steady), "in": 1.0, "out": 2.0, "j_cut": 0.5}]),
            ("j_cut across muted clip into transition", [s, {"color": "#101014", "duration": 1.0, "transition": {"type": "fade", "duration": 0.8}}, {"source": str(self.steady), "in": 1.0, "out": 2.0, "j_cut": 0.9}]),
        ]:
            with self.subTest(label):
                with self.assertRaises(ValueError) as ctx:
                    timeline.normalize({"size": "160x90", "fps": 30, "captions": False, "video": video})
                self.assertIn("transition", str(ctx.exception))

        # Within the free room clear of the far-edge transition, normalize succeeds and the mix holds level.
        n_ok = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [{**s, "l_cut": 0.15}, {"source": str(self.steady), "in": 1.0, "out": 2.0},
                      {"source": str(self.steady), "in": 2.0, "out": 3.0, "transition": {"type": "fade", "duration": 0.8}}],
        })
        x = sound.mix(n_ok)[0][:, 0]
        peak = lambda t: float(np.abs(x[round(t * sound.RATE):round(t * sound.RATE) + 48]).max())
        steady = peak(0.5)
        levels = [peak(t / 1000) / steady for t in range(1050, 2100, 10)]
        self.assertLess(max(levels), 10 ** (2 / 20))
        self.assertGreater(min(levels), 10 ** (-1 / 20))

        # EOF frame rounding: out=2.99 at 30 fps rounds to 3.000 s -> l_cut=1.01 reaches 4.01 > 4.00 s.
        with self.assertRaises(ValueError) as ctx:
            timeline.normalize({
                "size": "160x90", "fps": 30, "captions": False,
                "video": [{"source": str(self.steady), "in": 0.0, "out": 2.99, "l_cut": 1.01},
                          {"source": str(self.steady), "in": 1.0, "out": 2.5}],
            })
        self.assertIn("past the end", str(ctx.exception))

        # 24000/1001 fps: out=3.0 rounds to 72 frames = 3.003 s -> l_cut=1.0 reaches 4.003 > 4.000 s.
        with self.assertRaises(ValueError) as ctx:
            timeline.normalize({
                "size": "160x90", "fps": "24000/1001", "captions": False,
                "video": [{"source": str(self.steady), "in": 0.0, "out": 3.0, "l_cut": 1.0},
                          {"source": str(self.steady), "in": 1.0, "out": 2.5}],
            })
        self.assertIn("past the end", str(ctx.exception))

    def test_reversed_pin_alignment_until_note_unlooped_until_clamp_and_in_at_eof(self):
        # Video with a crisp click at 1.500 s, reversed with fractional-frame trim.
        click_wav = _click_wav(self.root / "src-click.wav", duration=3.0, peak_at=1.5)
        click_vid = self.root / "click_v.mov"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y",
                        "-f", "lavfi", "-i", "color=c=0x203040:s=160x90:r=30:d=3.0",
                        "-i", str(click_wav), "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                        "-c:a", "pcm_s16le", "-shortest", str(click_vid)], check=True)
        for out_t in (2.016, 1.985):
            with self.subTest(out_t=out_t):
                n_clip = timeline.normalize({
                    "size": "160x90", "fps": 30, "captions": False, "loudness": None,
                    "video": [{"source": str(click_vid), "in": 1.0, "out": out_t, "reverse": True}],
                })
                n_pin = timeline.normalize({
                    "size": "160x90", "fps": 30, "captions": False, "loudness": None,
                    "video": [{"source": str(click_vid), "in": 1.0, "out": out_t, "reverse": True, "mute": True}],
                    "audio": [{"source": str(self.click), "pin": {"source": str(click_vid), "at": 1.5, "sync": 0.05}}],
                })
                p_clip = int(np.argmax(np.abs(sound.mix(n_clip)[0][:, 0])))
                p_pin = int(np.argmax(np.abs(sound.mix(n_pin)[0][:, 0])))
                self.assertLessEqual(abs(p_pin - p_clip), 2)

        # Near `in` on a reversed clip whose duration rounded down: not falsely marked lost.
        n_near_in = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False,
            "video": [{"source": str(click_vid), "in": 1.0, "out": 2.016, "reverse": True, "mute": True}],
            "audio": [{"source": str(self.click), "pin": {"source": str(click_vid), "at": 1.005}}],
        })
        self.assertFalse(n_near_in["audio"][0]["lost"])
        self.assertAlmostEqual(n_near_in["audio"][0]["start"], 0.995, places=5)

        # pin.until inside a reversed clip notes reverse playback rather than claiming "outside video clip".
        n_rev_until = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False,
            "video": [{"source": str(self.steady), "in": 1.0, "out": 3.0, "reverse": True, "mute": True}],
            "audio": [{"source": str(self.steady), "pin": {"source": str(self.steady), "at": 1.5, "until": 2.5}}],
        })
        note = n_rev_until["audio"][0]["anchor"]["note"]
        self.assertIn("reversed", note)
        self.assertNotIn("outside video clip", note)

        # Non-looping pin.until clamps end to the cue file's remaining duration so fade_out runs on real audio.
        short_tone = self.root / "short_tone.wav"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=440:r=48000:d=0.4",
                        "-ac", "2", "-c:a", "pcm_s16le", str(short_tone)], check=True)
        n_short = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [{"source": str(self.high), "in": 0.0, "out": 3.0, "mute": True}],
            "audio": [{"source": str(short_tone), "fade_out": 0.2,
                       "pin": {"source": str(self.high), "at": 0.5, "until": 2.5}}],
        })
        self.assertAlmostEqual(n_short["audio"][0]["start"], 0.5, places=4)
        self.assertAlmostEqual(n_short["audio"][0]["end"], 0.9, places=4)
        self.assertIn("ends at 0.90 s", n_short["audio"][0]["anchor"]["note"])
        xs = np.abs(sound.mix(n_short)[0][:, 0])
        mid_lvl = float(xs[round(0.60 * sound.RATE):round(0.65 * sound.RATE)].max())
        tail_lvl = float(xs[round(0.88 * sound.RATE):round(0.90 * sound.RATE)].max())
        self.assertLess(tail_lvl, 0.2 * mid_lvl)  # fade_out actually ran at 0.70-0.90 s

        # Looping pin.until still spans to until (2.5 s).
        n_loop = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [{"source": str(self.high), "in": 0.0, "out": 3.0, "mute": True}],
            "audio": [{"source": str(short_tone), "loop": True,
                       "pin": {"source": str(self.high), "at": 0.5, "until": 2.5}}],
        })
        self.assertAlmostEqual(n_loop["audio"][0]["end"], 2.5, places=4)

        # Pinned track with in == file duration at positive timeline time reports track "in" at end, not before 0.00 s.
        n_eof = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False,
            "video": [{"source": str(self.high), "in": 0.0, "out": 3.0, "mute": True}],
            "audio": [{"source": str(short_tone), "in": 0.4, "pin": {"source": str(self.high), "at": 2.0}}],
        })
        self.assertTrue(n_eof["audio"][0]["lost"])
        self.assertIn('track "in"', n_eof["audio"][0]["anchor"]["reason"])
        self.assertNotIn("before 0.00 s", n_eof["audio"][0]["anchor"]["reason"])

    def test_snap_beats_respects_j_cut_and_l_cut_handles_and_neighbour_lengths(self):
        music = {"source": str(self.music), "start": 0.0, "in": 0.0}
        # Probe 5a: l_cut near source end must not roll out past EOF.
        n_a = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False, "snap": "beats",
            "video": [
                {"source": str(self.low), "in": 0.0, "out": 3.35, "l_cut": 0.6},
                {"source": str(self.high), "in": 0.0, "out": 2.0},
            ],
            "audio": [music],
        })
        self.assertLessEqual(n_a["video"][0]["out"] + 0.6, 4.0 + 1e-6)

        # Probe 5b: j_cut handle must not roll in below j_cut.
        n_b = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False, "snap": "beats",
            "video": [
                {"source": str(self.low), "in": 0.0, "out": 2.15},
                {"source": str(self.high), "in": 0.65, "out": 2.65, "j_cut": 0.6},
            ],
            "audio": [music],
        })
        self.assertGreaterEqual(n_b["video"][1]["in"], 0.6 - 1e-6)

        # Probe 5c: snapping must not shrink a neighbour below an overhanging l_cut.
        n_c = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False, "snap": "beats",
            "video": [
                {"source": str(self.low), "in": 0.5, "out": 1.5, "l_cut": 0.6},
                {"source": str(self.high), "in": 0.5, "out": 1.3},
                {"source": str(self.steady), "in": 0.5, "out": 1.5},
            ],
            "audio": [music],
        })
        self.assertGreater(n_c["video"][1]["frames"] / 30, 0.6)

    def test_pinned_voice_continuation_handoff_and_tiny_split_anti_click(self):
        # Pinned continuation voice track holds level with zero silence gap on exact, round-down, and round-up cuts.
        for out_t in (0.80, 0.81, 0.82):
            with self.subTest(out_t=out_t):
                n = timeline.normalize({
                    "size": "160x90", "fps": 30, "captions": False, "loudness": None,
                    "video": [
                        {"source": str(self.steady), "in": 0.2, "out": out_t},
                        {"color": "#101014", "duration": 0.8},
                    ],
                    "audio": [{"source": str(self.steady), "role": "voice", "in": out_t,
                               "pin": {"source": str(self.steady), "at": out_t}}],
                })
                x = sound.mix(n)[0][:, 0]
                peak = lambda t: float(np.abs(x[round(t * sound.RATE):round(t * sound.RATE) + 48]).max())
                steady = peak(0.3)
                edge_ms = round((out_t - 0.2) * 1000)
                levels = [peak(t / 1000) / steady for t in range(edge_ms - 25, edge_ms + 30)]
                self.assertLess(max(levels), 10 ** (2 / 20))
                self.assertGreater(min(levels), 10 ** (-1 / 20))

        # Very small j_cut / l_cut (< 2 samples) keeps the 5 ms anti-click ramp rather than zeroing fades.
        for key, clips in [
            ("j_cut", [{"source": str(self.low), "in": 0.0, "out": 1.0},
                       {"source": str(self.high), "in": 1.0, "out": 2.0, "j_cut": 1e-5}]),
            ("l_cut", [{"source": str(self.low), "in": 0.0, "out": 1.0, "l_cut": 1e-5},
                       {"source": str(self.high), "in": 1.0, "out": 2.0}]),
        ]:
            with self.subTest(key=key):
                n = timeline.normalize({"size": "160x90", "fps": 30, "captions": False, "video": clips})
                _, _, _, _, _, fo0, _ = sound._run_bounds(n, [0])
                _, _, _, _, fi1, _, _ = sound._run_bounds(n, [1])
                self.assertEqual(fo0, sound.RATE // 200)
                self.assertEqual(fi1, sound.RATE // 200)

    def test_cue_lost_ask_accept_profile_memory_and_forget(self):
        out = self.root / "lost-exc.mp4"
        render.render_timeline({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [{"source": str(self.high), "in": 1.0, "out": 2.0, "mute": True}],
            "audio": [{"source": str(self.click), "pin": {"source": str(self.high), "at": 0.1}}],
        }, out)
        checked = capcheck.check_video(out, use_cloud=False)
        checks.numbered(out, checked)
        cue_idx = next(i for i, f in enumerate(checked["findings"], 1) if f["kind"] == "cue_lost")
        issue = checked["findings"][cue_idx - 1]
        asked_msg = checks.ask(out, cue_idx, "Intentional trim before sound design pass.")
        ask_id = asked_msg.split("[", 1)[1].split("]", 1)[0]
        # Forgetting an unanswered ask raises ValueError (never TypeError on None at).
        with self.assertRaises(ValueError) as ctx:
            memory.forget(ask_id)
        self.assertIn("audio 1", str(ctx.exception))
        # Accepting cue_lost works cleanly through profile_text, app.remembers, and forget.
        checks.decide(out, checked["version"], checks._key(issue), True, "clip")
        prof = briefing.profile_text()
        self.assertIn("audio 1", prof)
        rem = app.remembers()
        self.assertIn((ask_id, "cue_lost", {"kind": "audio", "index": 0}), [(x["id"], x["kind"], x["track"]) for x in rem["accepted"]])
        forgot = memory.forget(ask_id)
        self.assertIn(ask_id, forgot)

    def test_capcheck_speech_joins_prevent_false_carryover_on_jl_cuts_and_catch_real_carryover(self):
        make_index(self.low, sample_words())
        # L-cut: picture cuts at 0.77 s while speech continues to 2.70 s ("Hello world." held past 0.77 s).
        out_l = self.root / "cap-lcut.mp4"
        res_l = render.render_timeline({
            "size": "320x180", "fps": 30, "captions": True, "loudness": None,
            "video": [
                {"source": str(self.low), "in": 0.0, "out": 0.76, "l_cut": 2.14},
                {"color": "#101014", "duration": 2.5},
            ],
        }, out_l, dry_run=True)
        rec_l = {"timeline": res_l["timeline"], "joins": [0.767]}
        sj_l = capcheck._speech_joins(rec_l, [0.77])
        self.assertNotIn(0.77, sj_l)
        self.assertIn(2.91, sj_l)
        # Simulated OCR matching framx's held caption "Hello world." across picture cut 0.77 s -> zero carryover.
        words_l = [{"w": w["w"], "s": w["s"], "e": w["e"], "p": 0.95} for w in sample_words()]
        events_l = [
            {"t0": 0.30, "t1": 1.69, "text": "Hello world."},
            {"t0": 1.70, "t1": 2.65, "text": "Build fast."},
        ]
        found_l = capcheck.find(events_l, words_l, [0.77], sj_l)
        self.assertEqual(found_l["carryover"], [])

        # J-cut: color 1.5 s into low [1.0, 2.7] j_cut=0.8 -> speech starts at 0.7 s, crosses picture cut 1.5 s.
        out_j = self.root / "cap-jcut.mp4"
        res_j = render.render_timeline({
            "size": "320x180", "fps": 30, "captions": True, "loudness": None,
            "video": [
                {"color": "#101014", "duration": 1.5},
                {"source": str(self.low), "in": 1.0, "out": 2.7, "j_cut": 0.8},
            ],
        }, out_j, dry_run=True)
        rec_j = {"timeline": res_j["timeline"], "joins": [1.5]}
        sj_j = capcheck._speech_joins(rec_j, [1.5])
        self.assertNotIn(1.5, sj_j)
        self.assertIn(0.7, sj_j)
        words_j = [{"w": w["w"], "s": round(w["s"] + 0.5, 2), "e": round(w["e"] + 0.5, 2), "p": 0.95} for w in sample_words()]
        events_j = [
            {"t0": 0.80, "t1": 2.19, "text": "Hello world."},
            {"t0": 2.20, "t1": 3.15, "text": "Build fast."},
        ]
        found_j = capcheck.find(events_j, words_j, [1.5], sj_j)
        self.assertEqual(found_j["carryover"], [])

        # Real carryover past a moved L-cut sound edge IS caught.
        out_two = self.root / "cap-two.mp4"
        res_two = render.render_timeline({
            "size": "320x180", "fps": 30, "captions": True, "loudness": None,
            "video": [
                {"source": str(self.low), "in": 0.0, "out": 1.0, "l_cut": 0.5},
                {"source": str(self.high), "in": 1.0, "out": 2.5},
            ],
        }, out_two, dry_run=True)
        sj_two = capcheck._speech_joins({"timeline": res_two["timeline"], "joins": [1.0]}, [1.0])
        self.assertEqual(sj_two, [1.5])
        bad = capcheck.find([{"t0": 0.30, "t1": 1.90, "text": "Hello world."}], words_l[:2], [1.0], sj_two)
        self.assertEqual([(x["cut"], x["overhang"]) for x in bad["carryover"]], [(1.5, 0.4)])

        # Pinned continuation voice track drops visual join inside continuous speech span.
        out_cont = self.root / "cap-cont.mp4"
        res_cont = render.render_timeline({
            "size": "320x180", "fps": 30, "captions": True, "loudness": None,
            "video": [{"source": str(self.low), "in": 0.2, "out": 0.8}, {"color": "#101014", "duration": 1.0}],
            "audio": [{"source": str(self.low), "role": "voice", "in": 0.8,
                       "pin": {"source": str(self.low), "at": 0.8}}],
        }, out_cont, dry_run=True)
        self.assertEqual(capcheck._speech_joins({"timeline": res_cont["timeline"], "joins": [0.6]}, [0.6]), [])

        # Plain timeline without J/L cuts or pinned voices returns visual joins unchanged.
        plain = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False,
            "video": [{"source": str(self.low), "in": 0.0, "out": 1.0}, {"source": str(self.high), "in": 0.0, "out": 1.0}],
        })
        self.assertEqual(capcheck._speech_joins({"timeline": plain, "joins": [1.0]}, [1.0]), [1.0])

    def test_review_save_problems_splits_unpinning_and_pinned_state_fields(self):
        make_index(self.low, sample_words())
        lock = threading.Lock()

        # 1. Single-source indexed timeline: review.save()["problems"] reports cue_lost, avoids false clipped_word
        # on clean L-cut, and catches real clipped_word on moved J-cut edge.
        out_l = self.root / "rev-l.mp4"
        render.render_timeline({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [{"source": str(self.low), "in": 0.2, "out": 0.8, "l_cut": 0.5},
                      {"source": str(self.low), "in": 1.5, "out": 2.7}],
            "audio": [{"source": str(self.click), "pin": {"source": str(self.low), "at": 3.5}}],
        }, out_l)
        st_l = review.state(str(out_l))
        saved_l = review.save(str(out_l), {"settings": st_l["settings"], "clips": [{"i": 0}, {"i": 1}]}, lock)
        self.assertIn("cue_lost", [p["kind"] for p in saved_l["problems"]])
        self.assertNotIn("clipped_word", [p["kind"] for p in saved_l["problems"]])

        out_j = self.root / "rev-j.mp4"
        render.render_timeline({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [{"source": str(self.low), "in": 0.2, "out": 1.2},
                      {"source": str(self.low), "in": 1.6, "out": 2.7, "j_cut": 0.45}],
        }, out_j)
        st_j = review.state(str(out_j))
        saved_j = review.save(str(out_j), {"settings": st_j["settings"], "clips": [{"i": 0}, {"i": 1}]}, lock)
        self.assertIn({"word": "world."}, [p.get("facts") for p in saved_j["problems"]])
        # A plain cut of one take names only the words it clips and the clips that say the same thing.
        again = self.root / "again.mp4"
        render.render_timeline({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [{"source": str(self.low), "in": 0.2, "out": 1.2}, {"source": str(self.low), "in": 0.4, "out": 1.2}],
        }, again)
        saved = review.save(str(again), {"settings": review.state(str(again))["settings"], "clips": [{"i": 0}, {"i": 1}]}, lock)
        self.assertEqual([(p["at"], p["facts"]) for p in saved["problems"] if p["kind"] == "repeated_words"], [(1.0, {"clips": [1, 2]})])

        # 2. _splits preserves valid abutting overhangs, near-length overhangs, and new default-duration end cards,
        # and drops invalid overhangs after sequence quantization or far-edge transitions.
        out_sp = self.root / "rev-splits.mp4"
        render.render_timeline({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [
                {"source": str(self.low), "in": 0.0, "out": 1.0, "l_cut": 0.5},
                {"color": "#101014", "duration": 1.0},
                {"source": str(self.high), "in": 1.0, "out": 2.0, "j_cut": 0.5},
            ],
        }, out_sp)
        rec_sp = review.record(out_sp)
        st_sp = review.state(str(out_sp))
        tl_abut = review._edited_timeline(rec_sp, {"settings": st_sp["settings"], "clips": [{"i": 0}, {"i": 1}, {"i": 2}]}, lambda p: None)
        self.assertEqual(tl_abut["video"][0]["l_cut"], 0.5)
        self.assertEqual(tl_abut["video"][2]["j_cut"], 0.5)
        timeline.normalize(tl_abut)

        tl_card = review._edited_timeline(rec_sp, {"settings": st_sp["settings"],
                                                   "clips": [{"i": 0}, {"title": ["Thanks"]}]}, lambda p: None)
        self.assertEqual(tl_card["video"][0]["l_cut"], 0.5)
        timeline.normalize(tl_card)

        out_99 = self.root / "rev-99.mp4"
        render.render_timeline({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [{"source": str(self.low), "in": 0.0, "out": 1.0, "l_cut": 0.99},
                      {"source": str(self.high), "in": 1.0, "out": 2.0}],
        }, out_99)
        tl_99 = review._edited_timeline(review.record(out_99),
                                        {"settings": review.state(str(out_99))["settings"], "clips": [{"i": 0}, {"i": 1}]},
                                        lambda p: None)
        self.assertEqual(tl_99["video"][0]["l_cut"], 0.99)
        timeline.normalize(tl_99)

        # 5 fps sequence neighbour trimmed to [0.11, 0.59] -> 2 frames = 0.40 s -> l_cut=0.45 dropped cleanly.
        seq_dir = self.root / "seq5"
        seq_dir.mkdir()
        for k in range(1, 6):
            (seq_dir / f"f_{k:04d}.png").write_bytes(self.still.read_bytes())
        out_seq = self.root / "rev-seq.mp4"
        render.render_timeline({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [
                {"source": str(self.low), "in": 0.0, "out": 1.0, "l_cut": 0.45},
                {"sequence": {"pattern": str(seq_dir / "f_%04d.png"), "start_number": 1, "count": 5, "fps": 5},
                 "in": 0.0, "out": 1.0},
            ],
        }, out_seq)
        tl_seq = review._edited_timeline(review.record(out_seq),
                                         {"settings": review.state(str(out_seq))["settings"],
                                          "clips": [{"i": 0}, {"i": 1, "in": 0.11, "out": 0.59}]},
                                         lambda p: None)
        self.assertNotIn("l_cut", tl_seq["video"][0])
        timeline.normalize(tl_seq)

        # snap="beats" with clip 2 trimmed to 0.73 s (above l_cut=0.7) keeps l_cut and normalizes cleanly;
        # adding a colliding far-edge transition on clip 3 drops l_cut cleanly.
        out_snap = self.root / "rev-snap.mp4"
        render.render_timeline({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None, "snap": "beats",
            "video": [
                {"source": str(self.low), "in": 0.5, "out": 1.5, "l_cut": 0.7},
                {"source": str(self.high), "in": 0.5, "out": 1.5},
                {"source": str(self.steady), "in": 0.5, "out": 1.5},
            ],
            "audio": [{"source": str(self.music), "start": 0.0, "in": 0.0}],
        }, out_snap)
        rec_snap = review.record(out_snap)
        st_snap = review.state(str(out_snap))
        tl_snap = review._edited_timeline(rec_snap, {"settings": st_snap["settings"],
                                                     "clips": [{"i": 0}, {"i": 1, "in": 0.5, "out": 1.23}, {"i": 2}]},
                                          lambda p: None)
        self.assertEqual(tl_snap["video"][0]["l_cut"], 0.7)
        timeline.normalize(tl_snap)
        tl_far_tr = review._edited_timeline(rec_snap, {
            "settings": st_snap["settings"],
            "clips": [{"i": 0}, {"i": 1}, {"i": 2, "transition": {"type": "fade", "d": 0.5}}],
        }, lambda p: None)
        self.assertNotIn("l_cut", tl_far_tr["video"][0])
        timeline.normalize(tl_far_tr)

        # 3. Unpinning active and lost tracks preserves role="effect" and resolved start/end/in; state exposes request_in & source_duration.
        click25 = _click_wav(self.root / "rev-click25.wav", duration=0.5, peak_at=0.25)
        out_pin = self.root / "rev-unpin.mp4"
        render.render_timeline({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [{"source": str(self.low), "in": 0.0, "out": 1.0, "mute": True},
                      {"source": str(self.high), "in": 1.0, "out": 2.5, "mute": True}],
            "audio": [
                {"source": str(self.click), "pin": {"source": str(self.high), "at": 1.5, "sync": 0.05}},
                {"source": str(self.click), "pin": {"source": str(self.high), "at": 0.1}},
                {"source": str(click25), "pin": {"source": str(self.low), "at": 0.1, "sync": 0.25}},
            ],
        }, out_pin)
        st_pin = review.state(str(out_pin))
        self.assertEqual(st_pin["audio"][2]["request_in"], 0.0)
        self.assertAlmostEqual(st_pin["audio"][2]["in"], 0.15, places=4)
        self.assertEqual(st_pin["audio"][2]["speed"], 1)
        self.assertAlmostEqual(st_pin["audio"][2]["source_duration"], 0.5, places=2)

        tl_unpin = review._edited_timeline(
            review.record(out_pin),
            {"settings": st_pin["settings"], "clips": [{"i": 0}, {"i": 1}],
             "audio": [
                 {"i": 0, "fade_out": 0, "gain": 0, "pin": None},
                 {"i": 1, "fade_out": 0, "gain": 0, "pin": None},
                 {"i": 2, "fade_out": 0, "gain": 0, "pin": None},
             ]},
            lambda p: None,
        )
        n_unpin = timeline.normalize(tl_unpin)
        self.assertEqual(n_unpin["audio"][0]["role"], "effect")
        self.assertAlmostEqual(n_unpin["audio"][0]["start"], 1.45, places=3)
        self.assertAlmostEqual(n_unpin["audio"][0]["end"], 1.85, places=3)
        self.assertEqual(n_unpin["audio"][1]["role"], "effect")
        self.assertEqual(n_unpin["audio"][2]["role"], "effect")
        self.assertAlmostEqual(n_unpin["audio"][2]["in"], 0.15, places=3)
        self.assertAlmostEqual(n_unpin["audio"][2]["start"], 0.0, places=3)
        self.assertAlmostEqual(n_unpin["audio"][2]["end"], 0.35, places=3)

    def test_export_video_audio_tail_seq_end_pin_head_trim_sync_and_lost_loudness_note(self):
        # 1. Video with 1.00 s video and 1.03 s audio head-trimmed past video-frame length: no hang on loop=True, positive OTIO on loop=False.
        long_a = self.root / "long_audio.mov"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y",
                        "-f", "lavfi", "-i", "color=c=0x203040:s=160x90:r=30:d=1.00",
                        "-f", "lavfi", "-i", "sine=f=440:r=48000:d=1.03",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                        "-c:a", "pcm_s16le", str(long_a)], check=True)
        for loop in (False, True):
            with self.subTest(loop=loop):
                out = self.root / f"exp-tail-{loop}.mp4"
                render.render_timeline({
                    "size": "160x90", "fps": 30, "captions": False, "loudness": None,
                    "video": [{"source": str(self.high), "in": 0.0, "out": 1.0, "mute": True}],
                    "audio": [{"source": str(long_a), "loop": loop,
                               "pin": {"source": str(self.high), "at": 0.0, "sync": 1.015}}],
                }, out)
                r = export.export(out)
                ot = json.loads(Path(r["otio"]).read_text())
                a2_clips = ot["tracks"]["children"][2]["children"]
                self.assertTrue(all(c["source_range"]["duration"]["value"] > 0 for c in a2_clips))

        # 2. Pinned cue within half a frame of sequence end stays inside parent clip and sequence duration, no fallback note.
        out_end = self.root / "exp-end.mp4"
        render.render_timeline({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [{"source": str(self.high), "in": 0.0, "out": 2.0, "mute": True}],
            "audio": [{"source": str(self.click), "pin": {"source": str(self.high), "at": 1.99}}],
        }, out_end)
        r_end = export.export(out_end)
        sec = lambda s: Fraction(s[:-1])
        root = ET.parse(r_end["fcpxml"]).getroot()
        clip0 = root.find("library/event/project/sequence/spine/asset-clip")
        a1 = clip0.find("asset-clip[@lane='-1']")
        self.assertIsNotNone(a1)
        self.assertLess(sec(a1.get("offset")), Fraction(2))
        self.assertLessEqual(sec(a1.get("offset")) + sec(a1.get("duration")), Fraction(2))
        self.assertFalse(any("starts outside that clip's picture span" in line for line in r_end["notes"]))

        # 3. Head-trimmed sync == a["in"] still keeps "sync" in OTIO metadata.framx.pin.
        click25 = _click_wav(self.root / "exp-click25.wav", duration=0.5, peak_at=0.25)
        out_sync = self.root / "exp-sync.mp4"
        render.render_timeline({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [{"source": str(self.high), "in": 1.0, "out": 2.0, "mute": True}],
            "audio": [{"source": str(click25), "pin": {"source": str(self.high), "at": 1.0, "sync": 0.25}}],
        }, out_sync)
        r_sync = export.export(out_sync)
        ot_sync = json.loads(Path(r_sync["otio"]).read_text())
        self.assertEqual(ot_sync["tracks"]["children"][2]["metadata"]["framx"]["pin"]["sync"], 0.25)

        # 4. Muted video with only a lost pinned cue omits the loudness mastering note.
        out_lost = self.root / "exp-lost.mp4"
        render.render_timeline({
            "size": "160x90", "fps": 30, "captions": False, "loudness": -14,
            "video": [{"source": str(self.high), "in": 1.0, "out": 2.0, "mute": True}],
            "audio": [{"source": str(self.click), "pin": {"source": str(self.high), "at": 0.1}}],
        }, out_lost)
        r_lost = export.export(out_lost)
        self.assertFalse(any("LUFS" in line for line in r_lost["notes"]))

        # 5. FCPXML sets srcEnable="video" instead of dropping split attrs when a_end <= a_start on an older record.
        legacy = timeline.normalize({
            "size": "160x90", "fps": 30, "captions": False, "loudness": None,
            "video": [
                {"source": str(self.low), "in": 0.0, "out": 2.0},
                {"source": str(self.high), "in": 0.0, "out": 1.0},
                {"source": str(self.steady), "in": 0.0, "out": 2.0, "transition": {"type": "fade", "duration": 0.8}},
            ],
        })
        legacy["video"][0]["l_cut"] = 0.7  # simulates a pre-fix saved record where l_cut exceeded post-transition clip dur
        xml_text = export.fcpxml(legacy, export.placed(legacy), {}, [], [], "legacy", export.Files())
        leg_clips = [e for e in ET.fromstring(xml_text).find("library/event/project/sequence/spine") if e.tag != "transition"]
        self.assertEqual(leg_clips[1].get("srcEnable"), "video")
