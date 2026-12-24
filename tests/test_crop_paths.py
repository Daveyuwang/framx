"""A crop that follows someone keeps its path as the edit goes on. Another title or a shorter cut leaves the framing alone."""
import json
import math
import subprocess
from fractions import Fraction
from unittest import mock

import numpy as np

from framx import follow, headless, media, picture_checks, render, review, timeline
from tests.helpers import SessionTestCase, make_music, make_recording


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

    def test_a_frame_held_in_a_shot_does_not_divide_its_path(self):
        clip = lambda a, b, **more: {"source": str(self.talk), "in": a, "out": b, **more}
        held = lambda t, **more: {"source": str(self.talk), "at": t, "duration": .5, **more}
        place = lambda c, k: render.crop_window(c, (90, 160), (320, 240), k, 30)[0]
        asked = lambda looks: [call.args[1:3] for call in looks.call_args_list if not call.kwargs.get("every")]
        with mock.patch("framx.follow.subjects", side_effect=walking) as looks:
            whole = timeline.normalize({**self.tall, "video": [clip(2, 14)]})["video"][0]
            steps = [place(whole, k) for k in range(360)]
            self.assertAlmostEqual(place(render.last_frame(whole, Fraction(30)), 0), steps[-1], delta=.002)  # under a blurred card
            for name, rows, starts in (("two holds", [clip(2, 5), held(5), clip(5, 9), held(9), held(9), clip(9, 14)], [0, 90, 90, 210, 210, 210]),
                                       ("a camera on the hold", [clip(2, 5), held(5, camera={"from": [.5, .5, 1], "to": [.5, .5, 2]}), clip(5, 14)], [0, None, 90]),
                                       ("an earlier moment", [clip(2, 9), held(5), clip(9, 14)], [0, 90, 210])):
                with self.subTest(name):
                    render._plan.cache_clear()
                    looks.reset_mock()
                    for c, start in zip(timeline.normalize({**self.tall, "video": rows})["video"], starts):
                        if start is not None:
                            self.assertAlmostEqual(place(c, 0), steps[start], delta=.002)
                            self.assertAlmostEqual(place(c, c["frames"] - 1), steps[start + (c["frames"] - 1 if c["kind"] == "clip" else 0)], delta=.002)
                    self.assertEqual(asked(looks), [(2, 14)])
            made = self.edit("held.mp4", timeline={**self.tall, "video": [clip(2, 5), held(5), clip(5, 9)]})[0]
            again = {"base": made["output"], "version": made["version"]}
            paths = lambda made: [(p["in"], p["out"]) for p in review.record(made["output"])["request"]["crop_paths"]]
            self.assertEqual(paths(made), [(2, 9), (5, 5)])
            longer = self.edit("longer.mp4", **again, replace={"/video/2/out": 11})[0]  # the whole shot is, so all of it is framed anew
            self.assertEqual(paths(longer), [(2, 11), (5, 5)])
        with self.still:
            alone = self.edit("alone.mp4", **again, replace={"/video": [held(5), clip(7, 9)]})[0]  # it stays as it was without the shot around it
        was, now = (review.record(edit["output"])["timeline"]["video"] for edit in (made, alone))
        self.assertEqual(place(now[0], 0), place(was[1], 0))
        self.assertAlmostEqual(place(was[1], 0), place(was[2], 0), delta=.002)

    def test_a_saved_held_frame_stays_where_it_is(self):
        clip = lambda a, b, **more: {"source": str(self.talk), "in": a, "out": b, **more}
        held = lambda t: {"source": str(self.talk), "at": t, "duration": .5}
        place = lambda n: render.crop_window(n["video"][-1], (90, 160), (320, 240), 0, 30)[0]
        for name, rows, later in (("its shot ends earlier", [clip(2, 9), held(8.5)], [clip(2, 8), held(8.5)]),
                                  ("its shot is framed by hand", [clip(2, 9), held(8.5)], [clip(2, 9, focus=[.7, .5]), held(8.5)]),
                                  ("it was, beside one that follows", [clip(2, 5), clip(5, 9, focus=[.7, .5]), held(5)], None),
                                  ("only a part is steadied", [clip(2, 5, stabilize=True), clip(5, 9), held(9)], None),
                                  ("only a part around it is steadied", [clip(2, 5, stabilize=True), held(5), clip(5, 9), held(9)], None)):
            with self.subTest(name):
                render._plan.cache_clear()
                with mock.patch("framx.follow.subjects", side_effect=walking):
                    first = timeline.normalize(tl := {**self.tall, "overlays": [], "video": rows})
                    was, saved = place(first), render.keep_paths(tl, first)
                render._plan.cache_clear()
                with self.still:
                    self.assertEqual(place(timeline.normalize({**saved, "video": later or rows})), was)
                    render.keep_paths(saved, timeline.normalize(saved))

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
        with mock.patch("framx.follow.subjects", side_effect=walking):
            for filters, steady in (("hue=s=0", True), ("hue=H=t", False)):  # one of them counts time from the start of the shot
                graded = render.keep_paths(tl := {**self.tall, "video": [{**shot, "filters": filters, "speed": 2}]}, timeline.normalize(tl))
                for part in ({"in": 5}, {"speed": 1}):
                    [c] = timeline.normalize({**graded, "video": [{**graded["video"][0], **part}]})["video"]
                    self.assertEqual("crop_path" in c, steady, (filters, part))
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


class TestOlderEdits(SessionTestCase):
    """framx 0.9.3 kept a path beside the edit, and earlier versions kept none."""

    def test_the_plan_of_then_is_found_again(self):
        """These are the numbers of framx 0.9.2 for the same looks."""
        walk = [{"faces": [[.45 + .3 * math.sin(k / 6), .3, .1, .15]], "people": []} for k in range(40)]
        pair = [{"people": [[.1 + x, .2, .2, .7, .9], [.6 + x, .2, .15, .6, .8], [.9, .5, .02, .05, .9]]}
                for x in (.05 * math.sin(k / 4) for k in range(40))]
        view = [{"people": [[.4, .2, .2, .7, .3]], "salient": [[0, 0, .95, 1], [.1 if k < 24 else .6, .4, .3, .3], [.1, .1, .05, .05]]} for k in range(40)]
        for rows, cuts, window, keys in ((walk, [], .316, {0: .5386, 2.25: .7442, 5.5: .3854, 7.75: .2529, 9.25: .4345, 9.999: .5032}),
                                         (pair, [], 1, {0: .4432, 9.999: .4432}), (view, [6.1], .385, {0: .25, 5.999: .25, 6: .75, 9.999: .75})):
            path, width, lost = follow.first_plan(rows, .31640625, cuts)
            self.assertEqual((round(width, 3), lost), (window, 0))
            for t, x in keys.items():
                self.assertAlmostEqual(dict((round(a, 3), b) for a, b in path)[t], x, places=4)

    def test_a_change_leaves_their_picture_alone(self):
        talk, song = make_recording(self.media_dir / "talk.mp4"), make_music(self.media_dir / "song.wav")
        wide = lambda video, start, end, every=None, **_: [{"salient": [[.05, .2, .8, .6]]}] * round((end - start) / (every or 1 / follow.FPS))
        then = mock.patch("framx.follow.plan", side_effect=lambda rows, native, cuts=(): follow.first_plan(rows, native, cuts))  # shows it whole
        tall = {"size": "90x160", "captions": False, "video": [{"source": str(talk), "in": 2, "out": 5}],
                "overlays": [{"text": "First", "start": 0, "end": 1}], "audio": [{"source": str(song), "gain": -12}]}
        for version, fit in ((2, "crop"), (3, "crop"), (2, "blur")):
            with self.subTest(f"0.9.{version}", fit=fit), mock.patch("framx.follow.subjects", side_effect=wide) as looks:
                render._plan.cache_clear()
                with then:
                    movie = self.edit(f"{version} {fit}.mp4", timeline={**tall, "fit": fit})[0]["output"]
                file, was = render.record_path(movie), self.pictures(movie)
                rec = json.loads(file.read_text())
                [clip] = rec["timeline"]["video"]
                path = clip.pop("crop_path", None)
                for made, key in ((rec, "framx"), (rec["request"], "crop_paths"), (clip, "blur_edges"), (rec["layout"]["streams"], "picture")):
                    made.pop(key, None)
                if path and version == 3:
                    rec["crop_paths"] = {"0": {key: path[key] for key in ("in", "keys", "native", "window")}}
                file.write_text(json.dumps(rec))
                render._plan.cache_clear()
                looks.reset_mock()
                base = {"base": movie, "version": self.agent("prepare_edit", video=movie)[0]["version"]}
                quiet = self.edit(f"{version} {fit} quiet.mp4", **base, replace={"/audio/0/gain": -20})[0]
                self.assertEqual(review.record(quiet["output"])["reused"], "picture")
                titled = self.edit(f"{version} {fit} titled.mp4", **base, replace={"/overlays/0/text": "Second"})[0]
                self.assertLess(np.abs(self.pictures(titled["output"]) - was)[30:].mean(axis=(1, 2)).max(), 3)
                self.assertFalse([note for made in (quiet, titled) for note in made["notes"] if "older framx" in note])
                self.assertEqual(looks.called, fit == "crop" and version == 2)

    def pictures(self, path):
        raw = subprocess.run([media.ffmpeg(), "-v", "error", "-i", str(path), "-an", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                             capture_output=True, check=True).stdout
        return np.frombuffer(raw, np.uint8).reshape(-1, 160, 90).astype(np.int16)


if __name__ == "__main__":
    import unittest
    unittest.main()
