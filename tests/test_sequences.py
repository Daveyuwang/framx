"""Frame-exact sequence inputs, interchange, and range previews on the bundled FFmpeg."""
import subprocess
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote, urlparse

import numpy as np
from PIL import Image

from framx import export, media, render, sound, timeline
from tests.helpers import IsolatedTestCase, SessionTestCase, make_index, make_music, make_video, sample_words


def decoded(movie, fmt="yuv420p"):
    return subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(movie), "-an", "-f", "rawvideo", "-pix_fmt", fmt, "-"])


class TestSequences(IsolatedTestCase):
    def sequence(self, ext, count, fps="30000/1001"):
        seq = {"pattern": str(self.media_dir / f"frame-%03d.{ext}"), "start_number": 10, "count": count, "fps": fps}
        for i in range(count):
            pixels = np.zeros((48, 64, 4), np.uint8)
            pixels[:, :, :3] = [10 + i * 3, 220, 30]
            pixels[:, 20:40, 3] = 128
            pixels[:, 40:, 3] = 255
            Image.fromarray(pixels).save(seq["pattern"] % (10 + i), lossless=True)
        return seq

    def test_graphics_without_sound_keep_the_editable_record_without_a_remux(self):
        from framx import headless
        seq = self.sequence("png", 24, fps=12)
        req = {"size": "320x180", "fps": 12, "video": [{"sequence": seq}]}
        out = self.root / "Ink.mp4"
        first = headless.edit_video(out, timeline=req, check="media", sidecars="none")
        second = headless.edit_video(self.root / "Label.mp4", video=out, check="media", sidecars="none",
                                     add_text={"text":"Ink", "end":1})
        for r in (first, second):
            self.assertFalse(r["media"]["audio"])
            self.assertEqual(r["media"]["frames"], 24)
            self.assertEqual(headless.prepare_edit(r["output"])["timeline"]["video"][0]["sequence"], seq)
        self.assertIn("resumed", second)
        still = {**req, "video":[{"color":"#112233", "duration":2}],
                 "overlays":[{"sequence":seq,"box":[0,0,1,1]}]}
        layered = headless.edit_video(self.root / "Composite.mp4", timeline=still, check="media")
        self.assertFalse(layered["media"]["audio"])
        music = make_music(self.media_dir / "song.wav", duration=2)
        for layout in (req, still):
            path = self.root / ("Song.mp4" if layout is req else "Over.mp4")
            with_music = headless.edit_video(path, timeline={**layout, "audio":[{"source":str(music)}]}, check="media")
            self.assertTrue(with_music["media"]["audio"])
            self.assertFalse(sound.silent_track(path))

    def test_a_proposal_binds_every_numbered_source_frame(self):
        from framx import proposals, review
        import json
        seq = self.sequence("png", 24, fps=12)
        out = self.root / "movie.mp4"
        render.render_timeline({"size": "320x180", "fps": 12, "captions": False, "video": [{"sequence": seq}]}, out)
        p = proposals.Proposal(out, {"version": str(review.record(out)["mtime"])}, "Add a title", "claude", None, saved=True)
        self.addCleanup(p.close)
        p.finish(json.dumps({"changes": {"overlays": [{"text": "Title", "start": .2, "end": 1}]}}))
        p.run.set(status="done")
        original = out.read_bytes()
        Image.new("RGB", (64, 48), "red").save(seq["pattern"] % 28)
        with self.assertRaisesRegex(ValueError, "changed"):
            p.accept()
        self.assertEqual(out.read_bytes(), original)

    def test_sequence_single_frame_edit_alpha_gap_and_export(self):
        for ext in ("png", "webp"):
            seq = self.sequence(ext, 9)
            file = Path(seq["pattern"] % 15)
            for layer in ("primary", "overlay"):
                with self.subTest(ext=ext, layer=layer):
                    tl = {"size": "64x48", "fps": seq["fps"], "video": [{"sequence": seq, "background": "#0000FF"}]}
                    if layer == "overlay":
                        tl.update(video=[{"color": "#0000FF", "duration": 0.3003}],
                                  overlays=[{"sequence": seq, "box": [0, 0, 1, 1]}])
                    out = self.root / f"{ext}-{layer}.mp4"
                    render.render_timeline(tl, out)
                    project = export.export(out)
                    xml = ET.parse(project["fcpxml"])
                    mov = next(unquote(urlparse(x.get("src")).path) for x in xml.iter("media-rep") if x.get("src").endswith(".mov"))
                    stills = {p: p.read_bytes() for p in (Path(project["folder"]) / "stills").glob("*.png")}
                    if layer == "overlay":  # the exported background colour card
                        self.assertTrue(stills)
                    self.assertIn(mov, Path(project["otio"]).read_text())
                    with Image.open(file) as im:
                        target = np.array(im.convert("RGBA"))
                    got = np.frombuffer(decoded(mov, "rgba"), np.uint8).reshape(9, 48, 64, 4)[5]
                    np.testing.assert_allclose(got[:, :, 3], target[:, :, 3], atol=1)
                    visible = target[:, :, 3] > 0
                    np.testing.assert_allclose(got[visible, :3], target[visible, :3], atol=3)
                    frame_bytes = 64 * 48 * 3 // 2
                    def preview(suffix):
                        p = self.root / f"{ext}-{layer}-{suffix}.mov"
                        render.render_timeline(tl, p, preview_frames=[0, 9])
                        raw = decoded(p)
                        self.assertEqual(len(raw), 9 * frame_bytes)
                        rgb = np.frombuffer(decoded(p, "rgb24"), np.uint8).reshape(9, 48, 64, 3)
                        np.testing.assert_allclose(rgb[0, 15, 5], [0, 0, 255], atol=8)
                        return [raw[i:i + frame_bytes] for i in range(0, len(raw), frame_bytes)]
                    before = preview("before")
                    target[:, 40:, 0] ^= 255
                    Image.fromarray(target).save(file, lossless=True)
                    after = preview("after")
                    self.assertEqual([i for i in range(9) if before[i] != after[i]], [5])
                    with self.assertRaisesRegex(ValueError, "sequence changed"):
                        export.export(out)
                    self.assertEqual({p: p.read_bytes() for p in stills}, stills)
            file.unlink()
            with self.assertRaisesRegex(ValueError, "frame 15"):
                timeline.normalize(tl)
            Image.new("RGBA", (32, 32)).save(file, lossless=True)
            with self.assertRaisesRegex(ValueError, "dimensions or pixel format"):
                timeline.normalize(tl)

    def test_range_frames_and_pcm_match_full_clock(self):
        fps = Fraction(30000, 1001)
        seq = self.sequence("png", 40)
        music = make_music(self.media_dir / "music.wav", duration=1)
        tl = {"size": "96x64", "fps": str(fps), "video": [
            {"color": "#aacc44", "duration": 0.9}, {"sequence": seq, "transition": {"duration": 0.3}},
            {"color": "#993311", "duration": 1.5}],
            "subtitles": [{"start": 1.92, "end": 2.75, "text": "Original clock"}],
            "overlays": [{"sequence": seq, "start": 1.8, "end": 2.9, "box": [0.2, 0.2, 0.4, 0.4]},
                         {"waveform": "mix", "start": 0.1, "end": 2.3, "box": [0, 0.7, 0.5, 0.2]}],
            "audio": [{"source": str(music), "loop": True}], "fade_out": 0.3}
        n = timeline.normalize(tl)
        path = self.root / "all.mov"
        render.render_timeline(tl, path, preview_frames=[0, n["frames"]])
        entire = decoded(path)
        pcm = sound.mix(n)[0]
        frame_bytes = 96 * 64 * 3 // 2
        for start, end in [(21, 28), (41, 46), (60, 82), (n["frames"] - 1, n["frames"])]:
            with self.subTest(start=start, end=end):
                p = self.root / f"{start}.mov"
                result = render.render_timeline(tl, p, preview_frames=[start, end])
                self.assertEqual(result["mix"], "cached full mix")
                self.assertTrue(decoded(p) == entire[start * frame_bytes:end * frame_bytes])
                raw = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(p), "-vn", "-f", "f32le", "-"])
                a, b = (round(t / fps * sound.RATE) for t in (start, end))
                self.assertTrue(raw == pcm[a:b].tobytes())
        with self.assertRaisesRegex(ValueError, "preview_frames"):
            render.render_timeline(tl, self.root / "bad.mp4", preview_frames=[0, n["frames"] + 1])
        self.assertFalse(render.record_path(path).exists())
        self.assertFalse(path.with_suffix(".words.json").exists())

    def test_global_fps_filter_keeps_preview_frames_on_the_audio_clock(self):
        music = make_music(self.media_dir / "music.wav", duration=6)
        tl = {"size": "64x48", "fps": 30, "filters": "fps=5", "video": [
            {"color": "#ff0000", "duration": 1}, {"color": "#0000ff", "duration": 4},
            {"color": "#00ff00", "duration": 2 / 30}], "audio": [{"source": str(music)}]}
        pcm = sound.mix(timeline.normalize(tl))[0]
        # The two-frame green tail ends before the filter produces its next sample.
        expected = np.zeros((152, 3))
        expected[:30, 0] = expected[30:, 2] = 255
        for bounds in (None, (5, 10), (30, 60), (151, 152)):
            with self.subTest(bounds=bounds):
                start, end = bounds or (0, 152)
                path = self.root / (f"preview-{start}.mov" if bounds else "delivery.mp4")
                render.render_timeline(tl, path, preview_frames=bounds)
                rgb = np.frombuffer(decoded(path, "rgb24"), np.uint8).reshape(-1, 48, 64, 3)
                np.testing.assert_allclose(rgb[:, 24, 32], expected[start:end], atol=4)
                self.assertEqual(media.probe(path)["fps"], 30)
                if bounds:
                    audio = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(path), "-vn", "-f", "f32le", "-"])
                    samples_per_frame = sound.RATE // tl["fps"]
                    self.assertTrue(audio == pcm[start * samples_per_frame:end * samples_per_frame].tobytes())

    def test_seek_preserves_vfr_cadence_after_an_off_frame_trim(self):
        src = self.media_dir / "vfr.mkv"
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=160x96:r=60:d=10",
                        "-vf", "select='not(mod(n,3))+not(mod(n,7))'", "-fps_mode", "vfr", "-c:v", "libx264",
                        "-g", "42", str(src)], check=True)
        tl = {"size": "128x80", "fps": "30000/1001", "video": [{"source": str(src), "in": 0.21, "out": 9.7}]}
        n = timeline.normalize(tl)
        start, end = 186, 231
        selected, origin = render.picture_window(n, start, end)
        self.assertEqual(origin, start)
        self.assertGreater(float(selected["video"][0]["seek"]), 5)
        full, part = self.root / "whole.mov", self.root / "part.mov"
        render.render_timeline(tl, full, preview_frames=[0, n["frames"]])
        render.render_timeline(tl, part, preview_frames=[start, end])
        stride = 128 * 80 * 3 // 2
        self.assertTrue(decoded(part) == decoded(full)[start * stride:end * stride])

    def test_range_keeps_the_cut_and_transition_on_the_output_grid(self):
        for fps, second, start, end in [(30, {}, 29, 35), (24, {"transition": {"duration": 0.3}}, 16, 23)]:
            tl = {"size": "64x48", "fps": fps, "video": [
                {"color": "#313bf2", "duration": 1}, {"color": "#021733", "duration": 1, **second}]}
            full, part = self.root / f"whole-{fps}.mov", self.root / f"cut-{fps}.mov"
            render.render_timeline(tl, full, preview_frames=[0, timeline.normalize(tl)["frames"]])
            render.render_timeline(tl, part, preview_frames=[start, end])
            stride = 64 * 48 * 3 // 2
            raw = decoded(full)
            self.assertNotEqual(raw[start * stride:(start + 1) * stride], raw[(end - 1) * stride:end * stride])
            self.assertTrue(decoded(part) == raw[start * stride:end * stride])

    def assert_window_matches(self, tl, start, end):
        n = timeline.normalize(tl)
        whole, part = self.root / "all-frames.mov", self.root / "slice.mov"
        for path, bounds in [(whole, (0, n["frames"])), (part, (start, end))]:
            path.unlink(missing_ok=True)
            render.render_timeline(tl, path, preview_frames=bounds)
        stride = n["size"][0] * n["size"][1] * 3 // 2
        pixels = decoded(whole)
        self.assertEqual(len(pixels), n["frames"] * stride)
        self.assertTrue(decoded(part) == pixels[start * stride:end * stride])
        return np.frombuffer(pixels, np.uint8).reshape(-1, stride)

    def test_preview_in_held_video_tail(self):
        src = make_video(self.media_dir / "short.mp4", duration=4.87, size="96x64", fps=30)
        tl = {"size": "96x64", "fps": 30, "video": [{"source": str(src), "out": 5.04, "mute": True}]}
        pixels = self.assert_window_matches(tl, 148, 151)
        np.testing.assert_array_equal(pixels[148:], np.repeat(pixels[145:146], 3, axis=0))

    def test_temporal_filters_keep_the_next_cut_on_its_frame(self):
        still = self.media_dir / "card.png"
        Image.new("RGB", (96, 64), "red").save(still)
        src = make_video(self.media_dir / "moving.mp4", duration=2, size="96x64", fps=10)
        for filters in ("tblend=all_mode=average", "tpad=stop_mode=clone:stop_duration=1", "select=0"):
            tl = {"size": "96x64", "fps": 10, "video": [{"image": str(still), "duration": 2, "filters": filters},
                                                         {"source": str(src), "mute": True}]}
            pixels = self.assert_window_matches(tl, 20, 30)
            self.assertFalse(np.array_equal(pixels[19], pixels[20]))
            if filters == "select=0":
                self.assertTrue((pixels[:20, :96 * 64] == 16).all())

    def test_gif_background_preserves_clip_clock_in_range_previews(self):
        bg = self.media_dir / "changing.gif"
        frames = [Image.new("RGB", (64, 48), c) for c in ("red", "blue", "green")]
        frames[0].save(bg, save_all=True, append_images=frames[1:], duration=300, loop=0)
        narrow = self.media_dir / "inset.png"
        Image.new("RGB", (16, 48), "white").save(narrow)
        tl = {"size": "64x48", "fps": 10, "video": [{"image": str(narrow), "background": str(bg), "fit": "pad", "duration": 3}]}
        self.assert_window_matches(tl, 19, 26)
        tl["video"] = [{"image": str(bg), "duration": 1}, {"title": "End", "duration": 3, "background": "blur"}]
        self.assert_window_matches(tl, 29, 36)

    def test_resampled_sequence_uses_only_selected_frames_and_holds_the_displayed_frame(self):
        seq = self.sequence("png", 8, "120")
        for i in range(8):
            Image.new("RGB", (64, 48), (22 + 30 * i,) * 3).save(seq["pattern"] % (10 + i))
        for k, (limits, indices) in enumerate([
            ({"out": 1 / 120}, [0]), ({"in": 7 / 120}, [7]), ({}, [1, 5]),
            ({"reverse": True}, [5, 1]), ({"in": 1 / 120, "speed": 1.5}, [3]),
        ]):
            tl = {"size": "64x48", "fps": 30, "video": [
                {"sequence": seq, **limits}, {"title": "End", "background": "blur", "duration": 0.5}]}
            n = timeline.normalize(tl)
            out = self.root / f"hold-{k}.mov"
            render.render_timeline(tl, out, preview_frames=[0, n["frames"]])
            frames = np.frombuffer(decoded(out, "rgb24"), np.uint8).reshape(-1, 48, 64, 3)
            np.testing.assert_allclose(frames[:len(indices), 0, 0, 0], [22 + 30 * i for i in indices], atol=2)
            # A card after the same static image provides the expected darkened, blurred frame.
            still = seq["pattern"] % (10 + indices[-1])
            reference = {**tl, "video": [{"image": still, "duration": max(0.04, len(indices) / 30)}, tl["video"][1]]}
            hold = self.root / f"expected-{k}.mov"
            render.render_timeline(reference, hold, preview_frames=[len(indices), len(indices) + 1])
            self.assertTrue(np.array_equal(frames[len(indices)], np.frombuffer(decoded(hold, "rgb24"), np.uint8).reshape(48, 64, 3)))

        for index in (0, 7):
            tl = {"size": "64x48", "fps": 30, "video": [{"color": "#000000", "duration": 1}],
                  "overlays": [{"sequence": seq, "box": [0, 0, 1, 1], "in": index / 120, "end": 1 / 120}]}
            out = self.root / f"inset-{index}.mov"
            render.render_timeline(tl, out, preview_frames=[0, 2])
            frames = np.frombuffer(decoded(out, "rgb24"), np.uint8).reshape(2, 48, 64, 3)
            np.testing.assert_allclose(frames[:, 0, 0, 0], [22 + 30 * index, 0], atol=2)

        tl = {"size": "64x48", "fps": 20, "video": [{"sequence": seq, "speed": 0.6666666666666667, "reverse": True}]}
        n = timeline.normalize(tl)
        held = render.last_frame(n["video"][0], timeline.rate(n))
        out = self.root / "fractional-speed.mov"
        render.render_timeline(tl, out, preview_frames=[n["frames"] - 1, n["frames"]])
        with Image.open(held["image"]) as img:
            np.testing.assert_allclose(np.frombuffer(decoded(out, "rgb24"), np.uint8)[:3], img.getpixel((0, 0)), atol=2)

        # The preceding cut rounds down at 2.5 output frames and this sequence ends at 3.5, rounded up.
        tl = {"size": "64x48", "fps": 20, "video": [{"color": "#000000", "duration": 0.125},
              {"sequence": {**seq, "fps": 20, "count": 1}}]}
        tail = self.root / "held-tail.mov"
        render.render_timeline(tl, tail, preview_frames=[3, 4])
        np.testing.assert_allclose(np.frombuffer(decoded(tail, "rgb24"), np.uint8), 22, atol=2)

    def test_manual_cjk_subtitles_look_the_same_on_both_preview_paths(self):
        src = make_video(self.media_dir / "voice.mp4", duration=1, size="320x180")
        make_index(src, [{**sample_words()[0], "w": "你好"}], language="zh")
        tl = {"size": "320x180", "fps": 30, "video": [{"source": str(src)}], "captions": False,
              "subtitles": [{"start": 0, "end": 1, "text": "東京 Tokyo 上海"}]}
        whole, part, draft = [self.root / f"{name}.mp4" for name in ("whole", "part", "draft")]
        render.render_timeline(tl, whole, draft=True)
        render.render_timeline(tl, part, preview_frames=[0, 30])
        render.render_preview(tl, draft, [], preview_frames=[0, 30])
        expected = decoded(whole)
        self.assertTrue(decoded(part) == expected)
        self.assertTrue(decoded(draft) == expected)

    def test_snapping_preserves_the_only_selected_source_frame(self):
        seq = self.sequence("png", 1, "1")
        music = make_music(self.media_dir / "beat.wav")
        cut = sound.music(music)["beats"][2] - 0.1
        tl = {"size": "64x48", "fps": 30, "snap": "beats", "audio": [{"source": str(music)}],
              "video": [{"color": "#000000", "duration": cut}, {"sequence": seq}]}
        n = timeline.normalize(tl)
        self.assertEqual(n["video"][1]["in"], 0)
        self.assertEqual(n["video"][1]["start"], round(cut * 30))

    def test_audio_cache_reuses_visual_overlay_edits_and_invalidates_a_gain_change(self):
        src = make_video(self.media_dir / "inset.mp4", duration=1, size="64x48")
        overlay = {"source": str(src), "mute": False}
        tl = {"size": "64x48", "fps": 30, "video": [{"color": "#112233", "duration": 1}], "loudness": None}
        def pcm(**changes):
            return sound.preview_pcm(timeline.normalize({**tl, "overlays": [{**overlay, **changes}]}), self.root)
        first, _, made = pcm()
        again, _, reused = pcm(box=[0, 0, 0.4, 0.4], fit="cover", opacity=0.4, filters="hflip")
        quieter, _, remixed = pcm(gain=-10)
        self.assertEqual((made, reused, remixed), ("full mix", "cached full mix", "full mix"))
        self.assertEqual(again, first)
        self.assertNotEqual(first.read_bytes(), quieter.read_bytes())

    def test_audio_cache_evicts_old_mixes_while_previews_can_still_read_them(self):
        src = make_video(self.media_dir / "speech.mp4", duration=1, size="64x48", fps=10)
        cache = self.cache_dir / "preview-audio"
        def preview(gain, name, voices=False):
            n = timeline.normalize({"video": [{"source": str(src), "gain": gain}], "loudness": None})
            directory = self.root / name
            directory.mkdir()
            return sound.preview_pcm(n, directory, voices=voices)
        with patch.object(sound, "PREVIEW_CACHE_BYTES", 2 * sound.RATE * 8):
            a, _, _ = preview(0, "a")
            b, _, _ = preview(-3, "b")
            _, _, hit = preview(0, "reuse-a")
            self.assertEqual(hit, "cached full mix")
            c, _, _ = preview(-6, "c")
            keys = {p.name for p in cache.iterdir() if p.is_dir()}
            self.assertEqual(keys, {a.parent.name, c.parent.name})
            original = b.read_bytes()
            # Two simultaneous waveform previews need two files each. Either may evict the other's entry.
            with ThreadPoolExecutor(2) as pool:
                both = list(pool.map(lambda i: preview(-8 - i, f"wave-{i}", True), range(2)))
            self.assertLessEqual(sum(p.stat().st_size for p in cache.glob("*/*.f32")), sound.PREVIEW_CACHE_BYTES)
            for mixed, voice, _ in both:
                self.assertEqual(len(mixed.read_bytes()), sound.RATE * 8)
                self.assertEqual(len(voice.read_bytes()), sound.RATE * 8)
            self.assertEqual(b.read_bytes(), original)
            self.assertNotEqual(a.read_bytes(), original)
        with patch.object(sound, "PREVIEW_CACHE_BYTES", 1):
            big, _, mode = preview(-12, "uncached")
            self.assertEqual(mode, "full mix")
            self.assertEqual(big.parent, self.root / "uncached")
            self.assertFalse(list(cache.glob("*/*.f32")))

    def test_fractional_trim_and_one_frame_sequence(self):
        seq = self.sequence("png", 5, "120")
        tl = {"video": [{"sequence": seq, "in": 0.002, "out": 0.014}]}
        n = timeline.normalize(tl)
        self.assertEqual(n["frames"], 1)
        self.assertEqual(n["video"][0]["in"], 1 / 120)
        out = self.root / "one.mp4"
        render.render_timeline(tl, out)
        xml = ET.parse(export.export(out)["fcpxml"])
        self.assertEqual(xml.find(".//spine/asset-clip").get("start"), "1/120s")
        with self.assertRaisesRegex(ValueError, "no sequence frames"):
            timeline.normalize({"video": [{"sequence": seq, "in": 0.002, "out": 0.004}]})

    def test_exported_sequence_decodes_in_avfoundation(self):
        seq = self.sequence("png", 9)
        out = self.root / "edit.mp4"
        render.render_timeline({"video": [{"sequence": seq}]}, out)
        project = export.export(out)
        xml = ET.parse(project["fcpxml"])
        mov = next(unquote(urlparse(x.get("src")).path) for x in xml.iter("media-rep") if x.get("src").endswith(".mov"))
        swift = self.root / "read.swift"
        swift.write_text("""
import AVFoundation
let asset = AVURLAsset(url: URL(fileURLWithPath: CommandLine.arguments[1]))
let reader = try AVAssetReader(asset: asset)
let track = asset.tracks(withMediaType: .video)[0]
let output = AVAssetReaderTrackOutput(track: track, outputSettings: [
    String(kCVPixelBufferPixelFormatTypeKey): kCVPixelFormatType_32BGRA
])
reader.add(output)
var count = 0
if reader.startReading() {
    while output.copyNextSampleBuffer() != nil { count += 1 }
}
guard reader.status == .completed else { throw reader.error ?? NSError(domain: "test", code: 1) }
print(count)
""")
        count = subprocess.check_output(["swift", "-suppress-warnings", str(swift), mov], text=True)
        self.assertEqual(int(count), seq["count"])


class TestSequencesInStudio(SessionTestCase):
    sequence = TestSequences.sequence

    def test_the_page_gets_a_movie_of_the_frames(self):
        """A browser plays no numbered pictures. Transparent ones stay transparent, in a WebM or in the HEVC that Safari needs."""
        solid = {"pattern": str(self.media_dir / "solid-%02d.png"), "count": 12, "fps": 12}
        for k in range(12):
            Image.new("RGB", (64, 48), (20 * k, 90, 200)).save(solid["pattern"] % k)
        clear = self.sequence("png", 24, fps="24")
        out = self.edit("Frames.mp4", timeline={"size": "128x96", "fps": 24, "captions": False, "video": [{"sequence": solid}], "overlays": [
            {"sequence": clear, "start": 0, "end": 1, "box": [0, 0, .5, .5]}]}, check="media")[0]["output"]
        page = self.page(out)
        shot, layer = page["clips"][0], page["overlays"][0]
        self.assertEqual([bool(shot.get("alpha")), layer["alpha"], shot["view"]["part"], layer["source_duration"]], [False, True, [0, 0, 1, 1], 1])

        def played(row, kind, query=""):
            request = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/source/{row['media_id']}{query}", headers={"X-Framx-Key": self.app.key})
            with urllib.request.urlopen(request, timeout=20) as reply:
                self.assertEqual(reply.headers["Content-Type"], kind)
                (self.root / "played").write_bytes(reply.read())
            decoder = ["-c:v", "libvpx-vp9"] if kind == "video/webm" else []  # the one that reads the transparency
            self.assertEqual(media.probe(self.root / "played")["height"], 360)  # Chrome misreads the colours of a lower one
            raw = subprocess.check_output([media.ffmpeg(), "-v", "error", *decoder, "-i", str(self.root / "played"), "-vf", "scale=64:48:flags=area",
                                           "-f", "rawvideo", "-pix_fmt", "rgba", "-"])
            return np.frombuffer(raw, np.uint8).reshape(-1, 48, 64, 4).astype(int)
        frames = played(shot, "video/mp4")
        self.assertEqual(len(frames), 12)
        for k, frame in enumerate(frames):
            self.assertLess(abs(frame[24, 32] - (20 * k, 90, 200, 255)).max(), 5, k)
        for kind, query in ("video/webm", ""), ("video/mp4", "?hevc=1"):
            frames = played(layer, kind, query)
            self.assertEqual(len(frames), 24)
            for k, frame in enumerate(frames):
                self.assertLess(abs(frame[24, [8, 30], 3] - (0, 128)).max(), 5, (kind, k))
                self.assertLess(abs(frame[24, 52] - (10 + 3 * k, 220, 30, 255)).max(), 6, (kind, k))
        self.assertEqual([self.app.media_entry(pictures["pattern"] % 11)["alpha"] for pictures in (clear, solid)], [True, False])
        Image.new("RGB", (64, 48), "red").save(solid["pattern"] % 5)
        with self.assertRaises(urllib.error.HTTPError) as refused:  # the page keeps the saved movie then
            played(shot, "video/mp4")
        self.assertIn("changed", refused.exception.read().decode())
