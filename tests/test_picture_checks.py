"""Tests for the check of the picture itself: one that stands still, frames that are missing, transparency drawn opaque, and
what is only measured."""
import os
import subprocess
from pathlib import Path

from framx import capcheck, captioning, lessons, media, ocr, picture_checks, render
from framx.ocr import band_top, ocr_events, ocr_lines
from tests.helpers import EMPTY_BOX, IsolatedTestCase, ass, make_video, rework


class TestStillPicture(IsolatedTestCase):
    """The check that the picture moves: a voice over one card with only the captions changing is NOT READY; footage,
    a small inset that moves, a waveform and slides that change are not."""

    def picture(self, name: str, seconds: float, vf: str = "null", color: str = "0x1f2b40", captions: bool = True,
                inset: bool = False) -> Path:
        """A 640x360 picture with a line of captions low in the frame that changes every 1.5 s, drawn with `vf`; with
        `inset`, a 12-pixel square moves inside a small box in the lower left, as a speaker's inset on a slide."""
        path = self.media_dir / name
        script = self.root / f"{name}.ass"
        ts = lambda t: f"0:{int(t // 60):02d}:{t % 60:05.2f}"
        words = ["the first part", "and then the next", "what we found", "why it matters", "where it goes"]
        script.write_text(ass(640, 360, [f"Dialogue: 0,{ts(1.5 * k)},{ts(1.5 * k + 1.4)},Caption,,0,0,0,,{words[k % 5]}"
                                         for k in range(int(seconds / 1.5))] if captions else []))
        moving = ("[0:v]drawbox=x=20:y=250:w=60:h=60:color=0x8899aa:t=fill[p];"
                  "[p][1:v]overlay=x='24+20*abs(sin(t*3))':y='260+10*abs(cos(t*2))'[q];[q]") if inset else "[0:v]"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={color}:s=640x360:r=30:d={seconds}",
                        "-f", "lavfi", "-i", f"color=c=white:s=12x12:r=30:d={seconds}", "-filter_complex",
                        f"{moving}{vf},subtitles=filename={script.name}:fontsdir={captioning.FONTS}[v]", "-map", "[v]",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(path)], check=True, cwd=self.root)
        return path

    def check(self, video: Path, rec=None) -> tuple[list, list]:
        """still_picture as check_video runs it, with the caption lines OCR reads in the lower part of the frame."""
        top = band_top(rec)
        return picture_checks.still_picture(video, rec, {"caption_boxes": ocr.caption_boxes(ocr_events(ocr_lines(video, top=top)), top)})

    def test_one_card_under_changing_captions_stands_still(self):
        problems, details = self.check(self.picture("card.mp4", 12))
        self.assertEqual([p["title"] for p in problems], ["Picture stands still"])
        self.assertIn("waveform", problems[0]["detail"])
        self.assertNotIn("zoom", problems[0]["detail"])
        self.assertEqual(lessons.kind(problems[0]["detail"]), "still_picture")
        self.assertGreaterEqual(problems[0]["end"] - problems[0]["at"], 11)
        self.assertIn("picture still", details[0])
        # the agent's own caption_file is read over the whole frame (caption_box [0, 1]): measured from what OCR reads
        problems, _ = self.check(self.picture("own.mp4", 12), {"caption_box": [0.0, 1.0]})
        self.assertEqual([p["title"] for p in problems], ["Picture stands still"])
        # framx's own caption band, from its record, is left out the same way
        problems, _ = picture_checks.still_picture(self.picture("band.mp4", 12), {"caption_box": [0.8, 0.95]}, {})
        self.assertEqual([p["title"] for p in problems], ["Picture stands still"])

    def test_footage_a_small_inset_and_changing_slides_do_not(self):
        self.assertEqual(self.check(make_video(self.media_dir / "moving.mp4", duration=12.0)), ([], []))
        self.assertEqual(self.check(self.picture("inset.mp4", 12, inset=True)), ([], []))
        # three slides of 12 s, each a new picture: still stretches are measured, none is a problem
        slides = [self.picture(f"slide{k}.mp4", 12, f"drawbox=x={40 + 180 * k}:y=40:w=200:h=150:color=white:t=fill", c, captions=False)
                  for k, c in enumerate(("0x1f2b40", "0x402b1f", "0x1f4030"))]
        talk = self.media_dir / "slides.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", *sum((["-i", str(v)] for v in slides), []), "-filter_complex",
                        "concat=n=3:v=1:a=0", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(talk)], check=True)
        problems, details = picture_checks.still_picture(talk, None, {})
        self.assertEqual(problems, [])
        self.assertIn("at 0.0-11.5, 12.0-23.5, 24.0-35.5 s, the longest 11.5 s of 36.0 s", details[0])

    def test_still_stretches_break_at_a_new_picture_or_movement_not_at_a_swapped_label(self):
        still, label, cut = (0.0, 0.0), (5.0, 0.01), (40.0, 0.6)
        pairs = [still] * 20 + [label] * 3 + [still] * 20 + [cut] + [still] * 6 + [label] * 4 + [still] * 5
        change, area = zip(*pairs)
        self.assertEqual(picture_checks.still_spans(change, area), [(0.0, 21.5), (22.0, 25.0), (27.0, 29.5)])
        self.assertEqual(picture_checks.still_spans([0.4] * 6, [0.0] * 6), [(0.0, 3.0)])  # under MOVES: noise, not movement
        self.assertEqual(picture_checks.still_spans([], []), [])


class TestPictureChecks(IsolatedTestCase):
    """Frames a change after the render dropped and an overlay's transparent ground drawn opaque by one are problems;
    a single colour, flicker, low text contrast and an opaque overlay on a flat ground are measured, with where."""

    def footage(self, name="footage.mp4", seconds=3, vf="null") -> Path:
        path = self.media_dir / name
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=640x360:r=30:d={seconds}",
                        "-vf", vf, "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(path)], check=True)
        return path

    def picture_checks(self, out: Path) -> tuple[list, list]:
        rec = capcheck._load_record(render.record_path(out), out.stat().st_mtime_ns)
        return picture_checks.picture_problems(out, rec, {"caption_boxes": []})

    def test_frames_a_change_dropped_make_the_render_not_ready(self):
        from framx import review
        tl = {"size": "640x360", "fps": 30, "captions": False, "video": [{"source": str(self.footage()), "in": 0, "out": 2}]}
        out = self.root / "clip.mp4"
        render.render_timeline(tl, out)
        self.assertEqual(self.picture_checks(out)[0], [])
        rework(out, "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30", "-c:a", "copy")  # every frame kept
        review.adopt(out, "made it smaller")
        self.assertEqual(self.picture_checks(out)[0], [])
        rework(out, "-t", "1.9", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "copy")  # within the length adopt allows
        review.adopt(out, "trimmed the end")
        problems, _ = self.picture_checks(out)
        self.assertEqual([p["title"] for p in problems], ["Frames missing"])
        self.assertIn("the file has 57 of the 60 frames framx rendered, missing at 1.90-2.00 s", problems[0]["detail"])
        self.assertEqual(lessons.kind(problems[0]["detail"]), "frames_missing")

    def test_an_overlays_transparent_ground_drawn_opaque_is_not_ready_and_a_grade_is_not(self):
        from PIL import Image, ImageDraw

        from framx import review
        badge = self.media_dir / "badge.png"
        im = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
        ImageDraw.Draw(im).ellipse((50, 50, 150, 150), fill=(240, 60, 50, 255))
        im.save(badge)
        flat = Image.new("RGB", im.size, (0, 0, 0))
        flat.paste(im, mask=im.split()[3])
        flat.save(self.media_dir / "flat.png")
        footage = self.footage()
        tl = lambda image: {"size": "640x360", "fps": 30, "captions": False,
                            "video": [{"source": str(footage), "in": 0, "out": 2}],
                            "overlays": [{"image": str(image), "box": [0.5, 0.1, 0.45, 0.8], "start": 0.2, "end": 1.8}]}
        graded, out, side = self.root / "graded.mp4", self.root / "clip.mp4", self.root / "side.mp4"
        render.render_timeline(tl(badge), graded)
        rework(graded, "-vf", "eq=contrast=1.2:saturation=0.5", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "copy")
        review.adopt(graded, "a grade")
        problems, lines = self.picture_checks(graded)
        self.assertEqual(problems, [])
        self.assertTrue(any(x.startswith("transparency: overlay 1 (badge.png) compared with the render in 3 frames") for x in lines))
        render.render_timeline(tl(badge), out)
        render.render_timeline(tl(self.media_dir / "flat.png"), side)
        out.write_bytes(side.read_bytes() + EMPTY_BOX)  # the badge composited again without its transparency
        review.adopt(out, "composited the badge again")
        problems, _ = self.picture_checks(out)
        self.assertEqual([p["title"] for p in problems], ["Transparent region drawn opaque"])
        self.assertIn("overlay 1 (badge.png) is drawn opaque where its picture is transparent", problems[0]["detail"])
        self.assertIn("the file shows black there", problems[0]["detail"])
        self.assertEqual((problems[0]["at"], problems[0]["end"]), (0.2, 1.8))
        self.assertEqual(lessons.kind(problems[0]["detail"]), "transparency_lost")

    def test_a_prores_4444_overlay_is_compared_too(self):
        # ProRes 4444 decodes with 12-bit alpha; its transparent ground must still be found
        from PIL import Image, ImageDraw

        from framx import review
        im = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
        ImageDraw.Draw(im).ellipse((50, 50, 150, 150), fill=(240, 60, 50, 255))
        im.save(self.media_dir / "badge.png")
        clips = {}
        for name, codec in (("badge.mov", ("4444", "yuva444p10le")), ("flat.mov", ("3", "yuv422p10le"))):  # flat: black ground
            clips[name] = self.media_dir / name
            subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-loop", "1", "-framerate", "30", "-i",
                            str(self.media_dir / "badge.png"), "-t", "2", "-c:v", "prores_ks", "-profile:v", codec[0],
                            "-pix_fmt", codec[1], str(clips[name])], check=True)
        footage = self.footage()
        tl = lambda source: {"size": "640x360", "fps": 30, "captions": False,
                             "video": [{"source": str(footage), "in": 0, "out": 2}],
                             "overlays": [{"source": str(source), "box": [0.5, 0.1, 0.45, 0.8], "start": 0.2, "end": 1.8}]}
        out, side = self.root / "clip.mp4", self.root / "side.mp4"
        render.render_timeline(tl(clips["badge.mov"]), out)
        render.render_timeline(tl(clips["flat.mov"]), side)
        out.write_bytes(side.read_bytes() + EMPTY_BOX)
        review.adopt(out, "composited the badge again")
        problems, _ = self.picture_checks(out)
        self.assertEqual([lessons.kind(p["detail"]) for p in problems], ["transparency_lost"])

    def test_a_sequence_changed_after_the_render_is_named_by_its_pattern(self):
        # a numbered sequence has no file of its own: it counts as changed when one of its frames is newer or gone
        from PIL import Image

        from framx import review

        def frames(name, mode):
            seq = {"pattern": str(self.media_dir / name), "start_number": 1, "count": 6, "fps": 12}
            for i in range(1, 7):
                Image.new(mode, (64, 48), (40 * i, 120, 60, 160)[:len(mode)]).save(seq["pattern"] % i)
            return seq

        clip, badge = frames("frame-%04d.png", "RGB"), frames("badge-%02d.png", "RGBA")
        out = self.root / "clip.mp4"
        render.render_timeline({"size": "64x48", "fps": 12, "captions": False, "video": [{"sequence": clip}],
                                "overlays": [{"sequence": badge, "box": [0.5, 0.5, 0.4, 0.4]}]}, out)
        rec = review.record(out)
        changed = lambda: picture_checks.changed_since(rec["timeline"], rec["rendered_at"])
        self.assertIsNone(changed())
        for seq, k in ((clip, 3), (badge, 6)):
            path, name = Path(seq["pattern"] % k), Path(seq["pattern"]).name
            data, st = path.read_bytes(), path.stat()
            os.utime(path, (rec["rendered_at"] + 1, rec["rendered_at"] + 1))  # rewritten after the render
            self.assertEqual(changed(), name)
            path.unlink()
            self.assertEqual(changed(), name)
            path.write_bytes(data)
            os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
            self.assertIsNone(changed())

    def test_measurements_say_where(self):
        video = self.footage("bad.mp4", 4, "drawbox=c=black:t=fill:enable='gte(t,1)*lt(t,2)',"
                                           "eq=brightness=0.08:enable='between(t,2.5,3.5)*mod(n,2)'")
        s = picture_checks.scan(video, (160, 92), capcheck.np.ones((92, 160), bool))
        self.assertEqual(len(s["times"]), 120)
        self.assertEqual(picture_checks.blank_spans(s, None), ["black for 1.0 s at 1.00-2.00 s"])
        # from the frame before the first brightened one to the frame after the last
        self.assertEqual(picture_checks.flicker_spans(s), ["2.47-3.57 s (32 changes of 17 levels on average)"])

        from PIL import Image
        logo = self.media_dir / "logo.png"
        im = Image.new("RGB", (200, 100), (255, 255, 255))  # a logo saved on a white ground, without transparency
        im.paste((30, 80, 200), (40, 30, 160, 70))
        im.save(logo)
        out = self.root / "clip.mp4"
        render.render_timeline({"size": "640x360", "fps": 30, "captions": False,
                                "video": [{"source": str(self.footage("bright.mp4", 3, "eq=brightness=0.45:contrast=0.5")),
                                           "in": 0, "out": 3}],
                                "overlays": [{"text": "Summer sale", "start": 0.5, "end": 2.5, "size": 0.1},
                                             {"text": "Last days", "position": [0.5, 0.8], "opacity": 0.5, "start": 0.5,
                                              "end": 2.5, "size": 0.1},
                                             {"image": str(logo), "box": [0.7, 0.05, 0.25, 0.25], "start": 1, "end": 2}]}, out)
        problems, lines = self.picture_checks(out)
        self.assertEqual(problems, [])
        contrast = next(x for x in lines if x.startswith("text contrast"))
        # white letters on a light picture stay readable inside framx's black outline; at half opacity both fade
        self.assertRegex(contrast, r"'Summer sale' \d+\.\d:1 at 0\.50-2\.50 s; ")
        self.assertRegex(contrast, r"'Last days' [12]\.\d:1 at 0\.50-2\.50 s, too low")
        ground = next(x for x in lines if x.startswith("opaque overlay with a flat border"))
        self.assertIn("overlay 3 (logo.png) at 1.00-2.00 s sits on a flat white ground", ground)
