"""Read exported files independently and reconstruct a picture timeline and stereo mix."""
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch
import wave

import numpy as np
from PIL import Image

from framx import export, headless, jianying, render, review, sound
from tests.helpers import IsolatedTestCase, make_music, make_video


def read_wave(path):
    with wave.open(str(path)) as f:
        assert (f.getnchannels(), f.getsampwidth(), f.getframerate()) == (2, 3, 48000)
        raw = np.frombuffer(f.readframes(f.getnframes()), dtype=np.uint8).astype(np.int32).reshape(-1, 3)
    pcm = raw[:, 0] | raw[:, 1] << 8 | raw[:, 2] << 16
    return ((pcm ^ 0x800000) - 0x800000).reshape(-1, 2) / 8388607


class DraftExport(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.movie = make_video(self.media_dir / "访谈.mp4", size="320x180", duration=4)
        self.output = self.root / "Episode 04.mp4"

    def read(self, folder):
        data = json.loads((folder/"draft_content.json").read_text())
        info = json.loads((folder/"draft_meta_info.json").read_text())
        self.assertEqual(info["draft_id"], data["id"])
        self.assertEqual(info["tm_duration"], data["duration"])
        self.assertEqual(info["draft_fold_path"], str(folder.resolve()))
        self.assertEqual(info["draft_name"], self.output.stem)
        self.assertGreater(data["fps"], 0)
        assets = {r["id"]: r for r in info["draft_materials"][0]["value"]}
        rows = [(group,m) for group,items in data["materials"].items() for m in items]
        by_id = {m["id"]:(kind,m) for kind,m in rows}
        self.assertEqual(len(by_id),len(rows))
        ids = {data["id"], *by_id}
        tracks = {}
        for t in data["tracks"]:
            self.assertNotIn(t["id"], ids)
            ids.add(t["id"])
            self.assertIn(t["type"], ("video","text","audio"))
            prev = 0
            for s in t["segments"]:
                self.assertNotIn(s["id"],ids)
                ids.add(s["id"])
                kind, item = by_id[s["material_id"]]
                self.assertEqual(kind,t["type"]+"s")
                time = s["target_timerange"]
                self.assertIs(type(time["start"]), int)
                self.assertIs(type(time["duration"]), int)
                self.assertGreater(time["duration"], 0)
                self.assertGreaterEqual(time["start"], prev)
                prev = time["start"] + time["duration"]
                self.assertLessEqual(prev, data["duration"])
                for ref in s["extra_material_refs"]:
                    self.assertEqual(by_id[ref][0],"speeds")
                    self.assertEqual(by_id[ref][1]["speed"],s["speed"])
                if kind == "texts":
                    text = json.loads(item["content"])
                    self.assertTrue(text["text"])
                    self.assertEqual(text["styles"][0]["range"], [0,len(text["text"].encode("utf-16-le"))//2])
                else:
                    self.assertTrue(Path(item["path"]).is_file())
                    self.assertEqual(assets[item["local_material_id"]]["file_Path"], item["path"])
                    src = s["source_timerange"]
                    self.assertGreaterEqual(src["start"],0)
                    self.assertGreater(src["duration"],0)
                    self.assertLessEqual(src["start"]+src["duration"],item["duration"])
                    if kind == "videos":
                        self.assertEqual(s["volume"],0)
                tracks.setdefault(t["name"],[]).append((s,item))
        return data, tracks

    def remix(self, tracks, length):
        result = np.zeros((length,2))
        for clips in tracks.values():
            for s, item in clips:
                if item["type"] != "extract_music":
                    continue
                pcm = read_wave(item["path"]) * s["volume"]
                at = round(s["target_timerange"]["start"] * 48000 / 1e6)
                self.assertEqual(round(s["target_timerange"]["duration"] * 48000 / 1e6), len(pcm))
                result[at:at+len(pcm)] += pcm
        return result

    def test_rebuild_every_frame_text_and_sample_from_draft(self):
        music = make_music(self.media_dir/"beat.wav",duration=6)
        logo = self.media_dir/"brand.png"
        Image.new("RGBA",(88,60),"#44BEFF").save(logo)
        tl = {"size":"320x180","fps":"30000/1001","captions":False, "loudness":-13, "fade_in":.12,"fade_out":.23,
              "video":[{"source":str(self.movie),"in":.2,"out":1.2},
                       {"source":str(self.movie),"in":1.5,"out":3.5,"speed":2,"transition":{"type":"fade","duration":.2}},
                       {"source":str(self.movie),"at":.5,"duration":.8},
                       {"title":["End"],"duration":.8}],
              "overlays":[{"text":"第 1 节", "start":.1,"end":.8,"position":"top"},
                          {"image":str(logo),"box":[.15,.4,.25,.22],"start":.2,"end":1}],
              "subtitles":[{"text":"Hello 世界","start":.12,"end":.82},
                           {"text":"Second cue","start":1.05,"end":1.85}],
              "audio":[{"source":str(music),"start":.11,"under":12,"duck":True,"fade_out":.32},
                       {"source":str(self.movie),"role":"voice","start":.3,"end":2.4, "gain":3}]}
        render.render_timeline(tl, self.output)
        n = review.record(self.output)["timeline"]
        r = export.export(self.output,format="jianying")
        folder = Path(r["folder"])
        data, tracks = self.read(folder)
        self.assertAlmostEqual(data["fps"],30000/1001)
        self.assertEqual((data["canvas_config"]["width"],data["canvas_config"]["height"]),(320,180))
        self.assertEqual(data["duration"],round(n["frames"] * 1_001_000_000/30000))
        self.assertEqual(set(tracks),{"Picture","Overlay 2","Subtitles","Titles","Source","Music","Voice"})
        pic = tracks["Picture"]
        self.assertEqual(len(pic),4)
        self.assertEqual([m["type"] for _,m in pic],["video","video","photo","photo"])
        self.assertEqual(pic[0][0]["source_timerange"]["start"],200000)
        self.assertEqual(pic[1][0]["speed"],2)
        self.assertEqual(pic[0][1]["path"],str(self.movie.resolve()))
        self.assertEqual(pic[1][0]["source_timerange"]["start"],1_700_200)  # 3 transition frames at 2x
        self.assertEqual([round(s["target_timerange"]["start"]*data["fps"]/1e6) for s,_ in pic],[0,27,54,78])
        self.assertEqual(sum(s["target_timerange"]["duration"] for s,_ in pic),data["duration"])
        self.assertEqual([json.loads(m["content"])["text"] for _,m in tracks["Subtitles"]],["Hello 世界","Second cue"])
        self.assertEqual(json.loads(tracks["Titles"][0][1]["content"])["text"],"第 1 节")
        self.assertEqual(tracks["Subtitles"][0][0]["target_timerange"],{"start":120000,"duration":700000})
        expected = sound.mix(n)[0]
        np.testing.assert_allclose(self.remix(tracks,len(expected)),expected,atol=9e-7)
        self.assertIn("midpoint"," ".join(r["notes"]))
        self.assertFalse(any(folder.glob("*.otio")))

    def test_cli_independent_drafts_clean_voice_and_source_guards(self):
        render.render_timeline({"size":"320x180","fps":24,"captions":False,"voice_clean":True,
                                "video":[{"source":str(self.movie),"in":.4,"out":2.4}],
                                "audio":[{"source":str(self.movie),"start":.15,"end":1.25,"role":"voice"}]},self.output)
        proc = subprocess.run([sys.executable,"-m","framx","export",str(self.output),"--format","jianying"],
                              capture_output=True,text=True)
        self.assertEqual(proc.returncode,0,proc.stderr)
        folder, = self.root.glob("* Jianying *")
        self.assertIn(str(folder),proc.stdout)
        data, tracks = self.read(folder)
        self.assertEqual(set(tracks),{"Picture","Clean voice"})
        expected = sound.mix(review.record(self.output)["timeline"])[0]
        np.testing.assert_allclose(self.remix(tracks,len(expected)),expected,atol=7e-7)
        (folder/"draft_content.json").write_text("private edit")
        second = export.export(self.output,format="jianying")
        self.assertNotEqual(data["id"],self.read(Path(second["folder"]))[0]["id"])
        self.assertEqual((folder/"draft_content.json").read_text(),"private edit")
        with patch.object(jianying.Draft,"_save",side_effect=OSError("disk")):
            with self.assertRaisesRegex(OSError,"disk"):
                export.export(self.output,format="jianying")
        self.movie.unlink()
        with self.assertRaisesRegex(ValueError,"changed"):
            export.export(self.output,format="jianying")
        self.assertEqual(len(list(self.root.glob("* Jianying *"))),2)

    def test_copied_sound_has_no_new_silence_or_ramps(self):
        cut = headless.edit_video(self.output,video=self.movie,look={"brightness":.08},check="media")
        self.assertTrue(cut["same_audio_packets"])
        r = export.export(self.output,format="jianying")
        data, tracks = self.read(Path(r["folder"]))
        count = round(data["duration"]*48000/1e6)
        expected = sound.decode(self.movie)[:count]
        np.testing.assert_allclose(self.remix(tracks,count),expected,atol=3e-7)

    def test_silent_illustrations_looped_overlay_and_parallel_text(self):
        image = self.media_dir/"poster.png"
        Image.new("RGB",(96,68),"#FBAA39").save(image)
        render.render_timeline({"size":"320x180","fps":24, "captions":False,
                                "video":[{"image":str(image),"duration":2.5},{"color":"#FFCC00","duration":2}],
                                "overlays":[{"source":str(self.movie),"loop":True,"box":[0,0,.3,.3]},
                                            {"text":"Top","position":"top","end":2},
                                            {"text":"Bottom","position":"bottom","start":.2}]},self.output)
        result = export.export(self.output,format="jianying")
        self.assertEqual((result["video"],result["text"],result["audio"]),(2,2,0))
        _, tracks = self.read(Path(result["folder"]))
        self.assertEqual(len(tracks["Overlay 1"]),2)
        self.assertEqual(len(tracks["Titles"]),2)
        self.assertEqual({m["type"] for _,m in tracks["Picture"]},{"photo"})
