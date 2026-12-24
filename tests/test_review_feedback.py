"""Tests for review round-trips, preference storage/formatting, and rule promotion."""
import json
from pathlib import Path
import shutil
import subprocess
import threading
import unittest

from framx import (app, briefing, edit, edit_log, habits, media, memory, proposals, reference_cuts, render, review, runs,
                   storage, taste, timeline, timeline_diff)
from tests.helpers import IsolatedTestCase, ass, make_index, make_music, make_video, rework, sample_words


class TestReviewAndFeedback(IsolatedTestCase):

    def test_track_trim_save_keeps_media_offsets_type_scale_and_source_bounds(self):
        source = str(make_video(self.media_dir / "take.mp4", duration=5, fps=24))
        out = str(self.root / "output.mp4")
        render.render_timeline({"size": "640x360", "fps": 24, "captions": False, "loudness": False,
                                "video": [{"source": source, "in": 0, "out": 4, "mute": True}],
                                "audio": [{"source": source, "in": .25, "role": "music", "start": .5, "end": 3.5}],
                                "overlays": [{"text": "Cut", "last": 1, "size": .08},
                                             {"source": source, "start": .5, "end": 3, "in": .25}]}, out)
        state = review.state(out)
        for track in (state["clips"][0], state["audio"][0], state["overlays"][1]):
            self.assertAlmostEqual(track["source_duration"], 5, places=1)
        body = {"clips": [{"i": 0, "in": .5, "out": 4}],
                "audio": [{"i": 0, "start": 1, "end": 3.5, "in": .75}],
                "overlays": [{"i": 0, "start": 3, "end": 4, "size": .1, "position": [.45, .25]},
                             {"i": 1, "start": 1, "end": 3, "in": .75}]}
        saved = review.save(out, body, threading.Lock())["state"]
        self.assertEqual(saved["frames"], 84)
        self.assertEqual(saved["overlays"][0]["start"], 2.5)
        self.assertEqual(saved["overlays"][0]["size"], .1)
        self.assertEqual(saved["overlays"][0]["position"], [.45, .25])
        self.assertEqual(saved["overlays"][1]["in"], .75)
        self.assertEqual(saved["audio"][0]["in"], .75)
        self.assertEqual(saved["audio"][0]["role"], "music")
        # A subsequent timing change should detach the title from the end.
        body["overlays"][0].update(start=1.5, end=2.5)
        moved = review.save(out, body, threading.Lock())["state"]["overlays"][0]
        self.assertEqual((moved["start"], moved["end"]), (1.5, 2.5))
        self.assertNotIn("end_offset", moved)

    def test_music_under_voices_keeps_its_own_gain_until_its_level_changes(self):
        talk, song = str(make_video(self.media_dir / "talk.mp4")), str(make_music(self.media_dir / "song.wav"))
        out = str(self.root / "clip.mp4")
        render.render_timeline({"size": "320x180", "captions": False, "video": [{"source": talk, "in": 0, "out": 2}],
                                "audio": [{"source": song, "under": 18, "gain": -8}]}, out)

        def level(**track):  # the page sends the level with every save
            review.save(out, {"clips": [{"i": 0}], "audio": [{"i": 0, "duck": 0, **track}]}, threading.Lock())
            return review.record(out)["sound"]["tracks"][0]["level"]
        was = review.record(out)["sound"]["tracks"][0]["level"]
        self.assertEqual(level(under=18, fade_out=1), was)
        self.assertAlmostEqual(level(under=12), was + 8 + 6, 1)  # now 12 dB under the voices, as the page says

    def test_music_saved_beside_a_silent_shot_goes_under_a_voice_added_later(self):
        shot, song = {"source": str(make_video(self.media_dir / "talk.mp4")), "in": 0, "out": 2}, str(make_music(self.media_dir / "song.wav"))
        out = str(self.root / "clip.mp4")
        render.render_timeline({"size": "320x180", "captions": False, "video": [{**shot, "mute": True}], "audio": [{"source": song}]}, out)

        def spoken(*gains):  # save each level, as the page sends it, then hear the shot
            for gain in gains:
                review.save(out, {"clips": [{"i": 0}], "audio": [{"i": 0, "gain": gain, "fade_out": 1}]}, threading.Lock())
            [music] = timeline.normalize({**review.record(out)["request"], "video": [shot]})["audio"]
            return music["under"], music["gain"]
        self.assertEqual(spoken(0), (18, 0))
        self.assertEqual(spoken(-6, 0), (None, 0))  # a level the user set stays, also this one

    def test_music_without_an_end_plays_on_when_a_save_makes_the_movie_longer(self):
        talk, song = str(make_video(self.media_dir / "talk.mp4")), str(make_music(self.media_dir / "song.wav"))
        out = str(self.root / "clip.mp4")
        render.render_timeline({"size": "320x180", "captions": False, "video": [{"source": talk, "in": 0, "out": 2}],
                                "audio": [{"source": song}, {"source": song, "end": 1}]}, out)
        ends = lambda state: [(track["end"], track.get("plays_on")) for track in state["audio"]]
        self.assertEqual(ends(review.state(out)), [(2, True), (1, None)])  # so that Studio plays it on as well
        saved = review.save(out, {"clips": [{"i": 0, "in": 0, "out": 3}],
                                  "audio": [{"i": 0, "start": .5, "in": .5}, {"i": 1}]}, threading.Lock())["state"]
        self.assertEqual(ends(saved), [(3, True), (1, None)])

    def test_review_save_preserves_text_overlay_position(self):
        """review.save keeps an edited text overlay position instead of dropping it."""
        src = make_video(self.media_dir / "talk.mp4", duration=3.0, size="640x360", fps=30)
        make_index(src, sample_words())
        out = self.root / "clip.mp4"
        render.render_timeline({
            "size": "640x360",
            "fps": 30,
            "captions": True,
            "purpose": "LinkedIn reel",
            "video": [{"source": str(src), "in": 0.13, "out": 1.27}],
            "overlays": [{"text": "Key point", "start": 0.1, "end": 1.0, "position": "top"}],
        }, out)

        st = review.state(str(out))
        self.assertEqual(st["overlays"][0]["position"], "top")
        body = {
            "clips": [{"i": 0, "first": st["clips"][0]["first"], "last": st["clips"][0]["last"]}],
            "overlays": [{"i": 0, "text": "Key point", "start": 0.1, "end": 1.0, "position": "bottom"}],
            "settings": {"size": "source", "fit": "crop", "focus": [0.5, 0.5], "captions": True, "length": None},
        }
        res = review.save(str(out), body, threading.Lock())
        self.assertEqual(res["state"]["overlays"][0]["position"], "bottom")
        self.assertEqual(review.record(str(out))["timeline"]["overlays"][0]["position"], "bottom")

    def test_review_save_adds_held_frames_pictures_other_files_and_picture_overlays(self):
        """What the editor's Pictures and held frames section sends renders as the timeline asks."""
        src = make_video(self.media_dir / "talk.mp4", duration=3.0, size="640x360", fps=30)
        broll = make_video(self.media_dir / "broll.mp4", duration=2.0, size="640x360", fps=30, tone_hz=660)
        make_index(src, sample_words())
        logo = self.media_dir / "logo.png"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=200x100", "-frames:v", "1",
                        str(logo)], check=True)
        out = self.root / "clip.mp4"
        render.render_timeline({"size": "640x360", "fps": 30, "captions": False,
                                "video": [{"source": str(src), "in": 0.2, "out": 2.0}],
                                "overlays": [{"image": str(logo), "start": 0, "end": 1, "box": [0.7, 0.05, 0.25, 0.1]}]}, out)
        st = review.state(str(out))
        self.assertEqual(st["overlays"][0]["box"], [0.7, 0.05, 0.25, 0.1])
        self.assertEqual(st["overlays"][0]["path"], str(logo.resolve()))
        body = {
            "clips": [{"i": 0, "in": 0.2, "out": 1.0}, {"source": str(src), "at": 1.0, "duration": 1.5},
                      {"i": 0, "in": 1.0, "out": 2.0}, {"image": str(logo), "duration": 1.0},
                      {"source": str(broll), "in": 0.5, "out": 1.5}],
            "overlays": [{"i": 0, "start": 0.5, "end": 2.0, "box": [0, 0, 1, 1]},
                         {"image": str(logo), "start": 3.0, "end": 4.0, "box": [0.04, 0.04, 0.32, 0.16]}],
            "settings": {"size": "source", "fit": "crop", "focus": [0.5, 0.5], "captions": False, "length": None},
        }
        res = review.save(str(out), body, threading.Lock())
        n = review.record(str(out))["timeline"]
        self.assertEqual([c["kind"] for c in n["video"]], ["clip", "freeze", "clip", "image", "clip"])
        self.assertEqual(n["video"][1]["at"], 1.0)
        self.assertEqual(n["video"][4]["source"], str(broll.resolve()))
        self.assertEqual([(o["start"], o["end"], o["box"]) for o in n["overlays"]],
                         [(0.5, 2.0, [0, 0, 1, 1]), (3.0, 4.0, [0.04, 0.04, 0.32, 0.16])])
        self.assertAlmostEqual(res["state"]["duration"], 0.8 + 1.5 + 1.0 + 1.0 + 1.0, delta=0.04)
        self.assertAlmostEqual(media.probe(out)["duration"], 5.3, delta=0.08)

    def test_review_save_lets_the_clip_follow_words_left_out(self):
        """A length that came with the clip yields when the user leaves out words; a length asked for now holds."""
        src = make_video(self.media_dir / "talk.mp4", duration=3.0, size="640x360", fps=30)
        make_index(src, sample_words())
        out = self.root / "clip.mp4"
        render.render_timeline({"size": "640x360", "fps": 30, "captions": False, "length": 5.0,
                                "video": [{"source": str(src), "in": 0.2, "out": 2.75},
                                          {"title": ["End"], "duration": 2.45}]}, out)
        st = review.state(str(out))
        first = st["clips"][0]["first"]
        settings = dict(st["settings"])  # what the page sends back: the clip's own settings, length 5 s included
        self.assertEqual(settings["length"], 5.0)
        end_card = {"title": ["End"]}
        # leave out "Build fast.": what is left cannot fill 5 s with a card of at most 3 s
        res = review.save(str(out), {"clips": [{"i": 0, "first": first, "last": first + 1}, end_card],
                                     "settings": settings}, threading.Lock())
        tl = review.record(str(out))["timeline"]
        self.assertLess(media.probe(out)["duration"], 4.5)
        self.assertTrue(1.0 <= tl["video"][-1]["frames"] / 30 <= 3.0)
        self.assertIsNotNone(res["state"])
        self.assertFalse(any("length" in c for c in res["changes"]), res["changes"])  # the user changed words, not the length
        self.assertEqual(res["cost"]["settings"], 0)
        # a length the user asks for in the same save holds: one the kept words cannot reach is refused, in the
        # editor's terms, and the clip keeps the length it had
        fresh = self.root / "fresh.mp4"
        render.render_timeline({"size": "640x360", "fps": 30, "captions": False, "length": 5.0,
                                "video": [{"source": str(src), "in": 0.2, "out": 2.75},
                                          {"title": ["End"], "duration": 2.45}]}, fresh)
        f0 = review.state(str(fresh))["clips"][0]
        with self.assertRaises(ValueError) as err:
            review.save(str(fresh), {"clips": [{"i": 0, "first": f0["first"], "last": f0["first"] + 1}, end_card],
                                     "settings": {**settings, "length": 9.0}}, threading.Lock())
        self.assertIn("change the length", str(err.exception))
        self.assertEqual(review.record(str(fresh))["settings"]["length"], 5.0)

    def test_review_save_moves_only_the_end_the_user_changed(self):
        """The page sends both word numbers of a spoken clip. The end still on its saved word keeps its saved time."""
        src = make_video(self.media_dir / "talk.mp4", duration=3.0, size="640x360", fps=30)
        make_index(src, sample_words())
        out = self.root / "clip.mp4"
        # Both ends sit off the word edges (0.13 and 2.75): a pause before the first word and one after the last.
        render.render_timeline({"size": "640x360", "fps": 30, "captions": False,
                                "video": [{"source": str(src), "in": 0, "out": 2.95}]}, out)
        rec, st = review.record(str(out)), review.state(str(out))
        self.assertEqual((st["clips"][0]["first"], st["clips"][0]["last"]), (0, 3))

        def ends(*rows):
            body = {"settings": st["settings"], "clips": [{"i": 0, "first": a, "last": b} for a, b in rows]}
            return [(c["in"], c["out"]) for c in review._edited_timeline(rec, body, edit.Index)["video"]]

        self.assertEqual(ends((0, 1)), [(0, 1.27)])
        self.assertEqual(ends((2, 3)), [(1.53, 2.95)])
        self.assertEqual(ends((1, 2)), [(0.64, 2.04)])
        words = st["clips"][0]["words"]
        self.assertEqual((words[1]["cut"][0], words[2]["cut"][1]), (0.64, 2.04))  # and the page shows it there
        self.assertEqual(ends((0, 3)), [(0, 2.95)])
        self.assertEqual(ends((0, 1), (2, 3)), [(0, 1.27), (1.53, 2.95)])  # split between the sentences
        saved = review.save(str(out), {"clips": [{"i": 0, "first": 0, "last": 1}], "settings": st["settings"]},
                            threading.Lock())
        self.assertAlmostEqual(media.probe(out)["duration"], 1.27, delta=0.05)
        self.assertEqual(saved["state"]["clips"][0]["in"], 0)

    def test_review_save_preserves_per_clip_focus_on_unrelated_edit(self):
        """An unrelated review save does not wipe clip-level focus overrides."""
        src = make_video(self.media_dir / "wide.mp4", duration=3.0, size="640x360", fps=30)
        make_index(src, sample_words())
        out = self.root / "mixed-focus.mp4"
        render.render_timeline({
            "size": "360x640",
            "fps": 30,
            "captions": True,
            "purpose": "TikTok clip",
            "video": [
                {"source": str(src), "in": 0.13, "out": 1.27, "focus": [0.2, 0.5]},
                {"source": str(src), "in": 1.53, "out": 2.75, "focus": "follow"},
            ],
        }, out)

        st = review.state(str(out))
        # Simulate the app saving an unrelated edit (toggling captions off) without touching focus/follow.
        body = {
            "clips": [
                {"i": 0, "first": st["clips"][0]["first"], "last": st["clips"][0]["last"]},
                {"i": 1, "first": st["clips"][1]["first"], "last": st["clips"][1]["last"]},
            ],
            "settings": {
                "size": st["settings"]["size"],
                "fit": st["settings"]["fit"],
                "focus": st["settings"]["focus"],
                "captions": False,
                "length": None,
            },
        }
        review.save(str(out), body, threading.Lock())
        saved_tl = review.record(str(out))["timeline"]
        self.assertEqual(saved_tl["video"][0]["focus"], [0.2, 0.5])
        self.assertEqual(saved_tl["video"][1]["focus"], "follow")

    def test_feedback_blur_formatting_and_proposals(self):
        """feedback.show and proposals describe fit='blur' as blur, not crop."""
        self.assertNotEqual(taste.show("fit", "blur"), "crop")
        self.assertIn("blur", taste.show("fit", "blur").lower())
        props = habits.proposals(
            None,
            [{"op": "set", "field": "fit", "from": "crop", "to": "blur"}],
            "LinkedIn reel",
            [],
            "",
        )
        self.assertEqual(props, [{"kind": "defaults", "field": "fit", "value": "blur", "purpose": "LinkedIn reel"}])

    def test_remembers_formats_all_typed_defaults_and_stated_length(self):
        """The page words each value itself. The text is for agents."""
        purpose = "LinkedIn reel for managers"
        memory.keep([
            {"kind": "defaults", "field": "fit", "value": "blur", "purpose": purpose},
            {"kind": "defaults", "field": "caption_style", "value": {"size": 0.065, "background": "#000000AA"}, "purpose": purpose},
            {"kind": "defaults", "field": "music", "value": 15, "purpose": purpose},
            {"kind": "defaults", "field": "reframe", "value": "follow", "purpose": purpose},
            {"kind": "defaults", "field": "duck", "value": True, "purpose": purpose},
            {"kind": "defaults", "field": "music_fade", "value": 2.0, "purpose": purpose},
            {"kind": "defaults", "field": "length", "value": 52.0, "purpose": purpose},
        ])
        memory.answer(purpose, None, "Keep concrete stories", seconds=30)

        data = app.remembers()
        self.assertEqual({row["group"] for row in data["defaults"]}, {"LinkedIn"})
        self.assertEqual({row["field"]: (row["value"], row["text"]) for row in data["defaults"]}, {
            "fit": ("blur", "fit blurred fill"),
            "caption_style": ({"size": 0.065, "background": "#000000AA"}, "caption look large (0.065 of the height), on a box"),
            "music": (15, "music 15 dB under the voices"), "reframe": ("follow", "crop follows the subject"),
            "duck": (True, "music between the voices comes up"), "music_fade": (2.0, "music fade out over 2 s"),
            "length": (30, "length about 30 s")})

    def test_rule_promotion_requires_two_different_videos(self):
        e1 = edit_log.log({"output": "/tmp/a.mp4", "source": "/tmp/talk1.mp4", "purpose": "YouTube recap",
                           "before": {}, "after": {}, "ops": [], "cost": {"total": 5}, "note": "", "proposals": []})
        e2 = edit_log.log({"output": "/tmp/b.mp4", "source": "/tmp/talk2.mp4", "purpose": "YouTube recap",
                           "before": {}, "after": {}, "ops": [], "cost": {"total": 2}, "note": "", "proposals": []})
        r1 = memory.remember("End on the main conclusion", purpose="YouTube recap", review=e1["id"])
        active, tentative = memory.rules_for("YouTube highlights")
        self.assertEqual(active, [])
        self.assertEqual([r["id"] for r in tentative], [r1["id"]])

        r2 = memory.remember("End on the main conclusion", purpose="YouTube recap", review=e2["id"], replaces=[r1["id"]])
        active, tentative = memory.rules_for("YouTube highlights")
        self.assertEqual([r["id"] for r in active], [r2["id"]])
        self.assertEqual(tentative, [])

    def test_the_app_and_feedback_with_a_render_changed_outside_framx(self):
        """Before adopt the app says the file changed and will not render over it, in words for the user; after it,
        a save renders from the timeline, and the review tells the agent the change is gone."""
        src = make_video(self.media_dir / "talk.mp4", duration=3.0)
        make_index(src, sample_words())
        out = (self.root / "clip.mp4").resolve()
        render.render_timeline({"size": "640x360", "fps": 30, "captions": True,
                                "video": [{"source": str(src), "in": 0.1, "out": 2.8}]}, out)
        render.render_timeline({"size": "640x360", "fps": 30, "captions": False,
                                "video": [{"source": str(src), "in": 0.1, "out": 2.8}]}, out)
        rework(out)
        st = review.state(str(out))
        self.assertEqual((st["changed"], st["outside"]), (True, []))
        body = {"version": str(st["version"]), "settings": {**st["settings"], "captions": True},
                "clips": [{"i": 0, "first": st["clips"][0]["first"], "last": st["clips"][0]["last"]}]}
        for attempt in (lambda: review.save(str(out), body, threading.Lock()),
                        lambda: review.revert(str(out), st["history"][0]["id"], threading.Lock()),
                        lambda: proposals.Proposal(str(out), body, "Shorter", "codex", None)):
            with self.assertRaisesRegex(ValueError, "^This video changed outside framx after it was rendered.*Ask the agent"):
                attempt()

        review.adopt(out, "grey grade")
        st = review.state(str(out))
        self.assertEqual((st["changed"], st["outside"], st["version"]), (False, ["grey grade"], out.stat().st_mtime_ns))
        self.assertEqual(len(st["history"]), 1)
        with self.assertRaisesRegex(ValueError, "newer render"):  # the page opened before adopt reloads first
            review.save(str(out), body, threading.Lock())
        review.save(str(out), {**body, "version": str(st["version"])}, threading.Lock())
        rec = review.record(str(out))
        self.assertNotIn("outside", rec)
        self.assertEqual(review.state(str(out))["history"][0]["outside"], ["grey grade"])
        self.assertEqual(edit_log.edits(out)[-1]["outside"], ["grey grade"])
        self.assertIn("this save replaced the changes made outside framx (grey grade), which are not in the new render: "
                      "make them again and adopt it", briefing.feedback_text(out))
        # an Ask proposal's agent may not adopt, as it may not render; a run's agent may
        self.assertIn("mcp__framx__adopt", runs.command("claude", "claude", "x", None, self.root, proposal=True))
        self.assertNotIn("mcp__framx__adopt", runs.command("claude", "claude", "x", None, self.root))
        self.assertEqual(runs.outcome("adopt", f"adopted {out}: grey grade. check_video checks it with its timeline"),
                         ("grey grade", [("clip", {"output": str(out), "id": runs.uid(out), "cuts": None})]))
        # trimmed in place, it is no longer the edit: no adopt can keep it, and the user is told to ask for a new render
        rework(out, "-t", "1.0", "-c", "copy")
        st = review.state(str(out))
        self.assertEqual((st["changed"], st["replaced"]), (False, True))
        with self.assertRaisesRegex(ValueError, "^This video was changed outside framx to another length or size"):
            review.save(str(out), {**body, "version": str(st["version"])}, threading.Lock())


class TestDraftProposal(IsolatedTestCase):
    def test_proposal_keeps_movie_words_and_review_private_until_acceptance(self):
        src = make_video(self.media_dir / "talk.mp4").resolve()
        make_index(src, sample_words())
        out = (self.root / "clip.mp4").resolve()
        video = [{"source": str(src), "in": 0.1, "out": 1.3}, {"source": str(src), "in": 1.5, "out": 2.8}]
        render.render_timeline({"video": video, "captions": True}, out)
        original = out.read_bytes()
        words = out.with_name("clip.words.json")
        before_words = words.read_text()
        body = {"version": str(review.record(out)["mtime"]), "clips": [{"i": 1}, {"i": 0}],
                "settings": {"captions": True}, "note": "Keep this opening.",
                "fixes": [{"source": str(src), "k": 0, "text": "HELLO"}]}

        def draft():
            p = proposals.Proposal(str(out), body, "Shorten the ending", "codex", None)
            self.addCleanup(p.close)
            return p

        stale = draft()
        accepted = draft()
        for p in (accepted, stale):
            self.assertEqual(p.timeline["video"], list(reversed(video)))
            with self.assertRaisesRegex(ValueError, "editable timeline"):
                p.finish("Unable to propose a change.")
            p.finish(json.dumps({"changes": {"video": [video[1], {**video[0], "out": 1.2}]}, "at": 2}))
            p.run.set(status="done")
        self.assertEqual([row["output"] for row in app.clips()], [str(out)])
        self.assertEqual(out.read_bytes(), original)
        self.assertEqual(words.read_text(), before_words)  # the proposal's words wait beside its own movie
        self.assertEqual(edit.Index(src).fixes(), {})
        self.assertEqual(edit_log.edits(out), [])

        preview = accepted.movie.read_bytes()
        result = accepted.accept()
        self.assertEqual(accepted.accept(), result)
        # the page lists what the save changed in all; the agent hears which part was the user's own
        self.assertEqual(timeline_diff.as_text(result["edits"]), ["/video/0 talk.mp4 moved from /video/1", "/video/1 talk.mp4 out 1.3 → 1.2"])
        told = briefing.feedback_text(out)
        self.assertIn("- /video/0 talk.mp4 moved from /video/1\n- (from accepted proposal) /video/1 talk.mp4 out 1.3 → 1.2\n", told)
        copied = shutil.copyfile(out, self.root / "a copy.mp4")
        self.assertEqual(review.record(copied)["request"], review.record(out)["request"])
        self.assertEqual(out.read_bytes(), preview)
        published = json.loads(words.read_text())  # the words file now describes the accepted edit
        self.assertEqual((published["output"], published["duration"]), (str(out), review.record(out)["timeline"]["duration"]))
        self.assertGreaterEqual(published["words"][0]["at"], video[1]["in"])  # it opens on the second passage now
        with self.assertRaisesRegex(ValueError, "newer render"):
            stale.accept()
        self.assertEqual(out.read_bytes(), preview)
        saved = review.record(out)
        self.assertEqual(len(saved["history"]), 1)
        self.assertEqual(saved["request"]["video"][0], video[1])
        self.assertTrue(any("HELLO" in cue[2] for cue in saved["cues"]))
        self.assertEqual(len(edit.Index(src).fixes()), 1)
        entries = edit_log.edits(out)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["note"], body["note"])
        self.assertEqual(entries[0]["after"]["cuts"], [[c["in"], c["out"]] for c in reversed(video)])
        self.assertEqual(entries[0]["instruction"], "Shorten the ending")
        self.assertEqual(entries[0]["outcome"], "accepted")
        self.assertTrue(any(p["kind"] == "examples" and p["example_kind"] == "revision" for p in result["proposals"]))

    def test_discarded_proposal_logged_without_polluting_manual_edits(self):
        src = make_video(self.media_dir / "talk.mp4").resolve()
        make_index(src, sample_words())
        out = (self.root / "clip.mp4").resolve()
        video = [{"source": str(src), "in": 0.1, "out": 1.3}, {"source": str(src), "in": 1.5, "out": 2.8}]
        render.render_timeline({"video": video, "captions": True, "purpose": "LinkedIn reel"}, out)
        body = {"version": str(review.record(out)["mtime"]), "clips": [{"i": 0}, {"i": 1}],
                "settings": {"captions": True}}

        p = proposals.Proposal(str(out), body, "Open on the second sentence", "codex", None)
        p.finish(json.dumps({"changes": {"video": [video[1], video[0]]}, "at": 0, "summary": "Moved sentence 2 first."}))
        p.run.set(status="done")
        p.discard()

        self.assertEqual(edit_log.edits(out), [])
        all_rows = edit_log.edits(out, include_rejected=True)
        self.assertEqual(len(all_rows), 1)
        self.assertEqual(all_rows[0]["kind"], "proposal_rejected")
        self.assertEqual(all_rows[0]["instruction"], "Open on the second sentence")
        self.assertEqual(habits.proposal_stats("LinkedIn post"), {"accepted": 0, "rejected": 1, "total": 1})
        fb_text = briefing.feedback_text(out)
        self.assertIn("discarded proposal", fb_text)
        self.assertIn("Open on the second sentence", fb_text)

    def test_proposal_changes_only_the_caption_keys_it_gives(self):
        src = make_video(self.media_dir / "talk.mp4").resolve()
        make_index(src, sample_words())
        out = (self.root / "clip.mp4").resolve()
        render.render_timeline({"video": [{"source": str(src), "in": 0.1, "out": 1.3}], "captions": True,
                                "caption_style": {"size": 1.3, "background": "#000000AA"}}, out)
        body = {"version": str(review.record(out)["mtime"]), "clips": [{"i": 0}], "settings": {"captions": True}}
        p = proposals.Proposal(str(out), body, "Make the highlight green", "codex", None)
        self.addCleanup(p.close)
        with self.assertRaisesRegex(ValueError, "invalid timeline"):
            p.finish(json.dumps({"changes": {"caption_style": {"colour": "#00FF00"}}}))
        p.finish(json.dumps({"changes": {"caption_style": {"highlight": "#00FF00"}}, "at": 0}))
        self.assertEqual(json.loads(p.record.read_text())["timeline"]["caption_style"],
                         {"size": 1.3, "background": "#000000AA", "highlight": "#00FF00"})

    def test_revised_merges_caption_style_key_by_key(self):
        tl = {"video": [], "captions": True, "caption_style": {"size": 1.3, "background": "#000000AA"}}
        merged = lambda changes: proposals.revised(tl, changes)["caption_style"]
        self.assertEqual(merged({"caption_style": {"highlight": "#00FF00"}}),
                         {"size": 1.3, "background": "#000000AA", "highlight": "#00FF00"})
        self.assertEqual(merged({"caption_style": {"background": None, "highlight": False}}), {"size": 1.3, "highlight": False})
        self.assertIsNone(merged({"caption_style": {"size": None, "background": None}}))
        self.assertIsNone(merged({"caption_style": None}))
        self.assertEqual(proposals.revised({"video": []}, {"caption_style": {"size": 1.2}})["caption_style"], {"size": 1.2})
        self.assertEqual(proposals.revised(tl, {"captions": False}), {**tl, "captions": False})
        self.assertEqual(tl["caption_style"], {"size": 1.3, "background": "#000000AA"})
        for key in timeline.CAPTION_KEYS:  # the proposing agent is told every key it may change
            self.assertIn(key, proposals.CAPTION_LOOK)

    def test_proposal_reads_preferences_and_outcomes_reach_the_conversation(self):
        from unittest import mock
        src = make_video(self.media_dir / "talk.mp4").resolve()
        make_index(src, sample_words())
        out = (self.root / "clip.mp4").resolve()
        video = [{"source": str(src), "in": 0.1, "out": 1.3}, {"source": str(src), "in": 1.5, "out": 2.8}]
        render.render_timeline({"video": video, "captions": True, "purpose": "LinkedIn reel"}, out)
        memory.remember("End on the main conclusion", purpose="LinkedIn reel", confirmed=True, origin="user")
        body = {"version": str(review.record(out)["mtime"]), "clips": [{"i": 0}, {"i": 1}],
                "settings": {"captions": True}}

        discarded = proposals.Proposal(str(out), body, "Open on the second sentence", "codex", None)
        prompts = []
        with mock.patch.object(runs, "turn", lambda run, prompt, *a, **k: prompts.append(prompt)):
            discarded.worker.run()
        self.assertIn(briefing.profile_text("LinkedIn reel"), prompts[0])
        self.assertIn("End on the main conclusion", prompts[0])

        discarded.finish(json.dumps({"changes": {"video": [video[1], video[0]]}, "summary": "Moved sentence 2 first."}))
        discarded.run.set(status="done")
        row = discarded.finish_discard(discarded.mark_discard())
        accepted = proposals.Proposal(str(out), body, "Trim the end", "codex", None)
        self.addCleanup(accepted.close)
        accepted.finish(json.dumps({"changes": {"video": [video[0], {**video[1], "out": 2.5}]}, "summary": "Trimmed."}))
        accepted.run.set(status="done")
        accepted.accept()

        st = review.state(str(out))
        self.assertEqual([(a["text"], a["outcome"], a["summary"]) for a in st["asks"]],
                         [("Open on the second sentence", "discarded", "Moved sentence 2 first."),
                          ("Trim the end", "accepted", "Trimmed.")])
        self.assertEqual(st["asks"][0], review.asked(row))
        self.assertEqual(st["reviews"], 1)
        self.assertAlmostEqual(st["asks"][0]["t"], row["t"])  # epoch seconds, as run times are

    def test_proposal_without_a_purpose_gets_no_platform_preferences(self):
        from unittest import mock
        src = make_video(self.media_dir / "talk.mp4").resolve()
        make_index(src, sample_words())
        out = (self.root / "clip.mp4").resolve()
        render.render_timeline({"video": [{"source": str(src), "in": 0.1, "out": 1.3}], "captions": True}, out)
        memory.remember("Open with a question", purpose="TikTok", confirmed=True, origin="user")
        memory.set_defaults("TikTok", {"caption_style": {"size": 1.4, "highlight": "#34C759"}})
        body = {"version": str(review.record(out)["mtime"]), "clips": [{"i": 0}], "settings": {"captions": True}}
        p = proposals.Proposal(str(out), body, "Trim the end", "codex", None)
        self.addCleanup(p.close)
        prompts = []
        with mock.patch.object(runs, "turn", lambda run, prompt, *a, **k: prompts.append(prompt)):
            p.worker.run()
        self.assertNotIn("Open with a question", prompts[0])
        self.assertNotIn("preferences for this purpose", prompts[0])
        # with the purpose, the agent gets the kept look as values it can write back, not only as words
        memory.set_defaults("LinkedIn reel", {"caption_style": {"size": 1.4, "highlight": "#34C759"}})
        render.render_timeline({"video": [{"source": str(src), "in": 0.1, "out": 1.3}], "captions": True,
                                "purpose": "LinkedIn reel"}, out)
        body["version"] = str(review.record(out)["mtime"])
        q = proposals.Proposal(str(out), body, "Trim the end", "codex", None)
        self.addCleanup(q.close)
        with mock.patch.object(runs, "turn", lambda run, prompt, *a, **k: prompts.append(prompt)):
            q.worker.run()
        self.assertIn('"highlight": "#34C759"', prompts[1])


class TestGroundedEditorialMemory(IsolatedTestCase):
    def test_reference_cuts_platform_isolation_distinct_sources_and_non_speech_digest(self):
        outs = []
        for idx_i, (purpose, fname) in enumerate((
            ("LinkedIn reel for managers", "li-1.mp4"),
            ("LinkedIn post for team leads", "li-2.mp4"),
            ("LinkedIn video for people managers", "li-3.mp4"),
            ("TikTok clip", "tt-1.mp4"),
        ), 1):
            src = make_video(self.media_dir / f"talk-{idx_i}.mp4", duration=3.0)
            make_index(src, sample_words())
            out = self.root / fname
            render.render_timeline({
                "size": "640x360", "fps": 30, "captions": True, "purpose": purpose,
                "video": [{"source": str(src), "in": 0.13, "out": 2.75}],
            }, out)
            outs.append(reference_cuts.add_reference(out, note=f"Ref {idx_i}"))

        self.assertTrue(outs[0]["id"].startswith("x"))
        self.assertEqual(outs[0]["digest"]["mode"], "speech")
        self.assertIn("Hello world.", outs[0]["digest"]["opening"])

        # LinkedIn profile sees at most REF_CUTS_SHOWN (2) cuts: closest purpose match (x1) + newest tie (x3), zero TikTok.
        li_prof = briefing.profile_text("LinkedIn reel")
        self.assertIn("reference cuts the user approved", li_prof)
        self.assertIn(outs[0]["id"], li_prof)
        self.assertIn(outs[2]["id"], li_prof)
        self.assertNotIn(outs[1]["id"], li_prof)
        self.assertNotIn(outs[3]["id"], li_prof)
        self.assertNotIn("reference cuts", briefing.profile_text("LinkedIn reel", include_examples=False))

        # Forget removes xN cleanly.
        msg = memory.forget(outs[2]["id"])
        self.assertIn(outs[2]["id"], msg)
        self.assertIsNone(reference_cuts.reference_for(self.root / "li-3.mp4"))

        # Non-speech beat-snapped montage reference cut & review length learning.
        broll = make_video(self.media_dir / "broll.mp4", duration=4.0, silent=True)
        song = make_music(self.media_dir / "song.wav", duration=6.0, bpm=120.0)
        montage = self.root / "montage.mp4"
        render.render_timeline({
            "size": "640x360", "fps": 30, "captions": False, "purpose": "YouTube montage",
            "snap": "beats",
            "video": [
                {"source": str(broll), "in": 0.0, "out": 1.6},
                {"source": str(broll), "in": 1.6, "out": 3.2, "transition": {"type": "fade", "duration": 0.4}},
            ],
            "audio": [{"source": str(song), "start": 0, "in": 0, "end": 2.8, "fade_out": 0.5}],
        }, montage)
        m_ref = reference_cuts.add_reference(montage, note="Fast beat-cut opener")
        self.assertEqual(m_ref["digest"]["mode"], "timeline")
        self.assertEqual(m_ref["digest"]["snap"], "beats")
        self.assertEqual(m_ref["digest"]["clips"], 2)

        # A review that changes the length offers to keep it, also of a montage without speech. One that leaves it alone does not.
        for clips, offered in (([{"i": 0}, {"i": 1}], False), ([{"i": 0, "in": 0.0, "out": 1.5}, {"i": 1, "in": 1.6, "out": 2.8}], True)):
            st = review.state(str(montage))
            saved = review.save(str(montage), {"version": str(st["version"]), "clips": clips, "overlays": [],
                                               "settings": {**st["settings"], "captions": False, "size": "360x640" if not offered else "640x360"}},
                                threading.Lock())
            self.assertEqual(any(p.get("field") == "length" for p in saved["proposals"]), offered, saved["proposals"])

    def test_external_video_import_as_reference(self):
        import subprocess
        from framx import media
        ext = self.media_dir / "external-favorite.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi",
                        "-i", "color=c=0x1f2b40:s=640x360:r=30:d=2.5",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-an", str(ext)], check=True)
        item = reference_cuts.add_reference(ext, purpose="Instagram reel", note="Clean pacing")
        self.assertTrue(item["imported"])
        self.assertEqual(item["digest"]["mode"], "timeline")
        self.assertIn(item["id"], briefing.profile_text("Instagram reel"))

    def test_deterministic_suggestions_and_cross_clip_feedback(self):
        # Two reviews of the SAME source video must NOT trigger repeated-override suggestions.
        for k in (1, 2):
            edit_log.log({
                "output": f"/tmp/same-{k}.mp4", "source": "/tmp/talkA.mp4", "purpose": "LinkedIn reel",
                "before": {"cuts": [[10.0, 25.0], [30.0, 60.0]]}, "after": {"cuts": [[30.0, 60.0]]},
                "ops": [{"op": "set", "field": "fit", "from": "crop", "to": "blur"},
                        {"op": "drop", "s": 10.2, "text": "Welcome everyone."}],
                "cost": {"words": 20, "settings": 1, "spellings": 0, "clips": 0, "total": 21},
                "seconds": {"before": 45.0, "after": 30.0}, "note": "", "proposals": [],
            })
        self.assertEqual(habits.suggestions(), [])

        # A second distinct source video triggers setting, opening_drop, and length_short suggestions.
        edit_log.log({
            "output": "/tmp/other.mp4", "source": "/tmp/talkB.mp4", "purpose": "LinkedIn post for managers",
            "before": {"cuts": [[5.0, 20.0], [25.0, 50.0]]}, "after": {"cuts": [[25.0, 50.0]]},
            "ops": [{"op": "set", "field": "fit", "from": "crop", "to": "blur"},
                    {"op": "drop", "s": 5.1, "text": "Good morning."}],
            "cost": {"words": 15, "settings": 1, "spellings": 0, "clips": 0, "total": 16},
            "seconds": {"before": 40.0, "after": 25.0}, "note": "", "proposals": [],
        })
        # Separate TikTok review to verify cross-clip feedback filtering.
        edit_log.log({
            "output": "/tmp/tt.mp4", "source": "/tmp/talkC.mp4", "purpose": "TikTok clip",
            "before": {}, "after": {}, "ops": [],
            "cost": {"words": 0, "settings": 0, "spellings": 0, "clips": 0, "total": 0},
            "seconds": {"before": 30.0, "after": 30.0}, "note": "", "proposals": [],
        })

        sugs = habits.suggestions()
        kinds = {s["kind"] for s in sugs}
        self.assertEqual(kinds, {"default", "rule", "length"})

        # Dismissing removes only that suggestion.
        first_key = sugs[0]["key"]
        memory.dismiss(first_key)
        self.assertTrue(all(s["key"] != first_key for s in habits.suggestions()))

        # Cross-clip feedback(output=None, purpose=...) reads all unseen LinkedIn reviews and skips TikTok.
        text = briefing.feedback_text(None, purpose="LinkedIn video")
        self.assertIn("same-1.mp4", text)
        self.assertIn("other.mp4", text)
        self.assertNotIn("tt.mp4", text)
        self.assertIn("no new reviews", briefing.feedback_text(None, purpose="LinkedIn video"))

    def test_simusers_consensus_sentences(self):
        import importlib.util
        sim_path = Path(__file__).resolve().parents[1] / "eval" / "simusers.py"
        spec = importlib.util.spec_from_file_location("simusers", sim_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        got = mod.consensus_sentences([[1, 2, 5, 9], [1, 5, 6, 9], [2, 5, 9, 10]])
        self.assertEqual(got, [1, 2, 5, 9])
        self.assertAlmostEqual(mod._trimmed_mean([-236, -2, 0, 1]), -1 / 3)

    def test_note_dedup_ask_recognition_and_profile_hygiene(self):
        # 1. Editorial op + note -> ONE grounded revision proposal (no duplicate rules proposal, no ask).
        ops = [{"op": "drop", "s": 0.13, "text": "Hello world."}]
        props_with_op = habits.proposals(None, ops, "LinkedIn reel", [], "Cut the greeting and open on data.")
        rule_props = [p for p in props_with_op if p["kind"] == "rules"]
        rev_props = [p for p in props_with_op if p["kind"] == "examples" and p.get("example_kind") == "revision"]
        ask_props = [p for p in props_with_op if p["kind"] == "ask"]
        self.assertEqual(rule_props, [])
        self.assertEqual(len(rev_props), 1)
        self.assertTrue(rev_props[0]["default_checked"])
        self.assertEqual(rev_props[0]["instruction"], "Cut the greeting and open on data.")
        self.assertEqual(ask_props, [])

        # 2. Setting-only op + note -> ONE standalone rules proposal, NO empty-highlights revision example.
        props_note_only = habits.proposals(
            None, [{"op": "set", "field": "captions", "from": False, "to": True}],
            "LinkedIn reel", [], "Keep the punchy examples.",
        )
        self.assertEqual(len([p for p in props_note_only if p["kind"] == "rules"]), 1)
        self.assertEqual([p for p in props_note_only if p["kind"] == "examples"], [])

        # 3. Keeping the explained revision makes ask() stop nagging for content (only asks for length).
        memory.keep(rev_props)
        q = habits.ask("LinkedIn post", ops)
        self.assertIsNotNone(q)
        self.assertFalse(q["content"])
        self.assertTrue(q["length"])

        # 4. Unexplained raw diff + unpinned unannotated cut are hidden by default (rationale_only=True).
        memory.keep([
            {"kind": "examples", "example_kind": "revision", "purpose": "LinkedIn reel",
             "source": "/tmp/s2.mp4", "highlights": ['dropped "Random tangent."']},
            {"kind": "examples", "example_kind": "cut", "purpose": "LinkedIn reel",
             "source": "/tmp/s3.mp4", "output": "/tmp/unpinned.mp4", "pinned": False,
             "digest": {"mode": "speech", "opening": "Unpinned opener."}},
            {"kind": "defaults", "field": "size", "value": "1080x1920", "purpose": "TikTok clip"},
            {"kind": "defaults", "field": "captions", "value": True, "purpose": "LinkedIn reel"},
        ])
        # User-stated LinkedIn brief + 4 two-video agent-inferred rules -> inferred capped to INFERRED_WITH_BRIEF (2).
        ans = memory.answer("LinkedIn reel", None, "Open on a concrete number.", seconds=45)
        user_rule_id = next(x["id"] for x in ans if x["id"].startswith("r"))
        e1 = edit_log.log({"output": "/tmp/a.mp4", "source": "/tmp/v1.mp4", "purpose": "LinkedIn reel",
                           "before": {}, "after": {}, "ops": [], "cost": {"total": 1}, "note": "", "proposals": []})
        e2 = edit_log.log({"output": "/tmp/b.mp4", "source": "/tmp/v2.mp4", "purpose": "LinkedIn reel",
                           "before": {}, "after": {}, "ops": [], "cost": {"total": 1}, "note": "", "proposals": []})
        # Unconfirmed agent remember() cannot overwrite a user-stated rule via replaces.
        with self.assertRaises(ValueError):
            memory.remember("Agent rewrite of brief", purpose="LinkedIn reel", review=e1["id"], replaces=[user_rule_id])
        self.assertTrue(any(r["id"] == user_rule_id for r in memory.profile()["rules"]))
        inferred = []
        for idx_r in range(4):
            r = memory.remember(f"Inferred habit {idx_r}", purpose="LinkedIn reel", review=e1["id"])
            r = memory.remember(f"Inferred habit {idx_r}", purpose="LinkedIn reel", review=e2["id"], replaces=[r["id"]])
            inferred.append(r["id"])

        clean_prof = briefing.profile_text("LinkedIn post")
        self.assertNotIn("not for this purpose", clean_prof)
        self.assertNotIn("1080x1920", clean_prof)
        self.assertIn("Cut the greeting and open on data.", clean_prof)
        self.assertNotIn("Random tangent.", clean_prof)
        self.assertNotIn("Unpinned opener.", clean_prof)
        self.assertIn("take precedence over agent-inferred notes", clean_prof)
        shown_inferred = [rid for rid in inferred if f"[{rid}]" in clean_prof]
        self.assertEqual(len(shown_inferred), briefing.INFERRED_WITH_BRIEF)

        # Legacy mode still shows cross-platform defaults and all active inferred rules, as the profile did before
        # reference cuts, so the simulated-user baseline stays comparable.
        legacy_prof = briefing.profile_text("LinkedIn post", include_examples=False, legacy_rules=True)
        self.assertIn("not for this purpose", legacy_prof)
        self.assertEqual(len([rid for rid in inferred if f"[{rid}]" in legacy_prof]), 4)

    def test_direct_chat_edit_capture_and_isolation(self):
        src = make_video(self.media_dir / "talk.mp4", duration=3.0).resolve()
        make_index(src, sample_words())
        out = (self.root / "clip.mp4").resolve()
        video = [{"source": str(src), "in": 0.13, "out": 1.27}, {"source": str(src), "in": 1.53, "out": 2.75}]
        render.render_timeline({"video": video, "captions": True, "purpose": "LinkedIn reel"}, out)

        before_rec = runs._snapshot_record(str(out))
        self.assertIsNotNone(before_rec)
        # No re-render -> returns None and logs nothing.
        self.assertIsNone(runs._record_chat_edit(before_rec, str(out), str(out), "What is this clip about?"))
        self.assertEqual(edit_log.edits(out, include_chat=True), [])

        # Assistant re-renders clip dropping the opening sentence.
        render.render_timeline({"video": [video[1]], "captions": True, "purpose": "LinkedIn reel"}, out)
        ev = runs._record_chat_edit(before_rec, str(out), str(out), "Cut the opening greeting")
        self.assertIsNotNone(ev)
        self.assertEqual(ev["instruction"], "Cut the opening greeting")
        self.assertTrue(ev["changes"])
        rev_props = [p for p in ev["proposals"] if p["kind"] == "examples" and p.get("example_kind") == "revision"]
        self.assertEqual(len(rev_props), 1)
        self.assertFalse(rev_props[0]["default_checked"])
        self.assertEqual(rev_props[0]["edit"], ev["edit"])

        # Manual edits() excludes chat_edit so costChart stays clean; include_chat & feedback_text surface it.
        self.assertEqual(edit_log.edits(out), [])
        chat_rows = edit_log.edits(out, include_chat=True)
        self.assertEqual(len(chat_rows), 1)
        self.assertEqual(chat_rows[0]["kind"], "chat_edit")
        self.assertIsNone(chat_rows[0]["cost"])
        self.assertGreater(chat_rows[0]["chat_cost"]["words"], 0)
        fb = briefing.feedback_text(out)
        self.assertIn(f"assistant edit {ev['edit']}", fb)
        self.assertIn("Cut the opening greeting", fb)
        # remember() accepts chat_edit ids as supporting evidence.
        rule = memory.remember("Skip greetings on LinkedIn", purpose="LinkedIn reel", review=ev["edit"])
        self.assertEqual(rule["support"], [ev["edit"]])

        # Pure setting chat edit (captions off, same duration) -> typed default, no empty revision or spurious length.
        before_set = runs._snapshot_record(str(out))
        render.render_timeline({"video": [video[1]], "captions": False, "purpose": "LinkedIn reel"}, out)
        ev2 = runs._record_chat_edit(before_set, str(out), str(out), "Turn captions off")
        self.assertIsNotNone(ev2)
        self.assertTrue(any(p["kind"] == "defaults" and p["field"] == "captions" and p["value"] is False for p in ev2["proposals"]))
        self.assertFalse(any(p.get("example_kind") == "revision" for p in ev2["proposals"]))
        self.assertFalse(any(p.get("field") == "length" for p in ev2["proposals"]))

    def test_platform_isolation_rule_scoping_and_validation(self):
        # Identical rule text on another platform must not steal a confirmed LinkedIn rule.
        r_li = memory.remember("Start with a hook", purpose="LinkedIn reel", confirmed=True)
        e_tt = edit_log.log({"output": "/tmp/tt.mp4", "source": "/tmp/tt-src.mp4", "purpose": "TikTok clip",
                             "before": {}, "after": {}, "ops": [], "cost": {"total": 1}, "note": "", "proposals": []})
        r_tt = memory.remember("Start with a hook", purpose="TikTok clip", review=e_tt["id"], confirmed=False)
        self.assertNotEqual(r_li["id"], r_tt["id"])
        rules = memory.profile()["rules"]
        self.assertEqual(len(rules), 2)
        self.assertTrue(any(r["id"] == r_li["id"] and r["confirmed"] for r in rules))
        # Unconfirmed remember on the same platform cannot overwrite the confirmed rule.
        e_li = edit_log.log({"output": "/tmp/li.mp4", "source": "/tmp/li-src.mp4", "purpose": "LinkedIn post",
                             "before": {}, "after": {}, "ops": [], "cost": {"total": 1}, "note": "", "proposals": []})
        with self.assertRaises(ValueError):
            memory.remember("Start with a hook", purpose="LinkedIn post", review=e_li["id"], confirmed=False)
        # keep() confirms an existing tentative rule in the same group instead of dropping it.
        kept = memory.keep([{"kind": "rules", "text": "Start with a hook", "purpose": "TikTok video"}])
        self.assertEqual(kept[0]["id"], r_tt["id"])
        self.assertTrue(kept[0]["confirmed"])

        # Platform vs non-platform purposes never cross-pollinate, and defaults(None) stays global.
        self.assertEqual(memory.related("LinkedIn reel", "team reel"), 0.0)
        memory.keep([
            {"kind": "defaults", "field": "size", "value": "1080x1920", "purpose": "TikTok clip"},
            {"kind": "defaults", "field": "card", "value": False, "purpose": "TikTok clip"},
            {"kind": "defaults", "field": "length", "value": 30.0, "purpose": "TikTok clip"},
        ])
        self.assertEqual(memory.defaults(None), {})
        self.assertIsNone(memory.length_note(None))
        self.assertIsNone(memory.too_long(None, 90.0))
        prof_all = briefing.profile_text(None)
        self.assertIn("for TikTok clips", prof_all)
        self.assertNotIn("no end card for every clip", prof_all)

        # Unrelated non-platform purposes keep separate lengths; display_defaults exposes all IDs.
        memory.answer("podcast highlight", None, seconds=60)
        memory.answer("product demo", None, seconds=25)
        self.assertEqual(memory.defaults("podcast highlight")["length"], 60.0)
        self.assertEqual(memory.defaults("product demo")["length"], 25.0)
        disp_ids = [r["ids"] for r in memory.display_defaults() if r["field"] == "length"]
        self.assertGreaterEqual(len(disp_ids), 3)
        self.assertTrue(all(len(ids) >= 1 for ids in disp_ids))
        # set_defaults validates caption_style and rejects bool for music/music_fade; answer validates seconds first.
        with self.assertRaises(ValueError):
            memory.set_defaults("LinkedIn reel", {"caption_style": {"bad_key": 1}})
        with self.assertRaises(ValueError):
            memory.set_defaults("LinkedIn reel", {"music": True})
        with self.assertRaises(ValueError):
            memory.set_defaults("LinkedIn reel", {"music_fade": False})
        before_rules = len(memory.profile()["rules"])
        with self.assertRaises(ValueError):
            memory.answer("LinkedIn reel", None, "Do not partially commit this", seconds=0)
        self.assertEqual(len(memory.profile()["rules"]), before_rules)

    def test_changes_empty_cuts_duplicate_clips_and_fit_reframe(self):
        src = make_video(self.media_dir / "talk.mp4", duration=3.0)
        idx = make_index(src, sample_words())
        # Empty cuts list is still diffed as speech drops with 0.0 s after.
        ch = taste.changes(idx, {"cuts": [[0.2, 1.2]]}, {"cuts": []}, [])
        self.assertTrue(any(o["op"] == "drop" for o in ch["ops"]))
        self.assertGreater(ch["cost"]["words"], 0)
        self.assertEqual(ch["seconds"], {"before": 1.0, "after": 0.0})

        # Removing one duplicate clip does not emit false "move"; fit change suppresses spurious reframe.
        ch2 = taste.changes(
            None,
            {"clips": ["a.mp4 [0-1]", "a.mp4 [0-1]"], "fit": "crop", "reframe": "follow"},
            {"clips": ["a.mp4 [0-1]"], "fit": "blur", "reframe": None},
            [],
        )
        self.assertFalse(any(o["op"] == "move" for o in ch2["ops"]))
        self.assertFalse(any(o["op"] == "set" and o["field"] == "reframe" for o in ch2["ops"]))
        self.assertTrue(any(o["op"] == "set" and o["field"] == "fit" and o["to"] == "blur" for o in ch2["ops"]))

    def test_review_save_clears_caption_style_and_defers_fixes_on_render_error(self):
        src = make_video(self.media_dir / "talk.mp4", duration=3.0)
        make_index(src, sample_words())
        out = self.root / "styled.mp4"
        memory.keep([{"kind": "defaults", "field": "caption_style", "value": {"size": 0.065}, "purpose": "LinkedIn reel"}])
        render.render_timeline({
            "size": "640x360", "fps": 30, "captions": True, "purpose": "LinkedIn reel",
            "video": [{"source": str(src), "in": 0.13, "out": 1.27}],
        }, out)
        st = review.state(str(out))
        # a default kept as a fraction of the height becomes the same size against the default for a wide frame
        self.assertAlmostEqual(st["settings"]["caption_style"]["size"], 0.065 * 288 / 16, places=2)

        # Clearing caption_style in review.save() must not be overwritten by profile defaults.
        saved = review.save(str(out), {
            "version": str(st["version"]),
            "clips": [{"i": 0, "first": st["clips"][0]["first"], "last": st["clips"][0]["last"]}],
            "settings": {**st["settings"], "caption_style": None},
        }, threading.Lock())
        self.assertIsNone(saved["state"]["settings"]["caption_style"])

        # Failed render must not persist pending word fixes to fixes.json.
        st2 = saved["state"]
        with self.assertRaises(ValueError):
            review.save(str(out), {
                "version": str(st2["version"]),
                "clips": [{"i": 0, "in": 2.0, "out": 1.0}],  # invalid reversed range
                "settings": st2["settings"],
                "fixes": [{"source": str(src), "k": 0, "text": "BROKEN"}],
            }, threading.Lock())
        self.assertEqual(edit.Index(src).fixes(), {})

    def test_proposal_note_instruction_final_duration_rejected_feedback_and_simusers(self):
        from framx import server
        # Both note and instruction emit a rule proposal for note AND an opt-in revision for instruction.
        props = habits.proposals(
            None, [{"op": "drop", "s": 0.2, "text": "Hello world."}],
            "LinkedIn reel", [], "Always open with a number.", instruction="Cut the intro sentence",
        )
        rules = [p for p in props if p["kind"] == "rules"]
        revs = [p for p in props if p["kind"] == "examples" and p.get("example_kind") == "revision"]
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0]["text"], "Always open with a number.")
        self.assertEqual(len(revs), 1)
        self.assertFalse(revs[0]["default_checked"])

        # Rejected-only feedback never instructs remember(review=eN); server.remember sees chat_edit videos.
        edit_log.log_proposal_rejection(str(self.root / "rej.mp4"), None, "TikTok clip", "Cut it shorter", "Trimmed 5s.")
        fb_rej = briefing.feedback_text(self.root / "rej.mp4")
        self.assertIn("discarded proposal", fb_rej)
        self.assertNotIn("call remember with review=", fb_rej)

        nothing = taste.changes(None, {}, {}, [])
        e1 = edit_log.log_chat_edit(str(self.root / "c1.mp4"), "/tmp/s1.mp4", "YouTube recap", {}, {}, nothing, "cut", [])
        e2 = edit_log.log_chat_edit(str(self.root / "c2.mp4"), "/tmp/s2.mp4", "YouTube recap", {}, {}, nothing, "cut", [])
        r1 = memory.remember("Keep concrete metrics", purpose="YouTube recap", review=e1["id"])
        msg = server.remember("Keep concrete metrics", purpose="YouTube recap", review=e2["id"], replaces=[r1["id"]])
        self.assertIn("applies now", msg)

        # Failed Proposal.accept() followed by discard() does not log a false rejection.
        src = make_video(self.media_dir / "talk.mp4").resolve()
        make_index(src, sample_words())
        out = (self.root / "prop.mp4").resolve()
        render.render_timeline({"video": [{"source": str(src), "in": 0.1, "out": 1.3}], "captions": True}, out)
        body = {"version": "0", "clips": [{"i": 0}], "settings": {"captions": True}}
        p = proposals.Proposal(str(out), {**body, "version": str(review.record(out)["mtime"])}, "Trim", "codex", None)
        p.finish(json.dumps({"changes": {"video": [{"source": str(src), "in": 0.1, "out": 1.0}]}, "at": 0, "summary": "Trimmed."}))
        p.run.set(status="done")
        # Mutate body version to make accept fail, then discard.
        p.body = body
        with self.assertRaises(ValueError):
            p.accept()
        p.discard()
        self.assertEqual(edit_log.edits(out, include_rejected=True), [])

        # simusers consensus strict majority on even ballots + report handles 1-round run.
        import importlib.util
        sim_path = Path(__file__).resolve().parents[1] / "eval" / "simusers.py"
        spec = importlib.util.spec_from_file_location("simusers_reg", sim_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(mod.consensus_sentences([[1, 2], [1, 3], [2, 3], [1, 2]]), [1, 2])
        run_dir = self.root / "simrun"
        (run_dir / "none").mkdir(parents=True)
        (run_dir / "none" / "01.json").write_text(json.dumps({
            "round": 1, "method": "none", "id": "ted/linkedin", "talk": "ted", "context": "linkedin",
            "purpose": "LinkedIn reel", "seconds": 45.0, "satisfied": False,
            "cost": {"words": 10, "settings": 1, "spellings": 0, "clips": 0, "total": 11}, "usage": [],
        }))
        mod.report(run_dir, judge=False)
        self.assertTrue((run_dir / "summary.md").is_file())

    def test_memory_review_server_and_eval_regressions(self):
        import importlib.util
        from unittest import mock
        from framx import server

        # 1. Read-only edits() does not create data_dir when absent.
        fresh_dir = self.root / "uncreated-data"
        prev = storage.DATA
        storage.DATA = fresh_dir
        try:
            self.assertEqual(edit_log.edits(), [])
            self.assertFalse(fresh_dir.exists())
        finally:
            storage.DATA = prev

        # 2. profile_text("") includes platform extra defaults; profile_text(None) isolates related non-platform groups.
        memory.keep([
            {"kind": "defaults", "field": "card", "value": False, "purpose": "LinkedIn reel"},
            {"kind": "defaults", "field": "music", "value": 16, "purpose": "LinkedIn reel"},
            {"kind": "defaults", "field": "card", "value": True, "purpose": "sales pitch"},
            {"kind": "defaults", "field": "music", "value": 14, "purpose": "sales demo"},
        ])
        self.assertIn("no end card for LinkedIn clips", briefing.profile_text(""))
        self.assertIn("music: 16 dB under the voices for LinkedIn clips", briefing.profile_text(""))
        prof_all = briefing.profile_text(None)
        self.assertNotIn("music: 14 dB under the voices for sales pitch", prof_all)
        self.assertIn("music: 14 dB under the voices for sales demo", prof_all)

        # 3. _same_group / display_defaults fold non-platform plurals and case.
        memory.keep([
            {"kind": "defaults", "field": "fit", "value": "blur", "purpose": "Podcast Highlight"},
            {"kind": "defaults", "field": "fit", "value": "crop", "purpose": "podcast highlights"},
        ])
        fit_rows = [r for r in memory.display_defaults() if r["field"] == "fit"]
        self.assertEqual(len(fit_rows), 1)
        self.assertEqual(len(fit_rows[0]["ids"]), 1)

        # 4. changes() preserves reframe when switching blur -> crop, and skips false move on duplicate clip delete.
        ch_crop = taste.changes(None, {"fit": "blur", "focus": None, "reframe": None},
                                {"fit": "crop", "focus": "follow", "reframe": "follow"}, [])
        fields = {o["field"]: o["to"] for o in ch_crop["ops"] if o["op"] == "set"}
        self.assertEqual(fields, {"fit": "crop", "reframe": "follow"})
        ch_dup = taste.changes(None, {"clips": ["a.mp4 [0-1]", "b.mp4 [0-1]", "a.mp4 [0-1]"]},
                               {"clips": ["b.mp4 [0-1]", "a.mp4 [0-1]"]}, [])
        self.assertFalse(any(o["op"] == "move" for o in ch_dup["ops"]))

        # 5. suggestions() cancels proposal-reverted caption_style->None, end_card->[], and drop+add.
        for i in (1, 2):
            edit_log.log({
                "output": str(self.root / f"rev{i}.mp4"), "source": str(self.root / f"s{i}.mp4"), "purpose": "TikTok post",
                "before": {"caption_style": None, "end_card": [], "cuts": [[0.0, 5.0]]},
                "after": {"caption_style": {"size": 0.065}, "end_card": ["Hi"], "cuts": [[0.0, 5.0]]},
                "ops": [
                    {"op": "set", "field": "caption_style", "from": None, "to": {"size": 0.065}},
                    {"op": "set", "field": "end_card", "from": [], "to": ["Hi"]},
                    {"op": "drop", "s": 0.0, "text": "Intro"},
                ],
                "proposal_ops": [
                    {"op": "set", "field": "caption_style", "from": {"size": 0.065}, "to": None},
                    {"op": "set", "field": "end_card", "from": ["Hi"], "to": []},
                    {"op": "add", "s": 0.0, "text": "Intro"},
                ],
                "cost": {"total": 1, "words": 0, "settings": 1, "spellings": 0, "clips": 0},
                "note": "", "proposals": [],
            })
        self.assertEqual([s for s in habits.suggestions() if s["group"] == "TikTok"], [])

        # 6. edit_log.log() tolerates non-dict JSON lines; videos_behind counts source-less clips by output path.
        edits_path = storage.data_dir() / "edits.jsonl"
        with edits_path.open("a") as f:
            f.write("null\n[]\n")
        e_a = edit_log.log({"output": str(self.root / "montage.mp4"), "source": None, "purpose": "Instagram reel",
                            "ops": [], "cost": {"total": 0, "words": 0, "settings": 0, "spellings": 0, "clips": 0}, "note": "", "proposals": []})
        e_b = edit_log.log({"output": str(self.root / "montage.mp4"), "source": None, "purpose": "Instagram reel",
                            "ops": [], "cost": {"total": 0, "words": 0, "settings": 0, "spellings": 0, "clips": 0}, "note": "", "proposals": []})
        r_m = memory.remember("Keep snappy cuts", purpose="Instagram reel", review=e_a["id"])
        r_m = memory.remember("Keep snappy cuts", purpose="Instagram reel", review=e_b["id"], replaces=[r_m["id"]])
        self.assertEqual(memory.videos_behind(r_m, edit_log.edit_sources()), 1)
        self.assertFalse(memory.active(r_m, edit_log.edit_sources()))

        # 7. Validation guards: answer(None, seconds), caption_style=False, size=10x10, server.remember no partial commit.
        with self.assertRaises(ValueError):
            memory.answer(None, None, seconds=45)
        with self.assertRaises(ValueError):
            memory.set_defaults("LinkedIn reel", {"caption_style": False})
        with self.assertRaises(ValueError):
            memory.set_defaults("LinkedIn reel", {"size": "10x10"})
        before_prof = memory.profile()
        with self.assertRaises(Exception):
            server.remember(rule="Keep hooks", purpose="LinkedIn reel", confirmed=False,
                            settings={"fit": "blur"}, seconds=0)
        self.assertEqual(memory.profile(), before_prof)

        # 8. review.log_review uses the saved version's source & index for proposals; review.save rejects bad fixes before rendering.
        src_a = make_video(self.media_dir / "srcA.mp4", duration=2.0)
        src_b = make_video(self.media_dir / "srcB.mp4", duration=2.0)
        make_index(src_a, sample_words())
        make_index(src_b, [{"w": "Bravo", "s": 0.1, "e": 0.4, "p": 0.95, "on": 0.1, "off": 0.4, "cut_after": 0.45, "cut_db": -50.0}])
        out_ab = self.root / "ab.mp4"
        render.render_timeline({"size": "320x240", "fps": 15, "captions": False,
                                "video": [{"source": str(src_a), "in": 0.1, "out": 1.0}]}, out_ab)
        rec_a = review.record(out_ab)
        render.render_timeline({"size": "320x240", "fps": 15, "captions": False,
                                "video": [{"source": str(src_b), "in": 0.05, "out": 0.6}]}, out_ab)
        rec_b = review.record(out_ab)
        logged = review.log_review(str(out_ab), rec_a, rec_b, {}, [])
        cut_props = [p for p in logged["proposals"] if p.get("example_kind") == "cut"]
        self.assertEqual(len(cut_props), 1)
        self.assertEqual(cut_props[0]["source"], str(src_b.resolve()))
        self.assertEqual(cut_props[0]["digest"]["mode"], "speech")
        before_mtime = out_ab.stat().st_mtime_ns
        st_b = review.state(str(out_ab))
        with self.assertRaises((FileNotFoundError, LookupError)):
            review.save(str(out_ab), {
                "version": str(st_b["version"]),
                "clips": [{"i": 0, "in": 0.05, "out": 0.5}],
                "settings": st_b["settings"],
                "fixes": [{"source": str(self.root / "nonexistent.mp4"), "k": 0, "text": "Oops"}],
            }, threading.Lock())
        self.assertEqual(out_ab.stat().st_mtime_ns, before_mtime)

        # 9. simusers.chain rolls back cleanly on error and refuses symlinked data_dir.
        sim_path = Path(__file__).resolve().parents[1] / "eval" / "simusers.py"
        spec = importlib.util.spec_from_file_location("simusers_chain_test", sim_path)
        sim_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sim_mod)
        chain_out = self.root / "chain-test"
        chain_data = chain_out / "data"
        chain_data.mkdir(parents=True)
        (chain_data / "marker.txt").write_text("original")
        prev_data = storage.DATA
        storage.DATA = chain_data
        try:
            def _boom(*a, **kw):
                (chain_data / "marker.txt").write_text("mutated")
                raise RuntimeError("boom")
            with mock.patch.object(sim_mod, "one_round", side_effect=_boom), \
                    mock.patch.object(sim_mod, "tasks", return_value=[{"id": "t1", "purpose": "LinkedIn reel"}]):
                with self.assertRaises(RuntimeError):
                    sim_mod.chain("framx", chain_out, self.root, None, 1)
            self.assertEqual((chain_data / "marker.txt").read_text(), "original")
            self.assertFalse((chain_out / ".round-backup").exists())
            link_data = self.root / "symlink-data"
            link_data.symlink_to(chain_data)
            storage.DATA = link_data
            with mock.patch.object(sim_mod, "tasks", return_value=[]):
                with self.assertRaisesRegex(RuntimeError, "symlink"):
                    sim_mod.chain("framx", chain_out, self.root, None, 1)
        finally:
            storage.DATA = prev_data


class TestCaptionLook(IsolatedTestCase):
    SETTLED = {"total": 1, "words": 0, "settings": 1, "spellings": 0, "clips": 0}

    def test_show_says_each_key_in_plain_words(self):
        show = lambda v: taste.show("caption_style", v)
        self.assertEqual(show({"size": 1.4, "highlight": "#FFD60A"}), "large (1.4x), yellow highlight")
        self.assertEqual(show({"highlight": False, "background": "#000000AA"}), "no highlight, on a box")
        self.assertEqual(show({"font": "Futura", "color": "#FFFFFF"}), "Futura, white")
        self.assertEqual(show({"size": 0.8, "position": 0.7}), "small (0.8x), bottom at 0.7")
        self.assertEqual(show({"size": 1}), "medium (1x)")
        self.assertEqual(show({"keywords": ["mass extinction", "asteroid"], "area": [0.35, 0.98]}),
                         "key words mass extinction / asteroid, beside the picture")
        self.assertEqual(show({}), "standard")
        # a record or profile from before scales holds a fraction of the frame's height, and keys left empty
        self.assertEqual(show({"size": 0.04, "position": None, "background": None}), "small (0.04 of the height)")
        self.assertEqual(show({"size": 0.05}), "medium (0.05 of the height)")
        self.assertEqual(show({"size": 0.065, "position": None, "background": "#000000AA"}),
                         "large (0.065 of the height), on a box")
        memory.keep([{"kind": "defaults", "field": "caption_style", "purpose": "TikTok post",
                      "value": {"size": 1.3, "highlight": False, "background": "#000000AA"}}])
        row = next(r for r in memory.display_defaults() if r["field"] == "caption_style")
        self.assertEqual(row["text"], "caption look large (1.3x), no highlight, on a box")

    def test_changes_learn_only_the_look_that_lasts(self):
        old = {"caption_style": {"size": None, "position": 0.7, "background": None}}  # a record from before
        ch = taste.changes(None, old, {"caption_style": {"position": 0.7}}, [])
        self.assertEqual((ch["ops"], ch["cost"]["settings"]), ([], 0))
        ch = taste.changes(None, {"caption_style": {"position": 0.7}},
                           {"caption_style": {"position": 0.7, "keywords": ["asteroid"], "area": [0.4, 1.0]}}, [])
        self.assertEqual(ch["ops"], [])
        ch = taste.changes(None, old, {"caption_style": {"position": 0.7, "size": 1.4, "keywords": ["asteroid"]}}, [])
        self.assertEqual([(o["field"], o["from"], o["to"]) for o in ch["ops"]],
                         [("caption_style", {"position": 0.7}, {"position": 0.7, "size": 1.4})])
        props = habits.proposals(None, ch["ops"], "TikTok post", [], "")
        self.assertEqual([(p["field"], p["value"]) for p in props], [("caption_style", {"position": 0.7, "size": 1.4})])
        only_words = [{"op": "set", "field": "caption_style", "from": None, "to": {"keywords": ["asteroid"]}}]
        self.assertEqual(habits.proposals(None, only_words, "TikTok post", [], ""), [])

    def test_suggestions_leave_out_what_belongs_to_one_video(self):
        for i, extra in ((1, {"keywords": ["asteroid"]}), (2, {"area": [0.4, 1.0]})):
            old = {"size": None, "position": None, "background": None}
            edit_log.log({"output": str(self.root / f"c{i}.mp4"), "source": str(self.root / f"s{i}.mp4"),
                          "purpose": "TikTok post", "before": {"caption_style": old},
                          "after": {"caption_style": {"size": 1.4, **extra}},
                          "ops": [{"op": "set", "field": "caption_style", "from": old, "to": {"size": 1.4, **extra}}],
                          "cost": self.SETTLED, "note": "", "proposals": []})
        got = [s for s in habits.suggestions() if s["kind"] == "default"]
        self.assertEqual([s["item"]["value"] for s in got], [{"size": 1.4}])
        memory.keep([got[0]["item"]])
        self.assertEqual([s for s in habits.suggestions() if s["kind"] == "default"], [])

    def test_defaults_refuse_keys_that_belong_to_one_video(self):
        from framx import server
        with self.assertRaisesRegex(ValueError, "one video"):
            memory.set_defaults("TikTok post", {"caption_style": {"keywords": ["asteroid"]}})
        with self.assertRaisesRegex(Exception, "one video"):  # the tool reports the ValueError as a tool error
            server.remember(settings={"caption_style": {"area": [0.4, 1.0]}}, purpose="TikTok post")
        self.assertEqual(memory.profile()["defaults"], [])
        kept = memory.set_defaults("TikTok post", {"caption_style": {"font": "futura", "keywords": ["asteroid"]}})
        self.assertEqual(kept[0]["value"], {"font": "Futura"})
        with self.assertRaisesRegex(ValueError, "color, highlight, font"):  # names the keys a default takes
            memory.set_defaults("TikTok post", {"caption_style": {"colour": "#FFFFFF"}})
        with self.assertRaisesRegex(Exception, "not a font libass finds on this Mac"):  # it would draw a fallback
            server.remember(settings={"caption_style": {"font": "Comic Sans"}}, purpose="TikTok post")

    def test_an_app_save_keeps_the_clips_layout(self):
        """A split and a background survive a save from the app, a blurred background on the first clip included,
        and the app knows which clip is a split, so it does not offer one crop in its place."""
        src = make_video(self.media_dir / "wide.mp4", duration=3.0)
        make_index(src, sample_words())
        out = self.root / "layout.mp4"
        render.render_timeline({"size": "360x640", "fps": 30, "video": [
            {"source": str(src), "in": 0.13, "out": 1.27, "fit": "pad", "background": "blur"},
            {"source": str(src), "in": 1.53, "out": 2.75, "focus": [[0.3, 0.4], [0.7, 0.4]], "zoom": [1.2, 1.2]}]}, out)
        st = review.state(str(out))
        self.assertEqual([c["split"] for c in st["clips"]], [False, True])
        review.save(str(out), {"version": str(st["version"]), "settings": {**st["settings"], "captions": False},
                               "clips": [{"i": k, "first": c["first"], "last": c["last"]} for k, c in enumerate(st["clips"])]},
                    threading.Lock())
        video = review.record(str(out))["timeline"]["video"]
        self.assertEqual([(c["background"], c["focus"], c["zoom"]) for c in video],
                         [("blur", [0.5, 0.5], None), ("#000000", [[0.3, 0.4], [0.7, 0.4]], [1.2, 1.2])])

    def test_an_app_save_keeps_the_agents_caption_file(self):
        src = make_video(self.media_dir / "talk.mp4", duration=3.0)
        make_index(src, sample_words())
        own = self.root / "own.ass"
        own.write_text(ass(640, 360, ["Dialogue: 0,0:00:00.30,0:00:01.10,Caption,,0,0,0,,Hello world.",
                                      "Dialogue: 0,0:00:01.70,0:00:02.60,Caption,,0,0,0,,Build fast."]))
        out = self.root / "own.mp4"
        render.render_timeline({"size": "640x360", "fps": 30, "video": [{"source": str(src)}], "caption_file": str(own)}, out)
        st = review.state(str(out))
        self.assertEqual(st["caption_file"], {"name": "own.ass", "captions": 2})
        self.assertFalse(st["settings"]["captions"])  # framx's own are off; the app shows the file's lines as cues
        self.assertEqual([t for _, _, t in st["cues"]], ["Hello world.", "Build fast."])
        saved = review.save(str(out), {"version": str(st["version"]), "settings": st["settings"],
                                       "clips": [{"i": 0, "first": st["clips"][0]["first"], "last": st["clips"][0]["last"]}]},
                            threading.Lock())
        rec = review.record(str(out))
        self.assertEqual(rec["timeline"]["caption_file"]["path"], str(own.resolve()))
        self.assertEqual((rec["settings"]["captions"], rec["settings"]["caption_file"]), (False, "own.ass"))
        self.assertEqual(saved["state"]["caption_file"], {"name": "own.ass", "captions": 2})
        st = saved["state"]  # the file is drawn in the frame's pixels, so the app keeps its shape
        self.assertEqual(st["settings"]["size"], st["source_size"])  # which the editor sends as "source": it saves
        review.save(str(out), {"version": str(st["version"]), "settings": {**st["settings"], "size": "source"},
                               "clips": [{"i": 0, "first": st["clips"][0]["first"], "last": st["clips"][0]["last"] - 1}]},
                    threading.Lock())
        st = review.state(str(out))
        with self.assertRaises(ValueError) as e:
            review.save(str(out), {"version": str(st["version"]), "settings": {**st["settings"], "size": "360x640"},
                                   "clips": [{"i": 0, "first": st["clips"][0]["first"], "last": st["clips"][0]["last"]}]},
                        threading.Lock())
        self.assertIn("Ask the agent to change the shape", str(e.exception))
        reference_cuts.add_reference(out, purpose="LinkedIn reel")  # a reference cut says where its captions came from
        self.assertIn("captions from own.ass", briefing.profile_text("LinkedIn reel"))
        plain = self.root / "plain.mp4"
        render.render_timeline({"size": "640x360", "fps": 30, "video": [{"source": str(src)}]}, plain)
        self.assertIsNone(review.state(str(plain))["caption_file"])
        self.assertIn("caption_file is the agent's own subtitle script", proposals.CAPTION_LOOK)


if __name__ == "__main__":
    unittest.main()
