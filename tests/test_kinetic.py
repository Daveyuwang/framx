"""Play, revise and export motion titles as shots with an exact, shared frame clock."""
from concurrent.futures import CancelledError
import json
from pathlib import Path
import subprocess
import threading
from unittest import mock
from xml.etree import ElementTree

import numpy as np

from framx import export, headless, kinetic, local_cut, media, render, review, timeline, versions
from tests.helpers import IsolatedTestCase, make_music, make_video


def decoded(path):
    w, h = (media.probe(path)[k] for k in ("width", "height"))
    data = subprocess.check_output([media.ffmpeg(), "-v", "error", "-xerror", "-i", str(path),
                                    "-map", "0:v:0", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
    return np.frombuffer(data, dtype=np.uint8).reshape((-1, h, w, 3))


class TestKinetic(IsolatedTestCase):
    def test_motion_plan_honors_words_line_breaks_and_the_live_font(self):
        # Force a tokenizer boundary on either side of the center of a heading.
        with mock.patch.object(kinetic, "_word_edges", return_value={0, 3, 5, 7}):
            for text in ("读书会马上开始", "音乐会即将开始"):
                lines = kinetic._set(text, "headline", 1920*.42, .152*1080, 3)
                self.assertEqual([row for row, _ in lines], [text[:3], text[3:]])
        with mock.patch.object(kinetic, "_word_edges", return_value=None):
            fallback = kinetic._set("周末活动马上开始", "headline", 410, 95, 3)
            self.assertEqual("".join(row for row, _ in fallback), "周末活动马上开始")
        self.assertEqual([row for row, _ in kinetic._set("🎬 Go now 🔥", "headline", 600, 60, 3)], ["Go now"])  # emoji have no outlines
        for style in kinetic.STYLES:
            clip = {"title": ["LIVE\nNOW"], "motion": {"style": style}, "duration": 2}
            spec = {"video": [clip], "size": "640x360"}
            plan = headless.edit_video(self.out, timeline=spec, dry_run=True)
            self.assertFalse(self.out.exists())
            rows = plan["motion_layout"][0]["rows"]
            self.assertEqual([row["text"] for row in rows], ["LIVE", "NOW"])
            self.assertEqual(rows[0]["font_px"], rows[1]["font_px"])
            self.assertIn("top to bottom\nLIVE", headless.summary(plan, mcp=True))
        short = {"video":[{"title":["Read"], "motion":{"style":"wave"}, "duration":1}], "size":"480x270"}
        headless.edit_video(self.out, timeline=short, check="media", sidecars="none")
        target = self.root / "Later.mp4"
        changes = dict(video=self.out, replace_text=["Read", "Read\nmore"], check="media", sidecars="none")
        plan = headless.edit_video(target, **changes, dry_run=True)
        self.assertFalse(target.exists())
        headless.edit_video(target, **changes)
        saved = review.record(target)["timeline"]["video"][0]
        self.assertEqual(saved["motion_rows"], plan["motion_layout"][0]["rows"])
        self.assertEqual(saved["title"], ["Read\nmore"])
        self.assertEqual([row["text"] for row in saved["motion_rows"]], ["Read", "more"])

    def setUp(self):
        super().setUp()
        self.out = self.root / "Orbit.mp4"
        self.tl = {"size": "480x270", "fps": 24, "captions": False, "video": [
            {"title": ["Sound in orbit", "The opening"], "motion": {"style": "orbit"}, "duration": 1},
            {"title": ["让声音流动"], "motion": {"style": "wave", "accent": "#1454ff", "label": "第二章"},
             "background": "#faf5ef", "duration": 1},
            {"title": ["Layer by layer"], "motion": {"style": "stack"}, "duration": 1},
        ]}

    def test_spectrum_on_output_clock_and_opposite_phase_stereo(self):
        from fractions import Fraction
        from framx.sound import RATE
        t = np.arange(RATE * 3) / RATE
        mono = .3 * np.sin(2 * np.pi * 180 * t) * (t < 1) + .3 * np.sin(2 * np.pi * 3200 * t) * (t >= 2)
        pcm = np.column_stack((mono, -mono)).astype(np.float32)
        fps = Fraction(30000, 1001)
        levels = kinetic.spectrum(pcm, {"start": 0}, fps, 90)
        self.assertGreater(levels[16].max(), .65)
        self.assertEqual(levels[48].max(), 0)
        self.assertGreater(levels[70].argmax(), levels[16].argmax() + 8)
        part = kinetic.spectrum(pcm, {"start": 17, "motion_offset": 35}, fps, 24)
        np.testing.assert_array_equal(part, levels[52:76])

    def test_bars_follow_the_clip_clock_and_rest_on_silence(self):
        from framx.sound import RATE
        pcm = np.zeros((6*RATE, 2), np.float32)
        pcm[:RATE] = [.5, -.5]  # before this title
        pcm[2*RATE:3*RATE] = [.2, -.2]
        motion = {"style":"bars", "label":"FIELD NOTES", "sync":"mix"}
        clip = {"motion":motion, "start":24, "frames":120}
        levels = kinetic.spectrum(pcm, clip, 24, 120)
        self.assertEqual(levels[0,:20].max(), 0)
        self.assertGreater(levels[0,30], .5)
        self.assertEqual(levels[-1,-20:].max(), 0)
        seek = kinetic.spectrum(pcm, {**clip, "motion_offset":41, "frames":79}, 24, 54)
        np.testing.assert_array_equal(levels[41:95], seek)
        spec = {"size":"480x270", "fps":24, "video":[{"title":["The Night Shift", "Maya Chen"], "duration":4, "motion":motion}]}
        with self.assertRaisesRegex(ValueError, "needs sound"):
            timeline.normalize(spec)
        spec["audio"] = [{"source":str(make_music(self.media_dir / "pulses.wav", duration=4)), "role":"music"}]
        headless.edit_video(self.out, timeline=spec, check="media", sidecars="none")
        full = decoded(self.out).astype(float)
        self.assertGreater(np.abs(full[0,120:210]-full[48,120:210]).mean(), 2)
        self.assertGreater(np.abs(full[0,222:]-full[-1,222:]).mean(), 1)
        preview = self.root / "part.mp4"
        render.render_timeline(spec, preview, preview_frames=[42, 58])
        self.assertLess(np.abs(full[42:58] - decoded(preview)).mean(), 4)
        self.assertEqual(headless.prepare_edit(self.out)["timeline"], spec)

    def test_audio_driven_titles_preview_revise_and_export_from_the_same_mix(self):
        music = make_music(self.media_dir / "sound.wav", duration=3)
        title = self.tl["video"][1]
        title["motion"]["sync"] = "mix"
        with self.assertRaisesRegex(ValueError, "needs sound"):
            timeline.normalize(self.tl)
        with self.assertRaisesRegex(ValueError, "sync"):
            kinetic.design({"style":"orbit","sync":"mix"}, "#222222", "title")
        self.tl["audio"] = [{"source":str(music), "role":"music"}]
        self.tl["video"][2] = {**title, "title":title["title"][:]}
        self.tl["audio"][0]["end"] = 2
        headless.edit_video(self.out, timeline=self.tl, check="media")
        full = decoded(self.out).astype(float)
        # These two titles have the same text and style but only the first has music.
        art = full[:, :, 264:]
        self.assertGreater(np.abs(art[24]-art[48+14]).mean(), 2)
        self.assertLess(np.abs(art[48+12]-art[48+17]).mean(), 1)
        preview = self.root / "part.mp4"
        render.render_timeline(self.tl, preview, preview_frames=[29, 44])
        self.assertLess(np.abs(full[29:44] - decoded(preview)).mean(), 4)
        folder = Path(export.export(self.out)["folder"])
        sources = list((folder / "titles").glob("wave-*.mov"))
        self.assertEqual(len(sources), 2)
        pictures = [decoded(source).astype(float) for source in sources]
        for start in (24, 48):
            self.assertLess(min(np.abs(full[start:start+24]-pic).mean() for pic in pictures), 5)
        self.tl["audio"][0]["end"] = 3
        self.tl["audio"][0]["start"] = 1.5
        new = self.root / "remix.mp4"
        result = headless.edit_video(new, base=self.out, version=str(self.out.stat().st_mtime_ns),
                                     timeline=self.tl, check="media")
        self.assertNotIn(result.get("reused"), ("picture", "movie"))
        self.assertGreater(np.abs(decoded(new)[24, :, 264:]-art[24]).mean(), 2)

    def test_dynamic_geometry_cover_and_draft_at_the_actual_frame(self):
        result = headless.edit_video(self.out, timeline=self.tl, check="media")
        self.assertEqual(result["frames"], 72)
        self.assertEqual(headless.prepare_edit(self.out)["timeline"], self.tl)
        self.assertEqual([c["motion"]["style"] for c in review.state(str(self.out))["clips"]], list(kinetic.STYLES[:3]))
        full = decoded(self.out).astype(float)
        for start in (0, 24, 48):
            # The exported first frame already has a headline on the left.
            self.assertGreater(full[start, :, :230].std(), 8)
            self.assertGreater(np.abs(full[start+7, :, 260:] - full[start+22, :, 260:]).mean(), 2)
        preview = self.root / "part.mp4"
        render.render_timeline(self.tl, preview, preview_frames=[13, 32])
        part = decoded(preview).astype(float)
        self.assertEqual(len(part), 19)
        self.assertLess(np.abs(full[13:32]-part).mean(), 5)

    def test_edit_one_shot_and_compare_output_while_reusing_score(self):
        source = make_video(self.media_dir / "bed.mp4", duration=3)
        self.tl["audio"] = [{"source": str(source), "role": "music"}]
        first = headless.edit_video(self.out, timeline=self.tl, check="media")
        new = self.root / "Orbit-v2.mp4"
        r = headless.edit_video(new, base=self.out, version=first["version"], check="media",
            replace={"/video/1/title/0": "声音的形状", "/video/1/motion/accent": "#c73518"},
            rules={"version": 1, "preserve": [{"track": "mix"}],
                   "require": [{"op": "change_within", "track": "picture", "window_s": [1, 2]}]})
        self.assertEqual(r["reused"], "mix")
        self.assertEqual(r["comparison"]["verification"], "pass", r["comparison"])
        self.assertEqual(headless.prepare_edit(new)["timeline"]["video"][1]["title"][0], "声音的形状")
        self.assertEqual(headless.prepare_edit(self.out)["timeline"], self.tl)
        result = versions.deliver_versions(new, self.root / "sizes", ["270x480", "320x320"], version=r["version"])
        for row in result["versions"]:
            self.assertEqual(row["mix"], "pass")
            frames = decoded(row["output"])
            self.assertEqual(len(frames), 72)
            mid = len(frames[0])//2
            self.assertGreater(frames[12, :mid].std(), 8)
            self.assertGreater(frames[12, mid:].std(), 8)

    def test_export_includes_motion_and_metadata_in_both_projects(self):
        self.tl["video"].append({"title":["Reprise"], "duration":1, "background":"#172033",
                                 "motion":{"style":"marquee", "accent":"#EEA648"}})
        self.tl["video"].append({"title":["Low water"], "duration":1, "background":"#062928",
                                 "motion":{"style":"ripple", "accent":"#BCEFE7"}})
        self.tl["video"].append({"title":["Field notes"], "duration":1, "motion":{"style":"bars"}})
        self.tl["video"][1]["transition"] = {"type": "fade", "duration": .25}
        headless.edit_video(self.out, timeline=self.tl, check="media")
        result = export.export(self.out)
        self.assertEqual(result["stills"], 0)
        assets = list((Path(result["folder"]) / "titles").glob("*.mov"))
        self.assertEqual(len(assets), len(kinetic.STYLES))
        xml = ElementTree.parse(result["fcpxml"])
        self.assertEqual(len(xml.findall(".//spine/asset-clip")), len(kinetic.STYLES))
        self.assertIn("让声音流动", [m.get("value") for m in xml.findall(".//marker")])
        otio = json.loads(Path(result["otio"]).read_text())
        clips = [x for x in otio["tracks"]["children"][0]["children"] if x["OTIO_SCHEMA"] == "Clip.1"]
        self.assertEqual([c["metadata"]["framx"]["motion"]["style"] for c in clips], list(kinetic.STYLES))
        for path in assets:
            movie = decoded(path)
            self.assertEqual(len(movie), 24)
            self.assertGreater(np.abs(movie[0].astype(float) - movie[-1]).mean(), 1)

    def test_ripple_poster_reflows_without_baking_the_lettering(self):
        from framx.ripple import Ripple
        words = ["无界", "新锐艺术展 · 9 月 3 日", "北馆"]
        motion = {"style":"ripple", "accent":"#BCEFE7"}
        for size in ((420,420), (360,640), (640,360)):
            poster = Ripple(size, words, motion, "#062928")
            self.assertEqual(len(poster.lines), 4 if size[1] == 640 else 3)
            if size[1] == 640:
                self.assertGreaterEqual(min(m.height for m, *_ in poster.lines[-2:]), 16)
            a = np.asarray(poster.frame(1.1, 4))
            b = np.asarray(poster.frame(2.4, 4))
            self.assertGreater(abs(a.astype(float)-b).mean(), 1)
            self.assertTrue(np.array_equal(a, np.asarray(poster.frame(1.1, 4))))
            for mask, _, left, top in poster.lines:
                self.assertGreater(min(left, top), 0)
                self.assertLess(left+mask.width, size[0])
                self.assertLess(top+mask.height, size[1])
                letters = np.asarray(mask) > 175
                self.assertTrue(letters.any())
                for frame in (a, b):
                    rgb = frame[top:top+mask.height, left:left+mask.width]
                    self.assertGreater(rgb[letters].mean(), 148)
        plan = {"size":"384x384", "fps":24, "video":[{"title":words[:2], "motion":motion,
                                                       "background":"#062928", "duration":1.5}]}
        first = headless.edit_video(self.out, timeline=plan, check="media")
        next_day = headless.edit_video(self.root / "Update.mp4", base=self.out, version=first["version"],
                                       replace={"/video/0/title/1":"新锐艺术展 · 9 月 4 日"}, check="media")
        still = headless.prepare_edit(next_day["output"])
        tall = headless.edit_video(self.root / "Display.mp4", base=next_day["output"], version=still["version"],
                                   replace={"/video/0/title":[*still["timeline"]["video"][0]["title"], "北馆"]}, size="360x640", check="media")
        self.assertEqual(tall["frames"], 36)
        self.assertFalse(tall["media"]["audio"])
        item = headless.prepare_edit(tall["output"])["timeline"]["video"][0]
        self.assertEqual(item["title"], ["无界", "新锐艺术展 · 9 月 4 日", "北馆"])
        self.assertEqual(item["motion"]["style"], "ripple")
        self.assertEqual(headless.prepare_edit(self.out)["timeline"]["video"][0]["title"], words[:2])

    def test_marquee_updates_invalidate_the_picture_and_keep_the_mix(self):
        n = timeline.normalize({"size":"360x640", "video":[{"title":["City Lights"], "duration":1,
                                                              "motion":{"style":"marquee"}}]})
        current = render.frame_layout(n, ([], n["caption_style"]))
        with mock.patch.dict(kinetic.ART_VERSION, {}, clear=True):
            original = render.frame_layout(n, ([], n["caption_style"]))
        self.assertNotEqual(current["parts"], original["parts"])
        self.assertNotEqual(current["streams"]["picture"], original["streams"]["picture"])
        self.assertEqual(current["streams"]["mix"], original["streams"]["mix"])

    def test_marquee_intro_hold_revise_and_recompose(self):
        from framx import marquee
        for words in (["CITY LIGHTS", "SATURDAY"], ["春日之声", "音乐会"]):
            for dims in ((360,640), (640,360), (420,420)):
                draft = marquee.Marquee(dims, words, {"label":"", "accent":"#EEA648"}, "#122445")
                cover = np.asarray(draft.frame(2.1, 4))
                start = np.asarray(draft.frame(.15, 4))
                end = np.asarray(draft.frame(3.7, 4))
                self.assertTrue(np.array_equal(cover, end))
                self.assertGreater(np.abs(cover.astype(float)-start).mean(), 4)
                for _, mask, top in draft.lines:
                    self.assertGreater(top, 0)
                    self.assertLess(top+mask.height, dims[1])
                    self.assertLess(mask.width, .85*dims[0])
        card = {"size":"360x640", "video":[{"title":["CITY LIGHTS", "SATURDAY"], "motion":{"style":"marquee"},
                                               "background":"#101932", "duration":2}]}
        first = headless.edit_video(self.out, timeline=card, check="media")
        later = headless.edit_video(self.root / "Night.mp4", base=self.out, version=first["version"],
                                     replace={"/video/0/title/1":"SUNDAY"}, check="media")
        wide = headless.edit_video(self.root / "Banner.mp4", video=later["output"], size="640x360", check="media")
        self.assertEqual(first["frames"], wide["frames"])
        for movie in (first, later, wide):
            self.assertFalse(movie["media"]["audio"])
            self.assertIn("no audio stream", headless.summary(movie))
        shot = headless.prepare_edit(wide["output"])["timeline"]["video"][0]
        self.assertEqual(shot["title"], ["CITY LIGHTS", "SUNDAY"])
        self.assertEqual(shot["motion"]["style"], "marquee")

    def test_letters_that_a_typeface_lacks(self):
        title = lambda *words, style="marquee": {"title": [*words], "motion": {"style": style}, "duration": .5}
        # Impact has neither of these Vietnamese letters, so both cities used to show the same empty box.
        done = headless.edit_video(self.out, timeline={"size": "480x270", "fps": 10, "video": [title("Huế"), title("Huệ")]}, check="media")
        one, other = decoded(self.out)[[4, 9]].astype(int)
        self.assertGreater(np.abs(one - other).max(), 100)
        self.assertNotIn("empty boxes", str(done["notes"]))
        plan = headless.edit_video(self.root / "Next.mp4", timeline={"size": "480x270", "video": [title("Opening", "ก้าวแรก", style="orbit")]}, dry_run=True)
        self.assertIn("Motion titles cannot draw ก้าวแรก and show empty boxes", str(plan["notes"]))

    def test_automatic_layout_and_early_validation(self):
        for text in ["Sound in orbit", "让声音流动", "ふたつの音", "음악과 소리", "Mix 2026 / 节奏"]:
            for w, h in ((1280, 720), (720, 1280), (880, 880), (864, 1080)):
                rows = kinetic._layout((w, h), [text, "Private screening"], "STUDIO  /  02")
                titles = [s for k, s, *rest in rows if k == "headline"]
                if text == "让声音流动":
                    self.assertEqual(titles, [text])
                for _, _, _, (l, t, r, b), x, y in rows:
                    self.assertTrue(0 <= x < x+r-l < w and 0 <= y < y+b-t < h)
        for bad in [{"motion": "orbit"}, {"motion": {"style": "orbt"}}, {"motion": {"style": "orbit", "extra": 1}},
                    {"background": "blur"}, {"background": "#fff"},
                    {"motion": {"style": "wave", "accent": "#F!"}}, {"motion": {"style": "wave", "label": 2}},
                    {"title": ["A"*250]}]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                headless.edit_video(self.out, timeline={**self.tl, "video": [{**self.tl["video"][0], **bad}]}, dry_run=True)
        with self.assertRaisesRegex(ValueError, "title card"):
            timeline.normalize({"size": "480x270", "video": [{"color": "#123456", "motion": {"style": "stack"}}]})
        self.assertFalse(self.out.exists())

    def test_only_an_unchanged_local_selection_can_supply_title_audio(self):
        from framx import app
        service = app.App()
        bed = make_music(self.media_dir / "Jingle.wav", duration=2)
        form = {"title":["Launch"], "duration": 2, "size":"1080x1080", "motion":{"style":"wave", "sync":"mix"},
                "source":str(bed), "sound":str(bed)}
        with self.assertRaisesRegex(ValueError, "Choose a soundtrack"):
            local_cut.title_plan(form)
        with self.assertRaisesRegex(ValueError, "Choose it again"):
            service.chosen_sound(str(bed))
        handle = service.remember_sound(bed)
        track = service.chosen_sound(handle)
        self.assertEqual(track, bed.resolve())
        plan = local_cut.title_plan(form, soundtrack=track)
        self.assertEqual(plan["audio"][0]["source"], str(track))
        with self.assertRaisesRegex(ValueError, "Shorten"):
            local_cut.title_plan({**form, "duration":4}, soundtrack=track)
        bed.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Choose it again"):
            service.chosen_sound(handle)

    def test_no_paths_or_arbitrary_filters_from_title_form(self):
        body = {**self.tl["video"][0], "size": "1920x1080", "source": "/private", "filters": "bad",
                "title": ["../hello"], "output": "/outside.mp4"}
        result = local_cut.title_plan(body)
        self.assertFalse({"source", "filters", "output"} & result["video"][0].keys())
        for bad in [{"size": "512x200"}, {"duration": 0}, {"title": []}, {"title": ["   "]}, {"motion": {}}]:
            with self.assertRaises(ValueError):
                local_cut.new_title(self.root / "local", {**body, **bad})
        self.assertFalse(list((self.root / "local").glob("*/*.mp4")))

    def test_cancel_stops_before_publishing(self):
        event = threading.Event()
        original = kinetic.Card.frame
        def stop(*args):
            image = original(*args)
            event.set()
            return image
        with mock.patch.object(kinetic.Card, "frame", stop), self.assertRaises(CancelledError):
            headless.edit_video(self.out, timeline=self.tl, cancel=event, check="media")
        self.assertFalse(self.out.exists())
        self.assertFalse(render.record_path(self.out).exists())
