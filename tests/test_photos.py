"""Photos and screenshots as phones and Macs store them: in wide colours, on their side and in HEIC."""
import io
import subprocess
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image, ImageCms

from framx import media
from tests.helpers import SessionTestCase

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
