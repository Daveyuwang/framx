"""Exporting a rendered edit as a project for an editing app, from real renders."""
import json
import subprocess
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path

import numpy as np
from PIL import Image

from framx import media, render
from framx.export import export
from tests.helpers import IsolatedTestCase, make_index, make_music, make_video, sample_words


def seconds(t: str) -> Fraction:
    return Fraction(t[:-1])


class TestExport(IsolatedTestCase):

    def setUp(self):
        super().setUp()
        self.talk = make_video(self.media_dir / "talk.mp4", duration=3.0, size="640x360", fps=30)
        make_index(self.talk, sample_words())
        self.bed = make_music(self.media_dir / "bed.wav", duration=6.0, bpm=120)
        self.out = self.root / "clip.mp4"
        self.res = render.render_timeline({
            "size": "360x640", "fps": 30, "captions": True,
            "video": [
                {"source": str(self.talk), "in": 0.20, "out": 1.25, "focus": [0.2, 0.5]},
                {"source": str(self.talk), "in": 1.5, "out": 2.7, "transition": {"type": "fade", "duration": 0.3}},
                {"source": str(self.talk), "in": 0.0, "out": 1.0, "speed": 2, "mute": True},
                {"source": str(self.talk), "at": 2.0, "duration": 0.5},
                {"title": ["Ada Lovelace"], "duration": 1.0},
            ],
            "overlays": [{"text": "Opening note", "start": 0.1, "end": 1.0, "position": "top"}],
            "audio": [{"source": str(self.bed), "in": 0.5, "under": 18, "duck": True, "fade_out": 0.5}],
        }, self.out)
        self.n = self.res["timeline"]

    def test_both_projects_place_every_clip_where_the_render_has_it(self):
        r = export(self.out)
        total = Fraction(self.n["frames"], 30)

        seq = ET.parse(r["fcpxml"]).getroot().find("library/event/project/sequence")
        self.assertEqual(seconds(seq.get("duration")), total)
        spine = list(seq.find("spine"))
        clips = [e for e in spine if e.tag != "transition"]
        self.assertEqual([e.tag for e in clips], ["asset-clip", "asset-clip", "asset-clip", "clip", "clip"])
        # back to back, and together exactly as long as the render
        ends = [seconds(e.get("offset")) + seconds(e.get("duration")) for e in clips]
        self.assertEqual([seconds(e.get("offset")) for e in clips[1:]], ends[:-1])
        self.assertEqual(ends[-1], total)
        # the 9-frame fade is centred on the cut: 4 frames either side, and the second clip starts 4 frames in
        fade = next(e for e in spine if e.tag == "transition")
        self.assertEqual(seconds(fade.get("duration")), Fraction(8, 30))
        self.assertEqual(seconds(clips[1].get("start")), Fraction(3, 2) + Fraction(4, 30))
        self.assertEqual(seconds(fade.get("offset")) + Fraction(4, 30), seconds(clips[1].get("offset")))
        # framing kept: filled to the tall frame and moved right to keep the left of the picture
        self.assertEqual(clips[0].find("adjust-conform").get("type"), "fit")
        scale = clips[0].find("adjust-transform").get("scale").split()
        self.assertAlmostEqual(float(scale[0]), (640 / 360) / (360 / 640), places=6)
        self.assertEqual(scale[0], scale[1])
        self.assertGreater(float(clips[0].find("adjust-transform").get("position").split()[0]), 0)
        # the fast clip is retimed and plays no sound; the music sits under the first clip on its own lane
        self.assertEqual(clips[2].get("srcEnable"), "video")
        self.assertIsNotNone(clips[2].find("timeMap"))
        music = clips[0].find("asset-clip[@lane='-1']")
        self.assertEqual(music.get("audioRole"), "music")
        self.assertEqual(seconds(music.get("duration")), total)
        self.assertIsNotNone(music.find("adjust-volume/param/keyframeAnimation"))
        self.assertEqual(clips[0].find("marker").get("value"), "Opening note")
        self.assertEqual(clips[4].find("marker").get("value"), "Ada Lovelace")

        tl = json.loads(open(r["otio"]).read())
        tracks = tl["tracks"]["children"]
        self.assertEqual([t["kind"] for t in tracks], ["Video", "Audio", "Audio"])
        frames = lambda track: sum(Fraction(c["source_range"]["duration"]["value"]).limit_denominator(1000)
                                   / Fraction(c["source_range"]["duration"]["rate"]).limit_denominator(1001)
                                   for c in track["children"] if c["OTIO_SCHEMA"] != "Transition.1")
        self.assertEqual(frames(tracks[0]), total)
        self.assertEqual(frames(tracks[1]), total)
        fast = [c for c in tracks[0]["children"] if c["OTIO_SCHEMA"] == "Clip.1"][2]
        self.assertEqual(fast["effects"][0]["time_scalar"], 2.0)
        self.assertEqual({m["name"] for m in tl["tracks"]["markers"]}, {"Opening note", "Ada Lovelace"})

        self.assertTrue(open(r["srt"]).read().startswith("1\n00:00:00"))
        self.assertEqual(r["stills"], 2)  # the held frame and the title card
        self.assertTrue(any("marker" in x for x in r["notes"]))
        self.assertTrue(any("18 dB under the voices" in x for x in r["notes"]))

    def test_the_notes_name_a_split_a_background_a_caption_file_and_an_adopted_change(self):
        ass = self.root / "own.ass"
        ass.write_text("[Script Info]\nPlayResX: 360\nPlayResY: 640\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize\n"
                       "Style: Caption,Arial,30\nStyle: Note,Arial,20\n\n[Events]\nFormat: Layer, Start, End, Style, Text\n"
                       "Dialogue: 0,0:00:00.00,0:00:00.90,Caption,Hello there\nDialogue: 0,0:00:00.00,0:00:00.90,Note,Bonjour\n")
        out = self.root / "laid.mp4"
        render.render_timeline({
            "size": "360x640", "fps": 30, "captions": False, "caption_file": str(ass),
            "video": [{"source": str(self.talk), "in": 0.2, "out": 1.2, "focus": [[0.25, 0.5], [0.75, 0.5]]},
                      {"source": str(self.talk), "in": 1.5, "out": 2.5, "fit": "pad", "background": "#204060"},
                      {"title": ["End"], "duration": 0.5, "background": "blur"}],
        }, out)
        from framx import review
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-i", str(out), "-vf", "hue=s=0", "-c:a", "copy",
                        str(self.root / "grey.mp4")], check=True)
        out.write_bytes((self.root / "grey.mp4").read_bytes())
        review.adopt(out, "black and white")
        notes = "\n".join(export(out)["notes"])
        self.assertIn("two crops of one picture in clip 1", notes)
        self.assertIn("A colour or picture behind a picture becomes black", notes)
        self.assertNotIn("blurred fill", notes)  # the blurred card is a still of the render
        self.assertIn("own.ass is left out", notes)
        self.assertIn("its line in another style is not here", notes)
        self.assertIn("not here (black and white)", notes)

    def test_a_waveform_is_left_out_and_named(self):
        out = self.root / "wave.mp4"
        render.render_timeline({"size": "360x640", "fps": 30, "captions": False,
                                "video": [{"source": str(self.talk), "in": 0.2, "out": 2.7}],
                                "overlays": [{"waveform": "voices", "box": [0.1, 0.2, 0.8, 0.15], "start": 0.5}]}, out)
        r = export(out)
        self.assertIn("Waveforms of the sound are left out (overlay 1, of the voices, 0.50-2.50 s)", "\n".join(r["notes"]))
        seq = ET.parse(r["fcpxml"]).getroot().find("library/event/project/sequence")
        self.assertEqual(len(seq.findall(".//*[@lane='1']")), 0)  # nothing drawn over the clip
        self.assertEqual([t["name"] for t in json.loads(open(r["otio"]).read())["tracks"]["children"]], ["V1", "A1"])

    def test_a_moving_looped_retimed_overlay_exports_and_what_an_editor_cannot_show_is_named(self):
        folder = self.media_dir / "badge"
        folder.mkdir()
        for k in range(6):
            Image.fromarray(np.full((40, 60, 4), [40 * k, 90, 200, 255], np.uint8)).save(folder / f"b-{k:04d}.png")
        move = {"from": [0.05, 0.7, 0.3, 0.2], "to": [0.6, 0.1, 0.3, 0.2], "ease": "ease_out", "during": [0.5, 1.0]}
        out = self.root / "moving.mp4"
        render.render_timeline({"size": "320x180", "fps": 30, "captions": True, "video": [{"source": str(self.talk), "in": 0.2, "out": 2.7}],
                                "overlays": [{"sequence": {"pattern": str(folder / "b-%04d.png"), "count": 6, "fps": 10},
                                              "start": 0.2, "end": 2.2, "box": move, "above_captions": True, "loop": True, "speed": 0.5},
                                             {"source": str(self.talk), "start": 1.0, "end": 2.0, "box": [0.7, 0.7, 0.25, 0.25],
                                              "speed": 2, "mute": True}]}, out)
        r = export(out)

        root = ET.parse(r["fcpxml"]).getroot()
        # six frames at half speed play 1.2 s, then again from the first: 36 and 24 of the timeline's frames from frame 6
        passes = root.findall(".//asset-clip[@lane='1']")
        self.assertEqual([seconds(e.get("duration")) for e in passes], [Fraction(36, 30), Fraction(24, 30)])
        for e in passes:  # retimed, in the order the DTD asks for
            self.assertEqual([c.tag for c in e][:3], ["timeMap", "adjust-conform", "adjust-transform"])
        # keys from the first of the move's frames to the last, 15 to 29, in the clip's own time; the second pass rests at `to`
        keys = passes[0].findall("adjust-transform/param[@name='position']/keyframeAnimation/keyframe")
        self.assertEqual([seconds(keys[k].get("time")) for k in (0, -1)], [Fraction(15 - 6, 30), Fraction(29 - 6, 30)])
        self.assertEqual([keys[k].get("value") for k in (0, -1)], ["-53.3333 -30.0000", "44.4444 30.0000"])
        self.assertIsNone(passes[0].find("adjust-transform/param[@name='scale']"))  # both boxes have one size
        self.assertEqual([dict(e.find("adjust-transform").attrib) for e in passes], [
            {"position": "-53.3333 -30.0000", "scale": "0.200000 0.200000"}, {"position": "44.4444 30.0000", "scale": "0.200000 0.200000"}])
        self.assertIsNone(passes[1].find("adjust-transform/param"))
        fast = root.find(".//asset-clip[@lane='2']")
        self.assertIsNotNone(fast.find("timeMap"))
        self.assertEqual(seconds(fast.get("duration")), 1)

        tracks = json.loads(Path(r["otio"]).read_text())["tracks"]["children"]
        looped = [c for c in tracks[1]["children"] if c["OTIO_SCHEMA"] == "Clip.1"]
        self.assertEqual(len(looped), 2)
        self.assertEqual({k: looped[0]["metadata"]["framx"].get(k) for k in ("box", "move", "above_captions", "loop", "speed")},
                         {"box": move["from"], "move": {k: move[k] for k in ("to", "ease", "during")}, "above_captions": True,
                          "loop": True, "speed": 0.5})
        self.assertEqual(looped[1]["effects"][0]["time_scalar"], 0.5)
        self.assertEqual(tracks[2]["children"][-1]["effects"][0]["time_scalar"], 2.0)
        notes = "\n".join(r["notes"])
        self.assertIn("Overlay 1 moves to another box", notes)
        self.assertIn("Overlay 1 covers the captions in the render", notes)
        self.assertNotIn("Overlay 2", notes)

    def test_padded_picture_keeps_its_caption_clearance(self):
        out = self.root / "pad.mp4"
        render.render_timeline({"size": "640x480", "fps": 30, "captions": False,
                                "video": [{"source": str(self.talk), "in": 0, "out": 1, "fit": "pad", "mute": True}],
                                "subtitles": [{"text": "Title", "start": 0.2, "end": 0.7}]}, out)
        r = export(out)
        position = lambda kind: ET.parse(r[kind]).find(".//spine/asset-clip/adjust-transform").get("position")
        pixels = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(out), "-frames:v", "1",
                                          "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
        picture = np.frombuffer(pixels, np.uint8).reshape(480, 640, 3)
        rows = np.flatnonzero(picture.mean(axis=(1, 2)) > 12)
        top, height = rows[0], rows[-1] - rows[0] + 1
        self.assertEqual(top, 72)
        self.assertEqual(height, 360)
        offset = (480 - height) / 2 - top
        self.assertEqual(position("fcpxml"), f"0.0000 {offset / 480 * 100:.4f}")  # Final Cut Pro goes by the frame's height,
        self.assertEqual(position("resolve"), f"0.0000 {offset / height * 100:.4f}")  # Resolve by the fitted picture's

    def test_voice_from_a_video_uses_only_its_audio_stream(self):
        out = self.root / "voice.mp4"
        render.render_timeline({"size": "320x180", "fps": 30, "captions": False,
                                "video": [{"color": "#202020", "duration": 1}],
                                "audio": [{"source": str(self.talk), "role": "voice", "in": 0.5, "end": 1}]}, out)
        root = ET.parse(export(out)["fcpxml"]).getroot()
        voice = root.find(".//audio[@lane='-1']")
        self.assertEqual(voice.get("role"), "dialogue")
        self.assertEqual(seconds(voice.get("start")), Fraction(1, 2))
        self.assertEqual(seconds(voice.get("duration")), 1)
        self.assertIsNotNone(voice.find("adjust-volume"))
        self.assertEqual(root.find(f".//asset[@id='{voice.get('ref')}']").get("hasVideo"), "1")

    def test_an_export_leaves_alone_what_framx_did_not_write(self):
        def make(name, shot):
            render.render_timeline({"size": "160x120", "fps": 15, "captions": False, "video": [shot]}, self.root / name)
            return self.root / name
        card, shot = {"title": ["Hi"], "duration": 0.5}, {"source": str(self.talk), "in": 0, "out": 0.5}
        own = self.root / "card project"
        (own / "stills").mkdir(parents=True)
        mine = [own / "stills" / "beach.png", own / "card.fcpxml"]
        for path in mine:
            path.write_text("mine")
        first = Path(export(make("card.mp4", card))["folder"])
        other = Path(export(make("card.mov", card))["folder"])  # another movie of the same name
        self.assertEqual([first.name, other.name], ["card project 2", "card project 3"])
        self.assertEqual(sorted(p for p in own.rglob("*") if p.is_file()), sorted(mine))

        # The next version goes into the folder of the first. Only the card that framx itself put there goes.
        mine += [first / "stills" / "beach.png", first / "stills" / ".DS_Store"]
        for path in mine:
            path.write_text("mine")
        self.assertEqual(export(make("card.mp4", shot))["folder"], str(first))
        self.assertEqual(sorted(p.name for p in (first / "stills").iterdir()), [".DS_Store", "beach.png"])
        self.assertEqual({path.read_text() for path in mine}, {"mine"})

        # A Final Cut Pro user saved over framx's file. That app gives each event an ID.
        xml = first / "card.fcpxml"
        xml.write_text(xml.read_text().replace('<event name="framx">', '<event name="framx" uid="1">'))
        saved = xml.read_text()
        self.assertEqual(Path(export(self.root / "card.mp4")["folder"]).name, "card project 4")
        self.assertEqual(xml.read_text(), saved)

    def test_a_failed_export_can_be_repeated_in_the_same_folder(self):
        gone = self.talk.rename(self.root / "elsewhere.mp4")
        with self.assertRaises((OSError, ValueError, subprocess.CalledProcessError)):
            export(self.out)
        gone.rename(self.talk)
        self.assertEqual(Path(export(self.out)["folder"]).name, "clip project")

    def test_text_with_control_characters_leaves_the_project_readable(self):
        rec_path = render.record_path(self.out)
        rec = json.loads(rec_path.read_text())
        rec["timeline"]["overlays"][0]["text"] = "Opening\x0bnote\x07"  # \x0b is a line break in PowerPoint
        rec_path.write_text(json.dumps(rec))
        r = export(self.out)
        for project in (r["fcpxml"], r["resolve"]):
            self.assertEqual(ET.parse(project).getroot().find(".//marker").get("value"), "Opening note ")

    def test_an_older_render_without_track_levels_gets_them_again(self):
        rec_path = render.record_path(self.out)
        rec = json.loads(rec_path.read_text())
        kept = rec["sound"]["tracks"][0]["level"]
        for t in rec["sound"]["tracks"]:
            t.pop("level")
        rec_path.write_text(json.dumps(rec))
        seq = ET.parse(export(self.out)["fcpxml"]).getroot()
        volume = seq.find(".//asset-clip[@lane='-1']/adjust-volume")
        self.assertEqual(volume.get("amount"), f"{kept:.2f}dB")

    def test_a_frame_held_from_hdr_footage_exports_in_sdr(self):
        # red in HLG, as an iPhone films it; the export's still must show it as the render does, not washed out
        src = self.media_dir / "hlg.mov"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0xC03020:s=160x120:r=15:d=1",
                        "-vf", "zscale=tin=bt709:min=bt709:pin=bt709:rin=tv:npl=203:t=arib-std-b67:p=bt2020:m=bt2020nc:r=tv,"
                        "format=yuv420p10le", "-c:v", "libx265", "-x265-params",
                        "log-level=error:colorprim=bt2020:transfer=arib-std-b67:colormatrix=bt2020nc", str(src)], check=True)
        out = self.root / "held.mp4"
        render.render_timeline({"size": "160x120", "fps": 15, "captions": False,
                                "video": [{"source": str(src), "at": 1.0, "duration": 1.0}]}, out)
        still = next((self.root / "held project" / "stills").glob("*.png")) if export(out)["stills"] else None

        def rgb(path):
            return subprocess.run([media.ffmpeg(), "-v", "error", "-i", str(path), "-frames:v", "1",
                                   "-vf", "scale=1:1,format=rgb24", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
        self.assertIsNotNone(still)
        for a, b in zip(rgb(still), rgb(out)):
            self.assertLess(abs(a - b), 12)
