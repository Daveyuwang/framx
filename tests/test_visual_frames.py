"""Reading keyframes for the picture vectors (visual.frames), without the model."""
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from framx import visual


class TestFrames(unittest.TestCase):

    def test_only_a_few_grabs_are_queued_ahead_of_the_reader(self):
        """A reader that stops partway, as one left running at exit does, leaves only a few grabs for Python to run
        before it ends; the pictures still come in order."""
        calls, lock = [], threading.Lock()

        def capture(args, cancel=None):  # a grey picture whose level is the tenths of a second it was taken at
            level = round(float(args[args.index("-ss") + 1]) * 10)
            with lock:
                calls.append(level)
            return SimpleNamespace(returncode=0, stdout=b"P6 2 2 255\n" + bytes([level]) * 12)
        times = [k / 10 for k in range(100)]
        with mock.patch.object(visual, "capture", capture):
            pictures = visual.frames("clip.mp4", times, threads=3)
            first = next(pictures)
            time.sleep(0.3)  # time for queued grabs to run
            self.assertLessEqual(len(calls), 2 * 3 + 1)
            levels = [int(first[0, 0, 0])] + [int(p[0, 0, 0]) for p in pictures]
        self.assertEqual(levels, list(range(100)))
        self.assertEqual(sorted(calls), list(range(100)))


if __name__ == "__main__":
    unittest.main()
