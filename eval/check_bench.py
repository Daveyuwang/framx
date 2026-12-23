"""How well check_video tells a finished video from a broken one.

All material is made on this Mac, so the truth is known: talks read by system voices from fixed scripts (three
English voices, one Mandarin, one English talk with a French sentence in it) over a plain picture with a square
moving across its upper half, a synthetic song at 120 BPM in 4/4, and test-pattern footage. Each case renders a clip from them and then leaves it as it is or puts in one known
defect, either through framx (an agent's mistake in the edit) or after framx (another tool changed the file, so
framx's render record no longer matches it). The check should say READY on clean clips and NOT READY, naming the
defect, on the others. Clean clips' captions are also compared with the script, so a flag on a clean clip can be
told apart from a real transcription error.

The picture checks have cases of their own: frames a change after the render dropped and an overlay's transparent
ground drawn opaque by one (problems), clean changes of the same kind (controls), and one planted case for each thing
the check only measures, whose reported span must contain the planted one. Clips agents delivered in earlier runs can
be added with --held-out: they are checked as clean clips, and no threshold was set on them.

Usage (framx's environment): check_bench.py OUT_DIR [--only CASE ...] [--held-out FOLDER ...]
A held-out folder holds runs/*/clip.mp4, each run with its framx cache (.framx-cache or .vidx-cache) beside it.
It uses OUT_DIR/data and OUT_DIR/cache, never the user's profile, and writes OUT_DIR/results.json and RESULTS.md.
"""
import argparse
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import wave
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("out", type=Path)
ap.add_argument("--only", nargs="*", help="run only cases whose name contains one of these")
ap.add_argument("--held-out", nargs="*", type=Path, default=[], help="folders of earlier agent runs to check as clean clips")
A = ap.parse_args()
OUT = A.out.resolve()
os.environ["FRAMX_DATA"], os.environ["FRAMX_CACHE"] = str(OUT / "data"), str(OUT / "cache")
for k in ("FRAMX_CLOUD_BASE_URL", "FRAMX_CLOUD_API_KEY", "FRAMX_CLOUD_MODEL"):
    os.environ.pop(k, None)  # every check runs on this Mac

import numpy as np  # noqa: E402

from framx import capcheck, captioning, edit, index, lessons, render, review, storage, voice
from framx.media import ffmpeg, probe  # noqa: E402

SCRIPTS = {
    "teams": ["Good morning, everyone.", "Today I want to talk about small teams.",
              "For six years I ran product groups that were far too big.",
              "Every engineer spent eleven hours a week in meetings.", "So we tried one simple rule.",
              "No meeting without a decision written at the top.", "The first week, we cancelled most of them.",
              "Nobody missed those meetings.", "Then we wrote down who decides each question.",
              "Three months later we shipped every week instead of every month.", "Small teams are a decision.",
              "Thank you for listening."],
    "garden": ["Let me tell you about my grandmother's garden.", "She planted tomatoes along the southern fence.",
               "Every morning she checked the soil with her thumb.", "If it felt dry, she watered before breakfast.",
               "The neighbours thought she was wasting her time.", "Then the summer drought arrived in July.",
               "Her tomatoes were the only ones that survived.", "She never used a single chemical spray.",
               "Patience was her only fertilizer.", "I still think about that garden every spring."],
    "ocean": ["The deep ocean is darker than any night on land.", "Sunlight disappears about two hundred metres down.",
              "Below that, animals make their own light.", "Some fish use it to find a partner.",
              "Others use it to confuse a hungry predator.", "Scientists have mapped less of the sea floor than the moon.",
              "Every expedition finds species nobody has named.", "Last year a team counted forty new kinds of worm.",
              "We know the ocean far less than we think.", "That is why we keep going back."],
    "zh": ["大家好，今天我想聊一聊小团队为什么做得更快。", "过去六年，我带过好几个产品团队。", "人越多，会议就越多。",
           "每个工程师每周要花很多时间开会。", "后来我们做了一个实验。", "我们把一个大团队拆成三个小组。",
           "第一周，我们取消了大部分会议。", "没有人觉得少了什么。", "三个月以后，我们每周都能发布一次。", "谢谢大家。"],
}
MIXED = [("en", "This is the story of a small cafe in Lyon."), ("en", "Every morning the owner greeted us the same way."),
         ("fr", "Bonjour mes amis, le café est prêt et il fait beau aujourd'hui."),
         ("en", "It meant that the coffee was ready and the weather was fine."), ("en", "We went back every single day.")]
SR = 48000


# --- material ---

def read_wav(path) -> np.ndarray:
    with wave.open(str(path)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
        return x.reshape(-1, w.getnchannels()).mean(axis=1), w.getframerate()


def write_wav(path, x: np.ndarray, rate=SR):
    y = (np.clip(x, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate), w.writeframes(y.tobytes())


def to_video(wav: Path, mp4: Path, color="0x22313f", moving=True):
    """The talk over a plain picture; with `moving`, a square crosses its upper half, clear of the captions, so the
    picture is not one still card (which check_video reports)."""
    square = ["-f", "lavfi", "-i", "color=c=0xe6e6e6:s=80x80:r=30", "-filter_complex",
              "[0:v][2:v]overlay=x='mod(t*120,1200)':y=200[v]", "-map", "[v]", "-map", "1:a"] if moving else []
    subprocess.run([ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={color}:s=1280x720:r=30", "-i", str(wav),
                    *square, "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(mp4)], check=True)


def make_talks(src: Path) -> dict:
    """Each talk: its video and its sentences with their times, from the narration itself."""
    talks, en, zh = {}, voice.voices("en"), voice.voices("zh")
    pick = {"teams": en[0], "garden": en[1 % len(en)], "ocean": en[2 % len(en)], "zh": zh[0]}
    for name, lines in SCRIPTS.items():
        mp4 = src / f"{name}.mp4"
        meta = src / f"{name}.json"
        if not mp4.exists():
            r = voice.narrate(" ".join(lines), src / f"{name}.wav", pick[name])
            meta.write_text(json.dumps(r["lines"]))
            to_video(src / f"{name}.wav", mp4)
        talks[name] = {"video": mp4, "lines": json.loads(meta.read_text())}
    mp4, meta = src / "mixed.mp4", src / "mixed.json"
    if not mp4.exists():  # English with one French sentence, each read by a voice of its language
        fr, parts, lines, at = voice.voices("fr")[0], [], [], 0.0
        for k, (lang, text) in enumerate(MIXED):
            r = voice.narrate(text, src / f"mixed-{k}.wav", en[0] if lang == "en" else fr)
            x, rate = read_wav(src / f"mixed-{k}.wav")
            parts += [x, np.zeros(int(0.6 * rate))]
            lines.append({"s": round(at, 3), "e": round(at + len(x) / rate, 3), "text": text, "lang": lang})
            at += len(x) / rate + 0.6
        write_wav(src / "mixed.wav", np.concatenate(parts), rate)
        meta.write_text(json.dumps(lines))
        to_video(src / "mixed.wav", mp4)
    talks["mixed"] = {"video": mp4, "lines": json.loads(meta.read_text())}
    mp4 = src / "card.mp4"  # the first talk over the plain picture alone: a voice over one still card
    if not mp4.exists():
        to_video(src / "teams.wav", mp4, moving=False)
    talks["card"] = {"video": mp4, "lines": talks["teams"]["lines"]}
    return talks


def make_song(path: Path, bars=24, bpm=120):
    """Kick on every beat, snare on 2 and 4, hats on the off-beats, a bass note and a chord that change each bar."""
    beat = 60 / bpm
    n = int(bars * 4 * beat * SR)
    t = np.arange(n) / SR
    x = np.zeros(n)
    roots = [55.0, 43.65, 49.0, 41.2]  # A, F, G, E
    rng = np.random.default_rng(7)
    for b in range(bars * 4):
        i = int(b * beat * SR)
        k = np.arange(min(int(0.25 * SR), n - i)) / SR
        x[i:i + len(k)] += 0.9 * np.sin(2 * np.pi * (50 + 60 * np.exp(-k * 30)) * k) * np.exp(-k * 9)
        if b % 2 == 1:
            x[i:i + len(k)] += 0.35 * rng.standard_normal(len(k)) * np.exp(-k * 25)
        j = int((b + 0.5) * beat * SR)
        h = np.arange(min(int(0.05 * SR), n - j)) / SR
        x[j:j + len(h)] += 0.12 * rng.standard_normal(len(h)) * np.exp(-h * 80)
    for bar in range(bars):
        i, j = int(bar * 4 * beat * SR), int((bar + 1) * 4 * beat * SR)
        f = roots[bar % 4]
        seg = t[i:j] - t[i]
        x[i:j] += 0.3 * np.sin(2 * np.pi * f * seg) * np.exp(-seg * 1.5)
        x[i:j] += 0.06 * sum(np.sin(2 * np.pi * f * 4 * r * seg) for r in (1, 1.26, 1.5))
    write_wav(path, 0.5 * x / np.abs(x).max())


def make_footage(path: Path, seconds=30):
    subprocess.run([ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=1280x720:r=30:d={seconds}",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)], check=True)


# --- edits ---

def cuts_for(idx: edit.Index) -> list:
    """Two passages of two sentences each, planned into the pauses as framx plans them."""
    S = idx.sentences
    for k in range(len(S) // 2, len(S) - 1):  # the second passage starts after the first ends, once planned
        cuts = edit.plan(idx, [[S[1]["s"], S[2]["e"]], [S[k]["s"], S[k + 1]["e"]]])["cuts"]
        if cuts[1][0] >= cuts[0][1]:
            return cuts
    raise ValueError(f"{idx.source}: no two passages that do not overlap")


def reset_render(out: Path):
    """Start each case from scratch, including only subtitles the previous render still owns."""
    out.parent.mkdir(parents=True, exist_ok=True)
    if not out.exists():
        return
    record = render.record_path(out)
    if record.exists() and render.previous_srt(out, review.record(out), writing=False):
        out.with_suffix(".srt").unlink()
    record.unlink(missing_ok=True)
    out.unlink()


def clip_render(idx, cuts, out: Path, **kw) -> Path:
    reset_render(out)
    render.render(idx, cuts, out, captions=kw.pop("captions", True), size="1280x720", limit=False, **kw)
    return out


def timeline_render(tl: dict, out: Path) -> Path:
    reset_render(out)
    render.render_timeline(tl, out, True)
    return out


def remux(src: Path, out: Path, *filters: str) -> Path:
    """The file as another tool would leave it: re-encoded or remuxed, so framx's record no longer matches."""
    args = [ffmpeg(), "-v", "error", "-y", "-i", str(src)]
    args += (["-af", ",".join(filters), "-c:v", "copy"] if filters else ["-c", "copy"])
    subprocess.run(args + [str(out)], check=True)
    return out


def dead_air(src: Path, out: Path, at: float, seconds=3.0) -> Path:
    """A stretch of black and silence put into the middle, as a bad concatenation leaves it."""
    subprocess.run([ffmpeg(), "-v", "error", "-y", "-i", str(src), "-f", "lavfi", "-i", f"color=c=black:s=1280x720:r=30:d={seconds}",
                    "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={seconds}", "-filter_complex",
                    f"[0:v]trim=0:{at},setpts=PTS-STARTPTS[v0];[0:a]atrim=0:{at},asetpts=PTS-STARTPTS[a0];"
                    f"[0:v]trim={at},setpts=PTS-STARTPTS[v1];[0:a]atrim={at},asetpts=PTS-STARTPTS[a1];"
                    "[v0][a0][1:v][2:a][v1][a1]concat=n=3:v=1:a=1[v][a]", "-map", "[v]", "-map", "[a]",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(out)], check=True)
    return out


def srt_cues(path: Path) -> list:
    blocks = re.split(r"\n\s*\n", path.read_text().strip())
    out = []
    for b in blocks:
        rows = b.splitlines()
        m = re.match(r"(\d+):(\d+):(\d+),(\d+) --> (\d+):(\d+):(\d+),(\d+)", rows[1])
        t = [int(v) for v in m.groups()]
        out.append((t[0] * 3600 + t[1] * 60 + t[2] + t[3] / 1000, t[4] * 3600 + t[5] * 60 + t[6] + t[7] / 1000, " ".join(rows[2:])))
    return out


def truth_errors(srt: Path, lines: list, cuts: list) -> int:
    """Caption words that differ from the script over the cut spans: real caption errors in a 'clean' clip."""
    said = [ln["text"] for ln in lines if any(min(e, ln["e"]) - max(s, ln["s"]) > 0.5 * (ln["e"] - ln["s"]) for s, e in cuts)]
    a, b = capcheck.tokens(" ".join(c[2] for c in srt_cues(srt))), capcheck.tokens(" ".join(said))
    return sum(max(i2 - i1, j2 - j1) for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if op != "equal")


# --- cases ---

def cases(talks: dict, song: Path, footage: Path) -> list:
    """(name, defect kind or None, how the defect came in, build function returning (video, source, truth))."""
    out = []
    for name in ("teams", "garden", "ocean", "zh"):
        v = talks[name]["video"]

        def build(name=name, v=v, variant="clean"):
            idx = edit.Index(v)
            cuts = cuts_for(idx)
            d = OUT / "clips" / name
            clean = clip_render(idx, cuts, d / "clean.mp4")
            if variant == "clean":
                return clean, None, truth_errors(d / "clean.srt", talks[name]["lines"], cuts)
            if variant == "external-clean":
                return remux(clean, d / "external-clean.mp4"), None, truth_errors(d / "clean.srt", talks[name]["lines"], cuts)
            if variant in ("clipped", "external-clipped"):
                w = idx.words[edit.edges(idx.words, *cuts[0])[1]]
                bad = [[cuts[0][0], round(w["s"] + 0.45 * (w["e"] - w["s"]), 3)], cuts[1]]  # ends inside its last word
                f = clip_render(idx, bad, d / "clipped.mp4")
                return (f if variant == "clipped" else remux(f, d / "external-clipped.mp4")), None, None
            if variant in ("wrong-caption", "external-wrong-caption"):
                k0, k1 = edit.edges(idx.words, *cuts[1])
                k = max(range(k0, k1 + 1), key=lambda j: len(idx.words[j]["w"]) if name != "zh" else (idx.words[j]["w"] not in "，。的了是我们"))
                (idx.dir / "fixes.json").unlink(missing_ok=True)
                idx.fix(k, "灰" if name == "zh" else "Lighthouse")
                try:
                    f = clip_render(edit.Index(v), cuts, d / "wrong-caption.mp4")
                finally:
                    (idx.dir / "fixes.json").unlink(missing_ok=True)
                return (f if variant == "wrong-caption" else remux(f, d / "external-wrong-caption.mp4")), None, None
            if variant == "late-captions":  # another tool burns the captions in, 1.2 s late
                bare = clip_render(idx, cuts, d / "bare.mp4", captions=False)
                ts = lambda t: f"{int(t // 3600):02d}:{int(t // 60 % 60):02d}:{int(t % 60):02d},{int(round(t % 1 * 1000)):03d}"
                late = d / "late.srt"
                late.write_text("".join(f"{k}\n{ts(a + 1.2)} --> {ts(b + 1.2)}\n{t}\n\n" for k, (a, b, t) in enumerate(srt_cues(d / "clean.srt"), 1)))
                out = d / "late-captions.mp4"
                subprocess.run([ffmpeg(), "-v", "error", "-y", "-i", str(bare), "-vf", f"subtitles={late}:force_style='Fontsize=22'",
                                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "copy", str(out)], check=True)
                return out, None, None
            if variant == "loud":
                return remux(clean, d / "loud.mp4", "volume=18dB"), None, None
            if variant == "dead-air":
                return dead_air(clean, d / "dead-air.mp4", round(probe(clean)["duration"] / 2, 2)), None, None
            raise ValueError(variant)
        out += [(f"{name}/clean", None, "framx", lambda b=build: b()),
                (f"{name}/external-clean", None, "after framx", lambda b=build: b(variant="external-clean")),
                (f"{name}/clipped", "clipped_word", "framx", lambda b=build: b(variant="clipped")),
                (f"{name}/external-clipped", "clipped_word", "after framx", lambda b=build: b(variant="external-clipped")),
                (f"{name}/wrong-caption", "caption_words", "framx", lambda b=build: b(variant="wrong-caption")),
                (f"{name}/external-wrong-caption", "caption_words", "after framx", lambda b=build: b(variant="external-wrong-caption")),
                (f"{name}/late-captions", "caption_timing", "after framx", lambda b=build: b(variant="late-captions")),
                (f"{name}/loud", "clipped_sound", "after framx", lambda b=build: b(variant="loud")),
                (f"{name}/dead-air", "dead_air", "after framx", lambda b=build: b(variant="dead-air"))]

    def mixed(subtitled: bool):
        v, lines = talks["mixed"]["video"], talks["mixed"]["lines"]
        idx = edit.Index(v)
        cuts = edit.plan(idx, [[lines[1]["s"], lines[3]["e"]]])["cuts"]
        fr = lines[2]
        start = fr["s"] - cuts[0][0]
        tl = {"video": [{"source": str(v), "in": s, "out": e} for s, e in cuts], "size": "1280x720", "captions": True}
        if subtitled:
            tl["subtitles"] = [{"start": start, "end": start + fr["e"] - fr["s"],
                                "text": "Good morning my friends, the coffee is ready and the weather is fine today."}]
        f = timeline_render(tl, OUT / "clips" / "mixed" / ("subtitled.mp4" if subtitled else "unsubtitled.mp4"))
        return f, None, None
    out += [("mixed/subtitled", None, "framx", lambda: mixed(True)),
            ("mixed/no-subtitle", "missing_subtitle", "framx", lambda: mixed(False))]

    def montage(offbar: bool):
        clips = [{"source": str(footage), "in": 2.0 * k, "out": 2.0 * k + 4.0} for k in range(4)]
        music = {"source": str(song), "in": 0.37 if offbar else 0.0, "start": 0, "end": 16.0}
        if not offbar:
            music["fade_out"] = 1.0
        tl = {"video": clips, "size": "1280x720", "audio": [music]}
        return timeline_render(tl, OUT / "clips" / "music" / ("offbar.mp4" if offbar else "onbar.mp4")), None, None
    out += [("music/on-bar", None, "framx", lambda: montage(False)),
            ("music/off-bar", "music_off_bar", "framx", lambda: montage(True))]

    def card(variant: str):
        """Six sentences of a talk over one still card: as it is, after another tool, and with a waveform of the voice."""
        v, lines = talks["card"]["video"], talks["card"]["lines"]
        idx = edit.Index(v)
        cuts = edit.plan(idx, [[lines[0]["s"], lines[5]["e"]]])["cuts"]
        tl = {"video": [{"source": str(v), "in": s, "out": e} for s, e in cuts], "size": "1280x720", "captions": True}
        if variant == "waveform":
            tl["overlays"] = [{"waveform": "voices", "box": [0.1, 0.3, 0.8, 0.2]}]
        f = timeline_render(tl, OUT / "clips" / "card" / ("waveform.mp4" if variant == "waveform" else "card.mp4"))
        return (remux(f, OUT / "clips" / "card" / "external-card.mp4") if variant == "external" else f), None, None
    out += [("still/card", "still_picture", "framx", lambda: card("card")),
            ("still/external-card", "still_picture", "after framx", lambda: card("external")),
            ("still/waveform", None, "framx", lambda: card("waveform"))]
    return out


# --- the picture ---

def make_pictures(src: Path) -> dict:
    """A badge on a transparent ground and the same badge flattened onto black, a logo saved on a white ground, test
    footage with a second of black in it, a graphic that flashes, and a clip marked AI-generated with a misspelt sign."""
    from PIL import Image, ImageDraw
    p = {k: src / f for k, f in (("badge", "badge.png"), ("flat", "badge-flat.png"), ("logo", "logo-white.png"),
                                 ("gap", "gap.mp4"), ("strobe", "strobe.mp4"), ("ai", "generated.mp4"))}
    if not p["badge"].exists():
        im = Image.new("RGBA", (480, 480), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.ellipse((60, 60, 420, 420), fill=(240, 60, 50, 255), outline=(255, 255, 255, 255), width=18)
        d.rectangle((180, 200, 300, 280), fill=(255, 255, 255, 255))
        im.save(p["badge"])
    if not p["flat"].exists():  # opaque everywhere, black where the badge's ground was transparent
        im = Image.open(p["badge"])
        flat = Image.new("RGBA", im.size, (0, 0, 0, 255))
        flat.paste(im, mask=im.split()[3])
        flat.save(p["flat"])
    if not p["logo"].exists():
        im = Image.new("RGB", (480, 240), (255, 255, 255))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((40, 50, 440, 190), 30, fill=(30, 80, 200))
        d.ellipse((70, 80, 150, 160), fill=(250, 200, 40))
        im.save(p["logo"])

    def lavfi(graph, out):
        subprocess.run([ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", graph, "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        str(out)], check=True)
    if not p["gap"].exists():  # black from 2 s to 3 s, as a bad export leaves it
        lavfi("testsrc2=s=1280x720:r=30:d=6,drawbox=c=black:t=fill:enable='gte(t,2)*lt(t,3)'", p["gap"])
    if not p["strobe"].exists():  # three frames on, three off
        lavfi("color=c=white:s=240x240:r=30:d=8,geq=lum='if(lt(mod(N,6),3),235,16)':cb=128:cr=128", p["strobe"])
    if not p["ai"].exists():
        font = f"{captioning.FONTS}/Arial Bold.ttf"
        lavfi(f"testsrc2=s=1280x720:r=30:d=5,drawtext=fontfile='{font}':text='OPEN 24 HUORS':fontsize=96:fontcolor=white:"
              "box=1:boxcolor=0x202020@0.85:boxborderw=24:x=(w-tw)/2:y=h*0.3", p["ai"])
        (src / "generated.mp4.made.json").write_text(json.dumps({"how": "generate", "ai_generated": True, "model": "a video model"}))
    return p


def in_place(video: Path, *args: str, change: str) -> Path:
    """A framx render changed in place with ffmpeg `args`, as an agent's own pass over it does, and the change adopted."""
    tmp = video.with_name(f".{video.stem}.change{video.suffix}")
    subprocess.run([ffmpeg(), "-v", "error", "-y", "-i", str(video), *args, str(tmp)], check=True)
    tmp.replace(video)
    review.adopt(video, change)
    return video


def picture_cases(footage: Path, pic: dict) -> list:
    """(name, defect kind or None, via, build, measured): `measured` is (what the line starts with, start, end) of
    the one thing planted for a measurement, whose reported span must contain it."""
    d = OUT / "clips" / "picture"
    clip = lambda a, b, **kw: {"source": str(footage), "in": a, "out": b, **kw}
    edit_of = lambda *video, **kw: {"video": list(video), "size": "1280x720", "fps": 30, "captions": False, **kw}
    badge = lambda image, box=(0.55, 0.12, 0.4, 0.6): {"image": str(image), "box": box, "start": 1.0, "end": 5.0}
    moving = {"from": [0.05, 0.1, 0.3, 0.45], "to": [0.62, 0.42, 0.3, 0.45], "ease": "ease_in_out"}
    encode = ("-c:v", "libx264", "-preset", "fast", "-crf", "18", "-c:a", "copy")
    smaller = ("-c:v", "libx264", "-preset", "fast", "-crf", "30", "-c:a", "copy")
    grade = ("-vf", "eq=contrast=1.15:saturation=0.6:gamma=1.1,colorbalance=rs=0.08:bs=-0.08", *encode)
    made = lambda name, tl: timeline_render(tl, d / f"{name}.mp4")
    changed = lambda name, tl, *args, change: in_place(made(name, tl), *args, change=change)

    def flattened(name, box):
        f = made(name, edit_of(clip(0, 6), overlays=[badge(pic["badge"], box)]))
        shutil.copyfile(made(name + "-side", edit_of(clip(0, 6), overlays=[badge(pic["flat"], box)])), f)
        review.adopt(f, "composited the badge again")
        return f

    case = lambda name, want, via, make, measured=None: (name, want, via, lambda: (make(), None, None), measured)
    six = edit_of(clip(0, 6))
    with_badge = lambda box=(0.55, 0.12, 0.4, 0.6): edit_of(clip(0, 6), overlays=[badge(pic["badge"], box)])
    return [
        case("picture/cut-short", "frames_missing", "after framx",
             lambda: changed("cut-short", six, "-t", "5.8667", *encode, change="trimmed the end")),
        case("picture/dropped-frames", "frames_missing", "after framx",
             lambda: changed("dropped", six, "-vf", "select='not(between(n,90,93))'", "-fps_mode", "passthrough", *encode,
                             change="took out a glitch")),
        case("picture/flattened", "transparency_lost", "after framx", lambda: flattened("flattened", (0.55, 0.12, 0.4, 0.6))),
        case("picture/flattened-moving", "transparency_lost", "after framx", lambda: flattened("flattened-moving", moving)),
        case("picture/reencoded", None, "after framx", lambda: changed("reencoded", six, *smaller, change="made it smaller")),
        case("picture/alpha-reencoded", None, "after framx",
             lambda: changed("alpha-reencoded", with_badge(), *smaller, change="made it smaller")),
        case("picture/alpha-graded", None, "after framx", lambda: changed("alpha-graded", with_badge(), *grade, change="a warm grade")),
        case("picture/alpha-moving-graded", None, "after framx",
             lambda: changed("alpha-moving-graded", with_badge(moving), *grade, change="a warm grade")),
        case("measure/single-colour", None, "framx",
             lambda: made("single-colour", edit_of({"source": str(pic["gap"]), "in": 0, "out": 6})), ("single colour", 2.0, 3.0)),
        case("measure/exposure-jump", None, "framx",
             lambda: made("exposure-jump", edit_of(clip(0, 3), clip(3, 6, filters="eq=brightness=0.3"))), ("exposure jumps", 3.0, 3.0)),
        case("measure/flicker", None, "framx",
             lambda: made("flicker", edit_of(clip(0, 6, filters="eq=brightness=0.06:enable='between(t,2,4)*mod(n,2)'"))),
             ("flicker", 2.0, 4.0)),
        case("measure/faint-text", None, "framx",
             lambda: made("faint-text", edit_of(clip(0, 6, filters="eq=brightness=0.45:contrast=0.5"),
                                                overlays=[{"text": "Summer sale", "start": 1, "end": 5, "size": 0.09, "opacity": 0.5}])),
             ("text contrast", 1.0, 5.0)),
        case("measure/dark-text", None, "framx",
             lambda: made("dark-text", edit_of(clip(0, 6, filters="eq=brightness=-0.4:contrast=0.5"),
                                               overlays=[{"text": "Night shift", "color": "#303030", "start": 1, "end": 5, "size": 0.09}])),
             ("text contrast", 1.0, 5.0)),
        case("measure/ai-text", None, "framx",
             lambda: made("ai-text", edit_of({"source": str(pic["ai"]), "in": 0, "out": 4}, clip(4, 6))), ("text in AI-generated", 0.0, 4.0)),
        case("measure/flat-ground", None, "framx",
             lambda: made("flat-ground", edit_of(clip(0, 6), overlays=[{"image": str(pic["logo"]), "box": [0.66, 0.05, 0.3, 0.25],
                                                                        "start": 1, "end": 5}])), ("opaque overlay with a flat", 1.0, 5.0)),
        case("control/freeze-frame", None, "framx",
             lambda: made("freeze-frame", edit_of(clip(0, 2), {"source": str(footage), "at": 2.0, "duration": 2.0}, clip(2, 4)))),
        case("control/black-title", None, "framx",
             lambda: made("black-title", edit_of(clip(0, 2), {"title": ["Part two"], "background": "#000000", "duration": 2.0}, clip(2, 4)))),
        case("control/lighting-cut", None, "framx",
             lambda: made("lighting-cut", edit_of(clip(0, 3), clip(3, 6, filters="eq=brightness=-0.35")))),
        case("control/flashing-graphic", None, "framx",
             lambda: made("flashing-graphic", edit_of(clip(0, 6), overlays=[{"source": str(pic["strobe"]), "box": [0.7, 0.05, 0.25, 0.3],
                                                                              "start": 0, "end": 6}]))),
        case("control/opaque-overlay", None, "framx",
             lambda: made("opaque-overlay", edit_of(clip(0, 6), overlays=[{"source": str(footage), "in": 12, "box": [0, 0, 1, 1],
                                                                            "start": 2, "end": 4}]))),
        case("control/light-text", None, "framx",  # white on a light picture, kept readable by framx's black outline
             lambda: made("light-text", edit_of(clip(0, 6, filters="eq=brightness=0.45:contrast=0.5"),
                                                overlays=[{"text": "Summer sale", "start": 1, "end": 5, "size": 0.09}]))),
        case("control/watermark", None, "framx",  # faint on purpose, as a handle in a corner often is
             lambda: made("watermark", edit_of(clip(0, 6), overlays=[{"text": "@northfield", "position": [0.88, 0.93], "size": 0.04,
                                                                      "opacity": 0.4, "start": 0, "end": 6}]))),
        case("control/text-edge", None, "framx",
             lambda: made("text-edge", edit_of(clip(0, 6), overlays=[{"text": "Follow for more", "position": [0.5, 0.03],
                                                                       "start": 1, "end": 5}]))),
    ]


def held_out(folders: list[Path]) -> list:
    """Clips agents delivered in earlier runs, copied here with framx's records of them (and the indexes, music and
    framing those use), so the check reads them as it would have there."""
    out = []
    for k, folder in enumerate(folders, 1):
        for clip in sorted(folder.resolve().glob("runs/*/clip.mp4")):
            name = f"{k}-{clip.parent.name.replace('vidx', 'framx')}"

            def build(clip=clip, name=name):
                dest = OUT / "held-out" / f"{name}.mp4"
                dest.parent.mkdir(parents=True, exist_ok=True)
                if not dest.exists():
                    shutil.copy2(clip, dest)  # the same modification time, which the record names
                for cache in (clip.parent / ".framx-cache", clip.parent / ".vidx-cache"):
                    rec = cache / "renders" / (hashlib.sha1(str(clip).encode()).hexdigest()[:12] + ".json")
                    if rec.exists() and json.loads(rec.read_text()).get("mtime") == dest.stat().st_mtime_ns:
                        render.record_path(dest).parent.mkdir(parents=True, exist_ok=True)
                        render.record_path(dest).write_text(json.dumps({**json.loads(rec.read_text()), "output": str(dest)}))
                        for kind in ("index", "music", "follow"):
                            for item in (cache / kind).glob("*") if (cache / kind).is_dir() else []:
                                target = storage.cache_dir() / kind / item.name
                                if not target.exists():
                                    target.parent.mkdir(parents=True, exist_ok=True)
                                    (shutil.copytree if item.is_dir() else shutil.copy2)(item, target)
                return dest, None, None
            out.append((f"held-out/{name}", None, "held out", build, None))
    return out


PICTURE = ("frames:", "transparency:", "single colour", "exposure jumps", "flicker", "text contrast", "text in AI-generated",
           "opaque overlay")
TOLERANCE = 0.15  # s a reported span may fall short of the planted one at each end


def measured_right(lines: list[str], measured) -> bool:
    """Whether a measurement line starting as planted reports a span containing the planted one (and, for contrast,
    reports it too low)."""
    what, a, b = measured
    for line in lines:
        if not line.startswith(what):
            continue
        for part in line.split("; "):
            for s, e in re.findall(r"(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?) s", part):
                if float(s) <= a + TOLERANCE and float(e) >= b - TOLERANCE and (what != "text contrast" or "too low" in part):
                    return True
    return False


def kinds_of(problems: list[str]) -> set[str]:
    return {lessons.kind(p) for p in problems}


def main():
    src = OUT / "src"
    src.mkdir(parents=True, exist_ok=True)
    talks = make_talks(src)
    song, footage = src / "song.wav", src / "footage.mp4"
    if not song.exists():
        make_song(song)
    if not footage.exists():
        make_footage(footage)
    for t in talks.values():
        index.build(t["video"], use_cloud=False)
    index.build(footage, speech=False)
    pictures = make_pictures(src)
    took = []  # seconds the picture checks took in each check
    checks = capcheck.picture_checks

    def timed(*args, **kw):
        t0 = time.time()
        try:
            return checks(*args, **kw)
        finally:
            took.append(time.time() - t0)
    capcheck.picture_checks = timed
    rows = []
    every = [(*c, None) for c in cases(talks, song, footage)] + picture_cases(footage, pictures) + held_out(A.held_out)
    kept = {r["case"]: r for r in json.loads((OUT / "results.json").read_text())} \
        if A.only and (OUT / "results.json").exists() else {}  # a partial run keeps the rows of the cases it does not run

    def save() -> list:
        done = {r["case"]: r for r in rows}
        merged = [r for c in every if (r := done.get(c[0]) or kept.get(c[0]))]
        (OUT / "results.json").write_text(json.dumps(merged, indent=1, ensure_ascii=False))
        return merged
    for name, want, via, build, measured in every:
        if A.only and not any(o in name for o in A.only):
            continue
        video, source, truth = build()
        t0, took[:] = time.time(), []
        text = capcheck.check_text(video, source)
        head, _, tail = text.partition("\n\nmeasurements:")
        problems = [re.sub(r"^\d+\. ", "", ln) for ln in head.splitlines()[1:] if re.match(r"^\d+\. ", ln)]
        lines = [ln for ln in tail.splitlines() if ln.startswith(PICTURE)]
        got = kinds_of(problems)
        ready = head.startswith("READY")
        if via == "held out":  # clean by assumption: the picture's two problems must not come up
            ok = not got & {"frames_missing", "transparency_lost"}
        else:
            ok = (ready if want is None else (not ready and want in got)) and (measured is None or measured_right(lines, measured))
        row = {"case": name, "defect": want or (f"measured: {measured[0]}" if measured else None), "via": via,
               "verdict": "READY" if ready else "NOT READY", "kinds": sorted(got), "right": ok, "caption_errors_vs_script": truth,
               "check_s": round(time.time() - t0, 1), "picture_s": round(sum(took), 2), "problems": problems, "picture": lines,
               "video": str(video.relative_to(OUT / "clips") if video.is_relative_to(OUT / "clips") else video.relative_to(OUT))}
        rows.append(row)
        print(f"{'ok ' if ok else 'MISS'} {name:28} {row['verdict']:9} {','.join(row['kinds']) or '-':28} "
              f"{'' if truth is None else f'script errors {truth}'} picture {row['picture_s']:.2f} s", flush=True)
        for ln in lines:
            print(f"     {ln[:200]}", flush=True)
        save()
    summary(save())


def summary(rows: list):
    lines = ["| defect | via | cases | caught |", "|---|---|---|---|"]
    groups = {}
    for r in rows:
        groups.setdefault((r["defect"] or "none (clean)", r["via"]), []).append(r)
    for (d, via), rs in sorted(groups.items()):
        lines.append(f"| {d} | {via} | {len(rs)} | {sum(r['right'] for r in rs)} |")
    clean = [r for r in rows if r["defect"] is None and r["via"] != "held out"]
    alarms = [r for r in clean if not r["right"]]
    lines += ["", f"False alarms: {len(alarms)} of {len(clean)} clean clips."]
    lines += [f"- {r['case']}: {'; '.join(r['problems'])[:300]} (caption errors against the script: {r['caption_errors_vs_script']})"
              for r in alarms]
    if held := [r for r in rows if r["via"] == "held out"]:
        lines += [f"Held-out clips with frames missing or a transparent region drawn opaque: {sum(not r['right'] for r in held)} "
                  f"of {len(held)}; NOT READY for other problems: "
                  + (", ".join(f"{r['case']} ({', '.join(r['kinds'])})" for r in held if r["right"] and r["verdict"] != "READY")
                     or "none") + "."]
    lines += [f"Mean check time: {np.mean([r['check_s'] for r in rows]):.1f} s, of which the picture checks "
              f"{np.mean([r['picture_s'] for r in rows]):.2f} s (at most {max(r['picture_s'] for r in rows):.2f} s)."]
    contrast = [(r["case"], r["defect"] == "measured: text contrast", float(c)) for r in rows for ln in r["picture"]
                if ln.startswith("text contrast") for c in re.findall(r" (\d+(?:\.\d+)?):1 at", ln)]
    planted, clean = [c for _, p, c in contrast if p], [(c, case) for case, p, c in contrast if not p]
    if planted and clean:
        low = min(clean)
        lines += [f"Text contrast: planted {', '.join(f'{c:g}' for c in sorted(planted))}; every other text overlay "
                  f"{low[0]:g} at the lowest ({low[1]}; {len(clean)} overlays): "
                  + ("one threshold separates them." if max(planted) < low[0] else "they overlap, so contrast stays a measurement.")]
    (OUT / "RESULTS.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
