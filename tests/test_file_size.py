"""Prove the byte limit on real files, before publication and after a cancelled retry."""
from concurrent.futures import CancelledError
import json
from pathlib import Path
import threading
from unittest import mock

from framx import file_size, headless, local_cut, media, render, versions
from tests.helpers import IsolatedTestCase


class TestFileSize(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.out = self.root / "Share.mp4"
        self.src = local_cut.MOVIE.resolve()
        self.args = {"video": self.src, "cuts": [[0, 3], [6, 8]], "check": "media"}

    def test_an_unchanged_movie_inside_the_cap_needs_no_picture_or_sound_encoding(self):
        first = self.root / "First.mp4"
        saved = headless.edit_video(first, **self.args)
        cap = first.stat().st_size
        with mock.patch.object(render, "_encode", side_effect=AssertionError):
            copy = headless.edit_video(self.out, video=first, max_bytes=cap, check="media")
        self.assertEqual(copy["reused"], "movie")
        self.assertIn("without re-encoding", headless.summary(copy))
        self.assertEqual(first.read_bytes(), self.out.read_bytes())
        self.assertFalse(first.samefile(self.out))
        self.assertEqual(copy["file_limit"]["original_bytes"], cap)
        self.assertEqual(headless.prepare_edit(self.out)["timeline"], headless.prepare_edit(first)["timeline"])
        self.assertEqual(copy["frames"], saved["frames"])
        changed = headless.edit_video(self.root / "Label.mp4", video=first, max_bytes=cap*2,
                                      add_text={"text":"Opening", "end":1}, check="media")
        self.assertEqual(changed["reused"], "mix")
        self.assertNotEqual(first.read_bytes(), Path(changed["output"]).read_bytes())

    def test_hevc_compacts_against_the_previous_export(self):
        previous = self.root / "Large.mp4"
        first = headless.edit_video(previous, video=self.src, cuts=[[0, 3]], size="640x360", codec="hevc",
                                    check="media", mute=True)
        cap = int(previous.stat().st_size * .65)
        compact = headless.edit_video(self.out, video=previous, max_bytes=cap, check="media")
        self.assertLessEqual(self.out.stat().st_size, cap)
        self.assertEqual(compact["frames"], first["frames"])
        self.assertTrue(compact["media"]["format"].startswith("hevc"))
        self.assertTrue(compact["file_limit"]["measured_previous"])
        self.assertGreater(compact["file_limit"]["video_kbps"], 0)

    def test_source_means_supplied_canvas_even_when_the_first_clip_is_different(self):
        first = self.root / "Dusk.mp4"
        clips = [{"source": str(self.src), "in": a, "out": b} for a, b in self.args["cuts"]]
        project = {"size": "480x270", "fps": 30, "video": clips,
                   "overlays": [{"text": "Night", "start": 3, "end": 5, "position": "top-right"}]}
        self.assertNotEqual(media.probe(self.src)["width"], 480)
        saved = headless.edit_video(first, timeline=project, check="media", sidecars="none")
        initial = first.read_bytes()
        result = headless.edit_video(self.out, video=first, size="source", max_bytes=1_999_999,
                                     sidecars="none", check="media")
        self.assertEqual(result["size"], [480, 270])
        self.assertEqual(result["fps"], saved["fps"])
        self.assertLess(self.out.stat().st_size, 2_000_000)
        self.assertEqual(initial, first.read_bytes())
        self.assertEqual(initial, self.out.read_bytes())
        native = headless.prepare_edit(self.out)
        self.assertEqual(native["timeline"], headless.prepare_edit(first)["timeline"])
        self.assertTrue(native["revision"]["available"])
        plan = headless.edit_video(self.root / "Reordered.mp4", base=self.out, version=native["version"],
                                   order=[1, 0], size="source", dry_run=True)
        self.assertEqual(plan["size"], [480, 270])

    def test_tight_cap_reencodes_the_original_graph_and_retains_every_frame_and_the_same_audio(self):
        first = self.root / "Unrestricted.mp4"
        before = headless.edit_video(first, **self.args)
        cap = int(first.stat().st_size * .65)
        result = headless.edit_video(self.out, max_bytes=cap, **self.args)
        self.assertEqual(result["status"], "decoded")
        self.assertEqual(result["media"]["bytes"], self.out.stat().st_size)
        self.assertLessEqual(self.out.stat().st_size, cap)
        self.assertGreater(result["file_limit"]["original_bytes"], cap)
        self.assertGreater(result["file_limit"]["video_kbps"], 0)
        for key in ("size", "duration", "frames", "fps", "cuts"):
            self.assertEqual(result[key], before[key], key)

        def packets(file):
            return media.capture([media.ffmpeg(), "-v", "error", "-i", str(file), "-map", "0:a:0",
                                  "-c", "copy", "-f", "data", "-"], check=True).stdout

        self.assertTrue(packets(first))
        self.assertEqual(packets(first), packets(self.out))
        reopened = headless.prepare_edit(self.out)
        self.assertEqual(reopened["media"]["bytes"], result["media"]["bytes"])
        self.assertEqual(reopened["timeline"], headless.prepare_edit(first)["timeline"])
        self.assertIn(f"{cap:,} bytes", headless.summary(result))

    def test_after_compressing_a_delivery_the_next_chat_can_change_a_title(self):
        first = self.root / "Cut.mp4"
        before = headless.edit_video(first, add_text={"text": "Before", "end": 2}, **self.args)
        cap = int(first.stat().st_size * .7)
        with mock.patch.object(file_size, "_picture_bytes", wraps=file_size._picture_bytes) as measured, \
                mock.patch.object(render, "_encode_default", side_effect=AssertionError):
            compact = headless.edit_video(self.out, video=first, max_bytes=cap, sidecars="none")
        self.assertEqual(measured.call_args.args[0], first.resolve())
        self.assertTrue(compact["file_limit"]["measured_previous"])
        self.assertEqual(compact["file_limit"]["original_bytes"], first.stat().st_size)
        self.assertEqual(compact["resumed"]["base"], str(first.resolve()))
        self.assertLessEqual(self.out.stat().st_size, cap)
        self.assertGreater(compact["file_limit"]["video_kbps"], 0)
        self.assertEqual(compact["cuts"], before["cuts"])
        self.assertTrue(compact["same_audio_packets"])
        changed = headless.edit_video(self.root / "Later.mp4", video=self.out, replace_text=["Before", "After"])
        self.assertEqual(changed["titles"][0]["text"], "After")
        self.assertEqual(changed["cuts"], before["cuts"])
        self.assertTrue(changed["same_audio_packets"])
        flat = headless.edit_video(self.root / "Baked.mp4", video=first, flatten=True, dry_run=True)
        self.assertIn("Cut.mp4 is a saved edit, used here as one flat picture", headless.summary(flat))
        self.assertNotIn("resumed", flat)

    def test_normal_quality_if_the_file_fits_and_dry_run_is_only_a_plan(self):
        cap = 8_000_000
        plan = headless.edit_video(self.out, dry_run=True, max_bytes=cap, **self.args)
        self.assertEqual(plan["file_limit"], {"max_bytes": cap})
        self.assertNotIn("media", plan)
        self.assertFalse(self.out.exists())
        with mock.patch.object(file_size, "_picture_bytes", side_effect=AssertionError):
            result = headless.edit_video(self.out, max_bytes=cap, **self.args)
        self.assertEqual(result["file_limit"], {"max_bytes": cap, "original_bytes": self.out.stat().st_size})

    def test_refuses_invalid_or_infeasible_limits_without_publishing_sidecars(self):
        for value in (True, -5, 0, 1.5, "1MB"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "max_bytes"):
                headless.edit_video(self.out, max_bytes=value, dry_run=True, **self.args)
        with self.assertRaisesRegex(ValueError, "Audio and container"):
            headless.edit_video(self.out, max_bytes=800, **self.args)
        with mock.patch.object(file_size, "fit"), self.assertRaisesRegex(ValueError, "exceeds"):
            headless.edit_video(self.out, max_bytes=800, **self.args)
        for p in [self.out, self.out.with_suffix(".words.json"), self.out.with_suffix(".srt"), render.record_path(self.out)]:
            self.assertFalse(p.exists())
        self.assertFalse(list(self.root.glob(".framx-*")))

    def test_cancel_a_second_pass(self):
        cancel = threading.Event()

        def stop(_progress, message):
            if "kb/s" in message:
                cancel.set()
        with self.assertRaises(CancelledError):
            headless.edit_video(self.out, max_bytes=250_000, cancel=cancel, report=stop, **self.args)
        self.assertTrue(cancel.is_set())
        self.assertFalse(self.out.exists())
        self.assertFalse(list(self.root.glob(".framx-*")))

    def test_per_movie_limit_and_measured_sizes_survive_in_manifest(self):
        master = headless.edit_video(self.out, **self.args)
        dest = self.root / "Share"
        args = dict(version=master["version"], sizes=["480x480", "640x360"], max_bytes=300_000)
        plan = versions.deliver_versions(self.out, dest, dry_run=True, **args)
        self.assertFalse(dest.exists())
        for row in plan["versions"]:
            self.assertEqual(row["file_limit"], {"max_bytes": args["max_bytes"]})
        result = versions.deliver_versions(self.out, dest, **args)
        self.assertEqual(result["status"], "decoded", result.get("error"))
        saved = json.loads(Path(result["manifest"]).read_text())
        self.assertEqual(len(saved["versions"]), 2)
        for row in saved["versions"]:
            self.assertEqual(row["bytes"], (dest / row["file"]).stat().st_size)
            self.assertLessEqual(row["bytes"], args["max_bytes"])
            self.assertEqual(row["mix"], "pass")
