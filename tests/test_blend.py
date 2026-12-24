"""Media blend modes on the bundled FFmpeg, including their alpha matte and timeline clock."""
import json
import re
import subprocess
import threading
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path

import numpy as np
from PIL import Image

from framx import export, media, render, review, timeline
from tests.helpers import IsolatedTestCase


class TestBlend(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.fore = self.media_dir / "ink.png"
        self.ink = np.array([193, 66, 133])
        self.pixels = np.full((32, 64, 4), [*self.ink, 255], np.uint8)
        self.pixels[:, :16, 3] = 0
        self.pixels[:, 16:32, 3] = 128
        Image.fromarray(self.pixels).save(self.fore)
        self.tl = {"size": "128x64", "fps": 10, "video": [{"color": "#26384d", "duration": 1},
                                                           {"color": "#c1cad4", "duration": 1}]}
        self.overlay = {"image": str(self.fore), "box": [0.25, 0.25, 0.5, 0.5], "start": 0.2, "end": 1.8}

    def frames(self, name, overlays, bounds=(0, 20), fmt="rgb24"):
        path = self.root / f"{name}.mov"
        render.render_timeline({**self.tl, "overlays": overlays}, path, preview_frames=bounds)
        return self.decode(path, bounds[1] - bounds[0], fmt)

    def decode(self, path, count, fmt="rgb24"):
        raw = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(path), "-an", "-f", "rawvideo", "-pix_fmt", fmt, "-"])
        frames = np.frombuffer(raw, np.uint8).reshape(count, -1)
        return frames.reshape(-1, 64, 128, 3) if fmt == "rgb24" else frames

    def test_modes_match_independent_rgb_equations_and_effective_alpha(self):
        bg = self.frames("base", [])
        for mode in ("multiply", "screen", "add"):
            o = {**self.overlay, "blend": mode, "opacity": 0.8, "fade": 0.4}
            got = self.frames(mode, [o])
            for frame, fade in [(1, 0), (2, 0), (4, 0.5), (7, 1), (12, 1), (16, 0.5), (19, 0)]:
                d = bg[frame, 32, 40].astype(float) / 255
                s = self.ink / 255
                mixed = {"multiply": d * s, "screen": 1 - (1 - d) * (1 - s), "add": np.minimum(1, d + s)}[mode]
                for x, alpha in [(40, 0), (54, 128 / 255), (80, 1)]:
                    want = 255 * (d + (mixed - d) * alpha * 0.8 * fade)
                    np.testing.assert_allclose(got[frame, 32, x], want, atol=3)
            np.testing.assert_array_equal(got[:, 0, 0], bg[:, 0, 0])
            np.testing.assert_array_equal(self.frames(mode + "-slice", [o], (3, 13)), got[3:13])

    def test_transparent_edge_and_two_layers(self):
        # A transparent pixel shares a chroma sample with an opaque pixel. Its hidden RGB must not affect delivery.
        self.pixels[:, :17, 3] = 0
        Image.fromarray(self.pixels).save(self.fore)
        layers = [{**self.overlay, "blend": "screen"}, {**self.overlay, "blend": "multiply", "opacity": 0.5}]
        original = self.frames("layers", layers, fmt="yuv420p")
        self.pixels[:, :17, :3] = [0, 255, 0]
        Image.fromarray(self.pixels).save(self.fore)
        np.testing.assert_array_equal(original, self.frames("changed-hidden-rgb", layers, fmt="yuv420p"))
        bg = self.frames("bg", [])
        got = self.frames("stack", layers)
        d, s = bg[7, 32, 80] / 255, self.ink / 255
        screened = 1 - (1 - d) * (1 - s)
        np.testing.assert_allclose(got[7, 32, 80], 255 * screened * (0.5 + 0.5 * s), atol=4)

    def test_resizing_cannot_reveal_hidden_rgb(self):
        self.pixels[:, :17, 3] = 0
        for mode, box in [("normal", [0, 0, 1, 1]), ("screen", [0, 0, 1, 1]), ("multiply", [0, 0, 0.33, 0.34])]:
            overlay = {**self.overlay, "box": box, "blend": mode}
            self.pixels[:, :17, :3] = self.ink
            Image.fromarray(self.pixels).save(self.fore)
            expected = self.frames("original-" + mode, [overlay], fmt="yuv420p")
            self.pixels[:, :17, :3] = [0, 255, 0]
            Image.fromarray(self.pixels).save(self.fore)
            np.testing.assert_array_equal(self.frames("green-" + mode, [overlay], fmt="yuv420p"), expected)

    def test_normal_sequence_overlay_resizes_colour_and_alpha_together(self):
        seq = {"pattern": str(self.media_dir / "ink-%d.png"), "count": 1, "fps": 1}
        layer = {"sequence": seq, "box": [0, 0, 1, 1]}
        path = seq["pattern"] % 0
        Image.fromarray(self.pixels).save(path)
        got = self.frames("sequence-overlay", [layer], (0, 1))
        bg = self.frames("backdrop", [], (0, 1))[0, 32, 4].astype(float)
        np.testing.assert_allclose(got[0, 32, [4, 50, 108]], [bg, (bg + self.ink) / 2, self.ink], atol=3)
        self.pixels[:, :16, :3] = [0, 255, 0]
        Image.fromarray(self.pixels).save(path)
        np.testing.assert_array_equal(self.frames("green-sequence", [layer], (0, 1)), got)

    def test_normal_matte_is_applied_before_chroma_subsampling(self):
        self.tl["video"] = [{"color": "#ff0000", "duration": 1}]
        self.pixels[:] = [255, 0, 0, 255]
        self.pixels[:, ::2, 3] = 0
        Image.fromarray(self.pixels).save(self.fore)
        layer = {**self.overlay, "start": 0, "end": 1}
        got = self.frames("stripes", [layer], (0, 1))
        np.testing.assert_allclose(got, np.broadcast_to([255, 0, 0], got.shape), atol=3)

    def test_adjacent_blends_use_half_open_output_frames(self):
        self.tl["video"] = [{"color": "#ffffff", "duration": 2}]
        Image.new("RGB", (64, 32), "#808080").save(self.fore)
        base = {**self.overlay, "blend": "multiply", "box": [0, 0, 1, 1]}
        reference = self.frames("single", [{**base, "start": 0, "end": 2}])
        for boundary in (1, 0.94):
            pair = [{**base, "start": 0, "end": boundary}, {**base, "start": boundary, "end": 2}]
            np.testing.assert_array_equal(self.frames(str(boundary), pair), reference)
            np.testing.assert_array_equal(self.frames(f"slice-{boundary}", pair, (9, 12)), reference[9:12])
        out = self.root / "handover.mp4"
        render.render_timeline({**self.tl, "overlays": pair}, out)
        project = export.export(out)
        layers = ET.parse(project["fcpxml"]).findall(".//clip[@lane]")
        self.assertEqual([(el.get("offset"), el.get("duration")) for el in layers], [("0s", "1s"), ("1s", "1s")])
        children = json.loads(Path(project["otio"]).read_text())["tracks"]["children"]
        durations = [t["children"][-1]["source_range"]["duration"] for t in children[1:3]]
        self.assertEqual([d["value"] / d["rate"] for d in durations], [1, 1])

    def test_a_layer_at_a_frame_time_rounded_to_milliseconds_keeps_that_frame(self):
        for rate in ("24", "25", "30000/1001", "30", "60"):
            fps = Fraction(rate)
            for k in range(1, 200):
                layer = {"start": round(float(k / fps), 3), "end": round(float((k + 9) / fps), 3)}
                self.assertEqual(timeline.overlay_frames(layer, fps), (k, k + 9), layer)
        self.assertEqual(timeline.overlay_frames({"start": 1.25, "end": 1.29}, Fraction(30)), (38, 39))  # else the next one

    def test_add_clips_per_channel_before_opacity_and_stops_at_the_handoff(self):
        self.tl["video"] = [{"color": "#d02210", "duration": 2}]
        Image.new("RGB", (64, 32), tuple(self.ink)).save(self.fore)
        base = {**self.overlay, "box": [0, 0, 1, 1], "start": 0, "end": 1, "blend": "add"}
        layers = [{**base, "opacity": 0.5}, {**base, "start": 1, "end": 2, "opacity": 1}]
        d = self.frames("uncovered", [])[0, 32, 80].astype(float)
        added = np.minimum(255, d + self.ink)
        got = self.frames("handoff", layers)
        np.testing.assert_allclose(got[9, 32, 80], (d + added) / 2, atol=3)
        np.testing.assert_allclose(got[10, 32, 80], added, atol=3)
        np.testing.assert_array_equal(self.frames("handoff-slice", layers, (9, 11)), got[9:11])

    def test_adjacent_single_frame_adds_at_30fps(self):
        self.tl.update(fps=30, video=[{"color": "#000000", "duration": 0.2}])
        layers = []
        for first, colour in [(1, "#ff0000"), (2, "#00ff00")]:
            path = self.media_dir / f"{first}.png"
            Image.new("RGB", (64, 32), colour).save(path)
            layers.append({"image": str(path), "blend": "add", "box": [0, 0, 1, 1],
                           "start": first / 30, "end": (first + 1) / 30})
        got = self.frames("two-flashes", layers, (0, 6))
        expected = np.zeros((6, 3))
        expected[1, 0] = expected[2, 1] = 255
        np.testing.assert_allclose(got[:, 32, 64], expected, atol=3)
        np.testing.assert_array_equal(self.frames("second-flash", layers, (2, 3)), got[2:3])

        out = self.root / "flashes.mp4"
        render.render_timeline({**self.tl, "overlays": layers}, out)
        np.testing.assert_allclose(self.decode(out, 6)[:, 32, 64], expected, atol=4)
        project = export.export(out)
        clips = ET.parse(project["fcpxml"]).findall(".//clip[@lane]")
        self.assertEqual([(c.get("offset"), c.get("duration")) for c in clips],
                         [("1/30s", "1/30s"), ("1/15s", "1/30s")])
        tracks = json.loads(Path(project["otio"]).read_text())["tracks"]["children"]
        for first, track in enumerate(tracks[1:3], 1):
            gap, clip = track["children"]
            durations = [item["source_range"]["duration"] for item in (gap, clip)]
            np.testing.assert_allclose([d["value"] / d["rate"] * 30 for d in durations], [first, 1])

    def test_short_add_only_converts_active_backdrop_frames(self):
        layer = {**self.overlay, "blend": "add", "start": 16 / 10, "end": 19 / 10}
        n = timeline.normalize({**self.tl, "overlays": [layer]})
        inputs, graph = render.graph(n)
        # Observe the actual frames entering RGB conversion without relying on CPU timing.
        graph = graph.replace("[rgb0]format=gbrp", "[rgb0]showinfo@backdrop=checksum=0,format=gbrp")
        result = subprocess.run([media.ffmpeg(), "-v", "info", *inputs, "-filter_complex", graph, "-map", "[vout]",
                                 "-f", "null", "-"], text=True, capture_output=True, check=True)
        pts = re.findall(r"\[showinfo@backdrop [^\]]+\] n:\s*\d+ pts:\s*(\d+)", result.stderr)
        self.assertEqual(list(map(int, pts)), [16, 17, 18])

    def test_low_rate_overlay_shows_its_last_frame_until_eof(self):
        short = self.media_dir / "red-green.mov"
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=red:s=128x64:r=30:d=2",
                        "-vf", "drawbox=c=lime:t=fill:enable='gte(t,1)'", "-c:v", "png", str(short)], check=True)
        self.tl.update(fps=30, video=[{"color": "#000000", "duration": 5}])
        for mode, filters, stop in (("add", "fps=1", 120), ("normal", "fps=1", 120),
                                    ("add", "select='eq(n,0)+between(n,30,34)'", 95),
                                    ("normal", "fps=120,trim=end_frame=1", 61)):
            with self.subTest(mode=mode, filters=filters):
                expected = np.zeros((150, 3))
                expected[60:min(90, stop), 0] = expected[90:stop, 1] = 255
                name = f"{mode}-{stop}"
                layer = {"source": str(short), "start": 2, "box": [0, 0, 1, 1], "blend": mode, "filters": filters}
                full = self.frames(name, [layer], (0, 150))
                np.testing.assert_allclose(full[:, 32, 64], expected, atol=4)
                bounds = (stop - 2, stop + 2)
                np.testing.assert_array_equal(self.frames(name + "-eof", [layer], bounds), full[stop - 2:stop + 2])

    def test_early_foreground_eof_stops_chroma_conversion(self):
        short = self.media_dir / "two-seconds.mov"
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=128x64:r=30:d=2",
                        "-c:v", "png", str(short)], check=True)
        tl = {**self.tl, "fps": 30, "video": [{"color": "#26384d", "duration": 30}]}

        def trace(layers, bounds):
            n = timeline.normalize({**tl, "overlays": layers})
            pic, origin = render.picture_window(n, *bounds) if bounds else (n, 0)
            inputs, graph = render.graph(pic, origin=origin)
            graph = graph.replace("[region0]crop=", "[region0]showinfo@up=checksum=0,crop=")
            graph = graph.replace("scale=flags=area,", "showinfo@down=checksum=0,scale=flags=area,")
            result = subprocess.run([media.ffmpeg(), "-v", "info", *inputs, "-filter_complex", graph,
                                     "-map", "[vout]", "-f", "framemd5", "-"], text=True, capture_output=True, check=True)
            pts = re.findall(r"\[showinfo@(up|down) [^\]]+\] n:\s*\d+ pts:\s*(-?\d+)", result.stderr)
            return result.stdout, {stage: [int(t) for name, t in pts if name == stage] for stage in ("up", "down")}

        for mode in ("add", "normal"):
            for filters, bounds in (("format=rgba", None), ("select=0", None), ("format=rgba", (600, 900))):
                with self.subTest(mode=mode, filters=filters, bounds=bounds):
                    layer = {"source": str(short), "start": 2, "box": [0, 0, 1, 1], "blend": mode, "filters": filters}
                    visible = filters != "select=0" and not bounds
                    reference = [{**layer, "end": 4}] if visible else []
                    output, pts = trace([layer], bounds)
                    self.assertEqual(output, trace(reference, bounds)[0])
                    expected = list(range(60, 120)) if visible else []
                    self.assertEqual(pts["down"], expected)
                    self.assertEqual(pts["up"][:len(expected)], expected)
                    self.assertLessEqual(len(pts["up"]), len(expected) + 5)  # bounded framesync lookahead

    def test_a_transparent_shot_shows_its_background_and_no_hidden_colour(self):
        still, film = self.media_dir / "layer-0.png", self.media_dir / "layer.mov"
        self.pixels[:, :17, 3] = 0
        for kind, shot in {"sequence": {"sequence": {"pattern": str(self.media_dir / "layer-%d.png"), "count": 1, "fps": 1}},
                           "still": {"image": str(still), "duration": 1}, "film": {"source": str(film)}}.items():
            for name, options in {"crop": {"fit": "crop"}, "pad": {"fit": "pad"}, "blur": {"fit": "blur"},
                                  "split": {"focus": [[0.2, 0.5], [0.8, 0.5]]},
                                  "camera": {"camera": {"from": [0.5, 0.5, 1], "to": [0.6, 0.5, 1.2]}}}.items():
                with self.subTest(kind=kind, name=name):
                    self.tl["video"] = [{**shot, "background": "#0000ff", **options}]
                    frames = []
                    for green in (False, True):
                        self.pixels[:, :17, :3] = [0, 255, 0] if green else self.ink
                        Image.fromarray(self.pixels).save(still)
                        if kind == "film":
                            subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-loop", "1", "-r", "10", "-t", "1", "-i", str(still),
                                            "-c:v", "png", str(film)], check=True)
                        frames.append(self.frames(f"{kind}-{name}-{green}", [], (0, 10), fmt="yuv420p"))
                    np.testing.assert_array_equal(*frames)
                    if name == "crop":
                        rgb = self.frames(f"{kind}-swatches", [], (0, 10))[0, 16]
                        np.testing.assert_allclose(rgb[4], [0, 0, 255], atol=3)
                        np.testing.assert_allclose(rgb[50], (self.ink + [0, 0, 255]) / 2, atol=3)
                        np.testing.assert_allclose(rgb[108], self.ink, atol=3)

    def test_a_transparent_picture_does_not_darken_the_others(self):
        """ffmpeg takes the colours of a layer as already mixed with black when it guesses from the transparent picture."""
        plate = {"image": str(self.media_dir / "plate.png")}
        Image.new("RGB", (64, 64), (200, 150, 100)).save(plate["image"])
        layers = [{**plate, "box": [0, 0, 0.2, 0.4], "start": 0, "end": 1},
                  {**plate, "box": [0.8, 0, 0.2, 0.4], "start": 0, "end": 1, "blend": "screen"}]
        shots = [{**plate, "duration": 1, "fit": "pad"}, {"color": "#000000", "duration": 1}]
        seen = {}
        for name, last in {"alone": shots[1], "beside": {"image": str(self.fore), "duration": 1, "fit": "blur"}}.items():
            self.tl["video"] = [shots[0], last]
            seen[name] = self.frames(name, layers)[:10]
        np.testing.assert_allclose(seen["alone"][5, 32, 64], (200, 150, 100), atol=3)
        np.testing.assert_allclose(seen["beside"].astype(int), seen["alone"], atol=1)

    def test_primary_sequence_applies_coverage_before_chroma_subsampling(self):
        seq = {"pattern": str(self.media_dir / "stripes-%d.png"), "count": 1, "fps": 1}
        stripes = np.full((64, 128, 4), [255, 0, 0, 255], np.uint8)
        stripes[:, ::2, 3] = 0
        Image.fromarray(stripes).save(seq["pattern"] % 0)
        red = self.media_dir / "red.png"
        Image.new("RGB", (128, 64), "red").save(red)
        for name, options in (("crop", {"fit": "crop"}), ("pad", {"fit": "pad", "background": str(red)}),
                              ("split-zoom", {"focus": [[0.25, 0.5], [0.75, 0.5]], "zoom": [1, 1.4]})):
            with self.subTest(name=name):
                self.tl["video"] = [{"sequence": seq, "background": "#ff0000", **options}]
                got = self.frames(f"primary-stripes-{name}", [], (0, 10))
                np.testing.assert_allclose(got, np.broadcast_to([255, 0, 0], got.shape), atol=3)

    def test_opaque_sequence_keeps_ordinary_image_scaling(self):
        path = self.media_dir / "rgb-0.png"
        y, x = np.mgrid[:32, :64]
        Image.fromarray(np.stack([x * 4, y * 8, x * y % 256], axis=2).astype(np.uint8)).save(path)
        seq = {"pattern": str(self.media_dir / "rgb-%d.png"), "count": 1, "fps": 1}
        self.tl["video"] = [{"image": str(path), "duration": 1, "fit": "pad"}]
        image = self.frames("ordinary", [], (0, 10), "yuv420p")
        self.tl["video"] = [{"sequence": seq, "fit": "pad"}]
        np.testing.assert_array_equal(self.frames("opaque-sequence", [], (0, 10), "yuv420p"), image)

    def test_exported_cards_exclude_the_editable_overlay(self):
        self.tl["video"] = [{"color": "#808080", "duration": 1}, {"title": "End", "background": "#808080", "duration": 1}]
        Image.new("RGB", (64, 32), "#808080").save(self.fore)
        overlay = {**self.overlay, "blend": "multiply", "box": [0, 0, 1, 1], "start": 0, "end": 2}
        out = self.root / "cards.mp4"
        render.render_timeline({**self.tl, "overlays": [overlay]}, out)
        project = export.export(out)
        self.assertIsNotNone(ET.parse(project["fcpxml"]).find(".//adjust-blend[@mode='4']"))
        bg, title = sorted((Path(project["folder"]) / "stills").glob("*.png"))
        for card in (bg, title):
            with Image.open(card) as im:
                np.testing.assert_allclose(im.convert("RGB").getpixel((4, 4)), [128] * 3, atol=2)
                if card == title:
                    self.assertGreater(im.convert("L").getextrema()[1], 160)

    def test_fit_clipping_and_an_offscreen_layer(self):
        bg = self.frames("base", [])
        o = {**self.overlay, "blend": "screen", "box": [0.75, 0.25, 0.375, 0.75]}
        contain = self.frames("contained", [o])
        cover = self.frames("covered", [{**o, "fit": "cover"}])
        np.testing.assert_array_equal(contain[8, 18, 120], bg[8, 18, 120])
        self.assertGreater(cover[8, 18, 120, 0], bg[8, 18, 120, 0] + 30)
        self.assertGreater(contain[8, 40, 123, 0], bg[8, 40, 123, 0] + 30)
        np.testing.assert_array_equal(self.frames("outside", [{**o, "box": [1, 0.5, 0.2, 0.2]}]), bg)

    def test_transparent_video_and_early_eof_leave_moving_backdrop_intact(self):
        path = self.media_dir / "moving.mov"
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=128x64:r=10:d=2",
                        "-c:v", "png", str(path)], check=True)
        self.tl["video"] = [{"source": str(path)}]
        bg = self.frames("moving-bg", [], fmt="yuv420p")
        transparent = {**self.overlay, "blend": "screen", "opacity": 0}
        np.testing.assert_array_equal(self.frames("transparent", [transparent], fmt="yuv420p"), bg)
        short = self.media_dir / "short.mov"
        subprocess.run([media.ffmpeg(), "-v", "error", "-i", str(path), "-frames:v", "4", "-c:v", "png", str(short)], check=True)
        overlay = {"source": str(short), "start": 0.5, "end": 1.8, "box": [0.25, 0.25, 0.5, 0.5], "blend": "multiply"}
        got = self.frames("early-eof", [overlay], fmt="yuv420p")
        np.testing.assert_array_equal(got[:5], bg[:5])
        self.assertTrue(np.any(got[5:9] != bg[5:9]))
        np.testing.assert_array_equal(got[9:], bg[9:])
        np.testing.assert_array_equal(self.frames("moving-slice", [overlay], bounds=(7, 14), fmt="yuv420p"), got[7:14])

    def test_numbered_overlay_blends_the_frame_at_the_playhead(self):
        for i in range(8):
            Image.new("RGBA", (64, 32), (28 * i, 70, 180, 255)).save(self.media_dir / f"frame-{i:02}.png")
        seq = {"pattern": str(self.media_dir / "frame-%02d.png"), "start_number": 0, "count": 8, "fps": 10}
        overlay = {"sequence": seq, "start": 0.3, "in": 0.1, "box": self.overlay["box"], "blend": "multiply"}
        got = self.frames("numbered", [overlay])
        bg = self.frames("bg", [])
        for k in range(3, 10):
            ink = np.array([28 * (k - 2), 70, 180])
            np.testing.assert_allclose(got[k, 32, 80], bg[k, 32, 80].astype(float) * ink / 255, atol=3)
        np.testing.assert_array_equal(got[10:], bg[10:])
        np.testing.assert_array_equal(self.frames("numbered-slice", [overlay], bounds=(7, 11)), got[7:11])

    def test_project_exports_and_review_preserve_each_mode(self):
        overlays = [{**self.overlay, "blend": mode, "opacity": opacity} for mode, opacity in (("multiply", 0.5), ("screen", 1), ("add", 0.75))]
        out = self.root / "edit.mp4"
        render.render_timeline({**self.tl, "overlays": overlays}, out)
        self.assertEqual([o["blend"] for o in review.state(str(out))["overlays"]], ["multiply", "screen", "add"])
        project = export.export(out)
        attrs = [el.attrib for el in ET.parse(project["fcpxml"]).iter("adjust-blend")]
        self.assertEqual(attrs, [{"amount": "0.5", "mode": "4"}, {"amount": "1", "mode": "10"}, {"amount": "0.75", "mode": "8"}])
        tracks = json.loads(Path(project["otio"]).read_text())["tracks"]["children"]
        self.assertEqual([t["children"][-1]["metadata"]["framx"]["blend"] for t in tracks[1:4]], ["multiply", "screen", "add"])
        state = review.state(str(out))
        saved = review.save(str(out), {"settings": state["settings"], "clips": [{"i": 0}, {"i": 1}],
                                       "overlays": [{"i": 0, "blend": "normal"}, {"i": 1},
                                                    {**self.overlay, "blend": "add"}]}, threading.Lock())
        self.assertEqual([o["blend"] for o in saved["state"]["overlays"]], ["normal", "screen", "add"])
        with self.assertRaisesRegex(ValueError, "overlay 1: blend"):
            timeline.normalize({**self.tl, "overlays": [{**self.overlay, "blend": "mulitply"}]})
        with self.assertRaisesRegex(ValueError, "blend applies to"):
            timeline.normalize({**self.tl, "overlays": [{"text": "hello", "blend": "screen"}]})
