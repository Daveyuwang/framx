"""A screen recorder can skip seconds of identical pictures while its audio keeps playing."""
import io
import subprocess
import sys

import numpy as np
from PIL import Image

from framx import app, export, headless, media, motion, picture_checks, render, server, visual
from tests.helpers import IsolatedTestCase


def colours(movie):
    rgb = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(movie), "-an", "-vf", "scale=12:8",
                                   "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
    return np.frombuffer(rgb, np.uint8).reshape(-1, 96, 3).mean(1).argmax(1)


def visible(data):
    return np.asarray(Image.open(io.BytesIO(data)).convert("RGB")).mean((0, 1)).argmax()


class TestScreenRecording(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.src = str(self.media_dir / "录屏 1.mov")
        # Two long holds, then a key frame whose presentation time is much later than its decode time.
        video = ("color=c=#cc3022:s=320x180:r=30:d=9,drawbox=0:0:iw:ih:c=#1c9c42:t=fill:enable='between(t,3,6)',"
                 "drawbox=0:0:iw:ih:c=#2244dc:t=fill:enable='gte(t,6)'")
        sound = "aevalsrc='if(between(t,3,3.4)+between(t,6,6.4),sin(900*2*PI*t)*0.22,0)':sample_rate=44100:d=9"
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", video, "-f", "lavfi", "-i", sound,
                        "-vf", "select='not(between(n,15,89)+between(n,110,179))'", "-c:v", "libx264", "-preset", "veryfast",
                        "-crf", "19", "-fps_mode", "vfr", "-c:a", "aac", "-ac", "2", self.src], check=True)

    def test_trim_inside_a_hold_keeps_slide_changes_in_sync_with_the_sound(self):
        out = self.root / "excerpt.mp4"
        result = headless.edit_video(out, video=self.src, cuts=[[1.03, 6.87]])
        picture = colours(out)
        self.assertEqual(picture[0], 0)
        self.assertEqual(picture[-1], 2)
        events = (np.flatnonzero(np.diff(picture)) + 1) / result["media"]["fps"]
        signal = np.abs(media.load_audio(out))
        audible = signal[:len(signal)//160*160].reshape(-1, 160).mean(1) > .05
        tones = (np.flatnonzero(np.diff(audible.astype(int)) == 1) + 1) / 100
        np.testing.assert_allclose(tones, [1.97, 4.97], atol=.01)
        np.testing.assert_allclose(events, tones, atol=1 / result["media"]["fps"])
        out = self.root / "two.mp4"
        result = headless.edit_video(out, video=self.src, cuts=[[1.03, 1.88], [4.2, 5.86]])
        boundary = round(result["spans"][1][0] * result["media"]["fps"])
        np.testing.assert_array_equal(colours(out), [0]*boundary + [1]*(result["frames"] - boundary))

    def test_thumbnails_agent_frames_and_a_contact_sheet_show_the_current_slide(self):
        times = [1.03, 2.999, 3, 4.2, 5.999, 6, 9]
        self.assertEqual([visible(pic) for _, pic in media.frames(self.src, times)], [0, 0, 1, 1, 1, 2, 2])
        self.assertEqual(visible(app.thumb(self.src, 4.2)), 1)
        sheet = media.sheet(self.src, [(t, str(t)) for t in [1.03, 4.2, 7]], cols=3)
        tiles = np.asarray(Image.open(io.BytesIO(sheet))).reshape(180, 3, 320, 3)
        np.testing.assert_array_equal(tiles[45:135].mean((0, 2)).argmax(1), [0, 1, 2])

    def test_two_frames_one_millisecond_apart_keep_distinct_names_and_labels(self):
        labels = [s for s in server.frames(self.src, [2.999, 3], 160) if isinstance(s, str)]
        self.assertIn("2.999 s", labels[0])
        self.assertIn("3.00 s", labels[1])
        subprocess.run([sys.executable, "-m", "framx", "frames", self.src, "2.999", "3", "--out", self.root],
                       capture_output=True, check=True)
        images = sorted(self.root.glob("*.jpg"))
        self.assertEqual([visible(p.read_bytes()) for p in images], [0, 1])

    def test_the_shots_an_agent_reads_can_be_sent_back_as_cuts(self):
        result = headless.prepare_edit(self.src, mode="shots")
        cuts = [sh["cut"] for sh in result["shots"]]
        self.assertEqual(cuts, [[0, 3], [3, 6], [6, 9]])
        plan = headless.edit_video(self.root / "story.mp4", video=self.src, cuts=cuts, dry_run=True)
        self.assertEqual(plan["cuts"], cuts)

    def test_freeze_matches_exported_still_even_without_a_packet_in_the_last_half_second(self):
        out = self.root / "hold.mp4"
        render.render_timeline({"size": "320x180", "fps": 30, "captions": False,
                                "video": [{"source": self.src, "at": 4.2, "duration": 1}]}, out)
        np.testing.assert_array_equal(colours(out), [1]*30)
        still = self.root / "hold.png"
        export.grab(self.src, 4.2, still)
        self.assertEqual(visible(still.read_bytes()), 1)

    def test_search_uses_the_same_held_pictures_and_clock(self):
        pictures = visual.frames(self.src, [1.03, 2.999, 3, 4.2, 6])
        self.assertEqual([p.mean((0, 1)).argmax() for p in pictures], [0, 0, 1, 1, 2])
        track = motion.range_motion(self.src, media.probe(self.src), 1.03, 7.5)
        np.testing.assert_allclose(track["cuts"], [3, 6], atol=1/track["rate"])

    def test_overlay_and_its_check_start_on_the_same_held_picture(self):
        first = picture_checks.first_picture({"path": self.src, "still": False, "in": 4.2})
        self.assertEqual(first.mean((0, 1)).argmax(), 1)
        for label, extra, length, expected in [
            ("once", {}, 3, [1]*54 + [2]*36),
            ("fast", {"speed": 2}, 2, [1]*27 + [2]*33),
            ("loop", {"loop": True}, 6, [1]*54 + [2]*90 + [1]*36),
        ]:
            with self.subTest(label):
                out = self.root / f"{label}.mp4"
                render.render_timeline({"size": "320x180", "fps": 30, "captions": False,
                                        "video": [{"color": "#FF0000", "duration": length}],
                                        "overlays": [{"source": self.src, "box": [0, 0, 1, 1], "in": 4.2,
                                                      "start": 0, "end": length, **extra}]}, out)
                np.testing.assert_array_equal(colours(out), expected)

    def test_preview_and_retimed_edits_keep_the_source_clock(self):
        tl = {"size": "320x180", "fps": 30, "captions": False,
              "video": [{"source": self.src, "in": 1, "out": 8}]}
        for movie, start, end in (("preview", 100, 175), ("full", 0, 210)):
            out = self.root / f"{movie}.mov"
            render.render_timeline(tl, out, preview_frames=[start, end])
            np.testing.assert_array_equal(colours(out), ([0]*60 + [1]*90 + [2]*60)[start:end])
        tl["video"][0].update(speed=2, reverse=True, mute=True)
        render.render_timeline(tl, self.root / "rev.mp4")
        np.testing.assert_array_equal(colours(self.root / "rev.mp4"), [2]*30 + [1]*45 + [0]*30)
