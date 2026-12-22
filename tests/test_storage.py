"""Files that several framx processes read and write at the same time."""
import json
import threading

from framx import storage
from tests.helpers import IsolatedTestCase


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
