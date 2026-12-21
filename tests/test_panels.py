"""Check the two picture clocks, soundtrack and editable labels of an actual split screen."""
import asyncio
import io
import json
import subprocess
import sys

import numpy as np
from mcp import Client
from PIL import Image

from framx import delivery, headless, media, render, review, server, timeline
from tests.helpers import IsolatedTestCase, make_video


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
        self.assertEqual([render.text_anchor(x)[0], render.text_anchor(y)[0]], [.53,.03])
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
        self.assertAlmostEqual(render.text_y(n["overlays"][2], n, None), .56)
        self.assertAlmostEqual(render._text_pixels(n["overlays"][2], n), render._text_pixels(x, third["timeline"]))
        self.assertEqual(n["overlays"][0]["box"], [0,.5,1,.5])
        self.assertEqual(n["overlays"][1]["box"], [0,0,1,.5])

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
            self.assertAlmostEqual(render._text_pixels(n["overlays"][-1], n), 30)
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
