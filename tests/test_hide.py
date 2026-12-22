"""Faces and areas that an edit hides. A moving red and green tile stands for a face, and Vision's looks say where it is."""
import json
import math
import subprocess
import tempfile
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

from framx import capcheck, export, hide, media, render, timeline
from tests.helpers import IsolatedTestCase, SessionTestCase

CUT, SIDE = 2.0, 60  # s, when the shot changes, and the pixels of the tile in a picture of 640x360


LOOK = hide._look


def place(t):
    """The left and top edge of the tile. It jumps when the shot changes."""
    return (40 + 130 * t, 150) if t < CUT else (430 - 110 * (t - CUT), 60 + 40 * (t - CUT))


def ffmpeg(*args):
    subprocess.run([media.ffmpeg(), "-y", "-v", "error", *map(str, args)], check=True)


def looks(path, start, length, cancel, rate=hide.RATE):
    """What Apple Vision would find in a recording made by `recording`."""
    info = media.probe(path)
    fps, last = info["fps"] or 30, max(0, info["duration"] - 1 / (info["fps"] or 30))
    rows = []
    for i in range(round(length * rate)):
        x, y = place(math.floor(min(start + i / rate, last) * fps + 1e-6) / fps)
        rows.append([[x / 640, y / 360, SIDE / 640, SIDE / 360]])
    return rows, [CUT - start] if start <= CUT < start + length else []


def tile(pixels):
    """How many pixels of the tile each frame shows."""
    r, g, b = (pixels[..., k].astype(int) for k in range(3))
    return ((r - g > 130) & (r - b > 90) | (g - r > 130) & (g - b > 90)).sum((1, 2))


class HideCase(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        people = [{"faces": [[place(k / 4)[0] / 640, .4, .1, .15]], "people": [], "salient": []} for k in range(20)]
        self.look, _ = (self.enterContext(patch) for patch in (mock.patch.object(hide, "_look", side_effect=looks),
                                                               mock.patch("framx.follow.subjects", return_value=people)))

    def recording(self, name="walk.mp4", rate=30, *encoder):
        out, x = self.media_dir / name, f"if(lt(t,{CUT}),40+130*t,430-110*(t-{CUT}))"
        checks = np.indices((SIDE, SIDE)).sum(0) // 6 % 2
        Image.fromarray(np.where(checks[..., None], (255, 0, 0), (0, 255, 0)).astype(np.uint8)).save(self.media_dir / "tile.png")
        ffmpeg("-f", "lavfi", "-i", f"color=0x303848:s=640x360:r={rate}:d=4,drawgrid=w=40:h=40:c=0x506070", "-loop", 1, "-framerate", rate,
               "-t", 4, "-i", self.media_dir / "tile.png", "-filter_complex",
               f"[0]drawbox=x=0:y=0:w=640:h=360:c=0xb0a890:t=fill:enable='gte(t,{CUT}-0.0001)'[a];"
               f"[a][1]overlay=x='{x}':y='if(lt(t,{CUT}),150,60+40*(t-{CUT}))'[v]",
               "-map", "[v]", *(encoder or ("-c:v", "libx264", "-preset", "veryfast", "-crf", 8, "-pix_fmt", "yuv420p")), "-t", 4, out)
        return str(out)

    def frames(self, edit, window=None):
        """What a render draws, as RGB, for all frames or for a range of them."""
        n = timeline.normalize({"captions": False, "fps": 30, **edit})
        first, end = window or (0, n["frames"])
        part, origin = render.picture_window(n, first, end) if window else (n, 0)
        with tempfile.TemporaryDirectory() as tmp:
            inputs, graph = render.graph(part, origin=origin, tmp=tmp)
            drawn = subprocess.run([media.ffmpeg(), "-v", "error", *inputs, "-filter_complex", graph, "-map", "[vout]", "-fps_mode",
                                    "passthrough", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], capture_output=True, cwd=tmp)
        self.assertEqual(drawn.stderr, b"")
        pixels = np.frombuffer(drawn.stdout, np.uint8).reshape(-1, n["size"][1], n["size"][0], 3)[first - origin:]
        self.assertEqual(len(pixels), end - first)
        return pixels

    def over(self, source, **placed):
        """An edit with the recording on top of a plain colour."""
        return {"size": "640x360", "video": [{"color": "#404040", "duration": 2.5}],
                "overlays": [{"source": source, "start": .3, "end": 2.2, "box": [.05, .05, .9, .9], **placed}]}


class TestPicture(HideCase):
    def test_no_frame_shows_a_face(self):
        walk = self.recording()
        shot = lambda **fields: {"video": [{"source": walk, **fields}]}
        cases = {
            "trimmed": shot(**{"in": 1.53, "out": 2.61}), "backwards and fast": shot(reverse=True, speed=3), "slow": shot(speed=.5, **{"in": 1.6, "out": 2.4}),
            "held right after the cut": shot(at=CUT, duration=.5), "followed": {**shot(focus="follow"), "size": "360x640"},
            "two crops": {**shot(focus=[[.3, .5], [.7, .3]]), "size": "360x640"}, "over its own blur": {**shot(fit="blur"), "size": "360x640"},
            "region and push": shot(region=[.05, .1, .7, .8], zoom=[1, 1.5], focus=[.4, .5]), "own filters": shot(filters="hflip,crop=500:300:20:30"),
            "dissolve and card": {"video": [{"source": walk, "in": .2, "out": 1.6}, {"title": "Next", "duration": .6, "background": "blur"},
                                            {"source": walk, "in": 2.4, "out": 3.6, "transition": {"type": "dissolve", "duration": .5}}]},
            "layer": self.over(walk, **{"in": .7}), "layer longer than its file": self.over(walk, **{"in": 3.3}),
            "layer in a loop": self.over(walk, loop=True, **{"in": 2.6}),
            "layer that grows": self.over(walk, box={"from": [0, 0, .5, .5], "to": [0, 0, 1, 1]}, speed=2)}
        for name, edit in cases.items():
            with self.subTest(name):
                self.assertGreater(tile(self.frames(edit)).max(), 100)
                self.assertEqual(tile(self.frames({**edit, "hide": "faces"})).max(), 0)

    def test_the_rest_of_the_picture_keeps_its_values(self):
        encoders = {"walk.mp4": (30,), "deep.mov": (30, "-c:v", "prores_ks", "-pix_fmt", "yuv422p10le"), "other.mp4": ("24000/1001",),
                    "clear.webm": (30, "-c:v", "libvpx-vp9", "-crf", 20, "-b:v", 0, "-cpu-used", 8, "-pix_fmt", "yuva420p")}
        for name, how in encoders.items():
            with self.subTest(name):
                edit = {"video": [{"source": self.recording(name, *how), "in": 1.5, "out": 2.5}]}
                plain, covered = self.frames(edit), self.frames({**edit, "hide": "faces"})
                self.assertEqual(tile(covered).max(), 0)
                down, across = np.mgrid[:360, :640]
                for k, (before, after) in enumerate(zip(plain, covered)):
                    x, y = place(1.5 + k / 30)
                    away = np.hypot(across - x - SIDE / 2, down - y - SIDE / 2) > 100
                    np.testing.assert_array_equal(before[away], after[away])

    def test_a_part_drawn_alone_looks_like_the_same_part_of_the_whole(self):
        edit = {"video": [{"source": self.recording()}], "hide": "faces"}
        whole = self.frames(edit)
        for window in ((58, 63), (90, 100)):  # across the cut in the recording, and so late that the render starts there
            np.testing.assert_allclose(self.frames(edit, window).astype(int), whole[slice(*window)], atol=2)

    def test_an_area_stays_on_its_seconds_of_the_recording(self):
        walk = self.recording()
        whole = {"box": [0, 0, 1, 1], "in": 1, "out": 2}
        shown = lambda edit: (tile(self.frames(edit)) > 0).tolist()
        self.assertEqual(shown({"video": [{"source": walk, "hide": [whole], "out": 3}]}), [True] * 30 + [False] * 30 + [True] * 30)
        self.assertEqual(shown({"video": [{"source": walk, "hide": whole, "in": .5, "out": 1.5}]}), [True] * 15 + [False] * 15)
        self.assertEqual(shown({"video": [{"source": walk, "hide": whole, "in": .5, "out": 1.5, "reverse": True}]}), [False] * 15 + [True] * 15)
        # the lower part of the picture holds the tile in this shot. The upper part keeps its values
        edit = {"video": [{"source": walk, "out": 1}]}
        plain, covered = self.frames(edit), self.frames({"video": [{"source": walk, "out": 1, "hide": [0, .35, 1, .4]}]})
        self.assertEqual(tile(covered).max(), 0)
        np.testing.assert_array_equal(plain[:, :110], covered[:, :110])

    def test_wrong_values_say_what_to_write(self):
        walk = self.recording()
        still = self.media_dir / "tile.png"
        for clip, words in (({"hide": "people"}, 'hide takes "faces" and areas such as'), ({"hide": [[.5, .5, .6, .2]]}, "hide"),
                            ({"hide": [{"box": [0, 0, .5, .5], "start": 1}]}, "seconds of the file"),
                            ({"hide": [{"box": [0, 0, .5, .5], "in": 3, "out": 2}]}, "must end after it starts")):
            with self.subTest(clip), self.assertRaisesRegex(ValueError, words):
                timeline.normalize({"video": [{"source": walk, **clip}]})
        with self.assertRaisesRegex(ValueError, "a picture has no seconds"):
            timeline.normalize({"video": [{"source": walk}, {"image": str(still), "duration": 1, "hide": [{"box": [0, 0, .5, .5], "in": 1}]}]})
        with self.assertRaisesRegex(ValueError, "Give an area on the clip"):
            timeline.normalize({"video": [{"source": walk}], "hide": [[0, 0, .5, .5]]})
        with self.assertRaisesRegex(ValueError, "needs a video or a picture"):
            timeline.normalize({"video": [{"source": walk}, {"title": "Hi", "duration": 1, "hide": "faces"}]})
        for k in range(3):
            Image.open(still).save(self.media_dir / f"frame-{k}.png")
        numbered = {"sequence": {"pattern": str(self.media_dir / "frame-%d.png"), "count": 3, "fps": 3}}
        with self.assertRaisesRegex(ValueError, "looks for faces in videos and pictures"):
            timeline.normalize({"video": [{"source": walk}, numbered], "hide": "faces"})
        n = timeline.normalize({"video": [{**numbered, "hide": []}, {"source": walk}], "hide": "faces"})
        self.assertEqual([c.get("hide") for c in n["video"]], [None, {"faces": True, "areas": []}])


class TestFinding(HideCase):
    def test_a_file_is_looked_at_once(self):
        walk, done = self.recording(), []
        edit = {"video": [{"source": walk, "in": .5, "out": 1.5}, {"source": walk, "in": 2, "out": 3}], "hide": "faces"}
        self.assertTrue(hide.find(timeline.normalize(edit), done.append))
        self.assertEqual((self.look.call_count, done), (1, [.5, 1]))
        self.assertTrue(hide.find(timeline.normalize({**edit, "video": [{"source": walk, "speed": 2}]})))
        self.assertEqual(self.look.call_count, 1)
        self.assertFalse(hide.find(timeline.normalize({"video": [{"source": walk}]})))
        self.recording()  # another recording under the same name
        hide.find(timeline.normalize(edit))
        self.assertEqual(self.look.call_count, 2)

    def test_a_face_is_followed_through_a_gap_but_not_into_the_next_shot(self):
        box = lambda x: [[x, .4, .1, .15]]
        rows = [[]] * 10 + [box(.1 + .02 * k) if k not in (5, 6, 7) else [] for k in range(12)] + [box(.7)] * 5 + [[]] * 23
        with mock.patch.object(hide, "_look", return_value=(rows, [2.2])):
            first, second = sorted(hide.faces(self.recording(), 0, 4), key=lambda face: face[0])
        self.assertEqual([round(t, 3) for t in first[:2]], [.7, 2.2])  # a little early, and up to the cut
        self.assertEqual([round(t, 3) for t in second[:2]], [2.2, 2.9])
        times, edges = first[2:]
        self.assertAlmostEqual(np.interp(1.6, times, edges[0]) + .05, .1 + .02 * 6 + .05, delta=.04)  # where nothing was found

    def test_the_helper_reads_a_movie_and_its_cuts(self):
        try:
            rows, cuts = LOOK(self.recording(), 0, 5, None)
        except RuntimeError as error:
            if "xcode-select" not in str(error):
                raise
            self.skipTest("no Swift compiler on this Mac")
        self.assertEqual((len(rows), [face for row in rows for face in row]), (50, []))
        self.assertEqual([round(t, 2) for t in cuts], [CUT])

    def test_a_face_that_still_shows_is_named(self):
        walk = self.recording()
        n = timeline.normalize({"video": [{"source": walk, "out": 2}, {"source": walk, "out": 2, "hide": []}, {"source": walk}], "hide": "faces"})
        rows = [[]] * 16
        for k in (1, 5, 9, 10):  # half seconds of the movie. The second shot shows its faces on purpose
            rows[k] = [[.5, .5, .02, .03]]
        found = lambda path, start, length, cancel, rate: (rows[round(start * rate):round((start + length) * rate)], [])
        with mock.patch.object(hide, "_look", side_effect=found):
            self.assertEqual(hide.left("movie.mp4", n), [(.5, 1), (4.5, 5.5)])
            self.assertEqual(hide.left("movie.mp4", n, checked=[(0, 60)]), [(4.5, 5.5)])
            [problem] = capcheck.faces_left("movie.mp4", n, checked=[(60, 240)])
        self.assertEqual((problem["kind"], problem["at"], problem["end"]), ("face_shows", .5, 1))
        self.assertEqual(hide.left("movie.mp4", timeline.normalize({"video": [{"source": walk}]})), [])


class TestEdits(SessionTestCase, HideCase):
    def picture(self, movie):
        """The frames of a finished movie."""
        info = media.probe(movie)
        raw = subprocess.run([media.ffmpeg(), "-v", "error", "-i", movie, "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], capture_output=True, check=True)
        return np.frombuffer(raw.stdout, np.uint8).reshape(-1, info["height"], info["width"], 3)

    def test_a_chat_edit_keeps_faces_hidden_until_it_shows_them(self):
        walk = self.recording()
        with mock.patch.object(hide, "left", return_value=[]):
            made, _ = self.edit("a.mp4", video=walk, hide="faces", captions=False)
            self.assertIn("Faces are blurred in video clip 1.", " ".join(made["notes"]))
            self.assertEqual(tile(self.picture(made["output"])).max(), 0)
            cut, _ = self.edit("b.mp4", video=made["output"], cuts=[[1, 3]], overlays={"source": walk, "start": .5, "end": 1})
            self.assertNotIn("blurred", " ".join(cut["notes"]))  # said once
            self.assertEqual(tile(self.picture(cut["output"])).max(), 0)
            self.studio(cut["output"], clips=[{"i": 0, "in": 1.5, "out": 3}])
            self.assertEqual(tile(self.picture(cut["output"])).tolist(), [0] * 45)
            titled, _ = self.edit("c.mp4", video=made["output"], add_text={"text": "Hi", "end": .5})
            self.assertEqual(titled["copied_frames"][1], 120)  # the blurred frames after the title are the same ones
            shown, _ = self.edit("d.mp4", video=made["output"], hide=[])
        self.assertGreater(tile(self.picture(shown["output"])).min(), 100)
        self.assertEqual([row["path"] for row in shown["edits"]], ["/hide"])

    def test_an_area_goes_on_its_shot(self):
        walk = self.recording()
        made, _ = self.edit("a.mp4", timeline={"video": [{"source": walk, "out": 1}], "captions": False})
        area = {"box": [0, .35, 1, .4]}
        covered, _ = self.edit("b.mp4", video=made["output"], version=made["version"], replace={"/video/0/hide": [area]})
        self.assertEqual(tile(self.picture(covered["output"])).max(), 0)
        self.assertEqual(covered["check"].get("findings"), None)  # it hides no faces, so none are looked for
        self.look.assert_not_called()

    def test_a_visible_face_and_an_export_are_named(self):
        walk = self.recording()
        with mock.patch.object(hide, "left", return_value=[(1, 1.5)]):
            made, text = self.edit("a.mp4", video=walk, hide="faces", captions=False)
        self.assertEqual((made["status"], made["check"]["findings"][0]["kind"]), ("needs_review", "face_shows"))
        self.assertIn("1.0-1.5 s", text)
        record = json.loads(render.record_path(Path(made["output"])).read_text())
        notes = export.notes_for(record["timeline"], None, [], req=record["request"])
        self.assertTrue([note for note in notes if note.startswith("WARNING: the faces and areas") and "(clip 1)" in note], notes)

    def test_studio_hides_in_one_shot_or_in_all(self):
        walk, faces, shown = self.recording(), {"faces": True, "areas": []}, {"faces": False, "areas": []}
        area = {"faces": False, "areas": [[0, .35, 1, .4, .5, None]]}
        made, _ = self.edit("a.mp4", timeline={"captions": False, "video": [{"source": walk, "out": 1}, {"source": walk, "in": 2, "out": 3}],
                                               "overlays": [{"source": walk, "start": .2, "end": .8, "box": [0, 0, .3, .3]}]})
        movie = made["output"]

        def save(first, second, over):
            rows = [{} if hidden is None else {"hide": hidden} for hidden in (first, second, over)]
            saved = self.studio(movie, clips=[{"i": 0, **rows[0]}, {"i": 1, **rows[1]}], overlays=[{"i": 0, "start": .2, "end": .8, **rows[2]}])
            request = json.loads(render.record_path(Path(movie)).read_text())["request"]
            return saved, [request.get("hide"), *(item.get("hide") for item in [*request["video"], *request["overlays"]])]

        with mock.patch.object(hide, "left", return_value=[]):
            self.assertEqual(save(area, None, None)[1], [None, [{"box": [0, .35, 1, .4], "in": .5}], None, None])
            pixels = tile(self.picture(movie))
            self.assertGreater(pixels[:15].min(), 1000)  # the whole tile
            self.assertLess(pixels[15:30].max(), 500)    # only the small one in the layer
            self.assertEqual(save(None, faces, None)[1], [None, [{"box": [0, .35, 1, .4], "in": .5}], ["faces"], None])
            # Once every picture hides its faces the edit says so for all of it, also for what comes later.
            self.assertEqual(save({**area, "faces": True}, None, faces)[1], ["faces", [{"box": [0, .35, 1, .4], "in": .5}], None, None])
            self.assertEqual(tile(self.picture(movie)).max(), 0)
            self.assertTrue(self.page(movie)["hide_faces"])
            self.assertEqual(save(None, shown, None)[1], [None, ["faces", {"box": [0, .35, 1, .4], "in": .5}], None, ["faces"]])
        with mock.patch.object(hide, "left", return_value=[(.5, 1)]):
            saved, _ = save(None, faces, None)
        self.assertEqual([(x["kind"], x["at"], x["end"]) for x in saved["problems"]], [("face_shows", .5, 1)])

    def test_a_frame_sequence_keeps_its_own_areas_when_all_faces_are_hidden(self):
        request = {"hide": "faces", "video": [{"source": "a.mp4"}, {"sequence": "shot", "hide": [[0, 0, .5, .5]]}, {"title": "End"}],
                   "overlays": [{"text": "Hi"}, {"image": "a.png", "hide": []}]}
        faces, area = {"faces": True, "areas": []}, {"faces": False, "areas": [[.1, .1, .2, .2, None, None]]}
        change = lambda video, overlays: hide.changed(request, {"video": video, "overlays": overlays})
        self.assertEqual(change([None, area, None], [None, faces]), {**request, "video": [
            request["video"][0], {"sequence": "shot", "hide": [{"box": [.1, .1, .2, .2]}]}, {"title": "End"}],
            "overlays": [{"text": "Hi"}, {"image": "a.png"}]})
        self.assertEqual(change([None, {**area, "areas": []}, None], [None, None]), {"video": [
            {"source": "a.mp4", "hide": ["faces"]}, {"sequence": "shot"}, {"title": "End"}], "overlays": [{"text": "Hi"}, {"image": "a.png"}]})

    def test_another_take_stays_hidden(self):
        walk, other = self.recording(), self.recording("other.mp4")
        clip = {"source": walk, "out": 2, "hide": ["faces", {"box": [0, 0, .2, .2]}]}
        swapped = lambda take: timeline.audition_plan({"video": [{**clip, "alternative": take}]}, 0)["request"]["video"][0]["hide"]
        self.assertEqual(swapped({"source": other, "in": 0, "out": 2}), "faces")  # the area is a place in the first recording
        self.assertEqual(swapped({"source": walk, "in": 1, "out": 3}), clip["hide"])
