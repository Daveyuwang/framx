"""Frame-exact sequence inputs, interchange, and range previews on the bundled FFmpeg."""
import subprocess
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path
from urllib.parse import unquote, urlparse

import numpy as np
from PIL import Image

from framx import export, media, render, sound, timeline
from tests.helpers import IsolatedTestCase, make_music


def decoded(movie, fmt="yuv420p"):
    return subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(movie), "-an", "-f", "rawvideo", "-pix_fmt", fmt, "-"])


class TestSequences(IsolatedTestCase):
    def sequence(self, ext, count, fps="30000/1001"):
        seq = {"pattern": str(self.media_dir / f"frame-%03d.{ext}"), "start_number": 10, "count": count, "fps": fps}
        for i in range(count):
            pixels = np.zeros((48, 64, 4), np.uint8)
            pixels[:, :, :3] = [10 + i * 3, 220, 30]
            pixels[:, 20:40, 3] = 128
            pixels[:, 40:, 3] = 255
            Image.fromarray(pixels).save(seq["pattern"] % (10 + i), lossless=True)
        return seq

    def test_sequence_single_frame_edit_alpha_gap_and_export(self):
        for ext in ("png", "webp"):
            seq = self.sequence(ext, 9)
            file = Path(seq["pattern"] % 15)
            for layer in ("primary", "overlay"):
                with self.subTest(ext=ext, layer=layer):
                    tl = {"size": "64x48", "fps": seq["fps"], "video": [{"sequence": seq, "background": "#0000FF"}]}
                    if layer == "overlay":
                        tl.update(video=[{"color": "#0000FF", "duration": 0.3003}],
                                  overlays=[{"sequence": seq, "box": [0, 0, 1, 1]}])
                    out = self.root / f"{ext}-{layer}.mp4"
                    render.render_timeline(tl, out)
                    project = export.export(out)
                    xml = ET.parse(project["fcpxml"])
                    mov = next(unquote(urlparse(x.get("src")).path) for x in xml.iter("media-rep") if x.get("src").endswith(".mov"))
                    self.assertIn(mov, Path(project["otio"]).read_text())
                    with Image.open(file) as im:
                        target = np.array(im.convert("RGBA"))
                    got = np.frombuffer(decoded(mov, "rgba"), np.uint8).reshape(9, 48, 64, 4)[5]
                    np.testing.assert_array_equal(got, target)
                    frame_bytes = 64 * 48 * 3 // 2
                    def preview(suffix):
                        p = self.root / f"{ext}-{layer}-{suffix}.mov"
                        render.render_timeline(tl, p, preview_frames=[0, 9])
                        raw = decoded(p)
                        self.assertEqual(len(raw), 9 * frame_bytes)
                        rgb = np.frombuffer(decoded(p, "rgb24"), np.uint8).reshape(9, 48, 64, 3)
                        np.testing.assert_allclose(rgb[0, 15, 5], [0, 0, 255], atol=8)
                        return [raw[i:i + frame_bytes] for i in range(0, len(raw), frame_bytes)]
                    before = preview("before")
                    target[:, 40:, 0] ^= 255
                    Image.fromarray(target).save(file, lossless=True)
                    after = preview("after")
                    self.assertEqual([i for i in range(9) if before[i] != after[i]], [5])
                    with self.assertRaisesRegex(ValueError, "sequence changed"):
                        export.export(out)
            file.unlink()
            with self.assertRaisesRegex(ValueError, "frame 15"):
                timeline.normalize(tl)
            Image.new("RGBA", (32, 32)).save(file, lossless=True)
            with self.assertRaisesRegex(ValueError, "dimensions or pixel format"):
                timeline.normalize(tl)

    def test_range_frames_and_pcm_match_full_clock(self):
        fps = Fraction(30000, 1001)
        seq = self.sequence("png", 40)
        music = make_music(self.media_dir / "music.wav", duration=1)
        tl = {"size": "96x64", "fps": str(fps), "video": [
            {"color": "#aacc44", "duration": 0.9}, {"sequence": seq, "transition": {"duration": 0.3}},
            {"color": "#993311", "duration": 1.5}],
            "subtitles": [{"start": 1.92, "end": 2.75, "text": "Original clock"}],
            "overlays": [{"sequence": seq, "start": 1.8, "end": 2.9, "box": [0.2, 0.2, 0.4, 0.4]},
                         {"waveform": "mix", "start": 0.1, "end": 2.3, "box": [0, 0.7, 0.5, 0.2]}],
            "audio": [{"source": str(music), "loop": True}], "fade_out": 0.3}
        n = timeline.normalize(tl)
        path = self.root / "all.mov"
        render.render_timeline(tl, path, preview_frames=[0, n["frames"]])
        entire = decoded(path)
        pcm = sound.mix(n)[0]
        frame_bytes = 96 * 64 * 3 // 2
        for start, end in [(21, 28), (41, 46), (60, 82), (n["frames"] - 1, n["frames"])]:
            with self.subTest(start=start, end=end):
                p = self.root / f"{start}.mov"
                result = render.render_timeline(tl, p, preview_frames=[start, end])
                self.assertEqual(result["mix"], "cached full mix")
                self.assertEqual(decoded(p), entire[start * frame_bytes:end * frame_bytes])
                raw = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(p), "-vn", "-f", "f32le", "-"])
                a, b = (round(t / fps * sound.RATE) for t in (start, end))
                self.assertEqual(raw, pcm[a:b].tobytes())
        with self.assertRaisesRegex(ValueError, "preview_frames"):
            render.render_timeline(tl, self.root / "bad.mp4", preview_frames=[0, n["frames"] + 1])
        self.assertFalse(render.record_path(path).exists())
        self.assertFalse(path.with_suffix(".words.json").exists())
