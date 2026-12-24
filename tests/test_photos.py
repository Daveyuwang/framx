"""Photos and screenshots as phones and Macs store them: in wide colours, on their side and in HEIC."""
import io
import re
import subprocess
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image, ImageCms

from framx import media, render, timeline
from tests.helpers import SessionTestCase, make_video

RED, BLUE = (192, 32, 32), (32, 64, 192)
P3 = Path("/System/Library/ColorSync/Profiles/Display P3.icc")


class TestPhotos(SessionTestCase):
    def setUp(self):
        super().setUp()
        plain = Image.new("RGB", (300, 400), RED)
        plain.paste(BLUE, (0, 200, 300, 400))
        self.wide = ImageCms.profileToProfile(plain, ImageCms.createProfile("sRGB"), str(P3))

    def photo(self, name):
        """The same upright picture, red above blue, as an iPhone or a Mac would save it."""
        path = self.root / name
        if path.suffix == ".png":
            self.wide.save(path, icc_profile=P3.read_bytes())
            return str(path)
        jpeg, turned = path.with_suffix(".jpg"), Image.Exif()
        turned[274] = 6
        self.wide.transpose(Image.Transpose.ROTATE_90).save(jpeg, icc_profile=P3.read_bytes(), exif=turned, quality=95, subsampling=0)
        if path != jpeg:
            subprocess.run(["sips", "-s", "format", "heic", str(jpeg), "--out", str(path)], capture_output=True)
            if not path.exists():
                self.skipTest("this Mac cannot write HEIC")
        return str(path)

    def assertColour(self, seen, wanted, within=6):
        self.assertLessEqual(max(abs(int(a) - b) for a, b in zip(seen, wanted)), within, (seen, wanted))

    def test_a_photo_is_drawn_upright_in_its_own_colours(self):
        for name in ("photo.jpg", "screenshot.png", "phone.heic"):
            with self.subTest(name=name):
                path = self.photo(name)
                self.assertEqual([media.probe(path)[k] for k in ("width", "height", "hdr")], [300, 400, None])
                out = self.edit(f"{name}.mp4", timeline={"size": "640x360", "captions": False, "video": [
                    {"image": path, "duration": .5, "fit": "pad"}, {"color": "#000000", "duration": .5}],
                    "overlays": [{"image": path, "start": .5, "end": 1, "box": [0, 0, .5, 1], "fit": "contain"}]}, check="media")[0]["output"]
                for t, middle in ((.2, .5), (.7, .25)):
                    with Image.open(io.BytesIO(media.frames(out, [t])[0][1])) as frame:
                        at = lambda x, y: frame.convert("RGB").getpixel((round(x * frame.width), round(y * frame.height)))
                        self.assertColour(at(middle, .3), RED)
                        self.assertColour(at(middle, .7), BLUE)
                        self.assertColour(at(middle - .24, .5), (0, 0, 0))  # beside a picture that is higher than wide
                with Image.open(io.BytesIO(media.frames(path, [0])[0][1])) as look:
                    self.assertColour(look.convert("RGB").getpixel((look.width // 2, look.height // 4)), RED)
                    self.assertGreater(look.height, look.width)

    def test_what_changes_on_a_photo_changes(self):
        """A photo is drawn once for all its frames, unless something on it changes from one to the next."""
        halves, moving = str(self.root / "halves.png"), str(self.root / "moving.gif")
        picture, plate = Image.new("RGB", (320, 180), RED), Image.new("RGB", (32, 18), RED)
        picture.paste(BLUE, (160, 0, 320, 180))
        picture.save(halves)
        plate.save(moving, save_all=True, append_images=[Image.new("RGB", plate.size, BLUE)], duration=500, loop=0)
        changes = {"a push": {"zoom": [1, 2], "focus": [0, .5]}, "a filter": {"filters": "hue=h=180*t"},
                   "a camera move": {"camera": {"from": [.3, .5, 2], "to": [.7, .5, 2]}},
                   "a GIF behind it": {"fit": "pad", "region": [0, 0, .5, 1], "background": moving}}
        grey = {"look": {"saturation": 0}, "transition": {"type": "dissolve", "duration": .5}}
        out = self.edit("Shots.mp4", timeline={
            "size": "320x180", "captions": False, "video": [{"image": halves, "duration": 1, **more} for more in ({}, *changes.values(), {}, grey)],
            "overlays": [{"image": moving, "start": 0, "end": .9, "box": [0, 0, .1, .1]},
                         {"image": halves, "start": 0, "end": .9, "box": [.8, .8, .2, .2], "fade": [.8, 0]}]}, check="media")[0]["output"]

        def apart(first, last):
            looks = [Image.open(io.BytesIO(data)).convert("RGB") for _, data in media.frames(out, [first, last], width=320)]
            return np.abs(np.subtract(*(np.asarray(look).astype(int) for look in looks))).max(-1)

        change = apart(.1, .6)
        self.assertLess(change[:, 100:240].max(), 12, "the photo itself")
        self.assertGreater(change[:18, :32].max(), 60, "a GIF over it plays")
        self.assertGreater(change[150:175, 260:285].max(), 60, "a picture over it fades in")
        for start, name in enumerate(changes, 1):
            self.assertGreater(apart(start + .1, start + .6).max(), 60, name)
        self.assertGreater(apart(5.55, 5.95).max(), 60, "a dissolve")

    def test_animated_webp_and_png_play_over_and_over(self):
        moving = {}
        for kind in ("webp", "png"):
            moving[kind] = str(self.root / f"moving.{kind}")
            Image.new("RGB", (320, 180), RED).save(moving[kind], save_all=True, append_images=[Image.new("RGB", (320, 180), BLUE)], duration=300, loop=0)
        shots = [part for path in moving.values() for part in ({"image": path, "duration": 1}, {"title": ["Next"], "duration": .5, "background": "blur"})]
        layers = [{"image": path, "start": 3 + k, "end": 4 + k, "box": [0, 0, 1, 1]} for k, path in enumerate(moving.values())]
        out = self.edit("Moving.mp4", timeline={"size": "320x180", "fps": 20, "captions": False, "video": [*shots, {"color": "#000000", "duration": 2}],
                                                "overlays": layers}, check="media")[0]["output"]
        shown = lambda *times: [Image.open(io.BytesIO(data)).convert("RGB").getpixel((20, 20)) for _, data in media.frames(out, list(times))]
        for start in (0, 1.5, 3, 4):
            for colour, wanted in zip(shown(*(start + t for t in (.15, .45, .75, .93))), (RED, BLUE, RED, BLUE)):
                self.assertColour(colour, wanted, 8)
        for colour in shown(1.05, 1.4, 2.55, 2.9):  # the card after it holds the picture it ends on
            self.assertColour(colour, [.45 * v for v in BLUE], 12)

    def test_a_photo_is_converted_once_and_an_ordinary_picture_never(self):
        path, plain = self.photo("screenshot.png"), self.root / "plain.png"
        Image.new("RGB", (30, 40), RED).save(plain)
        with mock.patch.object(media, "capture", wraps=media.capture) as run:
            copy = media.photo(path)
            self.assertEqual((media.photo(path), run.call_count), (copy, 1))
            self.assertEqual((media.photo(plain), run.call_count), (str(plain), 1))
            self.wide.resize((150, 200)).save(path, icc_profile=P3.read_bytes())
            self.assertNotEqual(media.photo(path), copy)
        with Image.open(copy) as first:
            self.assertEqual(first.size, (300, 400))

    def test_a_still_never_waits_for_a_second_picture(self):
        """A filter can close a still before the end of its file was read. If the still was asked for another picture by then,
        ffmpeg 9 sometimes hangs, so what reads a still repeats its only picture."""
        photo, plain = self.photo("photo.jpg"), {"duration": .5, "fit": "pad"}
        video = str(make_video(self.root / "talk.mp4", 1))
        n = timeline.normalize({"size": "640x360", "captions": False, "video": [
            {"image": photo, **plain}, {"image": photo, **plain, "background": photo}, {"image": photo, "duration": .5, "fit": "blur"},
            {"image": photo, "duration": .5, "camera": {"from": [.5, .5, 1], "to": [.5, .5, 1.2]}},
            {"source": video, "at": .5, **plain}, {"title": ["Hello"], "duration": .5}],
            "overlays": [{"image": photo, "start": 0, "end": .5, "box": [0, 0, 1, 1], "fit": "auto"},
                         {"image": photo, "start": 0, "end": .5, "box": [0, 0, .5, .5], "fit": "contain"}]})
        inputs, filters = render.graph(n)
        reads = [part for part in filters.split(";") if re.match(r"\[\d+:v:0\]", part)]
        self.assertEqual(len(reads), inputs.count("-i"))
        for part in reads:
            self.assertIn("loop=-1:1,", part)
        self.assertRegex(filters, r"\[c3h\]scale=[^;]*,loop=-1:1,[^,]*,[^,]*,[^,]*,trim=end_frame=15,perspective=")  # only the move is drawn for every frame

    def test_an_alpha_channel_that_hides_nothing_changes_nothing(self):
        photo, unused, moving = (self.root / name for name in ("photo.png", "unused.png", "moving.gif"))
        picture = Image.effect_noise((320, 240), 60).convert("RGB")
        picture.save(photo)
        picture.convert("RGBA").save(unused)
        picture.save(moving, save_all=True, append_images=[Image.new("RGB", picture.size, RED)])
        shots = timeline.normalize({"size": "320x180", "video": [{"image": str(path), "duration": 1} for path in (photo, unused, moving)]})["video"]
        self.assertEqual([bool(c.get("alpha")) for c in shots], [False, False, True])
        shown = []
        for path in (photo, unused):
            out = self.edit(f"{path.stem}.mp4", timeline={"size": "320x180", "captions": False, "video": [
                {"image": str(path), "duration": .5, "camera": {"from": [.4, .5, 1.2], "to": [.6, .5, 1.5]}}, {"image": str(path), "duration": .5, "fit": "pad"}]},
                check="media")[0]["output"]
            shown.append([data for _, data in media.frames(out, [.2, .8])])
        self.assertEqual(*shown)

    def test_a_file_that_only_looks_like_a_phone_photo_is_named(self):
        path = self.root / "broken.heic"
        path.write_bytes(b"no picture")
        with self.assertRaisesRegex(ValueError, "broken.heic: macOS cannot read it"):
            media.photo(path)

    def test_studio_takes_a_phone_photo(self):
        path = self.photo("phone.heic")
        chosen = self.app.media_entry(path)
        self.assertEqual((chosen["still"], chosen["picture"]), (True, [300, 400]))
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/source/{chosen['media_id']}", headers={"X-Framx-Key": self.app.key})
        with urllib.request.urlopen(request, timeout=10) as reply, Image.open(io.BytesIO(reply.read())) as shown:
            self.assertEqual((reply.headers["Content-Type"], shown.getexif().get(274)), ("image/jpeg", 6))
            self.assertColour(np.asarray(shown.convert("RGB"))[150, 100], RED)


if __name__ == "__main__":
    unittest.main()
