"""Agents copy the calls in the skill as they stand, so each one has to work."""
import json
import re
import subprocess

from PIL import Image

from framx import delivery, headless, media, skill, versions
from tests.helpers import IsolatedTestCase, make_index, make_video, sample_words

# What agents searched framx's documents for in 24 recorded requests, after they had read the skill (2026-12-21).
ASKED = ("position", "gain", "caption", "font", "add_text", "duck", "under", "fit", "fade", "overlay", "pop", "loud", "normal", "background",
         "focus", "audio=", "mute", "speed", "logo", "image", "transition", "lossless", "copy", "track", "crop", "text", "shot", "caption_style",
         "waveform", "podcast", "tiktok", "word", "redact", "privacy", "face", "blur", "lower third", "flash", "white", "opacity", "loop", "crossfade")


def value(text):
    """A value as the skill writes it, with names without quotes, as Python reads it."""
    return json.loads(re.sub(r"([{,])([a-z_]+):", r'\1"\2":', text))


def arguments(snippet):
    """The arguments of a snippet such as speed=0.5,smooth=true, or None for other code."""
    out, depth, quoted, start, name = {}, 0, False, 0, None
    for i, c in enumerate(snippet + ","):
        quoted ^= c == '"'
        depth += 0 if quoted else (c in "[{") - (c in "]}")
        if c == "=" and not depth and not quoted and name is None:
            name, start = snippet[start:i], i + 1
        elif c == "," and not depth and not quoted:
            if name is None or not re.fullmatch("[a-z_]+", name):
                return None
            out[name], name, start = value(snippet[start:i]), None, i + 1
    return out


class TestSkillExamples(IsolatedTestCase):
    def test_every_call_in_the_table_works(self):
        video, sound, cover, lines = (self.media_dir / name for name in ("clip.mp4", "sound.wav", "cover.png", "en.srt"))
        make_video(video, duration=14, size="320x180")
        words = [{**w, **{k: w[k] + 12 for k in ("s", "e", "on", "off", "cut_after")}} for w in sample_words()]
        words[0]["w"], words[1]["w"] = "big", "shot"
        make_index(video, [*sample_words(), *words])
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "sine=duration=14", str(sound)], check=True)
        Image.new("RGB", (64, 36), "navy").save(cover)
        lines.write_text("1\n00:00:00,000 --> 00:00:01,000\nHello\n")
        saved = self.root / "saved.mp4"
        headless.edit_video(str(saved), timeline={"video": [{"source": str(video), "in": 0, "out": 2}, {"source": str(video), "in": 3, "out": 5}],
                                                  "overlays": [{"text": "Old May", "start": 0, "end": 1}]}, sidecars="none", check="media")
        said = [w["w"] for w in sample_words()]
        table = [row for row in skill.TASK_FILE.read_text().splitlines() if row.startswith("| ") and "---" not in row][1:]
        ran = []
        for row in table:
            for snippet in re.findall(r"`([^`]+)`", row.split("|", 2)[2]):
                for file, real in (("/en.srt", lines), ("/logo.png", cover), ("/cover.png", cover), ("/a.mov", video), ("/b.mov", video),
                                   ("/song.wav", sound), ("/new.wav", sound), ("/voice.wav", sound)):
                    snippet = snippet.replace(f'"{file}"', json.dumps(str(real)))
                snippet = snippet.replace('from:"start",through:"end"', f'from:"{said[0]}",through:"{said[1]}"')
                args = arguments(snippet)
                if not args or set(args) <= {"dry_run"}:
                    continue
                with self.subTest(snippet):
                    if "sync_text" in args:
                        phone = self.root / "Phone.mp4"
                        headless.edit_video(phone, video=saved, size="9:16", sidecars="none", check="media")
                        self.assertEqual(args["sync_text"]["versions"], {"9:16": "/Phone.mp4"})
                        args["sync_text"]["versions"]["9:16"] = str(phone)
                        plan = versions.deliver_versions(saved, self.root / "Corrected", ["16:9", "9:16"], dry_run=True, **args)
                        self.assertEqual(len(plan["versions"]), 2)
                        ran.append(snippet)
                        continue
                    if {"order", "replace_text"} & set(args) or "/overlays/0" in snippet:
                        args = {**args, **({"base": str(saved), "version": delivery.version(saved)} if "replace" in args else {"video": str(saved)})}
                    elif not {"timeline", "panels"} & set(args):
                        args["video"] = str(video)
                        if args.get("codec") == "copy" and "audio" not in args:
                            args["cuts"] = [[0, 4]]
                    copied = bool({"codec", "subtitle_tracks"} & set(args))  # a plan cannot tell whether these work
                    name = self.root / f"{len(ran)}.mp4"
                    headless.edit_video(str(name), sidecars="none", check="media", dry_run=not copied, **args)
                    self.assertEqual(name.is_file(), copied)
                ran.append(snippet)
        self.assertGreater(len(ran), 30, ran)

    def test_the_skill_answers_what_agents_looked_for(self):
        text = (skill.TASK_FILE.read_text() + skill.text()).lower()
        self.assertEqual([word for word in ASKED if word not in text], [])
        self.assertLess(len(skill.TASK_FILE.read_text()), 5000)  # agents read all of it at the start of every chat
