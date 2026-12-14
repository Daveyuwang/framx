import io
import threading
from unittest import mock

from PIL import Image

from framx import media, render, review_frames, review_intent, review_preview, self_review, timeline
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
        self.assertEqual(regions[1][-2:], render._shown("0:00:00.50", "0:00:03.33", timeline.rate(n)))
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
