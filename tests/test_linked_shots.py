"""Linked shots from a 3D or graphics project: .made.json shot block, validation, normalize and status."""
import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from unittest import mock

from PIL import Image

from framx import capcheck, checks, export, generate, lessons, media, picture_checks, records, render, review, server, timeline
from tests.helpers import IsolatedTestCase, make_music, make_video


class TestLinkedShots(IsolatedTestCase):

    def make_seq(self, rel_dir: str, name: str = "street-%04d.png", *, count: int = 24,
                 start_number: int = 0, fps: str = "24", size: tuple[int, int] = (64, 36),
                 alpha: bool = False) -> dict:
        folder = self.root / rel_dir
        folder.mkdir(parents=True, exist_ok=True)
        pattern = str(folder / name)
        mode = "RGBA" if alpha else "RGB"
        for i in range(count):
            colour = (20 + i * 5, 90, 140, 200) if alpha else (20 + i * 5, 90, 140)
            Image.new(mode, size, colour).save(pattern % (start_number + i))
        return {"pattern": pattern, "start_number": start_number, "count": count, "fps": fps}

    def write_made(self, pattern_or_file: str, data: dict) -> Path:
        path = records.made_path(pattern_or_file)
        path.write_text(json.dumps(data, indent=2))
        return path

    def stamp(self, path: Path) -> list[int]:
        st = path.stat()
        return [st.st_size, st.st_mtime_ns]

    def base_shot(self, *, stage: str = "final", frames: list[int] | None = None, fps: str = "24",
                  size: list[int] | None = None, alpha: bool = False, **extra) -> dict:
        shot = {
            "id": "courtyard",
            "take": "v1",
            "stage": stage,
            "frames": [0, 24] if frames is None else frames,
            "fps": fps,
            "size": [64, 36] if size is None else size,
            "alpha": alpha,
        }
        shot.update(extra)
        return shot

    def test_timeline_and_records_do_not_import_httpx_and_generate_reexports(self):
        code = "import sys; from framx import records, timeline; print('httpx' in sys.modules)"
        out = subprocess.check_output([sys.executable, "-c", code], text=True).strip()
        self.assertEqual(out, "False")
        for name in ("made_path", "made", "ai", "made_note", "provenance"):
            self.assertIs(getattr(generate, name), getattr(records, name))

    def test_records_without_shot_behave_identically(self):
        seq = self.make_seq("plain/material", count=12, fps="12", size=(64, 36))
        tl = {
            "size": "64x36",
            "fps": 12,
            "video": [{"sequence": seq}],
            "overlays": [{"sequence": seq, "start": 0, "end": 0.5, "box": [0, 0, 0.5, 0.5]}],
        }
        before = timeline.normalize(tl)
        self.assertNotIn("link", before["video"][0])
        self.assertNotIn("link", before["overlays"][0])
        self.assertEqual(records.status(before), {})

        # Legacy free-form .made.json (like Paris before linked shots) must not change normalized output.
        self.write_made(seq["pattern"], {
            "how": "code",
            "ai_generated": False,
            "tool": "Blender Cycles",
            "scene": "../street.blend",
            "frames": [0, 12],
            "colour": "AgX to sRGB",
        })
        after = timeline.normalize(tl)
        self.assertEqual(json.dumps(before, sort_keys=True), json.dumps(after, sort_keys=True))
        self.assertEqual(records.made_note(seq["pattern"]), "made with Blender Cycles")
        self.assertEqual(generate.made_note(seq["pattern"]), "made with Blender Cycles")
        self.assertEqual(records.status(after), {})

    def test_relative_path_resolution_and_link_placement(self):
        proj = self.root / "rev" / "street.blend"
        settings = self.root / "rev" / "settings.json"
        proj.parent.mkdir(parents=True, exist_ok=True)
        proj.write_text("blend-v1")
        settings.write_text('{"start": 6}')
        seq = self.make_seq("rev/material", count=24, fps="24", size=(64, 36))
        shot = self.base_shot(
            take="revision",
            project="../street.blend",
            inputs={"../street.blend": self.stamp(proj), "../settings.json": self.stamp(settings)},
            timing={"fold_start": 6, "open": 18},
            protect=[[0, 4], [18, 24]],
            params={"start": 6, "samples": 10},
            base={"take": "original", "pattern": "../../orig/material/street-%04d.png", "rendered": [[4, 18]]},
            rebuild=["blender", "-b", "../street.blend"],
        )
        self.write_made(seq["pattern"], {"how": "code", "ai_generated": False, "tool": "Blender Cycles", "shot": shot})

        tl = {
            "size": "64x36",
            "fps": 24,
            "video": [{"sequence": seq}],
            "overlays": [{"sequence": seq, "start": 0, "end": 1.0, "box": [0, 0, 0.5, 0.5]}],
        }
        n = timeline.normalize(tl)
        # Round-trips cleanly as plain JSON.
        self.assertEqual(json.loads(json.dumps(n)), n)

        clip = n["video"][0]
        ov = n["overlays"][0]
        # Link lives beside sequence, NEVER inside sequence.
        self.assertEqual(set(clip["sequence"]), {"pattern", "count", "start_number", "fps", "width", "height", "alpha", "identity"})
        self.assertNotIn("link", clip["sequence"])
        self.assertIn("link", clip)
        self.assertIn("link", ov)

        link = clip["link"]
        self.assertEqual(link["project"], str(proj.resolve()))
        self.assertEqual(link["inputs"], {str(proj.resolve()): self.stamp(proj), str(settings.resolve()): self.stamp(settings)})
        self.assertEqual(link["base"]["pattern"], str((self.root / "orig" / "material" / "street-%04d.png").resolve()))
        self.assertEqual(link["base"]["rendered"], [[4, 18]])
        self.assertEqual(link["timing"], {"fold_start": 6, "open": 18})
        self.assertEqual(link["protect"], [[0, 4], [18, 24]])
        self.assertEqual(link["params"], {"start": 6, "samples": 10})
        self.assertEqual(link["rebuild"], ["blender", "-b", "../street.blend"])

    def test_validation_errors_cover_every_contradiction(self):
        seq = self.make_seq("bad/material", start_number=10, count=12, fps="24", size=(64, 36), alpha=False)
        valid = self.base_shot(frames=[10, 22], fps="24", size=[64, 36], alpha=False)

        cases = [
            ("frames count mismatch", {**valid, "frames": [10, 20]}, "video clip 1.*frames"),
            ("frames start mismatch", {**valid, "frames": [0, 12]}, "video clip 1.*frames"),
            ("frames bool", {**valid, "frames": [False, 12]}, "video clip 1.*frames"),
            ("fps mismatch", {**valid, "fps": "30"}, "video clip 1.*fps"),
            ("fps non-string int", {**valid, "fps": 24}, "video clip 1.*rational string"),
            ("fps decimal string", {**valid, "fps": "23.976"}, "video clip 1.*rational string"),
            ("alpha mismatch", {**valid, "alpha": True}, "video clip 1.*alpha"),
            ("alpha non-bool", {**valid, "alpha": "false"}, "video clip 1.*alpha"),
            ("final size mismatch", {**valid, "stage": "final", "size": [128, 72]}, "video clip 1.*size"),
            ("preview aspect mismatch", {**valid, "stage": "preview", "size": [64, 48]}, "video clip 1.*aspect"),
            ("invalid stage", {**valid, "stage": "draft"}, "video clip 1.*stage"),
            ("unknown shot key", {**valid, "extra": 1}, "video clip 1.*shot takes"),
            ("timing below start", {**valid, "timing": {"early": 9}}, "video clip 1.*timing"),
            ("timing at exclusive end", {**valid, "timing": {"end": 22}}, "video clip 1.*timing"),
            ("timing bool", {**valid, "timing": {"bad": True}}, "video clip 1.*timing"),
            ("protect below start", {**valid, "protect": [[9, 12]]}, "video clip 1.*protect"),
            ("protect past end", {**valid, "protect": [[12, 23]]}, "video clip 1.*protect"),
            ("protect empty range", {**valid, "protect": [[14, 14]]}, "video clip 1.*protect"),
            ("base rendered outside", {**valid, "base": {"take": "v0", "rendered": [[10, 25]]}}, "video clip 1.*rendered"),
            ("base unknown key", {**valid, "base": {"take": "v0", "oops": 1}}, "video clip 1.*base takes"),
            ("bad inputs stamp", {**valid, "inputs": {"../a": [10]}}, "video clip 1.*inputs"),
            ("empty rebuild", {**valid, "rebuild": []}, "video clip 1.*rebuild"),
        ]
        for label, shot, regex in cases:
            with self.subTest(label=label):
                self.write_made(seq["pattern"], {"shot": shot})
                with self.assertRaisesRegex(ValueError, regex):
                    timeline.normalize({"size": "64x36", "fps": 24, "video": [{"sequence": seq}]})

        # Alpha sequence with shot alpha=False must fail.
        seq_alpha = self.make_seq("alpha/material", count=6, fps="24", size=(64, 36), alpha=True)
        self.write_made(seq_alpha["pattern"], {"shot": self.base_shot(frames=[0, 6], alpha=False)})
        with self.assertRaisesRegex(ValueError, "video clip 1.*alpha"):
            timeline.normalize({"size": "64x36", "fps": 24, "video": [{"sequence": seq_alpha}]})

        # Overlay contradiction names overlay 1; second clip contradiction names video clip 2.
        self.write_made(seq["pattern"], {"shot": {**valid, "fps": "30"}})
        with self.assertRaisesRegex(ValueError, "overlay 1.*fps"):
            timeline.normalize({
                "size": "64x36",
                "fps": 24,
                "video": [{"color": "#000000", "duration": 1}],
                "overlays": [{"sequence": seq, "box": [0, 0, 1, 1]}],
            })
        clean_seq = self.make_seq("clean/material", count=12, fps="24", size=(64, 36))
        with self.assertRaisesRegex(ValueError, "video clip 2.*fps"):
            timeline.normalize({
                "size": "64x36",
                "fps": 24,
                "video": [{"sequence": clean_seq}, {"sequence": seq}],
            })

        # Preview accepts exact aspect, even-rounded aspect (48x28 for 16:9), and full-res clay preview.
        for label, psize, fsize in [
            ("exact 1/3", (64, 36), [192, 108]),
            ("even rounded 16:9", (48, 28), [1920, 1080]),
            ("full-res clay", (64, 36), [64, 36]),
        ]:
            with self.subTest(preview_ok=label):
                pseq = self.make_seq(f"ok-{label.replace(' ', '_')}/material", count=6, fps="24", size=psize)
                self.write_made(pseq["pattern"], {"shot": self.base_shot(stage="preview", frames=[0, 6], size=fsize)})
                n = timeline.normalize({"size": f"{fsize[0]}x{fsize[1]}", "fps": 24, "video": [{"sequence": pseq}]})
                self.assertEqual(n["video"][0]["link"]["stage"], "preview")

    def test_preview_stage_adopts_final_size_when_timeline_omits_size(self):
        pseq = self.make_seq("preview/material", count=12, fps="24", size=(64, 36))
        self.write_made(pseq["pattern"], {"shot": self.base_shot(stage="preview", frames=[0, 12], size=[1920, 1080])})

        n_omitted = timeline.normalize({"fps": 24, "video": [{"sequence": pseq}]})
        self.assertEqual(n_omitted["size"], [1920, 1080])

        n_source = timeline.normalize({"size": "source", "fps": 24, "video": [{"sequence": pseq}]})
        self.assertEqual(n_source["size"], [1920, 1080])

        # Preceded by a colour clip: first video/sequence clip is clip 2, still adopts 1920x1080.
        n_after_color = timeline.normalize({"fps": 24, "video": [{"color": "#000000", "duration": 0.5}, {"sequence": pseq}]})
        self.assertEqual(n_after_color["size"], [1920, 1080])

        # Explicit size on timeline is respected.
        n_explicit = timeline.normalize({"size": "640x360", "fps": 24, "video": [{"sequence": pseq}]})
        self.assertEqual(n_explicit["size"], [640, 360])

    def test_status_clean_preview_source_changed_stale_and_protect(self):
        blend = self.root / "shot" / "street.blend"
        props = self.root / "shot" / "props.json"
        blend.parent.mkdir(parents=True, exist_ok=True)
        blend.write_text("blend-v1")
        props.write_text('{"start": 6}')

        seq = self.make_seq("shot/material", count=24, fps="12", size=(64, 36))
        shot = self.base_shot(
            stage="final",
            frames=[0, 24],
            fps="12",
            size=[64, 36],
            project="../street.blend",
            inputs={"../street.blend": self.stamp(blend), "../props.json": self.stamp(props)},
            timing={"fold_start": 6, "open": 18},
            protect=[[0, 6], [18, 24]],
        )
        self.write_made(seq["pattern"], {"shot": shot})
        tl = {"size": "64x36", "fps": 12, "video": [{"sequence": seq}]}
        n = timeline.normalize(tl)

        # 1. Clean final.
        st = records.status(n)
        self.assertEqual(list(st), ["video clip 1"])
        e = st["video clip 1"]
        self.assertEqual(e["status"], "ok")
        self.assertEqual(e["reasons"], [])
        self.assertEqual(e["output_frames"], [0, 24])
        self.assertEqual(e["used_frames"], [0, 24])
        self.assertEqual(e["marks"], {"fold_start": 0.5, "open": 1.5})
        self.assertEqual(json.loads(json.dumps(st)), st)

        # 2. Preview stage reports scale factor.
        pseq = self.make_seq("shot_prev/material", count=24, fps="12", size=(64, 36))
        self.write_made(pseq["pattern"], {"shot": self.base_shot(stage="preview", frames=[0, 24], fps="12", size=[192, 108])})
        np = timeline.normalize({"fps": 12, "video": [{"sequence": pseq}]})
        stp = records.status(np)["video clip 1"]
        self.assertEqual(stp["status"], "preview")
        self.assertEqual([r["code"] for r in stp["reasons"]], ["preview"])
        self.assertEqual(stp["reasons"][0]["scale"], 3.0)
        self.assertIn("3x", stp["reasons"][0]["detail"])

        # 3. Trimmed into and past protected ranges.
        for label, clip_args, expected_ranges in [
            ("into opening", {"in": 0.25}, [[0, 6]]),
            ("past opening", {"in": 0.75}, [[0, 6]]),
            ("into closing", {"out": 1.75}, [[18, 24]]),
            ("both ends", {"in": 0.5, "out": 1.5}, [[0, 6], [18, 24]]),
        ]:
            with self.subTest(protect=label):
                nt = timeline.normalize({"size": "64x36", "fps": 12, "video": [{"sequence": seq, **clip_args}]})
                et = records.status(nt)["video clip 1"]
                self.assertEqual(et["status"], "needs_refresh")
                self.assertEqual([r["code"] for r in et["reasons"]], ["protect_trimmed"])
                self.assertEqual(et["reasons"][0]["ranges"], expected_ranges)

        # Middle-only protected range stays clean when only unprotected margins are trimmed.
        self.write_made(seq["pattern"], {"shot": {**shot, "protect": [[6, 18]]}})
        nm = timeline.normalize({"size": "64x36", "fps": 12, "video": [{"sequence": seq, "in": 0.25, "out": 1.75}]})
        self.assertEqual(records.status(nm)["video clip 1"]["status"], "ok")
        self.write_made(seq["pattern"], {"shot": shot})

        # 4. Touching or deleting an input triggers source_changed.
        blend.write_text("blend-v2-modified")
        st_src = records.status(n)["video clip 1"]
        self.assertEqual(st_src["status"], "needs_refresh")
        self.assertEqual([r["code"] for r in st_src["reasons"]], ["source_changed"])
        self.assertEqual(st_src["reasons"][0]["paths"], [str(blend.resolve())])
        self.assertEqual(st_src["reasons"][0]["missing"], [])

        props.unlink()
        st_miss = records.status(n)["video clip 1"]
        self.assertEqual(st_miss["reasons"][0]["missing"], [str(props.resolve())])
        # Restore inputs so subsequent checks isolate frames_changed.
        props.write_text('{"start": 6}')
        os.utime(props, ns=(shot["inputs"]["../props.json"][1], shot["inputs"]["../props.json"][1]))
        blend.write_text("blend-v1")
        os.utime(blend, ns=(shot["inputs"]["../street.blend"][1], shot["inputs"]["../street.blend"][1]))
        self.assertEqual(records.status(n)["video clip 1"]["status"], "ok")

        # 5. Replacing a frame on disk makes recorded timeline stale (frames_changed).
        frame5 = Path(seq["pattern"] % 5)
        frame5_bytes = frame5.read_bytes()
        Image.new("RGB", (64, 36), (250, 10, 10)).save(frame5)
        st_stale = records.status(n)["video clip 1"]
        self.assertEqual(st_stale["status"], "needs_refresh")
        self.assertEqual([r["code"] for r in st_stale["reasons"]], ["frames_changed"])

        # Re-normalizing after an in-place frame rewrite still catches staleness against prev.
        n_fresh = timeline.normalize(tl)
        st_vs_prev = records.status(n_fresh, prev={"timeline": n})["video clip 1"]
        self.assertEqual([r["code"] for r in st_vs_prev["reasons"]], ["frames_changed"])

        # Deleting a frame also reports frames_changed cleanly without raising.
        frame5.unlink()
        st_del = records.status(n)["video clip 1"]
        self.assertEqual([r["code"] for r in st_del["reasons"]], ["frames_changed"])
        frame5.write_bytes(frame5_bytes)

    def test_status_timing_mapping_and_moved_marks(self):
        # Non-zero start_number, offset clip, speed, reverse, resampling, and overlays.
        seq = self.make_seq("marks/material", start_number=100, count=24, fps="24", size=(64, 36))
        shot = self.base_shot(frames=[100, 124], fps="24", size=[64, 36], timing={"a": 100, "mid": 112, "end": 123})
        self.write_made(seq["pattern"], {"shot": shot})

        # Equal fps, speed 1, after a 1.0 s intro clip.
        n1 = timeline.normalize({
            "size": "64x36",
            "fps": 24,
            "video": [{"color": "#000000", "duration": 1.0}, {"sequence": seq}],
        })
        e1 = records.status(n1)["video clip 2"]
        self.assertEqual(e1["marks"], {"a": 1.0, "mid": 1.5, "end": round(47 / 24, 6)})

        # Speed 2x: 24 source frames play in 12 output frames (0.5 s).
        n_fast = timeline.normalize({"size": "64x36", "fps": 24, "video": [{"sequence": seq, "speed": 2}]})
        self.assertEqual(records.status(n_fast)["video clip 1"]["marks"]["mid"], 0.25)

        # Resampled 24 fps sequence on 30 fps timeline: mid frame (k=12) lands on output frame 15 (0.5 s).
        n_30 = timeline.normalize({"size": "64x36", "fps": 30, "video": [{"sequence": seq}]})
        self.assertEqual(records.status(n_30)["video clip 1"]["marks"]["mid"], 0.5)

        # Reversed clip: frame 100 (first) lands on last output frame 23, frame 123 lands on output frame 0.
        n_rev = timeline.normalize({"size": "64x36", "fps": 24, "video": [{"sequence": seq, "reverse": True}]})
        self.assertEqual(records.status(n_rev)["video clip 1"]["marks"], {
            "a": round(23 / 24, 6), "mid": round(11 / 24, 6), "end": 0.0,
        })

        # Overlay timing marks.
        n_ov = timeline.normalize({
            "size": "64x36",
            "fps": 24,
            "video": [{"color": "#000000", "duration": 3.0}],
            "overlays": [{"sequence": seq, "start": 0.5, "end": 1.5, "box": [0, 0, 0.5, 0.5]}],
        })
        self.assertEqual(records.status(n_ov)["overlay 1"]["marks"]["mid"], 1.0)

        # Moved approved marks vs previous record:
        # 1) Adding a 1 s intro shifts clip 1 -> clip 2 and moves every mark by +1 s.
        n_base = timeline.normalize({"size": "64x36", "fps": 24, "video": [{"sequence": seq}]})
        st_shifted = records.status(n1, prev={"timeline": n_base})["video clip 2"]
        self.assertEqual([r["code"] for r in st_shifted["reasons"]], ["timing_moved"])
        self.assertEqual(len(st_shifted["reasons"][0]["moved"]), 3)

        # 2) New take delays fold_start while keeping open fixed (Paris pattern).
        seq_rev = self.make_seq("marks_rev/material", start_number=100, count=24, fps="24", size=(64, 36))
        self.write_made(seq_rev["pattern"], {"shot": {**shot, "take": "v2", "timing": {"a": 100, "mid": 116, "end": 123}}})
        n_rev_take = timeline.normalize({"size": "64x36", "fps": 24, "video": [{"sequence": seq_rev}]})
        st_rev = records.status(n_rev_take, prev={"timeline": n_base})["video clip 1"]
        self.assertEqual([r["code"] for r in st_rev["reasons"]], ["timing_moved"])
        self.assertEqual(st_rev["reasons"][0]["moved"], [{"mark": "mid", "was": 0.5, "now": round(16 / 24, 6)}])

        # 3) Trimming out an approved mark reports it as moved/outside.
        n_trim = timeline.normalize({"size": "64x36", "fps": 24, "video": [{"sequence": seq, "in": 0.25}]})
        st_trim = records.status(n_trim, prev={"timeline": n_base})["video clip 1"]
        self.assertIsNone(st_trim["marks"]["a"])
        moved_map = {m["mark"]: (m["was"], m["now"]) for m in st_trim["reasons"][0]["moved"]}
        self.assertEqual(moved_map["a"], (0.0, None))
        self.assertEqual(moved_map["mid"], (0.5, 0.25))

    def test_swap_preview_for_final_keeps_identical_timing_and_changed_since_works(self):
        pseq = self.make_seq("takes/preview/material", count=24, fps="12", size=(64, 36))
        fseq = self.make_seq("takes/final/material", count=24, fps="12", size=(128, 72))
        common = dict(id="courtyard", frames=[0, 24], fps="12", size=[128, 72], alpha=False,
                      timing={"fold_start": 6, "open": 18}, protect=[[0, 6], [18, 24]])
        self.write_made(pseq["pattern"], {"how": "code", "ai_generated": False, "shot": {**common, "take": "preview", "stage": "preview"}})
        self.write_made(fseq["pattern"], {"how": "code", "ai_generated": False, "shot": {**common, "take": "final", "stage": "final"}})

        out = self.root / "courtyard.mp4"
        tl_prev = {"fps": 12, "captions": False, "video": [{"sequence": pseq}]}
        render.render_timeline(tl_prev, out, use_defaults=False)
        rec_prev = review.record(out)
        self.assertEqual(rec_prev["timeline"]["size"], [128, 72])
        st_prev = records.status(rec_prev["timeline"])["video clip 1"]
        self.assertEqual(st_prev["status"], "preview")
        self.assertEqual(st_prev["marks"], {"fold_start": 0.5, "open": 1.5})

        # Swap preview for final without specifying size: output size, frame spans and marks stay identical.
        tl_final = {"fps": 12, "captions": False, "video": [{"sequence": fseq}]}
        n_final = timeline.normalize(tl_final)
        self.assertEqual(n_final["size"], rec_prev["timeline"]["size"])
        self.assertEqual(n_final["video"][0]["start"], rec_prev["timeline"]["video"][0]["start"])
        self.assertEqual(n_final["video"][0]["frames"], rec_prev["timeline"]["video"][0]["frames"])
        st_swap = records.status(n_final, prev=rec_prev)["video clip 1"]
        self.assertEqual(st_swap["status"], "ok")
        self.assertEqual(st_swap["reasons"], [])
        self.assertEqual(st_swap["marks"], {"fold_start": 0.5, "open": 1.5})

        # Full render of final and verify picture_checks.changed_since sequence fix stays intact.
        render.render_timeline(tl_final, out, use_defaults=False)
        rec_final = review.record(out)
        self.assertIsNone(picture_checks.changed_since(rec_final["timeline"], rec_final["rendered_at"]))
        touched = Path(fseq["pattern"] % 10)
        os.utime(touched, (rec_final["rendered_at"] + 2, rec_final["rendered_at"] + 2))
        self.assertEqual(picture_checks.changed_since(rec_final["timeline"], rec_final["rendered_at"]), "street-%04d.png")

    def test_movie_linked_shot_clip_overlay_range_outside_and_stale(self):
        mov = make_video(self.media_dir / "shot.mp4", duration=2.0, size="64x36", fps=24, silent=True)
        src_file = self.media_dir / "comp.tsx"
        src_file.write_text("export const Comp = () => null;")
        shot = self.base_shot(
            id="title_card",
            take="preview_1",
            stage="preview",
            frames=[0, 48],
            fps="24",
            size=[192, 108],
            alpha=False,
            project="comp.tsx",
            inputs={"comp.tsx": self.stamp(src_file)},
            timing={"reveal": 24},
        )
        self.write_made(str(mov), {"how": "code", "ai_generated": False, "shot": shot})

        n = timeline.normalize({
            "fps": 24,
            "video": [{"source": str(mov)}],
            "overlays": [{"source": str(mov), "start": 0.5, "end": 1.5, "box": [0, 0, 0.5, 0.5]}],
        })
        self.assertEqual(n["size"], [192, 108])
        st = records.status(n)
        self.assertEqual(list(st), ["video clip 1", "overlay 1"])
        self.assertEqual(st["video clip 1"]["status"], "preview")
        self.assertEqual(st["video clip 1"]["marks"], {"reveal": 1.0})
        self.assertEqual(st["overlay 1"]["marks"], {"reveal": None})  # overlay plays [0, 24), mark 24 is outside

        # Movie fps mismatch raises ValueError naming video clip 1.
        self.write_made(str(mov), {"shot": {**shot, "fps": "30"}})
        with self.assertRaisesRegex(ValueError, "video clip 1.*fps"):
            timeline.normalize({"size": "192x108", "fps": 24, "video": [{"source": str(mov)}]})

        # range_outside when clip plays past shot's declared frames [0, 24) on a 2 s movie.
        self.write_made(str(mov), {"shot": {**shot, "stage": "final", "size": [64, 36], "frames": [0, 24], "timing": {"reveal": 12}}})
        n_over = timeline.normalize({"size": "64x36", "fps": 24, "video": [{"source": str(mov), "in": 0, "out": 1.5}]})
        st_over = records.status(n_over)["video clip 1"]
        self.assertEqual([r["code"] for r in st_over["reasons"]], ["range_outside"])
        self.assertEqual(st_over["reasons"][0]["used"], [0, 36])
        self.assertEqual(st_over["reasons"][0]["take_frames"], [0, 24])

        # Overwriting the movie file marks the recorded timeline stale (frames_changed).
        make_video(mov, duration=2.0, size="64x36", fps=24, silent=True)
        os.utime(mov, ns=(n_over["video"][0]["link"]["media_stat"][1] + 1_000_000,
                          n_over["video"][0]["link"]["media_stat"][1] + 1_000_000))
        self.assertIn("frames_changed", [r["code"] for r in records.status(n_over)["video clip 1"]["reasons"]])

    def test_same_shot_in_multiple_clips_and_reasons_cost_order(self):
        proj = self.root / "multi" / "scene.blend"
        proj.parent.mkdir(parents=True, exist_ok=True)
        proj.write_text("v1")
        seq = self.make_seq("multi/material", count=24, fps="24", size=(64, 36))
        shot = self.base_shot(
            stage="preview",
            frames=[0, 24],
            fps="24",
            size=[192, 108],
            inputs={"../scene.blend": self.stamp(proj)},
            timing={"hit": 12},
            protect=[[0, 6]],
        )
        self.write_made(seq["pattern"], {"shot": shot})
        n_prev = timeline.normalize({"fps": 24, "video": [{"sequence": seq}]})
        n_multi = timeline.normalize({
            "fps": 24,
            "video": [{"sequence": seq, "in": 0.25}, {"sequence": seq, "in": 0.5}],
            "overlays": [{"sequence": seq, "start": 0.0, "end": 1.0, "box": [0, 0, 0.5, 0.5]}],
        })
        # Mutate both a frame and the project input so every check fires at once on video clip 2.
        Image.new("RGB", (64, 36), (255, 0, 0)).save(seq["pattern"] % 0)
        proj.write_text("v2-changed")

        st = records.status(n_multi, prev={"timeline": n_prev})
        self.assertEqual(list(st), ["video clip 1", "video clip 2", "overlay 1"])
        # video clip 1 starts at in=0.25 (frame 6): protect [0, 6) trimmed, hit at 0.25 (moved from 0.5).
        self.assertEqual(
            [r["code"] for r in st["video clip 1"]["reasons"]],
            ["preview", "frames_changed", "source_changed", "protect_trimmed", "timing_moved"],
        )
        # video clip 2 is newly added (prev had only 1 clip), so it does not double-match prev clip 1.
        self.assertEqual(
            [r["code"] for r in st["video clip 2"]["reasons"]],
            ["preview", "frames_changed", "source_changed", "protect_trimmed"],
        )
        # overlay 1 uses [0, 24): protect intact, hit stays at 0.5.
        self.assertEqual(
            [r["code"] for r in st["overlay 1"]["reasons"]],
            ["preview", "frames_changed", "source_changed"],
        )

    def test_reports_dry_run_render_marks_additivity_and_narrowed_changed_ranges(self):
        # 1. Additivity: plain sequence without shot block keeps dry-run/render report text byte-identical.
        plain_seq = self.make_seq("rep_plain/material", count=12, fps="12", size=(64, 36))
        plain_out = self.root / "plain.mp4"
        plain_tl = {"size": "64x36", "fps": 12, "captions": False, "video": [{"sequence": plain_seq}]}
        dry_before = render.render_timeline(plain_tl, plain_out, dry_run=True, use_defaults=False)
        self.assertNotIn("shots", dry_before)
        rep_before = render.report(dry_before)
        self.write_made(plain_seq["pattern"], {"how": "code", "ai_generated": False, "tool": "Blender Cycles"})
        dry_after = render.render_timeline(plain_tl, plain_out, dry_run=True, use_defaults=False)
        self.assertNotIn("shots", dry_after)
        self.assertEqual(render.report(dry_after), rep_before)

        # 2. Linked shot dry-run and render reports: attention lines + marks formatted as m:ss.t (0:09.0).
        blend = self.root / "rep_shot" / "street.blend"
        blend.parent.mkdir(parents=True, exist_ok=True)
        blend.write_text("blend-v1")
        pseq = self.make_seq("rep_shot/prev/material", count=120, fps="12", size=(64, 36))
        self.write_made(pseq["pattern"], {
            "how": "code", "ai_generated": False, "tool": "Blender Cycles",
            "shot": self.base_shot(
                take="preview", stage="preview", frames=[0, 120], fps="12", size=[192, 108],
                project="../../street.blend",
                inputs={"../../street.blend": self.stamp(blend)},
                timing={"fold_start": 36, "open": 108},
                protect=[[0, 36], [108, 120]],
                rebuild=["blender", "-b", "street.blend", "-P", "scene.py"],
            ),
        })
        out = self.root / "courtyard.mp4"
        tl_prev = {"fps": 12, "captions": False, "video": [{"sequence": pseq}]}
        dry = render.render_timeline(tl_prev, out, dry_run=True, use_defaults=False)
        self.assertIn("video clip 1", dry["shots"])
        dry_txt = render.report(dry)
        self.assertIn("shot courtyard (video clip 1, take preview)", dry_txt)
        self.assertIn("scaled 3x to 192x108", dry_txt)
        self.assertIn("fold_start lands at 0:03.0", dry_txt)
        self.assertIn("open lands at 0:09.0", dry_txt)

        # Touch project input: dry run mentions changed input and rebuild command.
        blend.write_text("blend-v2")
        dry_stale = render.render_timeline(tl_prev, out, dry_run=True, use_defaults=False)
        stale_txt = render.report(dry_stale)
        self.assertIn("street.blend", stale_txt)
        self.assertIn("rebuild: blender -b street.blend -P scene.py", stale_txt)

        # 3. Clean final base take + partial re-render take narrows changed_ranges using base.rendered.
        base_seq = self.make_seq("narrow/v1/material", count=24, fps="12", size=(64, 36))
        self.write_made(base_seq["pattern"], {
            "how": "code", "ai_generated": False,
            "shot": self.base_shot(
                take="original", stage="final", frames=[0, 24], fps="12", size=[64, 36],
                timing={"fold_start": 6, "open": 18}, protect=[[0, 6], [18, 24]],
            ),
        })
        narrow_out = self.root / "narrow.mp4"
        full = render.render_timeline({"size": "64x36", "fps": 12, "captions": False,
                                       "video": [{"sequence": base_seq}]}, narrow_out, use_defaults=False)
        self.assertEqual(full["shots"]["video clip 1"]["status"], "ok")
        self.assertIn("open lands at 0:01.5", render.report(full))

        rev_dir = self.root / "narrow" / "v2" / "material"
        rev_dir.mkdir(parents=True, exist_ok=True)
        rev_pat = str(rev_dir / "street-%04d.png")
        for i in range(24):
            if 6 <= i < 18:
                Image.new("RGB", (64, 36), (220, 40 + i * 5, 30)).save(rev_pat % i)
            else:
                shutil.copyfile(base_seq["pattern"] % i, rev_pat % i)
        rev_seq = {"pattern": rev_pat, "start_number": 0, "count": 24, "fps": "12"}
        self.write_made(rev_pat, {
            "how": "code", "ai_generated": False,
            "shot": self.base_shot(
                take="revision", stage="final", frames=[0, 24], fps="12", size=[64, 36],
                timing={"fold_start": 9, "open": 18}, protect=[[0, 6], [18, 24]],
                base={"take": "original", "pattern": "../../v1/material/street-%04d.png", "rendered": [[6, 18]]},
            ),
        })
        rev_tl = {"size": "64x36", "fps": 12, "captions": False, "video": [{"sequence": rev_seq}]}
        dry_rev = render.render_timeline(rev_tl, narrow_out, dry_run=True, use_defaults=False)
        self.assertEqual(dry_rev["changed"]["ranges"], [[6, 18]])
        self.assertEqual(dry_rev["changed"]["frames"], [6, 18])
        rev_txt = render.report(dry_rev)
        self.assertIn("frames [6, 18) of 24 (0.50-1.50 s) changed", rev_txt)
        self.assertIn("mark fold_start moved 0:00.5 -> 0:00.75", rev_txt)
        self.assertIn("open lands at 0:01.5", rev_txt)

        # Tampering a protected frame outside base.rendered must safely fall back to the full clip [0, 24).
        f20 = Path(rev_pat % 20)
        f20_orig = f20.read_bytes()
        Image.new("RGB", (64, 36), (255, 255, 0)).save(f20)
        dry_tampered = render.render_timeline(rev_tl, narrow_out, dry_run=True, use_defaults=False)
        self.assertEqual(dry_tampered["changed"]["ranges"], [[0, 24]])
        f20.write_bytes(f20_orig)

        # Mutating the base take on disk so its identity no longer matches prev also falls back to [0, 24).
        Image.new("RGB", (64, 36), (10, 10, 10)).save(base_seq["pattern"] % 0)
        dry_base_changed = render.render_timeline(rev_tl, narrow_out, dry_run=True, use_defaults=False)
        self.assertEqual(dry_base_changed["changed"]["ranges"], [[0, 24]])

    def test_check_video_shot_findings_tiers_and_additivity(self):
        # Verify tiers and lessons readability registration.
        self.assertEqual(checks.tier("shot_stale"), "never")
        for kind in ("shot_preview", "shot_source_changed", "shot_timing"):
            self.assertEqual(checks.tier(kind), "clip")
            self.assertIn(kind, lessons.READS)
        self.assertIn("shot_stale", lessons.READS)

        # 1. Additivity: plain render without linked shots emits no shot findings or shots measurement.
        plain_out = self.root / "plain_chk.mp4"
        render.render_timeline(
            {"size": "64x36", "fps": 12, "captions": False, "video": [{"color": "#203040", "duration": 1.0}]},
            plain_out, use_defaults=False,
        )
        plain_res = capcheck.check_video(plain_out, use_cloud=False)
        self.assertFalse(any(f["kind"].startswith("shot_") for f in plain_res["findings"]))
        self.assertFalse(any(m.startswith("shots:") for m in plain_res["measurements"]))

        # 2. Preview take on video clip + preview overlay -> shot_preview findings (tier clip) + shots measurement.
        blend = self.root / "chk" / "street.blend"
        blend.parent.mkdir(parents=True, exist_ok=True)
        blend.write_text("blend-v1")
        pseq = self.make_seq("chk/prev/material", count=24, fps="12", size=(64, 36))
        ov_seq = self.make_seq("chk/ov/material", name="hud-%04d.png", count=12, fps="12", size=(32, 18), alpha=True)
        self.write_made(pseq["pattern"], {
            "how": "code", "ai_generated": False,
            "shot": self.base_shot(
                take="preview", stage="preview", frames=[0, 24], fps="12", size=[128, 72],
                inputs={"../../street.blend": self.stamp(blend)},
                timing={"fold_start": 6, "open": 18}, protect=[[0, 6], [18, 24]],
                rebuild=["blender", "-b", "street.blend"],
            ),
        })
        self.write_made(ov_seq["pattern"], {
            "how": "code", "ai_generated": False,
            "shot": self.base_shot(
                id="hud", take="ov_prev", stage="preview", frames=[0, 12], fps="12", size=[64, 36], alpha=True,
            ),
        })
        out = self.root / "chk_courtyard.mp4"
        render.render_timeline({
            "fps": 12, "captions": False,
            "video": [{"sequence": pseq}],
            "overlays": [{"sequence": ov_seq, "start": 0.0, "end": 1.0, "box": [0.1, 0.1, 0.4, 0.4]}],
        }, out, use_defaults=False)
        res_prev = capcheck.check_video(out, use_cloud=False)
        shot_f = [f for f in res_prev["findings"] if f["kind"].startswith("shot_")]
        self.assertEqual([f["kind"] for f in shot_f], ["shot_preview", "shot_preview"])
        self.assertEqual(shot_f[0]["track"], {"kind": "video", "index": 0})
        self.assertTrue(shot_f[0]["detail"].startswith("video clip 1:"))
        self.assertIn("render final 128x72 frames", shot_f[0]["detail"])
        self.assertTrue(shot_f[1]["detail"].startswith("overlay 1:"))
        self.assertIn("clip", shot_f[0]["scopes"])
        self.assertTrue(any(m.startswith("shots:") and "courtyard" in m and "0:01.5" in m for m in res_prev["measurements"]))

        # 3. Clean final take -> zero shot findings, READY for shots, measurement says ok.
        fseq = self.make_seq("chk/final/material", count=24, fps="12", size=(128, 72))
        self.write_made(fseq["pattern"], {
            "how": "code", "ai_generated": False,
            "shot": self.base_shot(
                take="final_v1", stage="final", frames=[0, 24], fps="12", size=[128, 72],
                inputs={"../../street.blend": self.stamp(blend)},
                timing={"fold_start": 6, "open": 18}, protect=[[0, 6], [18, 24]],
                rebuild=["blender", "-b", "street.blend", "--final"],
            ),
        })
        tl_final = {"fps": 12, "captions": False, "video": [{"sequence": fseq}]}
        render.render_timeline(tl_final, out, use_defaults=False)
        res_ok = capcheck.check_video(out, use_cloud=False)
        self.assertEqual([f for f in res_ok["findings"] if f["kind"].startswith("shot_")], [])
        self.assertTrue(any(m.startswith("shots:") and "final_v1, final, ok" in m for m in res_ok["measurements"]))

        # 4. Touch project input -> shot_source_changed naming street.blend and rebuild command.
        blend.write_text("blend-v2-edited")
        res_src = capcheck.check_video(out, use_cloud=False)
        src_f = [f for f in res_src["findings"] if f["kind"] == "shot_source_changed"]
        self.assertEqual(len(src_f), 1)
        self.assertIn("street.blend", src_f[0]["detail"])
        self.assertIn("blender -b street.blend --final", src_f[0]["detail"])
        self.assertIn("clip", src_f[0]["scopes"])

        # Restore blend stamp so we isolate shot_stale next.
        blend.write_text("blend-v1")
        orig_stamp = records.made(fseq["pattern"])["shot"]["inputs"]["../../street.blend"]
        os.utime(blend, ns=(orig_stamp[1], orig_stamp[1]))

        # 5. Replace frame on disk AFTER render -> shot_stale (tier never, cannot be accepted).
        Image.new("RGB", (128, 72), (240, 20, 20)).save(fseq["pattern"] % 5)
        res_stale = capcheck.check_video(out, use_cloud=False)
        stale_f = [f for f in res_stale["findings"] if f["kind"] == "shot_stale"]
        self.assertEqual(len(stale_f), 1)
        self.assertIn("render again", stale_f[0]["detail"])
        self.assertEqual(stale_f[0]["scopes"], [])
        self.assertIn("cannot be accepted", checks.refusal(stale_f[0], "clip", None))

        # 6. Re-render after in-place rewrite -> current frames match render, so NO shot_stale!
        render.render_timeline(tl_final, out, use_defaults=False)
        res_re = capcheck.check_video(out, use_cloud=False)
        self.assertEqual([f for f in res_re["findings"] if f["kind"] == "shot_stale"], [])

        # 7. Render with trim cutting protected range [0, 6) and shifting marks -> shot_timing (tier clip).
        render.render_timeline({"fps": 12, "captions": False, "video": [{"sequence": fseq, "in": 0.25}]},
                               out, use_defaults=False)
        res_time = capcheck.check_video(out, use_cloud=False)
        time_f = [f for f in res_time["findings"] if f["kind"] == "shot_timing"]
        self.assertEqual(len(time_f), 1)
        self.assertIn("protect", time_f[0]["detail"])
        self.assertIn("mark open moved 0:01.5 -> 0:01.25", time_f[0]["detail"])
        self.assertIn("clip", time_f[0]["scopes"])

    def test_server_media_groups_sequences_patterns_and_keeps_non_sequences_identical(self):
        # 1. Non-sequence folder keeps exact original output format.
        plain_dir = self.root / "plain_media"
        plain_dir.mkdir(parents=True, exist_ok=True)
        for name in ("card.png", "v1.png", "v2.png"):
            Image.new("RGB", (64, 36), (30, 80, 120)).save(plain_dir / name)
        self.write_made(str(plain_dir / "card.png"), {"how": "code", "ai_generated": False, "tool": "PIL"})
        plain_out = server.media(str(plain_dir))
        self.assertIn(f"{plain_dir / 'card.png'}: picture, 64x36, png, made with PIL", plain_out)
        self.assertIn(f"{plain_dir / 'v1.png'}: picture, 64x36, png", plain_out)
        self.assertIn(f"{plain_dir / 'v2.png'}: picture, 64x36, png", plain_out)
        self.assertEqual(len(plain_out.splitlines()), 3)

        # 2. Folder with 250 PNG frames + 6 alpha WebP frames + 1 wav: grouped before 200-cap, zero ffmpeg probes on frames.
        mat = self.root / "mat_seq" / "material"
        blend = self.root / "mat_seq" / "street.blend"
        blend.parent.mkdir(parents=True, exist_ok=True)
        blend.write_text("blend-v1")
        png_seq = self.make_seq("mat_seq/material", name="street-%04d.png", count=250, start_number=0, fps="24", size=(64, 36))
        webp_seq = self.make_seq("mat_seq/material", name="hud-%04d.webp", count=6, start_number=1, fps="24", size=(32, 18), alpha=True)
        wav = make_music(mat / "courtyard.wav", duration=2.0)
        self.write_made(png_seq["pattern"], {
            "how": "code", "ai_generated": False, "tool": "Blender Cycles",
            "shot": self.base_shot(
                take="preview", stage="preview", frames=[0, 250], fps="24", size=[192, 108],
                inputs={"../street.blend": self.stamp(blend)},
            ),
        })
        self.write_made(webp_seq["pattern"], {
            "how": "code", "ai_generated": False, "tool": "Remotion",
            "shot": self.base_shot(
                id="hud", take="v1", stage="final", frames=[1, 7], fps="24", size=[32, 18], alpha=True,
            ),
        })

        with mock.patch("framx.media.probe", wraps=media.probe) as spy_probe:
            listed = server.media(str(mat))
            # Only courtyard.wav is probed via ffmpeg; none of the 256 sequence frames are probed.
            self.assertEqual([Path(c.args[0]).name for c in spy_probe.call_args_list], [wav.name])

        lines = listed.splitlines()
        self.assertEqual(len(lines), 3)
        self.assertNotIn("more files not shown", listed)
        png_line = next(ln for ln in lines if "street-%04d.png" in ln)
        self.assertIn("sequence, 250 frames (0-249), 64x36, png, 24 fps (10.42 s)", png_line)
        self.assertIn("made with Blender Cycles", png_line)
        self.assertIn("shot courtyard (take preview, preview for 192x108, fresh)", png_line)

        webp_line = next(ln for ln in lines if "hud-%04d.webp" in ln)
        self.assertIn("sequence, 6 frames (1-6), 32x18, webp with alpha, 24 fps (0.25 s)", webp_line)
        self.assertIn("made with Remotion", webp_line)
        self.assertIn("shot hud (take v1, final, fresh)", webp_line)

        # Touch input -> server.media reports stale freshness on both folder and direct %04d pattern lookup.
        blend.write_text("blend-v2")
        direct = server.media(png_seq["pattern"])
        self.assertIn("shot courtyard (take preview, preview for 192x108, stale: street.blend changed)", direct)
        self.assertIn("250 frames (0-249)", direct)

        # Missing frame in direct pattern lookup reports missing count.
        Path(png_seq["pattern"] % 10).unlink()
        direct_gap = server.media(png_seq["pattern"])
        self.assertIn("249 frames (0-249, missing 1)", direct_gap)

        # Non-matching pattern raises ToolError explaining no frames match.
        with self.assertRaisesRegex(server.ToolError, "no frames match sequence pattern"):
            server.media(str(mat / "absent-%04d.png"))

    def test_export_sequence_ai_notes_otio_link_metadata_and_warnings(self):
        proj = self.root / "exp" / "scene.blend"
        ov_src = self.root / "exp" / "hud.tsx"
        proj.parent.mkdir(parents=True, exist_ok=True)
        proj.write_text("blend-v1")
        ov_src.write_text("hud-v1")

        # Linked preview sequence video clip (also marked AI-generated to verify sequence AI note bug fix)
        # + linked final sequence overlay whose project input becomes stale before export.
        seq_v = self.make_seq("exp/v1/material", count=12, fps="12", size=(64, 36))
        seq_o = self.make_seq("exp/ov/material", name="hud-%04d.png", count=12, fps="12", size=(32, 18), alpha=True)
        self.write_made(seq_v["pattern"], {
            "how": "generate", "ai_generated": True, "model": "seedance-test",
            "shot": self.base_shot(
                id="courtyard", take="preview", stage="preview", frames=[0, 12], fps="12", size=[128, 72],
                project="../../scene.blend", timing={"open": 9},
            ),
        })
        self.write_made(seq_o["pattern"], {
            "how": "code", "ai_generated": False, "tool": "Remotion",
            "shot": self.base_shot(
                id="hud", take="v1", stage="final", frames=[0, 12], fps="12", size=[32, 18], alpha=True,
                project="../../hud.tsx", inputs={"../../hud.tsx": self.stamp(ov_src)}, timing={"pop": 4},
            ),
        })
        out = self.root / "exp_clip.mp4"
        render.render_timeline({
            "fps": 12, "captions": False,
            "video": [{"sequence": seq_v}],
            "overlays": [{"sequence": seq_o, "start": 0.0, "end": 1.0, "box": [0.1, 0.1, 0.4, 0.4]}],
        }, out, use_defaults=False)

        # Touch overlay input before export -> stale warning on overlay while sequence frames still match identity.
        ov_src.write_text("hud-v2")
        res = export.export(out)
        notes = "\n".join(res["notes"])
        # Sequence AI provenance note preserved (read before ProRes swap).
        self.assertIn("AI-generated material, with how each was made in the .made.json beside it: street-%04d.png (seedance-test)", notes)
        # Linked shot summary + explicit preview and stale warnings.
        self.assertIn("Linked shots", notes)
        self.assertIn("Warning: video clip 1 (shot courtyard, take preview) is a preview take", notes)
        self.assertIn("Warning: overlay 1 (shot hud, take v1) is stale", notes)
        self.assertIn("hud.tsx", notes)

        # OTIO carries metadata.framx.link on both video clip and overlay.
        otio_doc = json.loads(Path(res["otio"]).read_text())
        tracks = {t["name"]: t for t in otio_doc["tracks"]["children"]}
        v1_link = tracks["V1"]["children"][0]["metadata"]["framx"]["link"]
        self.assertEqual(v1_link, {
            "id": "courtyard", "take": "preview", "stage": "preview",
            "project": str(proj.resolve()), "timing": {"open": 9},
        })
        v2_link = tracks["V2"]["children"][0]["metadata"]["framx"]["link"]
        self.assertEqual(v2_link, {
            "id": "hud", "take": "v1", "stage": "final",
            "project": str(ov_src.resolve()), "timing": {"pop": 4},
        })

        # Additivity: plain export has no link metadata or linked-shot notes.
        plain_out = self.root / "exp_plain.mp4"
        render.render_timeline(
            {"size": "64x36", "fps": 12, "captions": False, "video": [{"color": "#112233", "duration": 1.0}]},
            plain_out, use_defaults=False,
        )
        plain_exp = export.export(plain_out)
        self.assertFalse(any("Linked shots" in x or "preview take" in x for x in plain_exp["notes"]))
        plain_otio = json.loads(Path(plain_exp["otio"]).read_text())
        self.assertNotIn("link", plain_otio["tracks"]["children"][0]["children"][0]["metadata"].get("framx", {}))

    def test_history_snapshot_revert_warning_and_review_state(self):
        proj = self.root / "rev_app" / "street.blend"
        ov_proj = self.root / "rev_app" / "hud.tsx"
        proj.parent.mkdir(parents=True, exist_ok=True)
        proj.write_text("blend-v1")
        ov_proj.write_text("hud-v1")

        seq_v = self.make_seq("rev_app/v1/material", count=24, fps="12", size=(64, 36))
        seq_o = self.make_seq("rev_app/ov/material", name="hud-%04d.png", count=12, fps="12", size=(32, 18), alpha=True)
        self.write_made(seq_v["pattern"], {
            "how": "code", "ai_generated": False, "tool": "Blender Cycles",
            "shot": self.base_shot(
                id="courtyard", take="v1", stage="final", frames=[0, 24], fps="12", size=[64, 36],
                project="../../street.blend", inputs={"../../street.blend": self.stamp(proj)},
                timing={"fold_start": 6, "open": 18}, protect=[[0, 6], [18, 24]],
                params={"start": 6, "samples": 8},
            ),
        })
        self.write_made(seq_o["pattern"], {
            "how": "code", "ai_generated": False, "tool": "Remotion",
            "shot": self.base_shot(
                id="hud", take="hud_prev", stage="preview", frames=[0, 12], fps="12", size=[64, 36], alpha=True,
                project="../../hud.tsx", timing={"pop": 6}, params={"theme": "dark"},
            ),
        })

        out = self.root / "app_courtyard.mp4"
        tl1 = {
            "size": "64x36", "fps": 12, "captions": False,
            "video": [{"sequence": seq_v}],
            "overlays": [{"sequence": seq_o, "start": 0.5, "end": 1.5, "box": [0.1, 0.1, 0.4, 0.4]}],
        }
        render.render_timeline(tl1, out, use_defaults=False)

        # 1. review.state exposes shot info on linked clips and overlays.
        st1 = review.state(str(out))
        clip_shot = st1["clips"][0]["shot"]
        self.assertEqual(clip_shot["id"], "courtyard")
        self.assertEqual(clip_shot["take"], "v1")
        self.assertEqual(clip_shot["stage"], "final")
        self.assertEqual(clip_shot["status"], "ok")
        self.assertEqual(clip_shot["reasons"], [])
        self.assertEqual(clip_shot["marks"], {"fold_start": 0.5, "open": 1.5})
        self.assertEqual(clip_shot["params"], {"start": 6, "samples": 8})
        self.assertEqual(clip_shot["project"], str(proj.resolve()))

        ov_shot = st1["overlays"][0]["shot"]
        self.assertEqual(st1["overlays"][0]["made"], "made with Remotion")
        self.assertEqual(ov_shot["id"], "hud")
        self.assertEqual(ov_shot["take"], "hud_prev")
        self.assertEqual(ov_shot["stage"], "preview")
        self.assertEqual(ov_shot["status"], "preview")
        self.assertEqual(ov_shot["marks"], {"pop": 1.0})
        self.assertEqual(ov_shot["params"], {"theme": "dark"})
        self.assertEqual(ov_shot["project"], str(ov_proj.resolve()))

        # 2. App preview of a trimmed draft reports moved marks & protected range via shots.
        lock = threading.Lock()
        prev_file = self.root / "draft_preview.mp4"
        prev_res = review.preview(str(out), {
            "version": st1["version"],
            "clips": [{"i": 0, "in": 0.25, "out": 2.0}],
            "settings": {"size": "64x36", "fit": "crop", "focus": [0.5, 0.5], "captions": False},
        }, prev_file, lock)
        self.assertEqual(
            [r["code"] for r in prev_res["shots"]["video clip 1"]["reasons"]],
            ["protect_trimmed", "timing_moved"],
        )

        # 3. Render v2 (adds a closing colour clip) -> v1 snapshot records sequence identities & shots.
        tl2 = {**tl1, "video": [{"sequence": seq_v}, {"color": "#000000", "duration": 0.5}]}
        render.render_timeline(tl2, out, use_defaults=False)
        rec2 = review.record(out)
        snap_v1 = rec2["history"][0]
        self.assertEqual(snap_v1["id"], "v1")
        self.assertEqual(len(snap_v1["sequences"]), 2)
        self.assertEqual(snap_v1["sequences"][0]["id"], "courtyard")
        self.assertEqual(snap_v1["sequences"][0]["take"], "v1")
        self.assertTrue(snap_v1["sequences"][0]["identity"])
        self.assertEqual(snap_v1["shots"][0]["marks"], {"fold_start": 0.5, "open": 1.5})

        # 4. Mutate a frame of v1's sequence on disk, then revert to v1 -> warns clearly and keeps saves working!
        Image.new("RGB", (64, 36), (255, 40, 40)).save(seq_v["pattern"] % 3)
        rev = review.revert(str(out), "v1", lock)
        self.assertEqual(rev["reverted"], "v1")
        self.assertIn("warning", rev)
        self.assertIn("courtyard", rev["warning"])
        self.assertIn("street-%04d.png", rev["warning"])
        self.assertEqual(len(rev["state"]["clips"]), 1)

        # Saving an edit after the warned revert still works cleanly.
        saved = review.save(str(out), {
            "version": rev["state"]["version"],
            "clips": [{"i": 0, "in": 0.0, "out": 2.0}],
            "settings": {"size": "64x36", "fit": "crop", "focus": [0.5, 0.5], "captions": False},
        }, lock)
        self.assertEqual(len(saved["state"]["clips"]), 1)
        self.assertEqual(saved["state"]["clips"][0]["shot"]["status"], "ok")

        # Reverting to the snapshot made AFTER the disk mutation (frames unchanged since then) emits no warning.
        rev_clean = review.revert(str(out), saved["state"]["history"][0]["id"], lock)
        self.assertNotIn("warning", rev_clean)

    def test_narrow_linked_clip_clamps_to_stop_idx_under_tpad_clone(self):
        # 24 fps 2-clip timeline with snap="beats": clip 1 color ends just before a 120 BPM beat so snapping
        # rolls clip 2's in forward by ~1 frame while preserving its 24 output frames (source_range=(1, 24),
        # length 23), causing output frames 46 and 47 to both play source frame 23 via tpad clone.
        import numpy as np
        music = make_music(self.media_dir / "beat.wav", duration=6.0, bpm=120)
        base_seq = self.make_seq("tpad/v1/material", count=48, fps="24", size=(64, 36))
        self.write_made(base_seq["pattern"], {
            "how": "code", "ai_generated": False,
            "shot": self.base_shot(take="v1", stage="final", frames=[0, 48], fps="24", size=[64, 36]),
        })
        tl_base = {
            "size": "64x36", "fps": 24, "captions": False, "snap": "beats",
            "video": [{"color": "#101010", "duration": 0.984}, {"sequence": base_seq, "in": 0.0, "out": 1.0}],
            "audio": [{"source": str(music), "role": "music", "start": 0}],
        }
        out = self.root / "tpad.mp4"
        render.render_timeline(tl_base, out, use_defaults=False)

        rev_dir = self.root / "tpad" / "v2" / "material"
        rev_dir.mkdir(parents=True, exist_ok=True)
        rev_pat = str(rev_dir / "street-%04d.png")
        for i in range(48):
            if i == 23:
                Image.new("RGB", (64, 36), (255, 255, 255)).save(rev_pat % i)
            else:
                shutil.copyfile(base_seq["pattern"] % i, rev_pat % i)
        rev_seq = {"pattern": rev_pat, "start_number": 0, "count": 48, "fps": "24"}
        self.write_made(rev_pat, {
            "how": "code", "ai_generated": False,
            "shot": self.base_shot(
                take="v2", stage="final", frames=[0, 48], fps="24", size=[64, 36],
                base={"take": "v1", "pattern": "../../v1/material/street-%04d.png", "rendered": [[12, 24]]},
            ),
        })
        tl_rev = {**tl_base, "video": [{"color": "#101010", "duration": 0.984}, {"sequence": rev_seq, "in": 0.0, "out": 1.0}]}
        n_rev = timeline.normalize(tl_rev)
        from framx import sequence as seq_mod
        c2 = n_rev["video"][1]
        self.assertEqual(seq_mod.source_range(c2), (1, 24))
        self.assertEqual((c2["start"], c2["frames"]), (24, 24))

        dry = render.render_timeline(tl_rev, out, dry_run=True, use_defaults=False)
        self.assertEqual(dry["changed"]["ranges"], [[35, 48]])

        # Verify full decoded RGB frames match: both frame 46 and cloned tail frame 47 differ.
        out_rev = self.root / "tpad_rev.mp4"
        render.render_timeline(tl_rev, out_rev, use_defaults=False)
        def decode(p):
            raw = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(p), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
            return np.frombuffer(raw, dtype=np.uint8).reshape(-1, 36, 64, 3)
        a, b = decode(out), decode(out_rev)
        diff_frames = [i for i in range(len(a)) if np.abs(a[i].astype(int) - b[i].astype(int)).mean() > 10]
        self.assertEqual(diff_frames, [46, 47])
        for f in diff_frames:
            self.assertTrue(any(lo <= f < hi for lo, hi in dry["changed"]["ranges"]))

    def test_prev_match_shifted_multi_clip_and_cross_layer_pairing(self):
        seq = self.make_seq("pair/material", count=48, fps="24", size=(64, 36))
        shot = self.base_shot(frames=[0, 48], fps="24", size=[64, 36], timing={"a": 6, "b": 42})
        self.write_made(seq["pattern"], {"shot": shot})

        # Probe 5: inserting a 1 s intro before two clips of the same shot shifts them together.
        n_prev = timeline.normalize({
            "size": "64x36", "fps": 24,
            "video": [{"sequence": seq, "in": 0.0, "out": 1.0}, {"sequence": seq, "in": 1.0, "out": 2.0}],
        })
        n_shifted = timeline.normalize({
            "size": "64x36", "fps": 24,
            "video": [
                {"color": "#000000", "duration": 1.0},
                {"sequence": seq, "in": 0.0, "out": 1.0},
                {"sequence": seq, "in": 1.0, "out": 2.0},
            ],
        })
        st = records.status(n_shifted, prev={"timeline": n_prev})
        self.assertEqual(st["video clip 2"]["reasons"][0]["moved"], [{"mark": "a", "was": 0.25, "now": 1.25}])
        self.assertEqual(st["video clip 3"]["reasons"][0]["moved"], [{"mark": "b", "was": 1.75, "now": 2.75}])

        # Shifted + appended third clip: pair first two in order and leave third unmatched.
        n_shifted_plus = timeline.normalize({
            "size": "64x36", "fps": 24,
            "video": [
                {"color": "#000000", "duration": 1.0},
                {"sequence": seq, "in": 0.0, "out": 1.0},
                {"sequence": seq, "in": 1.0, "out": 2.0},
                {"sequence": seq, "in": 0.0, "out": 1.0},
            ],
        })
        st_plus = records.status(n_shifted_plus, prev={"timeline": n_prev})
        self.assertEqual(st_plus["video clip 2"]["reasons"][0]["moved"], [{"mark": "a", "was": 0.25, "now": 1.25}])
        self.assertEqual(st_plus["video clip 3"]["reasons"][0]["moved"], [{"mark": "b", "was": 1.75, "now": 2.75}])
        self.assertEqual(st_plus["video clip 4"]["reasons"], [])

        # Probe 6: keeping video clip 1 unchanged and adding overlay 1 must not trigger false timing_moved.
        out = self.root / "pair_ov.mp4"
        tl_one = {"size": "64x36", "fps": 24, "captions": False, "video": [{"sequence": seq}]}
        render.render_timeline(tl_one, out, use_defaults=False)
        tl_with_ov = {
            "size": "64x36", "fps": 24, "captions": False,
            "video": [{"sequence": seq}],
            "overlays": [{"sequence": seq, "start": 1.0, "end": 1.5, "box": [0, 0, 0.5, 0.5]}],
        }
        render.render_timeline(tl_with_ov, out, use_defaults=False)
        chk = capcheck.check_video(out, use_cloud=False)
        self.assertEqual([f for f in chk["findings"] if f["kind"] == "shot_timing"], [])

        # Moving a shot completely off video onto overlay still falls back across layers.
        n_only_ov = timeline.normalize({
            "size": "64x36", "fps": 24,
            "video": [{"color": "#000000", "duration": 3.0}],
            "overlays": [{"sequence": seq, "start": 1.0, "end": 3.0, "box": [0, 0, 0.5, 0.5]}],
        })
        st_moved_layer = records.status(n_only_ov, prev={"timeline": timeline.normalize(tl_one)})
        self.assertEqual([r["code"] for r in st_moved_layer["overlay 1"]["reasons"]], ["timing_moved"])

    def test_reversed_and_discrete_timing_marks_match_decoded_frames(self):
        import numpy as np
        def tagged_seq(rel: str, count: int) -> dict:
            folder = self.root / rel
            folder.mkdir(parents=True, exist_ok=True)
            pat = str(folder / "f-%04d.png")
            for i in range(count):
                Image.new("RGB", (32, 32), (i * 10, 128, 128)).save(pat % i)
            return {"pattern": pat, "start_number": 0, "count": count, "fps": "24"}

        def to_movie(seq: dict, dst: Path) -> Path:
            subprocess.run([
                media.ffmpeg(), "-v", "error", "-y", "-framerate", "24", "-i", seq["pattern"],
                "-c:v", "libx264", "-crf", "0", "-pix_fmt", "yuv420p", str(dst),
            ], check=True)
            return dst

        def decode_idx(mp4: Path) -> list[int]:
            raw = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(mp4), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
            arr = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 32, 32, 3)
            return [round(float(f[16, 16, 0]) / 10) for f in arr]

        s12 = tagged_seq("rev_marks/s12", 12)
        s24 = tagged_seq("rev_marks/s24", 24)
        self.write_made(s12["pattern"], {"shot": self.base_shot(frames=[0, 12], fps="24", size=[32, 32],
                                                                timing={"f0": 0, "f1": 1, "f6": 6, "f11": 11})})
        m12 = to_movie(s12, self.media_dir / "m12.mp4")
        m24 = to_movie(s24, self.media_dir / "m24.mp4")
        self.write_made(str(m12), {"shot": self.base_shot(frames=[0, 12], fps="24", size=[32, 32],
                                                          timing={"f0": 0, "f6": 6, "f11": 11, "half": 6.5})})
        self.write_made(str(m24), {"shot": self.base_shot(frames=[0, 24], fps="24", size=[32, 32],
                                                          timing={"f6": 6, "f12": 12, "f18": 18, "f22": 22})})

        checks_cases = [
            ("rev_mov_1x", {"size": "32x32", "fps": 24, "captions": False,
                            "video": [{"source": str(m12), "in": 0.0, "out": 0.5, "reverse": True}]},
             24, {"f11": 0.0, "f6": round(5 / 24, 6), "f0": round(11 / 24, 6)}),
            ("rev_mov_2x_trim", {"size": "32x32", "fps": 24, "captions": False,
                                 "video": [{"source": str(m24), "in": 0.25, "out": 1.0, "speed": 2, "reverse": True}]},
             24, {"f22": 0.0, "f18": round(2 / 24, 6), "f12": round(5 / 24, 6), "f6": round(8 / 24, 6)}),
            ("rev_seq_0.5x", {"size": "32x32", "fps": 24, "captions": False,
                              "video": [{"sequence": s12, "speed": 0.5, "reverse": True}]},
             24, {"f11": 0.0, "f0": round(22 / 24, 6)}),
            ("rev_seq_24to30", {"size": "32x32", "fps": 30, "captions": False,
                                "video": [{"sequence": s12, "reverse": True}]},
             30, {"f1": 0.4, "f11": 0.0, "f0": round(14 / 30, 6)}),
        ]
        for label, tl, fps_val, expected in checks_cases:
            with self.subTest(case=label):
                out = self.root / f"{label}.mp4"
                res = render.render_timeline(tl, out, use_defaults=False)
                decoded = decode_idx(out)
                marks = res["shots"]["video clip 1"]["marks"]
                for k, exp_t in expected.items():
                    self.assertEqual(marks[k], exp_t)
                    frame_num = int(k[1:])
                    self.assertEqual(round(decoded.index(frame_num) / fps_val, 6), exp_t)
                if label == "rev_mov_1x":
                    # Fractional float mark keeps continuous reverse mapping (clip_end_s - dt).
                    self.assertEqual(marks["half"], round(0.5 - 6.5 / 24, 6))

    def test_non_looping_movie_overlay_omitting_end_caps_used_range(self):
        mov_short = make_video(self.media_dir / "short_ov.mp4", duration=0.5, size="64x36", fps=24, silent=True)
        self.write_made(str(mov_short), {"shot": self.base_shot(id="hud", frames=[100, 112], fps="24", size=[64, 36], timing={"mid": 106})})
        tl = {
            "size": "64x36", "fps": 24, "captions": False,
            "video": [{"color": "#101010", "duration": 2.0}],
            "overlays": [{"source": str(mov_short), "start": 0.0, "box": [0, 0, 0.5, 0.5]}],
        }
        n = timeline.normalize(tl)
        st = records.status(n)["overlay 1"]
        self.assertEqual(st["used_frames"], [100, 112])
        self.assertEqual(st["reasons"], [])
        self.assertEqual(st["status"], "ok")
        self.assertEqual(st["marks"], {"mid": 0.25})

        # Movie file longer than shot.frames still flags genuine range_outside.
        mov_long = make_video(self.media_dir / "long_ov.mp4", duration=2.0, size="64x36", fps=24, silent=True)
        self.write_made(str(mov_long), {"shot": self.base_shot(id="hud2", frames=[0, 24], fps="24", size=[64, 36])})
        n_over = timeline.normalize({
            "size": "64x36", "fps": 24,
            "video": [{"color": "#101010", "duration": 2.0}],
            "overlays": [{"source": str(mov_long), "start": 0.0, "box": [0, 0, 0.5, 0.5]}],
        })
        st_over = records.status(n_over)["overlay 1"]
        self.assertEqual([r["code"] for r in st_over["reasons"]], ["range_outside"])
        self.assertEqual(st_over["used_frames"], [0, 48])

    def test_full_render_clears_frames_changed_while_dry_run_flags_it(self):
        seq = self.make_seq("inplace/material", count=12, fps="12", size=(64, 36))
        self.write_made(seq["pattern"], {"shot": self.base_shot(id="ip", frames=[0, 12], fps="12", size=[64, 36])})
        tl = {"size": "64x36", "fps": 12, "captions": False, "video": [{"sequence": seq}]}
        out = self.root / "inplace.mp4"
        render.render_timeline(tl, out, use_defaults=False)

        # In-place rewrite of frame 0.
        Image.new("RGB", (64, 36), (255, 255, 255)).save(seq["pattern"] % 0)
        dry = render.render_timeline(tl, out, dry_run=True, use_defaults=False)
        self.assertEqual([r["code"] for r in dry["shots"]["video clip 1"]["reasons"]], ["frames_changed"])

        full = render.render_timeline(tl, out, dry_run=False, use_defaults=False)
        self.assertEqual(full["shots"]["video clip 1"]["status"], "ok")
        self.assertEqual(full["shots"]["video clip 1"]["reasons"], [])
        self.assertNotIn("frames changed on disk", render.report(full))

    def test_media_grouping_preserves_independent_stills_and_handles_gapped_sequences(self):
        # 1. Repeated generate outputs (card.png, card-2..4.png with per-file .made.json and varying sizes) stay separate.
        gen_dir = self.root / "gen_stills"
        gen_dir.mkdir(parents=True, exist_ok=True)
        for name, sz in [("card.png", (64, 96)), ("card-2.png", (128, 72)), ("card-3.png", (64, 64)), ("card-4.png", (96, 64))]:
            Image.new("RGB", sz, (40, 80, 120)).save(gen_dir / name)
            self.write_made(str(gen_dir / name), {"how": "generate", "ai_generated": True, "model": "seedream"})
        listed_gen = server.media(str(gen_dir))
        self.assertEqual(len(listed_gen.splitlines()), 4)
        for name, (w, h) in [("card.png", (64, 96)), ("card-2.png", (128, 72)), ("card-3.png", (64, 64)), ("card-4.png", (96, 64))]:
            self.assertIn(f"{gen_dir / name}: picture, {w}x{h}, png, AI-generated with seedream", listed_gen)

        # 2. Differently sized zero-padded stills and two-file pairs without pattern .made.json stay separate.
        stills_dir = self.root / "diff_stills"
        stills_dir.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 36), (10, 20, 30)).save(stills_dir / "slide-01.png")
        Image.new("RGB", (36, 64), (10, 20, 30)).save(stills_dir / "slide-02.png")
        Image.new("RGB", (64, 36), (10, 20, 30)).save(stills_dir / "slide-03.png")
        Image.new("RGB", (64, 36), (10, 20, 30)).save(stills_dir / "pair-01.png")
        Image.new("RGB", (64, 36), (10, 20, 30)).save(stills_dir / "pair-02.png")
        # Unnumbered sibling prevents grouping even without per-file .made.json.
        for name in ("hero.png", "hero-2.png", "hero-3.png", "hero-4.png"):
            Image.new("RGB", (64, 36), (20, 30, 40)).save(stills_dir / name)
        listed_stills = server.media(str(stills_dir))
        self.assertNotIn("sequence", listed_stills)
        self.assertEqual(len(listed_stills.splitlines()), 9)

        # 3. Gapped sequence with valid shot record merges in folder mode and does not blame the valid record.
        gap_seq = self.make_seq("gap_ok/material", name="street-%04d.png", count=24, start_number=0, fps="24", size=(64, 36))
        self.write_made(gap_seq["pattern"], {"shot": self.base_shot(id="courtyard", frames=[0, 24], fps="24", size=[64, 36])})
        Path(gap_seq["pattern"] % 10).unlink()
        folder_gap = server.media(str(self.root / "gap_ok" / "material"))
        direct_gap = server.media(gap_seq["pattern"])
        self.assertEqual(len(folder_gap.splitlines()), 1)
        self.assertEqual(folder_gap, direct_gap)
        self.assertIn("23 frames (0-23, missing 1)", folder_gap)
        self.assertIn("incomplete: 1 frame missing", folder_gap)
        self.assertNotIn("shot record invalid", folder_gap)
        self.assertNotIn("fresh", folder_gap)

        # 4. Gapped sequence whose count equals shot.frames length must never be reported fresh.
        gappy_seq = self.make_seq("gappy/material", name="f-%04d.png", count=10, start_number=0, fps="24", size=(64, 36))
        self.write_made(gappy_seq["pattern"], {"shot": self.base_shot(id="gappy", frames=[0, 9], fps="24", size=[64, 36])})
        Path(gappy_seq["pattern"] % 5).unlink()
        gappy_out = server.media(gappy_seq["pattern"])
        self.assertIn("9 frames (0-9, missing 1)", gappy_out)
        self.assertNotIn("fresh", gappy_out)
        self.assertIn("missing 1", gappy_out)

    def test_report_preview_frames_capcheck_preview_export_notes_and_movie_revert(self):
        proj = self.root / "msg" / "scene.blend"
        proj.parent.mkdir(parents=True, exist_ok=True)
        proj.write_text("v1")
        pseq = self.make_seq("msg/prev/material", count=24, fps="12", size=(64, 36))
        self.write_made(pseq["pattern"], {
            "how": "code", "ai_generated": False,
            "shot": self.base_shot(
                take="preview", stage="preview", frames=[0, 24], fps="12", size=[192, 108],
                project="../../scene.blend", inputs={"../../scene.blend": self.stamp(proj)},
                timing={"open": 12}, protect=[[0, 6]],
                rebuild=["blender", "-b", "scene.py", "--width", "640"],
            ),
        })
        out = self.root / "msg.mp4"
        tl = {"fps": 12, "captions": False, "video": [{"sequence": pseq}]}

        # preview_frames dry-run report includes linked-shot lines with next steps and no duplicated take name.
        pf = render.render_timeline(tl, self.root / "msg_pf.mp4", dry_run=True, preview_frames=[0, 12], use_defaults=False)
        pf_txt = render.report(pf)
        self.assertIn("Range preview [0, 12)", pf_txt)
        self.assertIn("shot courtyard (video clip 1, take preview)", pf_txt)
        self.assertNotIn("take 'preview'", pf_txt)
        self.assertIn("render final 192x108 frames", pf_txt)

        # capcheck shot_preview does not append preview's own rebuild command, while shot_source_changed keeps it.
        render.render_timeline(tl, out, use_defaults=False)
        proj.write_text("v2")
        chk = capcheck.check_video(out, use_cloud=False)
        by_kind = {f["kind"]: f["detail"] for f in chk["findings"] if f["kind"].startswith("shot_")}
        self.assertIn("scene.blend", by_kind["shot_preview"])
        self.assertNotIn("--width 640", by_kind["shot_preview"])
        self.assertIn("--width 640", by_kind["shot_source_changed"])

        # export.notes_for distinguishes frames_changed vs source_changed and adds next step on timing warnings.
        notes_src = "\n".join(export.export(out)["notes"])
        self.assertIn("re-render the take, render the edit and export again before finishing.", notes_src)

        # Linked movie shot trimmed into protected range and touched on disk exercises frames_changed + timing notes.
        fmov = make_video(self.media_dir / "msg_final_src.mp4", duration=2.0, size="64x36", fps=12, silent=True)
        self.write_made(str(fmov), {
            "how": "code", "ai_generated": False,
            "shot": self.base_shot(take="v1", stage="final", frames=[0, 24], fps="12", size=[64, 36], protect=[[0, 6]]),
        })
        out_f = self.root / "msg_final.mp4"
        render.render_timeline({"size": "64x36", "fps": 12, "captions": False, "video": [{"source": str(fmov), "in": 0.25, "out": 2.0}]},
                               out_f, use_defaults=False)
        st_fm = fmov.stat()
        os.utime(fmov, ns=(st_fm.st_atime_ns, st_fm.st_mtime_ns + 5_000_000))
        notes_fc = "\n".join(export.export(out_f)["notes"])
        self.assertIn("render the edit and export again before finishing.", notes_fc)
        self.assertIn("adjust the clip or shot timing and export again", notes_fc)

        # review.revert on a modified linked movie shot says "shot media changed on disk", not "sequence frames".
        mov = make_video(self.media_dir / "rev_mov.mp4", duration=1.0, size="64x36", fps=12, silent=True)
        self.write_made(str(mov), {"shot": self.base_shot(id="rmov", take="v1", stage="final", frames=[0, 12], fps="12", size=[64, 36])})
        out_rm = self.root / "rev_mov_out.mp4"
        tl_m1 = {"size": "64x36", "fps": 12, "captions": False, "video": [{"source": str(mov)}]}
        tl_m2 = {"size": "64x36", "fps": 12, "captions": False, "video": [{"source": str(mov)}, {"color": "#000000", "duration": 0.5}]}
        render.render_timeline(tl_m1, out_rm, use_defaults=False)
        render.render_timeline(tl_m2, out_rm, use_defaults=False)
        st_m = mov.stat()
        os.utime(mov, ns=(st_m.st_atime_ns, st_m.st_mtime_ns + 5_000_000))
        rev = review.revert(str(out_rm), "v1", threading.Lock())
        self.assertIn("shot media changed on disk", rev["warning"])
        self.assertNotIn("sequence frames changed on disk", rev["warning"])

    def test_paris_build_check_and_scene_helpers(self):
        import ast
        import importlib.util

        def load_mod(name: str, rel: str):
            path = Path(__file__).resolve().parents[1] / rel
            spec = importlib.util.spec_from_file_location(name, path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod

        paris_build = load_mod("paris_build_test", "eval/paris/build.py")
        paris_check = load_mod("paris_check_test", "eval/paris/check.py")

        # 1. scene.py: render_window without --base always returns (0, 288); --end 288 rejected.
        scene_src = (Path(__file__).resolve().parents[1] / "eval/paris/scene.py").read_text()
        self.assertIn("0 <= args.start < args.end < 288", scene_src)
        tree = ast.parse(scene_src)
        ns = {"Path": Path, "json": json}
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name in ("base_timing", "render_window"):
                exec(compile(ast.Module(body=[node], type_ignores=[]), "scene.py", "exec"), ns)
        self.assertEqual(ns["render_window"](60, 216, None), (0, 288))
        self.assertEqual(ns["render_window"](72, 200, None), (0, 288))
        self.assertEqual(ns["render_window"](96, 216, None), (0, 288))

        # 2. build.py: default width >= 1920 (e.g. 2560x1440) sets final size=[2560, 1440]; rebuild_command uses build.py --rebuild.
        cmd = paris_build.rebuild_command(
            self.root / "rev", self.root / "orig",
            stage="final", final_size=[2560, 1440], take="rev", blender_py="/opt/bpy/python",
        )
        self.assertIn("--rebuild", cmd)
        self.assertIn("--blender-py", cmd)
        self.assertIn("/opt/bpy/python", cmd)
        self.assertIn("2560x1440", cmd)

        # Default branch for 2560x1440 writes valid final shot record without failing validation.
        hi_dir = self.root / "hi_take"
        hi_dir.mkdir(parents=True)
        (hi_dir / "street.blend").write_text("blend")
        (hi_dir / "settings.json").write_text(json.dumps({
            "start": 72, "end": 216, "width": 2560, "samples": 1, "seed": 23, "device": "CPU", "clay": True,
        }))
        # Use 1 tiny 2560x1440 PNG copied via hardlink to keep the test instant.
        seed_hi = hi_dir / "street-0000.png"
        Image.new("RGB", (2560, 1440), (30, 40, 50)).save(seed_hi)
        for i in range(1, paris_build.FRAMES):
            os.link(seed_hi, hi_dir / f"street-{i:04d}.png")
        with mock.patch.object(paris_build.render, "render_timeline", return_value={"output": "x", "duration": 12.0}):
            paris_build.build(hi_dir)
        hi_made = records.made(hi_dir / "material" / "street-%04d.png")
        self.assertEqual(hi_made["shot"]["stage"], "final")
        self.assertEqual(hi_made["shot"]["size"], [2560, 1440])
        # Verify timeline.normalize accepts the generated 2560x1440 final shot record.
        n_hi = timeline.normalize(json.loads((hi_dir / "timeline.json").read_text()))
        self.assertEqual(n_hi["video"][0]["link"]["size"], [2560, 1440])

        # 3. build.py --base rejects mismatched width and incomplete rendered ranges BEFORE copying files.
        base_dir = self.root / "base_64"
        (base_dir / "material").mkdir(parents=True)
        Image.new("RGB", (96, 54), (10, 20, 30)).save(base_dir / "material" / "street-0000.png")
        self.write_made(str(base_dir / "material" / "street-%04d.png"), {
            "settings": {"start": 60, "end": 216, "width": 96},
            "shot": self.base_shot(frames=[0, 288], size=[96, 54], timing={"fold_start": 60, "open": 216}, params={"width": 96}),
        })
        bad_w = self.root / "bad_w"
        bad_w.mkdir()
        (bad_w / "street.blend").write_text("b")
        (bad_w / "settings.json").write_text(json.dumps({"start": 96, "end": 216, "width": 64, "samples": 1, "seed": 23}))
        with self.assertRaisesRegex(ValueError, "width 64 does not match base take width 96"):
            paris_build.build(bad_w, base=base_dir)
        self.assertFalse((bad_w / "material").exists())

        bad_rng = self.root / "bad_rng"
        bad_rng.mkdir()
        (bad_rng / "street.blend").write_text("b")
        (bad_rng / "settings.json").write_text(json.dumps({
            "start": 96, "end": 216, "width": 96, "samples": 1, "seed": 23, "rendered": [[72, 216]],
        }))
        with self.assertRaisesRegex(ValueError, r"do not cover required retiming window \[60, 216\)"):
            paris_build.build(bad_rng, base=base_dir)
        self.assertFalse((bad_rng / "material").exists())

        # 4. check.py: take_spec returns protect=None when omitted, reads legacy settings, preserves explicit [].
        t_no_prot = self.root / "chk_noprot"
        (t_no_prot / "material").mkdir(parents=True)
        self.write_made(str(t_no_prot / "material" / "street-%04d.png"), {
            "shot": self.base_shot(frames=[0, 288], size=[1920, 1080], timing={"fold_start": 60, "open": 216}),
        })
        spec_np = paris_check.take_spec(t_no_prot, default_start=72)
        self.assertIsNone(spec_np["protect"])
        self.assertEqual((spec_np["start"], spec_np["end"]), (60, 216))

        t_empty_prot = self.root / "chk_empty"
        (t_empty_prot / "material").mkdir(parents=True)
        self.write_made(str(t_empty_prot / "material" / "street-%04d.png"), {
            "shot": self.base_shot(frames=[0, 288], size=[1920, 1080], timing={"fold_start": 96, "open": 216}, protect=[]),
        })
        spec_ep = paris_check.take_spec(t_empty_prot, default_start=96)
        self.assertEqual(spec_ep["protect"], [])

        t_legacy = self.root / "chk_legacy"
        (t_legacy / "material").mkdir(parents=True)
        self.write_made(str(t_legacy / "material" / "street-%04d.png"), {
            "frames": [0, 288], "settings": {"start": 60, "end": 200, "width": 960},
        })
        spec_leg = paris_check.take_spec(t_legacy, default_start=72)
        self.assertEqual(spec_leg["start"], 60)
        self.assertEqual(spec_leg["end"], 200)
        self.assertEqual(spec_leg["size"], (960, 540))
        self.assertIsNone(spec_leg["protect"])

        # 5. End-to-end check.check() with omitted protect (derived from both takes) and explicit protect=[].
        import math as _math
        def make_poses(start_f: int, end_f: int, count: int) -> list[dict]:
            poses = []
            w_val = 4.55
            for i in range(count):
                t = max(0.0, min(1.0, (i - start_f) / (end_f - start_f)))
                ang = _math.radians(68) * t * t * (3 - 2 * t)
                wings = []
                for k in range(4):
                    side = -1 if k < 2 else 1
                    inner = k in (1, 2)
                    off = 1.5 if inner else 0.5
                    x = side * (2 * w_val - off * w_val * _math.cos(ang))
                    y = 21.0 - 0.5 * w_val * _math.sin(ang)
                    rz = (-side if inner else side) * ang
                    wings.append([x, y, 0.0, rz])
                poses.append({"camera": [0.0, -3.0, 1.0, 1.5, 0.0, 0.0, 31.0], "wings": wings})
            return poses

        def build_mini_take(name: str, start_f: int, end_f: int, changed_set: set[int], *, protect="omit") -> Path:
            d = self.root / name
            mat = d / "material"
            mat.mkdir(parents=True)
            for i in range(12):
                col = (200, 60, 40) if i in changed_set else (30, 80, 120)
                Image.new("RGB", (64, 36), col).save(mat / f"street-{i:04d}.png")
            wav = make_music(mat / "courtyard.wav", duration=0.5)
            sh = self.base_shot(take=name, frames=[0, 12], fps="24", size=[64, 36], timing={"fold_start": start_f, "open": end_f})
            if protect != "omit":
                sh["protect"] = protect
            self.write_made(str(mat / "street-%04d.png"), {"shot": sh})
            (d / "poses.json").write_text(json.dumps(make_poses(start_f, end_f, 12)))
            render.render_timeline({
                "size": "64x36", "fps": 24, "captions": False,
                "video": [{"sequence": {"pattern": str(mat / "street-%04d.png"), "start_number": 0, "count": 12, "fps": "24"}}],
                "audio": [{"source": str(wav), "role": "effect", "start": 0}],
            }, d / "courtyard.mp4", use_defaults=False)
            return d

        mini_base = build_mini_take("mini_base", 3, 9, set())
        mini_cut = build_mini_take("mini_cut", 6, 9, {3, 4, 5, 6, 7, 8})
        rep_derived = paris_check.check(mini_base, mini_cut, False)
        self.assertEqual(rep_derived["protected_frames_identical"], 6)
        self.assertEqual(rep_derived["source_frames_changed"], 6)

        # Explicit empty protect=[] allows changing frame 0 without falling back to base or derived ranges.
        mini_empty = build_mini_take("mini_empty", 6, 9, {0, 3, 4, 5, 6, 7, 8}, protect=[])
        rep_empty = paris_check.check(mini_base, mini_empty, False)
        self.assertEqual(rep_empty["protected_frames_identical"], 0)
        self.assertEqual(rep_empty["source_frames_changed"], 7)
