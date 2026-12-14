import copy
import unittest

from framx import review_intent as intent, self_review


def scene():
    shot = dict(kind="clip", start=0, frames=144, mute=True, focus=[.55, .45], fit="crop",
                zoom=None, transition=None, filters=None)
    title = dict(kind="text", text="雪山", position="center", start=0, end=6, fade=.3, opacity=1, size=.07)
    return dict(duration=6, video=[shot], frames=144, fps="24", size=[640, 360], overlays=[title], audio=[],
                filters=None, snap=None, subtitles=[], caption_file=None, captions=False, fade_in=0, fade_out=0)


class Brief(unittest.TestCase):
    def test_negative_constraints_take_priority_in_both_languages(self):
        for brief in ("Draw me close. No zoom, keep the title centered throughout.",
                      "标题全程居中，固定镜头，突出近景。", "Keep everything unchanged.",
                      "Don't crop. Logo at top left.", "别动标题，原样保存", "Static camera. End title centered."):
            for targeted in (True, False):
                with self.subTest(brief=brief, targeted=targeted):
                    self.assertFalse(intent.options(scene(), intent.read(brief, targeted=targeted)))

    def test_one_source_of_truth_for_bounds_and_read_time(self):
        n = scene()
        for start, end in [(0, 6), (.45, 5.4), (2, 4)]:
            n["overlays"][0].update(start=start, end=end)
            snapshot = copy.deepcopy(n)
            offers = intent.options(n, intent.read("剪一个6秒的片头，轻松一点"))
            self.assertTrue(offers)
            opts = self_review.choices(n, [70])
            for offer in offers:
                change, _ = self_review.edit(offer.answer(70, "example"), opts, [70], n, n)
                new = change["overlays"][0]
                self.assertGreaterEqual(new["start"], start)
                self.assertLessEqual(new["end"], end)
                self.assertGreaterEqual(new["end"] - new["start"], 1.8 - .001)
            self.assertEqual(n, snapshot)
        for text in ("A\nB", "長" * 24):
            n["overlays"][0]["text"] = text
            self.assertEqual(intent.title_options(n, intent.read("title")), [])

    def test_opening_payoff_and_fixed_time(self):
        n = scene()
        self.assertEqual(intent.options(n, intent.read("A documentary opener"))[0].values, (0, 2))
        self.assertEqual(intent.options(n, intent.read("最后要有冲击力"))[0].values, (4, 6))
        for brief in ("Title in the last second", "片名在最后两秒出现", "Text at 0:02", "Title for 2s",
                      "Title at the end", "结尾才出标题"):
            self.assertNotIn("time", [o.move for o in intent.options(n, intent.read(brief))])
        self.assertEqual(intent.options(n, intent.read("Opening, wide", targeted=False))[0].values, (4, 6))

    def test_named_titles_protect_wording_style_and_authored_timing(self):
        n = scene()
        title = n["overlays"][0]
        before = copy.deepcopy(n)
        option, = intent.options(n, intent.read("给《雪山》剪个片头。"))
        self.assertEqual(option.move, "title")
        frames = [12, 80]
        controls = self_review.choices(n, frames)
        delta, span = intent.apply(option, 80, controls, frames, n, n)
        self.assertEqual(span, (0, 144))
        new = delta["overlays"][0]
        self.assertEqual(new["text"], title["text"])
        self.assertEqual(new["start"], 0)
        self.assertGreaterEqual(new["end"] - 2 * new["fade"], 2)
        self.assertGreater(new["size"], title["size"])
        self.assertEqual(n, before)
        title.update(text="Glacier", start=.8, end=4.2, position=[.5, .2], size=.07)
        self.assertFalse(intent.title_options(n, intent.read("A teaser called Glacier")))
        title.update(background="#101010BF")
        one, = intent.options(n, intent.read("A teaser called Glacier"))
        self.assertEqual((one.move, one.values[:2]), ("title", (.8, 4.2)))
        for goal in ("A film called Glacier, with a small title.", "Keep the title for Glacier.",
                     "A teaser called Glacier with a centered title.", "《Glacier》片名字体别动。",
                     "A film called Glacier, title for 3 seconds.", "A portrait of Glacier Bay",
                     "A short called Glaciers"):
            with self.subTest(goal=goal):
                self.assertNotIn("title", [o.move for o in intent.options(n, intent.read(goal))])
        for part in (dict(background="#AA8888DD"), dict(bold=False), dict(color="#454545"),
                     dict(opacity=.88), dict(size=.15)):
            self.assertNotIn("title", [o.move for o in intent.options(dict(n, overlays=[dict(title, **part)]),
                                                                     intent.read("A film called Glacier"))])
        with self.assertRaises(ValueError):
            intent.apply(one, 12, controls, frames, n, n)
        # Even a plausible local suggestion is outside the schema for model-supplied controls.
        with self.assertRaises(ValueError):
            self_review.edit(one.answer(80, "Visible"), controls, frames, n, n)

    def test_existing_unboxed_title_is_not_enlarged_for_style_alone(self):
        n = scene()
        for size in (.055, .075, .095):
            for pos in ("center", [.5, .7]):
                n["overlays"][0].update(start=1.2, end=4.8, fade=.5, text="风雪", position=pos, size=size)
                self.assertFalse(intent.title_options(n, intent.read("剪个叫《风雪》的冬日片头")))
        n["overlays"][0].update(start=0, end=6)
        self.assertEqual(intent.title_options(n, intent.read("片名叫《风雪》"))[0].move, "title")

    def test_lateral_move_obeys_vertical_controls(self):
        n = scene()
        for y in (.095, .096, .901, .905):
            n["overlays"][0].update(position=[.5, y], end=2)
            self.assertFalse(intent.title_options(n, intent.read("Portrait")))

    def test_avoid_risky_or_unsupported_material(self):
        n = scene()
        for bad in ({"duration": 21}, {"fps": "2"}, {"video": []}, {"audio": [{"role": "voice"}]}, {"filters": "negate"},
                    {"captions": True}, {"subtitles": [1]}, {"caption_file": {"path": "/secret"}},
                    {"overlays": n["overlays"] * 2}, {"overlays": [{"kind": "image"}]}):
            self.assertFalse(intent.options(dict(n, **bad), intent.read("An opener")))
        for bad in ({"transition": True}, {"mute": False}, {"filters": "fade"}, {"kind": "title"},
                    {"focus": [[.1, .6], [.4, .8]]}):
            self.assertFalse(intent.eligible(dict(n, video=[dict(n["video"][0], **bad)])))

    def test_framing_and_pacing_keep_the_anchor_and_obey_locks(self):
        n = dict(scene(), overlays=[])
        first = n["video"][0]
        self.assertEqual(intent.options(n, intent.read("Intimate portrait"))[0].values, (.55, .45, 1, 1.19))
        first.update(zoom=[1, 1.06])
        self.assertFalse(intent.options(n, intent.read("A strong finish")))
        first.update(zoom=[1, 1.22])
        self.assertFalse(intent.options(n, intent.read("portrait")))
        self.assertEqual(intent.options(n, intent.read("远景，保留空间"))[0].values[2:], (1., 1.))
        first.update(focus="follow", frames=96)
        n["video"].append(dict(first, frames=48, start=96))
        self.assertFalse(intent.options(n, intent.read("Keep the pace. Strong finish.")))
        option, = intent.options(n, intent.read("Strong finish."))
        self.assertEqual(option.move, "pace")
        self.assertGreater(option.values[0], 3.5)
        self.assertLess(option.values[0], 4)
