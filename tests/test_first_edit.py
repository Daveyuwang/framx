"""The quickstart never needs an account or replaces an existing file."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from framx.local_cut import MOVIE


class FirstEdit(unittest.TestCase):
    def test_sample_does_not_load_the_rendering_stack(self):
        # Run without site-packages. Even a cold command should only need the standard library.
        with TemporaryDirectory() as folder:
            src = Path(__file__).resolve().parents[1] / "src"
            result = subprocess.run(
                [sys.executable, "-IS", "-c",
                 "import runpy,sys; sys.path.insert(0,sys.argv.pop(1)); runpy.run_module('framx',run_name='__main__')",
                 str(src), "sample"], cwd=folder, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((Path(folder) / "Speaker.mp4").read_bytes(), MOVIE.read_bytes())

    def test_copy_from_any_working_directory(self):
        with TemporaryDirectory() as d:
            folder = Path(d).resolve()

            def sample(*args):
                return subprocess.run([sys.executable, "-m", "framx", "sample", *args],
                                      cwd=d, capture_output=True, text=True, timeout=30)

            path = folder / "Speaker.mp4"
            result = sample()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), str(path))
            self.assertEqual(path.read_bytes(), MOVIE.read_bytes())
            path.write_bytes(b"another movie")
            self.assertIn("already exists", sample().stderr)
            self.assertEqual(path.read_bytes(), b"another movie")
            self.assertNotEqual(sample("alias.mov").returncode, 0)
            other = folder / "add" / "镜头 2.mp4"
            self.assertEqual(sample(other).returncode, 0)
            self.assertEqual(other.read_bytes(), MOVIE.read_bytes())
