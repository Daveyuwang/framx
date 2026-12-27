"""Slow motion that moves on in every frame. The recordings here slide a pattern at a steady speed, so its place tells which moment a
frame shows."""
import functools
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest import mock

import numpy as np
from PIL import Image, ImageFilter

from framx import export, headless, hide, media, render, review, smooth, storage, timeline
from tests.helpers import IsolatedTestCase, SessionTestCase
from tests.test_stabilize import corners, film

W, H, PACE = 320, 180, 120  # pixels, and pixels a second
HELPER = []


def setUpModule():
    """Compile Apple's part once for all tests."""
    folder = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(folder.cleanup)
    with mock.patch.dict(os.environ, FRAMX_CACHE=folder.name):
        try:
            HELPER.append(media.compile_swift("between.swift", "between", "smooth"))
        except RuntimeError:  # FFmpeg draws the pictures here
            pass


@functools.cache
def pattern():
    """Random soft tiles, several times as wide as the picture."""
    tiles = np.random.default_rng(4).integers(70, 180, (H // 12, 80))
    return np.asarray(Image.fromarray(np.kron(tiles, np.ones((12, 12))).astype(np.uint8)).filter(ImageFilter.GaussianBlur(2)))


def picture(t):
    """What the recording shows after t seconds."""
    return np.asarray(Image.fromarray(pattern()).transform((W, H), Image.AFFINE, (1, 0, PACE * t, 0, 1, 0), Image.BICUBIC))


def due_at(due):
    """FFmpeg's filter that shows the pictures of a recording at these moments, in 1/30 s."""
    return "settb=1/30,setpts='" + "+".join(f"eq(N,{k})*{at}" for k, at in enumerate(due)) + "'"


def moments(pixels):
    """The second of the recording that each frame shows."""
    known = pattern()[20:160].astype(float).mean(0)
    known, out = np.stack([row - row.mean() for row in np.lib.stride_tricks.sliding_window_view(known, W)]), []
    for frame in pixels[:, 20:160].astype(float).mean(1):
        apart = ((known - (frame - frame.mean())) ** 2).mean(1)
        k = int(np.clip(apart.argmin(), 1, len(apart) - 2))
        a, b, c = apart[k - 1:k + 2]
        out.append((k + .5 * (a - c) / (a - 2 * b + c)) / PACE)
    return np.array(out)


class SmoothCase(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(smooth, "compile_swift", side_effect=HELPER * 99 or RuntimeError("no compiler")))

    def without_apple(self):
        """From here on FFmpeg draws the pictures, into a cache of its own."""
        self.enterContext(mock.patch.object(smooth, "compile_swift", side_effect=RuntimeError("no compiler")))
        self.enterContext(mock.patch.dict(os.environ, FRAMX_CACHE=str(self.root / "other")))

    def recording(self, name="slide.mp4", rate=30, times=None, encoder=("-c:v", "libx264", "-crf", 8, "-pix_fmt", "yuv420p")):
        """Three seconds of the sliding pattern."""
        out, times = self.media_dir / name, np.arange(3 * rate) / rate if times is None else times
        if not out.exists():
            subprocess.run([str(part) for part in (media.ffmpeg(), "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}", "-r", rate,
                                                   "-i", "-", *encoder, out)], input=b"".join(picture(t).tobytes() for t in times), check=True)
        return str(out)

    def frames(self, edit, pixels="gray", window=None):
        n = timeline.normalize({"fps": 30, "size": f"{W}x{H}", **edit})
        first, end = window or (0, n["frames"])
        part, origin = render.picture_window(n, first, end) if window else (n, 0)
        with tempfile.TemporaryDirectory() as tmp:
            inputs, graph = render.graph(part, origin=origin, tmp=tmp)
            drawn = subprocess.run([media.ffmpeg(), "-v", "error", *inputs, "-filter_complex", graph, "-map", "[vout]", "-fps_mode", "passthrough",
                                    "-pix_fmt", pixels, "-f", "rawvideo", "-"], capture_output=True, cwd=tmp)
        self.assertEqual(drawn.stderr, b"")
        return np.frombuffer(drawn.stdout, np.uint8).reshape(n["frames"] if not window else end - origin, -1, W)[first - origin:]

    def shot(self, **fields):
        return {"video": [{"source": self.recording(), "in": 1, "out": 2, "speed": .5, "smooth": True, **fields}]}


class TestPlan(IsolatedTestCase):
    def check(self, times, step, count, want, cuts=(), begin=0.):
        shown, share, first = smooth.plan(np.array(times), list(cuts), 1., step, count)
        got = [int(k) if not part else round(float(k + part), 2) for k, part in zip(shown, share)]
        self.assertEqual((got, round(first, 6)), (want, begin))

    def test_which_pictures_a_frame_lies_between(self):
        even = [-1, 0, 1, 2, 3, 4]
        self.check(even, .5, 6, [1, 1.5, 2, 2.5, 3, 3.5])
        self.check(even, .4, 5, [1, 1.4, 1.8, 2.2, 2.6])
        self.check(even, 1, 3, [1, 2, 3])
        # A cut between two pictures opens with the earlier one, and goes on from its time.
        self.check([-.6, .4, 1.4, 2.4, 3.4], .5, 4, [0, .5, 1, 1.5], begin=-.6)
        self.check([-.9, .1, 1.1, 2.1], .5, 3, [1, 1.5, 2], begin=.1)
        # The last picture stays, also in the held tail of a file.
        self.check([0, 1, 2], .5, 7, [0, .5, 1, 1.5, 2, 2, 2])
        self.check([-5], .5, 3, [0, 0, 0])

    def test_what_was_meant_to_jump_or_stay_does(self):
        self.check([0, 1, 2, 3], .5, 6, [0, .5, 1, 1, 2, 2.5], cuts=[2])  # another shot starts with picture 2
        self.check([0, 1, 5, 6], .5, 12, [0, .5, *[1] * 8, 2, 2.5])  # a slide in a screen recording
        self.check([-4, 1, 2], .5, 4, [0, 0, 1, 1.5])  # and one that is on when the shot starts
        self.check([0, 1, 3, 4], .5, 7, [0, .5, 1, 1.25, 1.5, 1.75, 2])  # but one missing picture is drawn


class TestPicture(SmoothCase):
    def test_every_frame_shows_its_own_moment(self):
        cases = {"half": self.shot(), "a quarter": self.shot(out=1.5, speed=.25), "backwards": self.shot(reverse=True), "24 in 30": self.shot(
            source=self.recording("film.mp4", 24), speed=1), "to the end of the file": self.shot(**{"in": 2, "out": 3}),
            "layer": {"video": [{"color": "#404040", "duration": 2}], "overlays": [{
                "source": self.recording(), "in": 1, "start": 0, "end": 2, "speed": .5, "smooth": True, "box": [0, 0, 1, 1]}]}}
        for fallback in (False, True):
            if fallback:
                self.without_apple()
            for name, edit in cases.items():
                with self.subTest(name, fallback=fallback):
                    item = (edit.get("overlays") or edit["video"])[0]
                    seen = moments(self.frames(edit))
                    want = item["in"] + np.arange(len(seen)) * item["speed"] / 30
                    if "end" in name:  # nothing comes after the last picture
                        seen, want = seen[:-1], want[:-1]
                    np.testing.assert_allclose(seen, want[::-1] if item.get("reverse") else want, atol=.012)
                    self.assertGreater(abs(np.diff(seen)).min(), .3 * item["speed"] / 30)  # no frame repeats the one before
        plain = moments(self.frames(self.shot(smooth=False)))
        self.assertEqual((abs(np.diff(plain)) < .001).sum(), 30)

    def test_a_picture_that_stays_does_not_move(self):
        """The recording stands still from its 12th picture to the 13th, which shows a later moment, and ends with a white shot."""
        due = [*range(12), *range(24, 48)]
        source = self.recording("pause.mp4", times=np.array(due) / 30, encoder=(
            "-vf", "drawbox=c=white:t=fill:enable='gte(n,24)'," + due_at(due), "-fps_mode", "passthrough", "-c:v", "libx264", "-crf", 8, "-pix_fmt", "yuv420p"))
        at = np.arange(4 * 36) / 4
        want = np.where((at > 11) & (at < 24), 11, at.clip(0, 35)) / 30
        for fallback in (False, True):
            if fallback:
                self.without_apple()
            with self.subTest(fallback=fallback):
                pixels = self.frames(self.shot(source=source, speed=.25, **{"in": 0, "out": 1.6}))
                np.testing.assert_allclose(moments(pixels[:len(at)]), want, atol=.012)
                self.assertGreater(pixels[len(at):].min(), 240)  # nothing of the first shot

    def test_recorded_pictures_keep_their_values(self):
        kinds = {"slide.mp4": (), "hd.mp4": ("-colorspace", "bt709", "-c:v", "libx264", "-crf", 8, "-pix_fmt", "yuv420p"),
                 "full.mp4": ("-vf", "scale=out_range=pc", "-c:v", "libx264", "-crf", 8, "-pix_fmt", "yuvj420p", "-color_range", "pc"),
                 "odd.webm": ("-vf", f"pad={W + 1}:{H + 1}:color=gray", "-c:v", "libvpx-vp9", "-crf", 10, "-b:v", 0, "-cpu-used", 8, "-pix_fmt", "yuv420p"),
                 "hlg.mov": ("-vf", "format=yuv420p10le,setparams=colorspace=bt2020nc:color_primaries=bt2020:color_trc=arib-std-b67", "-c:v", "libx265",
                             "-crf", 8, "-x265-params", "log-level=error:colorprim=bt2020:transfer=arib-std-b67:colormatrix=bt2020nc", "-tag:v", "hvc1")}
        for name, encoder in kinds.items():
            with self.subTest(name):
                source = self.recording(name, encoder=encoder) if encoder else self.recording()
                plain, drawn = (self.frames(self.shot(source=source, smooth=how), "yuv420p").astype(int) for how in (False, True))
                off = abs(plain - drawn)[::2]
                self.assertLess(off.mean(), .75)
                self.assertLess(off.max(), 16)

    def test_an_upright_shot_does_not_flicker(self):
        upright = self.recording("upright.mp4", encoder=("-vf", "transpose", "-c:v", "libx264", "-crf", 8, "-pix_fmt", "yuv420p"))
        levels = self.frames({"size": f"{H}x{W}", **self.shot(source=upright)}).mean((1, 2))
        self.assertLess(abs(np.diff(levels)).max(), 1)

    def test_a_black_or_clipped_interpolation_is_refused(self):
        if not HELPER:
            self.skipTest("This Mac has no Swift compiler.")
        # The processor sometimes reports success with only 0 and 65535 in the luma plane.
        # Exercise the same check on known pictures without waiting for it to fail again.
        probe = self.root / "levels.swift"
        probe.write_text("""
import Foundation
func picture(_ a: UInt8, _ b: UInt8) -> Data {
    Data([0, a, 0, b, 0, a, 0, b, 0, 128, 0, 128])
}
let first = picture(76, 170), next = picture(82, 160), good = picture(81, 163)
guard plausibleLevels([good], between: first, and: next),
      plausibleLevels([picture(16, 16)], between: picture(16, 16), and: picture(16, 16)) else { exit(1) }
for bad in [picture(0, 0), picture(0, 255), picture(6, 23)] {
    if plausibleLevels([good, bad], between: first, and: next) { exit(2) }
}
exit(0)
""" + Path(media.__file__).with_name("between.swift").read_text())
        subprocess.run(["swift", "-suppress-warnings", str(probe)], check=True)

    def test_apple_draws_them_where_it_can(self):
        if not HELPER:
            self.skipTest("This Mac has no Swift compiler.")
        (plan := self.root / "plan.json").write_text("[[0, 0.5], [1, 0], [2, 0.5]]")  # nothing is drawn across a pause
        pictures = b"".join((np.pad(picture(t / 30), ((0, H // 2), (0, 0)), constant_values=128).astype("<u2") << 8).tobytes() for t in (0, 1, 10, 11))
        drawn = subprocess.run([*HELPER, str(W), str(H), str(plan)], input=pictures, capture_output=True)
        if drawn.returncode == 3:
            self.skipTest("This Mac has no frame rate conversion.")
        virtual = subprocess.run(["sysctl", "-n", "kern.hv_vmm_present"], capture_output=True, text=True).stdout.strip() == "1"
        if drawn.returncode and virtual:  # as on GitHub's runners
            self.skipTest(f"This virtual Mac offers frame rate conversion and fails at it: {drawn.stderr.decode()[-300:]}")
        between = (np.frombuffer(drawn.stdout, "<u2").reshape(3, -1, W)[:, :H] >> 8).astype(np.uint8)
        np.testing.assert_allclose(moments(between), np.array([.5, 1, 10.5]) / 30, atol=.002)
        with mock.patch.object(smooth, "piped", wraps=smooth.piped) as run:
            seen = moments(self.frames(self.shot()))
        run.assert_called_once()
        np.testing.assert_allclose(np.diff(seen), 1 / 60, rtol=.1)

    def test_ffmpeg_draws_them_where_apples_part_fails(self):
        (broken := self.root / "between").write_text("#!/bin/sh\nhead -c 1000\nexit 1\n")
        broken.chmod(0o755)
        self.enterContext(mock.patch.object(smooth, "compile_swift", return_value=str(broken)))
        seen = moments(self.frames(self.shot()))
        np.testing.assert_allclose(seen, 1 + np.arange(60) / 60, atol=.012)

    def test_a_steadied_shot_draws_no_shake(self):
        """Each picture gets the correction of the moment that it stands for, also the last one, which goes on to a picture after the clip."""
        shaken = str(film(self.media_dir / "shaken.mp4", shake=.6, pan=1))
        for fallback in (False, True):
            if fallback:
                self.without_apple()
            for reverse in (False, True):
                with self.subTest(fallback=fallback, reverse=reverse):
                    pixels = self.frames(self.shot(source=shaken, stabilize=True, reverse=reverse, **{"in": .3, "out": 1.3}))
                    steps = np.linalg.norm(np.diff(corners(pixels, pixels[1:]), axis=0), axis=2).max(axis=1)
                    self.assertLess(np.percentile(steps, 95), .3)  # 2.6 as recorded
                    self.assertLess(max(*steps[:3], *steps[-3:]), .3)

    def test_a_hidden_area_never_shows_through(self):
        """What is hidden comes and goes with the next picture, or after the recording stood still."""
        chess = np.kron(np.indices((5, 10)).sum(0) % 2, np.ones((12, 12))).astype(np.uint8) * 200 + 20
        edges = lambda edit: abs(np.diff(self.frames(edit)[:, 104:156, 184:296].astype(int), axis=2)).max((1, 2))
        clips = {"moving": [*range(90)], "paused": [*range(40), *range(52, 62), *range(74, 114)]}
        for name, due in clips.items():
            pictures = np.stack([picture(at / 30) // 8 + 80 for at in due])
            pictures[40:50, 100:160, 180:300] = chess
            subprocess.run([media.ffmpeg(), "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}", "-r", "30", "-i", "-", "-vf", due_at(due),
                            "-fps_mode", "passthrough", "-c:v", "libx264", "-crf", "8", "-pix_fmt", "yuv420p", str(self.media_dir / f"{name}.mp4")],
                           input=pictures.tobytes(), check=True)
        for fallback in (False, True):
            if fallback:
                self.without_apple()
            for name, due in clips.items():
                area = [{"box": [180 / W, 100 / H, 120 / W, 60 / H], "in": due[40] / 30, "out": due[50] / 30}]
                for how in ({}, {"reverse": True}, {"in": 1.01, "speed": .4}):
                    with self.subTest(name, fallback=fallback, **how):
                        edit = self.shot(**{"source": str(self.media_dir / f"{name}.mp4"), "out": due[55] / 30, **how})
                        self.assertGreater(edges(edit).max(), 100)
                        self.assertLess(edges({"video": [{**edit["video"][0], "hide": area}, {"title": "End", "duration": .5}]}).max(), 40)

    def test_a_part_drawn_alone_looks_like_the_same_part_of_the_whole(self):
        edit = self.shot(**{"in": 0, "out": 2.5})
        np.testing.assert_allclose(self.frames(edit, window=(100, 108)).astype(int), self.frames(edit)[100:108], atol=2)


class TestEdits(SmoothCase):
    def make(self, name, **arguments):
        return headless.edit_video(str(self.root / name), check="media", sidecars="none", **arguments)

    def test_drawn_pictures_are_kept_for_the_next_render(self):
        with mock.patch.object(smooth, "_draw", wraps=smooth._draw) as draw:
            first = self.make("a.mp4", video=self.recording(), cuts=[[1, 2]], speed=.5, smooth=True)
            again = self.make("b.mp4", video=first["output"], add_text={"text": "Slow", "end": 1})
            self.assertEqual(draw.call_count, 1)
            self.make("c.mp4", video=again["output"], cuts=[[0, 1]])
            self.assertEqual(draw.call_count, 2)
        kept = sorted((self.cache_dir / "smooth").glob("*"))
        self.assertEqual([file.suffix for file in kept], [".json", ".mp4"] * 2)
        os.utime(kept[1], (time.time() - 9999,) * 2)
        storage.prune(kept[1].parent.glob("*.mp4"), room=0)
        self.assertEqual(sorted(kept[1].parent.glob("*")), kept[2:])  # what a render may still use stays

    def test_a_look_at_single_frames_does_not_wait_for_the_others(self):
        with mock.patch.object(smooth, "_draw", side_effect=AssertionError("drawn")):
            self.make("a.mp4", video=self.recording(), speed=.5, smooth=True, dry_run=True, preview_times=[1, 1.5])

    def test_slow_motion_in_steps_is_named_once(self):
        told = lambda result: [note for note in result["notes"] if "steps" in note]
        first = self.make("a.mp4", video=self.recording(), speed=.5)
        self.assertIn("Shot 1: fewer than 20 new pictures a second", told(first)[0])
        self.assertEqual(told(self.make("b.mp4", video=first["output"], add_text={"text": "Slow", "end": 1})), [])
        self.assertEqual(told(self.make("c.mp4", video=self.recording("fast.mp4", 60), speed=.5)), [])
        smoothed = self.make("d.mp4", video=first["output"], smooth=True)
        self.assertEqual(told(smoothed), [])
        shots = lambda result: review.record(result["output"])["request"]["video"]
        self.assertIs(shots(smoothed)[0]["smooth"], True)
        stepped = self.make("e.mp4", video=smoothed["output"], smooth=False)
        self.assertEqual((told(stepped), shots(stepped)[0].get("smooth")), ([], None))
        same = self.make("f.mp4", video=self.recording("fast.mp4", 60), speed=.5, fps=30, smooth=True)
        self.assertIn("smooth changes nothing here. The footage has a new picture for every frame.", same["notes"])

    def test_only_what_plays_slowly_gets_new_pictures(self):
        clip = {"source": self.recording(), "in": 0, "out": 1}
        edit = {"video": [clip, {**clip, "speed": .5}, {**clip, "at": 1}], "overlays": [{"source": self.recording(), "speed": .5, "start": 0, "end": 1}]}
        marks = lambda edit: [bool(item.get("smooth")) for track in ("video", "overlays") for item in edit.get(track, [])]
        self.assertEqual(marks(smooth.asked(edit, True)), [False, True, False, True])
        self.assertEqual(marks(smooth.asked({"video": edit["video"][::2]}, True)), [True, False])
        self.assertEqual(marks(smooth.asked(smooth.asked(edit, True), False)), [False] * 4)
        self.assertEqual(marks(edit), [False] * 4)
        with self.assertRaisesRegex(ValueError, "needs a moving clip"):
            smooth.asked({"video": [{"image": "a.png", "duration": 2}]}, True)

    def test_what_cannot_be_drawn_is_refused(self):
        clear = self.recording("clear.webm", encoder=("-c:v", "libvpx-vp9", "-crf", 20, "-b:v", 0, "-cpu-used", 8, "-pix_fmt", "yuva420p"))
        still = self.media_dir / "still.png"
        Image.fromarray(picture(0)).save(still)
        for item, why in (({"image": str(still), "duration": 1}, "a video that plays once"), ({"title": "Hi", "duration": 1}, "a video that plays once"),
                          ({"source": self.recording(), "at": 1, "duration": 1}, "a video that plays once"), ({"source": clear}, "transparent"),
                          ({"source": self.recording(), "speed": .5, "smooth": "yes"}, "true or false")):
            with self.subTest(why), self.assertRaisesRegex(ValueError, why):
                timeline.normalize({"size": f"{W}x{H}", "video": [{"smooth": True, **item}]})
        with self.assertRaisesRegex(ValueError, "on each timeline clip"):
            self.make("a.mp4", timeline=self.shot(), smooth=True)

    def test_other_editors_are_asked_for_it(self):
        out = self.root / "slow.mp4"
        render.render_timeline(self.shot(), out)
        notes = " ".join(export.export(str(out))["notes"])
        folder = out.with_name("slow project")
        for name in ("slow.fcpxml", "slow.resolve.fcpxml"):
            self.assertIn('<timeMap frameSampling="optical-flow">', (folder / name).read_text())
        self.assertIn("Optical Flow where framx drew smooth motion (clip 1)", notes)
        self.assertIn("Turn on smooth slow motion for clip 1.", " ".join(export.export(str(out), format="jianying")["notes"]))


class TestStudio(SessionTestCase, SmoothCase):
    def test_a_slowed_clip_is_made_smooth_in_the_page(self):
        movie, _ = self.edit("a.mp4", video=self.recording(), cuts=[[0, 1], [1, 2]], sidecars="none")
        self.assertEqual([clip["source_fps"] for clip in self.page(movie["output"])["clips"]], [30, 30])
        saved = self.studio(movie["output"], clips=[{"i": 0}, {"i": 1, "speed": .5, "smooth": True}])["state"]
        self.assertEqual([clip.get("smooth") for clip in saved["clips"]], [None, True])
        request = json.loads(render.record_path(saved["output"]).read_text())["request"]
        self.assertEqual([clip.get("smooth") for clip in request["video"]], [None, True])
        again = self.studio(saved["output"], clips=[{"i": 0}, {"i": 1, "smooth": False}])["state"]
        self.assertNotIn("smooth", again["clips"][1])

    def test_faces_are_covered_on_drawn_pictures_too(self):
        face = [[[.4, .3, .2, .4]]]
        with mock.patch.object(hide, "_look", side_effect=lambda path, start, length, cancel, rate=hide.RATE: (face * round(length * rate), [])):
            plain, covered = (self.frames(self.shot(**extra)) for extra in ({}, {"hide": "faces"}))
        middle = np.s_[:, 60:120, 140:180]
        self.assertGreater(abs(plain[middle].astype(int) - covered[middle]).mean((1, 2)).min(), 5)
