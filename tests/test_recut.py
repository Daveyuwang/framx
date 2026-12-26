"""Continue an actual delivery without a companion file or the original chat."""
import asyncio
import json
import shutil
from pathlib import Path

from mcp import Client

from framx import capcheck, checks, delivery, headless, recut, render, review, server, timeline_checks
from tests.helpers import IsolatedTestCase, make_video


class TestRecut(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.original = make_video(self.media_dir / "Rain.mp4")
        self.out = self.root / "Three.mp4"
        self.first = headless.edit_video(self.out, video=self.original, cuts=[[1,2],[0,1],[2,3]],
                                         add_text={"text":"Rain", "last":1, "position":"top-right"},
                                         subtitles=[{"start":.1, "end":.95, "text":"Watch"},
                                                    {"start":2.1, "end":2.8, "text":"Listen"}],
                                         sidecars="srt", check="media")
        self.saved = review.record(self.out)

    def test_check_uses_the_export_now_at_the_delivery_path_without_adopting_it(self):
        # An agent copies a later export over a draft, then checks it before anyone opens Studio.
        final = self.root / "Final.mp4"
        headless.edit_video(final, video=self.original, mute=True, captions=False, check="media", sidecars="none",
                            subtitles=[{"start": .2, "end": 2.8, "text": "A newer edition"}])
        report = capcheck.check_video(final, use_cloud=False)
        self.assertEqual(report["findings"], [])
        self.assertIn("OCR matched 1 of 1", " ".join(report["measurements"]))
        records = {render.record_path(p): render.record_path(p).read_bytes() for p in (self.out, final)}
        copy = Path(shutil.copyfile(final, self.root / "For review.mp4"))
        renamed = final.rename(self.root / "For delivery.mp4")
        shutil.copyfile(renamed, self.out)
        with self.assertRaisesRegex(ValueError, "Open the latest render"):
            capcheck.check_video(self.out, use_cloud=False, expected_version=self.saved["mtime"])
        for movie in (copy, renamed, self.out):
            with self.subTest(movie=movie.name):
                version = str(movie.stat().st_mtime_ns)
                text = capcheck.check_text(movie, use_cloud=False)
                self.assertEqual(text, checks.as_text(report))
                self.assertEqual(checks.latest(render.record_path(movie), version), {**report, "version": version})
                self.assertEqual(checks.rendered(movie)[:2], (str(movie.resolve()), version))
                self.assertEqual(headless.prepare_edit(movie)["last_check"]["findings"], [])
                self.assertFalse(render.rendered_here(movie))
        self.assertFalse(render.record_path(copy).exists())
        self.assertEqual({path: path.read_bytes() for path in records}, records)
        review.reopen(copy)
        self.assertEqual(checks.latest(render.record_path(copy), str(copy.stat().st_mtime_ns))["findings"], [])

    def test_a_problem_on_a_copy_stays_with_the_copy(self):
        import os

        source, copy = self.root / "Titles.mp4", self.root / "Draft.mp4"
        render.render_timeline({
            "size": "360x360", "purpose": "LinkedIn post", "video": [{"color": "#203040", "duration": 2}],
            "subtitles": [{"start": .3, "end": 1.7, "text": "Good afternoon"}],
            "overlays": [{"text": "London", "start": .3, "end": 1.7, "position": [.5, .8]}]}, source)
        shutil.copy2(source, copy)  # identical bytes and timestamp, different paths
        for output in (source, copy):
            self.assertIn("sits across the captions", capcheck.check_text(output, use_cloud=False))
        self.assertIn("asked the user", checks.ask(copy, 1, "The position is intentional."))
        self.assertFalse(checks.rendered(source)[3]["asked"])
        self.assertFalse(render.rendered_here(copy))
        review.reopen(copy)
        _, _, purpose, report = checks.rendered(copy)
        self.assertEqual(purpose, "LinkedIn post")
        self.assertEqual(len(report["asked"]), 1)

        # A filesystem can preserve a timestamp when replacing a copy with another export.
        other = self.root / "For review.mp4"
        shutil.copy2(source, other)
        capcheck.check_text(other, use_cloud=False)
        stamp = other.stat().st_mtime_ns
        shutil.copyfile(self.out, other)
        os.utime(other, ns=(stamp, stamp))
        self.assertNotIn("last_check", headless.prepare_edit(other))
        self.assertIsNone(checks.latest(render.record_path(other), str(stamp)))
        with self.assertRaisesRegex(ValueError, "has not been checked"):
            checks.ask(other, 1, "This should never reach the other edit.")

    def test_a_renamed_moved_or_copied_movie_continues_its_edit_without_rewriting_a_record(self):
        import shutil

        final = self.root / "Final" / "Three.mp4"
        final.parent.mkdir()
        headless.edit_video(final, video=self.out, replace_text=["Rain", "Sun"], sidecars="none", check="media")
        paths = [render.record_path(p) for p in (final, self.out)]
        records = [p.read_bytes() for p in paths]
        copied, dated, linked = (self.root / name for name in ("Copy.mp4", "From another disk.mp4", "Link.mp4"))
        shutil.copy2(final, copied)
        shutil.copyfile(final, dated)
        linked.hardlink_to(final)
        for movie in (copied, dated, linked):
            with self.subTest(movie=movie.name):
                info = headless.prepare_edit(movie)
                self.assertTrue(info["renamed"])
                self.assertEqual(info["timeline"]["overlays"][0]["text"], "Sun")
                self.assertFalse(render.rendered_here(movie))
                self.assertFalse(render.record_path(movie).exists())
        linked.unlink()
        final.replace(self.out)  # the newer export takes the earlier one's name
        info = headless.prepare_edit(self.out)
        self.assertTrue(info["renamed"])
        self.assertEqual(info["timeline"]["overlays"][0]["text"], "Sun")
        target = self.root / "New.mp4"
        change = headless.edit_video(target, video=self.out, replace_text=["Sun", "Thunder"], sidecars="none", check="media")
        self.assertTrue(change["renamed"])
        self.assertIn(f"exact copy of {final.resolve()}", " ".join(change["notes"]))
        self.assertEqual(change["resumed"]["version"], info["version"])
        saved = review.record(target)["request"]
        self.assertEqual(saved["overlays"][0]["text"], "Thunder")
        self.assertEqual(saved["video"][0]["source"], str(self.original.resolve()))
        self.assertEqual([p.read_bytes() for p in paths], records)
        self.assertFalse(render.rendered_here(self.out))

    def test_a_copy_of_an_earlier_version_opens_that_version(self):
        backup = self.root / "Backup.mp4"
        shutil.copyfile(self.out, backup)
        with self.assertRaises(ValueError):  # not a file framx may render over
            headless.edit_video(backup, video=self.out, replace_text=["Rain", "Snow"])
        render.render_timeline({**self.saved["request"], "overlays": []}, self.out, by="user", use_defaults=False)
        self.assertEqual(len(review.record(self.out)["history"]), 1)
        self.assertEqual(headless.prepare_edit(self.out)["timeline"]["overlays"], [])
        self.assertEqual(headless.prepare_edit(backup)["timeline"]["overlays"][0]["text"], "Rain")
        shutil.rmtree(self.cache_dir / "movies")  # a library from before framx filed movies this way
        copied = self.root / "Copy.mp4"
        shutil.copyfile(self.out, copied)
        self.assertEqual(headless.prepare_edit(copied)["timeline"]["overlays"], [])

    def test_the_app_opens_and_saves_a_copy_beside_the_original(self):
        import shutil
        from framx import app

        copied = self.root / "Copy.mp4"
        shutil.copyfile(self.out, copied)
        kept = self.out.read_bytes(), render.record_path(self.out).read_bytes()
        opened = review.reopen(copied)
        self.assertEqual((opened["output"], opened["mtime"]), (str(copied.resolve()), copied.stat().st_mtime_ns))
        self.assertEqual({c["output"] for c in app.clips()}, {str(self.out.resolve()), str(copied.resolve())})
        st = review.state(copied)
        review._save(str(copied), {"version": str(st["version"]), "clips": [{"i": 1}, {"i": 0}, {"i": 2}],
                                   "settings": {**st["settings"], "size": "640x360"}})
        self.assertEqual([c["in"] for c in review.record(copied)["timeline"]["video"]], [0, 1, 2])
        self.assertEqual((self.out.read_bytes(), render.record_path(self.out).read_bytes()), kept)

    def test_an_agent_changes_a_title_in_a_copy_from_another_disk(self):
        import shutil

        copied, target = self.root / "USB" / "Three.mp4", self.root / "Four.mp4"
        copied.parent.mkdir()
        shutil.copyfile(self.out, copied)

        async def run():
            async with Client(server.mcp) as client:
                info = (await client.call_tool("prepare_edit", {"video": str(copied.resolve()), "pictures": False})).structured_content
                self.assertEqual((info["mode"], info["renamed"]), ("timeline", True))
                r = await client.call_tool("edit_video", {"video": str(copied.resolve()), "replace_text": ["Rain", "Snow"],
                    "output": str(target.resolve()), "sidecars": "none", "check": "media", "pictures": False})
                self.assertFalse(r.is_error, r.content[0])
                self.assertEqual([t["text"] for t in r.structured_content["titles"]], ["Snow"])
                self.assertIn(str(self.out.resolve()), r.content[0].text)
        asyncio.run(run())
        self.assertEqual(review.record(target)["request"]["video"], self.saved["request"]["video"])

    def test_the_library_follows_a_rename_with_its_versions(self):
        from framx import app

        render.render_timeline({**self.saved["request"], "overlays": []}, self.out, by="user", use_defaults=False)
        renamed = self.out.rename(self.root / "For Anna.mp4")
        (self.root / "Same length.mp4").write_bytes(bytes(renamed.stat().st_size))
        self.assertEqual(app.clips(), [])
        for _ in range(2):  # opening the library again changes nothing
            review.follow_renames()
            row, = app.clips()
            self.assertEqual(row["name"], "For Anna.mp4")
            self.assertEqual(len(review.record(renamed)["history"]), 1)

    def test_a_backup_put_back_keeps_the_versions_saved_since(self):
        backup = Path(shutil.copy2(self.out, self.root / "Backup.mp4"))
        render.render_timeline({**self.saved["request"], "overlays": []}, self.out, by="user", use_defaults=False)
        back = review.reopen(backup.replace(self.out))
        self.assertEqual(back["request"], self.saved["request"])
        self.assertEqual([(save["id"], save["by"]) for save in back["history"]], [("v1", "agent"), ("v2", "user")])

    def test_a_movie_that_another_replaced_has_its_versions_again_when_it_is_put_back(self):
        other, saves = self.root / "Other.mp4", lambda movie: [save["by"] for save in review.reopen(movie)["history"]]
        render.render_timeline({"size": "320x180", "video": [{"color": "#204060", "duration": 1}], "captions": False}, other)
        render.render_timeline({**self.saved["request"], "overlays": []}, self.out, by="user", use_defaults=False)
        backup = Path(shutil.copy2(self.out, self.root / "Backup.mp4"))
        other.replace(self.out)
        self.assertEqual(saves(self.out), [])
        self.assertEqual(saves(backup.replace(self.root / "Back.mp4")), ["agent"])

    def test_a_renamed_mov_continues_its_edit_and_becomes_an_mp4(self):
        movie = self.root / "Two.mov"
        headless.edit_video(movie, video=self.out, trim=[0, .5], sidecars="none", check="media")
        movie = movie.rename(self.root / "For Anna.mov")
        self.assertTrue(headless.prepare_edit(movie)["renamed"])
        self.assertEqual([len(review.reopen(movie)["timeline"][track]) for track in ("video", "overlays")], [3, 1])
        for name, change in (("Web.mp4", {}), ("Sun.mp4", {"replace_text": ["Rain", "Sun"]})):
            made = self.root / name
            headless.edit_video(made, video=movie, sidecars="none", check="media", **change)
            self.assertEqual([Path(c["source"]).name for c in review.record(made)["request"]["video"]], ["Rain.mp4"] * 3)
            self.assertNotEqual(made.read_bytes()[4:12], b"ftypqt  ", "a QuickTime file with the name of an MP4")

    def test_a_mov_from_an_earlier_framx_keeps_its_edit(self):
        """framx 0.9 noted no hash for it. It can leave its place before or after the first look."""
        for early in (True, False):
            movie = self.root / f"Old {early}.mov"
            headless.edit_video(movie, video=self.out, trim=[0, .5], sidecars="none", check="media")
            render.render_timeline({**review.record(movie)["request"], "fade_out": .2}, movie, by="user", use_defaults=False)
            saved = render.record_path(movie)
            saved.write_text(json.dumps({**json.loads(saved.read_text()), "movie_hash": None}))
            shutil.rmtree(render._movies())
            if not early:
                render._movies()
            moved = movie.rename(self.root / f"For Anna {early}.mov")
            with self.subTest(early=early):
                self.assertTrue(headless.prepare_edit(moved)["renamed"])
                opened = review.reopen(moved)
                self.assertEqual((opened["request"]["fade_out"], len(opened["history"])), (.2, 1))

    def test_changed_sources_or_bytes_never_continue_a_saved_edit(self):
        import os

        dest = self.root / "Renamed.mp4"
        self.out.rename(dest)
        self.assertTrue(headless.prepare_edit(dest)["renamed"])
        source_time = self.original.stat().st_mtime_ns
        self.original.touch()
        with self.assertRaisesRegex(ValueError, "changed or moved"):
            headless.edit_video(self.root / "New.mp4", video=dest, replace_text=["Rain", "Snow"], dry_run=True)
        os.utime(self.original, ns=(source_time, source_time))
        stamp = dest.stat().st_mtime_ns
        with dest.open("r+b") as f:
            f.seek(-1, 2)
            value = f.read(1)[0]
            f.seek(-1, 2)
            f.write(bytes([value ^ 1]))
        os.utime(dest, ns=(stamp, stamp))
        self.assertIsNone(render.moved_record(dest))
        with self.assertRaises((ValueError, LookupError)):
            headless.prepare_edit(dest, mode="timeline")
        self.assertNotEqual(headless.prepare_edit(dest, mode="shots", limit=1)["mode"], "timeline")
        self.assertFalse(render.record_path(dest).exists())

    def test_an_independent_soundtrack_follows_one_trim_without_becoming_camera_audio(self):
        from unittest.mock import patch

        tune = make_video(self.media_dir / "Tune.mp4", tone_hz=761)
        spec = {"size":"640x360", "fps":30, "loudness":False, "audio":[{"source":str(tune), "role":"music"}],
                "video":[{"source":str(self.original), "in":.1, "out":1.6, "mute":True},
                         {"source":str(self.original), "in":.5, "out":2, "mute":True}]}
        base = self.root / "Both.mp4"
        first = headless.edit_video(base, timeline=spec, sidecars="none", check="media")
        self.assertTrue(first["editable"]["can_recut"] and first["editable"]["can_order"])
        self.assertIn("--trim", headless.summary(first))
        self.assertIn("--order", headless.summary(first))
        record = review.record(base)
        ordered = self.root / "Over music.mp4"
        change = headless.edit_video(ordered, video=base, order=[1, 0], check="media")
        self.assertTrue(change["same_audio_packets"])
        self.assertEqual(change["cuts"], [[.5, 2], [.1, 1.6]])
        self.assertEqual(review.record(ordered)["request"]["audio"], spec["audio"])
        record["timeline"]["audio"][0]["role"] = "voice"
        with self.assertRaises(recut.ComplexEdit):
            recut.apply(record, order=[1,0])
        record["timeline"]["audio"][0]["role"] = "music"
        for options in [{"order":[1,0], "speed":2}, {"speed":2}]:
            with self.subTest(options=options), self.assertRaises(recut.ComplexEdit):
                recut.apply(record, **options)
        result = self.root / "Trim.mp4"
        finding = {"kind":"music_off_bar", "title":"Music stops between bars", "detail":"Check the song end."}
        with patch.object(timeline_checks, "off_the_bar", return_value=[finding]):
            shortened = headless.edit_video(result, video=base, trim=[.3,.4],
                add_text={"text":"Last", "shot":"last", "position":"top-right"}, sidecars="none")
        saved = review.record(result)
        self.assertIn("resumed", shortened)
        self.assertEqual(shortened["cuts"], [[.4,1.6],[.5,1.6]])
        self.assertEqual(saved["request"]["audio"][0]["in"], .3)
        self.assertEqual(shortened["check"]["scope"], "source")
        self.assertEqual(shortened["check"]["source_in"], .3)
        self.assertEqual(shortened["status"], "needs_review")
        self.assertEqual(shortened["check"]["findings"], [finding])
        self.assertIn(finding["detail"], headless.summary(shortened))
        layer, = saved["timeline"]["overlays"]
        self.assertAlmostEqual(layer["start"], 1.2)
        self.assertAlmostEqual(layer["end"], 2.3)
        expected = self.root / "Only music.mp4"
        headless.edit_video(expected, timeline={**spec, "audio":[{"source":str(tune), "in":.3, "role":"effect"}],
                             "video":[{"color":"#000000","duration":2.3}]}, check="media", sidecars="none")
        self.assertEqual(delivery._audio_hash(result, None), delivery._audio_hash(expected, None))

    def test_verify_faded_soundtrack_without_transcription_or_loosening_recut(self):
        from unittest.mock import patch
        from framx import capcheck, sound_checks, timeline

        spec = {"video": [{"source": str(self.original), "in": start, "out": start + 1, "mute": True}
                          for start in (1, 0)],
                "audio": [{"source": str(self.original), "in": .5, "fade_in": .4, "fade_out": .35}],
                "loudness": False}
        output = self.root / "Music.mp4"
        with patch.object(capcheck, "check_video", side_effect=AssertionError("Unexpected transcription")):
            result = headless.edit_video(output, timeline=spec, sidecars="none")
        self.assertEqual(result["check"]["scope"], "source")
        self.assertGreater(result["check"]["min_correlation"], .98)
        n = review.record(output)["timeline"]
        self.assertIsNone(timeline.continuous_track(n))
        track, = n["audio"]
        for change in ({"fade_in": 0}, {"fade_out": 0}, {"in": .25}, {"loop": True}, {"filters": "volume=0.5"}):
            with self.subTest(change=change):
                self.assertIsNone(sound_checks.source_match(output, {**n, "audio": [{**track, **change}]}))

    def test_check_every_source_sound_and_fail_closed_on_bad_order_dropouts_and_shifts(self):
        import subprocess
        from framx import media, sound_checks

        other = make_video(self.media_dir / "Other.mp4", tone_hz=593)
        source = {"source":str(self.original), "in":0, "out":1.4}
        second = {"source":str(other), "in":1.4, "out":2.9}
        spec = {"video":[source, second], "loudness":False}
        target = self.root / "Two.mp4"
        result = headless.edit_video(target, timeline=spec, check="media", sidecars="none")
        self.assertEqual([a["slots"] for a in result["clip_audio"]], [[0],[1]])
        self.assertGreater(min(a["min_correlation"] for a in result["clip_audio"]), .96)
        n = review.record(target)["timeline"]
        bad = self.root / "Reverse.mp4"
        headless.edit_video(bad, timeline={**spec, "video":[second,source]}, sidecars="none", check="media")
        self.assertIsNone(sound_checks.clip_evidence(bad, n))
        for i, chain in enumerate(("adelay=120:all=1", "pan=stereo|c0=c0|c1=0*c1", "volume=0",
                                   "volume=0:enable='between(t,1.7,2.1)'")):
            wav = self.root / f"Fault {i}.wav"
            subprocess.run([media.ffmpeg(), "-v", "error", "-i", str(target), "-vn", "-af", chain, str(wav)], check=True)
            with self.subTest(chain=chain):
                self.assertIsNone(sound_checks.clip_evidence(wav, n))

    def test_move_the_closing_shot_with_title_subtitle_and_its_sound(self):
        before = self.out.read_bytes()
        target = self.root / "Front.mp4"

        async def run():
            async with Client(server.mcp) as client:
                result = await client.call_tool("edit_video", {"video":str(self.out.resolve()), "order":[2,0,1],
                    "output":str(target.resolve()), "sidecars":"none", "check":"media"})
                self.assertFalse(result.is_error, result.content[0])
                self.assertEqual(result.structured_content["resumed"]["version"], self.first["version"])
                self.assertEqual(result.structured_content["cuts"], [[2,3],[1,2],[0,1]])
        asyncio.run(run())
        saved = headless.prepare_edit(target)["timeline"]
        self.assertEqual([c["source"] for c in saved["video"]], [str(self.original.resolve())]*3)
        title, = saved["overlays"]
        self.assertEqual((title["start"], title["end"]), (0., 1.))
        self.assertEqual(saved["subtitles"], [{"start":.1, "end":.8, "text":"Listen"},
                                             {"start":1.1, "end":1.95, "text":"Watch"}])
        self.assertFalse(target.with_suffix(".srt").exists())
        expected = self.root / "New.mp4"
        headless.edit_video(expected, video=self.original, cuts=[[2,3],[1,2],[0,1]], check="media")
        self.assertTrue(delivery._audio_hash(expected, None))
        self.assertEqual(delivery._audio_hash(expected, None), delivery._audio_hash(target, None))
        self.assertEqual(before, self.out.read_bytes())

    def test_no_new_captions_still_reopens_text_and_original_files(self):
        shortened = self.root / "Shortened.mp4"
        r = headless.edit_video(shortened, video=self.out, captions=False, cuts=[[.5, 2.8]],
                                check="media", sidecars="none")
        self.assertEqual(r["resumed"]["version"], self.first["version"])
        reopened = headless.prepare_edit(shortened)
        saved = reopened["timeline"]
        self.assertEqual(reopened["editable"]["video_slots"], 3)
        self.assertTrue(reopened["editable"]["can_recut"])
        self.assertIn("--order", headless.summary(reopened))
        hint = headless.summary(reopened, mcp=True)
        self.assertIn("order (list all slots 0–2", hint)
        self.assertIn("Omit timeline", hint)
        self.assertNotIn("--order", hint)
        self.assertEqual([Path(c["source"]) for c in saved["video"]], [self.original.resolve()]*3)
        self.assertEqual([s["text"] for s in saved["subtitles"]], ["Watch", "Listen"])
        self.assertEqual(saved["overlays"][0]["text"], "Rain")
        follow = headless.edit_video(self.root / "Flip.mp4", video=shortened, captions=False, order=[2,0,1],
                                      check="media", sidecars="none", dry_run=True)
        self.assertIn("resumed", follow)

    def test_multiple_followups_to_a_plain_clip_return_to_the_original(self):
        first, shorter, fast = (self.root / name for name in ("One.mp4", "Short.mp4", "Fast.mp4"))
        options = dict(captions=False, sidecars="none", check="media")
        headless.edit_video(first, video=self.original, cuts=[[.5, 2.8]], **options)
        edit = headless.edit_video(shorter, video=first, cuts=[[.25, 2]], **options)
        self.assertEqual(edit["cuts"], [[.75, 2.5]])
        headless.edit_video(fast, video=shorter, speed=2, **options)
        result = headless.prepare_edit(fast)
        self.assertTrue(result["revision"]["available"])
        clip, = result["timeline"]["video"]
        self.assertEqual(clip["source"], str(self.original.resolve()))
        self.assertEqual((clip["in"], clip["out"], clip["speed"]), (.75, 2.5, 2.0))

    def test_trim_in_chat_uses_delivery_length_and_keeps_the_right_words(self):
        target = self.root / "Short.mp4"

        async def run():
            async with Client(server.mcp) as client:
                r = await client.call_tool("edit_video", {"video":str(self.out.resolve()), "trim":[.5, .25],
                    "output":str(target.resolve()), "sidecars":"none", "check":"media", "pictures":False})
                self.assertFalse(r.is_error, r.content[0])
                data = r.structured_content
                self.assertEqual(data["trim"], [.5, .25])
                self.assertEqual(data["input_media"]["width"], 640)
                self.assertTrue(data["input_media"]["audio"])
                self.assertIn("Input 3 s", r.content[0].text)
                self.assertEqual(data["cuts"], [[1.5,2],[0,1],[2,2.75]])

        asyncio.run(run())
        result = headless.prepare_edit(target)
        self.assertEqual(result["timeline"]["subtitles"][-1], {"start":1.6, "end":2.25, "text":"Listen"})
        label, = result["timeline"]["overlays"]
        self.assertEqual((label["start"], label["end"]), (1.5, 2.25))

    def test_a_faster_single_shot_can_keep_the_frames_and_pitch(self):
        import subprocess
        import numpy as np
        from framx import media

        original = make_video(self.media_dir / "Fractional.mp4", duration=2.002, fps="30000/1001")
        first, second = self.root / "Clip.mp4", self.root / "Faster.mp4"
        edit = headless.edit_video(first, video=original, cuts=[[0, 2.002]], check="media")
        result = headless.edit_video(second, video=first, speed=2, check="media")
        self.assertEqual(edit["frames"], 60)
        self.assertEqual(result["fps"], "60000/1001")
        self.assertEqual(result["frames"], 60)
        self.assertAlmostEqual(result["duration"], 1.001, places=3)
        self.assertEqual(result["audio_tempo_filter"], "atempo")

        # Detect duplicated frames, not just a nominal change of container rate.
        def positions(movie):
            data = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(movie), "-map", "0:v",
                                            "-vf", "crop=640:8:0:152,format=gray", "-fps_mode", "passthrough",
                                            "-f", "rawvideo", "-"])
            return np.argmax(np.frombuffer(data, np.uint8).reshape(-1, 8, 640).mean(1)>140, axis=1)
        np.testing.assert_array_equal(positions(second), positions(original))
        self.assertEqual(len(np.unique(positions(second))), 60)
        out = self.root / "New.mp4"
        for opts, expected in (({"fps":"source"}, "30000/1001"), ({"fps":24}, "24"),
                               ({"max_bytes":1_000_000}, "30000/1001"), ({"speed":4}, "60")):
            plan = headless.edit_video(out, video=first, dry_run=True, **{"speed":2, **opts})
            self.assertEqual(plan["fps"], expected)
        for value in (0, 121, "24/0", "unknown", True):
            with self.assertRaisesRegex(ValueError, "fps"):
                headless.edit_video(out, video=original, fps=value, dry_run=True)
        clip = {"video":[{"source":str(original)}]}
        self.assertEqual(headless.edit_video(out, timeline=clip, fps=24, dry_run=True)["fps"], "24")
        with self.assertRaisesRegex(ValueError, "Give one"):
            headless.edit_video(out, timeline={**clip, "fps":24}, fps=30, dry_run=True)

    def test_explicit_mcp_rate_reopens_the_edit_and_keeps_text_and_sound(self):
        async def run():
            async with Client(server.mcp) as client:
                reply = await client.call_tool("edit_video", {"video":str(self.out), "fps":"50/1", "pictures":False,
                    "output":str(self.root/"New clock.mp4"), "sidecars":"none", "check":"media"})
                self.assertFalse(reply.is_error, reply.content[0].text)
                return reply.structured_content
        result = asyncio.run(run())
        self.assertEqual(result["frames"], 150)
        self.assertEqual(result["fps"], "50")
        self.assertTrue(result["same_audio_packets"])
        rec = headless.prepare_edit(result["output"])["timeline"]
        self.assertEqual(len(rec["video"]), 3)
        self.assertEqual(rec["overlays"][0]["text"], "Rain")

    def test_trim_head_or_tail_before_retiming_and_reject_destructive_ranges(self):
        out = self.root / "Trim.mp4"
        for raw in (self.original, self.out):
            for trim in ([1], [None, 1], [-1,0], [0,3], [True,0], [0,float("nan")], [1,1,1]):
                with self.subTest(trim=trim), self.assertRaisesRegex(ValueError, "trim"):
                    headless.edit_video(out, video=raw, trim=trim, dry_run=True)
            with self.assertRaisesRegex(ValueError, "trim"):
                headless.edit_video(out, video=raw, trim=[1,0], cuts=[[1,2]])
            plan = headless.edit_video(out, video=raw, trim=[0,1], speed=2, dry_run=True)
            self.assertEqual(plan["duration"], 1)
        self.assertFalse(out.exists())
        plan = headless.edit_video(out, base=self.out, version=self.first["version"], trim=[1,0], dry_run=True)
        self.assertEqual(plan["cuts"], [[0,1],[2,3]])

    def test_output_clock_trim_then_double_speed_repositions_text(self):
        shorter = self.root / "Trim.mp4"
        second = headless.edit_video(shorter, base=self.out, version=self.first["version"],
                                     cuts=[[.5,2.9]], check="media", sidecars="srt")
        self.assertEqual(second["cuts"], [[1.5,2],[0,1],[2,2.9]])
        new = headless.edit_video(self.root / "Double.mp4", video=shorter, speed=2, check="media")
        self.assertEqual(new["frames"], 36)
        self.assertEqual(new["speed"], 2)
        self.assertEqual(new["audio_tempo_filter"], "atempo")
        self.assertIn("atempo to preserve pitch", headless.summary(new))
        saved = headless.prepare_edit(new["output"])["timeline"]
        self.assertTrue(all(c["speed"] == 2 and c["source"] == str(self.original.resolve()) for c in saved["video"]))
        self.assertEqual([(r["start"], r["end"]) for r in saved["overlays"]], [(.75,1.2)])
        self.assertEqual(saved["subtitles"][0], {"start":0., "end":.225, "text":"Watch"})
        self.assertEqual(saved["subtitles"][1], {"start":.8, "end":1.15, "text":"Listen"})
        self.assertEqual(delivery.version(shorter), second["version"])

    def test_removal_keeps_the_remainder_and_drops_only_excluded_letters(self):
        result = headless.edit_video(self.root / "Drop.mp4", base=self.out, version=self.first["version"],
                                     remove=[[2,3]], check="media", sidecars="srt")
        self.assertEqual(result["removed"], [{"source":[2,3], "at":2}])
        self.assertFalse(result.get("titles"))
        self.assertEqual(result["captions"], 1)
        self.assertNotIn("Listen", (self.root / "Drop.srt").read_text())

    def test_a_muted_insert_retains_its_source_clock_and_the_main_voice(self):
        cutaway = make_video(self.media_dir / "Cutaway.mp4", tone_hz=900)
        insert = {"source": str(cutaway), "in": .2, "mute": True, "start": .5, "end": 2.5,
                  "box": [0, 0, 1, 1]}
        base = self.root / "Combined.mp4"
        spec = {"video": [{"source": str(self.original), "in": 0, "out": 3}], "fps": 30,
                "overlays": [insert, {"text": "Trail", "start": .5, "end": 2.5}]}
        first = headless.edit_video(base, timeline=spec, sidecars="none")
        self.assertEqual(first["inserts"][0]["frames"], [15, 75])
        self.assertEqual(first["check"]["scope"], "source")
        self.assertEqual(first["check"]["file"], self.original.name)
        self.assertGreater(first["check"]["min_correlation"], .98)
        from framx import sound_checks
        # The insert audio would be wrong even with identical length and rate.
        self.assertIsNone(sound_checks.source_match(cutaway, review.record(base)["timeline"]))
        self.assertTrue({14, 15, 74, 75}.issubset({int(t*30) for t in first["frame_times"]}))
        self.assertIn("Cutaway.mp4 from 0.2 s, muted", headless.summary(first))
        out = self.root / "Short.mp4"
        shortened = headless.edit_video(out, video=base, trim=[1,.25], check="media", sidecars="none")
        self.assertEqual(shortened["resumed"]["base"], str(base.resolve()))
        project = review.record(out)
        self.assertEqual(project["request"]["video"][0]["in"], 1)
        image, title = project["request"]["overlays"]
        self.assertEqual(image, {**insert, "start": 0, "end": 1.5, "in": .7})
        self.assertEqual([title["start"], title["end"]], [0, 1.5])
        faster = recut.apply(project, cuts=[[.5,1.5]], speed=2)[0]["overlays"][0]
        self.assertEqual((faster["in"], faster["speed"], faster["end"]), (1.2, 2, .5))
        with self.assertRaises(recut.ComplexEdit):
            recut.apply(project, speed=6)
        linked = {**project["timeline"], "overlays": [{**project["timeline"]["overlays"][0], "link": {}}, project["timeline"]["overlays"][1]]}
        self.assertTrue(recut.can_recut(project["timeline"], project["request"]))
        linked["overlays"][0]["link"] = {"stage": "preview"}
        self.assertFalse(recut.can_recut(linked, project["request"]))

    def test_unsupported_or_ambiguous_revisions_never_silently_drop_tracks(self):
        target = self.root / "Rejected.mp4"
        for extra in ({"cuts":[]}, {"order":[0,2]}, {"order":[2,2,1]}, {"order":[True,0,2]},
                      {"cuts":[[0,1]], "order":[1,2,0]}, {"cuts":[[0,1]],"remove":[[1,2]]},
                      {"remove":[[0,3]]}, {"order":[1,2,0], "replace":{"/video/0/in":.5}}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                headless.edit_video(target, base=self.out, version=self.first["version"], **extra)
        self.assertFalse(target.exists())
        for field, value in (("audio", ["independent"]), ("filters", "fade=t=out:st=2:d=1"), ("caption_file", "/a.srt"), ("audition", {"a": 1})):
            self.saved["request"][field] = value
            with self.assertRaises(recut.ComplexEdit):
                recut.apply(self.saved, cuts=[[0,2]])
            del self.saved["request"][field]
        self.assertEqual(recut.apply(self.saved, order=[0,1,2])[0]["video"], self.saved["request"]["video"])
