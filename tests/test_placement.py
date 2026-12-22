"""Exported projects lay every picture where the movie has it. A picture of dots is put where each project says, the way its editor
reads the file, and compared with the dots in the movie's own frames."""
import json
import subprocess
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path
from unittest import mock
from urllib.parse import unquote, urlparse

import numpy as np

from framx import media, render
from framx.export import _turns, export
from tests.helpers import IsolatedTestCase
from tests.test_camera import markers, off_by

RATE = 15


def keyed(times, values):
    """What an editor shows between keys with straight lines."""
    return lambda t: [float(np.interp(t, times, column)) for column in zip(*values)]


def fcpxml_pictures(path, size, resolve):
    """[(file, lane, first frame, end frame, where)] of an FCPXML project. `where(frame)` is the place of the whole picture, in pixels
    as (left, top, right, bottom). Both editors fit a picture to the frame and scale it around its middle. Final Cut Pro moves it by
    hundredths of the frame's height. Resolve 21 takes from that the share its fitted picture has of the frame's width, or height."""
    root, (w, h), found = ET.parse(path).getroot(), size, []
    seconds = lambda t: Fraction(t[:-1])
    files = {asset.get("id"): unquote(urlparse(asset.find("media-rep").get("src")).path) for asset in root.iter("asset")}

    def add(el, at, lane):
        inner = el if el.get("ref") else el.find("video")
        file, start = files[inner.get("ref")], seconds(el.get("start", "0s"))
        first, end = round(at * RATE), round((at + seconds(el.get("duration"))) * RATE)
        transform = el.find("adjust-transform")
        curves = {}
        for name, rest in (("position", "0 0"), ("scale", "1 1")):
            keys = el.findall(f"adjust-transform/param[@name='{name}']/keyframeAnimation/keyframe")
            assert {key.get("curve") for key in keys} <= {"linear"}
            pairs = [(float(seconds(key.get("time"))), key.get("value")) for key in keys] or \
                [(0, rest if transform is None else transform.get(name, rest))]
            curves[name] = keyed([t for t, _ in pairs], [[float(v) for v in value.split()] for _, value in pairs])
        info = media.probe(file)
        fit = min(w / info["width"], h / info["height"])
        wide, high = info["width"] * fit, info["height"] * fit
        across, down = (h * wide / w, high) if resolve else (h, h)

        def where(frame):
            t = float(start + Fraction(frame - first, RATE))
            (x, y), (sx, sy) = curves["position"](t), curves["scale"](t)
            x, y = w / 2 + x / 100 * across, h / 2 - y / 100 * down
            return x - wide * sx / 2, y - high * sy / 2, x + wide * sx / 2, y + high * sy / 2
        found.append((file, lane, first, end, where))
        for child in el:
            if child.tag in ("clip", "asset-clip") and int(child.get("lane", 0)) > 0:
                add(child, at + seconds(child.get("offset")) - start, int(child.get("lane")))
    for el in root.find(".//spine"):
        if el.tag in ("clip", "asset-clip"):
            add(el, seconds(el.get("offset")), 0)
    return found


def draft_pictures(folder):
    """The same of a Jianying draft, which moves a picture by halves of the canvas and counts keys from the start of their segment."""
    data = json.loads((Path(folder) / "draft_content.json").read_text())
    w, h, found = data["canvas_config"]["width"], data["canvas_config"]["height"], []
    items = {item["id"]: item for item in data["materials"]["videos"]}
    for lane, track in enumerate(track for track in data["tracks"] if track["type"] == "video"):
        for segment in track["segments"]:
            item, span, clip = items[segment["material_id"]], segment["target_timerange"], segment["clip"]
            fit = min(w / item["width"], h / item["height"])
            wide, high = item["width"] * fit, item["height"] * fit
            still = {"PositionX": clip["transform"]["x"], "PositionY": clip["transform"]["y"], "ScaleX": clip["scale"]["x"], "ScaleY": clip["scale"]["y"]}
            curves = {name: keyed([0], [[value]]) for name, value in still.items()}
            for row in segment["common_keyframes"]:
                keys, name = row["keyframe_list"], row["property_type"].removeprefix("KFType")
                assert keys[0]["values"] == [still[name]] and keys[-1]["time_offset"] < span["duration"]
                curves[name] = keyed([key["time_offset"] / 1e6 for key in keys], [key["values"] for key in keys])
            first = round(span["start"] * RATE / 1e6)

            def where(frame, first=first, wide=wide, high=high, curves=curves):
                x, y, sx, sy = (curves[name]((frame - first) / RATE)[0] for name in ("PositionX", "PositionY", "ScaleX", "ScaleY"))
                x, y = w / 2 + x * w / 2, h / 2 - y * h / 2
                return x - wide * sx / 2, y - high * sy / 2, x + wide * sx / 2, y + high * sy / 2
            found.append((item["path"], lane, first, round((span["start"] + span["duration"]) * RATE / 1e6), where))
    return found


class PlacementTest(IsolatedTestCase):

    def setUp(self):
        super().setUp()
        self.dots = {}
        for name, size in (("wide", (1280, 720)), ("square", (480, 480))):
            picture, movie = self.media_dir / f"{name}.png", self.media_dir / f"{name} dots.mp4"
            dots = markers(picture, size)
            media.capture([media.ffmpeg(), "-v", "error", "-y", "-loop", "1", "-framerate", str(RATE), "-i", str(picture), "-t", "3",
                           "-c:v", "libx264", "-qp", "4", "-pix_fmt", "yuv420p", str(movie)], check=True)
            self.dots |= {str(path.resolve()): (dots, size) for path in (picture, movie)}
        self.wide, self.square = str(self.media_dir / "wide dots.mp4"), str(self.media_dir / "square.png")

    def compare(self, tl, seen=lambda file, lane: None):
        """Every dot of every picture, in every frame, for the three projects of an edit. Returns the results of `export`."""
        out, size = self.root / "edit.mp4", [int(v) for v in tl["size"].split("x")]
        render.render_timeline({"fps": RATE, "captions": False, **tl}, out)
        project, draft = export(out), export(out, format="jianying")
        raw = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(out), "-an", "-f", "rawvideo", "-pix_fmt", "gray", "-"])
        frames = np.frombuffer(raw, np.uint8).reshape(-1, size[1], size[0])
        for editor, pictures in (("Final Cut Pro", fcpxml_pictures(project["fcpxml"], size, False)),
                                 ("DaVinci Resolve", fcpxml_pictures(project["resolve"], size, True)),
                                 ("Jianying", draft_pictures(draft["folder"]))):
            pictures = [row for row in pictures if row[0] in self.dots]
            self.assertEqual(len(pictures), sum("title" not in c and "color" not in c for c in tl["video"]) + len(tl.get("overlays", [])))
            for file, lane, first, end, where in pictures:
                dots, picture = self.dots[file]
                for frame in range(first, end):
                    left, top, right, bottom = where(frame)
                    window = (-left / (right - left), -top / (bottom - top), (size[0] - left) / (right - left), (size[1] - top) / (bottom - top))
                    worst, count = off_by(frames[frame], dots, window, picture, seen(file, lane))
                    self.assertGreater(count, 3, (editor, lane, frame))
                    self.assertLess(worst, 3.5, (editor, lane, frame))  # a render crops at even pixels, and a push-in enlarges that
        return project, draft

    def test_shots_in_a_tall_frame(self):
        path = [(0, .3), (.6, .32), (1.2, .55), (1.6, .7), (2.4, .62)]
        with mock.patch("framx.follow.subjects", return_value=[]), mock.patch("framx.follow.plan", side_effect=lambda found, native, cuts: (path, native, 0.0)):
            project, draft = self.compare({"size": "360x640", "video": [
                {"source": self.wide, "in": .2, "out": 2.2, "focus": "follow", "zoom": [1, 1.35]},
                {"source": self.wide, "out": 1.6, "speed": 2, "focus": "follow"},
                {"source": self.wide, "out": 1.4, "camera": {"from": [.3, .6, 1.2], "to": [.65, .4, 2], "start": .2, "land": 1.1}},
                {"source": self.wide, "out": .4, "region": [.1, .05, .75, .8], "focus": [.2, .5]},
                {"image": str(self.media_dir / "wide.png"), "duration": .8, "fit": "pad"},
                {"source": self.wide, "out": .4, "focus": [.8, .5]}],
                "subtitles": [{"text": "Lifted over this", "start": 4.6, "end": 5}]})
        clips = ET.parse(project["fcpxml"]).getroot().find(".//spine")
        self.assertEqual([len(clip.findall("adjust-transform/param[@name='position']//keyframe")) for clip in clips][3:], [0, 0, 0])
        for clip in clips[:3]:  # one key for each turn, and none while it rests
            keys = clip.findall("adjust-transform/param[@name='position']//keyframe")
            self.assertTrue(2 <= len(keys) < 15, len(keys))
        notes = "\n".join(project["notes"])
        self.assertIn("The picture moves in clips 1, 2 and 3. Both .fcpxml files have that as keys", notes)
        self.assertNotIn("beside it", notes)  # every crop runs to the edges of the frame
        self.assertIn("Moves of a picture are keyframes for its position and scale.", "\n".join(draft["notes"]))

    def test_layers_of_another_shape_than_the_frame(self):
        boxes = {1: None, 2: (32, 200, 176, 344), 3: None}
        project, draft = self.compare({"size": "640x360", "video": [{"color": "#101418", "duration": 2}], "overlays": [
            {"image": self.square, "start": .2, "end": 1.8, "fade": 0, "box": [.72, .05, .25, .5]},
            {"source": self.wide, "start": 0, "end": 2, "fade": 0, "mute": True, "box": [.05, 5 / 9, .225, .4], "fit": "cover", "focus": [.7, .5]},
            {"image": self.square, "start": .4, "end": 2, "fade": 0, "box": {"from": [.05, .12, .25, .4], "to": [.4, .02, .3, .5], "during": [.6, 1.6]}}]},
            lambda file, lane: boxes[lane])
        for notes in project["notes"], draft["notes"]:
            self.assertIn("The movie shows a part of the picture in overlay 2.", "\n".join(notes))

    def test_a_move_has_a_key_for_each_turn(self):
        rest, turn = [[0, 0, 100, 100]], lambda x: [x, 0, x + 100, 100]
        self.assertEqual(_turns(np.array(rest * 20)), [0])
        path = rest * 5 + [turn(4 * k) for k in range(1, 11)] + [turn(40)] * 5
        self.assertEqual(_turns(np.array(path)), [4, 14])
        self.assertEqual(_turns(np.array(rest * 5 + [turn(40)] * 5)), [4, 5])  # a jump
        curve = np.array([turn(200 * (1 - np.cos(np.pi * k / 60)) / 2) for k in range(61)])
        keys = _turns(curve)
        self.assertLess(len(keys), 20)
        between = np.array([np.interp(range(61), keys, curve[keys, side]) for side in range(4)]).T
        self.assertLessEqual(np.abs(between - curve).max(), .5)
