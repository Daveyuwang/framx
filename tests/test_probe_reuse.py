"""Repeated metadata reads must never turn a file replacement into a stale successful probe."""
from concurrent.futures import CancelledError, ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import threading
from unittest import mock

from framx import headless, media
from tests.helpers import IsolatedTestCase, make_video


class TestProbeReuse(IsolatedTestCase):
    def test_repeated_reads_and_cancellation(self):
        path = make_video(self.media_dir / "local.mp4", size="160x120")
        with mock.patch.object(media, "capture", wraps=media.capture) as read:
            original = media.probe(path)
            original["duration"] = -1
            with ThreadPoolExecutor(4) as pool:
                calls = list(pool.map(media.probe, [str(path), path, path.resolve()] * 4))
            self.assertTrue(all(r["duration"] == 3 for r in calls))
            self.assertEqual(len({id(r) for r in calls}), 12)
            cancel = threading.Event()
            cancel.set()
            with self.assertRaises(CancelledError):
                media.probe(path, cancel=cancel)
            self.assertEqual(read.call_count, 1)
        path.unlink()
        with self.assertRaises(ValueError):
            media.probe(path)

    def test_a_recording_from_a_browser_is_read_once_for_its_length(self):
        path = self.media_dir / "screen.webm"  # written while it was recorded, so nothing in it says how long it is
        path.write_bytes(subprocess.run([media.ffmpeg(), "-v", "error", "-i", str(make_video(self.media_dir / "talk.mp4", size="160x120")),
                                         "-c:v", "libvpx", "-c:a", "libopus", "-f", "webm", "-"], capture_output=True, check=True).stdout)
        with mock.patch.object(media, "capture", wraps=media.capture) as read:
            self.assertAlmostEqual(media.probe(path)["duration"], 3, delta=.05)
            media.probe(path)
            self.assertEqual(read.call_count, 2)
        cut = headless.edit_video(self.root / "Cut.mp4", video=path, cuts=[[1, 2.5]], check="media", sidecars="none")
        self.assertEqual(cut["media"]["frames"], 45)

    def test_replace_even_with_old_mtime(self):
        path = make_video(self.media_dir / "story.mp4", size="160x120")
        new = make_video(self.media_dir / "new.mp4", size="320x180")
        self.assertEqual(media.probe(path)["width"], 160)
        self.assertEqual(media.filtered_size(path, "null"), (160, 120))
        stamp = path.stat().st_mtime_ns
        os.utime(new, ns=(stamp, stamp))
        new.replace(path)
        self.assertEqual(media.probe(path)["width"], 320)
        self.assertEqual(media.filtered_size(path, "null"), (320, 180))
        path.write_bytes(b"unreadable")
        with self.assertRaisesRegex(ValueError, "cannot read"):
            media.probe(path)

    def test_failed_or_volatile_reads_do_not_persist(self):
        path = self.media_dir / "pending.mp4"
        path.touch()
        with mock.patch.object(media, "capture", wraps=media.capture) as read:
            for _ in range(2):
                with self.assertRaisesRegex(ValueError, "cannot read"):
                    media.probe(path)
            self.assertEqual(read.call_count, 2)
        with mock.patch.object(media, "_inspect", return_value={"duration": 3}) as read:
            for _ in range(2):
                for name in ("frames%05d.png", "playlist.m3u8", "feed.mpd"):
                    stream = Path(self.media_dir, name)
                    if not stream.exists():
                        stream.touch()
                    media.probe(stream)
            self.assertEqual(read.call_count, 6)

    def test_same_size_in_place_and_tool_changes_invalidate(self):
        path = self.media_dir / "in-place.mp4"
        path.write_bytes(b"01")
        stamp = path.stat().st_mtime_ns
        with mock.patch.object(media, "_inspect", side_effect=[{"width": i} for i in (1, 2, 3)]):
            self.assertEqual(media.probe(path)["width"], 1)
            path.write_bytes(b"23")
            os.utime(path, ns=(stamp, stamp))
            self.assertEqual(media.probe(path)["width"], 2)
            with mock.patch.object(media, "ffmpeg", return_value="/other/ffmpeg"):
                self.assertEqual(media.probe(path)["width"], 3)
