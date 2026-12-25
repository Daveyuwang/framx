"""Tests for the check of what a crop cuts: the part of the source each crop shows, the edge that cuts someone, and the fix
the finding names."""
import json
import subprocess
from unittest import mock

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from framx import crop_checks, follow, lessons, media, render, timeline
from framx.crop_checks import cut_findings, half_window
from tests.helpers import IsolatedTestCase, make_video


class TestCropChecks(IsolatedTestCase):
    def test_framing_hint_offers_follow_first_and_the_whole_picture_last(self):
        hits = [(1.0, "left"), (1.5, "left"), (2.0, "left"), (2.5, None)]
        fixed, = cut_findings(2, hits, 3.0, follows=False)
        detail = fixed["detail"]
        self.assertTrue(detail.startswith("video clip 2: the subject is cut by the frame's left edge at 1.0-2.5 s"))
        self.assertLess(detail.index('"focus": "follow"'), detail.index("split it where the subject moves"))
        self.assertLess(detail.index("split it"), detail.index('the whole picture on the clip\'s "background" ("fit": "pad")'))
        self.assertEqual(lessons.kind(detail), "subject_cut")
        following, = cut_findings(2, hits, 3.0, follows=True)
        self.assertNotIn('"focus": "follow"', following["detail"])
        self.assertLess(following["detail"].index("split it where the subject moves"), following["detail"].index('"fit": "pad"'))
        self.assertEqual(cut_findings(1, [(1.0, "right"), (1.5, None)], 2.0, follows=False), [])  # half a second is brief
        # each crop of a split is a picture of its own: the fix names its point, and the seam between side-by-side crops
        bottom, = cut_findings(3, hits, 3.0, follows=False, half="bottom")
        self.assertIn("video clip 3: the subject in the bottom half is cut by the frame's left edge at 1.0-2.5 s: move the "
                      "second focus point toward the left", bottom["detail"])
        seam, = cut_findings(3, [(t, "right" if s else None) for t, s in hits], 3.0, follows=False, half="left")
        self.assertEqual((seam["title"], seam["facts"]), ("Subject is cut off on the right of the left half", {"side": "right", "half": "left"}))
        self.assertIn("in the left half is cut by the frame's seam at 1.0-2.5 s: move the first focus point toward the right",
                      seam["detail"])
        self.assertEqual([lessons.kind(x["detail"]) for x in (bottom, seam)], ["subject_cut", "subject_cut"])

    def test_each_crop_of_a_split_is_checked_where_it_trims_the_source(self):
        shown = lambda c, point, size: tuple(round(v, 3) for v in half_window(c, point, size, (1920, 1080)))
        # a square frame's 2:1 crop of 16:9 footage keeps the whole width and trims rows: checked at the top and bottom
        self.assertEqual(shown({"zoom": None}, [0.5, 0.5], (1080, 540)), (0.0, 0.056, 1.0, 0.944))
        # zoomed, as a panel split is: a window around the point, trimming both ways
        left, top, right, bottom = shown({"zoom": [2.5, 2.5]}, [0.11, 0.42], (1080, 960))
        self.assertEqual(left, 0.0)  # kept inside the picture
        self.assertLess(right - left, 0.9)
        self.assertLess(bottom - top, 0.9)
        # a push in starts on the whole crop and tightens toward the point frame by frame, as render's zoompan does
        push = {"zoom": [1.0, 1.6], "frames": 60}
        first, last, tightest = (tuple(round(v, 3) for v in half_window(push, [0.25, 0.4], (360, 320), (1280, 720), k))
                                 for k in (0, 59, None))
        self.assertEqual((first[1], first[3]), (0.0, 1.0))  # every row at the start
        self.assertEqual((last[1], last[3]), (0.15, 0.775))
        self.assertEqual(tightest, last)  # what decides whether the crop is checked at all
        # a crop's edge against the other crop is the seam, stacked or side by side
        seam, = cut_findings(2, [(1.0, "bottom"), (1.5, "bottom"), (2.0, None)], 3.0, follows=False, half="top")
        self.assertIn("in the top half is cut by the frame's seam at 1.0-2.0 s: move the first focus point toward the bottom",
                      seam["detail"])

    def test_vision_looks_at_one_crop_of_a_split_on_its_own(self):
        from framx import follow
        src = make_video(self.media_dir / "wide.mp4", duration=1.5)
        whole = follow.subjects(src, 0.0, 1.0, every=0.5)
        top = follow.subjects(src, 0.0, 1.0, every=0.5, region=(0, 0, 1, 0.5))
        self.assertEqual(len(top), len(whole))
        self.assertEqual(len(list((self.cache_dir / "follow").glob("*.json"))), 2)  # kept apart from the whole frame

    def test_framing_checks_the_rows_a_wider_crop_keeps_and_quick_cuts(self):
        # the rows of a 4:3 picture a 16:9 crop keeps, as graph crops and zooms it
        clip = lambda focus, zoom=None: {"focus": focus, "zoom": zoom, "frames": 30}
        rows = lambda c, k=0: tuple(round(v, 3) for v in render.crop_window(c, (1280, 720), (960, 720), k, 30.0)[1::2])
        self.assertEqual(rows(clip([0.5, 0.5])), (0.125, 0.875))
        self.assertEqual(rows(clip("follow")), (0.125, 0.875))  # following moves the window only from side to side
        self.assertEqual(rows(clip([0.5, 1.0])), (0.25, 1.0))
        self.assertEqual(rows(clip([0.5, 1.0], [1.4, 1.4])), (0.464, 1.0))
        self.assertEqual(rows(clip([0.5, 0.0], [1.0, 2.0]), 29), (0.0, 0.375))  # the zoom's last frame
        top, = cut_findings(3, [(4.0, "top"), (4.5, "top"), (5.0, None)], 6.0, follows=True)
        self.assertEqual((top["title"], top["facts"]), ("Subject is cut off at the top", {"side": "top", "half": None}))
        self.assertIn('"focus" [x, y] with y toward the top', top["detail"])
        self.assertNotIn('"follow"', top["detail"])  # following moves the window only from side to side
        self.assertEqual(lessons.kind(top["detail"]), "subject_cut")
        # a one-second clip looked at four times: two looks in a row are half the clip
        quick = [(10.0, "left"), (10.25, "left"), (10.5, None), (10.75, None)]
        self.assertEqual(len(cut_findings(1, quick, 11.0, follows=False, least=0.5)), 1)
        self.assertEqual(cut_findings(1, quick[1:], 11.0, follows=False, least=0.5), [])  # one look is not enough

    def test_a_zoomed_tall_crop_is_checked_at_the_top_within_its_columns(self):
        # a 9:16 crop of a 4:3 talk keeps every row: only its sides can cut the speaker
        clip = lambda focus, zoom=None: {"focus": focus, "zoom": zoom, "frames": 60}
        view = lambda c, k=0: tuple(round(v, 3) for v in render.crop_window(c, (1080, 1920), (960, 720), k, 30.0))
        self.assertEqual(view(clip([0.5, 0.5])), (0.289, 0.0, 0.711, 1.0))
        # a zoom trims rows and columns toward the focus, as render's zoompan does
        self.assertEqual(view(clip([0.5, 0.3], [1.5, 1.5])), (0.359, 0.1, 0.641, 0.767))
        self.assertEqual(view(clip([0.5, 0.5], [1.0, 2.0])), (0.289, 0.0, 0.711, 1.0))  # a push in starts whole
        self.assertEqual(view(clip([0.5, 0.5], [1.0, 2.0]), 59), (0.395, 0.25, 0.605, 0.75))
        # the speaker's face in the source, whole there, as Apple Vision boxes it: from about the brows down
        face = [0.42, 0.12, 0.16, 0.24]
        side = lambda focus, zoom, k=0: crop_checks.rows_side([face], render.crop_window(clip(focus, zoom), (1080, 1920),
                                                                                     (960, 720), k, 30.0))
        self.assertIsNone(side([0.5, 0.5], None))
        self.assertEqual(side([0.5, 0.7], [1.5, 1.5]), "top")  # the zoom toward a low point cuts off half the face
        self.assertIsNone(side([0.5, 0.5], [1.5, 1.5]))  # a close-up that trims the brows, under a fifth of the face
        self.assertIsNone(side([0.5, 0.2], [1.5, 1.5]))  # the same zoom toward a high point keeps the face
        self.assertEqual(side([0.5, 0.5], [1.0, 2.0], 59), "top")  # the push in's last frame
        # a face beside the crop is not in the frame, whatever the rows
        low = render.crop_window(clip([0.5, 0.7], [1.5, 1.5]), (1080, 1920), (960, 720), 0, 30.0)
        self.assertIsNone(crop_checks.rows_side([[0.05, 0.0, 0.15, 0.24]], low))
        # a cut caused by the zoom may also be fixed by zooming less
        zoomed, = cut_findings(2, [(1.0, "top"), (1.5, "top"), (2.0, None)], 3.0, follows=False, zooms=True)
        self.assertIn('"focus" [x, y] with y toward the top (y = 0 is the top) or a smaller "zoom", or split', zoomed["detail"])
        self.assertEqual(lessons.kind(zoomed["detail"]), "subject_cut")

    def test_a_crop_in_a_clips_own_filters_is_what_framx_frames_and_checks(self):
        # a 4:3 talk the agent cropped to 9:16 itself, panning, in the clip's "filters", with no focus
        from framx import timeline
        src = make_video(self.media_dir / "talk.mp4", duration=2.0, size="960x720")
        tall = lambda **c: {"size": "360x640", "fps": 30, "captions": False,
                            "video": [{"source": str(src), "in": 0.0, "out": 1.5, **c}]}
        self.assertEqual(timeline.normalize(tall())["video"][0]["focus"], "follow")  # the whole 4:3 picture is followed
        out = self.root / "cropped.mp4"
        res = render.render_timeline(tall(filters="crop=w=405:h=720:x='100+40*t':y=0"), out)
        self.assertEqual(res["widened"], [])  # nothing is left to follow, so no view widens on black
        rec = json.loads(render.record_path(out).read_text())
        c = rec["timeline"]["video"][0]
        self.assertEqual(c["focus"], [0.5, 0.5])
        # the agent's crop is a crop too: Vision looks at the sides of the rendered clip
        self.assertEqual(crop_checks.framing(out, rec), [])  # no faces in this picture
        self.assertEqual(len(list((self.cache_dir / "follow").glob("*.json"))), 1)
        # asked to follow, it follows in the picture the filters make, which already has the frame's shape
        self.assertEqual(render.follow_plan({**c, "focus": "follow"}, (360, 640))[1], 1.0)
        cut, = cut_findings(1, [(1.0, "left"), (1.5, "left"), (2.0, None)], 3.0, follows=False, cropped=True)
        self.assertIn('that clip\'s own "filters" crop its picture: move their crop toward the left, or take the crop out '
                      'of "filters" and give the clip "focus": "follow"', cut["detail"])
        self.assertEqual(lessons.kind(cut["detail"]), "subject_cut")

    def test_a_person_in_an_app_on_a_recorded_screen_is_no_subject(self):
        seen = lambda left: mock.patch.object(follow, "subjects", return_value=[{"faces": [[left, 0.3, 0.2, 0.3]]}] * 4)
        for name, lines, cuts in (("an app's window", 24, 0), ("a room with a sign", 3, 1)):
            picture = Image.new("RGB", (1280, 720), (24, 24, 28))
            draw = ImageDraw.Draw(picture)
            for k in range(lines):
                draw.text((60 + 640 * (k % 2), 30 + 27 * k), f"Open recent project number {k}", (230, 230, 230),
                          ImageFont.load_default(18))
            page, movie = self.media_dir / f"{lines}.png", self.media_dir / f"{lines}.mp4"
            picture.save(page)
            subprocess.run([media.ffmpeg(), "-v", "error", "-loop", "1", "-i", str(page), "-t", "2", "-r", "30",
                            "-pix_fmt", "yuv420p", str(movie)], check=True)
            edit = lambda clip: timeline.normalize({"size": "1280x720", "fps": 30, "video": [clip]})
            moved = edit({"image": str(page), "duration": 2, "camera": {"from": [0.3, 0.4, 2], "to": [0.3, 0.4, 2]}})
            cropped = edit({"source": str(movie), "in": 0, "out": 2, "mute": True, "filters": "crop=640:360:0:100"})
            with self.subTest(name, by="camera"), seen(0.45):  # across the right edge of the camera's window
                self.assertEqual(len(crop_checks.camera_problems(moved)), cuts)
            with self.subTest(name, by="filters"), seen(0.8):  # at the right edge of the rendered picture
                self.assertEqual(len(crop_checks.framing(movie, {"timeline": cropped})), cuts)

    def test_a_filtered_crop_that_cuts_both_sides_needs_widening(self):
        issue, = cut_findings(1, [(0, "left"), (0.5, "right")], 1, False, cropped=True, fit="pad")
        self.assertIn("left and right edges", issue["detail"])
        self.assertIn("widen the crop", issue["detail"])
        self.assertEqual((issue["at"], issue["end"]), (0, 1))

    def test_filtered_pad_and_blur_check_the_foreground_edges(self):
        from unittest.mock import patch

        src = make_video(self.media_dir / "src.mp4", duration=1)
        for fit, filters, captions in (("pad", "crop=240:180", False), ("pad", "crop=240:180", True),
                                       ("blur", "crop=240:180", True), ("pad", "", False),
                                       ("pad", "scale=240:180", False)):
            with self.subTest(fit=fit, filters=filters, captions=captions):
                clip = {"source": str(src), "fit": fit}
                if filters:
                    clip["filters"] = filters
                video = self.root / f"{fit}-{filters[:4]}-{captions}.mp4"
                render.render_timeline({"size": "180x320", "video": [clip], "captions": False,
                                        "subtitles": [{"start": 0, "end": 1, "text": "Caption"}] if captions else []}, video)
                rec = json.loads(render.record_path(video).read_text())
                with patch("framx.follow.subjects", return_value=[{"faces": [[0, 0.3, 0.2, 0.3]]}] * 2 + [{}, {}]) as subjects:
                    findings = crop_checks.framing(video, rec)
                if not filters.startswith("crop"):
                    subjects.assert_not_called()
                    self.assertEqual(findings, [])
                    continue
                issue, = findings
                self.assertEqual((issue["at"], issue["end"]), (0, 0.5))
                self.assertIn('"filters"', issue["detail"])
                self.assertIn('"fit": "crop" with "focus": "follow"', issue["detail"])
                x, y, w, h = subjects.call_args.kwargs["region"]
                self.assertEqual((x, w), (0, 1))
                self.assertAlmostEqual(h * 320, 135, delta=1)
                if captions:
                    self.assertLess(y * 320, 85)
                if fit == "pad":
                    raw = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(video), "-frames:v", "1",
                                                   "-pix_fmt", "gray", "-f", "rawvideo", "-"])
                    frame = np.frombuffer(raw, np.uint8).reshape(320, 180)
                    rows = np.flatnonzero(frame[:, 4] > 15)
                    self.assertAlmostEqual(rows[0], y * 320, delta=2)
                    self.assertAlmostEqual(rows[-1] + 1, (y + h) * 320, delta=2)

    def test_a_face_cut_at_the_top_or_bottom_counts_on_filtered_crops(self):
        from unittest import mock

        src = make_video(self.media_dir / "tiny.mp4", duration=0.6)
        # cut_side detects top/bottom face cuts when check_vertical=True (e.g., custom crop filters)
        row_top_cut = {"faces": [[0.35, 0.0, 0.25, 0.22]], "people": []}
        row_bottom_cut = {"faces": [[0.35, 0.80, 0.25, 0.20]], "people": []}
        self.assertIsNone(crop_checks.cut_side(row_top_cut))
        self.assertEqual(crop_checks.cut_side(row_top_cut, check_vertical=True), "top")
        self.assertEqual(crop_checks.cut_side(row_bottom_cut, check_vertical=True), "bottom")

        # framing checks vertical face cuts on narrow crops with custom filters
        out = self.root / "narrow.mp4"
        render.render_timeline({
            "size": "360x640",
            "fps": 30,
            "captions": False,
            "video": [{"source": str(src), "filters": "crop=iw:ih:0:0"}],
        }, out)
        rec = json.loads(render.record_path(out).read_text())
        fake_rows = [row_top_cut] * 4
        with mock.patch("framx.follow.subjects", return_value=fake_rows):
            found = crop_checks.framing(out, rec)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["title"], "Subject is cut off at the top")
