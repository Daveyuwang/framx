"""A point on a saved picture must survive the handoff without sliding into the following shot."""
import asyncio
import json
import subprocess
import sys
from io import BytesIO
from unittest import mock

from PIL import Image

from framx import frame_notes, headless, library_search, media, proposals, review, runs, timeline
from tests.helpers import IsolatedTestCase


class TestFrameNotes(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.movie = self.root / "Colour test.mp4"
        self.plan = {"size": "320x180", "fps": "30000/1001", "captions": False,
                     "video": [{"color": color, "duration": 1.001} for color in ("#ff0000", "#00ff00")],
                     "overlays": [{"text": "Here", "position": "top", "start": 1.001, "end": 1.5}]}
        self.version = headless.edit_video(self.movie, timeline=self.plan, check="media")["version"]
        self.marks = {"version": self.version, "frames": [{"frame": 29}, {"frame": 30, "point": [.25, .6]}]}

    def test_frame_before_and_after_a_cut_and_last_frame(self):
        self.marks["frames"] += [{"frame": 0}, {"frame": 59}]
        read = headless.prepare_edit(self.movie, marks=self.marks)
        frames = read["marks"]["frames"]
        self.assertEqual([f["video"] for f in frames], [[0], [1], [0], [1]])
        self.assertEqual([f["overlays"] for f in frames], [[], [0], [], []])
        self.assertEqual(read["frame_times"], [f["time"] for f in frames])
        self.assertEqual(read["frame_times"][1], 1.001)
        with Image.open(BytesIO(headless.sheet(read))) as sheet:
            width, height = sheet.width // 2, sheet.height // 2
            for i in range(4):
                x = i % 2 * width
                y = i // 2 * height
                pixel = sheet.getpixel((x + width//2, y + height//2))
                self.assertGreater(pixel[i % 2], 230)
                self.assertLess(pixel[1 - i % 2], 20)
            # A ring leaves the center and the corresponding position in the other cell intact.
            x, y = width + width//4, 30 + round((height - 32)*.6)
            self.assertGreater(sheet.getpixel((x, y))[1], 220)
            self.assertGreater(max(sheet.getpixel((x + dx, y))[0] for dx in range(9, 14)), 130)
            self.assertLess(max(sheet.getpixel((x + dx, height + y))[0] for dx in range(9, 14)), 20)

    def test_editable_text_paths_refer_to_the_full_unsorted_request(self):
        # The active subtitle is outside the first page, behind unused lines beyond the end of the movie.
        hidden = [{"start": 12+i, "end": 13+i, "text": "Unused " + "x"*150} for i in range(130)]
        cues = [{"start": 1.5, "end": 2, "text": "Later"}, *hidden,
                {"start": .998, "end": 1.497, "text": "夏天。"}, {"start": 0, "end": .6, "text": "Opening"}]
        movie = self.root / "Multiple tracks.mp4"
        version = headless.edit_video(movie, timeline={**self.plan, "subtitles": cues}, check="media")["version"]
        marks = {"version": version, "frames": [{"frame": n} for n in (29, 30, 44, 45)]}
        result = headless.prepare_edit(movie, marks=marks, limit=1)
        self.assertEqual(result["timeline_page"]["subtitles"], cues[:1])
        before, first, last, after = result["marks"]["frames"]
        self.assertNotIn("editable_text", before)
        self.assertEqual(first["editable_text"], {"/overlays/0/text": "Here", "/subtitles/131/text": "夏天。"})
        self.assertEqual(first["editable_text"], last["editable_text"])
        self.assertEqual(after["editable_text"], {"/subtitles/0/text": "Later"})
        pointer, = (k for k, text in first["editable_text"].items() if text == "夏天。")
        new = self.root / "Updated.mp4"
        headless.edit_video(new, base=movie, version=version, replace={pointer: "冬天。"}, check="media")
        saved = review.record(new)["request"]
        expected = [*cues]
        expected[131] = {**expected[131], "text": "冬天。"}
        self.assertEqual(saved["subtitles"], expected)
        self.assertEqual(saved["overlays"], self.plan["overlays"])
        self.assertEqual(review.record(movie)["request"]["subtitles"], cues)
        self.assertIn("冬天。", new.with_suffix(".srt").read_text())

    def test_labels_follow_the_decoded_frame_when_script_times_round(self):
        movie = self.root / "Rounding.mp4"
        plan = {"size": "640x360", "fps": 30, "video": [{"color": "#000000", "duration": 2}],
                "overlays": [{"text": "One", "position": "top", "start": 1.004, "end": 1.5},
                             {"text": "Two", "position": "bottom", "start": 1.00501, "end": 1.5005}]}
        version = headless.edit_video(movie, timeline=plan, check="media")["version"]
        rec = review.record(movie)
        frames = [29, 30, 31, 44, 45]
        marks = {"version": version, "frames": [{"frame": i} for i in frames]}
        info = headless.prepare_edit(movie, marks=marks)["marks"]["frames"]
        self.assertEqual([row["overlays"] for row in info], [[], [0], [0, 1], [0, 1], []])
        for row in info:
            image = media.output_frame(movie, row["frame"], 30, 640, 360, False, gray=True)
            visible = [i for i, strip in enumerate((image[:180], image[180:])) if strip.max() > 128]
            self.assertEqual(visible, row["overlays"])
        self.assertEqual(library_search.moments(rec, "one")[0]["frame"], 30)
        self.assertEqual(library_search.moments(rec, "two")[0]["frame"], 31)

    def test_plain_and_motion_title_paths_preserve_original_lines(self):
        plan = {"size": "640x360", "fps": 30, "video": [
            {"title": "First", "duration": 2},
            {"title": ["Hello", "world"], "duration": 2, "motion": {"style": "wave", "label": "Intro"}}]}
        rec = {"mtime": 1, "timeline": timeline.normalize(plan), "request": plan}
        marks = {"version": "1", "frames": [{"frame": 30}, {"frame": 90}]}
        first, second = frame_notes.resolve(marks, rec)["frames"]
        self.assertEqual(first["editable_text"], {"/video/0/title": "First"})
        self.assertEqual(second["editable_text"], {"/video/1/title/0": "Hello", "/video/1/title/1": "world",
                                                   "/video/1/motion/label": "Intro"})

    def test_transition_has_two_active_shots(self):
        self.plan["video"][1]["transition"] = {"type": "fade", "duration": .3}
        rec = {"mtime": 1, "timeline": timeline.normalize(self.plan)}
        info = frame_notes.resolve({"version": "1", "frames": [{"frame": 25}]}, rec)
        self.assertEqual(info["frames"][0]["video"], [0, 1])

    def test_wrong_version_or_malformed_point_fails_before_proposal(self):
        rec = review.record(self.movie)
        for frames in ([], "2", [2], [{}], [{"frame": False}], [{"frame": -1}], [{"frame": 60}],
                       [{"frame": 0, "other": "foo"}], [{"frame": 0}]*9,
                       *([{"frame": 0, "point": p}] for p in ([], [1], [1,2], [0, True], [0, None], [0, float("nan")]))):
            with self.subTest(frames=frames), self.assertRaises(ValueError):
                frame_notes.resolve({**self.marks, "frames": frames}, rec)
        with self.assertRaisesRegex(ValueError, "saved framx timeline"):
            headless.prepare_edit(self.movie, mode="shots", marks=self.marks)
        old = {**self.marks, "version": "123"}
        with self.assertRaisesRegex(ValueError, "changed"):
            headless.prepare_edit(self.movie, marks=old)
        with mock.patch.object(runs, "new_run", side_effect=AssertionError), self.assertRaisesRegex(ValueError, "changed"):
            proposals.Proposal(self.movie, {"version": self.version}, "fix", "codex", None, saved=True, marks=old)

    def test_proposal_has_the_same_evidence_in_source_context(self):
        with mock.patch.object(runs, "turn") as turn:
            p = proposals.Proposal(self.movie, {"version": self.version}, "check frame 29", "codex", None,
                                   saved=True, marks=self.marks)
            self.addCleanup(p.close)
            p.worker.run()
            prompt = turn.call_args.args[1]
        self.assertIn("prepare_edit", prompt)
        self.assertIn("marks=" + json.dumps(self.marks), prompt)
        self.assertIn('"overlays": [0]', prompt)
        self.assertIn(json.dumps(str(self.movie.resolve())), prompt)
        self.assertEqual(p.request_text, "check frame 29")

    def test_shell_and_mcp_return_the_same_marked_picture(self):
        from mcp import Client
        from framx import server
        path = self.root / "Frames.jpg"
        process = subprocess.run([sys.executable, "-m", "framx", "prepare-edit", str(self.movie),
                                  "--marks", json.dumps(self.marks), "--sheet", str(path), "--json"], check=True,
                                 text=True, capture_output=True)
        shell = json.loads(process.stdout)

        async def check():
            import base64
            async with Client(server.mcp) as client:
                resp = await client.call_tool("prepare_edit", {"video": str(self.movie), "marks": self.marks})
                self.assertFalse(resp.is_error)
                self.assertEqual(shell["marks"], resp.structured_content["marks"])
                self.assertEqual(shell["marks"]["frames"][1]["editable_text"], {"/overlays/0/text": "Here"})
                self.assertRegex(resp.content[0].text, r'"frame":\s*29\b')
                self.assertEqual(path.read_bytes(), base64.b64decode(resp.content[1].data))
        asyncio.run(check())
