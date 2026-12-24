"""search with ranges: candidate ranges worth cutting, on clips drawn here and encoded with framx's ffmpeg, whose motion
is known to the frame, with a written index (shots with Vision labels, and words with their sound edges)."""
import asyncio
import base64
import json
import math
import re
import subprocess
import sys
import unittest
import wave
from pathlib import Path
from unittest import mock

import cv2
import numpy as np
from mcp import Client

from framx import edit, media, motion, moments, render, server, sound, visual
from tests.helpers import IsolatedTestCase, make_index

FPS, W, H, SIDE = 30, 320, 180, 96  # the box is 16% of the picture: action is the 90th percentile of the flow


def texture(h, w, seed, lo=60, hi=200):
    t = cv2.GaussianBlur(np.random.default_rng(seed).random((h, w)).astype(np.float32), (0, 0), 1.5)
    return lo + (hi - lo) * (t - t.min()) / (t.max() - t.min())


def drawn(seconds, moves=(), seed=1, pan=0.0):
    """Grey frames of a textured background (its own for each seed) with a textured box that moves 90 pixels to the
    right during each (start, end) of moves and stands still otherwise. With pan, the whole picture moves that many
    pixels a frame to the left, as when the camera pans right."""
    n = round(seconds * FPS)
    bg = texture(H, W + math.ceil(pan * n) + 1, seed)
    box = texture(SIDE, SIDE, seed + 100, lo=150, hi=255)
    frames = []
    for k in range(n):
        t = k / FPS
        x = round(30 + sum(90 * min(max((t - a) / (b - a), 0.0), 1.0) for a, b in moves))
        canvas = bg.copy()
        canvas[40:40 + SIDE, x:x + SIDE] = box
        frames.append(cv2.warpAffine(canvas, np.float32([[1, 0, -pan * k], [0, 1, 0]]), (W, H)) if pan else canvas[:, :W])
    return frames


def encode(path, frames, words=()):
    """Grey frames to an H.264 MP4 at FPS, with a 300 Hz tone where each word sounds (from its on to its off) when
    words are given."""
    args = [media.ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}", "-r", str(FPS),
            "-i", "-"]
    if words:
        t = np.arange(round(len(frames) / FPS * sound.RATE)) / sound.RATE
        tone = 0.25 * np.sin(2 * np.pi * 300 * t) * sum((t >= w["on"]) & (t <= w["off"]) for w in words)
        wav = path.with_suffix(".wav")
        with wave.open(str(wav), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(sound.RATE)
            f.writeframes((tone * 32767).astype(np.int16).tobytes())
        args += ["-i", str(wav), "-c:a", "aac", "-shortest"]
    p = subprocess.Popen(args + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", str(path)],
                         stdin=subprocess.PIPE)
    for f in frames:
        p.stdin.write(np.clip(np.rint(f), 0, 255).astype(np.uint8).tobytes())
    p.stdin.close()
    if p.wait():
        raise RuntimeError("ffmpeg could not encode the test clip")
    if words:
        wav.unlink()  # a sound file in the folder would be one more file to index
    return path


def shot(i, s, e, *labels):
    return {"i": i, "s": s, "e": e, "tags": {"labels": list(labels), "text": "", "people": 0, "faces": 0}}


def said(w, on, off, cut_after):
    """A word whose sound runs from on to off, with Whisper's times just inside it."""
    return {"w": w, "s": round(on + 0.02, 2), "e": round(off - 0.05, 2), "on": on, "off": off, "cut_after": cut_after,
            "cut_db": -60.0, "p": 0.95}


def name(c) -> str:
    return Path(c.seed.idx.source).name


def call(**args):
    async def run():
        async with Client(server.mcp) as client:
            return await client.call_tool("search", args)
    return asyncio.run(run())


class TestMoments(IsolatedTestCase):

    def setUp(self):
        super().setUp()
        # Without the optional extra visual, also where it is installed (TestPictureModel takes it).
        self.enterContext(mock.patch.object(visual, "available", return_value=False))

    def boat(self, file="boat.mp4", moves=((2.0, 4.0),), seconds=8.0, seed=1, words=()):
        """A clip whose box moves only during `moves`, indexed as one shot labelled boat and water."""
        path = encode(self.media_dir / file, drawn(seconds, moves, seed), words)
        make_index(path, list(words), [shot(0, 0.0, seconds, "boat", "water")])
        return path

    def test_the_decisive_time_is_the_centre_of_the_action_and_the_range_holds_all_of_it(self):
        found = server.ranged(str(self.boat()), "boat", 1)
        (c,) = found.candidates
        self.assertLessEqual(abs(c.d - 3.0), 0.2, c.d)
        self.assertLessEqual(c.a, 1.5)
        self.assertGreaterEqual(c.b, 4.5)
        self.assertLessEqual(c.b - c.a, moments.LONGEST)
        self.assertEqual(c.why, "the centre of the strongest action")
        lines = found.text().splitlines()
        self.assertEqual(lines[0], 'Candidates for "boat" (best first; times in source seconds):')
        self.assertEqual(lines[1], f"1. {c.a:.2f}-{c.b:.2f} s, {c.b - c.a:.1f} s. Found by Vision labels or text on "
                                   "screen (boat).")
        self.assertEqual(lines[2], f"   Inside the shot 0.00-8.00 s: {c.a:.2f} s more before, {8 - c.b:.2f} s after.")
        self.assertEqual(lines[3], f"   Decisive {c.d:.2f} s (the centre of the strongest action).")
        self.assertRegex(lines[4], r"^   Camera: still\. Action 2\.(0|1)0-4\.(0|1)0 s\.$")
        self.assertEqual(lines[5], "   Speech: none.")
        self.assertEqual(json.loads(lines[6].removeprefix("   Clip: ")),
                         {"source": str((self.media_dir / "boat.mp4").resolve()), "in": c.a, "out": c.b})
        self.assertTrue(lines[7].startswith("Pictures: a row per candidate (opening, decisive, ending)."))
        self.assertEqual(len(lines), 8)

    def test_a_hold_is_the_still_part(self):
        found = server.ranged(str(self.boat()), "boat", 1, hold=True)
        (c,) = found.candidates
        self.assertGreaterEqual(c.a, 4.0)  # the box moves until 4 s
        self.assertLessEqual(c.b, 8.0)
        self.assertTrue(moments.HOLD[0] <= c.b - c.a <= moments.HOLD[1], (c.a, c.b))
        self.assertEqual(c.why, "the middle of the steadiest stretch")
        self.assertTrue(found.text().startswith('Holds for "boat" (the steadiest stretch of each shot that matches'))
        self.assertIn("   Camera: still. No action.", found.text())

    def test_edges_that_cut_into_words_move_into_the_pauses(self):
        words = [said("Look", 2.00, 2.90, 2.95), said("at", 3.10, 3.30, 3.35), said("the", 3.40, 3.55, 3.60),
                 said("water", 3.70, 4.20, 4.60), said("now.", 5.45, 6.25, 6.40)]
        path = self.boat("talk.mp4", moves=((3.0, 5.0),), words=words)
        found = server.ranged(str(path), "boat", 1)  # found by its labels: the range comes from the picture
        (c,) = found.candidates
        idx = edit.Index(path)
        # From the action, 3.00-5.00 s, the edges would fall 0.7 s outside it, inside "Look" and "now.".
        self.assertEqual([w["w"] for _, w, _ in edit.clipped_edges(idx, 2.3, 5.7)], ["Look", "now."])
        self.assertEqual(edit.speech_in(idx, 2.3, 5.7)["cut"], [{"t": 2.3, "w": "Look", "on": 2.0, "off": 2.9},
                                                                {"t": 5.7, "w": "now.", "on": 5.45, "off": 6.25}])
        self.assertEqual(edit.clipped_edges(idx, c.a, c.b), [])
        self.assertEqual(c.a, 1.85)  # "Look" mostly inside the range: kept whole, from 0.15 s before its sound
        self.assertEqual(c.b, 5.3)  # "now." mostly outside: left out, from 0.15 s before its sound
        self.assertTrue(c.a < c.d < c.b)
        self.assertEqual(c.speech["cut"], [])
        self.assertEqual(c.speech["seconds"], 1.75)  # "Look" to "water" sound for 0.9 + 0.2 + 0.15 + 0.5 s
        self.assertIn('   Speech: 1.8 s in 1 sentence: "Look at the water" 2.02-4.15 s.', found.text())
        self.assertEqual(edit.speech_in(idx, 1.0, 6.0)["sentences"][1]["partial"], True)  # "now." runs to 6.20 s

    def test_a_sentence_that_matches_is_in_its_range_even_when_the_action_is_elsewhere(self):
        words = [said("The", 5.50, 5.70, 5.75), said("raft", 5.80, 6.20, 6.25), said("drops.", 6.30, 6.90, 7.30)]
        path = self.boat("raft.mp4", words=words)  # the box moves from 2 to 4 s
        found = server.ranged(str(path), "raft", 1)
        (c,) = found.candidates
        self.assertEqual((c.d, c.why), (5.82, "the words that matched"))  # where "raft" starts
        self.assertEqual((c.a, c.b), (4.82, 7.55))  # the sentence, 5.52-6.85 s, and 0.7 s either side
        self.assertIn('Found by the words "The raft drops." 5.52-6.85 s.', found.text())
        self.assertIn("   Speech: 1.2 s in 1 sentence: the one found.", found.text())

    def test_three_candidates_never_overlap(self):
        frames = drawn(5, [(1.5, 2.5)], seed=1) + drawn(5, [(1.0, 3.0)], seed=2) + drawn(5, [(2.0, 3.0)], seed=3)
        path = encode(self.media_dir / "three.mp4", frames)
        make_index(path, [], [shot(0, 0.0, 5.0, "boat"), shot(1, 5.0, 10.0, "boat"), shot(2, 10.0, 15.0, "boat")])
        found = server.ranged(str(path), "boat", 3)
        self.assertEqual(len(found.candidates), 3)
        spans = sorted((c.a, c.b) for c in found.candidates)
        self.assertTrue(all(b1 <= a2 for (_, b1), (a2, _) in zip(spans, spans[1:])), spans)
        for c, centre in zip(sorted(found.candidates, key=lambda c: c.a), (2.0, 7.0, 12.5)):
            self.assertLessEqual(c.seed.shot["s"], c.a)
            self.assertLessEqual(c.b, c.seed.shot["e"])
            self.assertLessEqual(abs(c.d - centre), 0.2, (c.d, centre))
        text = found.text()
        self.assertEqual(re.findall(r"^(\d)\. \d", text, re.M), ["1", "2", "3"])
        self.assertLess(len(text), 1800)
        # One sheet: a row per candidate, opening, decisive and ending.
        self.assertEqual(cv2.imdecode(np.frombuffer(found.sheet, np.uint8), cv2.IMREAD_GRAYSCALE).shape, (3 * 180, 3 * 320))

    def test_a_line_said_again_is_a_similar_take_and_a_folder_is_never_measured_whole(self):
        line = [said("The", 1.00, 1.20, 1.25), said("boat", 1.30, 1.70, 1.75), said("leaves", 1.80, 2.30, 2.35),
                said("now.", 2.40, 2.90, 3.20)]
        self.boat("take1.mp4", words=line)
        self.boat("take2.mp4", words=line)  # the same line again
        self.boat("other.mp4", moves=((1.0, 2.0),), seed=5)  # labels only
        (self.media_dir / "loose.mp4").write_bytes((self.media_dir / "other.mp4").read_bytes())  # not indexed
        with mock.patch.object(motion, "measure", side_effect=AssertionError("a whole video measured")):
            found = server.ranged(str(self.media_dir), "boat leaves", 3)
        self.assertEqual([name(c) for c in found.candidates], ["take1.mp4", "other.mp4"])
        (twin, why), = found.candidates[0].similar
        self.assertEqual((name(twin), why), ("take2.mp4", "the same words"))
        text = found.text()
        self.assertIn(f"   Similar: take2.mp4 {twin.a:.2f}-{twin.b:.2f} s, decisive {twin.d:.2f} s (the same words).", text)
        self.assertIn("Only 2 distinct candidates found.", text)
        self.assertTrue(text.endswith("\nnot indexed, so not searched: loose.mp4"), text)
        self.assertEqual(list(self.cache_dir.rglob("motion.json")), [])

    def test_the_camera_direction_when_it_holds(self):
        path = encode(self.media_dir / "pan.mp4", drawn(4, seed=7, pan=2.0))  # the picture moves left: the camera pans right
        make_index(path, [], [shot(0, 0.0, 4.0, "boat")])
        found = server.ranged(str(path), "boat", 1)
        (c,) = found.candidates
        (direction, speed), = c.camera["moves"]
        self.assertEqual(direction, "right")
        self.assertAlmostEqual(speed, 2.0 * FPS / W, delta=0.02)
        self.assertIn("   Camera: steady, pans right (19% of the width per second).", found.text())
        m = motion.range_motion(path, media.probe(path), 0.0, 4.0)
        self.assertIsNone(motion.range_camera(m, 1.0, 1.2)["moves"])  # too short to tell

    def test_the_tool_gives_text_and_one_picture_and_its_clip_renders_as_it_is(self):
        path = self.boat()
        result = call(video=str(path), query="boat", ranges=1)
        self.assertFalse(result.is_error, result.content)
        self.assertEqual([c.type for c in result.content], ["text", "image"])
        self.assertEqual(result.content[0].text, server.ranged(str(path), "boat", 1).text())
        sheet = cv2.imdecode(np.frombuffer(base64.b64decode(result.content[1].data), np.uint8), cv2.IMREAD_GRAYSCALE)
        self.assertEqual(sheet.shape, (180, 960))
        clip = json.loads(result.content[0].text.split("   Clip: ")[1].splitlines()[0])
        r = render.render_timeline({"size": "320x180", "captions": False, "video": [clip]}, self.root / "cut.mp4")
        self.assertAlmostEqual(media.probe(r["output"])["duration"], clip["out"] - clip["in"], delta=0.1)

    @unittest.skipIf(visual.available(), "the command line would add the shots that look like the query")
    def test_the_command_line_gives_the_same_candidates_and_writes_the_sheet(self):
        path, out = self.boat(), self.root / "sheets"
        found = server.ranged(str(path), "boat", 1)
        run = subprocess.run([sys.executable, "-m", "framx", "search", str(path), "boat", "--ranges", "1", "--json",
                              "--out", str(out)], capture_output=True, text=True, check=True)
        sheet = str((out / "boat-ranges.jpg").resolve())
        self.assertEqual(json.loads(run.stdout), {**found.data(), "sheet": sheet})
        self.assertEqual((out / "boat-ranges.jpg").read_bytes(), found.sheet)
        run = subprocess.run([sys.executable, "-m", "framx", "search", str(path), "boat", "--ranges", "1", "--out",
                              str(out)], capture_output=True, text=True, check=True)
        self.assertEqual(run.stdout, f"{found.text()}\n{sheet}\n")
        run = subprocess.run([sys.executable, "-m", "framx", "search", ".", "boat", "--ranges", "1"], cwd=self.media_dir,
                             capture_output=True, text=True, check=True)
        self.assertTrue(run.stdout.endswith(f"{self.media_dir.resolve() / 'media-ranges.jpg'}\n"), run.stdout)
        run = subprocess.run([sys.executable, "-m", "framx", "search", str(path), "boat", "--json"], capture_output=True,
                             text=True)
        self.assertEqual((run.returncode, run.stderr.strip().splitlines()[-1]),
                         (1, "framx: --json and --out go with --ranges N (1 to 3); ordinary search prints text"))

    def test_without_an_index_or_with_ranges_out_of_reach_it_says_what_to_do(self):
        new = encode(self.media_dir / "new.mp4", drawn(2))
        voice = self.root / "voice.wav"
        with wave.open(str(voice), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(sound.RATE)
            f.writeframes(bytes(2 * sound.RATE))
        make_index(voice, [said("Hello.", 0.2, 0.6, 0.7)])
        for args, want in [
            ({"video": str(voice), "ranges": 1}, "voice.wav: no picture, so no range to find: search without ranges finds "
                                                 "what is said"),
            ({"video": str(new), "ranges": 1}, f"{new} is not indexed yet: index it first (index_video, or framx index)"),
            ({"video": str(self.media_dir), "ranges": 2}, f"{self.media_dir}: nothing in it is indexed yet: index its "
                                                         "videos first (index_video, or framx index)"),
            ({"video": str(new), "ranges": 4}, "ranges 4: give 1 to 3, how many candidate ranges to find (0, the default, "
                                               "is the ordinary search)"),
            ({"video": str(new), "ranges": -1}, "ranges -1: give 1 to 3, how many candidate ranges to find (0, the "
                                                "default, is the ordinary search)"),
            ({"video": str(new), "hold": True}, "hold picks the steadiest stretch of each candidate: give ranges 1 to 3 "
                                                "with it"),
        ]:
            with self.subTest(**args):
                result = call(query="boat", **args)
                self.assertTrue(result.is_error)
                self.assertEqual(result.content[0].text, f"Error executing tool search: {want}")

    def test_nothing_matches(self):
        found = server.ranged(str(self.boat(moves=())), "a red balloon", 2)  # and no action to stand in
        self.assertEqual((found.candidates, found.sheet), ([], None))
        self.assertEqual(found.text(), 'No candidates for "a red balloon": nothing said, no Vision label and no text on '
                                       "screen matches it (finding shots by what they look like needs the optional extra "
                                       "visual). Try other words, or look over the shots with shots.")
        result = call(video=str(self.media_dir / "boat.mp4"), query="a red balloon", ranges=2)
        self.assertEqual([c.type for c in result.content], ["text"])

    def test_without_a_match_one_video_offers_its_strongest_action(self):
        path = self.boat()
        with mock.patch.object(motion, "measure", wraps=motion.measure) as measured:
            found = server.ranged(str(path), "a red balloon", 2)  # not measured yet: search waits or measures, as shots does
            self.assertEqual(server.ranged(str(path), "a red balloon", 2).text(), found.text())
        self.assertEqual(measured.call_count, 1)
        self.assertTrue(found.text().startswith(
            'Nothing said, no Vision label and no text on screen matches "a red balloon" (finding shots by what they look '
            "like needs the optional extra visual): the strongest action in the video instead"), found.text())
        (c,) = found.candidates
        self.assertLessEqual(abs(c.d - 3.0), 0.2, c.d)
        self.assertIn("Found by its action alone.", found.text())
        self.assertEqual(found.data()["candidates"][0]["found_by"]["action"], True)

    def test_a_sentence_across_a_cut_keeps_its_matched_words_in_the_shot_they_are_said_in(self):
        words, t = [said("Rocket", 2.00, 2.50, 2.55), said("ignition", 2.60, 3.20, 3.25)], 3.3
        for w in "and then the long count goes on while the crowd waits for the big moment to come at last".split():
            words.append(said(w, round(t, 2), round(t + 0.3, 2), round(t + 0.35, 2)))
            t += 0.45
        words[-1]["w"] += "."
        path = encode(self.media_dir / "split.mp4", drawn(6.0, (), seed=1) + drawn(10.0, (), seed=2), words)
        make_index(path, words, [shot(0, 0.0, 6.0, "pad"), shot(1, 6.0, 16.0, "sky")])
        found = server.ranged(str(path), "ignition", 1)
        (c,) = found.candidates
        self.assertEqual(c.seed.shot["i"], 0)  # where "ignition" is said, not where the sentence's middle is
        self.assertEqual((c.a, c.d, c.b), (1.25, 2.62, 3.25))  # "Rocket ignition", ending in the pause after it
        self.assertIn('Found by the words "Rocket ignition and then the long count goes on..." 2.02-11.65 s.',
                      found.text())
        self.assertIn("Speech: 1.1 s in 1 sentence: the one found, partial: from 'Rocket' to 'ignition'.", found.text())

    def test_a_sentence_range_does_not_follow_the_action_into_the_next_sentence(self):
        words = [said("Look", 1.00, 1.30, 1.35), said("at", 1.40, 1.50, 1.55), said("the", 1.60, 1.70, 1.75),
                 said("boat.", 1.80, 2.20, 2.60), said("It", 3.50, 3.70, 3.75), said("sails.", 3.80, 4.40, 4.80)]
        path = self.boat("next.mp4", moves=((2.0, 4.5),), words=words)
        (c,) = server.ranged(str(path), "the boat", 1).candidates
        self.assertEqual(c.why, "the centre of the action during the words")
        self.assertEqual(c.b, 3.4)  # 0.1 s before "It", though the action goes on to 4.5 s
        self.assertEqual([x["text"] for x in c.speech["sentences"]], ["Look at the boat."])

    def test_words_said_after_the_picture_ends_give_no_range_and_the_sheet_stays_inside_the_picture(self):
        words = [said("The", 7.00, 7.20, 7.25), said("boat", 7.30, 7.70, 7.75), said("sails.", 7.80, 8.30, 8.60)]
        path = encode(self.media_dir / "tail.mp4", drawn(6.0, [(2.0, 4.0)], seed=3))
        t = np.arange(10 * sound.RATE) / sound.RATE  # the sound runs on for 4 s after the picture
        tone = 0.25 * np.sin(2 * np.pi * 300 * t) * sum((t >= w["on"]) & (t <= w["off"]) for w in words)
        wav = self.root / "tone.wav"
        with wave.open(str(wav), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(sound.RATE)
            f.writeframes((tone * 32767).astype(np.int16).tobytes())
        longer = self.media_dir / "long.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-i", str(path), "-i", str(wav), "-c:v", "copy", "-c:a", "aac",
                        str(longer)], check=True)
        path.unlink()
        make_index(longer, words, [shot(0, 0.0, 10.0, "water")])
        text = server.ranged(str(longer), "boat", 1).text()
        self.assertRegex(text, r'^No candidates for "boat": 1 match found, but none could be measured\.\nlong\.mp4: the '
                               r"words that matched at 7\.32 s are said after the picture ends at 5\.9\d s, so no range$")
        for hold in (False, True):
            found = server.ranged(str(longer), "water", 1, hold)
            self.assertLessEqual(found.candidates[0].b, 6.0)
            self.assertIsNotNone(found.sheet)

    def test_a_hard_cut_the_index_missed_ends_the_range(self):
        frames = drawn(4.0, [(2.4, 3.9)], seed=1) + drawn(4.0, seed=2)  # cut at 4 s
        path = encode(self.media_dir / "missed.mp4", frames)
        make_index(path, [], [shot(0, 0.0, 8.0, "boat")])  # one shot, as an index that missed the cut has
        m = motion.range_motion(path, media.probe(path), 0.1, 7.9)
        self.assertEqual([round(c, 1) for c in m["cuts"]], [4.0])
        found = server.ranged(str(path), "boat", 1)
        (c,) = found.candidates
        self.assertLessEqual(c.b, 4.0)  # the action ends 0.1 s before the cut: 0.7 s after it would cross it
        self.assertLessEqual(abs(c.d - 3.15), 0.2, c.d)
        self.assertIn(f"   Inside the shot 0.00-{c.shot[1]:.2f} s (a cut the index missed): ", found.text())

    def test_a_zoom_is_named_and_never_called_still(self):
        n, bg = 3 * FPS, texture(H, W, 11)
        frames = [cv2.warpAffine(bg, cv2.getRotationMatrix2D((W / 2, H / 2), 0, 1.3 ** (k / (n - 1))), (W, H),
                                 borderMode=cv2.BORDER_REFLECT) for k in range(n)]
        path = encode(self.media_dir / "zoom.mp4", frames)
        make_index(path, [], [shot(0, 0.0, 3.0, "boat")])
        found = server.ranged(str(path), "boat", 1)
        (c,) = found.candidates
        self.assertAlmostEqual(c.camera["zoom"], 1.3 ** ((c.b - c.a) / 3), delta=0.05)
        self.assertRegex(found.text(), r"\n   Camera: steady, zooms in to 1\.\d\dx\.")

    def test_a_long_shot_gives_other_moments_of_itself(self):
        path = self.boat("long.mp4", moves=((3.0, 5.0), (17.0, 19.0)), seconds=24.0)
        found = server.ranged(str(path), "boat", 2)
        first, other = found.candidates
        self.assertEqual(sorted(round(c.d) for c in found.candidates), [4, 18])
        self.assertTrue(other.why.endswith(", another moment of the same shot"), other.why)
        self.assertEqual(first.similar, [])

    def test_shots_under_a_second_only_when_nothing_else_gives_a_range(self):
        path = encode(self.media_dir / "flash.mp4", drawn(4.0, [(1.5, 3.0)]))
        make_index(path, [], [shot(0, 0.0, 0.5, "kite", "boat"), shot(1, 0.5, 4.0, "boat")])
        found = server.ranged(str(path), "boat", 2)
        self.assertEqual([c.seed.shot["i"] for c in found.candidates], [1])
        (c,) = server.ranged(str(path), "kite", 1).candidates  # its only match
        self.assertEqual((c.seed.shot["i"], c.a, c.b), (0, 0.1, 0.4))
        make_index(path, [], [shot(0, 0.0, 0.1, "kite"), shot(1, 0.1, 4.0, "boat")])
        found = server.ranged(str(path), "kite", 1)
        self.assertIn("   Camera: too short to measure.\n", found.text())
        self.assertEqual(found.data()["candidates"][0]["camera"]["steady"], None)
        self.assertNotIn("-0.00", found.text())

    def test_speech_off_says_so(self):
        path = self.boat(moves=())  # no action to stand in for a query nothing matches
        meta = edit.index_dir(path) / "meta.json"
        meta.write_text(json.dumps({**json.loads(meta.read_text()), "speech": False}))
        found = server.ranged(str(path), "boat", 1)
        self.assertIn("   Speech: not transcribed (indexed with speech off).", found.text())
        self.assertIsNone(found.data()["candidates"][0]["speech"])
        self.assertTrue(server.ranged(str(path), "a red balloon", 1).text().startswith(
            'No candidates for "a red balloon": no Vision label and no text on screen matches it'))

    def test_a_very_slow_picture_is_measured(self):
        slides = self.media_dir / "slides.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=0.1:d=40", "-c:v",
                        "libx264", "-pix_fmt", "yuv420p", str(slides)], check=True)
        make_index(slides, [], [shot(0, 0.0, 40.0, "chart")])
        self.assertEqual(len(server.ranged(str(slides), "chart", 1).candidates), 1)

    def test_labels_rank_across_a_folder_by_their_words_and_stems(self):
        self.boat("a.mp4", seed=3)  # boat and water
        path = encode(self.media_dir / "b.mp4", drawn(8.0, [(2.0, 4.0)], seed=4))
        make_index(path, [], [shot(0, 0.0, 8.0, "rafting", "water")])
        found = server.ranged(str(self.media_dir), "a raft on the water", 2)
        self.assertEqual([name(c) for c in found.candidates], ["b.mp4", "a.mp4"])
        self.assertIn("Found by Vision labels or text on screen (rafting, water).", found.text())
        self.assertEqual([moments._stem(w) for w in ("rafting", "rafts", "raft", "boxes", "beaches", "skies", "running",
                                                     "rolling", "cycle", "cycling", "things", "glass", "bus")],
                         ["raft", "raft", "raft", "box", "beach", "sky", "run", "roll", "cycl", "cycl", "thing", "glass",
                          "bus"])

    def test_a_link_in_a_folder_is_the_file_it_points_to(self):
        self.boat()
        (self.media_dir / "link.mp4").symlink_to(self.media_dir / "boat.mp4")
        with mock.patch.object(moments, "find", wraps=moments.find) as find:
            self.assertNotIn("not indexed", server.ranged(str(self.media_dir), "boat", 3).text())
        self.assertEqual(len(find.call_args.args[0]), 1)  # one video, searched once
        self.assertNotIn("not indexed", server.search(str(self.media_dir), "boat"))

    def test_the_sheet_letterboxes_two_shapes(self):
        wide = encode(self.media_dir / "wide.mp4", drawn(1.0))
        tall = self.media_dir / "tall.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-i", str(wide), "-vf", "transpose=1", "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", str(tall)], check=True)
        picture = cv2.imdecode(np.frombuffer(media.grid([(wide, 0.5, "a"), (tall, 0.5, "b")], 2), np.uint8),
                               cv2.IMREAD_GRAYSCALE)
        self.assertEqual(picture.shape, (180, 640))
        self.assertLess(picture[60:120, 330:360].mean(), 20)  # black beside the portrait picture
        self.assertGreater(picture[60:120, 460:500].mean(), 60)
        self.assertEqual(media.sheet(wide, [(0.5, "a")]), media.grid([(wide, 0.5, "a")], 5))


@unittest.skipUnless(visual.available(), "needs the optional extra visual: pip install 'framx[visual]'")
class TestPictureModel(IsolatedTestCase):
    """With the extra visual, the picture model scores two pictures a second inside each seed shot."""

    def test_the_closest_picture_decides_without_action_and_the_same_picture_is_a_similar_take(self):
        from tests.test_visual import pictures
        pics = pictures()

        def still(path, *shown):  # each picture for 4 s, one shot each
            subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s",
                            f"{visual.SIZE}x{visual.SIZE}", "-r", "0.25", "-i", "-", "-r", "25", "-c:v", "libx264",
                            "-crf", "18", "-pix_fmt", "yuv420p", str(path)], input=b"".join(p.tobytes() for p in shown),
                           check=True)
            make_index(path, [], [shot(k, 4.0 * k, 4.0 * k + 4) for k in range(len(shown))])
            return path
        a = still(self.media_dir / "a.mp4", pics[2], pics[1])  # stripes, then a red square
        b = still(self.media_dir / "b.mp4", pics[1])  # the red square again
        times, vectors = visual.dense(a, media.probe(a), 4.0, 8.0)
        self.assertEqual(len(times), 8)
        np.testing.assert_allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-2)
        self.assertIs(visual.dense(a, media.probe(a), 4.0, 8.0)[1], vectors)  # kept in memory
        found = server.ranged(str(a), "a red square", 2)
        c, other = found.candidates
        self.assertEqual((c.seed.shot["s"], c.why), (4.0, "the picture closest to the query"))
        self.assertTrue(4.0 <= c.a < c.d < c.b <= 8.0, (c.a, c.d, c.b))
        self.assertRegex(found.text(), r"\n1\. 4\.\d\d-7\.\d\d s, \d\.\d s, all of its shot\. Found by the picture model "
                                       r"\(0\.\d{3} at the decisive picture, 0\.\d{3} at its keyframe\)\.\n")
        self.assertEqual((other.seed.shot["s"], other.weak), (0.0, True))  # the stripes
        self.assertIn(", a weak match).", found.text())
        # A folder whose videos have more pictures to read than READ leaves them out: index_video reads them.
        with mock.patch.object(moments, "READ", 0):
            self.assertTrue(server.ranged(str(self.media_dir), "a red square", 1).text().startswith(
                "The picture model has not read b.mp4 yet, so it left them out (index_video reads them; their words and "
                'labels were searched). Candidates for "a red square"'))
        (c,) = server.ranged(str(self.media_dir), "a red square", 1).candidates  # reads them itself
        (twin, why), = c.similar
        self.assertEqual(({name(c), name(twin)}, why), ({"a.mp4", "b.mp4"}, "same kind of shot"))
        self.assertTrue(visual.ready(edit.Index(b).dir))


if __name__ == "__main__":
    unittest.main()
