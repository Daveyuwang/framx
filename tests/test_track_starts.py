"""Recordings whose sound or picture starts after the other, or whose sound has a hole, stay in sync."""
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

import numpy as np

from framx import edit, headless, media, storage
from tests.helpers import IsolatedTestCase, make_index, sample_words

RATE = 16_000


def ffmpeg(*args):
    return subprocess.run([media.ffmpeg(), "-v", "error", "-nostdin", "-y", *map(str, args)], check=True, capture_output=True).stdout


def starts(on, step):
    """When something begins, in seconds, from whether it is on at each step."""
    return (np.flatnonzero(np.diff(on.astype(int)) > 0) + 1) * step


def apart(path) -> list[float]:
    """How long after the flash next to it each beep of a movie comes. Players show both by the times in the file."""
    with tempfile.TemporaryDirectory() as tmp:
        ffmpeg("-i", path, "-filter_complex", "[0:v:0]fps=100:start_time=0,scale=1:1,format=gray[v];"
               f"[0:a:0]aresample={RATE}:async=1:min_hard_comp=0.005:first_pts=0,aformat=flt:channel_layouts=mono[a]",
               "-map", "[v]", "-f", "rawvideo", f"{tmp}/v", "-map", "[a]", "-f", "f32le", f"{tmp}/a")
        flashes = starts(np.fromfile(f"{tmp}/v", np.uint8) > 128, .01)
        sound = np.abs(np.fromfile(f"{tmp}/a", np.float32))
    beeps = starts(sound[:len(sound) // 80 * 80].reshape(-1, 80).max(axis=1) > .1, .005)
    return [round(float(min(beep - flashes, key=abs)), 3) for beep in beeps]


class TestTrackStarts(IsolatedTestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.files = Path(folder.name)
        for name, picture, sound in (("late sound", "null", "atrim=start=0.4"), ("hole", "null", "aselect='not(between(t,1.8,3.3))'"),
                                     ("late picture", "select='gte(t,.4)'", "anull")):
            ffmpeg("-f", "lavfi", "-i", "color=black:s=160x90:r=30:d=6", "-f", "lavfi", "-i",
                   r"aevalsrc=.5*sin(6283*t)*between(mod(t\,1)\,.5\,.7):s=48000:d=6", "-vf",
                   f"drawbox=c=white:t=fill:enable='between(mod(t,1),.499,.69)',{picture}", "-af", sound, "-fps_mode", "passthrough",
                   "-c:v", "libx264", "-preset", "ultrafast", "-g", 30, "-pix_fmt", "yuv420p", "-c:a", "aac", cls.files / f"{name}.mp4")
        for name in ("late sound", "late picture"):  # ffmpeg counts the times of these from the track it reads
            ffmpeg("-i", cls.files / f"{name}.mp4", "-c", "copy", cls.files / f"{name}.ts")

    def test_edits_keep_sound_and_picture_together(self):
        for name in ("late sound.mp4", "hole.mp4", "late picture.mp4", "late sound.ts", "late picture.ts"):
            source = self.files / name
            before = apart(source)
            for what, args in (("cuts", {"cuts": [[.2, 2.8], [3.6, 5.9]]}), ("text", {"add_text": {"text": "Hi", "position": "top"}, "size": "90x160"}),
                               ("speed", {"speed": 2})):
                with self.subTest(name, edit=what):
                    out = self.media_dir / f"{name} {what}.mp4"
                    headless.edit_video(str(out), video=str(source), check="media", **args)
                    now = apart(out)
                    self.assertGreaterEqual(len(now), 4)
                    self.assertLess(max(abs(x) for x in now), max(map(abs, before)) + .035, now)

    def test_transcripts_have_the_times_in_the_file(self):
        for name, beeps in (("late sound.mp4", [.5, 1.5, 2.5]), ("late sound.ts", [.5, 1.5, 2.5]), ("hole.mp4", [.5, 1.5, 3.5])):
            sound = np.abs(media.load_audio(self.files / name))
            found = starts(sound[:len(sound) // 80 * 80].reshape(-1, 80).max(axis=1) > .1, .005)
            np.testing.assert_allclose(found[:3], beeps, atol=.02, err_msg=name)

    def test_an_older_index_is_only_made_again_where_the_sound_starts_late(self):
        late, on_time = self.files / "late sound.mp4", self.files / "hole.mp4"
        for source in (late, on_time):
            path = make_index(source, sample_words()).dir / "meta.json"
            meta = storage.read_json(path)
            self.assertEqual(edit.Index(source).meta["starts"], meta.pop("starts"))
            storage.write_json(path, meta)  # as framx 0.9.3 wrote it
        with self.assertRaisesRegex(LookupError, "index it again"):
            edit.Index(late)
        edit.Index(on_time)
        with patch.object(media, "probe", side_effect=AssertionError("looked up again")):
            edit.Index(on_time)
