"""Inspect the encoded picture as well as the timed script and the next editable cut."""
import json
import subprocess
from unittest.mock import patch

import numpy as np

from framx import capcheck, caption_presets, headless, media, render, review, timeline
from tests.helpers import IsolatedTestCase, make_index, make_video, sample_words


class Presets(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.out = self.root / "cut.mp4"
        self.source = self.root / "source.words.json"
        self.words = [{"w": "Monday", "s": .1, "e": .5}, {"w": "morning", "s": .5, "e": .95}]
        self.source.write_text(json.dumps({"words": self.words}))
        self.base = {"size": "480x270", "fps": 30, "video": [{"color": "#121212", "duration": 1.2}]}

    def frames(self, preset, words, **extra):
        path = self.root / (preset + words[0]["w"] + ".mp4")
        plan = {**self.base, "caption_style": {"preset": preset}, "caption_words": words, **extra}
        headless.edit_video(path, timeline=plan, check="media")
        data = subprocess.check_output([media.ffmpeg(), "-loglevel", "error", "-i", str(path), "-f", "rawvideo",
                                        "-pix_fmt", "rgb24", "-"])
        self.assertEqual(json.loads(path.with_suffix(".words.json").read_text())["words"], words)
        return np.frombuffer(data, np.uint8).reshape(-1, 270, 480, 3)

    def test_the_active_word_changes_on_the_first_frame_of_its_sound(self):
        for first, last in (("Monday", "morning"), ("雨后", "清晨")):
            with self.subTest(language=first):
                words = [{**self.words[0], "w": first}, {**self.words[1], "w": last}]
                rgb = self.frames("karaoke-highlight", words)
                yellow = (rgb[..., 0] > 195) & (rgb[..., 1] > 140) & (rgb[..., 2] < 90)
                self.assertFalse(yellow[2].any())
                for k in (3, 14, 15, 22):
                    xs = np.where(yellow[k])[1]
                    self.assertGreater(len(xs), 15, f"Frame {k} should have highlighted text")
                    self.assertLess(xs.mean(), 235) if k < 15 else self.assertGreater(xs.mean(), 245)
                rgb = self.frames("word-pop", words)
                lit = rgb[..., 0] > 145
                self.assertFalse(lit[2].any())
                for k in (3, 15):
                    start = np.where(lit[k])[1]
                    peak = np.where(lit[k+3])[1]
                    hold = np.where(lit[k+7])[1]
                    self.assertGreater(np.ptp(peak), np.ptp(start) * 1.15)
                    self.assertGreater(np.ptp(peak), np.ptp(hold))
                    self.assertAlmostEqual((peak.max()+peak.min())/2, 240, delta=5)
                self.assertFalse(lit[-1].any())

    def test_import_once_change_a_word_retime_and_reopen_without_asr(self):
        video = make_video(self.root / "input.mp4", duration=1.2)
        with patch("framx.headless._indexed", side_effect=AssertionError("unexpected new transcription")):
            headless.edit_video(self.out, video=video, check="media",
                                caption_style={"preset": "word-pop", "words_file": str(self.source)})
            self.source.unlink()
            revised = self.root / "next.mp4"
            headless.edit_video(revised, video=self.out, check="media", replace_text=["Monday", "Sunday"],
                                caption_style={"preset": "karaoke-highlight"}, size="360x360")
            request = headless.prepare_edit(revised)["timeline"]
            self.assertEqual(request["caption_style"], {"preset": "karaoke-highlight"})
            self.assertEqual(request["caption_words"], [{**self.words[0], "w": "Sunday"}, self.words[1]])
            self.assertEqual(request["video"][0]["source"], str(video.resolve()))
            self.assertIn("Sunday", revised.with_suffix(".srt").read_text())
            shorter = self.root / "excerpt.mp4"
            headless.edit_video(shorter, video=revised, trim=[.5, .1], speed=1.5, check="media")
            self.assertEqual(headless.prepare_edit(shorter)["timeline"]["caption_words"],
                             [{"w": "morning", "s": 0, "e": .3}])

    def test_index_and_words_file_share_the_same_editorial_clock(self):
        video = make_video(self.root / "input.mp4")
        make_index(video, sample_words())
        headless.edit_video(self.out, video=video, caption_style={"preset": "word-pop"}, check="media")
        path = self.out.with_suffix(".words.json")
        other = self.root / "new.mp4"
        headless.edit_video(other, video=video, check="media", caption_style={"preset": "word-pop", "words_file": str(path)})
        self.assertEqual(json.loads(path.read_text())["cues"], json.loads(other.with_suffix(".words.json").read_text())["cues"])
        self.assertIn("Hello world", self.out.with_suffix(".srt").read_text())

    def test_independent_single_word_coverage(self):
        self.frames("word-pop", self.words)
        output = self.root / "word-popMonday.mp4"
        events = review.record(output)["word_events"]
        self.assertEqual(events, [[.1, .5, "Monday"], [.5, 1.1, "morning"]])
        self.assertEqual(capcheck.written_timing(events, self.words)["median"], 0)
        frames = [[] for _ in range(12)]
        frames[2] = [{"text": "Monday", "conf": .9, "y": .16}]
        frames[6] = [{"text": "mornings", "conf": .95, "y": .16}]
        self.assertEqual(capcheck.subtitle_readings(frames, events, 0, [.72,.88]), {"total":2,"unread":[.5]})
        frames[6][0]["text"] = "morning"
        self.assertFalse(capcheck.subtitle_readings(frames, events, 0, [.72,.88])["unread"])

    def test_bilingual_fixed_baselines_and_single_srt(self):
        spoken = [(.1, .5, "Good"), (.5, .95, "morning")]
        self.assertEqual(caption_presets.stacked_lines(spoken, [(0, .8, "早上好")]),
                         [(0, .1, "早上好"), (.1, .5, "Good\n早上好"), (.5, .8, "morning\n早上好"), (.8, .95, "morning")])
        sub = [{"start": .2, "end": .9, "text": "周一早晨"}]
        rgb = self.frames("bilingual-stack", self.words, subtitles=sub)
        before, both = [np.where(rgb[i, ..., 0] > 150)[0] for i in (4, 17)]
        self.assertEqual(before.min(), both.min())
        self.assertGreater(both.max(), before.max()+12)
        self.assertLess(both.max(), 244)
        self.assertIn("Monday morning\n周一早晨", (self.root / "bilingual-stackMonday.srt").read_text())
        n = timeline.normalize({**self.base, "captions": False, "caption_style": {"preset": "bilingual-stack"},
                                "subtitles": [{**sub[0], "text": "Monday morning\n周一早晨"}]})
        self.assertIn(r"Monday morning\N{\fs17\fnPingFang SC}周一早晨", render.script(n, []))

    def test_bad_timing_conflicts_and_overrides(self):
        for raw in ([], "wrong.txt", [{"s": 0, "e": .4}], [self.words[1], self.words[0]],
                    [{**self.words[0], "e": 2}], [{**self.words[0], "e": float("nan")}]):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                timeline.normalize({**self.base, "caption_words": raw})
        with self.assertRaisesRegex(ValueError, "preset"):
            timeline.caption_style({"preset": ["clean"]})
        with self.assertRaisesRegex(ValueError, "preserve|already exists"):
            headless.edit_video(self.root / "source.mp4", timeline={**self.base, "caption_words": str(self.source)}, check="media")
        self.assertTrue(self.source.is_file())
        n = timeline.normalize({**self.base, "caption_style": {"preset": "bold-box", "color": "#EEFFAA"}})
        self.assertTrue(render.caption_look(n)["box"])
        self.assertEqual(render.caption_look(n)["colour"], "#EEFFAA")
        self.assertFalse(render.caption_look({**n, "caption_style": {"preset": "clean"}})["highlight"])
