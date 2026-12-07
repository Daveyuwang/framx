"""frames: a region of the picture, the grid on a region, and identical pictures in one call, on clips made here."""
import json
import subprocess
import sys
import unittest

import cv2
import numpy as np

from framx import capcheck, media, server
from tests.helpers import IsolatedTestCase

W, H, FPS = 640, 360, 30


def encode(path, pictures, seconds=1.0):
    """RGB pictures, each held for `seconds`, to a lossless H.264 file: equal pictures decode to equal pixels."""
    h, w, _ = pictures[0].shape
    p = subprocess.Popen([media.ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
                          "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p", str(path)],
                         stdin=subprocess.PIPE)
    for picture in pictures:
        p.stdin.write(picture.tobytes() * round(seconds * FPS))
    p.stdin.close()
    if p.wait():
        raise RuntimeError("ffmpeg could not encode the test clip")
    return path


def blocks():
    """4 x 4 blocks of 160 x 90 pixels: red tells the block's row and green its column."""
    picture = np.zeros((H, W, 3), np.uint8)
    for r in range(4):
        for c in range(4):
            picture[r * 90:(r + 1) * 90, c * 160:(c + 1) * 160] = (40 + 60 * r, 40 + 60 * c, 128)
    return picture


def block_at(rgb, y, x):
    """The (row, column) of the block whose colour the picture shows at a spot."""
    red, green, _ = rgb[y, x]
    return round((red - 40) / 60), round((green - 40) / 60)


def decode(jpeg, flags=cv2.IMREAD_COLOR):
    """A JPEG as numbers: red, green and blue, or grey."""
    picture = cv2.imdecode(np.frombuffer(jpeg, np.uint8), flags).astype(float)
    return picture[:, :, ::-1] if picture.ndim == 3 else picture


def yellow(rgb):
    return np.minimum(rgb[..., 0], rgb[..., 1]) - rgb[..., 2] > 60


def labels(jpeg, path):
    """The labels Apple's Vision reads along the top of a picture, left to right, and down its left side, top to
    bottom: (text, x, y, width, height) in fractions of the picture, y from the bottom."""
    path.write_bytes(jpeg)
    read = json.loads(subprocess.run([capcheck.ocr_tool(), str(path)], capture_output=True, text=True, check=True).stdout)
    boxes = [(line["text"], *line["box"]) for line in read["lines"]]
    return (sorted((b for b in boxes if b[2] > 0.85), key=lambda b: b[1]),
            sorted((b for b in boxes if b[1] < 0.05 and b[2] < 0.85), key=lambda b: -b[2]))


class TestFrames(IsolatedTestCase):
    def test_a_region_is_that_part_of_the_picture_never_wider_than_its_pixels(self):
        src = encode(self.media_dir / "blocks.mp4", [blocks()])
        # the middle of the picture, 320 x 180 pixels: a wider picture would only enlarge it
        for width, size in ((640, (180, 320)), (1280, (180, 320)), (160, (90, 160))):
            label, picture = server.frames(str(src), [0.5], width, False, [0.25, 0.25, 0.5, 0.5])
            self.assertEqual(label, "blocks.mp4 at 0.50 s, region [0.25, 0.25, 0.5, 0.5]")
            rgb = decode(picture.data)
            self.assertEqual(rgb.shape[:2], size)
            h, w = size
            spots = {(h // 4, w // 4): (1, 1), (h // 4, 3 * w // 4): (1, 2), (3 * h // 4, w // 4): (2, 1),
                     (3 * h // 4, 3 * w // 4): (2, 2)}
            self.assertEqual({spot: block_at(rgb, *spot) for spot in spots}, spots)
        # edges off the blocks: x 192 to 320 and y 216 to 324 of the picture, so the change from row 2 to row 3 of
        # the blocks, at y 270, falls 54 pixels down
        (t, jpeg), = media.frames(src, [0.5], 640, False, [0.3, 0.6, 0.2, 0.3])
        rgb = decode(jpeg)
        self.assertEqual(rgb.shape[:2], (108, 128))
        self.assertEqual({block_at(rgb, y, x) for y in (4, 50) for x in (4, 64, 123)}, {(2, 1)})
        self.assertEqual({block_at(rgb, y, x) for y in (58, 103) for x in (4, 64, 123)}, {(3, 1)})
        red = np.median(rgb[:, 20:108, 0], axis=1)
        self.assertEqual(int(np.argmax(red > 190)), 54, red[48:60])
        (t, jpeg), = media.frames(src, [0.5], 640, False, [0, 0, 1, 1])
        self.assertEqual(decode(jpeg).shape[:2], (360, 640))

    def test_a_region_must_lie_inside_the_picture(self):
        src = encode(self.media_dir / "blocks.mp4", [blocks()])
        for region in ([-0.1, 0, 0.5, 0.5], [0, 0, 1.5, 0.5], [0, 0, 0, 0.5], [0.2, 0.2, 0.5, 0],
                       [0.6, 0, 0.5, 0.5], [0, 0.7, 0.5, 0.4], [0, 0, 1], [0, 0, 1, 1, 0], [float("nan"), 0, 0.5, 0.5]):
            with self.subTest(region=region), self.assertRaisesRegex(ValueError, r"^region .*x \+ width and y \+ height at most 1"):
                media.frames(src, [0.5], 640, False, region)
        with self.assertRaisesRegex(ValueError, "the region is 1x1 pixels of the 640x360 picture: make it larger"):
            media.frames(src, [0.5], 640, False, [0.5, 0.5, 0.001, 0.002])
        (t, jpeg), = media.frames(src, [0.5], 640, False, [0.7, 0.75, 0.3, 0.25])  # up to the right and bottom edges
        self.assertEqual(block_at(decode(jpeg), 2, 188), (3, 3))

    def test_the_grid_on_a_region_is_the_whole_pictures(self):
        src = self.media_dir / "grey.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x707070:s=1280x720:r={FPS}:d=1",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(src)], check=True)
        # x 0.2 to 0.7 and y 0.35 to 0.75 of the picture: 640 x 288 pixels, holding its lines 0.3 to 0.6 across
        # (0.2 and 0.7 are its edges) and 0.4 to 0.7 down
        (t, jpeg), = media.frames(src, [0.5], 640, True, [0.2, 0.35, 0.5, 0.4])
        grey = decode(jpeg, cv2.IMREAD_GRAYSCALE)
        self.assertEqual(grey.shape, (288, 640))
        across = np.median(grey[120:170], axis=0)  # between two lines down, clear of the labels
        down = np.median(grey[:, 170:240], axis=1)
        for profile, lines, empty in ((across, [128, 256, 384, 512], [64, 192, 320, 448, 576]),
                                      (down, [36, 108, 180, 252], [58, 86, 144, 202, 230])):
            for c in lines:
                self.assertEqual(int(np.argmax(profile[c - 3:c + 4])), 3, (c, profile[c - 3:c + 4]))
                self.assertGreater(profile[c] - max(profile[c - 2], profile[c + 2]), 60, c)
            for c in empty:  # where lines would be for the region's own tenths
                self.assertLess(np.ptp(profile[c - 3:c + 4]), 15, (c, profile[c - 3:c + 4]))
            self.assertLess(max(np.ptp(profile[:4]), np.ptp(profile[-4:])), 15)  # none on the edges
        top, left = labels(jpeg, self.root / "grid.jpg")
        self.assertEqual([text for text, *box in top], ["0.3", "0.4", "0.5", "0.6"], top + left)
        self.assertEqual([text for text, *box in left], ["0.4", "0.5", "0.6", "0.7"], top + left)
        for (text, x, *box), line in zip(top, [128, 256, 384, 512]):  # each label beside its line
            self.assertAlmostEqual(x * 640, line + 4, delta=16)

    def test_a_label_goes_before_its_line_at_the_edge_where_there_is_room(self):
        src = self.media_dir / "grey.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x707070:s=1280x720:r={FPS}:d=1",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(src)], check=True)
        # x and y 0.2 to 0.705: 640 x 360 pixels whose lines 0.7, at x 634 and y 356, leave no room for a label after
        # them, so their labels go before them
        (t, jpeg), = media.frames(src, [0.5], 640, True, [0.2, 0.2, 0.505, 0.505])
        self.assertEqual(decode(jpeg, cv2.IMREAD_GRAYSCALE).shape, (360, 640))
        top, left = labels(jpeg, self.root / "grid.jpg")
        self.assertEqual([text for text, *box in top], ["0.3", "0.4", "0.5", "0.6", "0.7"], top + left)
        self.assertEqual([text for text, *box in left], ["0.3", "0.4", "0.5", "0.6", "0.7"], top + left)
        text, x, y, w, h = top[-1]
        self.assertLess((x + w / 2) * 640, 634)
        text, x, y, w, h = left[-1]
        self.assertLess((1 - y - h / 2) * 360, 356)
        # the whole picture 200 pixels wide is 112 high: its lines 0.8 and 0.9, at y 90 and 101, are too close for the
        # label of 0.9 to go above its line without covering the label of 0.8, so it stays below it, cut by the edge
        (t, jpeg), = media.frames(src, [0.5], 200, True)
        grey = decode(jpeg, cv2.IMREAD_GRAYSCALE)
        self.assertEqual(grey.shape, (112, 200))
        self.assertLess(grey[103:111, 6:16].min(), 60)  # its dark box

    def test_the_safe_zone_on_a_region_is_the_part_inside_it(self):
        src = self.media_dir / "tall.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x707070:s=360x640:r={FPS}:d=1",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(src)], check=True)
        # the lower right quarter, 180 x 320 pixels: the zone's right edge (0.94) and bottom edge (0.65) cross it,
        # at x 158 and y 96, and its left and top edges and its name are outside
        label, picture = server.frames(str(src), [0.5], 640, "instagram-reels", [0.5, 0.5, 0.5, 0.5])
        rgb = decode(picture.data)
        self.assertEqual(rgb.shape[:2], (320, 180))
        self.assertTrue(yellow(rgb)[10:90, 156:158].all())
        self.assertTrue(yellow(rgb)[94:96, 10:150].all())
        self.assertFalse(yellow(rgb)[:90, :150].any())  # no left or top edge, no name
        self.assertFalse(yellow(rgb)[100:].any() or yellow(rgb)[:, 161:].any())
        # x 0.1 to 0.6 and y 0.1 to 0.6: only the top edge (0.14) crosses it, at y 26; its name, at the zone's top
        # left corner (x 0.06), is outside
        (t, jpeg), = media.frames(src, [0.5], 640, "instagram-reels", [0.1, 0.1, 0.5, 0.5])
        edge = yellow(decode(jpeg))
        self.assertTrue(edge[26:28, 10:170].all())
        self.assertFalse(edge[:24].any() or edge[30:].any())
        # x 0 to 0.5 and y 0 to 0.5: the corner (x 22, y 90) and its name below the top edge are inside
        (t, jpeg), = media.frames(src, [0.5], 640, "instagram-reels", [0, 0, 0.5, 0.5])
        name = yellow(decode(jpeg))
        self.assertTrue(name[90:92, 30:170].all())
        self.assertGreater(name[94:108, 30:170].mean(), 0.05)

    def test_a_picture_identical_to_an_earlier_one_in_the_call_comes_as_a_line(self):
        red, blue = np.zeros((H, W, 3), np.uint8), np.zeros((H, W, 3), np.uint8)
        red[...], blue[...] = (200, 40, 40), (40, 40, 200)
        src = encode(self.media_dir / "still.mp4", [blocks(), red, blocks()])
        out = server.frames(str(src), [0.2, 0.6, 1.5, 2.5, 2.9], 320)
        self.assertEqual([x if isinstance(x, str) else "picture" for x in out],
                         ["still.mp4 at 0.20 s", "picture", "still.mp4 at 0.60 s: the same picture as at 0.20 s",
                          "still.mp4 at 1.50 s", "picture", "still.mp4 at 2.50 s: the same picture as at 0.20 s",
                          "still.mp4 at 2.90 s: the same picture as at 0.20 s"])
        self.assertEqual(block_at(decode(out[1].data), 60, 100), (1, 1))
        self.assertGreater(decode(out[4].data)[90, 160, 0], 150)
        src = encode(self.media_dir / "two.mp4", [red, blue])
        out = server.frames(str(src), [0.5, 1.5], 320, False, [0.5, 0.5, 0.5, 0.5])
        self.assertEqual([x for x in out if isinstance(x, str)],
                         ["two.mp4 at 0.50 s, region [0.5, 0.5, 0.5, 0.5]", "two.mp4 at 1.50 s, region [0.5, 0.5, 0.5, 0.5]"])

    def test_the_command_line_takes_a_region(self):
        src = encode(self.media_dir / "blocks.mp4", [blocks()])
        out = self.root / "pictures"
        run = subprocess.run([sys.executable, "-m", "framx", "frames", str(src), "0.5", "--region", "0.5", "0", "0.5", "0.5",
                              "--width", "1280", "--out", str(out)], capture_output=True, text=True, check=True)
        # the crop has its own name, so it does not replace the whole frame at the same time
        self.assertEqual(run.stdout, f"{out / 'blocks-0.50-region-0.5-0-0.5-0.5.jpg'}\n")
        rgb = decode((out / "blocks-0.50-region-0.5-0-0.5-0.5.jpg").read_bytes())
        self.assertEqual(rgb.shape[:2], (180, 320))
        self.assertEqual(block_at(rgb, 45, 80), (0, 2))

    def test_the_text_says_where_a_region_lies_against_the_safe_zone(self):
        # the zone is x 0.06 to 0.94 and y 0.14 to 0.65; a region wholly in it or wholly out of it shows no outline
        src = self.media_dir / "tall.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x707070:s=360x640:r={FPS}:d=1",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(src)], check=True)
        bounds = "the instagram-reels safe zone (x 0.06 to 0.94, y 0.14 to 0.65)"
        for region, where in (([0.2, 0.3, 0.5, 0.2], "inside"), ([0, 0.68, 1, 0.16], "outside"),
                              ([0.2, 0, 0.6, 0.14], "outside"), ([0.2, 0.55, 0.5, 0.2], "across the edge of")):
            label, picture = server.frames(str(src), [0.5], 320, "instagram-reels", region)
            self.assertEqual(label, f"tall.mp4 at 0.50 s, region [{', '.join(f'{v:g}' for v in region)}], {where} {bounds}")
        label, picture = server.frames(str(src), [0.5], 320, True, [0.2, 0.3, 0.5, 0.2])
        self.assertEqual(label, "tall.mp4 at 0.50 s, region [0.2, 0.3, 0.5, 0.2]")
        run = subprocess.run([sys.executable, "-m", "framx", "frames", str(src), "0.5", "--grid", "instagram-reels",
                              "--region", "0", "0.68", "1", "0.16", "--out", str(self.root)],
                             capture_output=True, text=True, check=True)
        self.assertEqual(run.stdout.splitlines()[-1], f"region [0, 0.68, 1, 0.16]: outside {bounds}")


if __name__ == "__main__":
    unittest.main()
