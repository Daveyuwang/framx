"""The quickstart never needs an account or replaces an existing file."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from framx.local_cut import MOVIE


class FirstEdit(unittest.TestCase):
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
