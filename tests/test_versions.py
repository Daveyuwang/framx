"""Delivery sets are separate editable projects with a verified clock and mix."""
import asyncio
from concurrent.futures import CancelledError
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from unittest import mock

import numpy as np
from PIL import Image

from framx import delivery, framing, headless, media, review, revision, sound, timeline, versions
from tests.helpers import EMPTY_BOX, IsolatedTestCase, make_video


class TestVersions(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.src = make_video(self.media_dir / "Private footage.mp4", duration=2)
        self.out = self.root / "First cut.mp4"
        r = headless.edit_video(self.out, video=self.src, cuts=[[1, 2], [0, .5]])
        self.version = r["version"]
        self.dir = self.root / "Deliveries"

    def create(self, sizes=None, **kwargs):
        return versions.deliver_versions(self.out, self.dir, sizes or ["180x320", "240x240"],
                                         version=self.version, **kwargs)

    def test_one_wording_change_keeps_each_saved_composition_and_mix(self):
        master, tall = self.root / "Wide.mp4", self.root / "Tall.mp4"
        headless.edit_video(master, video=self.out, size="640x360", sidecars="none",
                            add_text={"text": "River walk", "position": "top-left"})
        headless.edit_video(tall, video=master, size="180x320", fit="pad",
                            layout={"overlays": {"0": {"position": [.55, .62]}}}, sidecars="none")
        old = [p.read_bytes() for p in (master, tall)]
        spec = {"old": "River", "new": "Forest", "versions": {"180x320": str(tall)}}
        call = subprocess.run([sys.executable, "-m", "framx", "deliver-versions", str(master), str(self.dir),
                               "--size", "640x360", "--size", "180x320", "--sync-text", json.dumps(spec),
                               "--sidecars", "none", "--json"], text=True, capture_output=True, timeout=90)
        self.assertEqual(call.returncode, 0, call.stderr + call.stdout[:500])
        result = json.loads(call.stdout)
        self.assertEqual(len(result["versions"]), 2)
        for src, made in zip((master, tall), result["versions"]):
            self.assertTrue(made["same_audio_packets"])
            saved = review.record(made["output"])
            self.assertEqual(saved["revision"]["base"]["output"], str(src.resolve()))
            before, after = (review.record(p)["request"] for p in (src, made["output"]))
            self.assertEqual(after["overlays"][0], {**before["overlays"][0], "text": "Forest walk"})
            self.assertEqual(after["video"], before["video"])
        self.assertEqual([p.read_bytes() for p in (master, tall)], old)

        different = self.root / "Custom.mp4"
        headless.edit_video(different, video=tall, replace_text=["walk", "trip"], sidecars="none")
        spec["versions"]["180x320"] = str(different)
        target = self.root / "Stale"
        with self.assertRaisesRegex(ValueError, "Custom.mp4.*different wording"):
            versions.deliver_versions(master, target, ["640x360", "180x320"], sync_text=spec)
        self.assertFalse(target.exists())

    def test_sync_allows_a_line_wrap_in_chinese_but_stops_for_drafts_and_repeated_words(self):
        from framx import drafts
        master, tall = self.root / "Wide.mp4", self.root / "Tall.mp4"
        phrase = "海洋研究院助理研究员李强"
        headless.edit_video(master, video=self.out, size="640x360", sidecars="none", check="media",
                            add_text={"text": phrase, "position": "top-left"})
        headless.edit_video(tall, video=master, size="180x320", sidecars="none", check="media",
                            replace_text=[phrase, "海洋研究院\n助理研究员李强"])
        spec = {"old": "李强", "new": "李洋", "versions": {"180x320": str(tall)}}
        saved = review.record(tall)
        self.assertEqual(saved["request"]["overlays"][0]["text"], "海洋研究院\n助理研究员李强")
        drafts.keep(saved, drafts.timeline_id(saved), {"changed": True})
        with self.assertRaisesRegex(ValueError, "Tall.mp4.*unsaved"):
            versions.deliver_versions(master, self.dir, ["640x360", "180x320"], sync_text=spec)
        self.assertFalse(self.dir.exists())
        drafts.keep(saved, drafts.timeline_id(saved), None)
        result = versions.deliver_versions(master, self.dir, ["640x360", "180x320"], sync_text=spec, sidecars="none")
        for row, expected in zip(result["versions"], ("海洋研究院助理研究员李洋", "海洋研究院\n助理研究员李洋"), strict=True):
            self.assertEqual(review.record(row["output"])["request"]["overlays"][0]["text"], expected)
        with self.assertRaisesRegex(ValueError, "Multiple matches"):
            headless._rewrite({"overlays": [{"text": "Two lines"}, {"text": "Two\nlines"}]}, ["Two lines", "One"])

    def test_mcp_sync_revises_the_requested_caption_and_requires_exact_matches(self):
        from framx import server
        from mcp import Client

        master = self.root / "Words.mp4"
        headless.edit_video(master, video=self.out, sidecars="none", check="media",
                            subtitles=[{"start": .1, "end": 1.3, "text": "Good day"}])
        async def run():
            async with Client(server.mcp) as client:
                return await client.call_tool("deliver_versions", {"video": str(master), "directory": str(self.dir),
                    "sizes": ["240x240"], "sync_text": {"old": "day", "new": "morning"}, "pictures": False,
                    "sidecars": "none", "check": "media"})
        res = asyncio.run(run())
        self.assertFalse(res.is_error, res.content[0])
        saved = review.record(res.structured_content["versions"][0]["output"])
        self.assertEqual(saved["request"]["subtitles"][0]["text"], "Good morning")
        with self.assertRaisesRegex(ValueError, "No exact match"):
            versions.deliver_versions(master, self.root / "More", ["240x240"], sync_text={"old": "bad", "new": "new"})

    def test_editable_variants_share_original_sources_and_preserve_the_mix(self):
        before = self.out.read_bytes()
        plan = self.create(dry_run=True, fit="blur")
        self.assertFalse(self.dir.exists())
        self.assertEqual(plan["status"], "planned")
        result = self.create(fit="blur")
        self.assertEqual(result["status"], "decoded", result)
        self.assertEqual(len(result["versions"]), 2)
        self.assertTrue(Path(result["sheet"]).read_bytes().startswith(b"\xff\xd8"))
        manifest = Path(result["manifest"]).read_text()
        self.assertNotIn("Private footage", manifest)
        self.assertNotIn(str(self.root), manifest)
        for row, planned, entry in zip(result["versions"], plan["versions"], json.loads(manifest)["versions"], strict=True):
            self.assertEqual(row["output"], planned["output"])
            self.assertEqual(row["frames"], 45)
            self.assertEqual(row["mix"], "pass")
            self.assertEqual(row["size"], planned["size"])
            self.assertEqual(self.dir.resolve() / entry["file"], Path(row["output"]))
            record = review.record(row["output"])
            self.assertEqual([c["source"] for c in record["request"]["video"]], [str(self.src.resolve())]*2)
            self.assertEqual(record["request"]["fit"], "blur")
            self.assertEqual(record["request"]["size"], "x".join(map(str, row["size"])))
        self.assertEqual(self.out.read_bytes(), before)
        with self.assertRaisesRegex(ValueError, "new folder"):
            self.create()

    def test_one_decode_of_each_delivery_and_of_the_shared_master(self):
        with mock.patch.object(revision, "_decode", wraps=revision._decode) as decode, \
                mock.patch.object(delivery, "_decode", side_effect=AssertionError("redundant decode")):
            result = self.create(["180x320", "240x240", "320x180"], sidecars="none", check="media")
        self.assertEqual(result["status"], "decoded", result)
        self.assertEqual(len(result["versions"]), 3)
        self.assertTrue(all(r["mix"] == "pass" and r["frames"] == 45 for r in result["versions"]))
        self.assertEqual(decode.call_count, 4)
        self.assertEqual(sum(Path(call.args[0]["path"]) == self.out.resolve() for call in decode.call_args_list), 1)
        self.assertTrue(all(not call.args[1].exists() for call in decode.call_args_list))

    def test_never_reuse_a_master_that_changed_during_a_delivery_set(self):
        with revision.reference(self.out) as load:
            load(revision.inspect(self.out), None)
            os.utime(self.out, (0, 0))
            with self.assertRaisesRegex(ValueError, "master changed"):
                load(revision.inspect(self.out), None)

    def test_malformed_comparison_cannot_publish_a_delivery(self):
        compare = revision.compare

        def missing_frame(*args, **kwargs):
            record = compare(*args, **kwargs)
            record["candidate"]["frames"] -= 1
            return record

        with mock.patch.object(revision, "compare", side_effect=missing_frame):
            failed = self.create(["240x240"])
        self.assertEqual(failed["status"], "error")
        self.assertIn("did not verify", failed["error"])
        self.assertFalse(self.dir.exists())

    def test_plain_movie_can_go_straight_to_multiple_sizes_and_continue_in_chat(self):
        plan = versions.deliver_versions(self.src, self.dir, ["180x320", "240x240"], dry_run=True)
        self.assertEqual(plan["source_mode"], "movie")
        self.assertFalse(self.dir.exists())
        self.assertIn("no edit of this movie", versions.summary(plan))
        with self.assertRaisesRegex(ValueError, "saved timeline"):
            versions.deliver_versions(self.src, self.dir, ["240x240"], version=plan["version"],
                                      layouts={"240x240": {"video": {"0": {"fit": "crop"}}}})
        result = versions.deliver_versions(self.src, self.dir, ["180x320", "240x240"], version=plan["version"],
                                           fit="pad", sidecars="none")
        self.assertEqual(len(result["versions"]), 2, result)
        self.assertEqual(len(list(self.dir.iterdir())), 2)
        for row in result["versions"]:
            self.assertEqual(row["mix"], "pass", row)
            self.assertTrue(row["same_audio_packets"])
            edited = headless.prepare_edit(row["output"])
            self.assertEqual(edited["timeline"]["video"][0]["source"], str(self.src.resolve()))
            self.assertEqual(edited["revision"]["base"], str(self.src.resolve()))
            self.assertTrue(edited["revision"]["available"])
        retry = self.root / "new size"
        self.src.touch()
        with self.assertRaisesRegex(ValueError, "changed"):
            versions.deliver_versions(self.src, retry, ["180x320"], version=plan["version"])
        self.assertFalse(retry.exists())

    def test_raw_audio_copy_never_overrides_an_edit(self):
        original = {"source": str(self.src), "in": 0, "out": 2}
        request = {"video": [original], "loudness": False}
        self.assertIsNotNone(sound.original_aac(timeline.normalize(request)))
        clips = [{**original, "out":.9}, {**original, "in":.9}]
        joined = {**request, "video": clips}
        self.assertIsNotNone(sound.original_aac(timeline.normalize(joined)))
        for tweak in ({"in": .901}, {"in": 1.1}, {"gain": .5}, {"mute": True}):
            edited = {**joined, "video": [clips[0], {**clips[1], **tweak}]}
            self.assertIsNone(sound.original_aac(timeline.normalize(edited)))
        for change in ({"in": .1}, {"out": 1.8}, {"speed": 1.5}, {"reverse": True}, {"gain": 1}, {"mute": True}):
            with self.subTest(change=change):
                n = timeline.normalize({**request, "video": [{**original, **change}]})
                self.assertIsNone(sound.original_aac(n))
        for effect in ({"fade_in": .1}, {"fade_out": .1}, {"loudness": -14},
                       {"audio": [{"source": str(self.src), "role": "music"}]}):
            self.assertIsNone(sound.original_aac(timeline.normalize({**request, **effect})))

    def test_adopted_movie_carries_the_external_picture_instead_of_replaying_old_tracks(self):
        with self.out.open("ab") as f:
            f.write(EMPTY_BOX)
        review.adopt(self.out, "Updated the lettering outside the editor")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.create()
        result = versions.deliver_versions(self.out, self.dir, ["240x240"], sidecars="none")
        self.assertEqual(result["source_mode"], "movie")
        self.assertEqual(len(result["versions"]), 1, result)
        prepared = headless.prepare_edit(result["versions"][0]["output"])
        movie = str(self.out.resolve())
        self.assertEqual(prepared["timeline"]["video"], [{"source": movie, "in": 0, "out": 1.5}])  # its two parts of one shot stay one
        self.assertTrue(review.record(self.out)["outside"])

    def test_fresh_session_can_reframe_by_filename_and_still_guards_the_master(self):
        plan = versions.deliver_versions(self.out, self.dir, ["240x240"], dry_run=True)
        self.assertEqual(plan["version"], self.version)
        self.assertEqual(plan["source_mode"], "timeline")
        self.assertEqual(plan["fit"], "auto")
        self.assertEqual(self.create(dry_run=True)["fit"], "auto")
        with self.assertRaisesRegex(ValueError, "version"):
            versions.deliver_versions(self.out, self.dir, ["240x240"], layouts={"240x240":{"video":{}}})
        self.src.touch()
        with self.assertRaisesRegex(ValueError, "changed"):
            versions.deliver_versions(self.out, self.dir, ["240x240"])
        self.assertFalse(self.dir.exists())

    def test_preflight_checks_every_layout_and_the_master_before_any_writes(self):
        for sizes in [["9:16", "1080x1920"], ["640x360", "319x240"], ["unsupported"], [None], ["../folder"]]:
            with self.assertRaises(ValueError):
                self.create(sizes=sizes)
            self.assertFalse(self.dir.exists())
        self.src.touch()
        with self.assertRaisesRegex(ValueError, "changed"):
            self.create()
        self.assertFalse(self.dir.exists())

    def test_report_partial_results_when_a_later_encode_fails(self):
        render_edit = delivery.render_edit

        def broken(tl, *args, **kwargs):
            if tl["size"] == "240x240" and not kwargs.get("dry_run"):
                raise OSError("No space left")
            return render_edit(tl, *args, **kwargs)

        with mock.patch.object(delivery, "render_edit", side_effect=broken):
            result = self.create()
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["pending"], ["240x240"])
        self.assertTrue(Path(result["versions"][0]["output"]).is_file())
        self.assertIn("No space left", versions.summary(result))
        self.assertEqual(json.loads(Path(result["manifest"]).read_text())["status"], "partial")

    def test_interruption_keeps_only_completed_exports(self):
        original = delivery.render_edit

        def stop_after_first(tl, *args, **kwargs):
            if not kwargs.get("dry_run") and tl["size"] == "240x240":
                raise CancelledError
            return original(tl, *args, **kwargs)

        with mock.patch.object(delivery, "render_edit", side_effect=stop_after_first):
            with self.assertRaises(CancelledError):
                self.create(["240x240"])
            self.assertFalse(self.dir.exists())
            with self.assertRaises(CancelledError):
                self.create()
        receipt = json.loads((self.dir / "Delivery.json").read_text())
        self.assertEqual(receipt["status"], "cancelled")
        self.assertEqual(len(receipt["versions"]), 1)
        self.assertTrue((self.dir / receipt["versions"][0]["file"]).is_file())

    def test_first_encoder_failure_is_retriable_and_visible_in_the_app(self):
        from framx import app_jobs, runs
        original = delivery.render_edit

        def fail(tl, *args, **kwargs):
            if not kwargs.get("dry_run"):
                raise OSError("Drive is full")
            return original(tl, *args, **kwargs)

        jobs = app_jobs.VersionJobs()
        with mock.patch.object(delivery, "render_edit", side_effect=fail):
            err = self.create()
            self.assertEqual(err["status"], "error")
            self.assertFalse(self.dir.exists())
            started = jobs.start(self.out, {"version": self.version, "sizes": ["1:1"]})["job"]
            job = jobs.jobs.get(started["id"])
            until = time.monotonic() + 10
            while not job.done_event.is_set() and time.monotonic() < until:
                time.sleep(.01)
            self.assertTrue(job.done_event.is_set())
            failed = jobs.state(runs.uid(self.out))["job"]
        self.assertEqual(failed["status"], "failed")
        self.assertIn("Drive is full", failed["message"])
        self.assertEqual(failed["result"]["pending"], ["1080x1080"])
        self.assertFalse(jobs.active())

    def test_each_layout_applies_to_its_size_only_and_preserves_the_source_and_mix(self):
        request = {"video": [{"source": str(self.src), "in": 0, "out": 1, "mute": True}],
                   "overlays": [{"text": "Soon", "position": "center", "start": 0, "end": .8}],
                   "captions": False}
        talk = self.root / "Launch.mp4"
        first = headless.edit_video(talk, timeline=request)
        layout = {"video": {"0": {"fit": "pad", "region": [.3, 0, .7, 1], "background": "#FFF0AA"}},
                  "overlays": {"0": {"position": "top"}}}
        images = []
        args = dict(video=talk, directory=self.dir, sizes=["180x320", "240x240"], version=first["version"],
                    layouts={"180x320": layout})
        plan = versions.deliver_versions(**args, dry_run=True, preview_times=[.45], preview=images.append)
        self.assertEqual(plan["preview_times"], [.45])
        self.assertTrue(images[0].startswith(b"\xff\xd8"))
        self.assertFalse(self.dir.exists())
        rows = versions.deliver_versions(**args)["versions"]
        a, b = (review.record(r["output"])["request"] for r in rows)
        self.assertEqual(a["overlays"][0]["position"], "top")
        self.assertEqual(a["video"][0]["region"], [.3, 0, .7, 1])
        self.assertTrue(review.record(rows[0]["output"])["timeline"]["video"][0]["filters"].startswith("crop="))
        self.assertEqual(review.state(rows[0]["output"])["clips"][0]["region"], [.3, 0, .7, 1])
        self.assertEqual(a["video"][0]["background"], "#FFF0AA")
        self.assertEqual(b["overlays"], request["overlays"])
        self.assertEqual(b["video"], request["video"])
        self.assertEqual(review.record(talk)["request"], request)
        self.assertEqual([r["mix"] for r in rows], ["pass", "pass"])

    def test_a_shot_keeps_a_fit_of_its_own(self):
        """As in chat. In the shape that the edit has, no shot is framed anew."""
        phone = str(make_video(self.media_dir / "Phone.mp4", size="360x640", duration=2))
        first = headless.edit_video(self.root / "Mixed.mp4", timeline={"captions": False, "video": [
            {"source": str(self.src), "in": 0, "out": .5}, {"source": phone, "in": 0, "out": .5},
            {"source": phone, "in": .5, "out": 1, "fit": "pad", "background": "#204060"},
            {"source": phone, "in": 1, "out": 1.5, "fit": "crop", "focus": [.5, .3]}]})
        look = lambda movie: [(c["fit"], c["focus"], c["background"]) for c in review.record(movie)["timeline"]["video"]]
        square, same = versions.deliver_versions(first["output"], self.dir, ["240x240", "320x180"], sidecars="none")["versions"]
        self.assertEqual(look(square["output"])[2:], look(first["output"])[2:])
        self.assertEqual(look(same["output"]), look(first["output"]))
        moved = headless.edit_video(self.root / "Moved.mp4", video=first["output"], size="320x180", layout={"video": {"0": {"focus": [.3, .5]}}})
        self.assertEqual(look(moved["output"]), [("crop", [.3, .5], "#000000"), *look(first["output"])[1:]])
        image, _ = framing.preview(first["output"], "16:9", "auto", first["version"], None, .75)
        small = lambda data: np.asarray(Image.open(io.BytesIO(data)).convert("L").resize((64, 36)), float)
        self.assertLess(np.abs(small(image) - small(media.frames(first["output"], [.75])[0][1])).mean(), 6)

    def test_preserve_a_two_speaker_split_view_even_with_a_different_default_fit(self):
        source = {"source": str(self.src), "in": 0, "out": 2, "fit": "crop", "focus": [[.2, .5], [.8, .5]]}
        req = {"video": [source]}
        self.assertEqual(framing.adapt(req, "180x320", "pad")["video"][0], source)
        with self.assertRaisesRegex(ValueError, "split view"):
            framing.adapt(req, "180x320", "pad", {"video": {"0": {"focus": [.3, .3]}}})

    def test_refuse_layout_changes_outside_framing_before_any_writes(self):
        for layout in [{"video": {"0": {"in": .2}}}, {"video": {"0": {"filters": "null"}}},
                       {"video": {"0": {"fit": "blur", "focus": [.1, 1]}}}, {"audio": {}},
                       {"video": {"0": {"region": [.3, 0, .9, 1]}}}, {"video": {"0": {"background": "/tmp/p.png"}}},
                       {"video": {"0": {"focus": [.6, True]}}}, {"video": {"-1": {"fit": "pad"}}},
                       {"overlays": {"0": {"text": "Bad"}}}]:
            with self.subTest(layout=layout), self.assertRaises(ValueError):
                self.create(layouts={"240x240": layout})
            self.assertFalse(self.dir.exists())
        with self.assertRaisesRegex(ValueError, "requested size"):
            self.create(layouts={"9:16": {}})
        for times in [[], [0, .2, .4, .6, .8, 1, 1.2], [-1], [2], ["0"], [False]]:
            with self.subTest(times=times), self.assertRaises(ValueError):
                self.create(dry_run=True, preview_times=times, preview=lambda _: self.fail("Preview leaked"))
        self.assertFalse(self.dir.exists())

    def test_compare_custom_times_in_actual_exports_without_sidecars(self):
        times = [0, .2, .5, .94, 1.3]
        images = []
        for invalid in ([-.1], [1.5], [float("nan")], [True], list(range(7))):
            with self.assertRaises(ValueError):
                self.create(sidecars="none", preview_times=invalid, preview=images.append)
            self.assertFalse(self.dir.exists())
        self.assertFalse(images)
        result = self.create(sidecars="none", preview_times=times, preview=images.append)
        self.assertEqual(result["preview_times"], times)
        self.assertIn("Comparison times", versions.summary(result))
        self.assertEqual(len(images), 1)
        self.assertTrue(images[0].startswith(b"\xff\xd8"))
        self.assertEqual([p.suffix for p in self.dir.iterdir()], [".mp4", ".mp4"])

    def test_cli_framing_proof_does_not_write_a_movie_or_replace_a_sheet(self):
        sheet = self.root / "Draft.jpg"
        args = [sys.executable, "-m", "framx", "deliver-versions", str(self.out), str(self.dir),
                "--size", "180x320", "--version", self.version, "--json", "--dry-run",
                "--layouts", '{"180x320":{"video":{"1":{"focus":[0.6,0.5]}}}}', "--preview", str(sheet), "--at", "1.2"]
        first = subprocess.run(args, capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(first.stdout)["sheet"], str(sheet.resolve()))
        snapshot = sheet.read_bytes()
        self.assertTrue(snapshot.startswith(b"\xff\xd8"))
        second = subprocess.run(args, capture_output=True, text=True)
        self.assertEqual(second.returncode, 1)
        self.assertEqual(sheet.read_bytes(), snapshot)
        args[args.index(str(sheet))] = "auto"
        auto = subprocess.run(args, capture_output=True, text=True, check=True, env={**os.environ, "TMPDIR": str(self.root)})
        draft = Path(json.loads(auto.stdout)["sheet"])
        self.assertTrue(draft.is_relative_to(self.root.resolve()))
        self.assertEqual(draft.read_bytes(), snapshot)
        self.assertFalse(self.dir.exists())

    def test_private_comparison_of_final_movies_with_no_sidecars(self):
        args = [sys.executable, "-m", "framx", "deliver-versions", str(self.out), str(self.dir),
                "--size", "180x320", "--size", "240x240", "--json", "--sidecars", "none",
                "--sheet", "auto", "--at", "1.2", "--at", "0", "--at", "1.2"]
        r = subprocess.run(args, capture_output=True, text=True, check=True, env={**os.environ, "TMPDIR": str(self.root)})
        result = json.loads(r.stdout)
        path = Path(result["sheet"])
        self.assertTrue(path.read_bytes().startswith(b"\xff\xd8"))
        self.assertFalse(path.is_relative_to(self.dir.resolve()))
        self.assertEqual(result["preview_times"], [1.2, 0, 1.2])
        self.assertEqual([p["at"] for p in result["review_points"]], [1.2, 0, 1.2])
        self.assertEqual([p["reason"] for p in result["review_points"]], ["requested"] * 3)
        self.assertEqual(len(result["versions"]), 2)
        self.assertEqual(len(list(self.dir.iterdir())), 2)

    def test_each_new_aspect_checks_written_lines_on_its_own_encoded_picture(self):
        titled = self.root / "Captions.mp4"
        headless.edit_video(titled, video=self.out, check="media", sidecars="none",
                            subtitles=[{"text":"Quiet", "start":.1, "end":1.3}])
        self.assertEqual(len(headless.prepare_edit(titled)["timeline"]["video"]), 2)
        proof = {"scope":"subtitles", "frames":[20], "read":1, "notice":"Read one cue."}
        problem = {"scope":"subtitles", "read":0, "notice":"Read no cue.",
                   "findings":[{"title":"Check this subtitle", "detail":"Last word.", "kind":"caption_unread"}]}
        with mock.patch("framx.capcheck.verify_written", side_effect=[proof, problem]) as read, \
                mock.patch("framx.delivery._full_check", side_effect=AssertionError("The full check started by itself.")):
            result = versions.deliver_versions(titled, self.dir, ["360x640", "480x480"], sidecars="none")
        self.assertEqual(result["status"], "needs_review", result)
        self.assertEqual([str(c.args[0]) for c in read.call_args_list], [v["output"] for v in result["versions"]])
        self.assertEqual(result["versions"][0]["check"], proof)
        self.assertEqual(result["versions"][1]["check"], problem)
        for said in ("Read one cue.", "Read no cue.", "Check this subtitle  Last word."):
            self.assertIn(said, versions.summary(result))

    def test_cli_json_even_on_a_stale_master(self):
        args = [sys.executable, "-m", "framx", "deliver-versions", str(self.out), str(self.dir),
                "--size", "16:9", "--size", "4:5", "--dry-run", "--json", "--version"]
        r = subprocess.run(args+["old"], text=True, capture_output=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("changed", json.loads(r.stdout)["error"])
        r = subprocess.run(args+[self.version], text=True, capture_output=True, check=True)
        self.assertEqual([v["size"] for v in json.loads(r.stdout)["versions"]], [[1920, 1080], [1080, 1350]])
        self.assertFalse(self.dir.exists())

    def test_mcp_times_without_inline_images_return_a_private_path(self):
        from framx import server
        from mcp import Client

        async def main():
            async with Client(server.mcp) as client:
                sheets = []
                for dry_run in (True, False):
                    r = await client.call_tool("deliver_versions", {
                        "video": str(self.out), "directory": str(self.dir), "sizes": ["180x320", "240x240"],
                        "sidecars": "none", "preview_times": [.1, .4, 1.2], "pictures": False, "dry_run": dry_run})
                    self.assertFalse(r.is_error, r.content[0].text)
                    self.assertEqual([b.type for b in r.content], ["text"])
                    sheet = Path(r.structured_content["sheet"])
                    self.assertIn(str(sheet), r.content[0].text)
                    self.assertTrue(sheet.read_bytes().startswith(b"\xff\xd8"))
                    self.assertEqual(sheet.parent.stat().st_mode & 0o077, 0)
                    self.assertTrue(sheet.is_relative_to(self.root.resolve()))
                    self.assertFalse(sheet.is_relative_to(self.dir.resolve()))
                    self.assertNotIn(sheet, sheets)
                    sheets.append(sheet)
                    self.assertEqual(self.dir.exists(), not dry_run)
                self.assertEqual([p.suffix for p in self.dir.iterdir()], [".mp4", ".mp4"])
        with mock.patch("tempfile.tempdir", str(self.root)):
            asyncio.run(main())

    def test_mcp_offers_the_actual_sheet_and_exact_paths(self):
        from framx import server
        from mcp import Client

        async def main():
            async with Client(server.mcp) as client:
                r = await client.call_tool("deliver_versions", {"video": str(self.out), "directory": str(self.dir),
                    "version": self.version, "sizes": ["240x300"], "fit": "pad", "max_bytes": 1_000_000})
                self.assertFalse(r.is_error, r.content[0].text)
                self.assertEqual([b.type for b in r.content], ["text", "image"])
                self.assertEqual(r.structured_content["versions"][0]["mix"], "pass")
                self.assertIn("240x300.mp4", r.content[0].text)
                self.assertIn("(sample)", r.content[0].text)
                row = r.structured_content["versions"][0]
                self.assertLessEqual(row["bytes"], row["file_limit"]["max_bytes"])
                return r.structured_content["review_points"]
        points = asyncio.run(main())
        cli = subprocess.run([sys.executable, "-m", "framx", "deliver-versions", str(self.out),
                              str(self.root / "CLI"), "--size", "240x300", "--fit", "pad",
                              "--max-bytes", "1000000", "--version", self.version, "--json"],
                             check=True, text=True, capture_output=True)
        self.assertEqual(json.loads(cli.stdout)["review_points"], points)
