"""Story labels, alternative shots, audition rendering, and pure slot swapping."""
import copy
import json
import os
import subprocess
import tempfile
import threading
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

import numpy as np

from framx import (capcheck, captioning, checks, edit, export, media, proposals, render, review, self_review, sound, spoken_words,
                   timeline, timeline_checks, visual)
from tests.helpers import IsolatedTestCase, make_index, make_music, sample_words


def _tiny_video(path: Path, color: str, duration: float = 4.0, fps: int = 15,
                size: str = "160x90", tone_hz: float | None = 440.0) -> Path:
    """Create a tiny solid-colour video with optional PCM/AAC tone."""
    args = [media.ffmpeg(), "-v", "error", "-y",
            "-f", "lavfi", "-i", f"color=c={color}:s={size}:r={fps}:d={duration:.4f}"]
    if tone_hz is not None:
        args += ["-f", "lavfi", "-i", f"sine=f={tone_hz}:r={sound.RATE}:d={duration:.4f}",
                 "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                 "-c:a", "pcm_s16le", "-ar", str(sound.RATE), "-ac", "2", "-shortest", str(path)]
    else:
        args += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-an", str(path)]
    subprocess.run(args, check=True)
    return path


def _tiny_image(path: Path, color: str, size: str = "160x90") -> Path:
    subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi",
                    "-i", f"color=c={color}:s={size}:d=0.1", "-frames:v", "1", str(path)], check=True)
    return path


def _decode_rgb(path: Path, size: tuple[int, int]) -> np.ndarray:
    raw = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(path), "-an",
                                   "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
    w, h = size
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3)


class StoryMedia(IsolatedTestCase):
    """Shared tiny synthetic media created once for the test class."""

    @classmethod
    def setUpClass(cls):
        cls._media = tempfile.TemporaryDirectory(prefix="framx-story-")
        d = Path(cls._media.name)
        cls.vid_a = _tiny_video(d / "clip_a.mov", "0x204080", duration=4.0, fps=15, tone_hz=440.0)
        cls.vid_b = _tiny_video(d / "clip_b.mov", "0x803020", duration=4.0, fps=15, tone_hz=660.0)
        cls.vid_c = _tiny_video(d / "clip_c.mov", "0x207040", duration=4.0, fps=15, tone_hz=520.0)
        cls.vid_alt = _tiny_video(d / "alt_shot.mov", "0xC09020", duration=5.0, fps=15, tone_hz=880.0)
        cls.vid_silent = _tiny_video(d / "silent.mov", "0x505070", duration=4.0, fps=15, tone_hz=None)
        cls.still = _tiny_image(d / "still.png", "0x40A0A0")
        cls.bg_img = _tiny_image(d / "bg.png", "0x101820")
        cls.music = make_music(d / "beats.wav", duration=8.0, bpm=120.0)
        seq_frame = _tiny_image(d / "seq_base.png", "0x9050B0")
        for i in range(45):  # 3.0 s at 15 fps
            os.link(seq_frame, d / f"seq-{i:04d}.png")
        cls.sequence = {"pattern": str(d / "seq-%04d.png"), "count": 45, "fps": 15}
        for i in range(60):  # 2.5 s at 24 fps
            os.link(seq_frame, d / f"seq24-{i:04d}.png")
        cls.sequence_24 = {"pattern": str(d / "seq24-%04d.png"), "count": 60, "fps": 24}
        cls.vid_hd_24 = _tiny_video(d / "hd_24.mov", "0x406090", duration=3.0, fps=24, size="320x180", tone_hz=330.0)

    @classmethod
    def tearDownClass(cls):
        cls._media.cleanup()


class TestValidationAndAdditivity(StoryMedia):

    def test_story_validation_clip_and_timeline(self):
        base = {"size": "160x90", "fps": 15, "captions": False,
                "video": [{"color": "#102030", "duration": 1.0}]}
        # Valid stripped 80-char clip story and 12-beat timeline story.
        ok = {**base, "story": ["  " + "b" * 80 + "  "] + [f"beat {i}" for i in range(2, 13)],
              "video": [{"color": "#102030", "duration": 1.0, "story": "  " + "s" * 80 + "  "}]}
        n = timeline.normalize(ok)
        self.assertNotIn("story", n)
        self.assertNotIn("story", n["video"][0])

        # Invalid clip story values.
        for bad, expected in [
            ("", "non-empty string"),
            ("   ", "non-empty string"),
            (123, "non-empty string"),
            (True, "non-empty string"),
            (["arrival"], "non-empty string"),
            ("x" * 81, "80-character limit"),
        ]:
            tl = {**base, "video": [{"color": "#102030", "duration": 1.0, "story": bad}]}
            with self.assertRaises(ValueError) as ctx:
                timeline.normalize(tl)
            self.assertIn(expected, str(ctx.exception), f"bad clip story {bad!r}")
            self.assertIn("video clip 1", str(ctx.exception))

        # Invalid timeline story values.
        for bad, expected in [
            ("arrival", "list of 1 to 12"),
            ({}, "list of 1 to 12"),
            (42, "list of 1 to 12"),
            ([], "1 to 12 beats"),
            ([f"b{i}" for i in range(13)], "1 to 12 beats"),
            (["opening", "   "], "story beat 2"),
            (["opening", 99], "story beat 2"),
            (["opening", "y" * 81], "80-character limit"),
        ]:
            tl = {**base, "story": bad}
            with self.assertRaises(ValueError) as ctx:
                timeline.normalize(tl)
            self.assertIn(expected, str(ctx.exception), f"bad timeline story {bad!r}")

    def test_alternative_validation_all_kinds_and_refusals(self):
        base_clip = {"color": "#102030", "duration": 1.0}
        # All six picture kinds + all optional picture keys pass structurally without probing disk.
        valid_alts = [
            {"source": "/nonexistent/clip.mp4", "in": 0.5, "out": 3.0, "speed": 2.0, "reverse": True,
             "fit": "crop", "focus": [0.5, 0.4], "zoom": [1.0, 1.2], "look": {"contrast": 1.1},
             "filters": "eq=brightness=0.05", "background": "#000000", "story": "wide arrival"},
            {"source": "/nonexistent/clip.mp4", "in": 0.0, "out": 2.0,
             "camera": {"from": [0.3, 0.5, 1.2], "to": [0.7, 0.5, 1.5], "start": 0.2, "land": 1.5, "ease": "linear"}},
            {"source": "/nonexistent/clip.mp4", "at": 1.2, "duration": 2.0, "fit": "pad",
             "background": "/nonexistent/card.png"},
            {"image": "/nonexistent/still.png", "duration": 2.0, "fit": "blur", "focus": [[0.2, 0.5], [0.8, 0.5]]},
            {"sequence": {"pattern": "/nonexistent/f-%04d.png", "start_number": 1, "count": 30, "fps": 15},
             "in": 0.0, "out": 1.5, "speed": 1.5, "reverse": False},
            {"title": ["Chapter Two", "The River"], "duration": 2.0, "background": "blur"},
            {"color": "#224466", "duration": 1.5, "story": "pause"},
            {"colour": "#224466", "duration": 1.5},
        ]
        with mock.patch("framx.timeline.probe", side_effect=AssertionError("normalize must not probe alternatives")):
            for alt in valid_alts:
                tl = {"size": "160x90", "fps": 15, "captions": False,
                      "video": [base_clip, {**base_clip, "alternative": alt}]}
                n = timeline.normalize(tl)
                self.assertNotIn("alternative", n["video"][1])

        # Refused alternatives with teaching errors.
        refused = [
            ("not a dict", "clip", "one picture clip object"),
            ("nested alternative", {"color": "#112233", "duration": 1, "alternative": {"color": "#223344", "duration": 1}},
             'nested "alternative" is not allowed'),
            ("transition", {"color": "#112233", "duration": 1, "transition": "fade"}, "belong to the slot"),
            ("mute", {"source": "/abs/a.mp4", "in": 0, "out": 2, "mute": True}, "belong to the slot"),
            ("gain", {"source": "/abs/a.mp4", "in": 0, "out": 2, "gain": -3}, "belong to the slot"),
            ("j_cut", {"source": "/abs/a.mp4", "in": 1, "out": 2, "j_cut": 0.5}, "belong to the slot"),
            ("l_cut", {"source": "/abs/a.mp4", "in": 0, "out": 2, "l_cut": 0.5}, "belong to the slot"),
            ("unknown key", {"color": "#112233", "duration": 1, "bogus": 1}, "unknown key bogus"),
            ("empty dict", {}, "give one picture form"),
            ("multiple forms", {"source": "/abs/a.mp4", "image": "/abs/b.png"}, "only one picture form"),
            ("relative source", {"source": "rel/a.mp4", "in": 0, "out": 2}, "absolute path"),
            ("relative image", {"image": "rel/b.png", "duration": 2}, "absolute path"),
            ("speed too low", {"source": "/abs/a.mp4", "in": 0, "out": 2, "speed": 0.05}, "outside 0.1 to 100"),
            ("speed too high", {"source": "/abs/a.mp4", "in": 0, "out": 2, "speed": 101}, "outside 0.1 to 100"),
            ("out before in", {"source": "/abs/a.mp4", "in": 2, "out": 1}, "must come after in"),
            ("duration on source", {"source": "/abs/a.mp4", "duration": 2}, 'not "duration"'),
            ("reverse non-bool", {"source": "/abs/a.mp4", "in": 0, "out": 2, "reverse": "yes"}, "give true or false"),
            ("follow on sequence", {"sequence": {"pattern": "/abs/f-%04d.png", "count": 30, "fps": 15}, "focus": "follow"},
             "focus point for a frame sequence"),
            ("camera on color", {"color": "#112233", "duration": 2,
                                 "camera": {"from": [0.5, 0.5, 1], "to": [0.5, 0.5, 2]}}, "not a colour"),
            ("camera with zoom", {"image": "/abs/a.png", "duration": 2, "zoom": [1, 1.2],
                                  "camera": {"from": [0.5, 0.5, 1], "to": [0.5, 0.5, 2]}}, 'leave out "zoom"'),
            ("bad alt story", {"color": "#112233", "duration": 1, "story": "x" * 81}, "80-character limit"),
        ]
        for label, bad_alt, expected in refused:
            tl = {"size": "160x90", "fps": 15, "captions": False,
                  "video": [base_clip, {**base_clip, "alternative": bad_alt}]}
            with self.assertRaises(ValueError, msg=label) as ctx:
                timeline.normalize(tl)
            self.assertIn(expected, str(ctx.exception), label)
            self.assertIn("video clip 2: alternative", str(ctx.exception), label)

        # Blurred title alternative on clip 1 is refused.
        tl_first = {"size": "160x90", "fps": 15, "captions": False,
                    "video": [{**base_clip, "alternative": {"title": ["Hi"], "duration": 1.0, "background": "blur"}}]}
        with self.assertRaises(ValueError) as ctx:
            timeline.normalize(tl_first)
        self.assertIn("first clip", str(ctx.exception))

    def test_audition_validation(self):
        tl_base = {
            "size": "160x90", "fps": 15, "captions": False,
            "video": [
                {"color": "#102030", "duration": 1.0},
                {"color": "#302010", "duration": 1.0, "alternative": {"color": "#405060", "duration": 1.0}},
            ],
        }
        for bad, expected in [
            (True, "1-based video clip number"),
            (False, "1-based video clip number"),
            (1.0, "1-based video clip number"),
            ("2", "1-based video clip number"),
            (0, "out of range"),
            (-1, "out of range"),
            (3, "out of range"),
            (1, 'video clip 1 has no "alternative"'),
        ]:
            with self.assertRaises(ValueError, msg=repr(bad)) as ctx:
                timeline.normalize({**tl_base, "audition": bad})
            self.assertIn(expected, str(ctx.exception))
            with self.assertRaises(ValueError, msg=f"render {bad!r}"):
                render.render_timeline({**tl_base, "audition": bad}, self.root / "bad.mp4", dry_run=True)

    def test_normalize_and_frame_layout_unchanged_with_story_and_alternative(self):
        plain = {
            "size": "160x90", "fps": 15, "captions": False,
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 1.5, "mute": True},
                {"source": str(self.vid_b), "in": 0.5, "out": 2.0, "mute": False},
            ],
            "audio": [{"source": str(self.music), "role": "music", "start": 0.0, "end": 3.0, "gain": -12}],
        }
        annotated = copy.deepcopy(plain)
        annotated["story"] = ["arrival", "the problem"]
        annotated["video"][0]["story"] = "arrival"
        annotated["video"][0]["alternative"] = {"source": str(self.vid_alt), "in": 0.0, "out": 4.0, "story": "wide"}
        annotated["video"][1]["story"] = "the problem"
        annotated["video"][1]["alternative"] = {"image": str(self.still), "duration": 2.0}

        n_plain = timeline.normalize(plain)
        n_ann = timeline.normalize(annotated)
        self.assertEqual(n_plain, n_ann)

        c_plain = captioning.caption_cues(n_plain, spoken_words.speech_of(n_plain))
        c_ann = captioning.caption_cues(n_ann, spoken_words.speech_of(n_ann))
        self.assertEqual(render.frame_layout(n_plain, c_plain), render.frame_layout(n_ann, c_ann))
        self.assertEqual(timeline.describe(n_plain), timeline.describe(n_ann))

        r_plain = render.render_timeline(plain, self.root / "plain.mp4", dry_run=True, use_defaults=False)
        r_ann = render.render_timeline(annotated, self.root / "plain.mp4", dry_run=True, use_defaults=False)
        self.assertNotIn("story", r_plain)
        self.assertIn("story", r_ann)
        self.assertNotIn("audition", r_ann)
        rep_plain = render.report(r_plain)
        rep_ann = render.report(r_ann)
        for token in ("story outline:", "story beat cut:", "repeated footage:", "alternative ("):
            self.assertNotIn(token, rep_plain)
        self.assertIn("story outline:", rep_ann)
        self.assertIn("video clip 1 alternative", rep_ann)
        self.assertIn("video clip 2 alternative", rep_ann)


class TestSwapAndAudition(StoryMedia):

    def test_swap_preserves_timing_audio_and_roundtrips(self):
        req = {
            "size": "160x90", "fps": 15, "captions": False, "audition": 2,
            "story": ["setup", "turn", "payoff"],
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 1.2, "mute": True, "story": "setup"},
                {
                    "source": str(self.vid_b), "in": 0.5, "out": 2.5, "mute": True,
                    "transition": {"type": "fade", "duration": 0.4},
                    "story": "turn",
                    "alternative": {"source": str(self.vid_alt), "in": 1.0, "out": 4.5, "story": "alt turn"},
                },
                {"source": str(self.vid_c), "in": 0.2, "out": 1.8, "mute": False, "story": "payoff"},
            ],
            "audio": [
                {"source": str(self.music), "role": "music", "start": 0.0, "end": 4.0, "gain": -12},
                {"source": str(self.vid_a), "pin": {"source": str(self.vid_c), "at": 0.6}},
            ],
        }
        snapshot = copy.deepcopy(req)
        n0 = timeline.normalize(req)
        p0 = sound.plays(n0)

        swapped = timeline.swap(req, 1)
        self.assertEqual(req, snapshot)  # original request untouched
        self.assertNotIn("audition", swapped)

        c1 = swapped["video"][1]
        self.assertEqual(c1["source"], str(self.vid_alt))
        self.assertEqual(c1["in"], 1.0)
        self.assertAlmostEqual(c1["out"], 3.0, places=6)  # fitted to 2.0 s slot
        self.assertEqual(c1["transition"], {"type": "fade", "duration": 0.4})
        self.assertTrue(c1["mute"])  # inherited from muted slot
        self.assertEqual(c1["story"], "turn")  # slot keeps its story

        # Old take stored as new alternative without slot keys or nested alternative.
        alt = c1["alternative"]
        self.assertEqual(alt["source"], str(self.vid_b))
        self.assertEqual(alt["in"], 0.5)
        self.assertEqual(alt["out"], 2.5)
        self.assertEqual(alt["story"], "turn")
        for forbidden in ("transition", "mute", "gain", "j_cut", "l_cut", "alternative"):
            self.assertNotIn(forbidden, alt)

        n1 = timeline.normalize(swapped)
        self.assertEqual([(c["start"], c["frames"]) for c in n0["video"]],
                         [(c["start"], c["frames"]) for c in n1["video"]])
        self.assertEqual(n0["frames"], n1["frames"])
        self.assertEqual([(a["start"], a["end"], a["in"], bool(a.get("lost"))) for a in n0["audio"]],
                         [(a["start"], a["end"], a["in"], bool(a.get("lost"))) for a in n1["audio"]])
        self.assertEqual(p0, sound.plays(n1))

        # Swapping twice returns to the original take and normalizes identically.
        back = timeline.swap(swapped, 1)
        self.assertEqual(back["video"][1]["source"], str(self.vid_b))
        self.assertEqual(back["video"][1]["in"], 0.5)
        self.assertEqual(back["video"][1]["out"], 2.5)
        self.assertEqual(back["video"][1]["story"], "turn")
        self.assertTrue(back["video"][1]["mute"])
        self.assertEqual(timeline.normalize(back), n0)

    def test_swap_fits_still_speed_and_sequence_kinds(self):
        # Test fitting image, freeze, title, color, 2x speed clip, and frame sequence on an unmuted slot.
        for label, alt in [
            ("image", {"image": str(self.still), "duration": 5.0}),
            ("freeze", {"source": str(self.vid_alt), "at": 1.0, "duration": 5.0}),
            ("title", {"title": ["Interlude"], "duration": 5.0, "background": "#101014"}),
            ("color", {"color": "#204060", "duration": 5.0}),
            ("speed_2x", {"source": str(self.vid_alt), "in": 0.5, "out": 4.8, "speed": 2.0}),
            ("sequence", {"sequence": self.sequence, "in": 0.2, "out": 2.8}),
        ]:
            req = {
                "size": "160x90", "fps": 15, "captions": False,
                "video": [
                    {"source": str(self.vid_a), "in": 0.0, "out": 1.0, "mute": True},
                    {"source": str(self.vid_b), "in": 0.0, "out": 1.6, "alternative": alt},
                    {"source": str(self.vid_c), "in": 0.0, "out": 1.0, "mute": True},
                ],
            }
            n0 = timeline.normalize(req)
            swapped = timeline.swap(req, 1)
            n1 = timeline.normalize(swapped)
            self.assertEqual([(c["start"], c["frames"]) for c in n0["video"]],
                             [(c["start"], c["frames"]) for c in n1["video"]], label)
            self.assertEqual(n0["frames"], n1["frames"], label)
            if label == "speed_2x":
                self.assertAlmostEqual(swapped["video"][1]["out"], 0.5 + 1.6 * 2.0, places=5)
            else:
                self.assertNotIn("mute", swapped["video"][1], label)
            back = timeline.swap(swapped, 1)
            self.assertEqual(timeline.normalize(back), n0, label)

    def test_swap_preserves_fractional_frame_cumulative_rounding(self):
        # Two 1.01 s clips at 30 fps: clip 1 rounds to 30 frames (30.3), cumulative end 2.02 s rounds to 61 frames (60.6),
        # so clip 2 gets 31 frames. Replacing clip 1 with a still must keep exact 1.01 s so clip 2 stays 31 frames.
        req = {
            "size": "160x90", "fps": 30, "captions": False,
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 1.01, "mute": True,
                 "alternative": {"image": str(self.still), "duration": 3.0}},
                {"source": str(self.vid_b), "in": 0.0, "out": 1.01, "mute": True},
            ],
        }
        n0 = timeline.normalize(req)
        self.assertEqual([(c["start"], c["frames"]) for c in n0["video"]], [(0, 30), (30, 31)])
        swapped = timeline.swap(req, 0)
        n1 = timeline.normalize(swapped)
        self.assertEqual([(c["start"], c["frames"]) for c in n1["video"]], [(0, 30), (30, 31)])
        self.assertEqual(n1["frames"], 61)

    def test_duration_conflict_reports_lengths_shortfall_and_handles(self):
        # Slot is 2.5 s; alternative is in=0.5..2.0 (1.5 s) from 5.0 s vid_alt -> short by 1.0 s, handles [0.5, 3.0].
        req = {
            "size": "160x90", "fps": 15, "captions": False,
            "video": [
                {"source": str(self.vid_b), "in": 0.0, "out": 2.5, "mute": True,
                 "alternative": {"source": str(self.vid_alt), "in": 0.5, "out": 2.0}},
            ],
        }
        with self.assertRaises(timeline.DurationConflict) as ctx:
            timeline.swap(req, 0)
        err = ctx.exception
        self.assertIsInstance(err, ValueError)
        self.assertEqual(err.clip, 1)
        self.assertAlmostEqual(err.slot_s, 2.5, places=3)
        self.assertAlmostEqual(err.alternative_s, 1.5, places=3)
        self.assertAlmostEqual(err.short_by_s, 1.0, places=3)
        self.assertEqual(err.handles_s[0], 0.5)
        self.assertAlmostEqual(err.handles_s[1], 3.0, delta=0.1)
        msg = str(err)
        self.assertIn("1.50 s", msg)
        self.assertIn("2.50 s", msg)
        self.assertIn("1.00 s", msg)
        self.assertIn("0.50 s before in", msg)
        self.assertIn("after out", msg)

        # Sequence shorter than slot also raises DurationConflict with handles.
        req_seq = {
            "size": "160x90", "fps": 15, "captions": False,
            "video": [
                {"source": str(self.vid_b), "in": 0.0, "out": 2.5, "mute": True,
                 "alternative": {"sequence": self.sequence, "in": 0.4, "out": 1.4}},
            ],
        }
        with self.assertRaises(timeline.DurationConflict) as ctx_seq:
            timeline.swap(req_seq, 0)
        self.assertAlmostEqual(ctx_seq.exception.short_by_s, 1.5, places=3)
        self.assertEqual(ctx_seq.exception.handles_s, [0.4, 1.6])

    def test_muted_slot_stays_muted_with_sounding_alternative(self):
        # Both an explicitly muted video slot and an audio-less video slot stay muted when swapped with a sounding source.
        for orig in (
            {"source": str(self.vid_a), "in": 0.0, "out": 1.5, "mute": True},
            {"source": str(self.vid_silent), "in": 0.0, "out": 1.5},
        ):
            req = {
                "size": "160x90", "fps": 15, "captions": False,
                "video": [{**orig, "alternative": {"source": str(self.vid_alt), "in": 0.0, "out": 3.0}}],
                "audio": [{"source": str(self.music), "role": "music", "start": 0.0, "end": 1.5, "gain": -10}],
            }
            n0 = timeline.normalize(req)
            swapped = timeline.swap(req, 0)
            self.assertTrue(swapped["video"][0]["mute"])
            n1 = timeline.normalize(swapped)
            self.assertTrue(n1["video"][0]["mute"])
            self.assertEqual(sound.plays(n0), sound.plays(n1))
            l0 = render.frame_layout(n0, captioning.caption_cues(n0, []))
            l1 = render.frame_layout(n1, captioning.caption_cues(n1, []))
            self.assertEqual(l0["streams"]["mix"], l1["streams"]["mix"])

        # Round-tripping an unmuted clip through an image or audio-less video does not mute it or write mute onto images.
        req_img = {
            "size": "160x90", "fps": 15, "captions": False,
            "video": [{"source": str(self.vid_a), "in": 0.0, "out": 1.5, "mute": False, "gain": -3.0,
                       "alternative": {"image": str(self.still), "duration": 2.0}}],
        }
        sw_img = timeline.swap(req_img, 0)
        self.assertNotIn("mute", sw_img["video"][0])
        self.assertNotIn("gain", sw_img["video"][0])
        back_img = timeline.swap(sw_img, 0)
        self.assertFalse(timeline.normalize(back_img)["video"][0]["mute"])

        req_sil = {
            "size": "160x90", "fps": 15, "captions": False,
            "video": [{"source": str(self.vid_a), "in": 0.0, "out": 1.5, "mute": False, "gain": -3.0,
                       "alternative": {"source": str(self.vid_silent), "in": 0.0, "out": 2.0}}],
        }
        sw_sil = timeline.swap(req_sil, 0)
        self.assertIs(sw_sil["video"][0].get("mute"), False)
        self.assertEqual(sw_sil["video"][0].get("gain"), -3.0)
        back_sil = timeline.swap(sw_sil, 0)
        self.assertFalse(timeline.normalize(back_sil)["video"][0]["mute"])
        self.assertEqual(back_sil["video"][0].get("gain"), -3.0)

    def test_swap_rejects_lost_pinned_audio_cue(self):
        req = {
            "size": "160x90", "fps": 15, "captions": False,
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 2.0, "mute": True,
                 "alternative": {"source": str(self.vid_alt), "in": 0.0, "out": 3.0}},
            ],
            "audio": [{"source": str(self.vid_b), "pin": {"source": str(self.vid_a), "at": 1.0}}],
        }
        with self.assertRaises(ValueError) as ctx:
            timeline.swap(req, 0)
        self.assertIn("audio 1", str(ctx.exception))
        self.assertIn("lost its pinned moment", str(ctx.exception))

    def test_audition_render_equals_swapped_timeline_render(self):
        req = {
            "size": "160x90", "fps": 15, "captions": False,
            "story": ["open", "hero", "close"],
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 1.0, "mute": True, "story": "open"},
                {"source": str(self.vid_b), "in": 0.0, "out": 1.0, "mute": True, "story": "hero",
                 "alternative": {"source": str(self.vid_alt), "in": 0.5, "out": 3.5}},
                {"source": str(self.vid_c), "in": 0.0, "out": 1.0, "mute": True, "story": "close"},
            ],
            "audio": [{"source": str(self.music), "role": "music", "start": 0.0, "end": 3.0, "gain": -12}],
        }
        swapped = timeline.swap(req, 1)
        out_aud = self.root / "audition.mov"
        out_swp = self.root / "swapped.mov"

        # Full lossless preview_frames render over the whole neighbour window (0..45) for bit-exact pixel comparison.
        r_aud_prev = render.render_timeline({**req, "audition": 2}, out_aud, use_defaults=False, preview_frames=[0, 45])
        r_swp_prev = render.render_timeline(swapped, out_swp, use_defaults=False, preview_frames=[0, 45])
        self.assertTrue(np.array_equal(_decode_rgb(out_aud, (160, 90)), _decode_rgb(out_swp, (160, 90))))
        self.assertIn("Auditioning video clip 2", render.report(r_aud_prev))
        self.assertNotIn("Auditioning", render.report(r_swp_prev))

        # Full MP4 render also matches normalized timeline and produces identical decoded frames.
        mp4_aud = self.root / "full_aud.mp4"
        mp4_swp = self.root / "full_swp.mp4"
        r_aud = render.render_timeline({**req, "audition": 2}, mp4_aud, draft=True, use_defaults=False)
        r_swp = render.render_timeline(swapped, mp4_swp, draft=True, use_defaults=False)
        self.assertEqual(r_aud["timeline"], r_swp["timeline"])
        self.assertTrue(np.array_equal(_decode_rgb(mp4_aud, (160, 90)), _decode_rgb(mp4_swp, (160, 90))))

        # Report names clip 2's alternative and prints paste-ready clip JSON without "audition".
        rep = render.report(r_aud)
        self.assertIn("Auditioning video clip 2", rep)
        self.assertIn("alt_shot.mov", rep)
        self.assertIn("preview_frames [0, 45]", rep)
        keep_prefix = 'To keep this take, replace video clip 2 (and remove "audition") with: '
        keep_line = next(line for line in rep.splitlines() if line.startswith(keep_prefix))
        pasted = json.loads(keep_line[len(keep_prefix):])
        self.assertNotIn("audition", pasted)
        self.assertEqual(pasted, swapped["video"][1])
        rebuilt = copy.deepcopy(req)
        rebuilt.pop("audition", None)
        rebuilt["video"][1] = pasted
        self.assertEqual(timeline.normalize(rebuilt), r_aud["timeline"])

    def test_speech_slot_audition_renders_and_warns(self):
        make_index(self.vid_a, sample_words())
        req = {
            "size": "160x90", "fps": 15, "captions": False, "audition": 1,
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 2.8, "mute": False,
                 "alternative": {"source": str(self.vid_alt), "in": 0.0, "out": 4.0}},
                {"source": str(self.vid_b), "in": 0.0, "out": 1.0, "mute": True},
            ],
        }
        out = self.root / "speech_aud.mp4"
        res = render.render_timeline(req, out, draft=True, use_defaults=False)
        self.assertTrue(out.is_file())
        rep = render.report(res)
        self.assertIn("Hello world.", rep)
        self.assertIn("alternative's sound replaces the spoken line", rep)
        self.assertIn('"role": "voice"', rep)
        self.assertIn('"mute": true', rep)

        # When the speech slot is muted, no speech warning is emitted.
        muted_req = copy.deepcopy(req)
        muted_req["video"][0]["mute"] = True
        res_muted = render.render_timeline(muted_req, self.root / "muted_aud.mp4", dry_run=True, use_defaults=False)
        self.assertIsNone(res_muted["audition"]["speech_warning"])
        self.assertNotIn("replaces the spoken line", render.report(res_muted))

    def test_blurred_title_after_slot_extends_neighbour_window(self):
        # 4 clips of 1.0 s (15 frames each) -> [0,15), [15,30), [30,45), [45,60).
        def make_tl(title_bg: str, second_blur: bool = False):
            video = [
                {"color": "#101020", "duration": 1.0},
                {"color": "#204060", "duration": 1.0, "alternative": {"color": "#604020", "duration": 1.0}},
                {"title": ["Next"], "duration": 1.0, "background": title_bg},
            ]
            if second_blur:
                video.append({"title": ["Credits"], "duration": 1.0, "background": "blur"})
            else:
                video.append({"color": "#103020", "duration": 1.0})
            return {"size": "160x90", "fps": 15, "captions": False, "video": video}

        n_solid = timeline.normalize(make_tl("#101014"))
        n_blur = timeline.normalize(make_tl("blur"))
        n_two_blur = timeline.normalize(make_tl("blur", second_blur=True))

        # Solid title stops neighbour window at clip 3 (frame 45); blurred title extends across it to clip 4 (frame 60).
        self.assertEqual(timeline.change_window(n_solid, 1), [15, 30])
        self.assertEqual(timeline.neighbour_window(n_solid, 1), [0, 45])
        self.assertEqual(timeline.change_window(n_blur, 1), [15, 45])
        self.assertEqual(timeline.neighbour_window(n_blur, 1), [0, 60])
        self.assertEqual(timeline.change_window(n_two_blur, 1), [15, 60])
        self.assertEqual(timeline.neighbour_window(n_two_blur, 1), [0, 60])

        # Audition dry-run report reflects the extended neighbour window.
        res = render.render_timeline({**make_tl("blur"), "audition": 2}, self.root / "blur.mp4",
                                     dry_run=True, use_defaults=False)
        self.assertEqual(res["audition"]["neighbour_window"], [0, 60])
        self.assertIn("preview_frames [0, 60]", render.report(res))

    def test_snap_moved_cuts_refused_in_strict_swap_and_reported_in_audition(self):
        # 120 BPM music has beats every 0.50 s. Cut 1->2 sits at 1.20 s (0.20 s past beat 1.00 s, within 0.25 s reach).
        # Original clip 2 starts at in=0.0 (no handle before in), so snap cannot roll cut 1->2 back to 1.00 s.
        # Alternative starts at in=1.0 (has handle), so snap rolls cut 1->2 from 1.20 s to 1.00 s.
        req = {
            "size": "160x90", "fps": 15, "captions": False, "snap": "beats",
            "video": [
                {"source": str(self.vid_a), "in": 0.5, "out": 1.7, "mute": True},
                {"source": str(self.vid_b), "in": 0.0, "out": 1.8, "mute": True,
                 "alternative": {"source": str(self.vid_alt), "in": 1.0, "out": 4.0}},
                {"source": str(self.vid_c), "in": 0.5, "out": 2.0, "mute": True},
            ],
            "audio": [{"source": str(self.music), "role": "music", "start": 0.0, "in": 0.0, "gain": -12}],
        }
        with self.assertRaises(ValueError) as ctx:
            timeline.swap(req, 1, strict_snap=True)
        self.assertIn("cut 1", str(ctx.exception))

        # Non-strict swap succeeds when snap moves cuts.
        swapped = timeline.swap(req, 1, strict_snap=False)
        self.assertEqual(swapped["video"][1]["source"], str(self.vid_alt))

        # Audition renders (dry run) and reports which cuts moved.
        res = render.render_timeline({**req, "audition": 2}, self.root / "snap_aud.mp4",
                                     dry_run=True, use_defaults=False)
        self.assertTrue(res["audition"]["moved_cuts"])
        rep = render.report(res)
        self.assertIn("snap moved", rep)
        self.assertIn("cut 1", rep)

    def test_j_cut_kept_when_compatible_and_dropped_with_note_on_incompatible_audition(self):
        # Compatible j_cut survives swap and round-trip.
        req_ok = {
            "size": "160x90", "fps": 15, "captions": False,
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 2.0, "mute": False},
                {"source": str(self.vid_b), "in": 1.0, "out": 2.5, "mute": False, "j_cut": 0.4,
                 "alternative": {"source": str(self.vid_alt), "in": 1.0, "out": 4.0}},
            ],
        }
        swapped = timeline.swap(req_ok, 1)
        self.assertEqual(swapped["video"][1]["j_cut"], 0.4)
        self.assertNotIn("j_cut", swapped["video"][1]["alternative"])
        back = timeline.swap(swapped, 1)
        self.assertEqual(back["video"][1]["j_cut"], 0.4)
        self.assertEqual(timeline.normalize(back), timeline.normalize(req_ok))

        # Incompatible j_cut (alternative starts at in=0) is dropped with a note during audition.
        req_bad = copy.deepcopy(req_ok)
        req_bad["video"][1]["alternative"] = {"source": str(self.vid_alt), "in": 0.0, "out": 3.0}
        res = render.render_timeline({**req_bad, "audition": 2}, self.root / "jcut_aud.mp4",
                                     dry_run=True, use_defaults=False)
        self.assertNotIn("j_cut", res["audition"]["keep_clip"])
        self.assertTrue(res["audition"]["dropped_splits"])
        self.assertIn('dropped "j_cut"', render.report(res))

    def test_app_split_keeps_alternative_on_first_half_only(self):
        out = self.root / "split_src.mp4"
        alt = {"source": str(self.vid_alt), "in": 0.0, "out": 3.0, "story": "wide"}
        req = {
            "size": "160x90", "fps": 15, "captions": False,
            "story": ["intro", "outro"],
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 3.0, "mute": True, "story": "intro", "alternative": alt},
                {"source": str(self.vid_b), "in": 0.0, "out": 1.0, "mute": True, "story": "outro"},
            ],
        }
        render.render_timeline(req, out, draft=True, use_defaults=False)
        rec = review.record(out)
        body = {
            "clips": [
                {"i": 0, "in": 0.0, "out": 1.5},
                {"i": 0, "in": 1.5, "out": 3.0},
                {"i": 1, "in": 0.0, "out": 1.0},
            ],
            "settings": {"size": "160x90", "captions": False},
        }
        edited = review._edited_timeline(rec, body, lambda _: None)
        self.assertEqual(len(edited["video"]), 3)
        self.assertEqual(edited["video"][0].get("alternative"), alt)
        self.assertNotIn("alternative", edited["video"][1])
        self.assertEqual(rec["request"]["video"][0].get("alternative"), alt)


class TestStoryIntegration(StoryMedia):

    def test_story_outline_coverage_outside_labels_and_cached_motion_clue(self):
        idx_a = make_index(self.vid_a, [])
        idx_b = make_index(self.vid_b, [])
        # Write cached motion.json with an action peak near the clip 1->2 cut (no ffmpeg decode).
        (idx_a.dir / "motion.json").write_text(json.dumps({
            "version": 1, "rate": "15", "size": [160, 90], "frames": 60, "hop": 0.1,
            "action": [0.01] * 40,
            "peaks": [{"t": 1.2, "a": 0.35, "shot": 1}],
            "shots": [{"i": 1, "peak": 1.2, "action": 0.05}],
            "ranked": 1,
        }))
        (idx_b.dir / "motion.json").write_text(json.dumps({
            "version": 1, "rate": "15", "size": [160, 90], "frames": 60, "hop": 0.1,
            "action": [0.01] * 40,
            "peaks": [{"t": 0.8, "a": 0.25, "shot": 1}],
            "shots": [{"i": 1, "peak": 0.8, "action": 0.04}],
            "ranked": 1,
        }))
        req = {
            "size": "160x90", "fps": 15, "captions": False,
            "story": ["arrival", "the problem", "payoff"],
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 1.6, "mute": True, "story": "arrival"},
                {"source": str(self.vid_b), "in": 0.5, "out": 2.1, "mute": True, "story": "the problem"},
                {"source": str(self.vid_c), "in": 0.0, "out": 1.0, "mute": True, "story": "detour"},
            ],
        }
        with mock.patch("framx.motion.measure", side_effect=AssertionError("must not decode motion")):
            r_dry = render.render_timeline(req, self.root / "story_dry.mp4", dry_run=True, use_defaults=False)
        rep = render.report(r_dry)
        self.assertIn('story outline: "arrival" (clip 1); "the problem" (clip 2); "payoff" (no clip)', rep)
        self.assertIn('story missing beats: "payoff"', rep)
        self.assertIn('story labels outside outline: clip 3 ("detour")', rep)
        self.assertIn('story beat cut: clips 1->2 ("arrival" -> "the problem") at 1.60 s', rep)
        self.assertIn("clip 1 action peak at 1.20 s, 0.40 s before cut", rep)
        self.assertIn("clip 2 action peak at 1.90 s, 0.30 s after cut", rep)
        self.assertIn("check action and consequence with frames", rep)

        # Clip-only story labels without a timeline outline still report cleanly.
        clip_only = copy.deepcopy(req)
        clip_only.pop("story")
        r_clip_only = render.render_timeline(clip_only, self.root / "clip_only.mp4", dry_run=True, use_defaults=False)
        rep_co = render.report(r_clip_only)
        self.assertIn('story labels: clip 1 ("arrival"); clip 2 ("the problem"); clip 3 ("detour")', rep_co)
        self.assertNotIn("story outline:", rep_co)

    def test_repeated_footage_overlap_same_shot_and_cached_siglip_and_additivity(self):
        idx_a = make_index(self.vid_a, [])
        idx_b = make_index(self.vid_b, [])
        idx_c = make_index(self.vid_c, [])
        # One long shot covering 0..4 s in vid_a so non-adjacent cuts [0, 1] and [2.5, 3.5] share shot 1.
        (idx_a.dir / "shots.json").write_text(json.dumps([{"i": 1, "s": 0.0, "e": 4.0, "tags": {}}]))
        (idx_b.dir / "shots.json").write_text(json.dumps([{"i": 1, "s": 0.0, "e": 4.0, "tags": {}}]))
        (idx_c.dir / "shots.json").write_text(json.dumps([{"i": 1, "s": 0.0, "e": 4.0, "tags": {}}]))

        # Write cached SigLIP vectors on disk (no model loading): vid_b and vid_c share cosine ~0.97, vid_a is orthogonal.
        v_a = np.zeros((1, visual.WIDTH), np.float32)
        v_a[0, 0] = 1.0
        v_b = np.zeros((1, visual.WIDTH), np.float32)
        v_b[0, 1] = 1.0
        v_c = np.zeros((1, visual.WIDTH), np.float32)
        v_c[0, 1] = 0.97
        v_c[0, 2] = float(np.sqrt(1.0 - 0.97 ** 2))
        for idx, vec, t in ((idx_a, v_a, 0.5), (idx_b, v_b, 1.0), (idx_c, v_c, 1.0)):
            np.save(idx.dir / "visual.npy", vec.astype(np.float16))
            (idx.dir / "visual.json").write_text(json.dumps({
                "version": visual.VERSION, "model": visual.MODEL, "revision": visual.REVISION,
                "bits": visual.BITS, "keyframes": [[1, t]], "seconds": 0.1,
            }))

        base_video = [
            {"source": str(self.vid_a), "in": 0.0, "out": 1.2, "mute": True},   # clip 1
            {"source": str(self.vid_b), "in": 0.5, "out": 1.5, "mute": True},   # clip 2 (similar to clip 5)
            {"source": str(self.vid_a), "in": 2.4, "out": 3.4, "mute": True},   # clip 3 (same shot 1 as clip 1, non-adjacent)
            {"source": str(self.vid_a), "in": 0.6, "out": 1.6, "mute": True},   # clip 4 (overlaps clip 1 at 0.60-1.20 s)
            {"source": str(self.vid_c), "in": 0.5, "out": 1.5, "mute": True},   # clip 5 (SigLIP cosine 0.97 with clip 2)
        ]
        plain = {"size": "160x90", "fps": 15, "captions": False, "video": copy.deepcopy(base_video)}
        with_story = {**copy.deepcopy(plain), "story": ["part 1", "part 2"]}
        with_story["video"][0]["story"] = "part 1"
        with_story["video"][1]["story"] = "part 2"

        with mock.patch("framx.visual.tower", side_effect=AssertionError("must not load SigLIP model")):
            r_plain = render.render_timeline(plain, self.root / "rep_plain.mp4", dry_run=True, use_defaults=False)
            r_story = render.render_timeline(with_story, self.root / "rep_story.mp4", dry_run=True, use_defaults=False)

        # CRITICAL ADDITIVITY: plain timeline prints zero repetition lines.
        self.assertNotIn("repeated footage:", render.report(r_plain))
        rep = render.report(r_story)
        self.assertIn("clips 1 and 4 overlap in clip_a.mov (0.60-1.20 s)", rep)
        self.assertIn("clips 1 and 3 both come from shot 1 of clip_a.mov", rep)
        self.assertIn("clips 2 and 5 have very similar keyframes (SigLIP cosine 0.97", rep)

        # Adjacent clips from the same shot without overlap must NOT trigger (b) or (c).
        adj = {
            "size": "160x90", "fps": 15, "captions": False, "story": ["a"],
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 1.0, "mute": True, "story": "a"},
                {"source": str(self.vid_a), "in": 2.0, "out": 3.0, "mute": True, "story": "a"},
            ],
        }
        r_adj = render.render_timeline(adj, self.root / "adj.mp4", dry_run=True, use_defaults=False)
        self.assertNotIn("repeated footage:", render.report(r_adj))

    def test_alternatives_report_and_check_video_measurements_never_block_ready(self):
        # Plain vs annotated render + check_video: annotated adds measurements, stays READY, plain stays byte-identical.
        plain = {
            "size": "160x90", "fps": 15, "captions": False,
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 1.0, "mute": True},
                {"source": str(self.vid_b), "in": 0.0, "out": 2.0, "mute": True},
                {"title": ["Chapter"], "duration": 1.0, "background": "blur"},
            ],
        }
        annotated = copy.deepcopy(plain)
        annotated["story"] = ["open", "middle", "missing beat"]
        annotated["video"][0].update(
            story="open",
            alternative={"source": str(self.vid_alt), "in": 0.0, "out": 3.0, "story": "wide open"},
        )
        annotated["video"][1].update(
            story="middle",
            alternative={"source": str(self.vid_alt), "in": 0.5, "out": 1.5},  # 1.0 s for 2.0 s slot -> short by 1.0 s
        )

        out_plain = self.root / "chk_plain.mp4"
        out_ann = self.root / "chk_ann.mp4"
        r_plain = render.render_timeline(plain, out_plain, draft=True, use_defaults=False)
        r_ann = render.render_timeline(annotated, out_ann, draft=True, use_defaults=False)

        rep_plain = render.report(r_plain)
        rep_ann = render.report(r_ann)
        for token in ("story outline:", "story missing beats:", "video clip 1 alternative", "video clip 2 alternative"):
            self.assertNotIn(token, rep_plain)
        self.assertIn("video clip 1 alternative (alt_shot.mov [0-3]): fits 1.00 s slot; neighbour preview preview_frames: [0, 45]", rep_ann)
        self.assertIn("video clip 2 alternative (alt_shot.mov [0.5-1.5]): short by 1.00 s for 2.00 s slot (1.00 s; source handles: 0.50 s before in,", rep_ann)
        self.assertIn("preview_frames: [0, 60] (0.00-4.00 s, includes following blurred title)", rep_ann)

        # check_video: plain has no story/alternative measurements; annotated puts them ONLY in measurements (READY).
        chk_plain = capcheck.check_video(out_plain)
        chk_ann = capcheck.check_video(out_ann)
        self.assertEqual(chk_plain["findings"], [])
        self.assertEqual(chk_ann["findings"], [])
        plain_text = checks.as_text(chk_plain)
        ann_text = checks.as_text(chk_ann)
        self.assertTrue(ann_text.startswith("READY:"))
        self.assertNotIn("story outline:", plain_text)
        self.assertNotIn("alternative (", plain_text)
        self.assertIn("story outline:", ann_text)
        self.assertIn('story missing beats: "missing beat"', ann_text)
        self.assertIn("video clip 2 alternative (alt_shot.mov [0.5-1.5]): short by 1.00 s", ann_text)

    def test_review_state_edited_timeline_neighbour_preview_and_save_revert(self):
        out_plain = self.root / "state_plain.mp4"
        render.render_timeline({
            "size": "160x90", "fps": 15, "captions": False,
            "video": [{"source": str(self.vid_a), "in": 0.0, "out": 1.0, "mute": True}],
        }, out_plain, draft=True, use_defaults=False)
        st_plain = review.state(str(out_plain))
        self.assertNotIn("story", st_plain)
        self.assertNotIn("story", st_plain["clips"][0])
        self.assertNotIn("alternative", st_plain["clips"][0])

        out = self.root / "state_story.mp4"
        req = {
            "size": "160x90", "fps": 15, "captions": False,
            "story": ["setup", "hero", "close"],
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 1.0, "mute": True, "story": "setup"},
                {
                    "source": str(self.vid_b), "in": 0.0, "out": 1.0, "mute": True, "story": "hero",
                    "alternative": {"source": str(self.vid_alt), "in": 0.5, "out": 3.5, "story": "alt hero"},
                },
                {
                    "source": str(self.vid_c), "in": 0.0, "out": 1.0, "mute": True, "story": "close",
                    "alternative": {"title": ["Blurred"], "duration": 1.0, "background": "blur"},
                },
            ],
            "audio": [{"source": str(self.music), "role": "music", "start": 0.0, "end": 3.0, "gain": -12}],
        }
        render.render_timeline(req, out, draft=True, use_defaults=False)
        st = review.state(str(out))
        self.assertEqual(st["story"], ["setup", "hero", "close"])
        self.assertEqual(st["clips"][0]["story"], "setup")
        self.assertNotIn("alternative", st["clips"][0])
        alt1 = st["clips"][1]["alternative"]
        self.assertEqual(alt1["kind"], "clip")
        self.assertEqual(alt1["source"], str(self.vid_alt.resolve()))
        self.assertIn("alt_shot.mov", alt1["label"])
        self.assertAlmostEqual(alt1["duration"], 3.0, places=3)
        self.assertTrue(alt1["fits"])
        self.assertEqual(alt1["shortfall"], 0.0)
        self.assertEqual(alt1["neighbour_frames"], [0, 45])
        self.assertEqual(alt1["neighbour_s"], [0.0, 3.0])
        self.assertEqual(alt1["story"], "alt hero")

        rec = review.record(out)
        # Edit clip story, update timeline story via top-level and settings.story, and swap via take="alternative".
        edited = review._edited_timeline(rec, {
            "clips": [
                {"i": 0, "story": "new setup"},
                {"i": 1, "take": "alternative"},
                {"i": 2, "story": ""},
            ],
            "story": ["new setup", "hero"],
            "settings": {"size": "160x90", "captions": False},
        }, lambda _: None)
        self.assertEqual(edited["story"], ["new setup", "hero"])
        self.assertEqual(edited["video"][0]["story"], "new setup")
        self.assertEqual(edited["video"][1]["source"], str(self.vid_alt))
        self.assertEqual(edited["video"][1]["alternative"]["source"], str(self.vid_b))
        self.assertEqual(edited["video"][1]["story"], "hero")
        self.assertNotIn("story", edited["video"][2])

        # Updating outline via settings.story and clearing with [].
        edited_set = review._edited_timeline(rec, {
            "clips": [{"i": 0}, {"i": 1}, {"i": 2}],
            "settings": {"size": "160x90", "captions": False, "story": ["only one"]},
        }, lambda _: None)
        self.assertEqual(edited_set["story"], ["only one"])
        edited_clear = review._edited_timeline(rec, {
            "clips": [{"i": 0}, {"i": 1}, {"i": 2}],
            "story": [],
            "settings": {"size": "160x90", "captions": False},
        }, lambda _: None)
        self.assertNotIn("story", edited_clear)

        # Moving clip 2 (blurred-title alternative) into position 0 strips blur so normalize succeeds.
        reordered = review._edited_timeline(rec, {
            "clips": [{"i": 2}, {"i": 0}, {"i": 1}],
            "settings": {"size": "160x90", "captions": False},
        }, lambda _: None)
        self.assertNotIn("background", reordered["video"][0]["alternative"])
        timeline.normalize(reordered)

        # Neighbour-window preview of both takes through review.preview (zero extra endpoints).
        lock = threading.Lock()
        prev_a = self.root / "prev_a.mov"
        prev_b = self.root / "prev_b.mov"
        base_body = {
            "version": st["version"],
            "clips": [{"i": 0}, {"i": 1}, {"i": 2}],
            "settings": {"size": "160x90", "captions": False},
            "preview_frames": alt1["neighbour_frames"],
        }
        alt_body = {
            **base_body,
            "clips": [{"i": 0}, {"i": 1, "take": "alternative"}, {"i": 2}],
        }
        res_a = review.preview(str(out), base_body, prev_a, lock)
        res_b = review.preview(str(out), alt_body, prev_b, lock)
        self.assertEqual(res_a["preview_frames"], [0, 45])
        self.assertEqual(res_b["preview_frames"], [0, 45])
        self.assertEqual(res_a["spans"], res_b["spans"])
        rgb_a = _decode_rgb(prev_a, (160, 90))
        rgb_b = _decode_rgb(prev_b, (160, 90))
        self.assertEqual(rgb_a.shape, rgb_b.shape)
        # Outside clip 2 (frames 0..14 and 30..44) identical; inside clip 2 (frames 15..29) different!
        self.assertTrue(np.array_equal(rgb_a[:15], rgb_b[:15]))
        self.assertTrue(np.array_equal(rgb_a[30:], rgb_b[30:]))
        self.assertFalse(np.array_equal(rgb_a[15:30], rgb_b[15:30]))

        # Save with take="alternative" and updated story, then revert cleanly.
        saved = review.save(str(out), {
            "version": st["version"],
            "clips": [{"i": 0, "story": "opening"}, {"i": 1, "take": "alternative"}, {"i": 2}],
            "story": ["opening", "hero", "close"],
            "settings": {"size": "160x90", "captions": False},
        }, lock)
        st2 = saved["state"]
        self.assertEqual(st2["story"], ["opening", "hero", "close"])
        self.assertEqual(st2["clips"][0]["story"], "opening")
        self.assertEqual(st2["clips"][1]["source"], str(self.vid_alt.resolve()))
        self.assertEqual(st2["clips"][1]["alternative"]["source"], str(self.vid_b.resolve()))
        rev = review.revert(str(out), "v1", lock)["state"]
        self.assertEqual(rev["story"], ["setup", "hero", "close"])
        self.assertEqual(rev["clips"][1]["source"], str(self.vid_b.resolve()))

    def test_export_story_and_alternative_in_otio_and_fcpxml(self):
        out = self.root / "exp_story.mp4"
        req = {
            "size": "160x90", "fps": 15, "captions": False,
            "story": ["setup", "payoff"],
            "video": [
                {
                    "source": str(self.vid_a), "in": 0.0, "out": 1.0, "mute": True, "story": "setup",
                    "alternative": {"source": str(self.vid_alt), "in": 0.0, "out": 3.0, "story": "alt setup"},
                },
                {"title": ["End"], "duration": 1.0, "story": "payoff"},
            ],
        }
        render.render_timeline(req, out, draft=True, use_defaults=False)
        res = export.export(out)

        # OTIO: timeline story + clip story + clip alternative summary; alternative never exported as a clip.
        ot = json.loads(Path(res["otio"]).read_text())
        self.assertEqual(ot["metadata"]["framx"]["story"], ["setup", "payoff"])
        v1 = ot["tracks"]["children"][0]["children"]
        self.assertEqual(len(v1), 2)
        self.assertEqual(v1[0]["metadata"]["framx"]["story"], "setup")
        alt_meta = v1[0]["metadata"]["framx"]["alternative"]
        self.assertEqual(alt_meta["kind"], "clip")
        self.assertEqual(alt_meta["source"], str(self.vid_alt.resolve()))
        self.assertTrue(alt_meta["fits"])
        self.assertEqual(alt_meta["story"], "alt setup")
        self.assertEqual(v1[1]["metadata"]["framx"]["story"], "payoff")
        self.assertNotIn("alternative", v1[1]["metadata"]["framx"])
        for track in ot["tracks"]["children"]:
            for child in track["children"]:
                ref = child.get("media_reference") or {}
                self.assertNotEqual(ref.get("target_url"), str(self.vid_alt.resolve()))

        # FCPXML: story markers on both <asset-clip> and <clip>; alternative never an <asset> or clip.
        root = ET.parse(res["fcpxml"]).getroot()
        asset_srcs = [m.get("src", "") for m in root.findall("resources/asset/media-rep")]
        self.assertFalse(any("alt_shot.mov" in s for s in asset_srcs))
        spine_clips = [e for e in root.find("library/event/project/sequence/spine") if e.tag != "transition"]
        self.assertEqual(len(spine_clips), 2)
        self.assertEqual([m.get("value") for m in spine_clips[0].findall("marker")], ["story: setup"])
        self.assertEqual([m.get("value") for m in spine_clips[1].findall("marker")], ["End", "story: payoff"])
        notes = "\n".join(res["notes"])
        self.assertIn("Story outline (setup, payoff)", notes)
        self.assertIn("Story labels (clips 1 and 2)", notes)
        self.assertIn("Alternative shots (clip 1) are not exported as clips", notes)

        # Additivity: plain export omits story/alternative metadata, markers and notes.
        out_plain = self.root / "exp_plain.mp4"
        render.render_timeline({
            "size": "160x90", "fps": 15, "captions": False,
            "video": [{"source": str(self.vid_a), "in": 0.0, "out": 1.0, "mute": True}],
        }, out_plain, draft=True, use_defaults=False)
        res_plain = export.export(out_plain)
        ot_plain = json.loads(Path(res_plain["otio"]).read_text())
        self.assertNotIn("story", ot_plain["metadata"]["framx"])
        self.assertNotIn("framx", ot_plain["tracks"]["children"][0]["children"][0]["metadata"])
        self.assertEqual(ET.parse(res_plain["fcpxml"]).getroot().findall(".//marker"), [])
        self.assertNotIn("Story", "\n".join(res_plain["notes"]))
        self.assertNotIn("Alternative", "\n".join(res_plain["notes"]))

    def test_proposals_and_self_review_preserve_story_and_alternative(self):
        out = self.root / "prop_story.mp4"
        alt1 = {"source": str(self.vid_alt), "in": 0.0, "out": 3.0, "story": "alt1"}
        alt2 = {"title": ["Blur Alt"], "duration": 1.0, "background": "blur"}
        req = {
            "size": "160x90", "fps": 15, "captions": False,
            "story": ["open", "turn"],
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 1.0, "mute": True, "story": "open", "alternative": alt1},
                {"source": str(self.vid_b), "in": 0.0, "out": 1.0, "mute": True, "story": "turn", "alternative": alt2},
            ],
            "audio": [{"source": str(self.music), "role": "music", "start": 0.0, "end": 2.0, "gain": -12}],
        }
        render.render_timeline(req, out, draft=False, use_defaults=False)
        rec = review.record(out)
        n = rec["timeline"]

        # self_review.choices and self_review.edit preserve story and alternative, and guard blurred-title swap to clip 1.
        frames = [5, 22]
        opts = self_review.choices(n, frames)
        self.assertIn("v1", opts)
        self.assertIn("swap", opts["v1"]["moves"])
        delta_frame, _ = self_review.edit(
            {"move": "frame", "target": "v1", "frame": 5, "values": [0.5, 0.5, 1.0, 1.2], "reason": "tighter"},
            opts, frames, rec["request"], n,
        )
        self.assertEqual(delta_frame["video"][0]["story"], "open")
        self.assertEqual(delta_frame["video"][0]["alternative"], alt1)

        delta_swap, _ = self_review.edit(
            {"move": "swap", "target": "v1", "frame": 5, "values": [], "reason": "lead with turn"},
            opts, frames, rec["request"], n,
        )
        self.assertEqual(delta_swap["video"][0]["story"], "turn")
        self.assertEqual(delta_swap["video"][1]["story"], "open")
        self.assertEqual(delta_swap["video"][1]["alternative"], alt1)
        self.assertNotIn("background", delta_swap["video"][0]["alternative"])
        timeline.normalize(proposals.revised(rec["request"], delta_swap))

        # Full Proposal stage + compare + accept preserves story and alternative and reuses mix.
        p = proposals.Proposal(out, {"version": rec["mtime"]}, "Add title overlay", "codex", None, saved=True)
        try:
            p.prepare_base()
            comp, rendered = p.stage(
                {"overlays": [{"text": "HELLO", "start": 0.1, "end": 0.9, "position": "top"}]},
                [{"at": 0.5, "track": "picture", "label": "Title"}],
            )
            self.assertEqual(rendered["reused"], "mix")
            p.offer(comp)
            p.run.set(status="done")
            p.accept()
        finally:
            p.close()
        accepted_rec = review.record(out)
        self.assertEqual(accepted_rec["request"]["story"], ["open", "turn"])
        self.assertEqual(accepted_rec["request"]["video"][0]["story"], "open")
        self.assertEqual(accepted_rec["request"]["video"][0]["alternative"], alt1)
        self.assertEqual(accepted_rec["request"]["video"][1]["alternative"], alt2)


class TestStoryRegressions(StoryMedia):

    def test_unmuted_swap_still_contiguous_sound_run_speech_tail_and_l_cut_still(self):
        lock = threading.Lock()
        # 1. Unmuted clip swapped to freeze frame and title card works in swap and review.save.
        for label, alt in (
            ("freeze", {"source": str(self.vid_alt), "at": 1.0, "duration": 2.0}),
            ("title", {"title": ["Pause"], "duration": 2.0, "background": "#101014"}),
        ):
            req = {
                "size": "160x90", "fps": 15, "captions": False,
                "video": [
                    {"source": str(self.vid_a), "in": 0.0, "out": 1.0},
                    {"source": str(self.vid_b), "in": 0.0, "out": 1.5, "alternative": alt},
                ],
            }
            swapped = timeline.swap(req, 1)
            self.assertEqual(timeline.normalize(swapped)["frames"], timeline.normalize(req)["frames"], label)
            out = self.root / f"unmuted_{label}.mp4"
            render.render_timeline(req, out, draft=True, use_defaults=False)
            st = review.state(str(out))
            self.assertTrue(st["clips"][1]["alternative"]["fits"], label)
            saved = review.save(str(out), {
                "version": st["version"],
                "clips": [{"i": 0}, {"i": 1, "take": "alternative"}],
                "settings": {"size": "160x90", "captions": False},
            }, lock)
            self.assertEqual(saved["state"]["clips"][1]["kind"], label)

        # 2. Contiguous unmuted slices of one source split cleanly in swap and review.save.
        req_contig = {
            "size": "160x90", "fps": 15, "captions": False,
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 1.5},
                {"source": str(self.vid_a), "in": 1.5, "out": 3.0,
                 "alternative": {"source": str(self.vid_alt), "in": 0.5, "out": 3.0}},
                {"source": str(self.vid_c), "in": 0.0, "out": 1.0},
            ],
        }
        sw_contig = timeline.swap(req_contig, 1)
        self.assertEqual(sw_contig["video"][1]["source"], str(self.vid_alt))
        out_c = self.root / "contig.mp4"
        render.render_timeline(req_contig, out_c, draft=True, use_defaults=False)
        st_c = review.state(str(out_c))
        saved_c = review.save(str(out_c), {
            "version": st_c["version"],
            "clips": [{"i": 0}, {"i": 1, "take": "alternative"}, {"i": 2}],
            "settings": {"size": "160x90", "captions": False},
        }, lock)
        self.assertEqual(saved_c["state"]["clips"][1]["source"], str(self.vid_alt.resolve()))

        # 3. Unmuted indexed speech clip with fractional-frame word tail swaps cleanly.
        make_index(self.vid_a, [
            {"w": "One", "on": 0.1, "off": 0.5, "s": 0.1, "e": 0.5, "p": 0.99},
            {"w": "Two", "on": 1.025, "off": 1.4, "s": 1.025, "e": 1.4, "p": 0.99},
            {"w": "Three", "on": 2.48, "off": 2.8, "s": 2.48, "e": 2.8, "p": 0.99},
        ])
        req_tail = {
            "size": "160x90", "fps": 30, "captions": False,
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 1.02,
                 "alternative": {"source": str(self.vid_alt), "in": 0.0, "out": 2.0}},
            ],
        }
        sw_tail = timeline.swap(req_tail, 0)
        self.assertEqual(sw_tail["video"][0]["source"], str(self.vid_alt))

        # 4. Clip 1 with l_cut=0.5 and indexed word at 2.48 s survives clip 2 swapping to an image.
        req_lcut_img = {
            "size": "160x90", "fps": 15, "captions": False,
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 2.0, "l_cut": 0.5},
                {"source": str(self.vid_b), "in": 0.0, "out": 1.5,
                 "alternative": {"image": str(self.still), "duration": 2.0}},
            ],
        }
        r_dry = render.render_timeline({**req_lcut_img, "audition": 2}, self.root / "lcut_img.mp4",
                                       dry_run=True, use_defaults=False)
        self.assertEqual(r_dry["timeline"]["video"][1]["kind"], "image")
        sw_lcut = timeline.swap(req_lcut_img, 1)
        self.assertEqual(sw_lcut["video"][1]["image"], str(self.still))

        # 5. allow_slot_sound_change=True is decoupled from strict_snap=True.
        req_jcut = {
            "size": "160x90", "fps": 15, "captions": False,
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 2.0},
                {"source": str(self.vid_b), "in": 1.0, "out": 2.5, "j_cut": 0.4,
                 "alternative": {"source": str(self.vid_alt), "in": 0.0, "out": 3.0}},
            ],
        }
        plan = timeline.audition_plan(req_jcut, 1, strict_snap=True, allow_slot_sound_change=True)
        self.assertTrue(plan["dropped_splits"])
        self.assertNotIn("j_cut", plan["request"]["video"][1])

    def test_ieee754_float_precision_and_snapped_preview_frames(self):
        # Tricky IEEE-754 float subtraction cases across 24/25/30/60 fps, including 2-clip opposite-parity half-frames.
        cases = [
            (30, 1.05, 0.1, None),
            (25, 0.50, 0.6, None),
            (25, 0.50, 0.6, 0.20),
            (30, 0.65, 1.0, None),
            (30, 0.65, 1.0, 0.50),
            (60, 1.05, 0.1, 0.50),
            (24, 1.25, 0.3, 0.50),
        ]
        for fps, slot, alt_in, second_slot in cases:
            video = [
                {"source": str(self.vid_a), "in": 0.0, "out": slot, "mute": True,
                 "alternative": {"source": str(self.vid_alt), "in": alt_in, "out": 4.5}},
            ]
            if second_slot is not None:
                video.append({"source": str(self.vid_b), "in": 0.0, "out": second_slot, "mute": True})
            req = {"size": "160x90", "fps": fps, "captions": False, "video": video}
            n0 = timeline.normalize(req)
            swapped = timeline.swap(req, 0)
            n1 = timeline.normalize(swapped)
            self.assertEqual([(c["start"], c["frames"]) for c in n0["video"]],
                             [(c["start"], c["frames"]) for c in n1["video"]], (fps, slot, alt_in, second_slot))
            r_aud = render.render_timeline({**req, "audition": 1}, self.root / f"fp_{fps}.mp4",
                                           dry_run=True, use_defaults=False)
            self.assertEqual(r_aud["timeline"]["frames"], n0["frames"])

        # Snapped 15 fps timeline preserves 68 frames during audition so neighbour_frames=[0, 68] works.
        req_snap = {
            "size": "160x90", "fps": 15, "captions": False, "snap": "beats",
            "video": [
                {"source": str(self.vid_a), "in": 0.5, "out": 1.7, "mute": True},
                {"source": str(self.vid_b), "in": 0.0, "out": 1.8, "mute": True,
                 "alternative": {"source": str(self.vid_alt), "in": 1.0, "out": 4.0}},
                {"source": str(self.vid_c), "in": 0.5, "out": 2.0, "mute": True},
            ],
            "audio": [{"source": str(self.music), "role": "music", "start": 0.0, "in": 0.0, "gain": -12}],
        }
        n_snap = timeline.normalize(req_snap)
        self.assertEqual(n_snap["frames"], 68)
        info = timeline.alternative_info(req_snap["video"][1], n_snap, 1)
        self.assertEqual(info["neighbour_frames"], [0, 68])
        r_prev = render.render_timeline({**req_snap, "audition": 2}, self.root / "snap_prev.mov",
                                        dry_run=True, use_defaults=False, preview_frames=info["neighbour_frames"])
        self.assertEqual(r_prev["preview_frames"], [0, 68])

    def test_sequence_alternative_boundary_cross_fps_and_snapped(self):
        # 1. 15 fps sequence cannot match 1.5 s (45 frames) at 30 fps.
        req_mismatch = {
            "size": "160x90", "fps": 30, "captions": False,
            "video": [{"source": str(self.vid_a), "in": 0.0, "out": 1.5, "mute": True,
                       "alternative": {"sequence": self.sequence, "in": 0.0, "out": 3.0}}],
        }
        n_mm = timeline.normalize(req_mismatch)
        info_mm = timeline.alternative_info(req_mismatch["video"][0], n_mm, 0)
        self.assertFalse(info_mm["fits"])
        self.assertIn("cannot match", info_mm["reason"])
        with self.assertRaisesRegex(ValueError, "cannot match"):
            timeline.swap(req_mismatch, 0)

        # 2. 24 fps sequence fits 1.1 s (26 frames) at 24000/1001 fps using 26 native frames.
        req_ntsc = {
            "size": "160x90", "fps": "24000/1001", "captions": False,
            "video": [{"source": str(self.vid_a), "in": 0.0, "out": 1.1, "mute": True,
                       "alternative": {"sequence": self.sequence_24, "in": 0.0, "out": 2.5}}],
        }
        n_ntsc = timeline.normalize(req_ntsc)
        self.assertEqual(n_ntsc["frames"], 26)
        self.assertTrue(timeline.alternative_info(req_ntsc["video"][0], n_ntsc, 0)["fits"])
        sw_ntsc = timeline.swap(req_ntsc, 0)
        self.assertEqual(timeline.normalize(sw_ntsc)["frames"], 26)

        # 3. Non-grid sequence in=0.01, out=1.0 (14 frames) into 0.97 s (15 frames) reports shortfall and raises DurationConflict.
        req_nongrid = {
            "size": "160x90", "fps": 15, "captions": False,
            "video": [{"source": str(self.vid_a), "in": 0.0, "out": 0.97, "mute": True,
                       "alternative": {"sequence": self.sequence, "in": 0.01, "out": 1.0}}],
        }
        n_ng = timeline.normalize(req_nongrid)
        info_ng = timeline.alternative_info(req_nongrid["video"][0], n_ng, 0)
        self.assertFalse(info_ng["fits"])
        self.assertGreater(info_ng["shortfall"], 0)
        with self.assertRaises(timeline.DurationConflict):
            timeline.swap(req_nongrid, 0)

        # 4. Snapped 15 fps timeline with 16/15 s slot (1.6 s at 1.5x) emits out without rounding up to 17 frames.
        req_snap_seq = {
            "size": "160x90", "fps": 15, "captions": False, "snap": "beats",
            "video": [{"source": str(self.vid_a), "in": 0.0, "out": 1.6, "speed": 1.5, "mute": True,
                       "alternative": {"sequence": self.sequence, "in": 0.0, "out": 2.5}}],
            "audio": [{"source": str(self.music), "role": "music", "start": 0.0, "in": 0.0, "gain": -12}],
        }
        n_ss = timeline.normalize(req_snap_seq)
        self.assertEqual(n_ss["frames"], 16)
        sw_ss = timeline.swap(req_snap_seq, 0)
        self.assertEqual(timeline.normalize(sw_ss)["frames"], 16)

    def test_camera_clamping_bounds_audio_only_oob_and_speed_handles(self):
        # 1. Source and freeze camera alternatives clamp land and start to slot length.
        req_cam = {
            "size": "160x90", "fps": 30, "captions": False,
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 2.0, "mute": True,
                 "alternative": {"source": str(self.vid_alt), "in": 0.0, "out": 4.5,
                                 "camera": {"from": [0.5, 0.5, 1.0], "to": [0.5, 0.5, 1.3], "start": 0.5, "land": 7.0}}},
                {"source": str(self.vid_b), "in": 0.0, "out": 2.0, "mute": True,
                 "alternative": {"source": str(self.vid_alt), "at": 1.0, "duration": 4.0,
                                 "camera": {"from": [0.4, 0.5, 1.1], "to": [0.6, 0.5, 1.3], "start": 2.5, "land": 3.5}}},
            ],
        }
        sw0 = timeline.swap(req_cam, 0)
        self.assertLessEqual(sw0["video"][0]["camera"]["land"], 2.0)
        sw1 = timeline.swap(sw0, 1)
        self.assertLessEqual(sw1["video"][1]["camera"]["land"], 2.0)
        self.assertLess(sw1["video"][1]["camera"]["start"], sw1["video"][1]["camera"]["land"])
        self.assertEqual(timeline.normalize(sw1)["frames"], timeline.normalize(req_cam)["frames"])

        # App trim + take="alternative" clamps alternative camera to trimmed length.
        out_trim = self.root / "cam_trim.mp4"
        req_trim = {
            "size": "160x90", "fps": 15, "captions": False,
            "video": [{"source": str(self.vid_a), "in": 0.0, "out": 3.0, "mute": True,
                       "alternative": {"source": str(self.vid_alt), "in": 0.0, "out": 4.0,
                                       "camera": {"from": [0.5, 0.5, 1.0], "to": [0.5, 0.5, 1.4], "start": 0.2, "land": 2.5}}}],
        }
        render.render_timeline(req_trim, out_trim, draft=True, use_defaults=False)
        edited = review._edited_timeline(review.record(out_trim), {
            "clips": [{"i": 0, "in": 0.0, "out": 1.5, "take": "alternative"}],
            "settings": {"size": "160x90", "captions": False},
        }, lambda _: None)
        self.assertLessEqual(edited["video"][0]["camera"]["land"], 1.5)
        timeline.normalize(edited)

        # 2. Title duration bounds, slow-mo 0.02 s minimum, freeze at bounds, audio-only, and out-of-bounds ranges.
        bad_cases = [
            ("title_short", 0.30, {"title": ["Flash"], "background": "#101014"}, "0.5 to 60"),
            ("slowmo_short", 0.15, {"source": str(self.vid_alt), "in": 0.0, "out": 1.0, "speed": 0.1}, "0.02 s"),
            ("freeze_oob", 1.0, {"source": str(self.vid_alt), "at": 99.0, "duration": 1.0}, "outside 0 to"),
            ("audio_only", 1.0, {"source": str(self.music), "in": 0.0, "out": 2.0}, "no picture"),
            ("src_oob_in", 1.0, {"source": str(self.vid_alt), "in": 10.0, "out": 12.0}, "past the end"),
            ("src_oob_out", 1.0, {"source": str(self.vid_alt), "in": 3.5, "out": 7.0}, "past the end"),
            ("cam_one_frame", 0.03, {"source": str(self.vid_alt), "in": 0.0, "out": 2.0,
                                     "camera": {"from": [0.5, 0.5, 1.0], "to": [0.5, 0.5, 1.2]}}, "at least two frames"),
        ]
        for label, slot_s, alt, err_token in bad_cases:
            req = {
                "size": "160x90", "fps": 30, "captions": False,
                "video": [{"source": str(self.vid_a), "in": 0.0, "out": slot_s, "mute": True, "alternative": alt}],
            }
            n = timeline.normalize(req)
            info = timeline.alternative_info(req["video"][0], n, 0)
            self.assertFalse(info["fits"], label)
            self.assertTrue(info["reason"], label)
            notes = "\n".join(timeline_checks.story_notes(req, n))
            if label == "audio_only":
                self.assertFalse(info["missing"])
                self.assertIn("no picture", notes)
                self.assertNotIn("missing", notes)
            if label in ("src_oob_in", "src_oob_out"):
                self.assertIsNone(info["handles"])
                self.assertIsNone(info["shortfall"])
                self.assertIn("5.00 s", notes)
            with self.assertRaises(ValueError, msg=label) as ctx:
                timeline.swap(req, 0)
            self.assertIn(err_token, str(ctx.exception), label)

        # 3. Speed != 1 DurationConflict and story_notes report extra source needed and source handles once.
        req_2x = {
            "size": "160x90", "fps": 15, "captions": False,
            "video": [{"source": str(self.vid_a), "in": 0.0, "out": 2.5, "mute": True,
                       "alternative": {"source": str(self.vid_alt), "in": 1.0, "out": 4.0, "speed": 2.0}}],
        }
        with self.assertRaises(timeline.DurationConflict) as ctx_2x:
            timeline.swap(req_2x, 0)
        msg = str(ctx_2x.exception)
        self.assertIn("needs 2.00 s more source at 2x", msg)
        self.assertIn("source handles in alt_shot.mov", msg)
        self.assertNotIn("[1, 1]", msg)
        notes_2x = "\n".join(timeline_checks.story_notes(req_2x, timeline.normalize(req_2x)))
        self.assertIn("needs 2.00 s more source at 2x; source handles:", notes_2x)

    def test_split_cut_overshoot_neighbour_conflicts_and_clean_swap_error(self):
        lock = threading.Lock()
        # 1. Half-frame overshoot on l_cut (1.984 s at 30 fps = 60 frames = 2.000 s; 2.0 + 1.01 > 3.0) drops l_cut cleanly.
        req_over = {
            "size": "160x90", "fps": 30, "captions": False,
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 1.984, "l_cut": 1.01,
                 "alternative": {"source": str(self.vid_hd_24), "in": 0.0, "out": 3.0}},
                {"source": str(self.vid_b), "in": 0.0, "out": 2.0},
            ],
        }
        r_over = render.render_timeline({**req_over, "audition": 1}, self.root / "lcut_over.mp4",
                                        dry_run=True, use_defaults=False)
        self.assertNotIn("l_cut", r_over["audition"]["keep_clip"])
        self.assertTrue(r_over["audition"]["dropped_splits"])

        # 2. Neighbour l_cut / j_cut conflicts with speed / reverse alternatives.
        req_nl = {
            "size": "160x90", "fps": 15, "captions": False,
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 2.0, "l_cut": 0.4},
                {"source": str(self.vid_b), "in": 0.0, "out": 2.0,
                 "alternative": {"source": str(self.vid_alt), "in": 0.0, "out": 4.5, "speed": 2.0}},
            ],
        }
        r_nl = render.render_timeline({**req_nl, "audition": 2}, self.root / "nl.mp4",
                                      dry_run=True, use_defaults=False)
        self.assertTrue(any('dropped "l_cut"' in s for s in r_nl["audition"]["dropped_splits"]))
        with self.assertRaisesRegex(ValueError, 'dropped "l_cut"'):
            timeline.swap(req_nl, 1)
        out_nl = self.root / "nl_save.mp4"
        render.render_timeline(req_nl, out_nl, draft=True, use_defaults=False)
        st_nl = review.state(str(out_nl))
        saved_nl = review.save(str(out_nl), {
            "version": st_nl["version"],
            "clips": [{"i": 0}, {"i": 1, "take": "alternative"}],
            "settings": {"size": "160x90", "captions": False},
        }, lock)
        self.assertNotIn("l_cut", saved_nl["state"]["clips"][0])

        req_nj = {
            "size": "160x90", "fps": 15, "captions": False,
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 2.0,
                 "alternative": {"source": str(self.vid_alt), "in": 0.0, "out": 3.0, "reverse": True}},
                {"source": str(self.vid_b), "in": 1.0, "out": 3.0, "j_cut": 0.4},
            ],
        }
        r_nj = render.render_timeline({**req_nj, "audition": 1}, self.root / "nj.mp4",
                                      dry_run=True, use_defaults=False)
        self.assertTrue(any('dropped "j_cut"' in s for s in r_nj["audition"]["dropped_splits"]))
        with self.assertRaisesRegex(ValueError, 'dropped "j_cut"'):
            timeline.swap(req_nj, 0)

        # 3. Clean swap error on incompatible j_cut (no duplicate clip prefix, no raw 48 kHz samples, gives fix).
        req_jbad = {
            "size": "160x90", "fps": 15, "captions": False,
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 2.0},
                {"source": str(self.vid_b), "in": 1.0, "out": 2.5, "j_cut": 0.4,
                 "alternative": {"source": str(self.vid_alt), "in": 0.0, "out": 3.0}},
            ],
        }
        with self.assertRaises(ValueError) as ctx_j:
            timeline.swap(req_jbad, 1)
        jmsg = str(ctx_j.exception)
        self.assertEqual(jmsg.count("video clip 2:"), 1)
        self.assertNotIn("samples", jmsg)
        self.assertIn("handles", jmsg)

    def test_audition_report_pinned_top_and_no_contradictory_alternative_line(self):
        # 1. No contradictory alternative line for clip k in dry-run or full audition reports.
        req = {
            "size": "160x90", "fps": 15, "captions": False,
            "story": ["a", "b"],
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 1.0, "mute": True, "story": "a"},
                {"source": str(self.vid_b), "in": 0.0, "out": 1.0, "mute": True, "story": "b",
                 "alternative": {"source": str(self.vid_alt), "in": 0.0, "out": 3.0}},
            ],
        }
        rep = render.report(render.render_timeline({**req, "audition": 2}, self.root / "no_contra.mp4",
                                                   dry_run=True, use_defaults=False))
        self.assertIn("Auditioning video clip 2", rep)
        self.assertNotIn("video clip 2 alternative (", rep)

        # 2. Omitting size/fps pins them in audition_info["pinned_top"] and in the keep instruction.
        req_inferred = {
            "captions": False, "audition": 1,
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 2.0, "mute": True,
                 "alternative": {"source": str(self.vid_hd_24), "in": 0.0, "out": 3.0}},
                {"source": str(self.vid_b), "in": 0.0, "out": 1.0, "mute": True},
            ],
        }
        res_inf = render.render_timeline(req_inferred, self.root / "inferred.mp4", dry_run=True, use_defaults=False)
        self.assertEqual(res_inf["audition"]["pinned_top"], {"size": "160x90", "fps": 15})
        rep_inf = render.report(res_inf)
        self.assertIn('"size": "160x90", "fps": 15 on the timeline', rep_inf)
        rebuilt = copy.deepcopy(req_inferred)
        rebuilt.pop("audition")
        rebuilt.update(res_inf["audition"]["pinned_top"])
        rebuilt["video"][0] = res_inf["audition"]["keep_clip"]
        self.assertEqual(timeline.normalize(rebuilt), res_inf["timeline"])

        # Single-clip timeline with colour alternative also pins size/fps so pasting keep_clip succeeds.
        req_col = {
            "captions": False, "audition": 1,
            "video": [{"source": str(self.vid_a), "in": 0.0, "out": 2.0, "mute": True,
                       "alternative": {"color": "#102030", "duration": 2.0}}],
        }
        res_col = render.render_timeline(req_col, self.root / "inferred_col.mp4", dry_run=True, use_defaults=False)
        self.assertEqual(res_col["audition"]["pinned_top"], {"size": "160x90", "fps": 15})
        rebuilt_col = {**req_col, **res_col["audition"]["pinned_top"], "video": [res_col["audition"]["keep_clip"]]}
        rebuilt_col.pop("audition")
        self.assertEqual(timeline.normalize(rebuilt_col), res_col["timeline"])

    def test_story_notes_multishot_repetition_transition_peak_and_repeated_beat_name(self):
        idx_a = make_index(self.vid_a, [])
        # Two shots: shot 0 (0-2.0 s) and shot 1 (2.0-4.0 s). Clip 1 [0.5-2.5] midpoint is 1.5 s (shot 0)
        # yet plays 0.5 s of shot 1; non-adjacent clip 3 [2.8-3.8] plays shot 1.
        (idx_a.dir / "shots.json").write_text(json.dumps([
            {"i": 0, "s": 0.0, "e": 2.0, "tags": {}},
            {"i": 1, "s": 2.0, "e": 4.0, "tags": {}},
        ]))
        # Motion peak in clip 1 at 2.40 s -> with 0.60 s fade (cut midpoint at 1.70 s), output time 1.90 s is AFTER cut!
        (idx_a.dir / "motion.json").write_text(json.dumps({
            "version": 1, "rate": "15", "size": [160, 90], "frames": 60, "hop": 0.1,
            "action": [0.01] * 40,
            "peaks": [{"t": 2.40, "a": 0.4, "shot": 1}],
            "shots": [{"i": 1, "peak": 2.40, "action": 0.05}],
            "ranked": 1,
        }))
        req = {
            "size": "160x90", "fps": 15, "captions": False,
            "story": ["calm", "rapid", "calm"],
            "video": [
                {"source": str(self.vid_a), "in": 0.5, "out": 2.5, "mute": True, "story": "calm"},
                {"source": str(self.vid_b), "in": 0.0, "out": 1.6, "mute": True, "story": "rapid",
                 "transition": {"type": "fade", "duration": 0.6}},
                {"source": str(self.vid_a), "in": 2.8, "out": 3.8, "mute": True, "story": "calm"},
                {"source": str(self.vid_c), "in": 0.0, "out": 1.0, "mute": True, "story": "calm"},
            ],
        }
        notes = "\n".join(timeline_checks.story_notes(req, timeline.normalize(req)))
        self.assertIn("clips 1 and 3 both come from shot 1 of clip_a.mov", notes)
        self.assertIn("clip 1 action peak at 1.90 s, 0.20 s after cut", notes)
        self.assertNotIn('("calm" -> "calm")', notes)

    def test_snap_change_window_lost_pin_and_review_save_preview(self):
        lock = threading.Lock()
        # 1. Forward cut move under snap includes the shifted frames in change_window.
        # Cut 1->2 sits at 1.30 s (0.20 s before beat 1.50 s); original clip 1 ends at vid_a out=4.0 (no handle after out),
        # while alternative on clip 2 lets snap roll? Swap clip 1 with alt having handle after out so cut 1 moves forward!
        req_fwd = {
            "size": "160x90", "fps": 15, "captions": False, "snap": "beats",
            "video": [
                {"source": str(self.vid_a), "in": 2.7, "out": 4.0, "mute": True,
                 "alternative": {"source": str(self.vid_alt), "in": 0.5, "out": 3.5}},
                {"source": str(self.vid_b), "in": 0.5, "out": 2.0, "mute": True},
                {"source": str(self.vid_c), "in": 0.0, "out": 1.0, "mute": True},
            ],
            "audio": [{"source": str(self.music), "role": "music", "start": 0.0, "in": 0.0, "gain": -12}],
        }
        plan_fwd = timeline.audition_plan(req_fwd, 0, strict_snap=False, allow_slot_sound_change=True)
        self.assertTrue(plan_fwd["moved_cuts"])
        cw_b = timeline.change_window(plan_fwd["before"], 0)
        cw_a = timeline.change_window(plan_fwd["after"], 0)
        self.assertEqual(plan_fwd["change_window"], [min(cw_b[0], cw_a[0]), max(cw_b[1], cw_a[1])])

        # 2. Lost pinned audio cue is STILL rejected under snap (even when moved_cuts=[]).
        req_snap_pin = {
            "size": "160x90", "fps": 15, "captions": False, "snap": "beats",
            "video": [
                {"source": str(self.vid_b), "in": 0.0, "out": 1.5, "mute": True,
                 "alternative": {"source": str(self.vid_alt), "in": 0.0, "out": 3.0}},
                {"source": str(self.vid_c), "in": 0.0, "out": 1.5, "mute": True},
            ],
            "audio": [
                {"source": str(self.music), "role": "music", "start": 0.0, "in": 0.0, "gain": -12},
                {"source": str(self.vid_a), "pin": {"source": str(self.vid_b), "at": 0.8}},
            ],
        }
        n_sp = timeline.normalize(req_snap_pin)
        info_sp = timeline.alternative_info(req_snap_pin["video"][0], n_sp, 0)
        self.assertFalse(info_sp["fits"])
        self.assertIn("pinned", info_sp["reason"])
        with self.assertRaisesRegex(ValueError, "lost its pinned moment"):
            render.render_timeline({**req_snap_pin, "audition": 1}, self.root / "snap_pin.mp4",
                                   dry_run=True, use_defaults=False)

        # 3. Beat-snapped review.preview and review.save succeed when alternative rolls a cut.
        req_snap = {
            "size": "160x90", "fps": 15, "captions": False, "snap": "beats",
            "video": [
                {"source": str(self.vid_a), "in": 0.5, "out": 1.7, "mute": True},
                {"source": str(self.vid_b), "in": 0.0, "out": 1.8, "mute": True,
                 "alternative": {"source": str(self.vid_alt), "in": 1.0, "out": 4.0}},
                {"source": str(self.vid_c), "in": 0.5, "out": 2.0, "mute": True},
            ],
            "audio": [{"source": str(self.music), "role": "music", "start": 0.0, "in": 0.0, "gain": -12}],
        }
        out_snap = self.root / "snap_review.mp4"
        render.render_timeline(req_snap, out_snap, draft=True, use_defaults=False)
        st_snap = review.state(str(out_snap))
        self.assertTrue(st_snap["clips"][1]["alternative"]["fits"])
        prev_res = review.preview(str(out_snap), {
            "version": st_snap["version"],
            "clips": [{"i": 0}, {"i": 1, "take": "alternative"}, {"i": 2}],
            "settings": {"size": "160x90", "captions": False},
            "preview_frames": st_snap["clips"][1]["alternative"]["neighbour_frames"],
        }, self.root / "snap_prev_out.mov", lock)
        self.assertTrue(prev_res.get("notes"))
        save_res = review.save(str(out_snap), {
            "version": st_snap["version"],
            "clips": [{"i": 0}, {"i": 1, "take": "alternative"}, {"i": 2}],
            "settings": {"size": "160x90", "captions": False},
        }, lock)
        self.assertTrue(save_res.get("notes"))
        self.assertEqual(save_res["state"]["clips"][1]["source"], str(self.vid_alt.resolve()))

    def test_proposals_stage_resolves_audition_durability_and_versions(self):
        out = self.root / "prop_aud.mp4"
        req = {
            "size": "160x90", "fps": 15, "captions": False,
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 1.0, "mute": True,
                 "alternative": {"source": str(self.vid_alt), "in": 0.0, "out": 3.0}},
                {"source": str(self.vid_b), "in": 0.0, "out": 1.0, "mute": True},
            ],
        }
        render.render_timeline(req, out, draft=False, use_defaults=False)
        rec = review.record(out)

        # 1. Staging {"audition": 1} tracks the alternative source in candidate_versions.
        p = proposals.Proposal(out, {"version": rec["mtime"]}, "Try alternative", "codex", None, saved=True)
        try:
            p.prepare_base()
            p.stage({"audition": 1}, [{"at": 0.5, "track": "picture", "label": "Alt"}])
            self.assertIn(self.vid_alt.resolve(), p.candidate_versions)
        finally:
            p.close()

        # 2. Staging an audition whose alternative lives inside .framx-proposal-... or points at self.output is rejected.
        p2 = proposals.Proposal(out, {"version": rec["mtime"]}, "Bad temp alt", "codex", None, saved=True)
        try:
            p2.prepare_base()
            temp_alt = p2.movie.parent / "temp_alt.mov"
            temp_alt.write_bytes(self.vid_alt.read_bytes())
            bad_video = copy.deepcopy(req["video"])
            bad_video[0]["alternative"] = {"source": str(temp_alt), "in": 0.0, "out": 2.0}
            with self.assertRaisesRegex(ValueError, "durable sources"):
                p2.stage({"video": bad_video, "audition": 1}, [{"at": 0.5, "track": "picture", "label": "Temp"}])
            bad_video[0]["alternative"] = {"source": str(out), "in": 0.0, "out": 2.0}
            with self.assertRaisesRegex(ValueError, "durable sources"):
                p2.stage({"video": bad_video, "audition": 1}, [{"at": 0.5, "track": "picture", "label": "Out"}])
        finally:
            p2.close()

    def test_review_split_with_take_alternative_and_stale_length_cleared(self):
        lock = threading.Lock()
        make_index(self.vid_a, sample_words())
        out = self.root / "split_take_len.mp4"
        req = {
            "size": "160x90", "fps": 15, "captions": False, "length": 3.0,
            "video": [
                {"source": str(self.vid_a), "in": 0.0, "out": 2.0, "mute": False, "story": "setup",
                 "alternative": {"source": str(self.vid_alt), "in": 0.0, "out": 4.0}},
                {"source": str(self.vid_a), "in": 2.0, "out": 3.0, "mute": False, "story": "payoff"},
            ],
        }
        render.render_timeline(req, out, draft=True, use_defaults=False)
        rec = review.record(out)

        # 1. Splitting clip 0 when both halves carry take="alternative" swaps only the first half.
        edited = review._edited_timeline(rec, {
            "clips": [
                {"i": 0, "in": 0.0, "out": 1.0, "take": "alternative"},
                {"i": 0, "in": 1.0, "out": 2.0, "take": "alternative"},
                {"i": 1, "in": 2.0, "out": 3.0},
            ],
            "settings": {"size": "160x90", "captions": False, "length": 3.0},
        }, lambda p: edit.Index(p))
        self.assertEqual(edited["video"][0]["source"], str(self.vid_alt))
        self.assertEqual(edited["video"][1]["source"], str(self.vid_a))
        self.assertNotIn("alternative", edited["video"][1])
        self.assertIsNone(edited["length"])

        # 2. Saving take="alternative" on a single-source speech timeline with length clears stale length.
        st = review.state(str(out))
        self.assertTrue(st["simple"])
        saved = review.save(str(out), {
            "version": st["version"],
            "clips": [{"i": 0, "take": "alternative"}, {"i": 1}],
            "settings": {"size": "160x90", "captions": False, "length": 3.0},
        }, lock)
        self.assertFalse(saved["state"]["simple"])
        self.assertIsNone(saved["state"]["settings"]["length"])
