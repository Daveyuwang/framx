"""Real edits using ordinary agent input. A saved title must survive a new chat and a new frame."""
import asyncio
from fractions import Fraction
import json
from pathlib import Path
import subprocess
import sys
import unittest

import numpy as np
from mcp import Client

from framx import captioning, headless, media, render, review, review_frames, server, timeline, versions
from tests.helpers import NO_PINGFANG, PINGFANG, IsolatedTestCase, make_video


def lit_pixels(path, t, size):
    w, h = size
    p = media.capture([media.ffmpeg(), "-v", "error", "-ss", str(t), "-i", str(path), "-frames:v", "1",
                       "-pix_fmt", "gray", "-f", "rawvideo", "-"], check=True)
    return np.where(np.frombuffer(p.stdout, np.uint8).reshape(h, w) > 130)


class TestChatTitles(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.out = self.root / "First.mp4"
        self.black = {"video": [{"color": "#000000", "duration": 2}], "size": "640x360"}

    def test_a_title_of_two_lines_stands_on_one_box_that_fades_with_it(self):
        def levels(text):
            out = self.root / f"{len(text)}.mp4"
            headless.edit_video(str(out), timeline={"video": [{"color": "#808080", "duration": 3}], "size": "640x360", "fps": 25,
                                                    "overlays": [{"text": text, "position": "center", "size": .12, "background": "#000000C8",
                                                                  "start": .4, "end": 2.4, "fade": [.4, .6]}]}, sidecars="none", check="media")
            p = media.capture([media.ffmpeg(), "-v", "error", "-i", str(out), "-pix_fmt", "gray", "-f", "rawvideo", "-"], check=True)
            return np.frombuffer(p.stdout, np.uint8).reshape(-1, 360, 640).astype(int)
        two = levels("WWWWWW\nW")
        y, x = np.where(abs(two[35] - two[0]) > 20)
        box = two[:, y.min() + 3:y.max() - 2, x.min() + 3:x.max() - 2]
        tall, wide = box.shape[1:]
        self.assertLess(box[35, -tall // 3:, -wide // 4:].max(), 60)  # beside the short line too
        shade = box[:, -8:, -8:].mean((1, 2))  # a corner without letters
        one = levels("WWWWWW")
        y, x = np.where(abs(one[35] - one[0]) > 20)
        alone = one[:, y.min() + 3:y.min() + 9, x.min() + 3:x.min() + 9].mean((1, 2))
        self.assertLess(abs(shade - alone).max(), 8)  # as the box of a single line fades
        self.assertTrue(shade[9] > shade[14] > shade[19] + 20)

    def test_transparent_label_keeps_contrast_on_a_bright_picture(self):
        def script(bg):
            overlay = {"text":"Open", "position":"top", "size":36, "background":bg}
            return captioning.script(timeline.normalize({**self.black, "overlays":[overlay]}), [])
        plain = script(None)
        self.assertEqual(script("#00000000"), plain)
        self.assertEqual(script("#DDEEFF00"), plain)
        self.assertEqual(script("transparent"), plain)
        self.assertNotEqual(script("#11223380"), plain)
        style = next(line for line in plain.splitlines() if line.startswith("Style: T0,"))
        values = dict(zip(timeline.STYLE_FIELDS, style.split(": ",1)[1].split(",")))
        self.assertEqual(values["outlinecolour"], "&H00000000")
        self.assertGreater(float(values["shadow"]), 0)
        self.assertTrue(1 <= float(values["outline"]) < 2)

    @unittest.skipUnless(PINGFANG, NO_PINGFANG)
    def test_a_long_chinese_title_takes_rows_that_fit_the_frame(self):
        text = "海边散步改到周日早上七点在南门集合出发"
        headless.edit_video(self.out, check="media", timeline={
            "size": "360x640", "video": [{"color": "#000000", "duration": 1}, {"title": [text, text + "，下雨就改期到下周日"], "duration": 1}],
            "overlays": [{"text": text, "position": "top", "size": .08, "start": 0, "end": 1}]})
        for at, rows in ((.5, 2), (1.6, 4)):
            ys, xs = lit_pixels(self.out, at, (360, 640))
            self.assertGreater(xs.min(), .06 * 360)
            self.assertLess(xs.max(), .94 * 360)
            lines = np.flatnonzero(np.diff(np.unique(ys)) > 3)
            self.assertEqual(len(lines) + 1, rows)
        [title] = review.state(str(self.out))["overlays"]
        self.assertEqual((title["text"], title["rows"].replace("\n", "")), (text, text))  # the text stays as it was written
        self.assertEqual(title["rows"].count("\n"), 1)

    def test_a_text_without_spaces_stays_in_the_picture(self):
        texts = "https://example.com/a/long/address/index.html", "วันนี้อากาศดีมากเราจึงไปเดินเล่นที่สวนกัน"
        lines = [{"text": t, "start": k, "end": k + 1} for k, t in enumerate(texts)]
        headless.edit_video(self.out, check="media", timeline={
            "size": "360x640", "video": [{"color": "#000000", "duration": 2}, *({"title": [t, t], "duration": 1} for t in texts)],
            "subtitles": lines, "overlays": [{**line, "position": "top"} for line in lines]})
        for at in (.5, 1.5, 2.6, 3.6):
            ys, xs = lit_pixels(self.out, at, (360, 640))
            self.assertGreater(xs.min(), .02 * 360)
            self.assertLess(xs.max(), .98 * 360)
            self.assertGreater(np.ptp(xs), .4 * 360)

    def test_a_text_is_drawn_as_it_was_written(self):
        def drawn(text):
            out = self.root / f"{len(list(self.root.glob('*.mp4')))}.mp4"
            result = headless.edit_video(out, timeline={**self.black, "overlays": [{"text": text, "position": "center"}]}, check="media")
            return lit_pixels(out, 1, (640, 360)), result["notes"]
        (braces, _), (round_, _) = drawn("{name}"), drawn("(name)")
        self.assertFalse(np.array_equal(braces, round_))
        self.assertGreater(np.ptp(braces[1]), .9 * np.ptp(round_[1]))
        (path, _), (word, _) = drawn("C:\\new"), drawn("Cnew")
        self.assertLess(np.ptp(path[0]), 1.3 * np.ptp(word[0]))  # on one row
        self.assertGreater(np.ptp(path[1]), 1.1 * np.ptp(word[1]))
        # Hebrew reads from the right, so its full stop is on the left
        (ys, xs), _ = drawn("שלום עולם.")
        self.assertLess(np.ptp(ys[xs < xs.min() + 3]), .3 * np.ptp(ys))
        # an emoji has no outline to draw: it is left out and named
        (emoji, notes), (plain, none) = drawn("🎬 Take 1 🔥"), drawn("Take 1")
        self.assertTrue(np.array_equal(emoji, plain))
        self.assertTrue(any("🎬 🔥" in x for x in notes), notes)
        self.assertFalse(any("Emoji" in x for x in none))

    def test_new_unstyled_corner_labels_get_readable_defaults_on_a_busy_frame(self):
        old = {"text": "Archive", "position": "top-right"}
        title = {"text": "音乐现场 LIVE", "position": "top-left"}
        custom = {**title, "background": None}
        merged = headless._with_text({"overlays": [old]}, [title, custom])
        self.assertEqual(merged["overlays"][0], old)
        self.assertEqual(merged["overlays"][1]["background"], "#101620C8")
        self.assertEqual(merged["overlays"][1]["size"], .07)
        self.assertNotIn("background", title)
        self.assertIsNone(merged["overlays"][2]["background"])
        self.assertNotIn("size", merged["overlays"][2])

    def test_anchored_titles_fit_and_survive_the_next_size(self):
        original = {"text": "Quiet mornings", "font_size": 30, "color": "white",
                    "position": "top-left", "last": .8}
        first = headless.edit_video(self.out, timeline=self.black, add_text=original, check="media", sidecars="none")
        self.assertEqual(first["status"], "decoded")
        self.assertIsNone(first["words"])
        self.assertNotIn(".words.json", headless.summary(first))
        self.assertEqual(len(lit_pixels(self.out, .4, first["size"])[0]), 0)
        first_title, = headless.prepare_edit(self.out)["timeline"]["overlays"]
        self.assertEqual(first_title["start"], 1.2)
        self.assertEqual(first_title["end"], 2)
        self.assertEqual(first_title["size"], 30 / 360)
        self.assertNotIn("last", first_title)
        self.assertNotIn("font_size", first_title)
        self.assertNotIn("size", original)
        self.assertNotIn("overlays", self.black)
        previews = []
        result = versions.deliver_versions(self.out, self.root / "Movies", ["360x640", "480x480"],
                                           version=first["version"], sidecars="none", preview=previews.append)
        self.assertEqual(len(previews), 1)
        self.assertTrue(previews[0].startswith(b"\xff\xd8"))
        self.assertNotIn("sheet", result)
        self.assertNotIn("manifest", result)
        self.assertEqual(len(result["versions"]), 2, result)
        self.assertEqual(set((self.root / "Movies").resolve().iterdir()), {Path(r["output"]) for r in result["versions"]})
        for row in [first, *result["versions"]]:
            path, (w, h) = Path(row["output"]), row["size"]
            ys, xs = lit_pixels(path, 1.5, (w, h))
            self.assertGreater(len(xs), 100)
            self.assertTrue(.04 < xs.min() / w < .09 and xs.max() / w < .96)
            self.assertAlmostEqual((ys.min() + ys.max()) / (2*h), .12, delta=.025)
            self.assertEqual(headless.prepare_edit(path)["timeline"]["overlays"][0], first_title)
            self.assertFalse(path.with_suffix(".words.json").exists())

    def test_a_whole_shot_label_uses_real_frame_times_after_rounding(self):
        title = {"text": "Night", "shot": "last"}
        plan = {"size":"320x180", "fps":"30000/1001",
                "video":[{"color":"#444444","duration":1.2},{"color":"#000000","duration":.8}]}
        result = headless.edit_video(self.out, timeline=plan, add_text=title)
        self.assertEqual(result["titles"][0]["frames"], [36, 60])
        self.assertEqual(title, {"text":"Night","shot":"last"})
        for bad in ({"shot":False}, {"shot":2}, {"start":0}, {"end":1}, {"last":1}):
            with self.assertRaisesRegex(ValueError, "shot"):
                headless.edit_video(self.root/"Another.mp4", video=self.out, add_text={**title,**bad})

    def test_label_lands_on_the_first_frame_of_a_fractional_rate_shot(self):
        for rate in (Fraction(24), Fraction(25), Fraction(60), Fraction(24000,1001), Fraction(30000,1001), Fraction(60000,1001)):
            for k in (1, 2, 7, 15, 50, 219, 312, 1001, 41512):
                start, stop = (round(float(i / rate), 3) for i in (k, k+1))
                self.assertEqual(captioning.text_frames(start, stop, rate), (k, k+1), (rate, k))

        rate = Fraction(30000,1001)
        title = {"text": "Chapter", "start": float(5 / rate), "end": float(11 / rate), "position": "top-left"}
        result = headless.edit_video(self.out, timeline={**self.black, "fps": str(rate)}, add_text=title, check="media")
        w, h = result["size"]
        data = media.capture([media.ffmpeg(), "-v", "error", "-i", str(self.out), "-map", "0:v:0",
                              "-pix_fmt", "gray", "-f", "rawvideo", "-"], check=True).stdout
        frames = np.frombuffer(data, np.uint8).reshape(-1, h*w)
        self.assertEqual(np.where(frames.max(axis=1) > 130)[0].tolist(), list(range(5, 11)))

    def test_first_overlay_on_untitled_footage_uses_the_matching_fractional_keyframe(self):
        src = make_video(self.media_dir / "Morning.mp4", duration=4)
        timeline_in = {"size":"640x360", "fps":"30000/1001", "captions":False,
                       "video":[{"source":str(src), "in":0, "out":4}]}
        first = headless.edit_video(self.out, timeline=timeline_in, sidecars="none")
        self.assertIn(60, first["editable"]["title_edit_points"])
        reopened = headless.prepare_edit(self.out, mode="timeline")
        self.assertEqual(reopened["editable"]["title_edit_points"], first["editable"]["title_edit_points"])
        for state in (first, reopened):
            self.assertIn("copied_frames", headless.summary(state, mcp=True))
        with_title = self.root / "With title.mp4"
        second = headless.edit_video(with_title, video=self.out,
            add_text={"text":"LIVE","position":"top-left","end":2}, sidecars="none")
        self.assertTrue(second["same_audio_packets"])
        self.assertEqual(second["copied_frames"], [60,first["frames"]])
        def picture(path):
            raw = media.capture([media.ffmpeg(), "-v", "error", "-i", str(path), "-map", "0:v:0",
                                 "-f", "framemd5", "-"], check=True).stdout
            return [s for s in raw.splitlines() if not s.startswith(b"#")]
        a, b = picture(self.out), picture(with_title)
        self.assertNotEqual(a[:60], b[:60])
        self.assertEqual(a[60:], b[60:])

    def test_editing_the_opening_copies_the_unchanged_tail_and_sound(self):
        source = make_video(self.media_dir / "Studio.mp4")
        headless.edit_video(self.out, video=source, subtitles=[{"start":.1,"end":2.8,"text":"The opening"}],
                            check="media", sidecars="srt")
        def decoded(path):
            args = [media.ffmpeg(), "-v", "error", "-i", str(path), "-map", "0:v", "-f", "framemd5", "-"]
            return [row for row in media.capture(args, check=True).stdout.splitlines() if not row.startswith(b"#")]

        first = decoded(self.out)
        for end in (1, .7):
            revised = self.root / f"Studio {end}.mp4"
            result = headless.edit_video(revised, video=self.out, add_text={"text":"Spring", "end":end},
                                         sidecars="srt", check="media")
            self.assertEqual(result["copied_frames"], [30, 90])
            self.assertTrue(result["same_audio_packets"])
            self.assertTrue(result["same_srt"])
            second = decoded(revised)
            self.assertNotEqual(first[5], second[5])
            self.assertEqual(len(second), 90)
            self.assertEqual(first[30:], second[30:])

    def test_all_corners_render_inside_the_frame_and_the_measured_bounds(self):
        text = [{"text":"Welcome", "position": corner, "size": 24, "background":"black"}
                for corner in ("top-left", "top-right", "bottom-left", "bottom-right")]
        headless.edit_video(self.out, timeline=self.black, add_text=text, check="media")
        n = review.record(self.out)["timeline"]
        ys, xs = lit_pixels(self.out, .5, (640, 360))
        for o in n["overlays"]:
            x, _ = captioning.text_anchor(o)
            y = captioning.text_y(o, n, None)
            left, top, right, bottom = review_frames.title_bounds(n, o, None)
            keep = ((xs < 320) == (x < .5)) & ((ys < 180) == (y < .5))
            self.assertGreater(keep.sum(), 50)
            self.assertTrue((xs[keep] >= round(640*x) + left).all() and (xs[keep] < round(640*x) + right).all())
            self.assertTrue((ys[keep] >= round(360*y) + top).all() and (ys[keep] < round(360*y) + bottom).all())
            self.assertEqual(render._blocks_captions(o), y > .5)
            if y > .5:
                self.assertLess(captioning.text_y(o, n, [.75, .9]), .75)

    def test_mcp_append_change_and_protect(self):
        source = make_video(self.media_dir / "Workshop.mp4")
        first = headless.edit_video(self.out, video=source, cuts=[[.1, 1.8]],
                                    add_text={"text":"Credit", "position":"bottom", "end":.4})
        before = self.out.read_bytes()

        async def run():
            async with Client(server.mcp) as client:
                opts = {"base": first["output"], "version": first["version"], "check": "media",
                        "rules": {"version": 1, "preserve": [{"track": "mix"}]}, "sidecars":"none"}
                second = await client.call_tool("edit_video", {**opts, "output": str(self.root / "Second.mp4"),
                    "add_text": {"text":"Workshop", "position":"top-right", "last":1, "size":26}})
                self.assertFalse(second.is_error, second.content[0])
                made = second.structured_content
                self.assertEqual(made["comparison"]["verification"], "pass")
                self.assertTrue(made["same_audio_packets"])
                self.assertIn("SHA-256", second.content[0].text)
                self.assertIn("image", {c.type for c in second.content})
                revised = headless.prepare_edit(made["output"])["timeline"]
                self.assertEqual([o["text"] for o in revised["overlays"]], ["Credit", "Workshop"])
                self.assertEqual(revised["video"][0]["source"], str(source.resolve()))
                edited = await client.call_tool("edit_video", {**opts, "base":made["output"], "version":made["version"],
                    "output": str(self.root / "Third.mp4"), "replace":{"/overlays/1/text":"Studio", "/overlays/1/start":.5}})
                self.assertFalse(edited.is_error, edited.content[0])
                final = headless.prepare_edit(edited.structured_content["output"])["timeline"]
                self.assertEqual(final["overlays"][1], {**revised["overlays"][1], "text":"Studio", "start":.5})
                self.assertEqual(edited.structured_content["comparison"]["verification"], "pass")
        asyncio.run(run())
        self.assertEqual(before, self.out.read_bytes())

    def test_cli_music_under_visual_cuts_and_optional_subtitles(self):
        source = make_video(self.media_dir / "Colour.mp4")
        proc = subprocess.run([sys.executable, "-m", "framx", "edit-video", str(self.out),
                               "--video", str(source), "--cuts", "[[0,0.5],[2,3]]",
                               "--music-bed", "end", "--check", "media", "--sidecars", "none",
                               "--add-text", '{"text":"New","position":"top-right","last":1}', "--json"],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, (proc.stderr, proc.stdout))
        r = json.loads(proc.stdout)
        self.assertTrue(r["media"]["audio"])
        self.assertFalse(self.out.with_suffix(".words.json").exists())
        saved = headless.prepare_edit(self.out)["timeline"]
        self.assertTrue(all(c["mute"] for c in saved["video"]))
        self.assertEqual(saved["audio"], [{"source":str(source.resolve()), "role":"music", "in":1.5, "fade_in":.32}])
        self.assertEqual(saved["overlays"][0]["start"], .5)
        sub = self.root / "With text.mp4"
        headless.edit_video(sub, check="media", sidecars="srt",
                            timeline={**self.black, "subtitles":[{"text":"See you", "start":0, "end":1}]})
        self.assertIn("See you", sub.with_suffix(".srt").read_text())
        self.assertFalse(sub.with_suffix(".words.json").exists())

    def test_exact_text_revision_from_a_new_process_keeps_motion_and_the_other_words(self):
        card = {"size":"360x640","fps":24, "video":[
            {"title":["次日见", "周五 8 点"], "duration":2, "background":"#06132b",
             "motion":{"style":"marquee","label":"STUDIO LIVE","accent":"#EDB144"}}]}
        first = headless.edit_video(self.out, timeline=card, sidecars="none")
        old = self.out.read_bytes()
        self.assertTrue(first["editable"]["can_recut"])
        self.assertEqual(first["editable"]["text_fields"], 3)
        self.assertIn("--replace-text", headless.summary(first))
        revised = self.root / "New card.mp4"
        cmd = [sys.executable, "-m", "framx", "edit-video", str(revised), "--video", str(self.out),
               "--replace-text", "周五 8 点", "周日 9 点", "--sidecars", "none", "--json"]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["text_change"], {"path":"/video/0/title/1", "before":"周五 8 点","after":"周日 9 点"})
        self.assertEqual(data["size"], first["size"])
        self.assertEqual(data["duration"], first["duration"])
        self.assertEqual(data["resumed"]["version"], first["version"])
        self.assertTrue(any(c["track"] == "picture" for c in data["comparison"]["changes"]))
        self.assertEqual(self.out.read_bytes(), old)
        card["video"][0]["title"][1] = "周日 9 点"
        self.assertEqual(headless.prepare_edit(revised)["timeline"], card)
        next_one = self.root / "Show.mp4"
        dry = headless.edit_video(next_one, video=revised, replace_text=["STUDIO", "STAGE"], dry_run=True)
        self.assertEqual(dry["text_change"]["path"], "/video/0/motion/label")
        self.assertFalse(next_one.exists())

    def test_replace_text_requires_one_visible_match_and_valid_sources(self):
        src = make_video(self.media_dir / "Confidential.mp4")
        first = headless.edit_video(self.out, video=src, cuts=[[0, 1], [1, 2]],
                                    add_text=[{"text":"Go go go","shot":0},{"text":"Go on","shot":1}], sidecars="none")
        self.assertTrue(first["editable"]["can_recut"])
        self.assertIn("--order", headless.summary(first))
        self.assertIn("--add-text", headless.summary(first))
        self.assertIn(int(first["fps"]), first["editable"]["title_edit_points"])
        nxt = self.root / "Different.mp4"
        for old, new, reason in (("Go","OK","Multiple"),("go","OK","Multiple"),(" ","OK","non-empty"),
                                 ("Confidential","Private","No exact"), ("on", "on","different")):
            with self.subTest(old=old), self.assertRaisesRegex(ValueError, reason):
                headless.edit_video(nxt, video=self.out, replace_text=[old,new])
        with self.assertRaisesRegex(ValueError, "original editable"):
            headless.edit_video(nxt, video=src, replace_text=["Go", "More"])
        with self.assertRaisesRegex(ValueError, "flatten"):
            headless.edit_video(nxt, video=self.out, replace_text=["on", "up"], flatten=True)
        self.assertFalse(nxt.exists())
        dry = headless.edit_video(nxt, video=self.out, replace_text=["on", "up"], dry_run=True)
        self.assertEqual(dry["titles"][1]["text"], "Go up")
        src.unlink()
        with self.assertRaisesRegex(ValueError, "changed or moved"):
            headless.edit_video(nxt, video=self.out, replace_text=["on", "up"])
        self.assertFalse(nxt.exists())

    def test_replace_text_reads_on_over_a_line_break(self):
        src = make_video(self.media_dir / "Trip.mp4")
        headless.edit_video(self.out, video=src, sidecars="none",
                            add_text=[{"text": "A long title\nin the corner", "end": 1}, {"text": "当河水漫过\n老城区的石桥", "start": 1}])
        for change, text in ((["title in", "story at"], "A long story\nat the corner"), (["long title", "tall story"], "A tall story\nin the corner"),
                             (["A long title in the corner", "Short name"], "Short name"), (["漫过老城区", "离开老城区"], "当河水离开\n老城区的石桥")):
            dry = headless.edit_video(self.root / "Next.mp4", video=self.out, replace_text=change, dry_run=True)
            self.assertIn(text, [title["text"] for title in dry["titles"]])

    def test_new_chat_knowing_just_the_filename_can_revise_without_baking_in_a_title(self):
        original = make_video(self.media_dir / "Morning.mp4")
        first = headless.edit_video(self.out, video=original, cuts=[[.1, 1.8]],
                                    add_text={"text":"Early", "position":"top-right", "end":.4}, sidecars="none")
        target = self.root / "Post.mp4"
        second = headless.edit_video(target, video=self.out, size="360x360", fit="blur",
                                     add_text={"text":"Later", "last":.45}, sidecars="none")
        self.assertEqual(second["resumed"], {"base":first["output"], "version":first["version"]})
        saved = headless.prepare_edit(target)["timeline"]
        self.assertEqual(saved["video"][0]["source"], str(original.resolve()))
        self.assertEqual([o["text"] for o in saved["overlays"]], ["Early", "Later"])
        self.assertTrue(second["same_audio_packets"])
        self.assertEqual(headless.prepare_edit(self.out)["version"], first["version"])
        flat = headless.edit_video(self.root / "Baked.mp4", video=self.out, size="360x360",
                                   fit="pad", flatten=True, sidecars="none")
        self.assertNotIn("resumed", flat)
        flattened = headless.prepare_edit(flat["output"])["timeline"]
        self.assertFalse(flattened.get("overlays"))
        self.assertEqual(flattened["video"][0]["source"], first["output"])

    def test_auto_resume_never_uses_a_stale_asset_or_ignores_an_explicit_version(self):
        original = make_video(self.media_dir / "Kitchen.mp4")
        first = headless.edit_video(self.out, video=original, cuts=[[.1, 1.8]], sidecars="none")
        original.unlink()
        title = {"text":"Cut", "last":.5}
        target = self.root / "Moved.mp4"
        with self.assertRaisesRegex(ValueError, "changed"):
            headless.edit_video(target, video=self.out, version="stale", add_text=title)
        with self.assertRaisesRegex(ValueError, "changed or moved"):
            headless.edit_video(target, base=self.out, version=first["version"], add_text=title)
        self.assertFalse(target.exists())
        after = headless.edit_video(target, video=self.out, add_text=title, sidecars="none")
        self.assertNotIn("resumed", after)
        self.assertTrue(any("Using the delivered file" in n for n in after["notes"]))
        self.assertEqual(headless.prepare_edit(target)["timeline"]["video"][0]["source"], first["output"])

    def test_direct_subtitles_and_misspelled_arguments_in_the_real_mcp_client(self):
        original = make_video(self.media_dir / "Workshop.mp4")
        lines = [{"start":.1, "end":1.35, "text":"Here we go"}]

        async def run():
            async with Client(server.mcp) as client:
                opts = {"video":str(original.resolve()), "output":str(self.out.resolve()),
                        "sidecars":"srt", "check":"media", "pictures":False, "cuts":[[.1, 1.7]]}
                for key in ("subtitels", "cut", "overwrite"):
                    error = await client.call_tool("edit_video", {**opts, key:lines})
                    self.assertTrue(error.is_error, key)
                    self.assertIn(key, error.content[0].text)
                    self.assertFalse(self.out.exists())
                result = await client.call_tool("edit_video", {**opts, "subtitles":lines})
                self.assertFalse(result.is_error, result.content[0])
                self.assertEqual(result.structured_content["captions"], 1)
                self.assertEqual(result.structured_content["speech_captions"], 0)
                self.assertIn("Here we go", self.out.with_suffix(".srt").read_text())
                revised = self.root / "New.mp4"
                changed = await client.call_tool("edit_video", {"video":str(self.out.resolve()),
                    "output":str(revised.resolve()), "replace_text":["we go", "we are"], "sidecars":"srt",
                    "pictures":False, "check":"media"})
                self.assertFalse(changed.is_error, changed.content[0])
                self.assertEqual(changed.structured_content["text_change"]["path"], "/subtitles/0/text")
                self.assertIn('1 timeline change from the base.\n/subtitles/0 text "Here we go" → "Here we are"\n',
                              changed.content[0].text)
                self.assertTrue(changed.structured_content["same_audio_packets"])
                self.assertFalse(changed.structured_content["same_srt"])
                self.assertIn("Here we are", revised.with_suffix(".srt").read_text())
                self.assertEqual(headless.prepare_edit(revised)["timeline"]["subtitles"],
                                 [{**lines[0],"text":"Here we are"}])
        asyncio.run(run())
        self.assertEqual(headless.prepare_edit(self.out)["timeline"]["subtitles"], lines)
        cli_out = self.root / "Shell.mp4"
        proc = subprocess.run([sys.executable, "-m", "framx", "edit-video", str(cli_out), "--video", str(original),
                               "--cuts", "[[0.1,1.7]]", "--subtitles", json.dumps(lines),
                               "--check", "media", "--sidecars", "srt", "--json"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(cli_out.with_suffix(".srt").read_bytes(), self.out.with_suffix(".srt").read_bytes())

    def test_rejects_ambiguous_options_before_publishing(self):
        for text in ([], {}, [{"text":" "}], {"text":"Go","size":20,"font_size":26},
                     {"text":"Go","last":1,"start":0}, {"text":"Go","last":0},
                     {"text":"Go","last":2,"end":1}, {"text":"Go","position":"elsewhere"},
                     {"text":"Go","size":.9}, {"text":"Go","font_size":400}, {"text":"Go","fontsize":40}):
            with self.subTest(text=text), self.assertRaises(ValueError):
                headless.edit_video(self.out, timeline=self.black, add_text=text)
        for kwargs in ({"music_bed":"end"}, {"sidecars":"invalid"}):
            with self.assertRaises(ValueError):
                headless.edit_video(self.out, timeline=self.black, **kwargs)
        self.assertFalse(self.out.exists())
        self.assertFalse(render.record_path(self.out).exists())
        self.assertNotIn("overlays", self.black)
