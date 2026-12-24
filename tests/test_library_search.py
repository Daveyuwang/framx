"""Agents and the Library can reopen a saved movie by the words in it."""
import json
import os
from pathlib import Path
from unittest import mock

from framx import app, app_control, headless, library_search, render
from tests.helpers import IsolatedTestCase, make_index, make_video, sample_words


class TestLibrarySearch(IsolatedTestCase):
    def test_search_provides_only_matching_locations_at_output_time_even_without_burned_captions(self):
        src = make_video(self.media_dir / "Interview.mp4")
        make_index(src, sample_words())
        movie = self.root / "one.mp4"
        made = headless.edit_video(movie, video=src, captions=False, speed=2, check="media")
        src.unlink()
        movie.with_suffix(".words.json").unlink()
        with mock.patch("framx.index.build", side_effect=AssertionError):
            data = app_control.interact(None, "library", "inspect", query="build FAST")
        self.assertEqual(data["total"], 1)
        row, = data["items"]
        self.assertEqual((row["output"], row["version"]), (str(movie.resolve()), made["version"]))
        self.assertNotIn(str(self.media_dir), json.dumps(row))
        self.assertTrue(row["current"])
        match, = row["matches"]
        self.assertEqual(match["kind"], "speech")
        self.assertIn("Build fast", match["text"])
        self.assertLess(match["at"], 1.3)
        self.assertAlmostEqual(match["end"], 1.25, delta=.3)
        self.assertEqual(app.clips(query="INTERVIEW")[0]["matches"], [])
        self.assertFalse(app.clips(query="missing"))
        self.assertNotIn("output", app_control.interact(None, "library", "inspect")["items"][0])

    def test_finds_title_and_overlay_and_ignores_stale_matches(self):
        output = self.root / "Film.mp4"
        headless.edit_video(output, timeline={
            "size": "640x360", "fps": "30000/1001", "captions": False,
            "video": [{"title": ["Testing"], "duration": 1}, {"title": ["会议规则"], "duration": 1}],
            "overlays": [{"text": "Ava’s Café", "start": .25, "end": 1.25, "position": "top"}],
        }, check="media")
        row, = app.clips(query="会 议")
        self.assertEqual(row["matches"][0]["kind"], "title")
        self.assertAlmostEqual(row["matches"][0]["at"], 1.001, places=3)
        self.assertEqual(row["matches"][0]["frame"], 37)  # past the title fade at 30000/1001 fps
        overlay, = app.clips(query="ava's café")[0]["matches"]
        self.assertEqual(overlay["at"], .25)
        self.assertGreaterEqual(overlay["frame"], 8)
        t = output.stat().st_mtime_ns + 1_000_000
        os.utime(output, ns=(t, t))
        self.assertEqual(app.clips(query="会议"), [])
        changed, = app.clips(query="film")
        self.assertFalse(changed["current"])
        self.assertIsNone(changed["version"])

    def test_search_retains_cue_time_and_provides_the_first_visible_frame_for_an_agent_mark(self):
        movie = self.root / "interview.mp4"
        headless.edit_video(movie, timeline={
            "size": "640x360", "fps": 30, "video": [{"color": "#000000", "duration": 6}],
            "subtitles": [{"text": "No meeting without a decision.", "start": 4.82, "end": 5.6}],
        }, check="media")
        row, = app_control.interact(None, "library", "inspect", query="no meeting")["items"]
        hit, = row["matches"]
        self.assertEqual((hit["at"], hit["frame"]), (4.82, 145))
        result = headless.prepare_edit(movie, marks={"version": row["version"], "frames": [{"frame": hit["frame"]}]})
        self.assertAlmostEqual(result["marks"]["frames"][0]["time"], 145 / 30)
        record = {"timeline": {"fps": "30000/1001", "video": [], "frames": 180},
                  "cues": [[4.82, 5.6, "No meeting without a decision."]]}
        self.assertEqual(library_search.moments(record, "no meeting")[0]["frame"], 146)  # a caption can start a frame later
        record["cues"] = [[5.99, 5.995, "Too late"]]
        self.assertNotIn("frame", library_search.moments(record, "too late")[0])

    def test_phrase_can_bridge_a_caption_break_and_repeated_lines_are_bounded(self):
        record = {"timeline": {"video": []}, "cues": [
            [0, .5, "Cut the"], [.6, 1, "meeting."], [1.2, 2.5, "会"], [2.5, 2.8, "议 规则"],
            [4, 5, "Cut the"], [12, 13, "meeting"], [14, 15, "meeting"], [16, 17, "meeting"]]}
        self.assertEqual(library_search.moments(record, "the meeting"),
                         [{"kind": "caption", "at": 0, "end": 1, "text": "Cut the meeting."}])
        self.assertEqual(library_search.moments(record, "会议")[0]["at"], 1.2)
        self.assertEqual([m["at"] for m in library_search.moments(record, "meeting")], [.6, 12, 14])
        self.assertFalse(library_search.moments(record, "rules"))

    def test_playback_reads_only_the_requested_record_and_not_the_rest_of_the_library(self):
        samples = []
        for name in ("Other", "Wanted"):
            movie = self.root / f"{name}.mp4"
            headless.edit_video(movie, timeline={"size": "160x160", "captions": False,
                                                "video": [{"color": "#202430", "duration": 1}]}, check="media")
            samples.append(movie.resolve())
        other, wanted = samples
        read = Path.read_text

        def local(path, *args, **kwargs):
            self.assertNotEqual(path, render.record_path(other))
            return read(path, *args, **kwargs)

        with mock.patch.object(Path, "read_text", local):
            self.assertEqual(app.clip(app.uid(wanted))["output"], str(wanted))
            for invalid in ("*", "../", app.uid(wanted) + "*"):
                with self.assertRaises(LookupError):
                    app.clip(invalid)
        self.assertEqual(len(app.clips()), 2)

    def test_queries_are_bounded_and_only_read_the_library(self):
        for bad in [" ", "...", "word " * 50, 35]:
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "Search"):
                app_control.interact(None, "library", "inspect", query=bad)
        for action, page in (("inspect", "settings"), ("pause", "memory"), ("open", "library")):
            with self.assertRaises(ValueError):
                app_control.interact(None, page, action, query="one")
