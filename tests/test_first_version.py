"""What the user keeps reaches the first version of a new video, whichever way the agent starts it."""
from pathlib import Path
from unittest import mock

import numpy as np

from framx import review, sound
from tests.helpers import SessionTestCase, make_index, make_music, make_video, sample_words

KEPT = {"size": "180x320", "captions": True, "loudness": -18, "voice_clean": True, "fade_in": .2, "fade_out": .5, "fit": "pad",
        "caption_style": {"size": 1.3}}


class TestFirstVersion(SessionTestCase):
    def setUp(self):
        super().setUp()
        self.talk = self.recording("talk")
        make_index(Path(self.talk), sample_words())

    def recording(self, name):
        return str(make_video(self.media_dir / f"{name}.mp4", duration=4, size="320x180"))

    def keep(self, purpose=None, **settings):
        self.agent("remember", purpose=purpose, settings=settings, confirmed=True)

    def plan(self, **arguments):
        return self.edit("Plan.mp4", dry_run=True, **arguments)[0]

    def test_every_way_to_start_takes_the_kept_settings(self):
        self.keep("LinkedIn", **KEPT)
        song = {"source": str(make_music(self.media_dir / "song.wav", 4)), "role": "music"}
        for start in ({"trim": [0, 1]}, {"cuts": [[0, 1.2], [1.4, 3]]}, {"quotes": ["Hello world."]}, {"remove": [[1.2, 1.4]]},
                      {"max_pause": .2}, {"speed": 1.25}, {"mute": [[0, .2]]}, {"add_text": {"text": "Monday"}}, {"audio": song},
                      {"timeline": {"video": [{"source": self.talk, "in": 0, "out": 3}]}}):
            with self.subTest(start):
                plan = self.plan(purpose="LinkedIn reel", **start, **({} if "timeline" in start else {"video": self.talk}))
                self.assertEqual((plan["applied"], plan["size"]), (KEPT, [180, 320]))
                self.assertGreater(plan["speech_captions"], 0)

        made, text = self.edit("Reel.mp4", video=self.talk, trim=[0, 1], purpose="LinkedIn reel")
        self.assertIn("From the user\'s saved preferences: size 180x320, captions on, loudness -18 LUFS, speech cleanup on, "
                      "fade in over 0.2 s, fade out over 0.5 s, fit bars, caption look large (1.3x).", text)
        n = review.record(made["output"])["timeline"]
        self.assertEqual([n[k] for k in ("loudness", "voice_clean", "fade_in", "fade_out")], [-18, True, .2, .5])
        # What the agent asks for comes first, and copied streams stay as they are.
        asked = self.plan(purpose="LinkedIn reel", video=self.talk, trim=[0, 1], captions=False, loudness=-20, size="source", voice_clean=False)
        self.assertEqual((asked["applied"], asked["size"], asked["captions"]),
                         ({k: KEPT[k] for k in ("fade_in", "fade_out", "fit", "caption_style")}, [320, 180], 0))
        self.assertEqual(self.plan(purpose="LinkedIn reel", video=self.talk, trim=[0, 1], codec="copy")["applied"], {})

    def test_one_change_to_a_whole_recording_changes_nothing_else(self):
        self.keep(**KEPT)
        muted = self.edit("Muted.mp4", video=self.talk, mute=[[.3, .6]])[0]
        self.assertEqual((muted["applied"], muted["size"], muted["captions"]), ({"fit": "pad", "caption_style": {"size": 1.3}}, [320, 180], 0))
        self.assertTrue(muted["same_video_packets"])
        cut = self.edit("Cut.mp4", video=self.talk, trim=[0, 1])[0]
        self.assertEqual(cut["applied"], KEPT)
        # The finished movie has captions in its picture and a mix that is ready.
        again = self.plan(video=cut["output"], flatten=True, trim=[0, 1], purpose="LinkedIn")
        self.assertEqual(again["applied"], {k: v for k, v in KEPT.items() if k not in ("captions", "voice_clean")})
        self.assertEqual(self.plan(video=cut["output"], flatten=True, trim=[0, 1])["applied"], {"fit": "pad", "caption_style": {"size": 1.3}})

    def test_kept_captions_find_the_words_and_let_silence_pass(self):
        self.keep(captions=True, voice_clean=True)
        fresh, quiet = self.recording("fresh"), self.recording("quiet")
        heard = []

        def listen(path, **_):
            heard.append(Path(path).stem)
            make_index(Path(path), sample_words() if Path(path).stem == "fresh" else [])
        with mock.patch("framx.index.build", listen):
            told = self.plan(timeline={"video": [{"source": fresh, "in": 0, "out": 2}, {"source": quiet, "in": 0, "out": 2}]})
            silent = self.edit("Quiet.mp4", video=quiet, trim=[0, 1])[0]
            lines = self.plan(timeline={"video": [{"source": self.recording("later")}],
                                        "subtitles": [{"start": 0, "end": 1, "text": "Guten Tag"}]})
        self.assertEqual(heard, ["fresh", "quiet"])  # written lines need no transcript
        self.assertEqual((told["applied"], told["speech_captions"] > 0), ({"captions": True, "voice_clean": True}, True))
        self.assertEqual((silent["applied"], silent["captions"], lines["applied"], lines["captions"]), ({}, 0, {}, 1))
        self.assertIsNone(review.record(silent["output"])["timeline"]["loudness"])

    def test_a_kept_fade_reaches_sound_that_is_otherwise_untouched(self):
        self.keep("LinkedIn", fade_out=1)
        source = str(make_video(self.media_dir / "tone.mp4", duration=2.6, size="320x180"))  # it sounds until the end
        plain, faded = (self.edit(f"{name}.mp4", video=source, size="180x320", purpose=purpose)[0]["output"]
                        for name, purpose in (("Plain", None), ("Faded", "LinkedIn")))
        level = lambda movie, at: float(np.abs(sound.decode(movie, at, at + .1)).max())
        self.assertAlmostEqual(level(faded, 1.2 - .2) / level(plain, 1.2 - .2), 1, delta=.02)
        self.assertLess(level(faded, 2.48), .2 * level(plain, 2.48))

    def test_the_same_sound_and_ending_in_two_videos_start_the_third(self):
        movies = [self.edit(f"{name}.mp4", video=self.recording(name), trim=[0, 1])[0] for name in ("one", "two")]
        # “Louder, and let it fade out.” A little different each time.
        for made, loudness, fade in zip(movies, (-16, -15.5), (1, 1.2)):
            opened = self.agent("prepare_edit", video=made["output"], pictures=False)[0]
            again = self.edit(Path(made["output"]).stem + " b.mp4", base=made["output"], version=opened["version"],
                              timeline={**opened["timeline"], "loudness": loudness, "fade_out": fade})[0]
        found = {"chosen_in": {"loudness": "2 of 2 videos", "fade_out": "2 of 2 videos"}, "settings": {"loudness": -15.5, "fade_out": 1.2}}
        self.assertEqual(again["repeated"], [found])
        self.agent("remember", settings=found["settings"], confirmed=True)
        self.assertIn("loudness -15.5 LUFS", self.agent("profile")[1])
        third = self.edit("Three.mp4", video=self.recording("three"), trim=[0, 1])[0]
        self.assertEqual(third["applied"], found["settings"])
        # Cleaning up speech sets a level of its own, so only the cleanup is a choice.
        saved = self.studio(third["output"], settings={"voice_clean": True})
        self.assertEqual([(p["field"], p["value"]) for p in saved["proposals"] if p["kind"] == "defaults" and p["field"] != "length"],
                         [("voice_clean", True)])
