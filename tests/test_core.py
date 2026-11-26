"""Real-media tests for timeline normalization, rendering, audio mixing, and edit planning."""
import unittest

from vidx import edit, media, render, sound, timeline
from tests.helpers import IsolatedTestCase, make_index, make_music, make_video, sample_words


class TestCorePipeline(IsolatedTestCase):

    def test_timeline_render_exact_frames_overlays_and_audio(self):
        src = make_video(self.media_dir / "talk.mp4", duration=3.0, size="640x360", fps=30)
        make_index(src, sample_words())
        bed = make_music(self.media_dir / "bed.wav", duration=5.0, bpm=120)
        out = self.root / "out.mp4"

        tl = {
            "size": "640x360",
            "fps": 30,
            "captions": True,
            "loudness": -14,
            "video": [
                {"source": str(src), "in": 0.20, "out": 1.25},
                {"source": str(src), "in": 1.55, "out": 2.75, "transition": {"type": "fade", "duration": 0.3}},
                {"title": ["Ada Lovelace", "1843"], "duration": 1.0, "background": "blur"},
            ],
            "overlays": [
                {"text": "Opening note", "start": 0.1, "end": 1.0, "position": "top", "background": "#000000AA"},
            ],
            "audio": [
                {"source": str(bed), "in": 0.0, "under": 18, "duck": True, "fade_out": 0.5},
            ],
        }
        res = render.render_timeline(tl, out)
        self.assertTrue(out.is_file())
        self.assertTrue(out.with_suffix(".srt").is_file())
        info = media.probe(out)
        self.assertEqual((info["width"], info["height"]), (640, 360))
        # 1.05 + 1.20 - 0.30 (fade overlap) + 1.00 = 2.95 s
        self.assertAlmostEqual(info["duration"], 2.95, delta=0.08)
        self.assertGreater(res["captions"], 0)
        self.assertIsNotNone(res["sound"]["loudness"])
        self.assertLessEqual(res["sound"]["peak"], -0.9)

    def test_render_fit_blur_sets_dimensions_and_record(self):
        src = make_video(self.media_dir / "wide.mp4", duration=2.0, size="640x360", fps=30)
        out = self.root / "blur.mp4"
        res = render.render_timeline({
            "size": "360x640",
            "fps": 30,
            "fit": "blur",
            "captions": False,
            "video": [{"source": str(src), "in": 0.0, "out": 1.5}],
        }, out)
        info = media.probe(out)
        self.assertEqual((info["width"], info["height"]), (360, 640))
        self.assertAlmostEqual(res["duration"], 1.5, delta=0.08)

    def test_render_zoom_with_follow_focus(self):
        """Regression test for render.py:246 crashing when zoom is combined with focus='follow'."""
        src = make_video(self.media_dir / "wide.mp4", duration=2.0, size="640x360", fps=30)
        out = self.root / "zoom-follow.mp4"
        res = render.render_timeline({
            "size": "360x640",
            "fps": 30,
            "captions": False,
            "video": [{"source": str(src), "in": 0.0, "out": 1.2, "zoom": [1.0, 1.12]}],
        }, out)
        info = media.probe(out)
        self.assertEqual((info["width"], info["height"]), (360, 640))
        self.assertAlmostEqual(res["duration"], 1.2, delta=0.08)

    def test_timeline_snap_to_beats(self):
        src = make_video(self.media_dir / "broll.mp4", duration=4.0, size="640x360", fps=30, silent=True)
        bed = make_music(self.media_dir / "beat.wav", duration=6.0, bpm=120)
        m = sound.music(bed)
        self.assertIsNotNone(m["tempo"])
        self.assertAlmostEqual(m["tempo"], 120.0, delta=2.0)
        n = timeline.normalize({
            "size": "640x360",
            "fps": 30,
            "snap": "beats",
            "video": [
                {"source": str(src), "in": 0.0, "out": 1.12, "mute": True},
                {"source": str(src), "in": 1.5, "out": 2.65, "mute": True},
                {"source": str(src), "in": 2.8, "out": 3.8, "mute": True},
            ],
            "audio": [{"source": str(bed), "in": 0.0}],
        })
        self.assertIsNotNone(n["snap"])
        self.assertGreaterEqual(len(n["snap"]["moved"]), 1)
        spans = timeline.times(n)
        for _, cut_t in spans[:-1]:
            nearest_beat = min(m["beats"], key=lambda b: abs(b - cut_t))
            self.assertLessEqual(abs(cut_t - nearest_beat), 1 / 30 + 0.01)

    def test_edit_plan_and_cjk_captions(self):
        src = make_video(self.media_dir / "talk.mp4", duration=3.0, size="640x360", fps=30)
        idx = make_index(src, sample_words())
        # Rough cut ending right inside "world." (0.66..1.12) must snap outside word sound.
        p = edit.plan(idx, [[0.35, 0.90]], sentences=True)
        s, e = p["cuts"][0]
        self.assertLessEqual(s, 0.28)
        self.assertGreaterEqual(e, 1.12)
        self.assertEqual(p["problems"], [])

        # CJK captions break by character width and strip trailing Chinese punctuation.
        cjk = [{"w": ch, "s": i * 0.2, "e": (i + 1) * 0.2}
               for i, ch in enumerate("今天我们来聊聊如何把长视频剪得更好看，并且保持节奏。")]
        cues = edit.captions([(cjk, 0.0, 6.0, 0.0, 1.0)], max_chars=20)
        self.assertGreaterEqual(len(cues), 2)
        for _, _, text in cues:
            self.assertFalse(text.endswith(("，", "。")))
            self.assertLessEqual(edit.width(text), 24)


if __name__ == "__main__":
    unittest.main()
