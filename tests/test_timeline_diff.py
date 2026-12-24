"""A revision has to say exactly what changed, whoever made it."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from framx import timeline
from framx.timeline_diff import aligned, as_text, changes, places, shared, undone
from tests.helpers import make_music, make_video


class TestTimelineDiff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(prefix="framx-test-")
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name).resolve()
        a, b, c = (str(make_video(cls.root / f"{name}.mp4", duration=4, size="320x180")) for name in "abc")
        cls.song = str(make_music(cls.root / "song.wav", 12))
        cls.base = {"size": "320x180",
                    "video": [{"source": a, "in": 0, "out": 2}, {"source": b, "in": 1, "out": 3.5}, {"source": c, "in": .5, "out": 2.5}],
                    "overlays": [{"text": "Day one", "start": 0, "end": 2, "position": "top"}],
                    "audio": [{"source": cls.song, "role": "music", "gain": -12, "fade_out": 1}]}

    def side(self, request):
        return {"request": request, "timeline": timeline.normalize(request)}

    def rows(self, after, before=None):
        return changes(self.side(before or self.base), self.side(after))

    def edited(self, change):
        after = deepcopy(self.base)
        change(after)
        return self.rows(after)

    def test_each_hand_edit_is_one_row_even_when_the_number_of_items_changes(self):
        def studio(tl):
            tl["video"][1]["out"] = 2.6
            del tl["video"][2]
            tl["overlays"][0].update(text="Day 1", position=[.5, .3])
            tl["overlays"].append({"text": "The end", "start": 2.5, "end": 3.5, "position": "bottom"})
            tl["audio"][0]["gain"] = -18.0
            # The editor writes these out on every save. None of them changes the movie.
            tl["audio"][0]["fade_out"] = 1.0
            tl.update(size="source", captions=False, caption_style=None, length=None)

        rows = self.edited(studio)
        self.assertEqual(rows, [
            {"path": "/video/1/out", "item": "b.mp4", "before": 3.5, "after": 2.6},
            {"path": "/video/2", "item": "c.mp4 [0.5–2.5]", "action": "removed"},
            {"path": "/overlays/0/text", "before": "Day one", "after": "Day 1"},
            {"path": "/overlays/0/position", "item": '"Day 1"', "before": "top", "after": [.5, .3]},
            {"path": "/overlays/1", "item": '"The end"', "action": "added"},
            {"path": "/audio/0/gain", "item": "song.wav", "before": -12, "after": -18}])
        self.assertEqual(as_text(rows), [
            "/video/1 b.mp4 out 3.5 → 2.6", "c.mp4 [0.5–2.5] removed, was /video/2",
            '/overlays/0 text "Day one" → "Day 1", position top → [0.5, 0.3]', '/overlays/1 "The end" added',
            "/audio/0 song.wav gain -12 → -18"])

    def test_the_same_movie_written_another_way_has_no_changes(self):
        def rewrite(tl):
            tl["video"][0].update({"in": 0.0, "speed": 1, "mute": False, "gain": 0, "transition": None})
            tl["video"][1].update({"in": 1.0003, "source": str(self.root / ".." / self.root.name / "b.mp4")})
            tl["overlays"][0].update(opacity=1, bold=True, color="#ffffff", fade=0)
            tl.update(fps=30, fade_in=0, loudness=-14, subtitles=[], captions=False, purpose="reel")

        self.assertEqual(self.edited(rewrite), [])

    def test_a_moved_clip_keeps_its_edits_and_the_others_keep_their_place(self):
        def move(tl):
            clip = tl["video"].pop(2)
            tl["video"].insert(0, {**clip, "out": 2, "transition": None})

        self.assertEqual(as_text(self.edited(move)), ["/video/0 c.mp4 moved from /video/2, out 2.5 → 2"])

    def test_a_clip_that_takes_anothers_place_is_a_replacement(self):
        spare = str(self.root / "a.mp4")
        rows = self.edited(lambda tl: tl["video"].__setitem__(1, {"source": spare, "in": 2.5, "out": 4}))
        self.assertEqual(rows, [{"path": "/video/1", "before": "b.mp4 [1–3.5]", "after": "a.mp4 [2.5–4]"}])
        self.assertEqual(as_text(rows), ["/video/1 b.mp4 [1–3.5] → a.mp4 [2.5–4]"])

    def test_repeated_cards_match_in_order(self):
        gap, clips = {"color": "#000000", "duration": .5}, self.base["video"]
        before = {**self.base, "video": [gap, clips[0], gap, clips[1], gap, clips[2]]}
        self.assertEqual(self.rows({**before, "video": before["video"][1:]}, before),
                         [{"path": "/video/0", "item": "#000000", "action": "removed"}])

    def test_a_setting_of_the_whole_movie_is_not_repeated_for_each_clip(self):
        rows = self.edited(lambda tl: tl.update(size="180x320", fit="blur"))
        self.assertEqual([(r["path"], r["after"]) for r in rows], [("/size", "180x320"), ("/fit", "blur")])
        tall = {**self.base, "size": "180x320", "fit": "crop", "video": [*self.base["video"][:2], {**self.base["video"][2], "fit": "auto"}]}
        wide = {**self.base, "fit": "auto"}  # the last shot has that one from the movie now
        for before, after in ((tall, wide), (wide, tall)):
            self.assertEqual([r["path"] for r in self.rows(after, before)], ["/size", "/fit"])

    def test_title_cards_and_nested_values_name_the_changed_part(self):
        before = {**self.base, "video": [{"title": ["Spring", "2026"], "duration": 2}, *self.base["video"]]}
        after = deepcopy(before)
        after["video"][0] = {"title": ["Summer", "2026"]}
        after["video"][1]["look"] = {"contrast": 1.2}
        after["video"][2]["transition"] = {"type": "fade", "duration": .5}
        self.assertEqual(self.rows(after, before), [
            {"path": "/video/0/title/0", "before": "Spring", "after": "Summer"},
            {"path": "/video/0/duration", "item": '"Summer / 2026"', "before": 2, "after": 2.5},
            {"path": "/video/1/look", "item": "a.mp4", "before": None, "after": {"contrast": 1.2}},
            {"path": "/video/2/transition", "item": "b.mp4", "before": None, "after": {"type": "fade", "duration": .5}}])

    def test_a_later_edit_loses_only_what_it_still_has_the_old_way(self):
        first, second = deepcopy(self.base), deepcopy(self.base)
        second["video"].insert(0, second["video"].pop())
        second["video"][2]["out"] = 2.6
        second["overlays"][0].update(text="Day 1", position=[.5, .3])
        second["overlays"].append({"text": "The end", "start": 2.5, "end": 3.5, "position": "bottom"})
        second.update(captions=True)
        before, after = self.side(first), self.side(second)
        self.assertEqual(undone(before, after, before), changes(before, after))
        self.assertEqual(undone(before, after, after), [])

        later = deepcopy(first)  # trims the same shot its own way, rewords the title and has another one near the end
        later["video"][1]["out"] = 3
        later["overlays"][0]["text"] = "Friday"
        later["overlays"].append({"text": "Thanks", "start": 2.5, "end": 3.5, "position": "top"})
        self.assertEqual(as_text(undone(before, after, self.side(later))), [
            "/video/0 c.mp4 moved from /video/2", '/overlays/0 "Day 1" position top → [0.5, 0.3]',
            '/overlays/1 "The end" added', "/captions none → true"])

    def test_each_item_is_found_again_in_an_edit_made_from_it(self):
        def found(change):
            after = deepcopy(self.base)
            change(after)
            return places(self.side(self.base), self.side(after))

        def shorter(tl):
            a, b, _ = tl["video"]
            tl["video"] = [{**b, "out": 1.8}, {**b, "in": 2.5}, {**a, "in": .5}]  # b lost its middle and moved, c is out
            tl["overlays"] = [{"text": "Hello", "start": 3, "end": 4}, {"text": "Day 1", "start": 0, "end": 2, "position": "top"}]
        self.assertEqual(found(shorter), {"places": {"video": [[2], [0, 1], []], "overlays": [[1]], "audio": [[0]], "subtitles": []},
                                          "gone": {"video": {2: "c.mp4 [0.5–2.5]"}, "overlays": {}, "audio": {}, "subtitles": {}}})
        again = found(lambda tl: tl["video"].append(tl["video"][1]))  # the same moments a second time are another shot
        self.assertEqual(again["places"]["video"], [[0], [1], [2]])

    def test_two_cuts_are_the_same_movie_when_most_of_the_picture_is(self):
        a, b, c = self.base["video"]
        play = lambda *clips: timeline.normalize({**self.base, "video": list(clips), "overlays": []})
        whole = play(a, b, c)
        self.assertEqual(shared(whole, whole), 1)
        self.assertAlmostEqual(shared(whole, play(b, a, {**c, "out": 1.5})), 2.5 / 3)
        self.assertAlmostEqual(shared(whole, play(b)), 1 / 3)
        self.assertEqual(shared(whole, play({**a, "in": 3, "out": 4})), 0)

    def test_what_stayed_lines_up_at_its_new_place(self):
        a, b, c = self.base["video"]  # 60, 75 and 60 frames
        card = {"title": "Spring", "duration": 1}
        play = lambda *clips: timeline.normalize({**self.base, "fps": 30, "video": list(clips), "overlays": []})
        rows = lambda before, after: [(first, end, shift, round(lag, 3)) for first, end, shift, lag, _ in aligned(before, after)]
        whole = play(a, b, c)
        self.assertEqual(rows(whole, whole), [(0, 60, 0, 0), (60, 135, 0, 0), (135, 195, 0, 0)])
        self.assertEqual(rows(whole, play(a, c)), [(0, 60, 0, 0), (60, 120, 75, 2.5)])
        self.assertEqual(rows(whole, play(a, {**b, "out": 2}, {**b, "in": 3}, c)),
                         [(0, 60, 0, 0), (60, 90, 0, 0), (90, 105, 30, 1), (105, 165, 30, 1)])
        self.assertEqual(rows(whole, play(a, card, b, c)), [(0, 60, 0, 0), (90, 165, -30, -1), (165, 225, -30, -1)])
        # Another shot of the same length keeps the place of the one it replaces, and a faster one does not.
        self.assertEqual(rows(whole, play(a, {**a, "in": 1, "out": 3.5}, {**c, "out": 1.5})), [(0, 60, 0, 0), (60, 135, 0, 0), (135, 165, 0, 0)])
        self.assertEqual(rows(whole, play(a, {**b, "speed": 1.25}, c)), [(0, 60, 0, 0), (120, 180, 15, .5)])
        # The longest order counts when shots change places.
        self.assertEqual(rows(whole, play(b, a, c)), [(0, 75, 60, 2), (135, 195, 0, 0)])
        backwards = {**b, "reverse": True}
        self.assertEqual(rows(play(backwards), play({**backwards, "out": 3})), [(0, 60, 15, .5)])
        self.assertEqual(rows(whole, timeline.normalize({**self.base, "fps": 25})), [])

    def test_subtitles_and_caption_words_are_compared_by_their_words(self):
        lines = [{"start": i, "end": i + 1, "text": f"Line {i}"} for i in range(6)]
        later = [{**x, "start": x["start"] + .25, "end": x["end"] + .25} for x in lines[1:]]
        later[2]["text"] = "Line three"
        rows = self.rows({**self.base, "subtitles": later}, {**self.base, "subtitles": lines})
        self.assertIn({"path": "/subtitles/2/text", "before": "Line 3", "after": "Line three"}, rows)
        self.assertIn({"path": "/subtitles/0", "item": '"Line 0"', "action": "removed"}, rows)
        self.assertEqual(len(rows), 5 * 2 + 2)

        words = [{"w": w, "s": i / 2, "e": i / 2 + .4} for i, w in enumerate("We bild it by hand".split())]
        fixed = [{**words[1], "w": "build", "s": 0, "e": .4}, *words[2:]]  # the cut also dropped the first word
        rows = self.rows({**self.base, "caption_words": fixed}, {**self.base, "caption_words": words})
        self.assertEqual(rows, [{"path": "/caption_words/0/w", "before": "We bild", "after": "build"}])


if __name__ == "__main__":
    unittest.main()
