"""Check the two picture clocks, soundtrack and editable labels of an actual split screen."""
import asyncio
import io
import json
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from mcp import Client
from PIL import Image

from framx import captioning, delivery, framing, headless, media, review, server, timeline
from tests.helpers import IsolatedTestCase, SessionTestCase, make_index, make_video, sample_words


class Panels(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.left = make_video(self.media_dir / "A.mp4", tone_hz=310)
        self.right = make_video(self.media_dir / "B.mp4", tone_hz=442)
        self.spec = {"clips":[{"source": str(self.left), "in":.2, "out":2.2},
                              {"source": str(self.right), "in":.85, "out":2.85}], "sound":1}
        self.base = self.root / "Both.mp4"

    def test_make_in_shell_label_reorder_in_mcp_then_stack_in_a_fresh_edit(self):
        call = subprocess.run([sys.executable, "-m", "framx", "edit-video", str(self.base), "--panels",
                               json.dumps(self.spec), "--size", "1280x360", "--fps", "30", "--sidecars", "none",
                               "--json"], text=True, capture_output=True, timeout=60)
        self.assertEqual(call.returncode, 0, call.stderr + call.stdout[:180])
        first = json.loads(call.stdout)
        self.assertEqual(first["check"]["scope"], "source")
        self.assertEqual((first["check"]["file"], first["check"]["source_in"]), ("B.mp4", .85))
        self.assertEqual(first["size"], [1280, 360])
        self.assertEqual([int(t * 30) for t in first["frame_times"]], [0, 30, 59])
        with Image.open(io.BytesIO(headless.sheet(first))) as sheet:
            self.assertEqual(sheet.size, (3 * 480, 136 + 28))
        labels = self.root / "Titles.mp4"
        notes = [{"panel": k, "position":"top-left", "text":s, "end":1, "size":.09}
                 for k,s in enumerate(["SUN", "CLOUD"])]
        second = headless.edit_video(labels, video=self.base, add_text=notes, sidecars="none")
        self.assertTrue(second["same_audio_packets"])
        self.assertEqual([int(t * 30) for t in second["frame_times"]], [0, 15, 29, 30, 59])
        dest = self.root / "Swap.mp4"

        async def run():
            async with Client(server.mcp) as client:
                res = await client.call_tool("edit_video", {"output":str(dest.resolve()), "video":str(labels.resolve()),
                    "panels":{"order":[1,0]}, "sidecars":"none", "pictures":False})
                self.assertFalse(res.is_error, res.content[0])
                self.assertTrue(res.structured_content["same_audio_packets"])
                self.assertIn("panels", res.content[0].text)
        asyncio.run(run())
        third = review.record(dest)
        a,b,x,y = third["timeline"]["overlays"]
        self.assertEqual([a["in"], b["in"], a["box"][0], b["box"][0]], [.2, .85, .5, 0])
        self.assertEqual([x["panel"],y["panel"]], [1,0])
        self.assertEqual([x["background"], y["background"]], ["#101620B8"] * 2)
        self.assertEqual([captioning.text_anchor(x)[0], captioning.text_anchor(y)[0]], [.53,.03])
        self.assertEqual(third["timeline"]["audio"][0]["source"], str(self.right.resolve()))
        self.assertEqual(delivery._audio_hash(self.base, None), delivery._audio_hash(dest, None))

        def split(path, t):
            frame = media.frames(path, [t], width=1280)[0][1]
            return np.asarray(Image.open(io.BytesIO(frame)).convert("RGB"), dtype=float)
        for at in (.4, 1.55):
            initial = split(labels, at)
            moved = split(dest, at)
            self.assertLess(np.abs(initial-np.roll(moved,640,axis=1)).mean(), 4)
        self.assertGreater(np.abs(split(labels,.4)[:80]-split(self.base,.4)[:80]).mean(), .5)
        stacked = self.root / "Stacked.mp4"
        last = headless.edit_video(stacked, video=dest, panels={"layout":"rows"}, size="640x720", sidecars="none")
        self.assertTrue(last["same_audio_packets"])
        n = review.record(stacked)["timeline"]
        self.assertAlmostEqual(captioning.text_y(n["overlays"][2], n, None), .56)
        self.assertAlmostEqual(captioning.text_pixels(n["overlays"][2], n), captioning.text_pixels(x, third["timeline"]))
        self.assertEqual(n["overlays"][0]["box"], [0,.5,1,.5])
        self.assertEqual(n["overlays"][1]["box"], [0,0,1,.5])

    def test_a_split_screen_that_was_cut_can_still_change_places(self):
        label = {"panel": 1, "text": "CLOUD", "position": "top-left", "size": .09}
        headless.edit_video(self.base, panels=self.spec, add_text=[label], size="640x180", fps=30, sidecars="none")
        cut, swapped = self.root / "Cut.mp4", self.root / "Swapped.mp4"
        told = headless.edit_video(cut, video=self.base, remove=[[.8, 1.3]], sidecars="none")
        self.assertEqual(told["editable"]["panels"], {"layout": "columns", "slots": [0, 2]})
        headless.edit_video(swapped, video=cut, panels={"order": [1, 0]}, sidecars="none")
        *layers, text = review.record(swapped)["request"]["overlays"]
        first, second = str(self.left.resolve()), str(self.right.resolve())
        self.assertEqual([(o["source"], o["in"], o["start"], o["box"][0]) for o in layers],
                         [(first, .2, 0, .5), (first, 1.5, .8, .5), (second, .85, 0, 0), (second, 2.15, .8, 0)])
        self.assertEqual((text["panel"], text["end"]), (0, 1.5))

    def test_panel_label_backing_is_saved_once_and_respects_explicit_styling(self):
        request = {"overlays": [{"panel": 0, "text": "Old"}]}
        words = [{"panel": 0, "text": "One"}, {"panel": 1, "text": "Two", "background": "none"},
                 {"panel": 0, "text": "A", "color": "orange"}, {"text": "B"}]
        updated = headless._with_text(request, words)
        self.assertEqual([o.get("background") for o in updated["overlays"]],
                         [None, "#101620B8", "none", None, None])
        self.assertNotIn("background", words[0])
        self.assertEqual(len(request["overlays"]), 1)

    def test_reopening_a_pixel_label_keeps_the_size_relative_to_its_panel(self):
        from framx import panels
        req = panels.compose({**self.spec, "layout":"rows"}, "640x720", 30, None)
        req["overlays"].append({"panel":1, "text":"Cloud", "font_size":30, "last":1})
        first = timeline.normalize(req)
        saved = timeline.saved_text(req, first)
        second = timeline.normalize(saved)
        for n in (first, second):
            self.assertAlmostEqual(captioning.text_pixels(n["overlays"][-1], n), 30)
        self.assertAlmostEqual(saved["overlays"][-1]["size"], 30/360)

    def test_detached_camera_track_is_not_assumed_to_be_music(self):
        source = str(self.left)
        request = {"size":"640x360","video":[{"color":"#101010", "duration":2}],
                   "overlays":[{"source":source, "in":.4, "box":[0,0,1,1], "mute":True}],
                   "audio":[{"source":source, "in":.4}]}
        self.assertEqual(timeline.normalize(request)["audio"][0]["role"], "effect")
        request["audio"][0]["role"] = "music"
        self.assertEqual(timeline.normalize(request)["audio"][0]["role"], "music")
        request["audio"] = [{"source":source,"in":.6}]
        self.assertEqual(timeline.normalize(request)["audio"][0]["role"], "music")

    def test_ambiguous_or_partial_panel_requests_are_rejected_before_encoding(self):
        for p in ({"clips":self.spec["clips"]}, {**self.spec,"layout":"grid"},
                  {**self.spec,"sound":True}, {**self.spec,"sound":-1}, {"order":[1,0]},
                  {**self.spec,"clips":[self.spec["clips"][0], {**self.spec["clips"][1], "out":3}]}):
            with self.subTest(p=p), self.assertRaises(ValueError):
                headless.edit_video(self.base, panels=p, dry_run=True)
        with self.assertRaisesRegex(ValueError, "panel"):
            headless.edit_video(self.base, video=self.left, panels={"order":[1,0]}, dry_run=True)
        with self.assertRaisesRegex(ValueError, "panel"):
            headless.edit_video(self.base, panels=self.spec, add_text={"panel":2,"text":"Wrong"}, dry_run=True)
        with self.assertRaisesRegex(ValueError, "size"):
            headless.edit_video(self.base, panels=self.spec, size=[1280,360], dry_run=True)
        self.assertFalse(self.base.exists())

    def test_a_slide_and_speaker_reflow_with_their_labels_but_a_fixed_layout_stays_put(self):
        slide = self.media_dir / "Slide.png"
        Image.new("RGB", (640, 360), "#E43221").save(slide)
        panels = {"clips": [{"image": str(slide)}, self.spec["clips"][1]], "sound": 1}
        headless.edit_video(self.base, panels=panels, size="960x540", check="media", sidecars="none",
                            subtitles=[{"start": .15, "end": 1.8, "text": "First steps"}],
                            add_text={"panel": 1, "text": "Sam", "position": "top-left"})
        original = review.record(self.base)
        wide = original["timeline"]["overlays"]
        self.assertTrue(wide[0]["still"])
        self.assertGreater(wide[0]["box"][2], wide[1]["box"][2])
        tall = self.root / "Phone.mp4"
        result = headless.edit_video(tall, video=self.base, size="360x640", sidecars="none", check="media")
        self.assertTrue(result["same_audio_packets"])
        made = review.record(tall)
        top, bottom, label = made["timeline"]["overlays"]
        self.assertEqual(label["panel_box"], bottom["box"])
        self.assertEqual(top["box"][2], 1)
        self.assertLess(top["box"][3], made["caption_box"][0])
        self.assertLess(made["caption_box"][1], bottom["box"][1])
        frame = np.asarray(Image.open(io.BytesIO(media.frames(tall, [.8], width=360)[0][1])))
        self.assertGreater(frame[120,:,0].mean(), 200)
        self.assertEqual(framing.in_size(original, "360x640", "auto")["overlays"][0]["box"], top["box"])
        fixed = self.root / "Fixed.mp4"
        headless.edit_video(fixed, video=tall, panels={"order": [1,0], "layout": "rows"}, size="960x540",
                            sidecars="none", check="media")
        a, b, label = review.record(fixed)["timeline"]["overlays"]
        self.assertEqual(a["box"], [0,.5,1,.5])
        self.assertEqual(label["panel_box"], b["box"])
        self.assertEqual(b["box"], [0,0,1,.5])
        for bad in (dict(panels, sound=0), {"clips": [panels["clips"][0]] * 2, "sound": None},
                    {"clips": [{"image": str(self.left)}, self.spec["clips"][1]], "sound": 1}):
            with self.assertRaisesRegex(ValueError, "image|video"):
                headless.edit_video(self.root / "Bad.mp4", panels=bad, dry_run=True)

    def test_two_line_cue_fits_between_square_views_and_below_wide_views(self):
        slide = self.media_dir / "Slide.png"
        Image.new("RGB", (640, 360), "navy").save(slide)
        speaker = make_video(self.media_dir / "Speaker.mp4", size="180x320")
        pair = {"clips": [{"image": str(slide)}, {"source": str(speaker), "in": 0, "out": 2}], "sound": 1}
        cues = [{"start": .1, "end": 1.8, "text": "We started with\nthe first signal."}]
        for size in ("640x640", "960x540"):
            with self.subTest(size):
                out = self.root / f"{size}.mp4"
                headless.edit_video(out, size=size, panels=pair, subtitles=cues, check="media", sidecars="none")
                rec = review.record(out)
                first, second = rec["timeline"]["overlays"]
                lower = second["box"][1] or 1
                self.assertGreater(rec["caption_box"][0], first["box"][3])
                self.assertLess(rec["caption_box"][1], lower)
                rgb = np.asarray(Image.open(io.BytesIO(media.frames(out, [.9], width=640)[0][1])))
                gap = rgb[round(len(rgb) * first["box"][3]):round(len(rgb) * lower)]
                self.assertTrue((gap[1:-1].min(axis=2) > 220).any())
                self.assertLess(gap[[2, -3]].max(), 100)


class TalkOnScreen(SessionTestCase):
    """Someone talks in one part of the picture, beside their slides."""

    def setUp(self):
        super().setUp()
        self.talk = make_video(self.root / "talk.mp4")
        make_index(self.talk, sample_words())
        self.slides = make_video(self.root / "slides.mp4", silent=True)
        self.room = make_video(self.root / "room.mp4")
        make_index(self.room, [{"w": "Cheers!", "s": .4, "e": .9}])

    def captions(self, name):
        return [text for *_, text in review.record(self.root / name)["cues"]]

    def test_a_split_screen_gets_captions_from_the_agent_and_in_studio(self):
        clips = [{"source": str(x), "in": 0, "out": 2.9} for x in (self.slides, self.talk)]
        panels = {"clips": clips, "sound": 1, "layout": "rows"}
        self.edit("split.mp4", panels=panels)
        self.edit("later.mp4", video=str(self.root / "split.mp4"), captions=True)
        self.edit("once.mp4", panels=panels, captions=True)
        self.edit("swapped.mp4", video=str(self.root / "split.mp4"), panels={"order": [1, 0]}, captions=True)
        for name in ("later.mp4", "once.mp4", "swapped.mp4"):
            self.assertEqual(self.captions(name), ["Hello world.", "Build fast."], name)
        page = self.page(self.root / "split.mp4")
        self.assertEqual([page["cues"], page["track_speech"][0]["kind"], [w["w"] for w in page["track_speech"][0]["words"]]],
                         [[], "audio", ["Hello", "world.", "Build", "fast."]])
        self.studio(self.root / "split.mp4", settings={"captions": True, "size": page["size"]})
        self.assertEqual(self.captions("split.mp4"), ["Hello world.", "Build fast."])

    def test_enabling_captions_in_studio_reflows_the_same_size_before_an_agent_returns(self):
        clips = [{"source": str(x), "in": 0, "out": 2.9} for x in (self.slides, self.talk)]
        name = self.root / "Stack.mp4"
        self.edit(name.name, panels={"clips": clips, "sound": 1}, size="480x480")
        self.studio(name, settings={"captions": True, "size": "480x480"})
        saved = review.record(name)
        a, b = saved["request"]["overlays"]
        self.assertLess(a["box"][3], saved["caption_box"][0])
        self.assertLess(saved["caption_box"][1], b["box"][1])
        changed = self.edit("New.mp4", video=str(name), add_text={"text": "A", "panel": 0})[0]
        self.assertEqual(review.record(changed["output"])["request"]["overlays"][:2], [a, b])

    def test_splitting_the_background_keeps_the_panels_and_their_labels(self):
        name = self.root / "Interview.mp4"
        shots = [{"source": str(p), "in": 0, "out": 2} for p in (self.slides, self.talk)]
        self.edit(name.name, panels={"clips": shots, "sound": 1}, size="640x360", fps="24000/1001",
                  add_text={"text": "Guest", "panel": 1, "position": "top", "start": 0, "end": 2}, check="media")
        before = review.record(name)["timeline"]
        parts = [{"i": 0, "duration": k * 1001 / 24000} for k in [11, 25, 12]]
        self.studio(name, clips=parts, settings={"size": "640x360"})
        saved = review.record(name)["timeline"]
        self.assertEqual([c["start"] for c in saved["video"]], [0, 11, 36])
        self.assertEqual(saved["frames"], before["frames"])
        self.assertEqual(saved["overlays"][-1]["panel_box"], before["overlays"][-1]["panel_box"])
        new = self.edit("Portrait.mp4", video=str(name), size="360x640", check="media")[0]
        layers = review.record(new["output"])["timeline"]["overlays"]
        self.assertEqual(layers[-1]["panel_box"], layers[1]["box"])
        self.assertGreater(layers[1]["box"][1], 0)

    def test_a_speaker_in_the_corner_is_captioned_and_a_cutaway_under_narration_is_not(self):
        corner = {"source": str(self.talk), "box": [.6, .6, .35, .35], "mute": False}
        self.edit("corner.mp4", timeline={"video": [{"source": str(self.slides), "in": 0, "out": 3, "mute": True}],
                                          "overlays": [corner], "captions": True})
        self.assertEqual(self.captions("corner.mp4"), ["Hello world.", "Build fast."])
        cutaway = {"source": str(self.room), "in": 0, "start": .5, "end": 2.5, "box": [0, 0, 1, 1]}
        self.edit("cutaway.mp4", timeline={"video": [{"source": str(self.talk), "in": 0, "out": 3}], "captions": True,
                                           "overlays": [cutaway], "audio": [{"source": str(self.room), "start": .5, "end": 2.5}]})
        self.assertEqual(review.record(self.root / "cutaway.mp4")["timeline"]["audio"][0]["role"], "effect")
        self.assertEqual(self.captions("cutaway.mp4"), ["Hello world.", "Build fast."])

    def test_captions_sit_between_the_pictures_of_a_tall_split_screen(self):
        clips = [{"source": str(x), "in": 0, "out": 2.9} for x in (self.slides, self.talk)]
        self.edit("tall.mp4", panels={"clips": clips, "sound": 1, "layout": "rows"}, size="540x960")
        ready = self.page(self.root / "tall.mp4")["caption_look"]["bottom"]  # where the live picture will put them
        self.edit("captioned.mp4", video=str(self.root / "tall.mp4"), captions=True)
        record = review.record(self.root / "captioned.mp4")
        self.assertEqual(record["caption_box"][1], ready)
        data = subprocess.check_output([media.ffmpeg(), "-loglevel", "error", "-ss", "1", "-i", str(self.root / "captioned.mp4"),
                                        "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
        rgb = np.frombuffer(data, np.uint8).reshape(960, 540, 3).astype(int)
        rows = np.where(((rgb[..., 0] > 200) & (rgb[..., 2] < 90)).any(axis=1))[0]  # the spoken word, in yellow
        self.assertTrue(392 < rows.min() and rows.max() < 568, rows)  # each picture is 304 high in its half of 480

        def bottom(**changes):
            tl = timeline.normalize({**record["request"], **changes})
            return captioning.caption_look(tl)["bottom"]
        upper, lower = record["request"]["overlays"]
        title = {"text": "Why it matters", "size": .05, "end": 2.9}
        self.assertEqual(bottom(caption_style={"position": .6}), .6)
        self.assertEqual(bottom(overlays=[upper, lower, {**title, "position": [.5, .5]}]), .73)  # the strip is taken
        above = bottom(overlays=[upper, lower, {**title, "position": [.5, .57]}])
        self.assertTrue(.408 + .118 <= above < ready, above)
        self.assertEqual(bottom(overlays=[{**upper, "box": [0, 0, .5, 1]}, {**lower, "box": [.5, 0, .5, 1]}]), .73)
        self.assertEqual(bottom(overlays=[{**upper, "box": [0, 0, 1, .7], "fit": "cover"},
                                          {**lower, "box": [0, .7, 1, .3], "fit": "cover"}]), .73)  # clear of an app's buttons
        self.assertEqual(bottom(size="960x540"), .88)
        self.assertEqual(bottom(overlays=[{**o, "fit": "cover"} for o in (upper, lower)]), ready)  # on their seam

    def test_music_sits_under_a_talk_on_screen_and_not_under_a_cutaway(self):
        song = [{"source": str(make_video(self.root / "song.mp4", tone_hz=700)), "role": "music"}]
        clips = [{"source": str(x), "in": 0, "out": 2.9} for x in (self.slides, self.talk)]
        slides = {"source": str(self.slides), "in": 0, "out": 2.9, "mute": True}
        corner = {"source": str(self.talk), "box": [.6, .6, .35, .35], "mute": False}
        self.edit("split.mp4", panels={"clips": clips, "sound": 1})
        self.edit("music.mp4", video=str(self.root / "split.mp4"), audio=song, voice_clean=True)
        self.edit("corner.mp4", timeline={"video": [slides], "overlays": [corner], "audio": song})
        self.edit("clip.mp4", timeline={"video": [{**slides, "source": str(self.talk), "mute": False}], "audio": song})
        self.edit("cutaway.mp4", timeline={"video": [slides], "overlays": [{**corner, "start": 1, "end": 2}], "audio": song})

        def level(name):
            sound = review.record(self.root / name)["sound"]
            return sound["voices"] and round(sound["tracks"][-1]["level"] - sound["voices"], 1)
        usual = level("clip.mp4")
        self.assertLess(usual, 0)
        self.assertEqual([level("corner.mp4"), level("cutaway.mp4")], [usual, None])
        self.assertEqual(review.record(self.root / "cutaway.mp4")["sound"]["tracks"][-1]["level"], 0)
        cleaned = review.record(self.root / "music.mp4")
        self.assertEqual([cleaned["timeline"]["audio"][-1]["under"], cleaned["timeline"]["voice_clean"]], [18, True])
        self.assertTrue(self.page(self.root / "music.mp4")["talk_on_screen"])
        waveform = {"waveform": "voices", "box": [.1, .4, .8, .2]}
        timeline.normalize({**cleaned["request"], "overlays": [*cleaned["request"]["overlays"], waveform]})

    def test_a_talk_is_heard_before_its_captions_are_drawn(self):
        talk = {"source": str(self.talk)}
        plan = {"video": [{"color": "#101010", "duration": 3}], "overlays": [{**talk, "box": [0, .5, 1, .5]}]}
        with patch.object(headless, "_indexed", return_value=SimpleNamespace(words=[])) as heard:
            for sound, count in (({}, 1), ({"role": "music"}, 0), ({"role": "voice"}, 1)):
                heard.reset_mock()
                headless._index_dialogue({**plan, "audio": [{**talk, **sound}]}, lambda *_: None, None)
                self.assertEqual(heard.call_count, count, sound)
