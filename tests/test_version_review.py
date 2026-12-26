"""One clock for all exported pictures. Suggestions never change the verdict."""
import json
import threading
from pathlib import Path
from unittest import TestCase, mock

from framx import headless, render, review, versions
from tests.helpers import IsolatedTestCase, make_video


class TestMoments(TestCase):
    def points(self, rows, plans, times=None):
        from framx.version_review import moments
        return moments(rows, plans, times)

    def setUp(self):
        self.n = {"fps": "30", "frames": 360, "overlays": [], "video": [
            {"kind": "clip", "start": 0, "frames": 120}, {"kind": "clip", "start": 120, "frames": 120},
            {"kind": "clip", "start": 240, "frames": 120}]}

    def test_timed_problems_first_then_plate_and_longest_line_in_request_order(self):
        crop = {"at": 9.5, "end": 10.5, "kind": "subject_cut", "track": {"kind": "video", "index": 2}}
        n = dict(self.n, overlays=[{"kind": "media"}, {"kind": "text", "start": 0, "end": 4, "style": "lower-third"}])
        req = {"subtitles": [{"start": 5.5, "end": 6.5, "text": "A much longer line"},
                             {"start": .3, "end": 1.2, "text": "Hi"}]}
        rows = [{"check": {"findings": [{"at": None}, crop]}}, {"check": {"findings": [crop]}}]
        points, findings = self.points(rows, [(req, n), ({}, self.n)])
        self.assertEqual([(p["reason"], p["frame"]) for p in points], [("finding", 300), ("name_plate", 60), ("subtitle", 180)])
        self.assertEqual([(f["row"], f["finding"]) for f in findings], [(0, 1), (1, 0)])
        self.assertEqual(points[0]["targets"], [crop["track"], crop["track"]])
        self.assertEqual(points[1]["targets"], [{"kind": "overlay", "index": 1}, {"kind": "video", "index": 0}])
        self.assertEqual(points[2]["targets"][0], {"kind": "subtitle", "index": 0})

    def test_report_list_keeps_even_the_fifth_time_and_untimed_items_stay_untimed(self):
        problems = [{"at": t} for t in [0, 2.1, 4.1, 7.8, 12, None]]
        points, findings = self.points([{"check": {"findings": problems}}], [({}, self.n)])
        self.assertEqual(len(points), 3)
        self.assertEqual(len(findings), 5)
        self.assertEqual([f["frame"] for f in findings], [0, 63, 123, 234, 359])
        self.assertEqual(problems[-1], {"at": None})

    def test_fallback_sampling_and_one_frame_clip(self):
        points, _ = self.points([{}], [({}, self.n)])
        self.assertEqual([p["frame"] for p in points], [54, 180, 313])
        self.assertEqual([p["targets"][0]["index"] for p in points], [0, 1, 2])
        n = dict(self.n, frames=1)
        points, _ = self.points([{}], [({}, n)])
        self.assertEqual([p["frame"] for p in points], [0])

    def test_brief_titles_get_distinct_columns_and_the_right_layer_under_a_persistent_label(self):
        n = dict(self.n, overlays=[
            {"kind": "text", "start": 0, "end": 12},
            {"kind": "text", "start": 2.5, "end": 3},
            {"kind": "text", "start": 8, "end": 8.6}])
        points, _ = self.points([{}, {}], [({}, n), ({}, n)])
        self.assertEqual([p["reason"] for p in points], ["title", "title", "sample"])
        self.assertEqual([p["frame"] for p in points[:2]], [82, 249])
        for i, p in enumerate(points[:2], 1):
            self.assertEqual(p["targets"], [{"kind": "overlay", "index": i}] * 2)

    def test_the_only_finding_belongs_to_a_revised_size(self):
        from framx.version_review import current_points
        mark = {"frame": 10, "at": .35, "targets": [None, None]}
        saved = [dict(mark, row=0, finding=0, reason="finding")]
        rows = [{"stale": True}, {"stale": False}]
        self.assertEqual(current_points(rows, saved), [dict(mark, reason="sample")])
        self.assertEqual(saved[0]["reason"], "finding")
        rows[1]["stale"] = True
        self.assertEqual(current_points(rows, saved), [])

    def test_requested_times_are_exact_even_if_they_repeat(self):
        times = [3.23, 0, 3.23, 11.999]
        points, reports = self.points([{"check": {"findings": [{"at": 8.2}]}}], [({}, self.n)], times)
        self.assertEqual([p["at"] for p in points], times)
        self.assertEqual([p["reason"] for p in points], ["requested"] * len(times))
        self.assertEqual(len(reports), 1)


class TestReviewSheet(IsolatedTestCase):
    def test_brief_title_at_fractional_rate_is_in_the_actual_sheet_and_public_receipt_is_private(self):
        source = make_video(self.media_dir / "Private footage.mp4", duration=2)
        master = self.root / "Source.mp4"
        headless.edit_video(master, video=source, fps="30000/1001", sidecars="none",
                            add_text={"text": "Secret label", "start": .54, "end": .66})
        with mock.patch("framx.media.grid", return_value=b"jpeg") as grid:
            result = versions.deliver_versions(master, self.root / "Set", ["360x640", "480x480"])
        self.assertEqual(result["status"], "decoded")
        points = result["review_points"]
        self.assertEqual(points[0]["reason"], "title")
        self.assertEqual(points[0]["targets"], [{"kind": "overlay", "index": 0}] * 2)
        self.assertTrue(.54 <= points[0]["at"] < .66)
        self.assertEqual(int(points[0]["at"] * 30000 / 1001), points[0]["frame"])
        self.assertEqual([t for _, t, _ in grid.call_args.args[0]], [p["at"] for p in points] * 2)
        manifest = Path(result["manifest"]).read_text()
        for secret in ("Private footage", "Secret label", str(self.root), "targets"):
            self.assertNotIn(secret, manifest)
        self.assertEqual(json.loads(manifest)["review_points"][0]["frame"], points[0]["frame"])
        self.assertIn("title", versions.summary(result, mcp=True))

    def test_moving_only_a_plate_preserves_implicit_sound_and_caption_settings(self):
        src = str(make_video(self.media_dir / "Speaker.mp4", duration=2))
        out = self.root / "Phone.mp4"
        request = {"video": [{"source": src, "in": 0, "out": 2, "mute": True}],
                   "size": "360x640", "fps": 30, "captions": False,
                   "audio": [{"source": src, "role": "voice"}],
                   "overlays": [{"text": "Alex", "style": "lower-third", "position": "bottom-left", "start": 0, "end": 1.5}]}
        render.render_timeline(request, out)
        original = review.record(out)
        body = {"clips": [{"i": 0}], "settings": {"size": "360x640", "captions": False, "caption_style": None, "length": None},
                "audio": [{"i": 0, "fade_out": 0}], "overlays": [{"i": 0, "text": "Alex", "position": "bottom-right"}]}
        review.save(str(out), body, threading.Lock())
        original["request"]["overlays"][0]["position"] = "bottom-right"
        self.assertEqual(original["request"], review.record(out)["request"])
