"""Shot measurements (motion.json), the action snap and the frames grid, on clips made here with ffmpeg."""
import json
import subprocess
import unittest

import cv2
import numpy as np

from framx import edit, index, media, motion, render, server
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

    def test_snap_to_action_moves_times_to_the_nearest_peak(self):
        path = square_clip(self.media_dir / "square.mp4")
        make_index(path, [])
        out = server.snap([0.9, 3.0, 5.5], "action", str(path))
        found = [p["t"] for p in json.loads((edit.Index(path).dir / "motion.json").read_text())["peaks"]]
        want = [min(found, key=lambda p: abs(p - t)) for t in (0.9, 3.0, 5.5)]
        self.assertEqual(json.loads(out.rsplit("snapped: ", 1)[1]), want)
        self.assertIn(f"0.9 -> {want[0]:g} ({want[0] - 0.9:+.3f} s)", out)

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
        self.assertRegex(listing, r"\n1\. 0\.00-5\.60 5\.6 s \[action peak 3\.(38|42) s, steady\]$")  # 3.4 s lies between two frames
        self.assertTrue(folder.exists())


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
