"""AV1 footage: the Mac's media engine decodes it where that gives the pictures that software gives."""
import subprocess
import sys
import unittest
from unittest import mock

from framx import media, render
from tests.helpers import IsolatedTestCase


class TestAV1(IsolatedTestCase):
    def clip(self, name, size="320:180", pixels="yuv420p", encoder=("libsvtav1", "-preset", "12")):
        path = self.media_dir / name
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=2", "-vf", f"scale={size}", "-c:v", *encoder,
                        "-crf", "30", "-g", "15", "-pix_fmt", pixels, str(path)], check=True, capture_output=True)
        return path

    def movie(self, path, name):
        out = self.media_dir / name
        clip = {"source": str(path), "mute": True}
        render.render_timeline({"size": "640x360", "captions": False, "video": [{**clip, "in": .7, "out": 1.5}, {**clip, "in": .2, "out": .9, "speed": .5}],
                                "overlays": [{"source": str(path), "in": .4, "start": .5, "end": 1.5, "box": [.6, .6, .3, .3]}]}, out)
        return out.read_bytes()

    def test_the_media_engine_gives_the_pictures_of_software(self):
        for pixels in ("yuv420p", "yuv420p10le"):
            with self.subTest(pixels=pixels):
                path = self.clip(f"{pixels}.mp4", pixels=pixels)
                if not media.av1_planes(path):
                    self.skipTest("this Mac's media engine does not decode AV1")
                self.assertEqual(media.av1_planes(path), pixels)
                run, sheet, tried = subprocess.Popen, media.frames(path, [.3, 1.2]), []
                with mock.patch.object(subprocess, "Popen", lambda args, *a, **k: tried.append(args) or run(args, *a, **k)):
                    quick = self.movie(path, f"{pixels}-quick.mp4")
                self.assertTrue(any("videotoolbox" in args for args in tried))
                self.assertFalse(any("none" in args for args in tried), "the engine failed")
                with mock.patch.object(media, "attempts", lambda args: [args]), mock.patch.object(render, "attempts", lambda args: [args]):
                    self.assertTrue(quick == self.movie(path, f"{pixels}-slow.mp4"), "the movies differ")
                    self.assertEqual(sheet, media.frames(path, [.3, 1.2]))

    def test_software_takes_over_when_the_engine_fails(self):
        path = self.clip("footage.mp4")
        count = [sys.executable, "-c", "import sys; print(len(sys.stdin.buffer.read()))"]
        read = [media.ffmpeg(), "-v", "error", *media.SOFTWARE, "-i", str(path), "-f", "rawvideo", "-pix_fmt", "gray", "-"]
        with mock.patch.object(media, "av1_planes", return_value="yuv420p"):
            wanted = self.movie(path, "before.mp4"), media.frames(path, [.3])
            with mock.patch.object(media, "ENGINE", ["-hwaccel", "gone"]):
                self.assertTrue(wanted == (self.movie(path, "after.mp4"), media.frames(path, [.3])))
                done, codes, _ = media.piped(read, count)
        self.assertEqual((codes, int(done.stdout)), ([0], 60 * 320 * 180))

    def test_files_with_other_pictures_from_the_engine_stay_in_software(self):
        """After a change in how a file is coded, as where two were joined, the engine goes on with wrong pictures. When they shrink it
        does not even report an error."""
        small, large, deep = self.clip("small.mp4"), self.clip("large.mp4", "640:360"), self.clip("deep.mp4", pixels="yuv420p10le")
        for first, second in ((small, large), (large, small), (small, deep), (deep, small)):
            listed, joined = self.media_dir / "parts.txt", self.media_dir / f"{first.stem}-{second.stem}.mp4"
            listed.write_text(f"file '{first}'\nfile '{second}'\n")
            subprocess.run([media.ffmpeg(), "-v", "error", "-f", "concat", "-safe", "0", "-i", str(listed), "-c", "copy", str(joined)],
                           check=True, capture_output=True)
            self.assertIsNone(media.av1_planes(joined), joined.name)
        odd = self.clip("odd.webm", "321:181", encoder=("libaom-av1", "-usage", "realtime", "-cpu-used", "8"))
        self.assertIsNone(media.av1_planes(odd))


if __name__ == "__main__":
    unittest.main()
