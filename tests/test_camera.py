"""A camera that moves inside a clip: the checked grammar, the window camera_at gives at each frame of the clip, renders
that show that window from the source's own pixels in every picture kind and in previews, the settings, profile
defaults and review moves that leave a camera clip's framing alone, what a dry run and check_video say about its
windows, its keys in an exported project, and the app's trims, splits and held frames that keep it."""
import json
import math
import os
import re
import subprocess
import tempfile
import threading
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

from framx import crop_checks, media, memory, render, review, self_review, sound, timeline, timeline_checks
from framx.export import export
from tests.helpers import IsolatedTestCase, make_music

SIGMA, STEP = 6.0, 80  # soft dots on a grid in the marker picture, in its pixels
MOVE = {"from": [0.3, 0.6, 1.2], "to": [0.65, 0.4, 2.0], "start": 0.4, "land": 1.6}


def markers(path: Path, size=(1280, 720), alpha=False) -> np.ndarray:
    """A picture of soft bright dots on a dark ground, centred off the pixel grid; returns the centres, in pixels of
    the picture from its top left corner (pixel i covers i to i + 1)."""
    w, h = size
    xs, ys = np.arange(STEP / 2 + 0.21, w, STEP), np.arange(STEP / 2 + 0.37, h, STEP)
    gx = np.exp(-((np.arange(w) + 0.5)[None, :] - xs[:, None]) ** 2 / (2 * SIGMA ** 2)).sum(axis=0)
    gy = np.exp(-((np.arange(h) + 0.5)[None, :] - ys[:, None]) ** 2 / (2 * SIGMA ** 2)).sum(axis=0)
    px = np.clip(30 + 200 * np.outer(gy, gx), 0, 255).round().astype(np.uint8)
    picture = np.dstack([px, px, px] + ([np.full_like(px, 255)] if alpha else []))
    Image.fromarray(picture).save(path)
    return np.array([(x, y) for y in ys for x in xs])


def off_by(frame: np.ndarray, dots: np.ndarray, window, picture, inside=None) -> tuple[float, int]:
    """How far, in output pixels, the dots in a decoded grey frame sit from where `window` (left, top, right, bottom,
    as shares of the picture) puts them, at most, and how many dots were measured, all of them `inside` a part of the
    frame, in pixels, when one is given."""
    (pw, ph), (H, W) = picture, frame.shape
    x0, y0, x1, y1 = inside or (0, 0, W, H)
    left, top, right, bottom = window
    sx, sy = W / ((right - left) * pw), H / ((bottom - top) * ph)  # output pixels per picture pixel
    r = max(3, math.ceil(3 * SIGMA * max(sx, sy)))
    worst, seen = 0.0, 0
    for x, y in dots:
        X, Y = (x - left * pw) * sx, (y - top * ph) * sy
        if not (x0 + r + 1 < X < x1 - r - 1 and y0 + r + 1 < Y < y1 - r - 1):
            continue
        i, j = int(Y), int(X)
        patch = frame[i - r:i + r + 1, j - r:j + r + 1].astype(float)
        patch -= patch.min()
        gy, gx = np.mgrid[i - r:i + r + 1, j - r:j + r + 1] + 0.5
        worst = max(worst, abs((patch * gx).sum() / patch.sum() - X), abs((patch * gy).sum() / patch.sum() - Y))
        seen += 1
    return worst, seen


class CameraMedia(IsolatedTestCase):
    """The marker picture, a video and a sequence of it, made once for each test class."""

    @classmethod
    def setUpClass(cls):
        cls._media = tempfile.TemporaryDirectory(prefix="framx-camera-")
        folder = Path(cls._media.name)
        cls.picture = str(folder / "markers.png")
        cls.dots = markers(Path(cls.picture))
        cls.video = str(folder / "markers.mp4")  # 2 s at 15 fps, the same dots in every frame
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-loop", "1", "-framerate", "15", "-i", cls.picture, "-t", "2",
                        "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p", cls.video], check=True)
        markers(folder / "rgba.png", alpha=True)
        for k in range(15):  # an opaque RGBA sequence, one second at 15 fps
            os.link(folder / "rgba.png", folder / f"f-{k:04d}.png")
        cls.sequence = {"pattern": str(folder / "f-%04d.png"), "count": 15, "fps": 15}

    @classmethod
    def tearDownClass(cls):
        cls._media.cleanup()

    def normalized(self, clip: dict, **tl) -> dict:
        return timeline.normalize({"size": "320x180", "fps": 15, **tl, "video": [clip]})["video"][0]

    def frames(self, tl: dict, bounds) -> np.ndarray:
        """Grey frames `bounds` of the timeline, from a lossless range preview."""
        path = self.root / f"camera-{bounds[0]}-{bounds[1]}.mov"
        render.render_timeline(tl, path, preview_frames=list(bounds))
        raw = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(path), "-an", "-f", "rawvideo", "-pix_fmt", "gray", "-"])
        w, h = (int(x) for x in tl["size"].split("x"))
        return np.frombuffer(raw, np.uint8).reshape(-1, h, w)

    def assert_shows(self, frames: np.ndarray, c: dict, ks, dots=None, picture=None):
        """The clip's frames `ks` (counted from its first frame) show the window camera_at gives, within 0.2 output px."""
        for k in ks:
            worst, seen = off_by(frames[c["start"] + k], self.dots if dots is None else dots, timeline.camera_at(c, k),
                                 picture or c["camera"]["picture"])
            self.assertGreaterEqual(seen, 4, f"frame {k}: too few dots in view")
            self.assertLess(worst, 0.2, f"frame {k} of a {c['kind']} clip")


class TestCamera(CameraMedia):
    def test_the_grammar_is_checked_and_errors_say_what_to_do(self):
        image = {"image": self.picture, "duration": 2}
        for name, clip, says in [
            ("not an object", {**image, "camera": [0.5, 0.5, 1]}, 'video clip 1: camera: give {"from": [x, y, zoom], "to"'),
            ("no to", {**image, "camera": {"from": [0.5, 0.5, 1]}}, "video clip 1: camera: give"),
            ("an unknown key", {**image, "camera": {**MOVE, "during": [0, 1]}},
             "camera takes from, to, start, land, ease, part, not during"),
            ("two numbers", {**image, "camera": {**MOVE, "from": [0.5, 0.5]}}, "camera from: give [x, y, zoom]"),
            ("a zoom past 4", {**image, "camera": {**MOVE, "to": [0.5, 0.5, 5]}}, "and a zoom from 1"),
            ("a centre off the picture", {**image, "camera": {**MOVE, "to": [1.5, 0.5, 1]}}, "camera to: give [x, y, zoom]"),
            ("an unknown ease", {**image, "camera": {**MOVE, "ease": "bounce"}}, 'camera ease: give "linear", "ease_in"'),
            ("a part that ends first", {**image, "camera": {**MOVE, "part": [0.6, 0.4]}}, "camera part: give where the piece starts and ends"),
            ("a land in source seconds", {**image, "camera": {**MOVE, "land": 3}},
             "camera land 3 s is after the clip ends at 2.00 s: start and land count seconds from the clip's first frame"),
            ("a start after the end", {**image, "camera": {**MOVE, "start": 2, "land": None}}, "camera start 2 s is not inside"),
            ("a land before the start", {**image, "camera": {**MOVE, "start": 1, "land": 0.5}}, "land 0.5 must come after start 1"),
            ("one frame", {**image, "camera": {**MOVE, "start": 1, "land": 1.05}}, "must last at least two frames (0.133 s"),
            ("a zoom", {**image, "zoom": [1, 1.2], "camera": MOVE}, 'leave out "zoom"'),
            ("a focus", {**image, "focus": [0.5, 0.5], "camera": MOVE}, 'leave out "focus"'),
            ("a fit", {**image, "fit": "pad", "camera": MOVE}, 'leave out "fit" or give "crop"'),
            ("a title card", {"title": ["Hello"], "duration": 2, "camera": MOVE}, "not a title card"),
            ("a colour", {"color": "#202020", "duration": 2, "camera": MOVE}, "not a colour"),
        ]:
            with self.subTest(name), self.assertRaises(ValueError) as e:
                self.normalized(clip)
            self.assertIn(says, str(e.exception))
        with self.assertRaises(ValueError) as e:
            timeline.normalize({"size": "320x180", "video": [image],
                                "overlays": [{"image": self.picture, "box": [0, 0, 0.5, 0.5], "camera": MOVE}]})
        self.assertIn("camera is for video clips", str(e.exception))
        self.assertEqual(self.normalized({**image, "fit": "crop", "camera": MOVE})["fit"], "crop")

    def test_the_window_holds_eases_and_stays_inside_the_picture(self):
        c = self.normalized({"image": self.picture, "duration": 2, "camera": MOVE})
        cam = c["camera"]
        self.assertEqual((c["frames"], cam["frames"], cam["ease"], cam["picture"]), (30, [6, 24], "ease_in_out", [1280, 720]))
        first, last = cam["windows"]
        for k in (0, 6):
            np.testing.assert_allclose(timeline.camera_at(c, k), first)
        for k in (23, 29):
            np.testing.assert_allclose(timeline.camera_at(c, k), last)
        for k in range(7, 23):  # each edge eased from the one window to the other
            e = timeline.eased((k - 6) / 17, "ease_in_out")
            np.testing.assert_allclose(timeline.camera_at(c, k), [(1 - e) * a + e * b for a, b in zip(first, last)])
        # zoom 1 is the crop that fills the frame; from [0.3, 0.6] it is moved back inside the picture
        np.testing.assert_allclose(first, [0, 1 / 6, 5 / 6, 1])
        np.testing.assert_allclose(last, [0.4, 0.15, 0.9, 0.65])
        for ease, curve in [("linear", lambda p: p), ("ease_in", lambda p: p ** 3), ("ease_out", lambda p: 1 - (1 - p) ** 3)]:
            with self.subTest(ease):
                c = self.normalized({"image": self.picture, "duration": 2, "camera": {**MOVE, "ease": ease}})
                share = (timeline.camera_at(c, 12)[2] - first[2]) / (last[2] - first[2])
                self.assertAlmostEqual(share, curve(6 / 17))
        # a tall frame takes a tall window: the frame's shape, clamped at the picture's left edge
        c = self.normalized({"image": self.picture, "duration": 2, "camera": {"from": [0.05, 0.5, 1], "to": [0.7, 0.45, 1.6]}},
                            size="180x320")
        left, top, right, bottom = timeline.camera_at(c, 0)
        self.assertEqual((left, top, bottom), (0.0, 0.0, 1.0))
        self.assertAlmostEqual((right - left) * 1280 / ((bottom - top) * 720), 180 / 320)
        self.assertEqual(c["camera"]["frames"], [0, 30])  # by default the move takes the whole clip
        self.assertEqual(c["camera"]["land"], 2.0)

    def test_the_clock_is_the_clips_after_its_speed_and_with_its_transition(self):
        fast = {"source": self.video, "in": 0, "out": 2, "speed": 2}
        with self.assertRaises(ValueError) as e:
            self.normalized({**fast, "camera": {**MOVE, "land": 1.5}})
        self.assertIn("after the clip ends at 1.00 s", str(e.exception))
        self.assertEqual(self.normalized({**fast, "camera": {**MOVE, "start": 0.2, "land": 1}})["camera"]["frames"], [3, 15])
        n = timeline.normalize({"size": "320x180", "fps": 10, "video": [
            {"image": self.picture, "duration": 2},
            {"image": self.picture, "duration": 2, "transition": {"type": "fade", "duration": 0.5},
             "camera": {**MOVE, "start": 0.5, "land": 1.5}}]})
        c = n["video"][1]
        # the clip's first frame is the first of the fade into it, as for zoom
        self.assertEqual((c["start"], c["frames"], c["camera"]["frames"]), (15, 20, [5, 15]))

    def test_the_render_shows_the_window_from_the_source_pixels_and_previews_match(self):
        tl = {"size": "320x180", "fps": 15, "video": [{"image": self.picture, "duration": 2, "camera": MOVE}]}
        c = timeline.normalize(tl)["video"][0]
        frames = self.frames(tl, (0, 30))
        self.assert_shows(frames, c, (0, 6, 10, 15, 20, 23, 29))  # the hold, the move and the landing
        np.testing.assert_array_equal(self.frames(tl, (12, 20)), frames[12:20])

    def test_every_picture_kind_moves_its_window(self):
        crop = "fps=5,crop=1120:720:80:0"  # fewer frames and a smaller picture from the clip's own filters
        tl = {"size": "320x180", "fps": 15, "video": [
            {"source": self.video, "in": 0, "out": 2, "speed": 2, "filters": crop,
             "camera": {"from": [0.3, 0.6, 1.2], "to": [0.65, 0.4, 2.0], "start": 0.2, "land": 0.8, "part": [0.2, 0.7]}},
            {"source": self.video, "at": 0.5, "duration": 1, "camera": {"from": [0.5, 0.5, 1], "to": [0.2, 0.3, 1.8], "ease": "ease_out"}},
            {"image": self.picture, "duration": 1, "camera": {"from": [0.8, 0.2, 1.5], "to": [0.4, 0.7, 1.1], "start": 0.3, "ease": "ease_in"}},
            {"sequence": self.sequence, "camera": {"from": [0.25, 0.25, 2], "to": [0.75, 0.75, 2], "ease": "linear"}}]}
        n = timeline.normalize(tl)
        self.assertEqual([c["kind"] for c in n["video"]], ["clip", "freeze", "image", "sequence"])
        self.assertEqual(n["video"][0]["camera"]["picture"], [1120, 720])
        frames = self.frames(tl, (0, 60))
        shifted = self.dots - [80, 0]
        for c in n["video"]:
            with self.subTest(c["kind"]):
                a, b = c["camera"]["frames"]
                self.assert_shows(frames, c, sorted({0, a, (a + b) // 2, b - 1, c["frames"] - 1}),
                                  shifted if c["kind"] == "clip" else None)
        # a preview that starts inside a camera clip moves the window as the whole render does
        np.testing.assert_array_equal(self.frames(tl, (33, 50)), frames[33:50])

    def test_the_colours_of_a_photo_stay_in_place(self):
        """A photo has one colour for four pixels, and is moved so. The odd sizes are those where colour and light could part."""
        x, y = np.meshgrid(np.arange(1501), np.arange(1127))
        waves = np.stack([np.sin(x / 18), np.sin(y / 18), np.cos((x - y) / 24)], -1)
        photo = Image.fromarray((128 + 90 * waves).astype(np.uint8))
        photo.save(self.root / "waves.jpg", quality=95)
        for i, (size, to) in enumerate((((640, 360), [0.6, 0.55, 1.3]), ((360, 640), [0.6, 0.5, 1.2]), ((640, 360), [0.5, 0.5, 3]))):
            with self.subTest(size=size, to=to):
                tl = {"size": f"{size[0]}x{size[1]}", "fps": 15, "video": [
                    {"image": str(self.root / "waves.jpg"), "duration": 1, "camera": {"from": [0.45, 0.45, 1.1], "to": to, "ease": "linear"}}]}
                render.render_timeline(tl, self.root / f"{i}.mov", preview_frames=[0, 15])
                raw = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(self.root / f"{i}.mov"), "-an",
                                               "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"])
                colours = np.frombuffer(raw, np.uint8).reshape(15, -1)[:, size[0] * size[1]:].reshape(15, 2, size[1] // 2, size[0] // 2)
                c = timeline.normalize(tl)["video"][0]
                for k in (0, 7, 14):
                    window = np.multiply(timeline.camera_at(c, k), [1501, 1127, 1501, 1127])
                    r, g, b = np.moveaxis(np.asarray(photo.resize((size[0] // 2, size[1] // 2), Image.Resampling.BICUBIC, box=tuple(window)), float), -1, 0)
                    light = 0.2126 * r + 0.7152 * g + 0.0722 * b
                    wanted = 128 + 224 / 255 * np.stack([(b - light) / 1.8556, (r - light) / 1.5748])
                    self.assertLess(np.abs(colours[k] - wanted).mean(), 1.3)

    def test_a_tall_frame_shows_its_clamped_window(self):
        tl = {"size": "180x320", "fps": 15, "video": [
            {"image": self.picture, "duration": 1, "camera": {"from": [0.05, 0.5, 1], "to": [0.7, 0.45, 1.6], "ease": "linear"}}]}
        c = timeline.normalize(tl)["video"][0]
        self.assert_shows(self.frames(tl, (0, 15)), c, (0, 7, 14))

    def test_timeline_framing_and_the_profile_leave_a_camera_clip_alone(self):
        camera = {"source": self.video, "in": 0, "out": 1, "camera": MOVE | {"land": None}}
        plain = {"source": self.video, "in": 1, "out": 2}
        n = timeline.normalize({"size": "180x320", "fit": "blur", "focus": [0.2, 0.2], "video": [camera, plain]})
        self.assertEqual([(c["fit"], c["focus"]) for c in n["video"]], [("crop", [0.5, 0.5]), ("blur", [0.2, 0.2])])
        n = timeline.normalize({"size": "180x320", "video": [camera, plain]})  # a wide picture in a tall frame
        self.assertEqual([c["focus"] for c in n["video"]], [[0.5, 0.5], "follow"])
        memory.set_defaults("camera test", {"reframe": "follow"})
        tl, applied = render.with_defaults({"purpose": "camera test", "size": "180x320", "video": [camera, plain]}, memory.defaults("camera test"))
        self.assertEqual((tl["focus"], applied.get("reframe")), ("follow", "follow"))
        self.assertEqual([c["focus"] for c in timeline.normalize(tl)["video"]], [[0.5, 0.5], "follow"])
        tl, applied = render.with_defaults({"purpose": "camera test", "size": "180x320", "video": [camera]}, memory.defaults("camera test"))
        self.assertNotIn("reframe", applied)
        self.assertEqual(timeline_checks.taste(n)["reframe"], "follow")  # what the user's next video takes: the plain clip's
        self.assertIsNone(timeline_checks.taste(timeline.normalize({"size": "180x320", "video": [camera]}))["reframe"])

    def test_a_format_change_in_the_app_keeps_the_camera(self):
        clips = [{"source": self.video, "in": 0, "out": 1, "camera": MOVE | {"land": None}}, {"image": self.picture, "duration": 1}]
        rec = {"request": {"size": "320x180", "video": clips}, "timeline": timeline.normalize({"size": "320x180", "video": clips}),
               "settings": {"size": "320x180", "fit": "crop", "focus": [0.5, 0.5], "captions": False, "length": None}}
        body = {"clips": [{"i": 0}, {"i": 1}], "settings": {"size": "180x320", "fit": "blur", "focus": "follow", "captions": False}}
        tl = review._edited_timeline(rec, body, lambda path: None)
        self.assertEqual(tl["video"][0]["camera"], clips[0]["camera"])
        n = timeline.normalize(tl)
        self.assertEqual([c["fit"] for c in n["video"]], ["crop", "blur"])
        left, _, right, _ = n["video"][0]["camera"]["windows"][0]  # the window takes the new shape
        self.assertAlmostEqual(right - left, (180 / 320) / (1280 / 720) / 1.2)

    def test_review_moves_last_frames_and_seamless_cuts_respect_the_camera(self):
        held = {"from": [0.5, 0.5, 1.5], "to": [0.6, 0.5, 1.5]}
        tl = {"size": "320x180", "fps": 15, "video": [
            {"source": self.video, "in": 0, "out": 1, "mute": True, "camera": held},
            {"source": self.video, "in": 1, "out": 2, "mute": True, "camera": {"from": held["to"], "to": [0.4, 0.5, 1.5]}},
            {"title": ["The end"], "duration": 1, "background": "blur"}]}
        n = timeline.normalize(tl)
        self.assertEqual(timeline.seamless(n), {1})  # the second camera starts where the first lands
        moved = {**tl, "video": [tl["video"][0], {**tl["video"][1], "camera": {"from": [0.5, 0.5, 1.5], "to": [0.4, 0.5, 1.5]}}]}
        self.assertEqual(timeline.seamless(timeline.normalize(moved)), set())
        uncut = {**tl, "video": [{k: v for k, v in c.items() if k != "camera"} for c in tl["video"][:2]]}
        self.assertEqual(timeline.seamless(timeline.normalize(uncut)), {1})
        options = self_review.choices(n, range(n["frames"]))
        self.assertEqual(options["v1"]["moves"], ["swap"])  # no reframing or retiming of a camera clip
        self.assertNotIn("v2", options)
        self.assertIn("frame", self_review.choices(timeline.normalize(uncut), range(30))["v1"]["moves"])
        base = render._title_base(n["video"], 2, timeline.rate(n))  # a blurred card holds the window the clip lands on
        landing = list(timeline.camera_at(n["video"][1], n["video"][1]["frames"] - 1))
        self.assertEqual(base["camera"]["windows"], [landing, landing])
        self.assertEqual(timeline.camera_at(base, 0), tuple(landing))

    def test_a_timeline_without_a_camera_renders_as_before(self):
        n = timeline.normalize({"size": "320x180", "fps": 15, "video": [
            {"source": self.video, "in": 0, "out": 1, "filters": "fps=5", "zoom": [1, 1.2]}, {"image": self.picture, "duration": 1}]})
        self.assertFalse(any("camera" in c for c in n["video"]))
        _, graph = render.graph(n)
        self.assertNotIn("perspective", graph)


FACE_LEFT_OF_LANDING = [0.35, 0.3, 0.1, 0.15]  # inside MOVE's start window; across the left edge of its landing window
FACE_RIGHT_OF_START = [0.78, 0.3, 0.08, 0.15]  # across the right edge of MOVE's start window; inside its landing window


class TestCameraReports(CameraMedia):
    """What a dry run, check_video, an exported project and the app do with a camera clip. Apple Vision's rows are
    given, so the tests read the geometry, the moments looked at and the words."""

    def test_a_window_cuts_a_person_on_any_of_its_four_edges(self):
        box = (0.2, 0.2, 0.7, 0.7)  # the part of the source the window shows: left, top, right, bottom
        for name, row, side in [
            ("a face across the left edge", {"faces": [[0.15, 0.35, 0.1, 0.15]]}, "left"),
            ("a face across the right edge", {"faces": [[0.65, 0.35, 0.1, 0.15]]}, "right"),
            ("a person pushed to the right edge", {"faces": [[0.6, 0.3, 0.06, 0.1]], "people": [[0.55, 0.25, 0.2, 0.45, 0.9]]}, "right"),
            ("a close-up, the face whole in the middle", {"faces": [[0.42, 0.25, 0.08, 0.12]], "people": [[0.35, 0.2, 0.4, 0.5, 0.9]]}, None),
            ("a face trimmed at the top", {"faces": [[0.4, 0.15, 0.1, 0.15]]}, "top"),
            ("a face trimmed at the bottom", {"faces": [[0.4, 0.62, 0.1, 0.15]]}, "bottom"),
            ("a face inside", {"faces": [[0.4, 0.35, 0.1, 0.15]]}, None),
            ("a person outside the window", {"faces": [[0.8, 0.35, 0.1, 0.15]], "people": [[0.75, 0.2, 0.2, 0.6, 0.9]]}, None),
            ("a small face in a crowd", {"faces": [[0.19, 0.35, 0.03, 0.03]]}, None),
        ]:
            with self.subTest(name):
                self.assertEqual(crop_checks.window_side(row, box), side)

    def test_a_dry_run_says_where_each_camera_looks_and_what_to_mind(self):
        small = self.root / "small.png"
        Image.new("RGB", (160, 90), (90, 90, 90)).save(small)
        song = make_music(self.media_dir / "song.wav", duration=8.0, bpm=120)
        tl = {"size": "320x180", "fps": 15, "audio": [{"source": str(song)}], "video": [
            {"image": self.picture, "duration": 2, "camera": MOVE},
            {"image": str(small), "duration": 2, "camera": {"from": [0.5, 0.5, 1], "to": [0.5, 0.5, 1.5], "land": 1, "ease": "linear"}},
            {"image": self.picture, "duration": 1}]}
        with mock.patch("framx.follow.subjects", return_value=[{"faces": [FACE_LEFT_OF_LANDING], "people": []}]) as subjects:
            r = render.render_timeline(tl, self.root / "dry.mp4", dry_run=True)
        lines = [x for x in render.report(r).splitlines() if x.startswith("video clip")]
        self.assertEqual(lines, r["camera"])
        mine = lambda k: [x for x in lines if x.startswith(f"video clip {k}:")]
        self.assertEqual(mine(1)[:4], [
            "video clip 1: camera region [0, 0.167, 0.833, 0.833] to [0.4, 0.15, 0.5, 0.5], 0.40-1.60 s, ease_in_out, "
            "source pixels 0.3x to 0.5x",
            'video clip 1: camera: "from" [0.3, 0.6] would leave the picture, so its window is centred at [0.417, 0.583]',
            "video clip 1: camera: the window it lands on cuts a person at the left edge (1.53, 1.93 s): move \"to\" toward "
            "the left or zoom out",
            "video clip 1: camera: a fast move, the picture moves 62% of the frame's width a second (174% at its peak); "
            "2-4% reads as calm: give it more time or less distance"])
        self.assertEqual(mine(2)[:2], [
            "video clip 2: camera region [0, 0, 1, 1] to [0.167, 0.167, 0.667, 0.667], 2.00-3.00 s, linear, "
            "source pixels 2.0x to 3.0x",
            "video clip 2: camera: both windows enlarge the source 2.0x and 3.0x and may look soft (above 1.5x): zoom out "
            "or use a larger source"])
        self.assertEqual(mine(3), [])
        # the landing against the music: its nearest beat and bar, in the output's time
        m = sound.music(str(song))
        for k, landing in ((1, 1.6), (2, 3.0)):
            line = mine(k)[-1]
            said = re.fullmatch(rf"video clip {k}: camera lands at {landing:.2f} s: (on|[\d.]+ s (?:before|after)) a beat of "
                                r"song\.wav \(([\d.]+) s\), (on|[\d.]+ s (?:before|after)) a bar \(([\d.]+) s\)", line)
            self.assertIsNotNone(said, line)
            beat = min(m["beats"], key=lambda t: abs(t - landing))
            bar = min(m["bars"], key=lambda t: abs(t - landing))
            self.assertEqual((said[2], said[4]), (f"{beat:.2f}", f"{bar:.2f}"))
            self.assertEqual(said[1], "on" if abs(beat - landing) < 0.5 / 15 else
                             f"{abs(landing - beat):.2f} s {'after' if landing > beat else 'before'}")
        # a look at each still where the camera starts, its move starts (the same frame in clip 2), it lands and ends
        self.assertEqual([(Path(c.args[0]).name, c.args[1]) for c in subjects.call_args_list],
                         [("markers.png", 0.0)] * 4 + [("small.png", 0.0)] * 3)
        # a timeline without a camera says nothing more and looks at nothing
        with mock.patch("framx.follow.subjects") as subjects:
            r = render.render_timeline({**tl, "video": [tl["video"][2]]}, self.root / "plain.mp4", dry_run=True)
        subjects.assert_not_called()
        self.assertEqual(r["camera"], [])
        self.assertNotIn("camera", render.report(r))

    def test_check_video_looks_at_four_moments_on_all_four_edges(self):
        out = self.root / "camera.mp4"
        tl = {"size": "320x180", "fps": 15, "video": [
            {"source": self.video, "in": 0, "out": 2, "mute": True, "camera": MOVE},
            {"sequence": self.sequence, "camera": {"from": [0.5, 0.5, 1.2], "to": [0.5, 0.5, 1.2]}}]}
        row = {"faces": [FACE_LEFT_OF_LANDING, FACE_RIGHT_OF_START], "people": []}
        with mock.patch("framx.follow.subjects", return_value=[row]):
            render.render_timeline(tl, out)
        rec = json.loads(render.record_path(out).read_text())
        with mock.patch("framx.follow.subjects", return_value=[row]) as subjects:
            found = crop_checks.framing(out, rec)
        looks = [(Path(c.args[0]).name, round(c.args[1], 3)) for c in subjects.call_args_list]
        # the video where the camera starts, where its move starts and lands, and its last frame; the sequence, whose
        # camera holds one window, at its first and last frame, as the render shows them
        self.assertEqual(looks[:4], [("markers.mp4", 0.0), ("markers.mp4", 0.4), ("markers.mp4", 1.533), ("markers.mp4", 1.933)])
        self.assertEqual(looks[4:], [("f-0000.png", 0.0), ("f-0014.png", 0.0)])
        self.assertEqual([(f["kind"], f["track"], f["title"], round(f["at"], 3), round(f["end"], 3)) for f in found], [
            ("subject_cut", {"kind": "video", "index": 0}, "Subject is cut off on the right", 0.0, 0.467),
            ("subject_cut", {"kind": "video", "index": 0}, "Subject is cut off on the left", 1.533, 2.0)])
        self.assertEqual(found[0]["detail"], "video clip 1: the subject is cut by the frame's right edge where the camera "
                         "starts (0.00 s) and where its move starts (0.40 s): move the camera's \"from\" point toward the "
                         "right (x = 0 is the left), or give it a smaller zoom")
        self.assertIn("where it lands (1.53 s) and at the clip's end (1.93 s): move the camera's \"to\" point toward the left",
                      found[1]["detail"])
        self.assertTrue(all(re.search(r"cut by the frame's", f["detail"]) for f in found))  # as lessons reads subject_cut

    def test_an_exported_project_keeps_the_camera(self):
        out = self.root / "camera.mp4"
        tl = {"size": "320x180", "fps": 15, "video": [
            {"source": self.video, "in": 0, "out": 2, "camera": MOVE},
            {"image": self.picture, "duration": 1, "transition": {"type": "fade", "duration": 0.4},
             "camera": {"from": [0.7, 0.5, 1.5], "to": [0.7, 0.5, 1.5]}}]}
        with mock.patch("framx.follow.subjects", return_value=[{}]):
            render.render_timeline(tl, out)
        r = export(out)
        root = ET.parse(r["fcpxml"]).getroot()  # tests/test_placement.py compares the places with the movie's frames
        moving, held = root.find(".//spine/asset-clip"), root.find(".//spine/clip")
        for el in (moving, held):  # in the order the DTD asks for
            self.assertEqual([c.tag for c in el][:2], ["adjust-conform", "adjust-transform"])
        for name in ("position", "scale"):  # keys from the first of the move's frames to the last, 6 to 23, in the clip's time
            keys = moving.findall(f"adjust-transform/param[@name='{name}']/keyframeAnimation/keyframe")
            times = [seconds(k.get("time")) * 15 for k in keys]
            self.assertEqual((times[0], times[-1], times), (6, 23, sorted(times)))
            self.assertEqual({k.get("curve") for k in keys}, {"linear"})
            self.assertEqual(keys[0].get("value"), moving.find("adjust-transform").get(name))
        self.assertEqual(dict(held.find("adjust-transform").attrib), {"position": "-44.4444 0.0000", "scale": "1.500000 1.500000"})
        self.assertIsNone(held.find("adjust-transform/param"))

        v1 = json.loads(Path(r["otio"]).read_text())["tracks"]["children"][0]["children"]
        cams = [x["metadata"]["framx"]["camera"] for x in v1 if x["OTIO_SCHEMA"] == "Clip.1"]
        self.assertEqual({k: cams[0][k] for k in ("from", "to", "start", "land", "ease", "picture")},
                         {**MOVE, "ease": "ease_in_out", "picture": [1280, 720]})
        np.testing.assert_allclose(cams[0]["windows"], [[0, 1 / 6, 5 / 6, 5 / 6], [0.4, 0.15, 0.5, 0.5]])
        self.assertEqual(cams[1]["from"], [0.7, 0.5, 1.5])
        notes = "\n".join(r["notes"])
        self.assertIn("The picture moves in clips 1 and 2. Both .fcpxml files have that as keys for its position and scale, the .otio does not.", notes)
        self.assertNotIn("Push-ins", notes)

    def test_the_app_shows_keeps_trims_splits_and_holds_the_camera(self):
        crop = "crop=1120:720:80:0"  # the window moves in the picture the clip's own filters make
        tl = {"size": "320x180", "fps": 15, "video": [
            {"source": self.video, "in": 0, "out": 2, "mute": True, "filters": crop, "camera": MOVE},
            {"image": self.picture, "duration": 1}]}
        out = self.root / "camera.mp4"
        with mock.patch("framx.follow.subjects", return_value=[{}]):
            render.render_timeline(tl, out)
        st = review.state(str(out))
        n = timeline.normalize(tl)
        c = n["video"][0]
        self.assertEqual({k: v for k, v in st["clips"][0]["camera"].items() if k != "windows"}, {**MOVE, "ease": "ease_in_out"})
        np.testing.assert_allclose(st["clips"][0]["camera"]["windows"],
                                   [[x0, y0, x1 - x0, y1 - y0] for x0, y0, x1, y1 in c["camera"]["windows"]], atol=1e-4)
        self.assertNotIn("camera", st["clips"][1])
        rec = review.record(out)
        edited = lambda *clips: review._edited_timeline(rec, {"settings": st["settings"], "clips": list(clips)}, lambda p: None)
        self.assertEqual(edited({"i": 0}, {"i": 1})["video"][0]["camera"], MOVE)  # left alone, kept as the agent gave it
        # a trim keeps the move and its timing inside the new length
        self.assertEqual(edited({"i": 0, "in": 0, "out": 1.2}, {"i": 1})["video"][0]["camera"], {**MOVE, "land": 1.2})
        self.assertEqual(edited({"i": 0, "in": 1.7, "out": 2}, {"i": 1})["video"][0]["camera"], {**MOVE, "start": 0.167, "land": 0.3})
        added = edited({"i": 0}, {"image": self.picture, "duration": 1, "camera": MOVE})["video"][1]  # as in a photo that is new
        self.assertEqual(added["camera"], {**MOVE, "land": 1})
        # split at 1 s with 0.5 s of the frame there held between the parts: each part shows the windows the clip showed
        # at its frames, and the hold the window at 1 s, in the same cropped picture
        tl2 = edited({"i": 0, "in": 0, "out": 1}, {"source": self.video, "at": 1, "duration": 0.5}, {"i": 0, "in": 1, "out": 2}, {"i": 1})
        first, hold, second = tl2["video"][:3]
        self.assertEqual((first["camera"]["part"][0], second["camera"]["part"][1]), (0, 1))
        self.assertEqual((hold["filters"], hold["camera"]["from"]), (crop, hold["camera"]["to"]))
        parts = timeline.normalize(tl2)["video"]
        for part, offset in ((parts[0], 0), (parts[2], 15)):
            for k in range(part["frames"]):
                np.testing.assert_allclose(timeline.camera_at(part, k), timeline.camera_at(c, k + offset), atol=1e-5)
        np.testing.assert_allclose(timeline.camera_at(parts[1], 0), timeline.camera_at(c, 15), atol=1e-5)
        self.assertEqual(parts[1]["camera"]["picture"], [1120, 720])
        # a part before the move holds its start window, and the part after takes all of it
        parts = timeline.normalize({**tl, "video": edited({"i": 0, "in": 0, "out": 0.4}, {"i": 0, "in": 0.4, "out": 2})["video"]})["video"]
        self.assertEqual(parts[0]["camera"]["windows"][0], parts[0]["camera"]["windows"][1])
        self.assertEqual((parts[1]["camera"].get("part"), parts[1]["camera"]["frames"]), (None, [0, 18]))
        for part, offset in ((parts[0], 0), (parts[1], 6)):
            for k in range(part["frames"]):
                np.testing.assert_allclose(timeline.camera_at(part, k), timeline.camera_at(c, k + offset), atol=1e-5)
        # a split elsewhere keeps the pace of the move, and so does a cut through one of its parts
        parts = timeline.normalize({**tl, "video": edited({"i": 0, "in": 0, "out": 0.8}, {"i": 0, "in": 0.8, "out": 2})["video"]})["video"]
        again = {"source": self.video, "in": 1, "out": 1.4, "filters": crop, "camera": timeline.camera_piece(parts[1], 0.2, 0.4, 1, 15, (320, 180))}
        for part, offset in ((parts[0], 0), (parts[1], 12), (self.normalized(again), 15)):
            for k in range(part["frames"]):
                np.testing.assert_allclose(timeline.camera_at(part, k), timeline.camera_at(c, k + offset), atol=1e-5)
        # a save renders the edit and keeps the camera in the request the next save starts from
        with mock.patch("framx.follow.subjects", return_value=[{}]):
            review.save(str(out), {"settings": st["settings"], "clips": [{"i": 0, "in": 0, "out": 1.5}, {"i": 1}]}, threading.Lock())
        saved = review.record(out)
        self.assertEqual(saved["request"]["video"][0]["camera"], {**MOVE, "land": 1.5})
        self.assertEqual(review.state(str(out))["clips"][0]["camera"]["land"], 1.5)

    def test_state_exposes_framing_and_non_defaults_and_edits_camera_round_trip(self):
        tl = {"size": "320x180", "fps": 15, "fit": "crop", "video": [
            {"source": self.video, "in": 0, "out": 2, "mute": True, "camera": MOVE, "look": {"contrast": 1.1}},
            {"source": self.video, "in": 0, "out": 1.5, "zoom": [1.0, 1.2], "fit": "pad", "focus": [0.3, 0.4], "gain": 3.0},
        ]}
        out = self.root / "camera_ui.mp4"
        with mock.patch("framx.follow.subjects", return_value=[{}]):
            render.render_timeline(tl, out)
        st = review.state(str(out))
        self.assertEqual(st["fps"], 15.0)
        self.assertEqual(st["frames"], timeline.normalize(tl)["frames"])
        c0, c1 = st["clips"]
        self.assertEqual(c0["start_frame"], 0)
        self.assertEqual(c0["frames"], 30)
        self.assertEqual(c0["picture"], [1280, 720])
        self.assertEqual(c0["look"], {"contrast": 1.1})
        self.assertNotIn("own_fit", c0)
        self.assertNotIn("own_focus", c0)
        self.assertEqual(c1["picture"], [1280, 720])
        self.assertEqual(c1["zoom"], [1.0, 1.2])
        self.assertEqual(c1["own_fit"], "pad")
        self.assertEqual(c1["own_focus"], [0.3, 0.4])
        self.assertEqual(c1["gain"], 3.0)
        # Adding camera on clip 1 removes conflicting zoom/focus/fit; editing camera on clip 0 keeps explicit values;
        # changing global fit to "pad" leaves camera clips unaffected.
        new_cam0 = {"from": [0.5, 0.5, 1.0], "to": [0.5, 0.5, 1.25], "ease": "linear", "start": 0.2, "land": 1.4}
        new_cam1 = {"from": [0.5, 0.5, 1.0], "to": [0.5, 0.5, 1.15], "ease": "ease_in_out"}
        with mock.patch("framx.follow.subjects", return_value=[{}]):
            saved = review.save(str(out), {
                "version": st["version"],
                "settings": {**st["settings"], "fit": "pad"},
                "clips": [{"i": 0, "camera": new_cam0}, {"i": 1, "camera": new_cam1}],
            }, threading.Lock())
        st2 = saved["state"]
        self.assertEqual(st2["clips"][0]["camera"]["ease"], "linear")
        self.assertEqual(st2["clips"][0]["camera"]["to"], [0.5, 0.5, 1.25])
        self.assertEqual(st2["clips"][1]["camera"]["to"], [0.5, 0.5, 1.15])
        self.assertEqual([c["camera"]["land"] for c in st2["clips"]], [1.4, None])  # the second lands as its shot ends, however long that gets
        self.assertNotIn("zoom", st2["clips"][1])
        self.assertNotIn("own_fit", st2["clips"][1])
        self.assertNotIn("own_focus", st2["clips"][1])
        # Removing camera with camera: null clears it cleanly.
        with mock.patch("framx.follow.subjects", return_value=[{}]):
            saved2 = review.save(str(out), {
                "version": st2["version"],
                "settings": st2["settings"],
                "clips": [{"i": 0, "camera": None}, {"i": 1}],
            }, threading.Lock())
        self.assertNotIn("camera", saved2["state"]["clips"][0])
        self.assertIn("camera", saved2["state"]["clips"][1])


def seconds(t: str) -> Fraction:
    return Fraction(t[:-1])
