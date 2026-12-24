"""A crop that follows someone keeps its path as the edit goes on. Another title or a shorter cut leaves the framing alone."""
import math
import subprocess
from unittest import mock

import numpy as np

from framx import follow, headless, media, picture_checks, render, review, timeline
from tests.helpers import SessionTestCase, make_recording


def walking(video, start, end, every=None, **_):
    """Someone who walks up and down the picture, as Vision sees them in frames taken from `start`."""
    times = np.arange(start, end, every or 1 / follow.FPS)
    return [{"faces": [[.45 + .3 * math.sin(t / 1.5), .3, .1, .15]], "people": []} for t in times]


class TestCropPaths(SessionTestCase):

    def setUp(self):
        super().setUp()
        self.talk = make_recording(self.media_dir / "talk.mp4")
        self.tall = {"size": "90x160", "captions": False,
                     "video": [{"source": str(self.talk), "in": 2, "out": 12}, {"source": str(self.talk), "in": 14, "out": 17}],
                     "overlays": [{"text": "First", "start": .5, "end": 1.5}]}
        with mock.patch("framx.follow.subjects", side_effect=walking):
            self.first = self.edit("first.mp4", timeline=self.tall)[0]
        self.base = {"base": self.first["output"], "version": self.first["version"]}
        self.still = mock.patch("framx.follow.subjects", side_effect=AssertionError("looked for the subject again"))

    def pictures(self, path):
        raw = subprocess.run([media.ffmpeg(), "-v", "error", "-i", str(path), "-an", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"],
                             capture_output=True, check=True).stdout
        return np.frombuffer(raw, np.uint8).reshape(-1, 240, 90)[:, :160].astype(np.int16)

    def shows(self, path, parts):
        """Whether the movie shows these frames of the first one, one part after another, away from its title."""
        ours, was = self.pictures(path), self.pictures(self.first["output"])
        then = np.concatenate([was[a:b] for a, b in parts])
        self.assertEqual(len(ours), len(then))
        self.assertLess(np.abs(ours - then)[60:].mean(axis=(1, 2)).max(), 3)

    def test_every_way_to_change_an_edit_leaves_the_framing_alone(self):
        paths = review.record(self.first["output"])["request"]["crop_paths"]
        self.assertEqual([(p["in"], p["out"]) for p in paths], [(2, 12), (14, 17)])
        self.assertGreater(np.ptp([x for _, x in paths[0]["keys"]]), .2)
        with self.still:
            with self.subTest("an agent changes a title"):
                titled = self.edit("titled.mp4", **self.base, replace={"/overlays/0/text": "Second"})[0]
                self.assertEqual([row["path"] for row in titled["edits"]], ["/overlays/0/text"])
                self.shows(titled["output"], [(0, 390)])
            with self.subTest("an agent cuts a sentence out of the shot"):
                cut = self.edit("cut.mp4", video=self.first["output"], remove=[[4, 5.5]])[0]
                self.shows(cut["output"], [(0, 120), (165, 390)])
                self.assertEqual(review.record(cut["output"])["request"]["crop_paths"], paths)
            with self.subTest("an agent writes the timeline out again"):
                shown = headless.prepare_edit(self.first["output"], mode="timeline")["timeline"]
                self.assertNotIn("crop_paths", shown)
                shown["video"][0]["out"] = 9
                again = self.edit("again.mp4", **self.base, timeline=shown)[0]
                self.shows(again["output"], [(0, 210), (300, 390)])
            with self.subTest("a check draws frames again"):
                rec = review.record(cut["output"])
                drawn = picture_checks.drawn_again(rec, rec["request"], [100, 200], rec["timeline"]["size"])
                for k in drawn:
                    self.assertLess(np.abs(drawn[k][0] - self.pictures(cut["output"])[k]).mean(), 3)
            with self.subTest("the user trims in Studio, then goes back"):
                page = self.page(self.first["output"])
                self.assertEqual(page["clips"][0]["tracking"]["keys"], paths[0]["keys"])
                self.studio(self.first["output"], settings={"size": "90x160"}, clips=[{"i": 0, "in": 5, "out": 12}, {"i": 1}])
                saved = self.page(self.first["output"])
                self.assertEqual(saved["clips"][0]["tracking"], page["clips"][0]["tracking"])  # its own place in the footage
                self.page(self.first["output"], "/revert", {"id": "v1"})
                self.assertEqual(review.record(self.first["output"])["request"]["crop_paths"], paths)

    def test_a_trim_of_a_followed_shot_encodes_little(self):
        with self.still:
            r = render.render_timeline({**self.tall, "video": [{**self.tall["video"][0], "out": 11}, self.tall["video"][1]]},
                                       self.first["output"])
        self.assertLessEqual(r["encoded"], 60)
        self.assertGreater(r["copied_frames"][1] - r["copied_frames"][0], 200)

    def test_other_footage_a_longer_shot_and_another_shape_are_framed_again(self):
        shot, kept = self.tall["video"][0], review.record(self.first["output"])["request"]["crop_paths"]

        def known(size="90x160", **changes):
            n = timeline.normalize({"size": size, "video": [{**shot, **changes}], "crop_paths": kept})
            return "crop_path" in n["video"][0]
        self.assertTrue(known())
        self.assertTrue(known(size="180x320", speed=1.5, reverse=True, look={"saturation": .5}, out=12.03))
        self.assertTrue(known(**{"in": 14.5, "out": 16}))
        for changes in (dict(out=12.5), {"in": 1.5}, {"in": 11, "out": 15}, dict(size="160x160"), dict(size="128x160"),
                        dict(filters="hue=s=0"), dict(stabilize=True), dict(focus=[.4, .5]), dict(fit="pad")):
            with self.subTest(changes):
                self.assertFalse(known(**changes))
        other = make_recording(self.media_dir / "other.mp4", 25)
        self.assertFalse(known(source=str(other)))
        with self.assertRaisesRegex(ValueError, "Leave crop_paths out"):
            timeline.normalize({**self.tall, "crop_paths": [{"in": 0}]})

    def test_part_of_a_path_draws_the_same_lines(self):
        keys = [(0, .2), (1, .6), (2, .6), (2, .3), (4, .5), (9, .1)]
        at = lambda path, t: float(np.interp(t, *zip(*path)))
        for a, b in ((0, 9), (.5, 1.5), (3, 8), (4, 4.5), (8.5, 9.04)):
            part = follow.part(keys, a, b)
            for t in np.arange(0, b - a, .1):
                self.assertAlmostEqual(at(part, t), at(keys, a + t))
        self.assertEqual(len(follow.part(keys, 4.1, 4.2)), 2)

    def test_a_reversed_shot_keeps_its_path_too(self):
        back = {**self.tall, "video": [{**self.tall["video"][0], "reverse": True}], "overlays": []}
        with mock.patch("framx.follow.subjects", side_effect=walking):
            whole = self.edit("back.mp4", timeline=back)[0]
        was = self.pictures(whole["output"])
        for name, span, frames in (("early", {"in": 5}, (0, 210)), ("late", {"out": 9}, (90, 300))):
            with self.subTest(name), self.still:
                part = self.edit(f"{name}.mp4", base=whole["output"], version=whole["version"],
                                 replace={"/video/0": {**back["video"][0], **span}})[0]
                self.assertLess(np.abs(self.pictures(part["output"]) - was[slice(*frames)]).mean(axis=(1, 2)).max(), 3)


if __name__ == "__main__":
    import unittest
    unittest.main()
