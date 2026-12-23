"""Footage with wide or narrow pixels, as DV, DVD and HDV files have: a circle stays a circle wherever framx shows it."""
import io
import json
import subprocess
import unittest
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image, ImageDraw

from framx import export, media, render, review
from tests.helpers import SessionTestCase


class TestPixelShape(SessionTestCase):
    def setUp(self):
        super().setUp()
        circle = Image.new("RGB", (640, 360), (32, 48, 64))
        ImageDraw.Draw(circle).ellipse((230, 90, 410, 270), fill=(240, 240, 240))
        circle.save(self.root / "circle.png")
        self.tape = self.recording("tape.mp4", "360x240", "32/27")

    def recording(self, name, size, shape):
        """A circle in the middle of a wide picture, stored in this size with pixels of this shape."""
        path = self.root / name
        subprocess.run([media.ffmpeg(), "-v", "error", "-loop", "1", "-framerate", "30", "-t", "1.2", "-i", str(self.root / "circle.png"), "-vf",
                        f"scale={size},setsar={shape},format=yuv420p", "-crf", "12", str(path)], check=True)
        return str(path)

    def copied(self, name, *before, after=()):
        """The tape with other words about its picture in the container."""
        subprocess.run([media.ffmpeg(), "-v", "error", *before, "-i", self.tape, "-c", "copy", *after, str(self.root / name)], check=True)
        return str(self.root / name)

    def across(self, movie, second):
        """How wide the circle is in this frame for its height."""
        with Image.open(io.BytesIO(media.frames(movie, [second])[0][1])) as frame:
            light = np.asarray(frame.convert("L")) > 140
        return np.ptp(np.flatnonzero(light.any(0))) / np.ptp(np.flatnonzero(light.any(1)))

    def test_a_file_has_the_size_that_players_show(self):
        turned = self.copied("turned.mp4", "-display_rotation", "90")
        named = self.copied("named.mp4", after=("-aspect", "4:3"))  # the container counts, whatever the stream inside says
        photo = str(self.root / "photo.jpg")
        Image.new("RGB", (300, 200)).save(photo, dpi=(300, 150))  # viewers ignore the density of a photo
        for path, size, stored in (
                (self.tape, (426, 240), [360, 240, "32/27"]), (self.recording("dvd.mp4", "360x288", "64/45"), (512, 288), [360, 288, "64/45"]),
                (self.recording("narrow.mp4", "640x240", "2/3"), (640, 360), [640, 240, "2/3"]), (turned, (240, 426), [240, 360, "27/32"]),
                (named, (360, 270), [360, 240, "8/9"]), (self.recording("square.mp4", "360x240", "1"), (360, 240), None), (photo, (300, 200), None)):
            with self.subTest(path=path):
                info = media.probe(path)
                self.assertEqual(((info["width"], info["height"]), info.get("stored")), (size, stored))
        self.assertIn("426x240 (stored as 360x240)", self.agent("media", path=self.tape)[1])

    def test_a_circle_stays_a_circle(self):
        shot, held = {"source": self.tape, "in": .2, "out": .6}, {"source": self.tape, "at": .5, "duration": .4}
        plain, layer = {"color": "#203040", "duration": .4}, {"source": self.tape, "box": [.1, .1, .8, .8]}
        shots = {"a look at the file": None, "a filled shot": shot, "a padded one": {**shot, "fit": "pad"}, "one over a blur": {**shot, "fit": "blur"},
                 "a part": {**shot, "region": [.25, .1, .5, .8]}, "a held frame": held, "a camera move": {**shot, "camera": {"from": [.5, .5, 1], "to": [.5, .5, 1.2]}},
                 "a hidden corner": {**shot, "hide": [{"box": [0, 0, .1, .1]}]}, "a filter": {**shot, "filters": "hflip"},
                 "a filter that did this already": {**shot, "filters": "scale=426:240,setsar=1"}, "a layer": plain, "a layer that plays again": plain}
        ways = list(shots)
        starts = {way: .4 * (k - 1) for k, way in enumerate(ways)}
        layers = [{**layer, "start": starts[way], "end": starts[way] + .4, "loop": way != "a layer"} for way in ways[-2:]]
        out = self.edit("Shots.mp4", timeline={"size": "240x240", "fps": 30, "captions": False, "video": list(shots.values())[1:],
                                               "overlays": layers}, check="media")[0]["output"]
        for way in ways:
            with self.subTest(way=way):
                self.assertAlmostEqual(self.across(*((self.tape, .5) if shots[way] is None else (out, starts[way] + .2))), 1, delta=.04)

    def test_a_filter_counts_in_the_pixels_of_the_file(self):
        """An edit made before keeps the part of the picture that its filters cut out."""
        out = self.edit("Cut.mp4", timeline={"captions": False, "video": [{"source": self.tape, "in": 0, "out": .5, "filters": "crop=180:240:90:0"}]},
                        check="media")[0]["output"]
        with Image.open(io.BytesIO(media.frames(out, [.2])[0][1])) as frame:  # the middle half fills the frame of the file
            light = np.asarray(frame.convert("L")) > 140
        self.assertAlmostEqual(np.ptp(np.flatnonzero(light.any(0))) / frame.width, .5625, delta=.02)  # .28125 of the picture
        self.assertAlmostEqual(self.across(out, .2), 1, delta=.04)

    def test_an_edit_saved_before_says_that_the_shape_changed(self):
        for name, own, told in (("Plain", {}, True), ("Corrected", {"filters": "scale=426:240,setsar=1"}, False)):
            first = self.edit(f"{name}.mp4", timeline={"captions": False, "video": [{"source": self.tape, "in": 0, "out": .5, **own}],
                                                       "overlays": [{"text": "Hello", "start": 0, "end": .3}]}, check="media")[0]
            def change(to):
                return " ".join(self.edit(f"{name} {to}.mp4", video=first["output"], version=first["version"], replace={"/overlays/0/text": to},
                                          check="media")[0]["notes"])
            with self.subTest(name=name):
                self.assertNotIn("true shape", change("Hi"))
                path = render.record_path(first["output"])
                rec = json.loads(path.read_text())
                rec["timeline"]["video"][0].pop("stored")
                path.write_text(json.dumps(rec))
                self.assertEqual("An older framx showed tape.mp4 too narrow or too wide" in change("Hey"), told)

    def test_studio_and_a_project_name_the_shape(self):
        out = self.edit("Cut.mp4", timeline={"captions": False, "video": [{"source": self.tape, "in": 0, "out": .5}]}, check="media")[0]["output"]
        state = review.state(out)
        self.assertEqual((state["size"], state["source_size"], state["clips"][0]["picture"]), ("426x240", "426x240", [426, 240]))
        kept = [f.attrib for f in ET.parse(export.export(out)["fcpxml"]).getroot().iter("format") if "paspH" in f.attrib]
        self.assertEqual([[f[k] for k in ("width", "height", "paspH", "paspV")] for f in kept], [["360", "240", "32", "27"]])


if __name__ == "__main__":
    unittest.main()
