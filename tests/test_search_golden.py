"""Golden replies of ordinary search and shots: the exact text an agent reads, and the number and size of the
contact sheets, on small clips with a written index. A change to search or shots that alters one of these replies
must change its expected text here on purpose. Paths in the test's temporary folder read as <root>."""
import asyncio
import base64
import json
import subprocess
import sys
import unittest
from unittest import mock

import cv2
import numpy as np
from mcp import Client

from framx import edit, media, motion, server, visual
from tests.helpers import IsolatedTestCase, make_index, make_music, make_video


def word(w, s, e, p=0.95):
    """A word as the index keeps it: Whisper's times, its sound's edges, the quiet point after it, and Whisper's
    confidence."""
    return {"w": w, "s": s, "e": e, "on": round(s - 0.02, 2), "off": round(e + 0.04, 2), "cut_after": round(e + 0.05, 2),
            "cut_db": -60.0, "p": p}


WORDS = [word("Hello", 0.30, 0.55), word("world.", 0.68, 1.05), word("Build", 1.70, 1.95), word("fast.", 2.10, 2.50),
         word("Cut", 2.70, 2.85), word("the", 2.88, 2.95),
         word("slow", 3.00, 3.25, p=0.25),  # unsure: the transcript marks it (?), search does not
         word("parts", 3.30, 3.55), word("fast.", 3.60, 3.85)]
SHOTS = [  # as index_video keeps them, with what Vision saw in each shot's middle picture
    {"i": 0, "s": 0.0, "e": 1.5, "tags": {"labels": ["people", "adult", "clothing", "suit", "podium"], "text": "",
                                          "people": 2, "faces": 1}},
    {"i": 1, "s": 1.5, "e": 2.8, "tags": {"labels": ["document"], "text": "BUILD FAST / Ship every week", "people": 0,
                                          "faces": 0}},
    {"i": 2, "s": 2.8, "e": 4.0, "tags": {"labels": [], "text": "", "people": 0, "faces": 0}},
]
OTHER = [word("Fast", 0.40, 0.70), word("feedback", 0.75, 1.20), word("wins.", 1.25, 1.50),
         word("Ship", 2.00, 2.25), word("it.", 2.30, 2.60)]
CHINESE = [word("我们", 0.30, 0.55), word("今天", 0.55, 0.80), word("剪辑", 0.85, 1.20), word("视频。", 1.20, 1.60),
           word("节奏", 2.00, 2.30), word("要", 2.30, 2.45), word("快。", 2.45, 2.80)]
SIGN = ("TRAILHEAD / Summit 4.2 km / Lake 1.5 km / Stay on the marked path / No fires beyond this point / "
        "Pack out what you pack in")
BROLL = [  # a clip without speech, every shot tagged "outdoor"
    {"i": 0, "s": 0.0, "e": 0.8, "tags": {"labels": ["outdoor", "sky", "mountain", "snow", "landscape"], "text": "",
                                          "people": 0, "faces": 0}},
    {"i": 1, "s": 0.8, "e": 1.4, "tags": {"labels": ["outdoor", "people", "adult"], "text": "", "people": 1, "faces": 1}},
    {"i": 2, "s": 1.4, "e": 1.7, "tags": {"labels": ["outdoor"], "text": "", "people": 0, "faces": 0}},
    {"i": 3, "s": 1.7, "e": 2.6, "tags": {"labels": ["outdoor", "sign"], "text": SIGN, "people": 0, "faces": 0}},
    {"i": 4, "s": 2.6, "e": 3.3, "tags": {"labels": ["outdoor", "people", "crowd"], "text": "", "people": 12,
                                          "faces": 3}},
    {"i": 5, "s": 3.3, "e": 4.0, "tags": {"labels": ["outdoor", "water"], "text": "", "people": 0, "faces": 0}},
]
MEASURED = [  # BROLL's measurements, one of each kind of camera, sharpness and exposure the listing puts in words
    {"i": 0, "peak": None, "action": 0.01, "pan": 0.0, "shake": 0.0001, "sharpness": 950.0, "luma": 0.62, "black": 0.0,
     "white": 0.02, "tint": [-0.031, -0.004], "rank": 1},
    {"i": 1, "peak": 1.1, "action": 0.2, "pan": 0.137, "shake": 0.0042, "sharpness": 410.0, "luma": 0.12, "black": 0.25,
     "white": 0.0, "tint": [0.05, -0.01], "rank": 3},
    {"i": 2, "peak": None, "action": 0.0, "pan": None, "shake": None, "sharpness": None, "luma": 0.5, "black": 0.0,
     "white": 0.0, "tint": [0.0, 0.0]},  # too short to tell its camera, and without a sharpness frame
    {"i": 3, "peak": None, "action": 0.02, "pan": 0.06, "shake": 0.0003, "sharpness": 120.0, "luma": 0.86, "black": 0.0,
     "white": 0.1, "tint": [-0.02, 0.04], "rank": 5},
    {"i": 4, "peak": 2.9, "action": 0.3, "pan": 0.049, "shake": 0.0019, "sharpness": 300.0, "luma": 0.45, "black": 0.0,
     "white": 0.0, "tint": [0.03, 0.02], "rank": 4},
    {"i": 5, "peak": None, "action": 0.0, "pan": 0.0, "shake": 0.0, "sharpness": 600.0, "luma": 0.4, "black": 0.0,
     "white": 0.0, "tint": [0.0, 0.0], "rank": 2},
]

MATCHED = "shots whose picture matches (Vision's tags and text on screen):"
BUILD_FAST_CONTEXT = "\n".join([
    "[1.70-2.50] Build fast.",
    "    +1 [2.70-3.85] Cut the slow parts fast.",
    "[2.70-3.85] Cut the slow parts fast.",
    "",
    MATCHED,
    'shot 1 [1.50-2.80]: document; text "BUILD FAST / Ship every week"',
])


def clip(path, words=None, shots=None):
    """A 4 s clip at 160x120 and 15 fps, indexed with these words and shots unless words is None."""
    make_video(path, duration=4.0, size="160x120", fps=15)
    if words is not None:
        make_index(path, words, shots)
    return path


def size(jpeg: bytes) -> tuple[int, int]:
    h, w = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_GRAYSCALE).shape
    return w, h


class TestGoldenReplies(IsolatedTestCase):

    def setUp(self):
        super().setUp()
        # Ordinary search: without the optional extra visual, also where it is installed.
        self.enterContext(mock.patch.object(visual, "available", return_value=False))

    def call(self, tool, **args):
        async def run():
            async with Client(server.mcp) as client:
                return await client.call_tool(tool, args)
        return asyncio.run(run())

    def search(self, video, query, **args) -> str:
        """The search tool's reply, which is the text the command line's search prints."""
        text = server.search(str(video), query, **args)
        result = self.call("search", video=str(video), query=query, **args)
        self.assertFalse(result.is_error, result.content)
        self.assertEqual([c.type for c in result.content], ["text"])
        self.assertEqual(result.content[0].text, text)
        return text

    def shots(self, video, **args) -> tuple[str, list[tuple[int, int]]]:
        """The shots tool's reply: its text, and the width and height of each contact sheet."""
        text, *sheets = server.shots(str(video), **args)
        result = self.call("shots", video=str(video), **args)
        self.assertFalse(result.is_error, result.content)
        self.assertEqual([(c.type, getattr(c, "mime_type", None)) for c in result.content],
                         [("text", None)] + [("image", "image/jpeg")] * len(sheets))
        self.assertEqual(result.content[0].text, text)
        sizes = [size(s.data) for s in sheets]
        self.assertEqual([size(base64.b64decode(c.data)) for c in result.content[1:]], sizes)
        return text, sizes

    def test_search_in_one_video(self):
        talk = clip(self.media_dir / "talk.mp4", WORDS, SHOTS)
        for query, args, want in [
            ("build fast", {}, "\n".join([
                "[1.70-2.50] Build fast.",
                "[2.70-3.85] Cut the slow parts fast.",
                "",
                MATCHED,
                'shot 1 [1.50-2.80]: document; text "BUILD FAST / Ship every week"',
            ])),
            ("build fast", {"top": 1}, "\n".join([
                "[1.70-2.50] Build fast.",
                "",
                MATCHED,
                'shot 1 [1.50-2.80]: document; text "BUILD FAST / Ship every week"',
            ])),
            ("build fast", {"context": 1}, BUILD_FAST_CONTEXT),
            ("hello", {"context": 2}, "\n".join([
                "[0.30-1.05] Hello world.",
                "    +1 [1.70-2.50] Build fast.",
                "    +2 [2.70-3.85] Cut the slow parts fast.",
            ])),
            ("people", {}, "\n".join([  # a label, and no sentence
                MATCHED,
                "shot 0 [0.00-1.50]: people, adult, clothing, suit; 2 people",
            ])),
            ("podium", {}, "\n".join([  # a label past the four shown
                MATCHED,
                "shot 0 [0.00-1.50]: people, adult, clothing, suit; 2 people",
            ])),
            ("ship", {}, "\n".join([  # text on screen
                MATCHED,
                'shot 1 [1.50-2.80]: document; text "BUILD FAST / Ship every week"',
            ])),
            ("nothing like this", {}, "no matching sentence or shot"),
        ]:
            with self.subTest(query=query, **args):
                self.assertEqual(self.search(talk, query, **args), want)

    def test_search_finds_the_shots_of_a_clip_without_speech_by_their_tags(self):
        broll = clip(self.media_dir / "broll.mp4", [], BROLL)
        for query, want in [
            ("outdoor", "\n".join([  # every shot: the first five
                MATCHED,
                "shot 0 [0.00-0.80]: outdoor, sky, mountain, snow",
                "shot 1 [0.80-1.40]: outdoor, people, adult; 1 person",
                "shot 2 [1.40-1.70]: outdoor",
                'shot 3 [1.70-2.60]: outdoor, sign; text "TRAILHEAD / Summit 4.2 km / Lake 1.5 km / Stay on the marked '
                'path / No fires beyond this point / Pack out what you pack "',
                "shot 4 [2.60-3.30]: outdoor, people, crowd; 12 people",
            ])),
            ("people crowd", "\n".join([
                MATCHED,
                "shot 4 [2.60-3.30]: outdoor, people, crowd; 12 people",
                "shot 1 [0.80-1.40]: outdoor, people, adult; 1 person",
            ])),
            ("summit", "\n".join([
                MATCHED,
                'shot 3 [1.70-2.60]: outdoor, sign; text "TRAILHEAD / Summit 4.2 km / Lake 1.5 km / Stay on the marked '
                'path / No fires beyond this point / Pack out what you pack "',
            ])),
        ]:
            with self.subTest(query=query):
                self.assertEqual(self.search(broll, query), want)

    def test_search_chinese_by_pairs_of_characters(self):
        chat = clip(self.media_dir / "chat.mp4", CHINESE)
        for query, want in [("剪辑视频", "[0.30-1.60] 我们今天剪辑视频。"), ("快", "[2.00-2.80] 节奏要快。")]:
            with self.subTest(query=query):
                self.assertEqual(self.search(chat, query), want)

    def test_search_a_folder_names_the_files_it_did_not_search(self):
        folder = self.media_dir
        clip(folder / "a.mp4", WORDS, SHOTS)
        clip(folder / "b.mp4", OTHER)
        (folder / "c.mp4").write_bytes((folder / "a.mp4").read_bytes())  # not indexed
        make_music(folder / "d.wav", duration=0.5)
        (folder / "._a.mp4").write_bytes(b"\x00\x05\x16\x07")  # macOS metadata, hidden
        (folder / "notes.txt").write_text("selects")
        (folder / "photo.png").write_bytes(cv2.imencode(".png", np.zeros((8, 8, 3), np.uint8))[1].tobytes())
        (folder / "sub").mkdir()
        clip(folder / "sub" / "e.mp4", WORDS)  # in a subfolder: not searched
        for query, want in [
            ("fast", "\n".join([
                "a.mp4:",
                "[1.70-2.50] Build fast.",
                "[2.70-3.85] Cut the slow parts fast.",
                "",
                MATCHED,
                'shot 1 [1.50-2.80]: document; text "BUILD FAST / Ship every week"',
                "",
                "b.mp4:",
                "[0.40-1.50] Fast feedback wins.",
                "",
                "not indexed, so not searched: c.mp4, d.wav",
            ])),
            ("ship", "\n".join([
                "a.mp4:",
                MATCHED,
                'shot 1 [1.50-2.80]: document; text "BUILD FAST / Ship every week"',
                "",
                "b.mp4:",
                "[2.00-2.60] Ship it.",
                "",
                "not indexed, so not searched: c.mp4, d.wav",
            ])),
            ("feedback", "\n".join([
                "b.mp4:",
                "[0.40-1.50] Fast feedback wins.",
                "",
                "not indexed, so not searched: c.mp4, d.wav",
            ])),
            ("nothing like this", "\n".join([
                "no matching sentence or shot",
                "",
                "not indexed, so not searched: c.mp4, d.wav",
            ])),
        ]:
            with self.subTest(query=query):
                self.assertEqual(self.search(folder, query), want)
        for k in range(1, 21):
            (folder / f"take{k:02d}.wav").write_bytes((folder / "d.wav").read_bytes())
        self.assertEqual(self.search(folder, "feedback"), "\n".join([
            "b.mp4:",
            "[0.40-1.50] Fast feedback wins.",
            "",
            "not indexed, so not searched: c.mp4, d.wav, take01.wav, take02.wav, take03.wav, take04.wav, take05.wav, "
            "take06.wav, take07.wav, take08.wav, take09.wav, take10.wav, take11.wav, take12.wav, take13.wav, take14.wav, "
            "take15.wav, take16.wav, take17.wav, take18.wav and 2 more",
        ]))

    @unittest.skipIf(visual.available(), "the command line would add the shots that look like the query")
    def test_the_command_line_prints_the_same_reply(self):
        talk = clip(self.media_dir / "talk.mp4", WORDS, SHOTS)
        run = subprocess.run([sys.executable, "-m", "framx", "search", str(talk), "build fast", "--context", "1"],
                             capture_output=True, text=True, check=True)
        self.assertEqual(run.stdout, BUILD_FAST_CONTEXT + "\n")

    def test_search_before_indexing_says_what_to_index(self):
        new = clip(self.media_dir / "new.mp4")
        for path, want in [
            (new, "Error executing tool search: <root>/media/new.mp4 is not indexed yet: index it first (index_video, "
                  "or framx index)"),
            (self.media_dir, "Error executing tool search: <root>/media: nothing in it is indexed yet: index its videos "
                             "first (index_video, or framx index)"),
        ]:
            with self.subTest(path=path.name):
                result = self.call("search", video=str(path), query="build fast")
                self.assertTrue(result.is_error)
                self.assertEqual([c.type for c in result.content], ["text"])
                self.assertEqual(result.content[0].text.replace(str(self.root), "<root>"), want)

    def test_shots_of_an_indexed_video_measured_on_first_use(self):
        talk = clip(self.media_dir / "talk.mp4", WORDS, SHOTS)
        self.assertFalse((edit.index_dir(talk) / "motion.json").exists())
        for args, want in [
            ({}, ("\n".join([
                "talk.mp4: 3 shots (number, start-end, length):",
                "1. 0.00-1.50 1.5 s [steady, cool tint]: people, adult, clothing, suit; 2 people",
                '2. 1.50-2.80 1.3 s [steady, cool tint]: document; text "BUILD FAST / Ship every week"',
                "3. 2.80-4.00 1.2 s [steady, cool tint]: ",  # tagged, with nothing seen
            ]), [(960, 240)])),
            ({"start": 1.6, "end": 3.0}, ("\n".join([
                "talk.mp4: 2 shots (number, start-end, length):",
                '2. 1.50-2.80 1.3 s [steady, cool tint]: document; text "BUILD FAST / Ship every week"',
                "3. 2.80-4.00 1.2 s [steady, cool tint]: ",
            ]), [(640, 240)])),
            ({"every": 1.0}, ("talk.mp4: a picture every 1 s from 0.00 to 4.00", [(1600, 240)])),
            ({"start": 1.0, "end": 2.5, "every": 0.5},
             ("talk.mp4: a picture every 0.5 s from 1.00 to 2.50", [(1280, 240)])),
            ({"every": 0.05}, ("\n".join([
                "talk.mp4: a picture every 0.05 s from 0.00 to 4.00",
                "showing the first 60 of 81: call again with start for the rest",
            ]), [(1600, 960)] * 3)),
        ]:
            with self.subTest(**args):
                self.assertEqual(self.shots(talk, **args), want)

    def test_shots_sheets_show_these_moments(self):
        # which moments each contact sheet shows and how it labels them, which the sizes above leave open
        talk = clip(self.media_dir / "talk.mp4", WORDS, SHOTS)
        phone = clip(self.media_dir / "phone.mp4")
        for video, args, want in [
            (talk, {}, [[(0.75, "1  0.00  1.5s"), (2.15, "2  1.50  1.3s"), (3.4, "3  2.80  1.2s")]]),
            (talk, {"every": 1.0}, [[(0.0, "0.00"), (1.0, "1.00"), (2.0, "2.00"), (3.0, "3.00"), (4.0, "4.00")]]),
            (talk, {"start": 1.0, "end": 2.5, "every": 0.5}, [[(1.0, "1.00"), (1.5, "1.50"), (2.0, "2.00"), (2.5, "2.50")]]),
            (phone, {}, [[(0.0, "0.00"), (2.0, "2.00"), (4.0, "4.00")]]),
        ]:
            with self.subTest(video=video.name, **args), mock.patch.object(media, "sheet", wraps=media.sheet) as drawn:
                server.shots(str(video), **args)
                self.assertEqual([[(round(t, 3), label) for t, label in c.args[1]] for c in drawn.call_args_list], want)

    def test_shots_of_a_video_not_indexed_sample_it(self):
        self.assertEqual(self.shots(clip(self.media_dir / "phone.mp4")),
                         ("phone.mp4: a picture every 2 s from 0.00 to 4.00", [(960, 240)]))

    def test_shots_put_each_measurement_in_words(self):
        broll = clip(self.media_dir / "broll.mp4", [], BROLL)
        (edit.index_dir(broll) / "motion.json").write_text(json.dumps(
            {"version": motion.VERSION, "shots": MEASURED, "ranked": 5}))  # the parts the listing reads
        self.assertEqual(self.shots(broll), ("\n".join([
            "broll.mp4: 6 shots (number, start-end, length):",
            "1. 0.00-0.80 0.8 s [steady, sharp (1 of 5), green tint]: outdoor, sky, mountain, snow",
            "2. 0.80-1.40 0.6 s [shaky, pans 0.14 frame widths/s, dark, 25% at black, cool tint]: outdoor, people, "
            "adult; 1 person",
            "3. 1.40-1.70 0.3 s: outdoor",
            "4. 1.70-2.60 0.9 s [steady, pans 0.06 frame widths/s, soft (5 of 5), bright, 10% at white, warm tint]: "
            'outdoor, sign; text "TRAILHEAD / Summit 4.2 km / Lake 1.5 km / Stay on the marked path / No fires bey"',
            "5. 2.60-3.30 0.7 s [steady, soft (4 of 5), magenta tint]: outdoor, people, crowd; 12 people",
            "6. 3.30-4.00 0.7 s [steady]: outdoor, water",
        ]), [(1600, 480)]))


if __name__ == "__main__":
    unittest.main()
