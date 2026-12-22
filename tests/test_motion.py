"""Shot measurements (motion.json) and the frames grid, on clips made here with ffmpeg."""
import asyncio
import contextlib
import io
import json
import math
import re
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

import cv2
import numpy as np
from mcp import Client

from framx import edit, headless, index, media, motion, render, server, visual
from tests.helpers import IsolatedTestCase, make_index

FPS, W, H = 30, 640, 360
SIDE = 200  # the moving square, pixels: about a fifth of the picture, as a subject often is
BUMPS = [(1.0, 9.0), (2.2, 5.0), (3.4, 12.0), (4.6, 7.0)]  # (time, top speed in pixels per frame)
WIDTH = 0.1  # seconds: the Gaussian width of each burst of speed


def texture(h, w, seed, blur=1.5, lo=60, hi=200):
    t = cv2.GaussianBlur(np.random.default_rng(seed).random((h, w)).astype(np.float32), (0, 0), blur)
    return lo + (hi - lo) * (t - t.min()) / (t.max() - t.min())


def speed(t):
    return sum(top * np.exp(-0.5 * ((t - at) / WIDTH) ** 2) for at, top in BUMPS)


def encode(path, frames, lossless=False):
    """Grey frames, or (Y, U, V) planes, to an H.264 file at FPS."""
    h, w = frames[0][0].shape if isinstance(frames[0], tuple) else frames[0].shape
    fmt = "yuv420p" if isinstance(frames[0], tuple) else "gray"
    quality = ["-qp", "0"] if lossless else ["-crf", "18"]
    p = subprocess.Popen([media.ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", fmt, "-s", f"{w}x{h}",
                          "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", *quality,
                          "-pix_fmt", "yuv420p", str(path)], stdin=subprocess.PIPE)
    for f in frames:
        planes = f if isinstance(f, tuple) else (f,)
        p.stdin.write(b"".join(np.clip(np.rint(x), 0, 255).astype(np.uint8).tobytes() for x in planes))
    p.stdin.close()
    if p.wait():
        raise RuntimeError("ffmpeg could not encode the test clip")
    return path


def square_clip(path, shake=0, seconds=5.6):
    """A textured square that moves with speed(t) over a still textured background, turning back after each
    burst so it stays in the picture; shake moves the whole picture by up to that many pixels each frame."""
    n, pad = int(seconds * FPS), 8
    bg, square = texture(H + 2 * pad, W + 2 * pad, 1), texture(SIDE, SIDE, 2, blur=1.0, lo=150, hi=255)
    x, rng, frames = 120.0, np.random.default_rng(7), []
    for k in range(n):
        if k:
            mid = (k - 0.5) / FPS
            x += speed(mid) * (1 if sum(mid > at + 0.6 for at, _ in BUMPS) % 2 == 0 else -1)
        move = np.float32([[1, 0, x + pad], [0, 1, 80 + pad]])
        alpha = cv2.warpAffine(np.ones_like(square), move, (W + 2 * pad, H + 2 * pad))
        canvas = bg * (1 - alpha) + cv2.warpAffine(square, move, (W + 2 * pad, H + 2 * pad)) * alpha
        dx, dy = rng.integers(-shake, shake + 1, 2) if shake else (0, 0)
        frames.append(canvas[pad + dy:pad + dy + H, pad + dx:pad + dx + W])
    return encode(path, frames)


def pan_clip(path, px=3.0, seconds=4):
    n = int(seconds * FPS)
    bg = texture(H, W + int(px * n) + 4, 3)
    return encode(path, [cv2.warpAffine(bg, np.float32([[1, 0, -px * k], [0, 1, 0]]), (W, H)) for k in range(n)])


def one_shot(path):
    info = media.probe(path)
    return info, [{"i": 0, "s": 0.0, "e": info["duration"]}]


def av1(src, path):
    """src encoded again as AV1, with the SVT-AV1 encoder in framx's ffmpeg."""
    subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-i", str(src), "-c:v", "libsvtav1", "-preset", "12", "-crf", "20",
                    str(path)], check=True, capture_output=True)
    return path


def flat(m, at=""):
    """A measurement as (place, value) pairs, without its own time."""
    if isinstance(m, dict):
        return [p for k in sorted(m) if k != "seconds" for p in flat(m[k], f"{at}.{k}")]
    if isinstance(m, list):
        return [p for k, v in enumerate(m) for p in flat(v, f"{at}[{k}]")]
    return [(at, m)]


class TestMotion(IsolatedTestCase):

    def measure(self, path, shots=None):
        info, single = one_shot(path)
        return motion.measure(path, info, shots or single)

    def test_a_peak_lies_within_one_frame_of_every_speed_maximum(self):
        m = self.measure(square_clip(self.media_dir / "square.mp4"))
        found = [p["t"] for p in m["peaks"]]
        self.assertEqual(len(found), len(BUMPS), found)
        for at, _ in BUMPS:
            self.assertLessEqual(min(abs(t - at) for t in found) * FPS, 1.0, (at, found))
        self.assertEqual(m["shots"][0]["peak"], min(found, key=lambda t: abs(t - 3.4)))  # the fastest burst

    def test_shake_pan_and_a_still_camera(self):
        still = self.measure(square_clip(self.media_dir / "still.mp4"))
        shaken = self.measure(square_clip(self.media_dir / "shaken.mp4", shake=3))
        pan = self.measure(pan_clip(self.media_dir / "pan.mp4"))
        s, k, p = still["shots"][0], shaken["shots"][0], pan["shots"][0]
        self.assertLess(s["shake"], 0.0002)  # under a tenth of a pixel of this picture
        # Offsets of -3 to 3 pixels each frame: 2.8 pixels RMS, of which the part above 2 Hz stays.
        self.assertGreaterEqual(k["shake"], 5 * s["shake"])
        self.assertGreaterEqual(k["shake"], motion.SHAKY)
        self.assertAlmostEqual(k["shake"] * W, 2.6, delta=0.4)
        moved = [min(abs(a["t"] - b["t"]) for b in shaken["peaks"]) * FPS for a in still["peaks"]]
        self.assertEqual(len(shaken["peaks"]), len(still["peaks"]))
        self.assertLessEqual(max(moved), 1.05, moved)
        self.assertAlmostEqual(p["pan"], 3.0 * FPS / W, delta=0.05 * 3.0 * FPS / W)  # 3 pixels a frame
        self.assertLess(p["shake"], 0.0002)
        self.assertLess(p["action"], motion.FLOOR)
        self.assertEqual(pan["peaks"], [])
        self.assertIn("steady", motion.phrase(s, 1))
        self.assertIn("shaky", motion.phrase(k, 1))
        self.assertIn("steady, pans 0.14 frame widths/s", motion.phrase(p, 1))

    def test_sharpness_ranks_a_blurred_copy_lower_and_no_motion_is_measured_across_a_cut(self):
        a, b = texture(H, W, 4), texture(H, W, 5)
        stills = [a] * FPS + [cv2.GaussianBlur(a, (0, 0), 2.0)] * FPS + [b] * FPS
        path = encode(self.media_dir / "stills.mp4", stills, lossless=True)
        m = self.measure(path, [{"i": 0, "s": 0.0, "e": 1.0}, {"i": 1, "s": 1.0, "e": 2.0}, {"i": 2, "s": 2.0, "e": 3.0}])
        sharp, blurred, other = m["shots"]
        self.assertLess(blurred["sharpness"], sharp["sharpness"] / 2)
        self.assertEqual((blurred["rank"], m["ranked"]), (3, 3))
        self.assertEqual(m["peaks"], [])  # the cut to a new picture is not motion
        self.assertTrue(all(v == 0 for v in m["action"] if v is not None))

    def test_exposure_of_flat_grey_and_of_pictures_clipped_at_black_and_white(self):
        def planes(y):
            return y, np.full((H // 2, W // 2), 128.0), np.full((H // 2, W // 2), 128.0)
        grey = np.full((H, W), 126.0)
        bands = grey.copy()
        bands[:, :160], bands[:, -64:] = 16, 235  # a quarter at video black, a tenth at video white
        path = encode(self.media_dir / "levels.mp4", [planes(grey)] * FPS + [planes(bands)] * FPS, lossless=True)
        flat, clipped = self.measure(path, [{"i": 0, "s": 0.0, "e": 1.0}, {"i": 1, "s": 1.0, "e": 2.0}])["shots"]
        self.assertAlmostEqual(flat["luma"], (126 - 16) / 219, delta=0.01)
        self.assertEqual((flat["black"], flat["white"], flat["tint"]), (0, 0, [0, 0]))
        self.assertEqual((clipped["black"], clipped["white"]), (0.25, 0.1))
        self.assertIn("25% at black, 10% at white", motion.phrase(clipped, 2))

    def test_an_index_from_before_the_measurements_gains_them_on_first_use(self):
        path = square_clip(self.media_dir / "square.mp4")
        idx = make_index(path, [])
        folder = idx.dir / "motion.json"
        self.assertFalse(folder.exists())
        meta = index.build(path)  # returns the existing index, now measured
        self.assertTrue(meta["reused"])
        self.assertEqual(json.loads(folder.read_text())["version"], motion.VERSION)
        folder.unlink()
        listing = server.shots(str(path))[0]  # or measured by the shots listing
        self.assertRegex(listing, r"\n1\. 0\.00-5\.60 5\.6 s \[steady\]$")
        self.assertTrue(folder.exists())


class TestHardware(IsolatedTestCase):
    """AV1 is decoded by the Mac's media engine for the measurement, and again in software when that fails."""

    def measure(self, path, shots=None):
        """motion.measure on these shots or one, and the decoder options of each ffmpeg run it started."""
        info, one = one_shot(path)
        shots, real, runs = shots or one, subprocess.Popen, []

        def spy(args, *a, **k):
            runs.append(args[args.index("-nostdin") + 1:args.index("-i")])
            return real(args, *a, **k)
        with mock.patch.object(subprocess, "Popen", spy):
            return motion.measure(path, info, shots), runs

    def test_av1_in_hardware_and_in_software_measures_the_same(self):
        h264 = square_clip(self.media_dir / "square.mp4")
        path = av1(h264, self.media_dir / "square-av1.mp4")
        self.assertEqual(media.probe(path)["format"], "av1")
        hardware, runs = self.measure(path)
        # A Mac without an AV1 decoder (M1, M2) ends the hardware run before its first frame and decodes again in software.
        self.assertIn(runs, ([motion.HARDWARE], [motion.HARDWARE, []]))
        # FFmpeg's own AV1 decoder without the hardware fails as it does on such a Mac.
        with mock.patch.object(motion, "HARDWARE", ["-c:v", "av1"]):
            software, runs = self.measure(path)
        self.assertEqual(runs, [["-c:v", "av1"], []])
        self.assertEqual(hardware["frames"], int(5.6 * FPS))
        self.assert_same(hardware, software)
        self.assertEqual(self.measure(h264)[1], [[]])  # other codecs stay in software

    def assert_same(self, x, y):
        a, b = flat(x), flat(y)
        self.assertEqual([k for k, _ in a], [k for k, _ in b])
        for (at, u), (_, v) in zip(a, b):
            self.assertTrue(u == v or isinstance(u, float) and isinstance(v, float) and math.isclose(u, v, rel_tol=1e-6),
                            (at, u, v))

    def test_av1_joined_from_two_encodes_is_measured_again_in_software(self):
        """The media engine fails at a sequence header that changes partway, as where AV1 of two sizes is joined with
        -c copy, yet goes on to give stale frames. None of them reach the measurement."""
        h264 = square_clip(self.media_dir / "square.mp4", seconds=3)
        parts = []
        for k, (start, size) in enumerate(((0, "320:180"), (1, "480:270"))):
            parts.append(self.media_dir / f"part{k}.webm")
            subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-ss", str(start), "-t", str(1 + k), "-i", str(h264),
                            "-vf", f"scale={size}", "-c:v", "libsvtav1", "-preset", "12", "-crf", "20", str(parts[-1])],
                           check=True, capture_output=True)
        if self.measure(parts[0])[1] != [motion.HARDWARE]:
            self.skipTest("this Mac has no AV1 hardware decoder")
        listed = self.media_dir / "parts.txt"
        listed.write_text("".join(f"file '{p}'\n" for p in parts))
        joined = self.media_dir / "joined.webm"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listed), "-c", "copy",
                        str(joined)], check=True, capture_output=True)
        shots = [{"i": 0, "s": 0.0, "e": 1.0}, {"i": 1, "s": 1.0, "e": media.probe(joined)["duration"]}]
        hardware, runs = self.measure(joined, shots)
        self.assertEqual(runs, [motion.HARDWARE, []])
        with mock.patch.object(motion, "HARDWARE", ["-c:v", "av1"]):
            software, runs = self.measure(joined, shots)
        self.assertEqual(runs, [["-c:v", "av1"], []])
        self.assert_same(hardware, software)

    def hardware_clip(self, name, *options):
        """A 2 s colour AV1 clip made with these encoder options, or a skip on a Mac without an AV1 hardware decoder."""
        path = self.media_dir / name
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=2",
                        "-c:v", "libsvtav1", "-preset", "12", "-crf", "20", *options, str(path)],
                       check=True, capture_output=True)
        if self.measure(path)[1] != [motion.HARDWARE]:
            self.skipTest("this Mac has no AV1 hardware decoder")
        return path

    def test_10_bit_av1_frames_in_hardware_are_the_software_ones(self):
        """The media engine gives p010 frames. Scaled straight to yuv420p, some of their colour samples came out one
        level off; made planar first, they match."""
        path = self.hardware_clip("ten.mp4", "-pix_fmt", "yuv420p10le")
        info = media.probe(path)
        rate, size = motion.analysis_rate(info["fps"]), motion._size(info, motion.WIDTH)

        def frames(accel):
            return list(motion._decode(path, info, rate, size, motion._size(info, motion.SHARP_WIDTH), accel, None))
        hardware, software = frames(motion.HARDWARE), frames([])
        self.assertEqual(len(hardware), len(software))
        self.assertTrue(hardware == software, "the hardware frames differ")

    def test_an_av1_file_that_ends_early_stays_in_hardware(self):
        """ffmpeg logs that a cut-off file ends early in software too; that is no reason to decode it twice."""
        path = self.hardware_clip("whole.webm")
        cut = self.media_dir / "cut.webm"
        cut.write_bytes(path.read_bytes()[:int(path.stat().st_size * 0.9)])
        self.assertEqual(self.measure(cut)[1], [motion.HARDWARE])

    def test_av1_of_an_odd_size_stays_in_software(self):
        """The media engine's last column or row differs from libaom's at an odd size."""
        path = self.media_dir / "odd.webm"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=1", "-vf",
                        "scale=321:181", "-c:v", "libaom-av1", "-usage", "realtime", "-cpu-used", "8", str(path)],
                       check=True, capture_output=True)
        self.assertEqual(media.probe(path)["width"], 321)
        self.assertEqual(self.measure(path)[1], [[]])


class TestBackground(IsolatedTestCase):
    """index_video returns once the transcript and the tagged shots are ready. The shots' measurement goes on in a
    thread of the server, which shots, a second index_video and the command line wait for."""

    def setUp(self):
        super().setUp()
        self.path = square_clip(self.media_dir / "square.mp4")
        self.folder = edit.index_dir(self.path)
        self.started, self.release, self.calls = threading.Event(), threading.Event(), []
        real = motion.measure

        def held(*args, **kw):  # the real measurement, once the test lets it go on
            self.calls.append(threading.current_thread().name)
            self.started.set()
            self.release.wait(30)
            return real(*args, **kw)
        slots = [self.root / f"measure-{k}.lock" for k in (0, 1)]  # not the ones of framx servers on this Mac
        for patch in (mock.patch.object(motion, "measure", held),  # and no Vision tags, which need a Swift build
                      mock.patch.object(index, "tag_shots", side_effect=RuntimeError("no tags in this test")),
                      mock.patch.object(index, "measure_slots", return_value=slots)):
            patch.start()
            self.addCleanup(patch.stop)

    def tearDown(self):
        self.release.set()
        self.settle()
        super().tearDown()

    def settle(self):
        for thread in threading.enumerate():
            if thread.name.startswith("framx "):
                thread.join(30)

    def meta(self) -> dict:
        return json.loads((self.folder / "meta.json").read_text())

    def test_index_video_returns_while_the_shots_are_measured_and_shots_waits_for_them(self):
        waiting = "waiting for the measurement of the shots' motion, sharpness and exposure"

        async def run():
            async with Client(server.mcp) as client:
                said = (await client.call_tool("index_video", {"video": str(self.path)})).content[0].text
                self.assertIn("1 shots", said)
                self.assertTrue(await asyncio.to_thread(self.started.wait, 10))
                self.assertFalse((self.folder / "motion.json").exists())
                notes = {"shots": [], "index_video": []}

                def call(name):
                    async def note(progress, total, message):
                        notes[name].append(message)
                    return asyncio.create_task(client.call_tool(name, {"video": str(self.path)}, progress_callback=note))
                listing, again = call("shots"), call("index_video")
                async with asyncio.timeout(10):
                    while not (notes["shots"] and notes["index_video"]):
                        await asyncio.sleep(0.02)
                self.assertEqual(notes, {"shots": [waiting], "index_video": [waiting]})
                self.assertFalse(listing.done() or again.done())
                self.release.set()
                return (await listing).content[0].text, (await again).content[0].text
        listing, again = asyncio.run(run())
        self.assertRegex(listing, r"\n1\. 0\.00-5\.60 5\.6 s \[steady\]$")
        self.assertIn("returned the existing index", again)
        self.assertEqual(self.calls, ["framx measuring the shots"])
        self.settle()
        self.assertEqual(self.meta()["motion_seconds"], json.loads((self.folder / "motion.json").read_text())["seconds"])

    def test_prepare_edit_answers_while_the_shots_are_measured(self):
        found = headless.prepare_edit(self.path, mode="speech")
        self.assertEqual(found["passages"], [])
        self.assertTrue(self.started.wait(10))
        self.assertFalse((self.folder / "motion.json").exists())

    def test_the_command_line_waits_for_the_measurement(self):
        threading.Timer(3.0, self.release.set).start()
        started = time.time()
        said = index.summary(index.build(self.path))  # as framx index calls it
        self.assertGreaterEqual(time.time() - started, 3.0)
        self.assertTrue((self.folder / "motion.json").exists())
        self.assertLess(self.meta()["build_seconds"], 3.0)  # the time until the transcript and the shots were ready
        self.assertIn("motion_seconds", self.meta())
        self.assertGreaterEqual(int(re.search(r"\nindexed in (\d+) s$", said)[1]), 3)  # the command's own time

    def test_the_picture_model_first_download_stays_in_index_video(self):
        """With the extra visual, index_video reads the shots' pictures in the background, except before its model is
        downloaded: that reading downloads it (about 1.5 GB), and index_video's progress shows it."""
        self.release.set()
        readers = []

        def ensure(src, info, folder, shots, cancel=None, report=lambda frac, msg: None):
            readers.append(threading.current_thread().name)
            report(0.0, "downloading the picture model")
        for model, video in ((None, self.path), (self.root, pan_clip(self.media_dir / "pan.mp4"))):
            said = []
            with mock.patch.object(visual, "available", return_value=True), mock.patch.object(visual, "ensure", ensure), \
                    mock.patch.object(visual, "model_path", return_value=model):
                index.build(video, report=lambda frac, msg: said.append(msg), wait=False)
                self.settle()
            self.assertEqual("downloading the picture model" in said, model is None)
        self.assertEqual(readers, ["MainThread", "framx reading the shots' pictures"])

    def test_a_failed_measurement_is_logged_and_the_index_stays_usable(self):
        self.release.set()
        log = io.StringIO()
        with mock.patch.object(motion, "ffmpeg", return_value="false"), contextlib.redirect_stderr(log):
            index.build(self.path, wait=False)
            self.settle()
        self.assertIn("framx: measuring the shots of square.mp4 failed; the index stays usable without it", log.getvalue())
        self.assertIn("RuntimeError: ffmpeg could not decode the picture of square.mp4 to measure it", log.getvalue())
        self.assertFalse((self.folder / "motion.json").exists())
        self.assertNotIn("motion_seconds", self.meta())
        listing = server.shots(str(self.path))[0]  # measured again, as when no measurement ran
        self.assertRegex(listing, r"\n1\. 0\.00-5\.60 5\.6 s \[steady\]$")
        self.assertEqual(len(self.calls), 2)

    def test_cancelling_the_index_stops_its_measurement(self):
        cancel = threading.Event()
        index.build(self.path, cancel=cancel, wait=False)
        self.assertTrue(self.started.wait(10))
        log = io.StringIO()
        with contextlib.redirect_stderr(log):
            cancel.set()
            self.release.set()
            self.settle()
        self.assertEqual(log.getvalue(), "")
        self.assertFalse((self.folder / "motion.json").exists())

    def test_at_most_two_measurements_run_at_once(self):
        paths = [square_clip(self.media_dir / f"{name}.mp4", seconds=2) for name in "abc"]
        for path in paths:
            index.build(path, wait=False)
        deadline = time.time() + 10
        while len(self.calls) < 2 and time.time() < deadline:
            time.sleep(0.02)
        time.sleep(1.0)  # time for a third to start, were it let
        self.assertEqual(len(self.calls), 2)
        self.release.set()
        self.settle()
        self.assertEqual(len(self.calls), 3)
        self.assertTrue(all((edit.index_dir(p) / "motion.json").exists() for p in paths))

    def hold_both(self) -> subprocess.Popen:
        """Another process that holds both measurement slots until its stdin closes, as two measurements another
        framx server runs do."""
        hold = ("import fcntl, sys\nfiles = [open(p, 'w') for p in sys.argv[1:]]\n"
                "for f in files:\n    fcntl.flock(f, fcntl.LOCK_EX)\nprint('held', flush=True)\nsys.stdin.read()")
        holder = subprocess.Popen([sys.executable, "-c", hold, *map(str, index.measure_slots())], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True)
        self.addCleanup(holder.kill)
        self.assertEqual(holder.stdout.readline(), "held\n")
        return holder

    def test_measurements_in_another_process_count_toward_the_two(self):
        self.release.set()
        holder = self.hold_both()
        index.build(self.path, wait=False)
        time.sleep(1.0)  # time for the measurement to start, were it let
        self.assertEqual(self.calls, [])
        holder.stdin.close()
        holder.wait(10)
        self.settle()
        self.assertEqual(len(self.calls), 1)
        self.assertTrue((self.folder / "motion.json").exists())

    def test_cancelling_the_index_stops_a_measurement_waiting_for_a_slot(self):
        self.hold_both()
        cancel = threading.Event()
        index.build(self.path, cancel=cancel, wait=False)
        time.sleep(0.5)
        log = io.StringIO()
        with contextlib.redirect_stderr(log):
            cancel.set()
            self.settle()
        self.assertFalse(any(t.name.startswith("framx ") for t in threading.enumerate()))
        self.assertEqual((log.getvalue(), self.calls), ("", []))


class TestOtherLanguages(IsolatedTestCase):
    """Speech in another language is looked for between the main language's words."""

    def test_only_audible_stretches_in_another_language_are_transcribed(self):
        audio = np.random.default_rng(0).normal(0, .1, 60 * index.SR).astype(np.float32)
        audio[20 * index.SR:28 * index.SR] = 0  # a pause in a screen recording with noise suppression
        words = [{"w": "word", "s": a, "e": b, "p": .9} for a, b in ((0, 10), (18, 20), (28, 30), (38, 60))]
        told, written = [], []

        def tell(clip, report=None):
            told.append(clip)
            return {"en": .9, "fr": .1} if len(told) == 1 else {"en": .2, "fr": .8}

        def write(clip, *, language, **kw):
            written.append((round(len(clip) / index.SR), language))
            return {"language": language, "segments": [{"words": [
                {"word": w, "start": k, "end": k + 1, "probability": .9} for k, w in enumerate((" Bonjour", " tout", " le", " monde"))]}]}
        with mock.patch.object(index, "language_probs", tell), mock.patch.object(index, "asr_model", return_value="model"), \
                mock.patch.dict(sys.modules, {"mlx_whisper": mock.Mock(transcribe=write)}):
            found, seconds = index.other_languages(audio, index.energy_db(audio), words, self.root / "other.json", None, lambda *a: None)
        self.assertEqual([len(clip) for clip in told], [30 * index.SR] * 2)
        self.assertEqual(written, [(8, "fr")])
        self.assertEqual([(w["w"], w["s"], w["lang"]) for w in found],
                         [("Bonjour", 30, "fr"), ("tout", 31, "fr"), ("le", 32, "fr"), ("monde", 33, "fr")])
        self.assertEqual(seconds, {"fr": 4.0})


class TestGrid(IsolatedTestCase):

    def assert_lines(self, jpeg, width, height):
        """A bright line, darker on both sides, on pixel round(f * size) for every tenth f."""
        y = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_GRAYSCALE).astype(float)
        self.assertEqual(y.shape, (height, width))
        rows = y[round(0.52 * height):round(0.58 * height)]  # between two horizontal lines, clear of the labels
        cols = y[:, round(0.52 * width):round(0.58 * width)]
        for profile, size in ((np.median(rows, axis=0), width), (np.median(cols, axis=1), height)):
            for k in range(1, 10):
                c = round(k / 10 * size)
                self.assertEqual(int(np.argmax(profile[c - 3:c + 4])), 3, (k, size, profile[c - 3:c + 4]))
                self.assertGreater(profile[c] - max(profile[c - 2], profile[c + 2]), 60, (k, size))

    def test_the_grid_marks_each_tenth_of_a_source_and_of_a_rendered_video(self):
        src = self.media_dir / "grey.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x707070:s={W}x{H}:r={FPS}:d=2",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(src)], check=True)
        (t, jpeg), = media.frames(src, [1.0], 640, True)
        self.assert_lines(jpeg, 640, 360)
        out = self.media_dir / "tall.mp4"
        render.render(make_index(src, []), [[0.0, 2.0]], out, size="1080x1920")
        (t, jpeg), = media.frames(out, [1.0], 360, True)
        self.assert_lines(jpeg, 360, 640)
        label, picture = server.frames(str(out), [1.0], 360, "instagram-reels")
        self.assertEqual(label, "tall.mp4 at 1.00 s")
        rgb = cv2.imdecode(np.frombuffer(picture.data, np.uint8), cv2.IMREAD_COLOR).astype(float)
        x, y = round(0.06 * 360), round(0.14 * 640)  # the zone's left and top edges, in yellow
        left, top = rgb[round(0.4 * 640), x:x + 2].mean(axis=0), rgb[y:y + 2, round(0.4 * 360)].mean(axis=0)
        for blue, green, red in (left, top):
            self.assertGreater(min(red, green) - blue, 60, (left, top))
        with self.assertRaisesRegex(ValueError, "9:16"):
            media.frames(src, [1.0], 640, "instagram-reels")


if __name__ == "__main__":
    unittest.main()
