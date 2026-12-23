import io
import subprocess
import threading
from unittest import mock

import numpy as np
from PIL import Image

from framx import captioning, media, render, review_frames, review_intent, review_preview, self_review, timeline
from tests.helpers import IsolatedTestCase, make_video


class Preview(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.source = make_video(self.media_dir / "example.mp4", duration=5, size="640x360", fps=30)
        self.tl = dict(fps="24000/1001", size="640x360", captions=False, loudness=False,
                       video=[dict(source=str(self.source), mute=True, focus=[.5, .5], **{"in": .17, "out": 4.2})],
                       overlays=[dict(text="Discovery", start=0, end=4, fade=.35, size=.085)])
        self.cancel = threading.Event()
        self.out = self.root / "original.mp4"

    def preview(self, goal):
        render.render_timeline(self.tl, self.out, use_defaults=False)
        self.n = timeline.normalize(self.tl)
        intent = review_intent.read(goal)
        choices = review_intent.options(self.n, intent)
        with mock.patch.object(render, "_encode", side_effect=AssertionError("Encoded during preview")):
            return review_preview.previews(self.n, self.tl, self.out, choices, intent, self.cancel)

    def check_export(self, take):
        frames = list(take.pictures)
        answer = take.option.answer(take.evidence[0], "evidence")
        delta, _ = self_review.edit(answer, self_review.choices(self.n, frames), frames, self.tl, self.n)
        final = self.root / "final.mp4"
        render.render_timeline({**self.tl, **delta}, final, use_defaults=False)
        self.assertTrue(review_preview.matches(take, final, self.cancel))
        self.assertFalse(review_preview.matches(take, self.out, self.cancel))
        final.unlink()

    def test_title_alternatives_agree_with_the_fractional_clock_and_export(self):
        self.tl.update(fade_in=.55, fade_out=.48)
        takes = self.preview("A wildlife film")
        self.assertEqual(len(takes), 3)
        self.assertTrue(all(list(t.pictures) == list(takes[0].pictures) for t in takes))
        self.assertLessEqual(len(takes[0].pictures), 5)
        board = Image.open(io.BytesIO(review_preview.sheet(self.n, takes)))
        self.assertLess(board.width * board.height, 820000)
        self.assertTrue(set(takes[1].evidence) != set(takes[2].evidence))
        for t in takes[1:]:
            self.check_export(t)

    def test_verified_title_patches_follow_rendered_glyphs_and_cannot_chain(self):
        from framx import review, revision

        render.render_timeline(self.tl, self.out, use_defaults=False)
        orig = review.record(self.out)
        layer = dict(self.tl["overlays"][0], position=[.6, .18], size=.10, start=.501, end=3.334,
                     background="#101010BF")
        request = dict(self.tl, overlays=[layer])
        n = timeline.normalize(request)
        regions = review_frames.title_regions(orig["timeline"], n, self.cancel)
        self.assertGreater(regions[1][2], regions[0][2])
        self.assertEqual(regions[1][-2:], captioning.shown_frames("0:00:00.50", "0:00:03.33", timeline.rate(n)))
        self.assertFalse(review_frames.title_regions(orig["timeline"], dict(n, filters="negate"), self.cancel))
        bad = dict(n, overlays=[dict(n["overlays"][0], position=[.99, .5])])
        self.assertFalse(review_frames.title_regions(orig["timeline"], bad, self.cancel))
        patch = self.root / "patched.mp4"
        clean = self.root / "clean.mp4"
        render.render_timeline(request, clean, use_defaults=False)
        with mock.patch.object(render, "_patch_titles", wraps=render._patch_titles) as compose:
            render.render_timeline(request, patch, use_defaults=False, private_record=render.record_path(patch),
                                   reuse_from=(self.out, orig), title_regions=regions)
            self.assertTrue(review.record(patch)["patched_title"])
            self.assertEqual(compose.call_count, 1)
            self.assertGreater(min(revision.native_similarity([patch, clean], n["frames"], self.cancel)), .98)
            for i, (base, tl) in enumerate([(patch, self.tl),
                                            (self.out, dict(request, fade_out=.3))]):
                dest = self.root / f"recheck-{i}.mp4"
                render.render_timeline(tl, dest, use_defaults=False, private_record=render.record_path(dest),
                                       reuse_from=(base, review.record(base)), title_regions=regions)
                self.assertNotIn("patched_title", review.record(dest))
                self.assertEqual(compose.call_count, 1)

    def test_positioning_short_title_keeps_outside_context(self):
        self.tl["overlays"][0].update(start=2.7, end=3.6, fade=0)
        takes = self.preview("Natural")
        self.assertEqual(len(takes), 3)
        for take in takes[1:]:
            self.assertEqual(take.option.move, "place")
            self.assertTrue(all(2.7 <= f / timeline.rate(self.n) < 3.6 for f in take.evidence))
            self.check_export(take)

    def test_named_title_includes_a_readable_hold_and_context(self):
        self.tl["overlays"][0].update(text="Quiet", size=.064, start=0, end=4, fade=0)
        original, take = self.preview("An opener called Quiet")
        self.assertEqual(take.option.move, "title")
        self.assertLessEqual(len(take.pictures), 4)
        frames = list(take.pictures)
        release = take.option.values[1] * timeline.rate(self.n)
        self.assertGreaterEqual(sum(f < release for f in frames), 2)
        self.assertGreaterEqual(sum(f >= release for f in frames), 1)
        self.assertTrue(set(take.evidence) <= set(frames))
        self.assertNotEqual(take.option.values[2], .064)
        self.assertEqual(list(original.pictures), frames)
        tl, _ = review_intent.apply(take.option, take.evidence[0], self_review.choices(self.n, frames), frames,
                                    self.tl, self.n)
        final = self.root / "final.mp4"
        render.render_timeline({**self.tl, **tl}, final, use_defaults=False)
        self.assertTrue(review_preview.matches(take, final, self.cancel))

    def test_sustained_edge_motion_keeps_the_authored_zoom(self):
        from PIL import ImageDraw
        self.tl.update(size="360x640", overlays=[])
        self.tl["video"][0].update(zoom=[1, 1.08])
        n = timeline.normalize(self.tl)
        self.assertFalse(review_intent.options(n, review_intent.read("Strong finish, keep the camera fixed")))
        choice, = review_intent.options(n, review_intent.read("最后要有冲击力"))
        self.assertEqual(choice.move, "balance")
        still = Image.new("L", (90, 120))
        right = still.copy()
        ImageDraw.Draw(right).rectangle((67, 10, 89, 110), fill=240)
        self.assertFalse(review_preview._recenter(n, [still] * 5))
        self.assertFalse(review_preview._recenter(n, [still, right, still, right.rotate(180), still]))
        adjusted, = review_preview._recenter(n, [still, right, still, right, still])
        self.assertGreater(adjusted.values[0], .5)
        self.assertEqual(adjusted.values[1:], (.5, 1, 1.08))

    @mock.patch.dict("os.environ", FRAMX_REVIEW_ALTERNATIVES="camera")
    def test_camera_pan_starts_farther_left_and_keeps_the_last_frame(self):
        # Pan across a stationary, irregular field of landmarks.
        texture = self.media_dir / "landmarks.png"
        img = Image.fromarray(np.random.default_rng(35).integers(0, 256, (60, 160), dtype=np.uint8))
        img.resize((960, 360)).save(texture)
        path = self.media_dir / "pan.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-loop", "1", "-framerate", "30", "-i", str(texture),
                        "-vf", "crop=640:360:2*n:0", "-frames:v", "150", "-pix_fmt", "yuv420p", str(path)], check=True)
        self.tl.update(overlays=[])
        self.tl["video"][0].update(source=str(path), zoom=[1.04, 1])
        original, moved = self.preview("Pan slowly to the right across the field.")
        frames = list(moved.pictures)
        self.assertEqual((frames[0], frames[-1], len(frames)), (0, self.n["frames"] - 1, 5))
        self.assertEqual(moved.option.values, (0, .5, 1.16, 1))
        self.assertIn(0, moved.evidence)
        self.assertLessEqual(max(moved.evidence), frames[2])
        self.assertLess(np.abs(np.asarray(original.pictures[frames[-1]], float)
                               - np.asarray(moved.pictures[frames[-1]])).mean(), 4)
        self.check_export(moved)
        self.assertEqual(len(self.preview("Pan left across the field.")), 1)
        # On a narrow export the same focus change would move the ending.
        self.tl.update(size="360x640")
        self.assertEqual(len(self.preview("向右看。")), 1)

    def test_camera_rejects_still_subject_motion_reversals_and_wrong_axis(self):
        scene = Image.fromarray(np.random.default_rng(1).integers(0, 256, (256, 144), dtype=np.uint8))
        up = [scene.crop((0, 4 * i, 144, 180 + 4 * i)) for i in reversed(range(17))]
        self.assertTrue(review_preview._moving(up, 1, -1, self.cancel))
        for pictures in (up[::-1], [up[0]] * 17, up[:9] + up[7::-1]):
            self.assertFalse(review_preview._moving(pictures, 1, -1, self.cancel))
        self.assertFalse(review_preview._moving(up, 0, 1, self.cancel))
        self.tl.update(overlays=[])
        with mock.patch.dict("os.environ", FRAMX_REVIEW_ALTERNATIVES="camera"):
            self.assertEqual(len(self.preview("Pan right with the moving square.")), 1)

    def test_a_lower_title_only_moves_sideways_to_consistent_negative_space(self):
        from PIL import ImageDraw

        path = self.root / "striped.png"
        def add_texture(x):
            img = Image.new("RGB", (640, 360), "#202020")
            pen = ImageDraw.Draw(img)
            for pos in range(x - 75, x + 75, 12):
                pen.rectangle((pos, 224, pos + 6, 338), fill="white")
            img.save(path)

        self.tl.update(video=[dict(image=str(path), duration=4)],
                       overlays=[dict(text="View", position=[.5, .8], start=1.2, end=3.4, size=.08)])
        add_texture(320)
        takes = self.preview("A small postcard")
        self.assertEqual(len(takes), 2)
        self.assertIn(takes[1].option.values, [(.32, .8), (.68, .8)])
        self.check_export(takes[1])
        self.assertFalse(review_intent.title_options(self.n, review_intent.read("Text at the bottom")))
        add_texture(102)
        self.assertEqual(len(self.preview("A small postcard")), 1)

    def test_zoom_does_not_reset_inside_an_excerpt(self):
        self.tl.update(overlays=[], size="360x360")
        shot = self.tl["video"][0]
        # A segment where the moving square stays completely inside both crops.
        shot.update({"in": 1.95, "out": 2.68, "speed": .4, "zoom": [1.1, 1.18]})
        self.tl["video"] = [dict(shot, zoom=[1.3, 1.3]), shot]
        takes = self.preview("An intimate portrait")
        self.assertEqual(len(takes), 2)
        self.assertEqual(takes[1].option.target, "v2")
        self.check_export(takes[1])

    @mock.patch.dict("os.environ", FRAMX_REVIEW_ALTERNATIVES="1")
    def test_wider_alternatives_match_the_fractional_rate_export(self):
        self.tl.update(overlays=[], size="360x640")
        self.tl["video"][0].update(zoom=[1.16, 1])
        for goal, move in (("Leave room around the action", "frame"), ("Show how tiny the square is", "fit")):
            with self.subTest(goal=goal):
                takes = self.preview(goal)
                self.assertEqual(takes[1].option.move, move)
                self.assertLessEqual(len(takes), 3)
                self.assertLessEqual(len(takes[0].pictures), 5)
                self.check_export(takes[1])

    @mock.patch.dict("os.environ", FRAMX_REVIEW_ALTERNATIVES="1")
    def test_a_shift_can_compete_with_widening_on_the_same_frames(self):
        self.tl.update(overlays=[], size="360x640")
        self.tl["video"][0].update(zoom=[1.16, 1])
        shift = review_intent.Option("frame", "v1", (.47, .5, 1.16, 1))
        with mock.patch.object(review_preview, "_recenter", return_value=[shift]) as recenter:
            original, wide, moved = self.preview("Follow the action.")
            recenter.assert_called_once()
            self.assertEqual(wide.option.values, (.5, .5, 1, 1))
            self.assertEqual(moved.option, shift)
            for take in (wide, moved):
                self.assertEqual(list(take.pictures), list(original.pictures))
                self.check_export(take)
            recenter.reset_mock()
            self.assertEqual(len(self.preview("Keep the subject centered.")), 2)
            recenter.assert_not_called()

    @mock.patch.dict("os.environ", FRAMX_REVIEW_ALTERNATIVES="1")
    def test_earlier_cut_shows_the_reveal_and_keeps_both_source_ranges(self):
        shot = dict(self.tl["video"][0], zoom=[1.08, 1])
        self.tl.update(overlays=[], video=[dict(shot, out=2.07), dict(shot, **{"in": 2.07})])
        original, alternate = self.preview("Finish with the white square.")
        self.assertEqual(alternate.option.move, "pace")
        old_cut = self.n["video"][1]["start"]
        new_cut = round(alternate.option.values[0] * timeline.rate(self.n))
        self.assertLess(new_cut, old_cut)
        self.assertTrue(any(new_cut <= f < old_cut for f in alternate.evidence))
        self.assertEqual(list(original.pictures), list(alternate.pictures))
        frames = list(original.pictures)
        delta, _ = review_intent.apply(alternate.option, alternate.evidence[0], self_review.choices(self.n, frames),
                                       frames, self.tl, self.n)
        result = timeline.normalize({**self.tl, **delta})
        self.assertEqual(result["frames"], self.n["frames"])
        self.assertEqual(result["video"][1]["start"], new_cut)
        for a, b in zip(self.n["video"], result["video"], strict=True):
            self.assertEqual((a["in"], a["out"]), (b["in"], b["out"]))
        self.check_export(alternate)

    def test_an_edge_crossing_vetoes_a_push_before_the_agent_or_renderer(self):
        # The same source as the zoom test, this time crossing the output edges.
        self.tl.update(overlays=[], size="360x360")
        with mock.patch.object(review_preview, "render_samples", side_effect=AssertionError("unsafe zoom")):
            self.assertEqual(len(self.preview("A close shot of the white square")), 1)

    def test_both_bookends_are_visible_even_for_a_long_title(self):
        n = timeline.normalize(self.tl)
        n.update(frames=480, duration=20, fps="24")
        n["overlays"][0]["end"] = 20
        for option in review_intent.options(n, review_intent.read("A short film")):
            points = review_preview.sample_frames(n, option)
            self.assertTrue(any(option.values[0] <= f / 24 < option.values[1] for f in points))

    def test_cancel_zero_visible_change_and_out_of_range(self):
        n = timeline.normalize(self.tl)
        with self.assertRaises(ValueError):
            review_preview.render_samples(n, [n["frames"]], (160, 90), self.cancel)
        self.cancel.set()
        with self.assertRaises(media.CancelledError):
            review_preview.render_samples(n, [21], (160, 90), self.cancel)
        self.cancel.clear()
        def same(source, frames, size, cancel):
            return dict(zip(frames, review_frames._sample(self.out, frames, size, cancel)))
        with mock.patch.object(review_preview, "render_samples", same):
            self.assertEqual(len(self.preview("A short film")), 1)
