"""Reading keyframes for the picture vectors (visual.frames), without the model."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from framx import media, visual


class TestFrames(unittest.TestCase):

    def test_only_a_few_grabs_are_queued_ahead_of_the_reader(self):
        """A paused reader must bound outstanding work, then receive the pictures in time order."""
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "clip.mov"
            # One lossless grey frame per tenth of a second. The pixel tells us which frame arrived.
            subprocess.run([media.ffmpeg(), "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                            "-s", "16x16", "-r", "10", "-i", "-", "-c:v", "png", str(source)],
                           input=b"".join(bytes([k]) * (16*16*3) for k in range(100)), check=True)
            requested = []

            def times():
                for k in range(100):
                    requested.append(k)
                    yield k / 10

            pictures = visual.frames(source, times(), threads=3)
            first = next(pictures)
            self.assertLessEqual(len(requested), 2 * 3 + 1)
            levels = [int(first[0, 0, 0])] + [int(p[0, 0, 0]) for p in pictures]
            self.assertEqual(levels, list(range(100)))
            self.assertEqual(requested, list(range(100)))


if __name__ == "__main__":
    unittest.main()
