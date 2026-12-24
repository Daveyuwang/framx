"""Steadied clips lose their shake and keep their course, and each output frame shows the source frame it showed before."""
import subprocess
from fractions import Fraction
from unittest import mock

import cv2
import numpy as np

from framx import crop_checks, export, follow, headless, media, render, stabilize, timeline
from tests.helpers import IsolatedTestCase

W, H, FRAMES = 320, 180, 60


def scene(shake=0.0, pan=0.0, count=FRAMES):
    """A textured scene from a camera that pans, shakes and rolls, by as much as `shake` says for all frames or for each. Eight cells
    at its centre spell the frame number."""
    rng = np.random.default_rng(7)
    tile = cv2.resize(rng.integers(20, 236, (H // 8, W // 4), np.uint8), (W * 2, H * 2), interpolation=cv2.INTER_CUBIC)
    moves = rng.normal(0, (1.5, 1.5, .004), (count, 3)).clip(-4, 4) * np.broadcast_to(shake, (3, count)).T
    for k, (dx, dy, roll) in enumerate(moves):
        view = tile.copy()
        for bit in range(8):
            x, y = W - 40 + 20 * (bit % 4), H - 20 + 20 * (bit // 4)
            view[y:y + 20, x:x + 20] = 255 * (k >> bit & 1)
        turn = np.array([[np.cos(roll), -np.sin(roll)], [np.sin(roll), np.cos(roll)]])
        shift = [W / 2 + dx, H / 2 + dy] - turn @ [W + pan * (k - count / 2), H]
        yield cv2.warpAffine(view, np.column_stack([turn, shift]), (W, H), flags=cv2.INTER_CUBIC)


def film(path, rate="30", **camera):
    subprocess.run([media.ffmpeg(), "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}", "-r", rate, "-i", "-",
                    "-c:v", "libx264", "-crf", "8", "-g", "25", "-pix_fmt", "yuv420p", str(path)],
                   input=b"".join(f.tobytes() for f in scene(**camera)), check=True)
    return path


def frames(path, pixels="gray"):
    raw = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", pixels, "-"])
    return np.frombuffer(raw, np.uint8).reshape(-1, H, W, *[3] * (pixels == "rgb24"))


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

    def picture(self, *clips, part=None, pixels="gray"):
        """Every frame of the edit, or those of a part of it, without loss."""
        out = self.root / "picture.mov"
        out.unlink(missing_ok=True)
        edit = {"video": list(clips)}
        render.render_timeline(edit, out, preview_frames=part or [0, timeline.normalize(edit)["frames"]])
        return frames(out, pixels)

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

    def test_other_kinds_of_footage_keep_their_colours_and_shape(self):
        film(self.movie, shake=1)
        tint, hlg = "format=gbrp,colorchannelmixer=gg=.7:bb=.4,format=", "setparams=colorspace=bt2020nc:color_primaries=bt2020:color_trc=arib-std-b67"
        kinds = {"rgb.mov": (tint + "rgb24", "qtrle"), "old.mp4": (tint + "yuv420p:color_spaces=smpte170m", "libx264"),
                 "narrow.mp4": (tint + "yuv420p:color_spaces=bt709,scale=240:180,setsar=4/3", "libx264"),
                 "hdr.mp4": (f"{tint}yuv420p10le:color_spaces=bt2020nc,{hlg}", "libsvtav1", "-preset", "12")}
        for name, (look, *encoder) in kinds.items():
            with self.subTest(name):
                source = str(self.root / name)
                subprocess.run([media.ffmpeg(), "-v", "error", "-i", str(self.movie), "-vf", look, "-c:v", *encoder, source],
                               check=True, capture_output=True)
                plain, steadied = (self.picture({"source": source, "stabilize": how}, pixels="rgb24") for how in (False, True))
                np.testing.assert_allclose(steadied.mean((0, 1, 2)), plain.mean((0, 1, 2)), rtol=.02)
                grey = steadied.mean(3).round().astype(np.uint8)
                self.assertLess(shake(corners(grey, grey[1:])), .3)

    def test_a_split_or_a_preview_changes_no_pixel(self):
        film(self.movie, shake=1, pan=1, count=120)
        clip = {"source": str(self.movie), "stabilize": True}
        whole = self.picture({**clip, "in": .2, "out": 3.8})
        np.testing.assert_array_equal(self.picture({**clip, "in": .2, "out": 1}, {**clip, "in": 1, "out": 3.8}), whole)
        for part in ([40, 44], [90, 100]):  # the second is so late in the shot that the render starts reading there
            np.testing.assert_array_equal(self.picture({**clip, "in": .2, "out": 3.8}, part=part), whole[slice(*part)])

    def test_a_frame_held_beside_a_steadied_shot_looks_as_it_does_there(self):
        film(self.movie, shake=1, pan=1, count=120)
        shot, held = {"source": str(self.movie), "stabilize": True}, lambda k: {"source": str(self.movie), "at": k / 30 + .015, "duration": .1}
        whole = self.picture({**shot, "in": .2, "out": 3.8})
        still = lambda k: [whole[k]] * 3  # the picture that the shot shows at its frame k, for the three frames of the hold
        first, rest = {**shot, "in": .2, "out": 2}, {**shot, "in": 2, "out": 3.8}
        early = {**shot, "in": .2, "out": 1.2}
        parts = self.picture(early), self.picture(rest)
        cases = {"where it is cut": ([first, held(60), rest], [*whole[:54], *still(54), *whole[54:]]),
                 "the start of a later part": ([early, held(60), rest], [*parts[0], *parts[1][[0, 0, 0]], *parts[1]]),
                 "twice": ([first, held(59), held(60), rest], [*whole[:54], *still(53), *still(54), *whole[54:]]),
                 "before and after": ([held(6), {**shot, "in": .2, "out": 3.8}, held(113)], [*still(0), *whole, *still(107)]),
                 "backwards": ([{**shot, "in": .2, "out": 3.8, "reverse": True}, held(6)], [*whole[::-1], *still(0)])}
        for name, (clips, expected) in cases.items():
            with self.subTest(name):
                np.testing.assert_array_equal(self.picture(*clips), expected)
        later = self.picture(first, held(75))  # half a second after the shot, as in a pause that was cut out
        self.assertGreater(np.ptp(corners(frames(self.movie)[75:76], later[-1:])[..., 0]), 5)  # enlarged as the shot is
        far = timeline.normalize({"video": [first, held(100), {"color": "#000000"}, held(60)]})["video"]
        self.assertEqual([bool(c.get("stabilize")) for c in far], [True, False, False, True])  # also elsewhere in the cut
        notes = export.notes_for(timeline.normalize({"video": [first, held(60), rest]}), None, [])
        self.assertEqual([x for x in notes if x.startswith("Reapply")], ["Reapply stabilization to clip 1.", "Reapply stabilization to clip 3."])

    def test_a_blurred_card_goes_on_from_the_steadied_picture(self):
        film(self.movie, shake=1, pan=1)
        shot, card = {"source": str(self.movie), "in": .2, "out": 1.2, "stabilize": True}, {"title": ".", "duration": .5, "background": "blur"}
        done = self.root / "steadied.mov"
        for before in ([shot], [shot, {"source": str(self.movie), "at": 1.18, "duration": .1}]):
            with self.subTest(clips=len(before)):
                after = self.picture(*before, card)[-1]
                self.picture(*before)
                (self.root / "picture.mov").replace(done)
                np.testing.assert_allclose(after, self.picture({"source": str(done)}, card)[-1], atol=2)

    def test_an_edit_that_draws_a_part_again_shows_what_a_whole_render_shows(self):
        """The camera's path is planned over the whole shot. Frames of it that are drawn again have to lie on that path too, and a
        shot whose path has changed has to be drawn again from end to end."""
        film(self.movie, shake=np.where(np.arange(300) < 100, 1, .4), count=300)  # the first seconds set the size of the picture
        shot, card = {"source": str(self.movie), "stabilize": True}, {"color": "#f0f0f0", "duration": 2}
        line = {"text": "First", "start": 9, "end": 9.5}
        cut = {"captions": False, "video": [shot, card], "overlays": [line]}
        words = {**cut, "overlays": [{**line, "text": "Second"}]}
        cases = {"a line of text": (words, 50),  # x264 puts a keyframe at 250
                 "the card after it": ({**cut, "video": [shot, {**card, "color": "#d0c0b0"}]}, 60),
                 "a shorter shot": ({**cut, "video": [{**shot, "out": 9.8}, card]}, 294)}
        for name, (edit, new) in cases.items():
            with self.subTest(name):
                render.render_timeline(cut, self.out)
                self.assertEqual(render.render_timeline(edit, self.out)["encoded"], new)
                whole = self.root / f"{new}.mp4"
                self.assertIsNone(render.render_timeline(edit, whole).get("encoded"))
                ours, fresh = frames(self.out), frames(whole)
                self.assertEqual(numbers(self.out), numbers(whole))
                self.assertLess(np.abs(ours.astype(int) - fresh).mean(axis=(1, 2)).max(), 3)  # as they come from two encodes
                self.assertLess(np.abs(corners(fresh[:290], ours)).max(), .2)
        with mock.patch.object(stabilize, "VERSION", 0):  # a path that another version of framx planned
            render.render_timeline(cut, self.out)
        self.assertEqual(render.render_timeline(words, self.out)["encoded"], 300)

    def test_a_crop_that_follows_someone_is_planned_on_the_steadied_picture(self):
        film(self.movie, shake=1, pan=1)
        shot, seen = {"source": str(self.movie), "in": .2, "stabilize": True}, []

        def look(_, paths, cancel=None):
            seen.extend(cv2.resize(cv2.imread(path, 0), (W, H), interpolation=cv2.INTER_AREA) for path in paths)
            return ["{}"] * len(paths)
        clip = timeline.normalize({"video": [shot]})["video"][0]
        with mock.patch.object(follow, "ask", side_effect=look), mock.patch.object(follow, "tool"):
            follow.subjects(self.movie, clip["in"], clip["out"], own=follow.own(clip))
        shown = self.picture(shot)
        self.assertGreater(len(seen), 5)
        for k, view in enumerate(seen):  # one of the frames up to the next look
            now = shown[int(k * 30 / follow.FPS):int((k + 1) * 30 / follow.FPS)]
            self.assertLess(min(np.abs(corners(now, [view] * len(now))).max((1, 2))), .3)
        still, camera = {"source": str(self.movie), "at": 1.01, "duration": .5}, {"camera": {"from": [.5, .5, 1.2], "to": [.5, .5, 1.2]}}
        held, looks = timeline.normalize({"video": [shot, {**still, **camera}]})["video"][1], len(seen)
        with mock.patch.object(follow, "ask", side_effect=look), mock.patch.object(follow, "tool"):
            crop_checks.camera_looks(held, Fraction(30))
        self.assertLess(np.abs(corners(self.picture(shot, still)[-1:], seen[looks:])).max(), .3)  # the first is what it looks for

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
