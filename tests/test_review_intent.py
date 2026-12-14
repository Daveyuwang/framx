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
