"""English captions break between phrases, as subtitle guides ask, and an edit from before keeps the lines its user has seen."""
import json
import unittest
from unittest import mock

from framx import captioning, edit, headless, phrases, render
from tests.helpers import IsolatedTestCase, make_index, make_video, sample_words

SAID = "So I'm a BM3, so my main job is to be a crewman and to actually drive the boats."
KNOWS_ENGLISH = bool((phrases.classes(("The boat is ready.",)) or [[]])[0])


def timed(text, each=.3):
    return [dict(sample_words()[0], w=w, s=round(i * each, 3), e=round((i + 1) * each - .02, 3), on=round(i * each, 3),
                 off=round((i + 1) * each - .02, 3), cut_after=round((i + 1) * each, 3)) for i, w in enumerate(text.split())]


def lines(text, limit=19, rows=2, **kw):
    words = timed(text)
    return [t for _, _, t in captioning.plain(edit.caption_rows([(words, 0, words[-1]["e"], 0, 1)], limit, rows, **kw))]


class TestPhrases(IsolatedTestCase):
    def test_words_that_belong_together_cost_more_to_part_than_a_place_between_phrases(self):
        def cost(left, right, kind, then):
            return phrases.cost(left, right, (kind, kind), (then, then))
        for left, right, kind, then in (("the", "boats", "Determiner", "Noun"), ("for", "the", "Preposition", "Determiner"),
                                        ("and", "to", "Conjunction", "Preposition"), ("to", "drive", "Particle", "Verb")):
            self.assertEqual(cost(left, right, kind, then), phrases.WORST, (left, right))
        for left, right, kind, then in (("main", "job", "Adjective", "Noun"), ("weather", "analysts", "Noun", "Noun"),
                                        ("11", "hours", "Number", "Noun"), ("we", "are", "Pronoun", "Verb"),
                                        ("will", "be", "Verb", "Verb"), ("set", "up", "Verb", "Particle"),
                                        ("come", "back", "Verb", "Adverb"), ("tell", "me", "Verb", "Pronoun"),
                                        ("very", "good", "Adverb", "Adjective")):
            self.assertGreaterEqual(cost(left, right, kind, then), phrases.BAD, (left, right))
        self.assertGreaterEqual(phrases.cost("we're", "going", ("Pronoun", "Verb"), ("Verb", "Verb")), phrases.BAD)
        for left, right, kind, then in (("BM3,", "so", "Noun", "Preposition"), ("crewman", "and", "Noun", "Conjunction"),
                                        ("people", "who", "Noun", "Pronoun"), ("share", "with", "Verb", "Preposition"),
                                        ("up", "event", "Particle", "Noun"), ("job", "is", "Noun", "Verb")):
            self.assertLess(cost(left, right, kind, then), .3, (left, right))

    def test_the_captions_of_a_line_are_chosen_together_and_fit(self):
        words = [(i * .4, i * .4 + .38, w, False) for i, w in enumerate("aaaa bbbb cccc dddd eeee ffff gggg hhhh".split())]
        breaks = [0, 1, 1, -.3, 1, 1, 1, 1]
        said = lambda found: [[edit.join(w[2] for w in row) for row in cue] for cue in found]
        self.assertEqual(said(phrases.captions(words, 14, breaks))[0], ["aaaa bbbb cccc"])
        self.assertEqual(said(phrases.captions(words, 14, breaks, rows=1))[0], ["aaaa bbbb cccc"])
        for limit in (9, 14, 19):
            for cue in said(phrases.captions(words, limit, breaks)):
                self.assertLessEqual(len(cue), 2)
                self.assertTrue(all(len(row) <= limit for row in cue), cue)
        kept = phrases.captions(words, 14, breaks, together={3})  # inside a key phrase, even where a break costs least
        self.assertFalse([cue for cue in kept for row in cue if row[0][2] == "dddd"])
        self.assertIsNone(phrases.captions([(0, 1, "a" * 30, False), (1, 2, "b", False)], 14, [0, 0], together={1}))

    @unittest.skipUnless(KNOWS_ENGLISH, "this Mac has no English model")
    def test_english_speech_breaks_between_phrases(self):
        self.assertEqual(lines(SAID), ["So I'm a BM3,\nso my main", "job\nis to be a crewman", "and to actually\ndrive the boats."])
        self.assertEqual(lines(SAID, phrased=True), ["So I'm a BM3,", "so my main job\nis to be a crewman", "and to actually\ndrive the boats."])
        self.assertIn("a second kind", " ".join(lines("But there's a second kind of procrastination that happens in situations when there is "
                                                      "no deadline.", phrased=True)).replace("\n", " | "))
        key = lines("We set up three event listeners for the crossing", keywords=["listeners for"], phrased=True)
        self.assertTrue(any("listeners for" in row for cue in key for row in cue.split("\n")), key)

    def test_a_language_without_a_model_and_a_mac_without_a_compiler_break_as_before(self):
        text = "Nada de lo que hicimos ayer con el barco nuevo sirve para la salida de esta noche"
        with mock.patch.object(phrases, "classes", return_value=[[]]):
            self.assertEqual(lines(text, phrased=True), lines(text))
        with mock.patch.object(phrases, "classes", return_value=None):
            self.assertEqual(lines(SAID, phrased=True), lines(SAID))
        chinese = "兔子不会发出笑声，但是它们会用后腿跺地来提醒同伴。"
        self.assertEqual(lines(chinese, phrased=True), lines(chinese))

    @unittest.skipUnless(KNOWS_ENGLISH, "this Mac has no English model")
    def test_an_edit_keeps_the_lines_its_user_has_seen_until_its_shape_changes(self):
        video = make_video(self.media_dir / "talk.mp4", duration=6, size="180x320")
        make_index(video, timed(SAID))
        cues = lambda path: [text for _, _, text in json.loads(render.record_path(path).read_text())["cues"]]
        with mock.patch.object(captioning, "by_phrase", return_value=False):  # as framx 0.10 saved it
            headless.edit_video(str(self.root / "before.mp4"), video=str(video), captions=True, sidecars="none", check="media")
        was = cues(self.root / "before.mp4")
        self.assertEqual(was[0], "So I'm a BM3,\nso my main")
        headless.edit_video(str(self.root / "titled.mp4"), video=str(self.root / "before.mp4"), add_text={"text": "Crew", "end": 1},
                            sidecars="none", check="media")
        self.assertEqual(cues(self.root / "titled.mp4"), was)
        headless.edit_video(str(self.root / "square.mp4"), video=str(self.root / "titled.mp4"), size="1:1", sidecars="none", check="media")
        self.assertIn("so my main job", " ".join(cues(self.root / "square.mp4")).replace("\n", " "))
        self.assertFalse([t for t in cues(self.root / "square.mp4") if t.endswith(("main", "the", "a", "to"))])
        track = [{"source": "speech", "language": "en"}]  # lines that viewers switch on keep their breaks too
        tracked = lambda path: [text for _, _, text in json.loads(render.record_path(path).read_text())["timeline"]["subtitle_tracks"][0]["lines"]]
        with mock.patch.object(captioning, "by_phrase", return_value=False):
            headless.edit_video(str(self.root / "track.mp4"), video=str(video), subtitle_tracks=track, sidecars="none", check="media")
        for name, source in (("shown.mp4", "track.mp4"), ("again.mp4", "shown.mp4")):
            headless.edit_video(str(self.root / name), video=str(self.root / source), add_text={"text": "Crew", "end": 1}, sidecars="none", check="media")
            self.assertEqual(tracked(self.root / name), tracked(self.root / "track.mp4"))
        headless.edit_video(str(self.root / "fresh.mp4"), video=str(video), subtitle_tracks=track, sidecars="none", check="media")
        self.assertNotEqual(tracked(self.root / "fresh.mp4"), tracked(self.root / "track.mp4"))
        headless.edit_video(str(self.root / "new.mp4"), video=str(video), captions=True, sidecars="none", check="media")
        self.assertEqual(cues(self.root / "new.mp4")[1], "so my main job\nis to be a crewman")
        headless.edit_video(str(self.root / "later.mp4"), video=str(self.root / "new.mp4"), add_text={"text": "Crew", "end": 1},
                            sidecars="none", check="media")
        self.assertEqual(cues(self.root / "later.mp4"), cues(self.root / "new.mp4"))
