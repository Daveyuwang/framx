"""Muting some words or moments leaves everything else as it is and stays part of the edit."""
import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import numpy as np

from framx import capcheck, captioning, export, headless, review, sound, timeline
from tests.helpers import SessionTestCase, make_index, make_music, make_recording


def words(text, start=.5, step=.6):
    return [{"w": w, "s": t, "e": t + .5, "on": t, "off": t + .5, "cut_after": round(t + .55, 3), "cut_db": -60., "p": .95}
            for w, t in ((w, round(start + k * step, 3)) for k, w in enumerate(text.split()))]


class TestMute(SessionTestCase):

    def setUp(self):
        super().setUp()
        self.talk = make_recording(self.root / "talk.mp4")
        make_index(self.talk, words("the big shot said that the Big Shot would leave before the shot"))  # big shot at 1.1 and 4.1 s

    def silent(self, movie, start, end, **source):
        """The sound falls away between these times and is the recording's right up to them."""
        x = sound.decode(movie)
        level = lambda y: 20 * np.log10(np.sqrt((y ** 2).mean()) + 1e-9)
        a, b, near = round(start * sound.RATE), round(end * sound.RATE), sound.RATE // 20
        self.assertLess(level(x[a + 480:b - 480]), -55, (start, end))
        for i, at in ((a - near, source["at"] - .05), (b, source["at"] + (end - start) * source.get("speed", 1))):
            ref = sound.decode(source.get("file", self.talk), at, .2, source.get("speed", 1))[:near]
            self.assertGreater(np.corrcoef(x[i:i + near, 0], ref[:, 0])[0, 1], .98, (start, end, i / sound.RATE))

    def test_words_of_a_finished_movie_fall_silent_and_later_edits_keep_them_so(self):
        result, text = self.edit("quiet.mp4", video=str(self.talk), mute=["big shot"])
        self.assertEqual([(p["start"], p["end"], p["text"]) for p in result["muted_parts"]], [(1.05, 2.25, "big shot"), (4.05, 5.25, "Big Shot")])
        self.assertIn("Muted 1.05–2.25 s “big shot”, 4.05–5.25 s “Big Shot”.", text)
        self.assertTrue(result["same_video_packets"])
        self.assertEqual(result["audio"]["change"], 0)
        self.assertGreater(min(run["min_correlation"] for run in result["clip_audio"]), .99)
        self.silent(result["output"], 1.05, 2.25, at=1.05)
        self.silent(result["output"], 4.05, 5.25, at=4.05)

        # The next chat takes out a second in between and mutes one more moment of what it was given.
        cut, _ = self.edit("cut.mp4", video=result["output"], remove=[[2.5, 3.5]], mute=[[6, 6.5]])
        self.assertEqual([(p["start"], p["end"]) for p in cut["muted_parts"]], [(1.05, 2.25), (3.05, 4.25), (5, 5.5)])
        self.silent(cut["output"], 3.05, 4.25, at=4.05)
        self.silent(cut["output"], 5, 5.5, at=6)
        # A title keeps the encoded sound.
        titled, _ = self.edit("titled.mp4", video=cut["output"], add_text={"text": "Hello", "end": 1})
        self.assertEqual(titled["reused"], "mix")

        # Give the first one its sound back.
        parts = review.record(Path(cut["output"]))["request"]["video"][0]["mute_at"]
        self.assertEqual(parts, [[1.05, 2.25], [4.05, 5.25], [6, 6.5]])
        back, _ = self.edit("back.mp4", base=cut["output"], version=cut["version"], replace={"/video/0/mute_at": parts[1:]})
        self.assertEqual(back["reused"], "picture")
        x, y = sound.decode(back["output"], 1, 1.3), sound.decode(self.talk, 1, 1.3)
        self.assertGreater(np.corrcoef(x[:60000, 0], y[:60000, 0])[0, 1], .99)

    def test_a_teaser_with_a_muted_word_is_named_once(self):
        made, _ = self.edit("quiet.mp4", video=str(self.talk), mute=["big shot"])
        rows, teaser = review.record(made["output"])["request"]["video"], {"source": str(self.talk), "in": 1, "out": 2}
        again = lambda name, first: self.edit(name, video=made["output"], version=made["version"], replace={"/video": [first, *rows]})[0]
        note = ('video clip 1 plays 1.05-2.25 s of talk.mp4, which video clip 2 mutes. Mute it there too with "mute_at", or give [] to keep '
                "the sound.")
        opened = again("teaser.mp4", teaser)
        self.assertIn(note, opened["notes"])
        self.assertNotIn(note, self.edit("titled.mp4", video=opened["output"], add_text={"text": "Hi", "end": 1})[0]["notes"])
        self.assertNotIn("mutes", " ".join(again("meant.mp4", {**teaser, "mute_at": []})["notes"]))
        self.assertNotIn("mutes", " ".join(again("other.mp4", {**teaser, "in": 2.5, "out": 3.5})["notes"]))

    def test_every_recording_that_plays_then_is_silenced_and_nothing_else(self):
        music = make_music(self.root / "bed.wav", 40)
        level = {"duck": False, "under": None, "gain": -20}
        tl = {"size": "320x180", "captions": False, "loudness": False, "video": [
            {"source": str(self.talk), "in": 1, "out": 3}, {"source": str(self.talk), "in": 3, "out": 4.5},  # sound plays straight on
            {"source": str(self.talk), "in": 8, "out": 10, "speed": 2}, {"source": str(self.talk), "in": 12, "out": 14, "reverse": True},
            {"source": str(self.talk), "in": 15, "out": 17, "mute": True}],
            "overlays": [{"source": str(self.talk), "in": 10, "start": 2, "end": 2.6, "mute": False, "box": [.6, .6, .3, .3]}],
            "audio": [{"source": str(music), "role": "music", "end": 8.5, **level},
                      {"source": str(self.talk), "role": "voice", "start": 5.7, "end": 6.3, "in": 18}]}
        spans = [[.5, .9], [1.8, 2.4], [3.3, 3.9], [4.2, 6]]
        made = headless._mute_parts(tl, [*spans, [7, 7.5]], lambda *_: None, None)
        self.assertEqual([c.get("mute_at") for c in made["video"]],
                         [[[1.5, 1.9], [2.8, 3]], [[3, 3.4], [4.3, 4.5]], [[8, 8.8], [9.4, 10]], [[12.5, 14]], None])
        self.assertEqual(made["overlays"][0]["mute_at"], [[10, 10.4]])
        self.assertEqual([a.get("mute_at") for a in made["audio"]], [[[7, 7.5]], [[18, 18.3]]])  # only music plays at 7 s
        n, m = timeline.normalize(tl), timeline.normalize(made)
        for want, got in zip([*spans, [7, 7.5]], timeline.silenced(m), strict=True):
            self.assertTrue(np.allclose(want, got, atol=.002), (want, got))
        # Between those times the mix is what it was, sample for sample. Within them the music is left.
        only_music = {**n, "video": [{**c, "mute": True} for c in n["video"]], "overlays": [], "audio": n["audio"][:1]}
        was, now, bed = (sound.mix(x)[0] for x in (n, m, only_music))
        at = np.arange(len(was)) / sound.RATE
        quiet = np.any([(at > a - .002) & (at < b + .002) for a, b in timeline.silenced(m)], axis=0)
        self.assertTrue(np.array_equal(was[~quiet], now[~quiet]))
        for a, b in spans:
            inside = (at > a + .01) & (at < b - .01)
            self.assertLess(np.abs(now - bed)[inside].max(), 1e-3)
            self.assertGreater(np.abs(was - bed)[inside].max(), .05)

    def test_a_full_check_takes_the_silence_and_the_words_still_in_the_captions_as_meant(self):
        with patch.object(captioning, "by_phrase", return_value=False):  # half of the first caption's words can still be heard
            movie = self.edit("shown.mp4", video=str(self.talk), captions=True, cuts=[[.48, 9.68]], mute=["big shot", [5.5, 7.6]])[0]["output"]
        # What is left of "big shot" sounds like a b to both listeners.
        heard = [{**w, "w": "b" if w["w"].lower() == "big" else w["w"]} for w in words("the big shot said that the Big Shot", start=.02) if w["w"].lower() != "shot"]
        kinds = lambda: {f["kind"] for f in capcheck.check_video(movie, use_cloud=False)["findings"]}
        with patch.object(capcheck, "asr_words", return_value=heard), patch.object(capcheck.index, "detect_language", return_value="en"), \
                patch.object(capcheck, "apple_listen", lambda audio, spans, *_: ["the b said that the b"] * len(spans)):
            self.assertEqual(kinds(), set())
            with patch.object(capcheck, "silenced_words", return_value=[]), patch.object(timeline, "silenced", return_value=[]):
                self.assertEqual(kinds(), {"caption_words", "dead_air"})

    def test_a_part_needs_seconds_of_its_file_and_words_that_are_said(self):
        with self.assertRaisesRegex(ValueError, "mute_at"):
            timeline.normalize({"video": [{"source": str(self.talk), "mute": [[1, 2]]}]})
        for bad in ([[1, 1.01]], [1, 2], [[-1, 2]], "big shot"):
            with self.subTest(bad), self.assertRaises(ValueError):
                timeline.normalize({"video": [{"source": str(self.talk), "mute_at": bad}]})
        out = str(self.root / "no.mp4")
        for bad, message in ((["small shot"], "No exact, whole-word match"), ([], "mute=true"), ([[50, 60]], "Range 1")):
            with self.subTest(bad), self.assertRaisesRegex(ValueError, message):
                headless.edit_video(out, video=str(self.talk), mute=bad)
        planned = subprocess.run([sys.executable, "-m", "framx", "edit-video", out, "--video", str(self.talk), "--mute-parts", '["big shot",[7,7.5]]',
                                  "--dry-run", "--json"], capture_output=True, text=True, timeout=60)
        self.assertEqual([p["start"] for p in json.loads(planned.stdout)["muted_parts"]], [1.05, 4.05, 7])
        self.assertFalse(Path(out).exists())

    def test_a_word_muted_in_studio_is_told_to_the_agent_and_goes_into_a_project_for_an_editor(self):
        movie = self.edit("cut.mp4", video=str(self.talk), cuts=[[.3, 5.3]], captions=True)[0]["output"]
        saved = self.studio(movie, settings={"captions": True}, clips=[{"i": 0, "mute_at": [[1.05, 2.25]]}])
        self.assertEqual(saved["changes"], [{"op": "in", "kind": "muted", "what": "big shot"}])
        self.assertEqual(self.page(movie)["clips"][0]["mute_at"], [[1.05, 2.25]])
        self.silent(movie, .75, 1.95, at=1.05)
        told = self.agent("prepare_edit", video=movie)[1]
        self.assertIn("mute_at none → [[1.05, 2.25]]", told)
        root = Path(export.export(movie)["fcpxml"]).read_text()
        self.assertIn("-96.00dB", root)
        saved = self.studio(movie, settings={"captions": True}, clips=[{"i": 0, "mute_at": None}])
        self.assertEqual(saved["changes"], [{"op": "out", "kind": "muted", "what": "big shot"}])
