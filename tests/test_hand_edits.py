"""A person and an agent take turns on one movie. The agent often writes the whole edit out again from memory."""
from pathlib import Path
import shutil
from unittest.mock import patch

from framx import edit_log, review, runs, taste, timeline_diff
from tests.helpers import SessionTestCase, make_index, make_music, make_video, sample_words


class TestHandEdits(SessionTestCase):
    def setUp(self):
        super().setUp()
        a, b, c = (str(make_video(self.media_dir / f"{name}.mp4", duration=4, size="320x180")) for name in "abc")
        song = str(make_music(self.media_dir / "song.wav", 12))
        self.trip = {"size": "320x180", "video": [{"source": a, "in": 0, "out": 2}, {"source": b, "in": 1, "out": 3.5},
                                                  {"source": c, "in": .5, "out": 2.5}],
                     "overlays": [{"text": "Day one", "start": 0, "end": 2, "position": "top"}],
                     "audio": [{"source": song, "role": "music", "gain": -12, "fade_out": 1}]}
        self.label = {"text": "Lisbon", "start": 2, "end": 3, "position": "top-left"}

    def test_an_agent_learns_which_changes_from_studio_its_new_edit_would_lose(self):
        trip = self.edit("Trip.mp4", timeline=self.trip)[0]["output"]
        self.assertNotIn("hand_edits", self.agent("prepare_edit", video=trip, pictures=False)[0])
        self.studio(trip, clips=[{"i": 0}, {"i": 1, "in": 1, "out": 2.6}],
                    overlays=[{"i": 0, "text": "Day 1", "start": 0, "end": 2, "position": [.5, .3]},
                              {"text": "The end", "start": 2.5, "end": 3.5, "position": "bottom"}],
                    audio=[{"i": 0, "gain": -18, "fade_out": 1}])
        by_hand = """/video/1 b.mp4 out 3.5 → 2.6
c.mp4 [0.5–2.5] removed, was /video/2
/overlays/0 text "Day one" → "Day 1", position top → [0.5, 0.3]
/overlays/1 "The end" added
/audio/0 song.wav gain -12 → -18
"""
        opened, text = self.agent("prepare_edit", video=trip, pictures=False)
        self.assertIn("The user changed this movie in Studio, 6 changes.\n" + by_hand, text)

        # “Label the second shot.” The agent adds it to the timeline it remembers from its first call.
        remembered = {**self.trip, "overlays": [*self.trip["overlays"], self.label]}
        plan, text = self.edit("Labelled.mp4", timeline=remembered, dry_run=True)
        self.assertIn("The user changed Trip.mp4 in Studio. This edit undoes 6 changes.\n" + by_hand
                      + f"To keep them, pass {trip} as video and make only the new change.", text)
        self.assertEqual(plan["hand_edits"], opened["hand_edits"])
        self.assertEqual(opened["hand_edits"]["version"], opened["version"])

        kept = self.edit("Labelled.mp4", video=trip, add_text=self.label)[0]
        self.assertNotIn("hand_edits", kept)
        before, after = (review.record(movie) for movie in (trip, kept["output"]))
        self.assertEqual(timeline_diff.as_text(timeline_diff.changes(before, after)), ['/overlays/2 "Lisbon" added'])

    def test_an_agent_changes_a_saved_edit_without_writing_it_out(self):
        trip = self.edit("Trip.mp4", timeline={**self.trip, "overlays": [*self.trip["overlays"], self.label]})[0]["output"]
        self.studio(trip, audio=[{"i": 0, "gain": -18, "fade_out": 1}])
        version = self.agent("prepare_edit", video=trip, pictures=False)[0]["version"]
        # “Make the title yellow, let the picture fade out and take the label off.” None of it has a field in the saved edit yet.
        made, text = self.edit("Trip 2.mp4", base=trip, version=version, replace={
            "/overlays/0/color": "#FFD60A", "/fade_out": .5, "/overlays/1": None})
        self.assertIn('''3 timeline changes from the base.
/overlays/0 "Day one" color #FFFFFF → #FFD60A
"Lisbon" removed, was /overlays/1
/fade_out 0 → 0.5''', text)
        self.assertEqual(review.record(made["output"])["timeline"]["audio"][0]["gain"], -18)
        silent = self.edit("Trip 3.mp4", base=made["output"], version=made["version"], replace={"/audio/0": None})[1]
        self.assertIn("song.wav removed, was /audio/0", silent)

    def test_a_new_chat_keeps_a_studio_cut_and_declines_a_stale_rewrite(self):
        movie = self.edit("Trip.mp4", timeline=self.trip)[0]["output"]
        self.studio(movie, clips=[{"i": 0}, {"i": 1, "in": 1, "out": 2.6}],
                    overlays=[{"i": 0, "text": "Day one", "start": 0, "end": 2, "position": [.5, .3]}])
        now = self.agent("prepare_edit", video=movie, pictures=False)[0]
        stale = {"base": movie, "version": now["version"], "timeline": self.trip}
        plan = self.edit("New.mp4", dry_run=True, **stale)[0]
        self.assertEqual(plan["hand_edits"]["total_edits"], 3)
        with patch("framx.render._encode") as encode, self.assertRaisesRegex(AssertionError, "undoes changes saved in Studio"):
            self.edit("New.mp4", **stale)
        encode.assert_not_called()
        self.assertFalse((self.root / "New.mp4").exists())
        titled = self.edit("New.mp4", video=movie, replace_text=["Day one", "Lisbon"])[0]
        resized = self.edit("Tall.mp4", video=titled["output"], size="180x320", fit="pad")[0]
        opened, text = self.agent("prepare_edit", video=resized["output"], pictures=False)
        self.assertEqual(opened["earlier_studio_edits"], now["hand_edits"])
        self.assertIn("Earlier Studio save of Trip.mp4", text)
        self.assertEqual(len(opened["timeline"]["video"]), 2)
        self.assertEqual(opened["timeline"]["overlays"][0]["text"], "Lisbon")
        with self.assertRaisesRegex(AssertionError, "undoes changes saved in Studio"):
            self.edit("Lost.mp4", base=resized["output"], version=opened["version"], timeline=self.trip)
        self.assertFalse((self.root / "Lost.mp4").exists())
        # An explicit targeted request can reverse a previous decision.
        explicit = self.edit("Put back.mp4", base=movie, version=now["version"], replace={"/overlays/0/position": "top"})[0]
        self.assertEqual(review.record(explicit["output"])["request"]["overlays"][0]["position"], "top")

    def test_subtitle_then_portrait_then_music_keep_the_manual_cut(self):
        initial = {**self.trip, "subtitles": [{"start": .2, "end": 1.8, "text": "The harbor"}]}
        movie = self.edit("Trip.mp4", timeline=initial)[0]["output"]
        self.studio(movie, clips=[{"i": 0}, {"i": 2}],
                    overlays=[{**self.trip["overlays"][0], "i": 0, "position": [.5, .24]}])
        revised = self.edit("Words.mp4", video=movie, replace_text=["harbor", "harbour"])[0]
        self.assertEqual(review.record(revised["output"])["request"]["overlays"][0]["position"], [.5, .24])
        tall = self.edit("Phone.mp4", video=revised["output"], size="360x640")[0]
        # Reshaping anchors the upper edge of a title near the top. Its centre moves with its type size.
        placement = review.record(tall["output"])["request"]["overlays"][0]["position"]
        self.assertEqual(placement[0], .5)
        self.assertAlmostEqual(placement[1], .24, delta=.02)
        new = make_music(self.media_dir / "second.wav", 5)
        final = self.edit("Final.mp4", video=tall["output"], audio={"source": str(new), "replace": True})[0]
        recorded = review.record(final["output"])["request"]
        self.assertEqual([Path(c["source"]).name for c in recorded["video"]], ["a.mp4", "c.mp4"])
        self.assertEqual(recorded["subtitles"][0]["text"], "The harbour")
        self.assertEqual(recorded["overlays"][0]["position"], placement)
        self.assertEqual([Path(c["source"]).name for c in recorded["audio"]], ["second.wav"])
        self.assertEqual(final["size"], [360, 640])
        self.assertEqual(final["frames"], tall["frames"])

    def test_many_timing_changes_do_not_hide_a_manual_correction(self):
        shifts = [{"path": f"/subtitles/{i}/start", "before": i + 1, "after": i} for i in range(30)]
        correction = {"path": "/subtitles/28/text", "before": "Fist", "after": "First"}
        rows = shifts + [correction]
        listed = timeline_diff.listed(rows)
        self.assertEqual((len(listed["edits"]), listed["total_edits"]), (12, 31))
        self.assertIn(correction, listed["edits"])
        self.assertEqual(rows[-1], correction)

    def test_the_page_knows_which_shot_says_each_word_of_a_written_line(self):
        talk = make_video(self.media_dir / "talk.mp4", duration=3, size="320x180")
        make_index(talk, sample_words())
        lines = [{"start": .1, "end": 1, "text": "Hello world."}, {"start": 1.1, "end": 2, "text": "Build it fast.\nConstruye rápido"}]
        shots = [{"source": str(talk), "in": .2, "out": 1.3}, {"source": str(talk), "in": 1.6, "out": 2.7}]
        spoken = self.edit("Talk.mp4", timeline={"size": "320x180", "video": shots, "subtitles": lines})[0]["output"]
        said = lambda movie: [[w.get("said") for w in line["words"]] for line in self.page(movie)["subtitles"]]
        self.assertEqual(said(spoken), [[[0, .425], [0, .865]], [[1, 1.825], None, [1, 2.3], None, None]])
        # Narration goes on under a cut in the picture, so its lines keep their words.
        still = [{**shots[0], "source": str(self.trip["video"][0]["source"])}, {**shots[1], "source": str(self.trip["video"][1]["source"])}]
        told = self.edit("Told.mp4", timeline={"size": "320x180", "video": still, "subtitles": lines[:1],
                                               "audio": [{"source": str(talk), "role": "voice", "in": .2}]})[0]["output"]
        self.assertEqual(said(told), [[None, None]])

    def test_a_review_tells_the_agent_every_change(self):
        trip = self.edit("Trip.mp4", timeline=self.trip)[0]["output"]
        saved = self.studio(trip, overlays=[{"i": 0, "text": "Day one", "start": .5, "end": 2, "position": "bottom"}],
                            audio=[{"i": 0, "gain": -18, "fade_out": 2}])
        lines = ['/overlays/0 "Day one" start 0 → 0.5, position top → bottom', "/audio/0 song.wav gain -12 → -18, fade_out 1 → 2"]
        self.assertEqual(timeline_diff.as_text(saved["edits"]), lines)  # as the page lists them
        self.assertEqual((saved["changes"], saved["cost"]["total"], saved["cost"]["clips"]), ([], 2, 2))
        told = self.agent("feedback", video=trip)[1].splitlines()
        self.assertEqual(told[1:4], [*("- " + line for line in lines), "edit cost 2: 0 words of speech, 0 settings, 0 caption words, 2 timeline changes"])

        # A second turn in the app's assistant that only moves the title shows up in the conversation too.
        before = review.record(trip)
        self.edit("Trip 2.mp4", video=trip, version=str(before["mtime"]),
                  replace={"/overlays/0/position": "top"})
        shown = runs._record_chat_edit(before, trip, str(self.root / "Trip 2.mp4"), "Put the title back on top")
        self.assertEqual(timeline_diff.as_text(shown["edits"]), ['/overlays/0 "Day one" position bottom → top'])
        self.assertIn('- user asked the assistant: "Put the title back on top" (applied)\n- /overlays/0 "Day one" position bottom → top',
                      self.agent("feedback")[1])

    def test_a_renamed_movie_takes_its_reviews_along(self):
        trip = Path(self.edit("Trip.mp4", timeline=self.trip)[0]["output"])
        self.studio(trip, audio=[{"i": 0, "gain": -18, "fade_out": 1}])
        anna = trip.rename(self.root / "For Anna.mp4")
        ask = lambda movie: self.agent("feedback", video=str(movie))[1]
        told = ask(anna)
        self.assertIn(" of For Anna.mp4, saved ", told)
        self.assertIn("/audio/0 song.wav gain -12 → -18", told)
        # The app also follows a new name when it lists the movies. The agent still asks by the name that it knows.
        self.studio(anna, audio=[{"i": 0, "gain": -20, "fade_out": 1}])
        final = anna.rename(self.root / "Final.mp4")
        review.follow_renames()
        told = ask(anna)
        self.assertIn(" of Final.mp4, saved ", told)
        self.assertIn("/audio/0 song.wav gain -18 → -20", told)
        self.assertIn("no new review of Final.mp4 (2 seen before)", ask(final))
        self.assertIn("no new review of Trip.mp4 (2 seen before)", ask(trip))
        self.assertIn("no new review of Trip.mp4:", ask(shutil.copy2(final, trip)))  # a copy has none, whatever its name
        self.assertIn("Finl.mp4: no such file", ask(self.root / "Finl.mp4"))

    def test_a_review_of_speech_tells_the_words_first_and_its_cuts_last(self):
        talk = make_video(self.media_dir / "talk.mp4")
        make_index(talk, sample_words())
        movie = self.edit("Talk.mp4", timeline={"video": [{"source": str(talk), "in": .1, "out": 2.8}], "captions": True,
                                                "overlays": [{"text": "Hello", "start": 0, "end": 1}]})[0]["output"]
        saved = self.studio(movie, clips=[{"i": 0, "in": 1.5, "out": 2.8}], overlays=[{"i": 0, "text": "Hello", "start": 0, "end": .8}])
        self.assertEqual(saved["changes"], [{"op": "drop", "s": .3, "text": "Hello world."}])
        self.assertEqual(timeline_diff.as_text(saved["edits"]), ['/overlays/0 "Hello" end 1 → 0.8', "/video/0 talk.mp4 in 0.1 → 1.5"])
        self.assertEqual(saved["cost"], {"words": 2, "settings": 0, "spellings": 0, "clips": 1, "total": 3})
        [logged] = edit_log.edits(movie)
        self.assertEqual(taste.told(logged["ops"], logged),
                         ['dropped "Hello world." (at 0.30 s)', *timeline_diff.as_text(saved["edits"])])

    def test_a_loss_is_reported_once_and_never_for_another_movie(self):
        trip = self.edit("Trip.mp4", timeline=self.trip)[0]["output"]
        self.studio(trip, clips=[{"i": 0}, {"i": 1, "in": 1, "out": 2.6}, {"i": 2}])
        plan = lambda **edit: self.edit("Next.mp4", dry_run=True, **edit)[0].get("hand_edits")
        video = self.trip["video"]
        self.assertIsNone(plan(timeline={**self.trip, "video": [video[0], {**video[1], "out": 2.6}, video[2]]}))
        self.assertIsNone(plan(timeline={"size": "320x180", "video": [{**video[1], "in": 0, "out": .9}]}))

        lost = self.edit("Again.mp4", timeline=self.trip)[0]
        self.assertEqual((lost["status"], lost["hand_edits"]["video"], lost["hand_edits"]["total_edits"]), ("needs_review", trip, 1))
        self.assertIsNone(plan(timeline=self.trip))  # the last cut left it out too, and said so
        self.edit("Kept.mp4", video=trip, add_text=self.label)
        self.assertEqual(plan(timeline=self.trip)["total_edits"], 1)  # now the last cut has it
