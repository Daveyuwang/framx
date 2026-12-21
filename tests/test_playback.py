"""Short direction changes are real timeline edits across a fresh chat."""
import asyncio
import json
from pathlib import Path
import subprocess
import sys

from mcp import Client
import numpy as np

from framx import headless, media, review, revision, server, verify, versions
from tests.helpers import IsolatedTestCase, make_video


def positions(path):
    # Read the white moving block on the middle scan line. Text at either
    # edge of the frame must leave the picture clock alone.
    raw = media.capture([media.ffmpeg(), "-v", "error", "-i", str(path), "-map", "0:v:0",
                         "-vf", "crop=iw:2:0:150", "-pix_fmt", "gray", "-fps_mode", "passthrough",
                         "-f", "rawvideo", "-"], check=True).stdout
    pixels = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 2, 640)[:, 0, :]
    return (pixels > 200).argmax(axis=1)


class TestPlayback(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.original = make_video(self.media_dir / "Walk.mp4")
        self.out = self.root / "Bounce.mp4"

    def test_pingpong_retime_and_label_through_separate_clients(self):
        async def edit(source, dest, **opts):
            async with Client(server.mcp) as client:
                r = await client.call_tool("edit_video", {"video": str(source), "output": str(dest),
                                           "sidecars": "none", "pictures": False, **opts})
                return r.structured_content
        one = asyncio.run(edit(self.original, self.out, cuts=[[.5, 1.5]], direction="pingpong", mute=True))
        wanted = positions(self.original)[15:45]
        self.assertFalse(one["media"]["audio"])
        self.assertEqual(one["frames"], 60)
        np.testing.assert_array_equal(positions(self.out), np.r_[wanted, wanted[::-1]])
        before = self.out.read_bytes()
        slow = self.root / "Slow.mp4"
        two = asyncio.run(edit(self.out, slow, retime_to=4))
        self.assertEqual(two["resumed"]["version"], one["version"])
        self.assertEqual(two["frames"], 120)
        self.assertFalse(two["media"]["audio"])
        np.testing.assert_array_equal(positions(slow), np.repeat(np.r_[wanted, wanted[::-1]], 2))
        final = self.root / "Final.mp4"
        three = asyncio.run(edit(slow, final, add_text={"text":"Café", "size":16, "position":"bottom-right"},
                                 max_bytes=450000))
        self.assertFalse(three["media"]["audio"])
        self.assertLessEqual(final.stat().st_size, 450000)
        self.assertEqual(three["resumed"]["version"], two["version"])
        np.testing.assert_array_equal(positions(final), positions(slow))
        rec = review.record(final)
        clips = rec["timeline"]["video"]
        self.assertEqual([c["reverse"] for c in clips], [False, True])
        self.assertTrue(all(Path(c["source"]) == self.original.resolve() for c in clips))
        self.assertEqual(rec["request"]["overlays"][0]["text"], "Café")
        self.assertEqual(self.out.read_bytes(), before)
        self.assertTrue(all(not f.with_suffix(".srt").exists() for f in (self.out, slow, final)))

    def test_reversed_ranges_advance_from_the_end(self):
        proc = subprocess.run([sys.executable, "-m", "framx", "edit-video", str(self.out),
            "--video", str(self.original), "--cuts", "[[0,1],[1.5,2.5]]", "--direction", "reverse",
            "--check", "media", "--sidecars", "none", "--json"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        r = json.loads(proc.stdout)
        self.assertTrue(r["media"]["audio"])
        self.assertEqual(r["direction"], "reverse")
        src = positions(self.original)
        expected = np.r_[src[45:75][::-1], src[:30][::-1]]
        np.testing.assert_array_equal(positions(self.out), expected)
        trimmed = self.root / "Middle.mp4"
        headless.edit_video(trimmed, video=self.out, trim=[.2, .3], check="media", sidecars="none")
        self.assertEqual([(c["in"], c["out"]) for c in review.record(trimmed)["timeline"]["video"]],
                         [(1.5, 2.3), (.3, 1.)])
        np.testing.assert_array_equal(positions(trimmed), expected[6:-9])

    def test_unconstrained_ntsc_loop_keeps_its_source_frames_at_the_requested_duration(self):
        source = make_video(self.media_dir / "Camera.mp4", fps="30000/1001")
        result = headless.edit_video(self.out, video=source, cuts=[[0, 2]], direction="pingpong", mute=True,
                                     sidecars="none", max_duration=4)
        self.assertEqual((result["duration"], result["frames"], str(result["fps"])), (4, 120, "30"))
        expected = positions(source)[:60]
        np.testing.assert_array_equal(positions(self.out), np.r_[expected, expected[::-1]])
        again = headless.edit_video(self.root / "Slower.mp4", video=self.out, retime_to=8, mute=True,
                                    sidecars="none")
        self.assertEqual((again["duration"], again["frames"]), (8, 240))
        self.assertEqual(again["resumed"]["version"], result["version"])
        for fps, duration in (("source", 4.004), (25, 4)):
            dry = headless.edit_video(self.root / "Rate.mp4", video=source, cuts=[[0, 2]], direction="pingpong",
                                      mute=True, fps=fps, dry_run=True)
            self.assertAlmostEqual(dry["duration"], duration, places=3)

    def test_mute_survives_new_sizes_and_requires_a_missing_stream(self):
        headless.edit_video(self.out, video=self.original, mute=True, sidecars="none")
        self.assertFalse(media.probe(self.out)["audio"])
        result = versions.deliver_versions(self.out, self.root / "Phone", ["9:16"], sidecars="none")
        self.assertEqual(result["versions"][0]["mix"], "pass")
        self.assertFalse(media.probe(Path(result["versions"][0]["output"]))["audio"])
        rule = {"version": 1, "require": [{"op":"no_audio"}]}
        self.assertEqual(revision.compare(self.out, self.original, rule)["verification"], "fail")
        self.assertEqual(revision.compare(self.original, self.out, rule)["verification"], "pass")
        with self.assertRaises(verify.InvalidRules):
            verify.parse({"version":1,"require":[{"op":"no_audio","seconds":3}]})

    def test_mute_preserves_default_silent_insert_and_static_title(self):
        insert = {"source": str(self.original), "start": 0, "end": .75, "box": [.1, .1, .3, .3]}
        edit = {"size": "640x360", "captions": False,
                "video": [{"source": str(self.original), "in": 0, "out": 1}], "overlays": [insert]}
        r = headless.edit_video(self.out, timeline=edit, sidecars="none")
        self.assertTrue(r["media"]["audio"])
        muted = self.root / "Muted.mp4"
        silent = headless.edit_video(muted, video=self.out, mute=True, sidecars="none")
        self.assertFalse(silent["media"]["audio"])
        self.assertEqual(silent["resumed"]["version"], r["version"])
        self.assertEqual(review.record(muted)["request"]["overlays"][0]["box"], insert["box"])
        still = self.root / "Intro.mp4"
        intro = headless.edit_video(still, timeline={"size": "640x360",
            "video": [{"title": "Only words", "duration": 1}]}, sidecars="none")
        self.assertFalse(intro["media"]["audio"])

    def test_silent_patch_copies_frames_and_review_keeps_the_missing_track_visible(self):
        first = headless.edit_video(self.out, video=self.original, mute=True, sidecars="none")
        titled = self.root / "Silent words.mp4"
        second = headless.edit_video(titled, video=self.out,
            add_text={"text": "Look up", "position": "top-left", "end": 1}, sidecars="none")
        self.assertEqual(second["copied_frames"], [30, first["frames"]])
        self.assertFalse(second["media"]["audio"])
        self.assertFalse(second.get("same_audio_packets"))
        np.testing.assert_array_equal(positions(titled), positions(self.out))
        for before, after, missing in ((self.out, self.original, "before_s"), (self.original, self.out, "after_s")):
            report = revision.compare(before, after)
            change = next(c for c in report["changes"] if c["track"] == "mix")
            self.assertIsNone(change[missing])
            cue = next(c for c in report["highlights"] if c["track"] == "mix")
            self.assertEqual(cue["before_s"], cue["after_s"])
            self.assertIn(change["id"], cue["ids"])

    def test_one_step_loop_duration_and_no_implicit_dropped_tracks(self):
        r = headless.edit_video(self.out, video=self.original, retime_to=4, direction="pingpong",
                                cuts=[[.5,1.5]], mute=True, check="media", sidecars="none")
        self.assertEqual(r["frames"], 120)
        self.assertEqual(r["retime_to"], 4)
        self.assertEqual(r["speed"], .5)
        f = self.root / "Next.mp4"
        for opts in ({"direction":"back"}, {"mute":1}, {"music_bed":"start","mute":True},
                     {"direction":"reverse","captions":True}, {"direction":"pingpong","remove":[[0,.5]]}):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                headless.edit_video(f, video=self.original, **opts)
        labeled = self.root / "Words.mp4"
        headless.edit_video(labeled, video=self.out, add_text={"text":"Stop"}, sidecars="none")
        with self.assertRaisesRegex(ValueError, "flatten"):
            headless.edit_video(f, video=labeled, direction="reverse")
        self.assertFalse(f.exists())
