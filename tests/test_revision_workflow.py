"""Check the exported streams and review choices using the real encoder."""
import json
import os
import shutil
from unittest import mock

from framx import media, memory, proposals, render, review, revision, runs
from tests.helpers import IsolatedTestCase, make_music, make_video


class TestRevisionWorkflow(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.src = make_video(self.media_dir / "input.mp4", size="320x180", fps=24)
        self.cut = dict(size="320x180", fps=24, captions=False, loudness=False,
                        video=[{"source": str(self.src), "in": 0, "out": 3}])
        self.movie = self.root / "edit.mp4"
        self.title = [{"text": "Ending", "start": 2, "end": 3}]
        self.mute = [{**self.cut["video"][0], "mute": True}]

    def test_copy_streams_and_compare_to_clean_build(self):
        render.render_timeline(self.cut, self.movie)
        music = make_music(self.root / "music.wav")
        with_music = dict(self.cut, audio=[dict(source=str(music), role="music")])
        with mock.patch.object(render, "graph", side_effect=AssertionError("re-encoded the picture")):
            sound = render.render_timeline(with_music, self.movie)
        self.assertEqual(sound["reused"], "picture")
        titled = dict(with_music, overlays=self.title)
        with mock.patch.object(render.sound, "mix", side_effect=AssertionError("remixed the sound")):
            picture = render.render_timeline(titled, self.movie)
        self.assertEqual(picture["reused"], "mix")
        fresh = self.root / "fresh.mp4"
        render.render_timeline(titled, fresh)
        report = revision.compare(fresh, self.movie)
        self.assertFalse(report["changes"])
        self.assertIn("checksums match", report["coverage"][0]["reason"])

    def test_no_reuse_from_draft_adoption_or_same_timestamp_substitution(self):
        render.render_timeline(self.cut, self.movie, draft=True)
        marked = dict(self.cut, overlays=self.title)
        self.assertIsNone(render.render_timeline(marked, self.movie)["reused"])
        previous = review.record(self.movie)
        self.assertIsNone(render.reusable_stream({**previous, "outside": ["graded"]}, self.movie, previous["layout"]))
        shutil.copyfile(self.src, self.movie)
        os.utime(self.movie, ns=(previous["mtime"], previous["mtime"]))
        self.assertIsNone(render.render_timeline(self.cut, self.movie)["reused"])

    def test_changed_source_and_sound_driven_graph_invalidate_picture(self):
        render.render_timeline(self.cut, self.movie)
        make_video(self.src, size="320x180", fps=24, tone_hz=790)
        self.assertIsNone(render.render_timeline(dict(self.cut, video=self.mute), self.movie)["reused"])
        for chain, reused in (("hflip", "picture"), ("geq=lum=lum(X\\,Y):cb=128:cr=128", None)):  # one that framx knows, one it does not
            filtered = dict(self.cut, filters=chain)
            render.render_timeline(filtered, self.movie)
            self.assertEqual(render.render_timeline(dict(filtered, video=self.mute), self.movie)["reused"], reused, chain)

    def test_missing_delivery_falls_back_to_a_full_render(self):
        render.render_timeline(self.cut, self.movie)
        self.movie.unlink()
        rebuilt = render.render_timeline(dict(self.cut, video=self.mute), self.movie)
        self.assertIsNone(rebuilt["reused"])
        self.assertTrue(self.movie.is_file())

    def test_waveform_needs_the_uncompressed_mix(self):
        render.render_timeline(self.cut, self.movie)
        waves = [{"waveform": "mix", "box": [.1, .4, .8, .2]}]
        rebuilt = render.render_timeline(dict(self.cut, overlays=waves), self.movie)
        self.assertIsNone(rebuilt["reused"])

    def test_focus_is_advisory_and_never_hides_a_failed_protection(self):
        render.render_timeline(self.cut, self.movie)
        revised = self.root / "revised.mp4"
        render.render_timeline(dict(self.cut, video=self.mute, overlays=self.title), revised)
        hints = [dict(track="mix", label="Sound", at=.5), dict(track="picture", label="Fiction", at=.5),
                 dict(track="picture", label="Closing shot", at=2.5)]
        result = revision.compare(self.movie, revised, focus=hints)
        self.assertEqual([c["label"] for c in result["highlights"]], ["Sound", "Closing shot"])
        for c in result["highlights"]:
            self.assertEqual(c["before_s"], c["after_s"])
            self.assertLessEqual(c["after_s"][1] - c["after_s"][0], 2.5)
        self.assertEqual(revision.highlights(result, [None, {}, {"at": True}]), revision.highlights(result))
        ab = self.root / "review.mp4"
        revision.export_ab(result, ab)
        self.assertAlmostEqual(media.probe(ab)["duration"], 8, delta=.05)
        with self.assertRaises(ValueError):
            revision.export_ab(result, ab)
        fail = revision.compare(self.movie, revised, {"version": 1, "preserve": [{"track": "mix"}]}, focus=hints)
        self.assertEqual(fail["verification"], "fail")
        self.assertFalse(fail["highlights"])
        self.assertEqual(result["changes"], fail["changes"])

    def test_cut_acceptance_does_not_confirm_a_preference(self):
        purpose = "short films"
        render.render_timeline(dict(self.cut, purpose=purpose), self.movie)
        rule = "End on a shot."
        p = proposals.Proposal(self.movie, {"version": str(review.record(self.movie)["mtime"])},
                               "Change the title", "codex", None, saved=True)
        self.addCleanup(p.close)
        with mock.patch.object(p.run, "emit", wraps=p.run.emit) as events:
            p.finish(json.dumps({"changes": {"overlays": self.title}, "preference": rule}))
            events.assert_any_call("preference", text=rule, purpose=purpose)
        p.run.set(status="done")
        self.assertEqual(p.comparison["reused"], "mix")
        p.accept()
        self.assertNotIn(rule, memory.confirmed_guidance(purpose))
        memory.remember("Tentative choice", purpose=purpose, confirmed=False)
        item = memory.remember(rule, purpose=purpose, confirmed=True, origin="note")
        prompt = runs.first_prompt(dict(video=str(self.src), output=str(self.movie), purpose=purpose,
                                        size=None, length=None, want="A film"))
        self.assertIn(rule, prompt)
        self.assertNotIn("Tentative choice", prompt)
        self.assertNotIn(rule, memory.confirmed_guidance("tutorials"))
        self.assertNotIn(rule, memory.confirmed_guidance(None))
        memory.forget(item["id"])
        self.assertNotIn(rule, memory.confirmed_guidance(purpose))
