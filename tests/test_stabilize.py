"""Steadied clips lose their shake and keep their course, and each output frame shows the source frame it showed before."""
import subprocess

import cv2
import numpy as np

from framx import export, headless, media, render, stabilize, timeline
from tests.helpers import IsolatedTestCase

W, H, FRAMES = 320, 180, 60


def scene(shake=0.0, pan=0.0):
    """A textured scene from a camera that pans, shakes and rolls. Eight cells at its centre spell the frame number."""
    rng = np.random.default_rng(7)
    tile = cv2.resize(rng.integers(20, 236, (H // 8, W // 4), np.uint8), (W * 2, H * 2), interpolation=cv2.INTER_CUBIC)
    for k, (dx, dy, roll) in enumerate(rng.normal(0, (1.5 * shake, 1.5 * shake, .004 * shake), (FRAMES, 3)).clip(-4, 4)):
        view = tile.copy()
        for bit in range(8):
            x, y = W - 40 + 20 * (bit % 4), H - 20 + 20 * (bit // 4)
            view[y:y + 20, x:x + 20] = 255 * (k >> bit & 1)
        turn = np.array([[np.cos(roll), -np.sin(roll)], [np.sin(roll), np.cos(roll)]])
        shift = [W / 2 + dx, H / 2 + dy] - turn @ [W + pan * (k - FRAMES / 2), H]
        yield cv2.warpAffine(view, np.column_stack([turn, shift]), (W, H), flags=cv2.INTER_CUBIC)


def film(path, rate="30", **camera):
    subprocess.run([media.ffmpeg(), "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}", "-r", rate, "-i", "-",
                    "-c:v", "libx264", "-crf", "8", "-g", "25", "-pix_fmt", "yuv420p", str(path)],
                   input=b"".join(f.tobytes() for f in scene(**camera)), check=True)
    return path


def frames(path):
    raw = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "gray", "-"])
    return np.frombuffer(raw, np.uint8).reshape(-1, H, W)


def numbers(path):
    """The frame number spelled in each picture."""
    middle = [(W // 2 - 30 + 20 * (bit % 4), H // 2 - 10 + 20 * (bit // 4)) for bit in range(8)]
    return [sum(int(f[y - 1:y + 2, x - 1:x + 2].mean() > 127) << bit for bit, (x, y) in enumerate(middle)) for f in frames(path)]


def corners(before, after):
    """How far each corner of the picture moves from one frame to another: a turn shows there and not at the centre."""
    at, out = np.array([[0, 0], [W, 0], [0, H], [W, H]]), []
    for a, b in zip(before, after):
        p = cv2.goodFeaturesToTrack(a, 300, .01, 5)
        q, found, _ = cv2.calcOpticalFlowPyrLK(a, b, p, None, winSize=(21, 21))
        m, _ = cv2.estimateAffinePartial2D(p[found == 1], q[found == 1], ransacReprojThreshold=.5)
        out.append(at @ m[:, :2].T + m[:, 2] - at)
    return np.array(out)


def shake(moves):
    return float(np.median(np.linalg.norm(np.diff(moves, axis=0), axis=2).max(axis=1)))


class Stabilize(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.movie, self.out = self.root / "in.mp4", self.root / "out.mp4"

    def picture(self, *clips):
        """Every frame of the edit without loss."""
        out = self.root / "picture.mov"
        out.unlink(missing_ok=True)
        edit = {"video": list(clips)}
        render.render_timeline(edit, out, preview_frames=[0, timeline.normalize(edit)["frames"]])
        return frames(out)

    def test_shake_and_roll_go_and_a_pan_keeps_its_speed(self):
        film(self.movie, shake=1, pan=2)
        result = headless.edit_video(self.out, video=self.movie, stabilize=True, check="media")
        source, steadied = frames(self.movie), frames(self.out)
        before, after = corners(source, source[1:]), corners(steadied, steadied[1:])
        self.assertEqual(result["frames"], FRAMES)
        self.assertGreater(shake(before), 4)
        self.assertLess(shake(after), .3)
        for part in (after[:10], after[25:35], after[-10:]):
            self.assertAlmostEqual(float(part[..., 0].mean()), -2, delta=.4)
        self.assertGreater(np.ptp(corners(source, steadied)[..., 0], axis=1).min(), 5)  # larger, so that no edge shows
        notes = export.notes_for(timeline.normalize(headless.prepare_edit(self.out)["timeline"]), None, [])
        self.assertIn("Reapply stabilization to clip 1.", notes)

    def test_each_frame_shows_the_same_source_frame(self):
        film(self.movie, shake=1)
        rgb = self.root / "rgb.mov"  # vidstabtransform hands RGB on unmoved
        subprocess.run([media.ffmpeg(), "-v", "error", "-i", str(self.movie), "-c:v", "qtrle", "-pix_fmt", "rgb24", str(rgb)], check=True)
        (self.root / "numbered").mkdir()
        for k, f in enumerate(scene(shake=1)):
            cv2.imwrite(str(self.root / "numbered" / f"{k:03}.png"), cv2.cvtColor(f, cv2.COLOR_GRAY2BGRA))
        clip = {"source": str(self.movie)}
        numbered = {"sequence": {"pattern": str(self.root / "numbered" / "%03d.png"), "count": FRAMES, "fps": 30}}
        for fps, c in ((30, {**clip, "speed": 1.7}), (24, {**clip, "in": .4, "out": 1.1, "speed": .5}),
                       (30, {**clip, "in": .37, "out": 1.61, "speed": 2, "reverse": True}), (30, {"source": str(rgb)}),
                       (30, {**numbered, "in": .5, "out": 1.5})):
            with self.subTest(clip=c, fps=fps):
                shown = []
                for steady in (False, True):
                    render.render_timeline({"video": [{**c, "stabilize": steady}], "fps": fps}, self.out)
                    shown.append(numbers(self.out))
                self.assertGreater(len(set(shown[0])), 15)
                self.assertEqual(*shown)
                steadied = frames(self.out)
                self.assertLess(shake(corners(steadied, steadied[1:])), .5)

    def test_a_split_or_a_preview_changes_no_pixel(self):
        film(self.movie, shake=1, pan=1)
        clip = {"source": str(self.movie), "stabilize": True}
        whole = self.picture({**clip, "in": .2, "out": 1.8})
        np.testing.assert_array_equal(self.picture({**clip, "in": .2, "out": 1}, {**clip, "in": 1, "out": 1.8}), whole)
        render.render_timeline({"video": [{**clip, "in": .2, "out": 1.8}]}, self.root / "part.mov", preview_frames=[40, 44])
        np.testing.assert_array_equal(frames(self.root / "part.mov"), whole[40:44])

    def test_a_still_camera_is_left_alone(self):
        film(self.movie)
        clip = {"source": str(self.movie)}
        np.testing.assert_array_equal(self.picture({**clip, "stabilize": True}), self.picture(clip))

    def test_the_picture_always_covers_the_frame_and_a_cut_starts_afresh(self):
        rng, half = np.random.default_rng(3), np.array([W, H]) / 2
        moves = np.column_stack([np.arange(120), rng.normal(0, (.02, .02, .01), (120, 3)), np.ones(120)])
        for size in (.1, 1, 4):
            fix, zoom = stabilize.plan(moves * (1, size, size, size, 1), 15, W, H)
            for right, down, turn in fix:  # vidstabtransform moves the picture, turns it, then enlarges it
                c, s = np.cos(turn), np.sin(turn)
                for corner in half * [[1, 1], [1, -1]]:
                    seen = (1 - zoom) * corner @ [[c, -s], [s, c]]
                    self.assertTrue((np.abs(seen) + np.abs((right, down)) <= half).all(), (size, zoom))
        still_then_pan = np.zeros((120, 5))
        still_then_pan[:, 0], still_then_pan[61:, 1], still_then_pan[:, 4] = np.arange(120), .02, 1
        self.assertGreater(np.abs(stabilize.plan(still_then_pan, 15, W, H)[0]).max(), 1)  # one shot: the camera sets off
        still_then_pan[60] = 60, .4, -.3, .05, 0  # another shot starts: no corner agrees on a move
        np.testing.assert_allclose(stabilize.plan(still_then_pan, 15, W, H)[0], 0, atol=1e-6)
