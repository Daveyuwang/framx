"""Overlays that move, sit above the captions, loop and change speed, rendered by the bundled FFmpeg and checked on
decoded frames, and the render's note on an opaque overlay that sits on a flat ground."""
import itertools
import json
import subprocess
import threading

import numpy as np
from PIL import Image

from framx import media, render, review, timeline
from tests.helpers import IsolatedTestCase, ass, make_video

MOVE = {"from": [0.05, 0.1, 0.3, 0.3], "to": [0.5, 0.4, 0.4, 0.5], "during": [0.5, 1.2], "ease": "ease_out"}


class TestOverlayMotion(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.tl = {"size": "192x108", "fps": 10, "video": [{"color": "#26384d", "duration": 1}, {"color": "#c1cad4", "duration": 1}]}
        self.made = itertools.count()

    def frames(self, name, overlays, bounds=(0, 20), fmt="yuv420p", **tl):
        """Frames `bounds` of the timeline with these overlays, from a lossless range preview."""
        path = self.root / f"{name}-{next(self.made)}.mov"  # a range preview writes a new file
        render.render_timeline({**self.tl, **tl, "overlays": overlays}, path, preview_frames=bounds)
        raw = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(path), "-an", "-f", "rawvideo", "-pix_fmt", fmt, "-"])
        w, h = (int(x) for x in tl.get("size", self.tl["size"]).split("x"))
        count = bounds[1] - bounds[0]
        return np.frombuffer(raw, np.uint8).reshape(count, h, w, 3) if fmt == "rgb24" else np.frombuffer(raw, np.uint8).reshape(count, -1)

    def sequence(self, name, frames, alpha=True):
        """A numbered PNG sequence at 10 fps from a list of pixel arrays."""
        folder = self.media_dir / name
        folder.mkdir()
        for k, px in enumerate(frames):
            Image.fromarray(px).save(folder / f"f-{k:04d}.png")
        return {"pattern": str(folder / "f-%04d.png"), "count": len(frames), "fps": 10}

    def video(self, name, source, seconds, then=""):
        """An opaque H.264 video at 10 fps, lossless and with B-frames, from an ffmpeg lavfi source and filters."""
        path = self.media_dir / f"{name}.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"{source}:r=10:d={seconds}{then}", "-c:v", "libx264",
                        "-qp", "0", "-g", "5", "-bf", "2", "-pix_fmt", "yuv420p", str(path)], check=True)
        return str(path)

    def test_a_moving_box_starts_and_ends_on_the_static_boxes_and_previews_match(self):
        rng = np.random.default_rng(1)
        pictures = []
        for k in range(20):  # a colour of its own on each frame and a graded matte
            px = np.zeros((30, 40, 4), np.uint8)
            px[..., :3] = rng.integers(0, 256, 3)
            px[..., 3] = np.clip(np.linspace(-50, 300, 40)[None, :] + 5 * k, 0, 255)
            pictures.append(px)
        seq = self.sequence("ink", pictures)
        clip = self.video("bars", "testsrc2=s=64x48", 2)
        slide = {**MOVE, "to": [0.5, 0.4, 0.3, 0.3]}  # the same size: only the place changes
        for name, base, move in [("alpha sequence, normal", {"sequence": seq}, MOVE),
                                 ("alpha sequence, screen", {"sequence": seq, "blend": "screen"}, slide),
                                 ("opaque video", {"source": clip}, MOVE)]:
            with self.subTest(name):
                base = {**base, "start": 0.2, "end": 1.8}
                moving = self.frames("moving", [{**base, "box": move}])
                first = self.frames("from", [{**base, "box": move["from"]}])
                last = self.frames("to", [{**base, "box": move["to"]}])
                # t0 is frame 5 and the move's last frame is 11 (during [0.5, 1.2) at 10 fps)
                np.testing.assert_array_equal(moving[:6], first[:6])
                np.testing.assert_array_equal(moving[11:], last[11:])
                for k in range(6, 10):
                    self.assertTrue((moving[k] != first[k]).any() and (moving[k] != last[k]).any(), f"frame {k} is between")
                for lo, hi in ((6, 10), (9, 14), (13, 18)):  # inside the move, over its end, after it
                    np.testing.assert_array_equal(self.frames(f"preview-{lo}", [{**base, "box": move}], (lo, hi)), moving[lo:hi])

    def test_the_box_follows_its_easing_curve(self):
        red = self.media_dir / "red.png"
        Image.fromarray(np.full((48, 64, 3), [220, 30, 30], np.uint8)).save(red)
        tl = {"size": "384x96", "video": [{"color": "#203040", "duration": 3}]}
        for ease, curve in [("linear", lambda p: p), ("ease_out", lambda p: 1 - (1 - p) ** 3),
                            ("ease_in_out", lambda p: 4 * p ** 3 if p < 0.5 else 1 - (2 - 2 * p) ** 3 / 2)]:
            with self.subTest(ease):
                # 256 pixels to the right over frames 10 to 18: a quarter of the move is two frames
                box = {"from": [16 / 384, 0.25, 64 / 384, 0.5], "to": [272 / 384, 0.25, 64 / 384, 0.5], "ease": ease, "during": [1.0, 1.9]}
                got = self.frames(ease, [{"image": str(red), "box": box}], (10, 19), "rgb24", **tl)
                for k, p in [(0, 0), (2, 0.25), (4, 0.5), (6, 0.75), (8, 1)]:
                    mask = (got[k, :, :, 0] > 150) & (got[k, :, :, 1] < 90)
                    centre = np.nonzero(mask)[1].mean()
                    self.assertLessEqual(abs(centre - (16 + 31.5 + 256 * curve(p))), 1, f"{ease} at {p:.3f} of the move")

    def test_a_box_that_changes_on_more_than_98_frames_renders_each_frame_at_its_box(self):
        card = np.full((36, 64, 4), 255, np.uint8)  # a white ground round a red block, then the block alone
        card[9:27, 16:48, :3] = [220, 30, 30]
        Image.fromarray(card[..., :3]).save(self.media_dir / "card.png")
        card[..., 3] = 0
        card[9:27, 16:48, 3] = 255
        Image.fromarray(card).save(self.media_dir / "block.png")
        tl = {"size": "320x96", "fps": 30, "video": [{"color": "#26384d", "duration": 5}]}
        slide = {"from": [0, 0.25, 0.2, 0.375], "to": [0.75, 0.25, 0.2, 0.375], "during": [0.5, 4.5]}  # 240 px in 120 frames
        grow = {"from": [0, 0, 0.1, 0.1875], "to": [0.45, 0.25, 0.55, 0.75], "during": [0.5, 4.5]}  # 32 to 176 px wide
        for name, picture, move, changing in [("opaque, sliding", "card.png", slide, 0), ("opaque, growing", "card.png", grow, 2),
                                              ("alpha, growing", "block.png", grow, 2)]:
            with self.subTest(name):
                o = {"image": str(self.media_dir / picture), "start": 0, "end": 5, "box": move}
                n = timeline.normalize({**self.tl, **tl, "overlays": [o]})
                at = lambda f: timeline.box_at(n["overlays"][0], f, timeline.rate(n))
                boxes = [[round(v * s) for v, s in zip(at(f), (320, 96, 320, 96))] for f in range(150)]
                self.assertGreater(len({b[changing] for b in boxes}), 98)
                moving = self.frames(name, [o], (0, 150), **tl)
                if changing == 0:  # the white ground's top left is the box's, on even pixels as 4:2:0 places it
                    for f in range(150):
                        rows, cols = np.nonzero(moving[f, :320 * 96].reshape(96, 320) > 150)
                        self.assertEqual((cols.min(), rows.min()), (boxes[f][0] // 2 * 2, boxes[f][1] // 2 * 2), f"frame {f}")
                for f in (10, 70, 120, 134, 140):  # before the move, inside it past its 98th change, its last frame, after it
                    still = self.frames(f"{name} at {f}", [{**o, "box": at(f)}], (f, f + 1), **tl)
                    np.testing.assert_array_equal(moving[f], still[0], f"frame {f}")
                np.testing.assert_array_equal(self.frames(f"{name} preview", [o], (100, 125), **tl), moving[100:125])

    def test_above_captions_draws_over_the_words(self):
        red = self.media_dir / "red.png"
        Image.fromarray(np.full((48, 64, 3), [220, 30, 30], np.uint8)).save(red)
        script = self.root / "own.ass"
        script.write_text(ass(192, 108, [r"Dialogue: 0,0:00:00.00,0:00:02.00,Glow,,0,0,0,,{\an7\pos(0,0)\p1\c&H30DC1E&}m 0 0 l 192 0 192 108 0 108"]))
        words = [("framx text", {"overlays": [{"text": "MMMM", "size": 0.3, "color": "#1EDC30", "background": "#1EDC30"}]}),
                 ("caption file", {"caption_file": str(script)})]
        for name, extra in words:
            for above in (False, True):
                with self.subTest(name, above=above):
                    picture = {"image": str(red), "box": [0.4, 0.4, 0.2, 0.2], **({"above_captions": True} if above else {})}
                    got = self.frames(f"{name}-{above}", [*extra.get("overlays", []), picture], (5, 6), "rgb24",
                                      **{k: v for k, v in extra.items() if k != "overlays"})
                    r, g, _ = got[0, 54, 96].astype(int)
                    self.assertEqual((r > 150, g > 150), (above, not above), f"pixel {got[0, 54, 96]}")

    def test_loops_and_speeds_show_the_source_frame_each_output_frame_asks_for(self):
        levels = [24 + 28 * k for k in range(8)]  # frame k of the sequence is a flat grey of levels[k]
        seq = self.sequence("grey", [np.full((16, 16), v, np.uint8) for v in levels], alpha=False)
        tl = {"size": "64x48"}

        def shown(got):
            return [int(np.argmin([abs(int(f[24, 32, 1]) - v) for v in levels])) for f in got]
        cases = [  # overlay, frames, the source frame each shows
            ({"in": 0.2, "loop": True}, (0, 20), [2 + j % 6 for j in range(20)]),
            ({"in": 0.2, "loop": True}, (9, 17), [2 + j % 6 for j in range(9, 17)]),  # a preview after the first loop
            ({"loop": True, "speed": 0.5}, (0, 20), [j // 2 % 8 for j in range(20)]),
            ({"in": 0.1, "loop": True, "speed": 2}, (0, 20), [1 + 2 * j % 7 for j in range(20)]),
            ({"in": 0.1, "loop": True, "speed": 2}, (5, 12), [1 + 2 * j % 7 for j in range(5, 12)]),
            ({"speed": 0.5}, (0, 16), [j // 2 for j in range(16)]),
            ({"speed": 2}, (0, 4), [0, 2, 4, 6]),
        ]
        for extra, bounds, want in cases:
            with self.subTest(**extra, bounds=bounds):
                o = {"sequence": seq, "box": [0, 0, 1, 1], "start": 0, "end": 2, **extra}
                self.assertEqual(shown(self.frames("grey", [o], bounds, "rgb24", **tl)), want)
        n = timeline.normalize({**self.tl, "overlays": [{"sequence": seq, "speed": 2}, {"sequence": seq, "loop": True, "end": 0.5}]})
        self.assertEqual(n["overlays"][0]["end"], 0.4)  # eight frames at twice their rate
        self.assertNotIn("loop", n["overlays"][1])  # it ends before the sequence does

    def test_a_video_loops_from_its_in_point(self):
        levels = [24 + 20 * k for k in range(10)]
        clip = self.video("grey", "color=black:s=64x48", 1, ",format=gray,geq=lum='24+20*N'")  # frame k a flat grey of levels[k]

        def shown(got):
            return [int(np.argmin([abs(int(f[24, 32, 1]) - v) for v in levels])) for f in got]
        for extra, bounds, want in [({"loop": True}, (0, 20), [j % 10 for j in range(20)]),
                                    ({"in": 0.3, "loop": True}, (0, 20), [3 + j % 7 for j in range(20)]),  # 0.3 s is inside a group of pictures
                                    ({"in": 0.3, "loop": True, "speed": 2}, (9, 17), [3 + 2 * j % 7 for j in range(9, 17)]),
                                    ({"loop": True, "speed": 2}, (0, 20), [2 * j % 10 for j in range(20)])]:
            with self.subTest(**extra, bounds=bounds):
                o = {"source": clip, "box": [0, 0, 1, 1], "start": 0, "end": 2, **extra}
                self.assertEqual(shown(self.frames("video", [o], bounds, "rgb24", size="64x48")), want)

    def test_review_keeps_the_four_fields_and_wrong_ones_are_named(self):
        seq = self.sequence("ink", [np.full((30, 40, 4), [200, 40, 90, 255], np.uint8)] * 4)
        overlay = {"sequence": seq, "start": 0.2, "end": 1.8, "box": MOVE, "above_captions": True, "loop": True, "speed": 0.5}
        out = self.root / "edit.mp4"
        render.render_timeline({**self.tl, "overlays": [overlay]}, out)
        state = review.state(str(out))
        self.assertEqual(state["overlays"][0]["box"], MOVE["from"])  # the app shows the box where the move starts
        review.save(str(out), {"settings": state["settings"], "clips": [{"i": 0}, {"i": 1}],
                               "overlays": [{"i": 0, "start": 0.2, "end": 1.6}]}, threading.Lock())  # as the editor saves it
        rec = json.loads(render.record_path(out).read_text())
        self.assertEqual(rec["request"]["overlays"][0], {**overlay, "end": 1.6})
        moved = rec["timeline"]["overlays"][0]
        self.assertEqual((moved["move"], moved["above_captions"], moved["loop"], moved["speed"]),
                         ({"to": MOVE["to"], "ease": "ease_out", "during": MOVE["during"]}, True, True, 0.5))
        # Moved as a whole, the overlay takes its move along. Its trimmed end above left that alone.
        review.save(str(out), {"settings": state["settings"], "clips": [{"i": 0}, {"i": 1}],
                               "overlays": [{"i": 0, "start": 0.4, "end": 1.8}]}, threading.Lock())
        moved = json.loads(render.record_path(out).read_text())["timeline"]["overlays"][0]["move"]
        self.assertEqual(moved["during"], [round(t + 0.2, 6) for t in MOVE["during"]])
        # In Studio it follows a shot that moves and is trimmed. It arrives as long after its start, or leaves as long before
        # its end, as it did.
        for during, start, end, want in [([2.2, 2.7], .2, 2.4, [.2, .7]), ([4, 4.8], .2, 2.4, [1.6, 2.4]),
                                         ([2.2, 4.8], 0, 2, [0, 2.6]), ([2.2, 2.7], 2.2, 4, [2.2, 2.7]),
                                         ([2, 2.7], 0, 1, [0, .7])]:
            with self.subTest(during=during, end=end):
                rec = {"request": {"overlays": [{"box": {**MOVE, "during": during}, "start": 2.2, "end": 4.8}]},
                       "timeline": {"overlays": [{"start": 2.2, "end": 4.8}]}}
                self.assertEqual(review._edited_overlay(rec, {"i": 0, "start": start, "end": end})["box"]["during"], want)
        talk = make_video(self.media_dir / "talk.mp4", duration=1.0, size="64x48")
        for wrong, message in [({"source": str(talk), "loop": True, "mute": False}, "set \"mute\": true and put its sound on an audio track"),
                               ({"image": str(self.media_dir / "ink" / "f-0000.png"), "speed": 2}, "loop and speed apply to video"),
                               ({"source": str(talk), "in": 1.0, "loop": True}, "less than a frame of the source to loop"),
                               ({"text": "hi", "above_captions": True}, "apply to image, video and sequence overlays"),
                               ({"sequence": seq, "fit": "cover", "box": MOVE}, "fit cover keeps one box size"),
                               ({"sequence": seq, "box": {**MOVE, "during": [1, 1.1]}}, "must last at least two frames"),
                               ({"sequence": seq, "box": {**MOVE, "ease": "bounce"}}, "box ease"),
                               ({"sequence": seq, "box": {"from": MOVE["from"]}}, "a moving box is")]:
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                timeline.normalize({**self.tl, "overlays": [wrong]})

    def test_a_render_notes_an_opaque_overlay_on_a_flat_ground(self):
        card = np.full((36, 64, 3), 255, np.uint8)  # a red block on white, saved without transparency
        card[9:27, 16:48] = [220, 30, 30]
        Image.fromarray(card).save(self.media_dir / "card.png")
        Image.fromarray(np.dstack([card, np.where((card == 255).all(axis=2), 0, 255).astype(np.uint8)])).save(self.media_dir / "cut.png")
        Image.fromarray(np.random.default_rng(2).integers(0, 256, (36, 64, 3), np.uint8)).save(self.media_dir / "photo.png")
        flat = "opaque overlay with a flat border, no blend and no key: overlay 1 (card.png) at 0.20-1.80 s sits on a flat white ground"
        for name, extra, said in [("opaque", {}, True), ("with alpha", {"image": str(self.media_dir / "cut.png")}, False),
                                  ("blended", {"blend": "screen"}, False), ("keyed", {"filters": "colorkey=white:0.1"}, False),
                                  ("no flat border", {"image": str(self.media_dir / "photo.png")}, False)]:
            with self.subTest(name):
                o = {"image": str(self.media_dir / "card.png"), "start": 0.2, "end": 1.8, "box": [0.1, 0.1, 0.4, 0.4], **extra}
                notes = render.render_timeline({**self.tl, "overlays": [o]}, self.root / f"{name}.mp4", dry_run=True)["notes"]
                self.assertEqual([x.startswith(flat) for x in notes if "flat border" in x], [True] if said else [])
