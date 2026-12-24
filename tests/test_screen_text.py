"""Captions keep clear of text that is already in the picture. A finder of white letters stands in for Apple Vision."""
import json
import subprocess
from unittest import mock

import numpy as np
from PIL import Image

from framx import captioning, media, review, screen_text, timeline, timeline_checks
from tests.helpers import IsolatedTestCase, SessionTestCase, ass

LINES = [{"start": a, "end": b, "text": text} for a, b, text in
         ((.2, 1.4, "First line"), (2.2, 3.3, "Second line"), (3.4, 4.6, "Third line"), (6, 7.4, "Fourth line"))]


def white_letters(what, files, cancel=None):
    """The box around the white letters in each picture, as level ones, and no faces."""
    out = []
    for file in files:
        white = np.asarray(Image.open(file).convert("L")) > 200
        rows, columns = np.flatnonzero(white.any(1)), np.flatnonzero(white.any(0))
        h, w = white.shape
        out.append([] if what == "faces" or not len(rows) else
                   [[columns[0] / w, rows[0] / h, (columns[-1] + 1 - columns[0]) / w, (rows[-1] + 1 - rows[0]) / h, 1]])
    return out


class NamePlate(SessionTestCase):
    """Eight seconds of moving colour. A name stands where captions usually go, from 2 to 5 s."""

    def setUp(self):
        super().setUp()
        self.clip = self.media_dir / "clip.mp4"
        (self.media_dir / "name.ass").write_text(ass(640, 360, [r"Dialogue: 0,0:00:02.00,0:00:05.00,Caption,,0,0,0,,Marina Oduya, harbor pilot"]))
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "gradients=s=640x360:r=25:d=8:c0=0x103050:c1=0x704020:speed=.03",
                        "-vf", "subtitles=filename=name.ass", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "12", "-pix_fmt", "yuv420p",
                        self.clip.name], cwd=self.media_dir, check=True)
        self.find = self.enterContext(mock.patch.object(screen_text, "_find", side_effect=white_letters))

    def added(self, movie, at):
        """The rows of a frame, as shares of its height, where the movie shows letters that the footage does not have."""
        pictures = [subprocess.run([media.ffmpeg(), "-v", "error", "-ss", str(at), "-i", str(path), "-frames:v", "1", "-f", "rawvideo",
                                    "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout for path in (movie, self.clip)]
        ours, footage = (np.frombuffer(raw, np.uint8).reshape(360, 640).astype(int) for raw in pictures)
        rows = np.flatnonzero((abs(ours - footage) > 60).sum(1) > 2)
        return rows[0] / 360, (rows[-1] + 1) / 360

    def test_lines_over_a_name_go_above_it_and_come_back(self):
        movie, told = self.edit("talk.mp4", video=str(self.clip), subtitles=LINES)
        [[start, end, low]] = places = review.record(movie["output"])["timeline"]["caption_places"]
        self.assertEqual((start, end), (2.2, 4.6))
        self.assertIn("Captions at 2.2-4.6 s keep clear of text", told)
        name = white_letters("text", [self.frame(3)])[0][0]
        self.assertLess(low, name[1])
        for at in (1, 7):
            self.assertAlmostEqual(self.added(movie["output"], at)[1], .88, delta=.03)
        for at in (2.6, 4):
            top, bottom = self.added(movie["output"], at)
            self.assertLess(bottom, name[1])
            self.assertGreater(top, .6)
        self.assertEqual(self.page(movie["output"])["caption_look"]["places"], places)

        base = {"base": movie["output"], "version": movie["version"]}
        with self.subTest("another word leaves the other lines, and their frames, alone"):
            again = self.edit("again.mp4", **base, replace={"/subtitles/3/text": "Last line"})[0]
            self.assertEqual(again["copied_frames"], [0, 150])
            self.assertEqual(review.record(again["output"])["timeline"]["caption_places"], places)
        with self.subTest("a place the user names is kept, and the check says what it covers"):
            named = self.edit("named.mp4", **base, caption_style={"position": .88})[0]
            self.assertEqual(named["status"], "needs_review")
            self.assertIn("they lie over text that is already in the picture at 2.2-4.6 s: leave out caption_style position", named["notes"][0])
            self.assertAlmostEqual(self.added(named["output"], 3.8)[1], .88, delta=.03)
            self.assertEqual(self.page(named["output"])["caption_look"]["places"], [])

    def frame(self, at):
        picture = self.root / "frame.png"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-ss", str(at), "-i", str(self.clip), "-frames:v", "1", str(picture)], check=True)
        return picture

    def test_footage_is_read_once_and_only_where_something_new_stands_still(self):
        def seen(*wanted):
            """The lines in these stretches, how many pictures were read for them and how often the file was decoded."""
            self.find.reset_mock()
            with mock.patch.object(screen_text, "_looks", wraps=screen_text._looks) as looks:
                found = screen_text.seen([(self.clip, *stretch) for stretch in wanted])
            return [lines for lines, _ in found], sum(len(call.args[1]) for call in self.find.call_args_list if call.args[0] == "text"), looks.call_count
        low = .6, .9
        self.assertEqual(seen((0, 8, (0, .5))), ([[]], 0, 1))  # the name is not in this part
        (early, late), read, decoded = seen((1, 3, low), (3, 8, low))
        self.assertGreater(read, 0)
        self.assertEqual(decoded, 1)
        for lines, until in ((early, 4), (late, 5)):  # blocks of two seconds make one line again
            [[start, end, *_]] = lines
            self.assertAlmostEqual(start, 2, delta=.51)
            self.assertAlmostEqual(end, until, delta=.51)
        self.assertEqual(seen((0, 8, screen_text.WHOLE))[1:], (0, 0))  # with text there, all of the picture was read

    def test_a_movie_from_before_keeps_its_captions_where_they_were(self):
        with mock.patch.object(screen_text, "places", side_effect=RuntimeError("no compiler")):  # as framx rendered it then
            movie = self.edit("old.mp4", video=str(self.clip), subtitles=LINES)[0]
        self.assertNotIn("caption_places", review.record(movie["output"])["timeline"])
        self.assertAlmostEqual(self.added(movie["output"], 3)[1], .88, delta=.03)
        base = {"base": movie["output"], "version": movie["version"]}
        again = self.edit("again.mp4", **base, replace={"/subtitles/3/text": "Last line"})[0]
        self.assertEqual(again["copied_frames"], [0, 150])
        self.assertNotIn("caption_places", review.record(again["output"])["timeline"])
        styled = self.edit("styled.mp4", **base, caption_style={"preset": "bold-box"})[0]  # these captions are drawn anew
        self.assertEqual(len(review.record(styled["output"])["timeline"]["caption_places"]), 1)


class Reading(IsolatedTestCase):

    def test_apple_vision_finds_a_title(self):
        (self.root / "title.ass").write_text(ass(960, 540, [r"Dialogue: 0,0:00:00.00,0:00:05.00,Caption,,0,0,0,,{\fs44}Marina Oduya, harbor pilot"]))
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=0x305070:s=960x540", "-vf", "subtitles=filename=title.ass",
                        "-frames:v", "1", "title.png"], cwd=self.root, check=True)
        [(lines, faces)] = screen_text.seen([(self.root / "title.png", 0, 1, screen_text.WHOLE)])
        self.assertFalse(faces)
        want = white_letters("text", [self.root / "title.png"])[0][0]
        self.assertEqual(len(lines), 1)
        for ours, letters in zip(lines[0][2], (want[0], want[1], want[0] + want[2], want[1] + want[3])):
            self.assertAlmostEqual(ours, letters, delta=.03)
        Image.open(self.root / "title.png").rotate(6, fillcolor=(48, 80, 112)).save(self.root / "sign.png")
        [(tilted, _)] = screen_text.seen([(self.root / "sign.png", 0, 1, screen_text.WHOLE)])
        self.assertEqual([[line[5] for line in found] for found in (lines, tilted)], [[True], [False]])


class Places(IsolatedTestCase):
    """Where captions go when the frame shows this text and these faces."""

    def places(self, texts, faces=(), size="1920x1080", lines=LINES, **more):
        n = timeline.normalize({"size": size, "fps": 30, "video": [{"color": "#000000", "duration": 12}], "subtitles": lines, **more})
        w, h = n["size"]
        rows = [[[a, b, [x0 * w, y0 * h, x1 * w, y1 * h]] for a, b, (x0, y0, x1, y1) in found] for found in (texts, faces)]
        with mock.patch.object(screen_text, "_in_frame", return_value=rows):
            n["caption_places"] = screen_text.places(n, [], captioning.caption_look(n))
        return n

    def test_which_place(self):
        name = [2, 5, (.3, .8, .7, .9)]
        for what, texts, more, want in (
                ("nothing to clear", [], {}, []),
                ("text beside the captions", [[2, 5, (.02, .8, .2, .9)]], {}, []),
                ("a name", [name], {}, [[2.2, 4.6, .78]]),
                ("a flash too short to read", [[2.2, 2.3, name[2]]], {}, []),
                ("a name with a line above it", [name, [2, 5, (.3, .7, .7, .76)]], {}, [[2.2, 4.6, .68]]),
                ("a line low in the frame", [[2, 5, (.3, .77, .7, .84)]], {}, [[2.2, 4.6, .94]]),
                ("text all over", [[0, 12, (0, 0, 1, 1)]], {}, [[.2, 7.4, None]]),
                ("a title of the movie above the name", [name], {"overlays": [{"text": "Harbor pilots", "start": 2, "end": 5, "position": [.5, .73]}]},
                 [[2.2, 4.6, .67]]),
                ("lines close together move as one", [name, [6, 8, name[2]]], {}, [[2.2, 7.4, .78]]),
                ("a phone's buttons", [[2, 5, (.2, .68, .8, .74)]], {"size": "1080x1920"}, [[2.2, 4.6, .66]])):
            with self.subTest(what):
                self.assertEqual(self.places(texts, **more)["caption_places"], want)

    def test_faces_and_a_place_of_the_users_own(self):
        name = [2, 5, (.3, .845, .7, .85)]
        self.assertEqual(self.places([name])["caption_places"], [[2.2, 4.6, .82]])
        self.assertEqual(self.places([name], [[2, 5, (.4, .55, .6, .82)]])["caption_places"], [[2.2, 4.6, .95]])
        name = [2, 5, (.3, .8, .7, .9)]
        own = self.places([name], caption_style={"position": .88})
        self.assertEqual(own["caption_places"], [[2.2, 4.6, None]])
        [found] = timeline_checks.caption_place(own, [], captioning.caption_look(own))
        self.assertEqual((found["at"], found["end"], found["facts"]), (2.2, 4.6, {"by": "picture"}))
        self.assertIn("leave out caption_style position", found["detail"])
        self.assertFalse(self.places([name], caption_style={"position": .5})["caption_places"])

    def test_every_style_draws_the_line_there(self):
        words = [{"w": w, "s": s, "e": s + .4} for w, s in (("Good", .5), ("morning", 1), ("Good", 5), ("night", 5.5))]
        for preset in ("clean", "karaoke-highlight", "word-pop", "bilingual-stack", "bold-box"):
            with self.subTest(preset):
                n = timeline.normalize({"size": "1920x1080", "fps": 30, "video": [{"color": "#000000", "duration": 12}], "caption_words": words,
                                        "caption_style": {"preset": preset}, "subtitles": [{"start": .5, "end": 1.4, "text": "早上好"}]
                                        if preset == "bilingual-stack" else []})
                cues, look = captioning.caption_cues(n, [])
                drawn = []
                for n["caption_places"] in ([], [[0, 3, .5]]):
                    drawn.append([json.dumps(line) for line in captioning.script(n, cues, look).splitlines() if line.startswith("Dialogue")])
                early = [k for k, line in enumerate(drawn[0]) if "0:00:0" in line and float(line.split(",")[1].split(":")[-1]) < 3]
                self.assertTrue(early and len(early) < len(drawn[0]))
                for k, (usual, moved) in enumerate(zip(*drawn)):
                    self.assertEqual(usual != moved, k in early)
                    if k in early:
                        self.assertRegex(moved, r"540|\\pos\(960,\d+\)")


if __name__ == "__main__":
    import unittest
    unittest.main()
