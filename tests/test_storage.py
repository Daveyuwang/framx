"""The files framx keeps: several processes read and write them at the same time, and some drives lack what a Mac's own disk has."""
import errno
import json
import threading
from pathlib import Path
from unittest import mock

from framx import app, delivery, media, render, review, revision, runs, storage
from tests.helpers import IsolatedTestCase, SessionTestCase, make_video


class StorageTests(IsolatedTestCase):

    def test_two_writers_of_one_file_leave_it_whole(self):
        path, failed = self.root / "new" / "motion.json", []

        def work(n):
            for i in range(100):
                try:
                    storage.write_json(path, {"by": n, "text": "x" * 5000 * n}, compact=bool(i % 2))
                    self.assertEqual(len((got := storage.read_json(path))["text"]), 5000 * got["by"])
                except (OSError, ValueError, AssertionError) as exc:
                    failed.append(repr(exc))
        threads = [threading.Thread(target=work, args=(n,)) for n in (1, 2, 3, 4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(failed, [])
        self.assertEqual([f.name for f in path.parent.iterdir()], ["motion.json"])

    def test_a_write_that_fails_keeps_the_file_that_was_there(self):
        path = self.root / "profile.json"
        storage.write_json(path, {"字幕": 1})
        with self.assertRaises(TypeError):
            storage.write_json(path, {"rules": {1, 2}})
        self.assertEqual(storage.read_json(path), {"字幕": 1})
        self.assertEqual(json.loads(path.read_text()), {"字幕": 1})
        self.assertFalse(list(self.root.glob(".profile*")))
        self.assertEqual(storage.read_json(self.root / "none.json", []), [])


class OtherDrives(SessionTestCase):
    """An exFAT drive has no hard links, and macOS keeps what it notes about a file there in another one, `._` and its name."""

    def setUp(self):
        super().setUp()
        self.trip = str(make_video(self.media_dir / "trip.mp4", 3.0))
        refuse = mock.patch("os.link", side_effect=OSError(errno.ENOTSUP, "Operation not supported"))
        refuse.start()
        self.addCleanup(refuse.stop)

    def test_every_kind_of_file_gets_there(self):
        cut, _ = self.edit("cut.mp4", video=self.trip, cuts=[[0, 1], [1.5, 2.5]], check="media")
        titled, _ = self.edit("titled.mp4", video=cut["output"], add_text={"text": "Day one", "start": 0, "end": 1}, check="media")
        voice, _ = self.edit("voice.m4a", video=self.trip, voice_clean=True)
        request, part, both = review.record(cut["output"])["request"], self.root / "part.mp4", self.root / "both.mp4"
        render.render_timeline(request, part, preview_frames=[10, 30])
        with self.assertRaisesRegex(ValueError, "new output file"):
            render.render_timeline(request, part, preview_frames=[10, 30])
        revision.export_ab(revision.compare(cut["output"], titled["output"]), both)
        self.assertEqual([round(media.probe(Path(path))["duration"], 1) for path in (cut["output"], voice["output"], part)], [2, 3, .7])
        self.assertTrue(media.probe(both)["width"])

    def test_a_copy_keeps_the_time_and_never_replaces_a_file(self):
        first, second = self.root / "first.txt", self.root / "second.txt"
        first.write_text("mine")
        storage.link(first, second)
        self.assertEqual((second.read_text(), delivery.version(second)), ("mine", delivery.version(first)))
        second.write_text("theirs")
        with self.assertRaises(FileExistsError):
            storage.link(first, second)
        self.assertEqual(second.read_text(), "theirs")
        with mock.patch("shutil.copy2", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            with self.assertRaises(OSError):
                storage.link(first, self.root / "third.txt")
        self.assertFalse((self.root / "third.txt").exists())

    def test_the_files_macos_adds_there_are_no_records(self):
        cut, _ = self.edit("cut.mp4", video=self.trip, cuts=[[0, 1], [1.5, 2.5]], check="media")
        first = self.page(cut["output"])
        self.page(cut["output"], "/draft", {"start": first["timeline_id"], "changes": {"clips": [], "overlays": [], "audio": []}})
        runs.runs_dir().mkdir(parents=True, exist_ok=True)
        storage.write_json(runs.runs_dir() / "20261224-1.json", {"id": "20261224-1", "output": cut["output"]})
        for folder in (self.data_dir, self.cache_dir):
            for file in [f for f in folder.rglob("*") if f.is_file()]:
                file.with_name(f"._{file.name}").write_bytes(b"\0\5\x16\7\0\2\0\0Mac OS X        \xb0")
        self.assertIsNotNone(self.page(cut["output"])["draft"])
        self.assertEqual([run["id"] for run in runs.recent(1)], ["20261224-1"])
        moved = self.root / "renamed.mp4"
        Path(cut["output"]).rename(moved)
        review.follow_renames()
        self.assertIn(str(moved.resolve()), [str(Path(row["output"]).resolve()) for row in app.clips()])
