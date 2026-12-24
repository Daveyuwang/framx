"""Synthetic media and isolated environment helpers for framx tests.

Every fixture produces real files with bundled imageio-ffmpeg and numpy so tests exercise
actual probing, rendering, audio mixing, indexing reads, review saves, and HTTP endpoints.
"""
import asyncio
import atexit
import glob
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.request
import wave
from pathlib import Path

import numpy as np

from framx import edit, media, render, runs, sound

BUILT = tempfile.mkdtemp(prefix="framx-test-bin-")  # the Swift helpers, by the contents of their source, built once for a run
atexit.register(shutil.rmtree, BUILT, ignore_errors=True)
EMPTY_BOX = b"\0\0\0\x08free"  # ends an MP4 that another tool wrote, so its bytes are no longer framx's own export
# macOS installs PingFang SC with the system. GitHub's macOS runner image leaves it out, and there libass finds no face
# for the Chinese of most fonts and draws empty boxes instead.
PINGFANG = bool(glob.glob("/System/Library/AssetsV2/com_apple_MobileAsset_Font*/*/AssetData/PingFang.ttc"))
NO_PINGFANG = "PingFang SC is not installed on this Mac"


class IsolatedTestCase(unittest.TestCase):
    """Run each test with isolated FRAMX_DATA and FRAMX_CACHE directories, apart from the compiled Swift helpers."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="framx-test-")
        self.root = Path(self._tmp.name)
        self.data_dir = self.root / "data"
        self.cache_dir = self.root / "cache"
        self.media_dir = self.root / "media"
        for d in (self.data_dir, self.cache_dir, self.media_dir):
            d.mkdir(parents=True, exist_ok=True)
        (self.cache_dir / "bin").symlink_to(BUILT)
        self._old_env = {k: os.environ.get(k) for k in ("FRAMX_DATA", "FRAMX_CACHE")}
        os.environ["FRAMX_DATA"] = str(self.data_dir)
        os.environ["FRAMX_CACHE"] = str(self.cache_dir)
        runs.LIVE.clear()
        render._plan.cache_clear()

    def tearDown(self):
        runs.LIVE.clear()
        render._plan.cache_clear()
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        for thread in threading.enumerate():
            if thread.name.startswith("framx "):  # index.background still writes to the folder
                thread.join(60)
        self._tmp.cleanup()


class SessionTestCase(IsolatedTestCase):
    """A person in the app and an agent over MCP take turns on the same movies."""

    def setUp(self):
        from framx import app
        super().setUp()
        self.app = app.App()
        self.port = self.app.start(0)
        self.addCleanup(self.app.server.server_close)
        self.addCleanup(self.app.server.shutdown)

    def agent(self, tool, **arguments):
        from mcp import Client
        from framx import server

        async def call():
            async with Client(server.mcp) as client:
                return await client.call_tool(tool, arguments)
        reply = asyncio.run(call())
        self.assertFalse(reply.is_error, reply.content[0])
        return reply.structured_content, reply.content[0].text

    def edit(self, name, **arguments):
        return self.agent("edit_video", output=str(self.root / name), **arguments)

    def page(self, movie, path="", body=None):
        """What the open editor page asks the app about a movie."""
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/clips/{runs.uid(Path(movie))}{path}",
                                         json.dumps(body).encode() if body else None,
                                         {"X-Framx-Key": self.app.key, "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=60) as reply:
            return json.load(reply)

    def studio(self, movie, **changes):
        """Open a movie in the app, change part of what the page sends and save it."""
        now = self.page(movie)
        settings = {**{k: now["settings"][k] for k in ("fit", "focus", "captions", "length", "caption_style")}, "size": "source",
                    **changes.pop("settings", {})}
        overlays = [{**{k: o[k] for k in ("i", "start", "end")}, **{k: o[k] for k in ("text", "position") if o["kind"] == "text"}}
                    for o in now["overlays"]]
        return self.page(movie, "/save", {"version": now["version"], "note": "", "fixes": [], "settings": settings,
                                          "clips": [{"i": i} for i in range(len(now["clips"]))], "overlays": overlays, **changes})


def make_video(path: Path, duration: float = 3.0, size: str = "640x360", fps: int = 30,
               tone_hz: float = 440.0, silent: bool = False) -> Path:
    """Create a real H.264/AAC MP4 with moving colour/box graphics and clean audio bursts."""
    w, h = (int(x) for x in size.split("x"))
    wav = path.with_suffix(".tmp.wav")
    n = int(round(duration * sound.RATE))
    t = np.arange(n, dtype=np.float32) / sound.RATE
    if silent:
        audio = np.zeros((n, 2), np.float32)
    else:
        # Two spoken-like bursts with quiet pauses around them so loudness & ducking are realistic.
        env = np.where(((t >= 0.25) & (t <= 1.15)) | ((t >= 1.65) & (t <= 2.65)), 0.25, 0.0)
        sig = (np.sin(2 * np.pi * tone_hz * t) * env).astype(np.float32)
        audio = np.stack([sig, sig], axis=1)
    with wave.open(str(wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sound.RATE)
        wf.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
    args = [media.ffmpeg(), "-v", "error", "-y",
            "-f", "lavfi", "-i", f"color=c=0x1f2b40:s={w}x{h}:r={fps}:d={duration:.3f}",
            "-f", "lavfi", "-i", f"color=c=0xe6e6e6:s=80x80:r={fps}:d={duration:.3f}",
            "-i", str(wav),  # a square that moves across the picture: overlay takes t as the time, drawbox as thickness
            "-filter_complex", f"[0:v][1:v]overlay=x='mod(t*120,{max(10, w - 80)})':y={h // 3}[v]", "-map", "[v]", "-map", "2:a",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-ar", str(sound.RATE),
            "-shortest", str(path)]
    r = subprocess.run(args, capture_output=True, text=True)
    wav.unlink(missing_ok=True)
    if r.returncode:
        raise RuntimeError(f"failed to create test video: {r.stderr}")
    return path


def make_recording(path: Path, rate: str | int = 30) -> Path:
    """Twenty seconds in which no two moments look or sound alike."""
    subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s=320x180:r={rate}:d=20,boxblur=2", "-f", "lavfi", "-i",
                    "aevalsrc='0.3*sin(2*PI*(150+20*t)*t)*(0.6+0.4*sin(9*t))':s=44100:d=20", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", str(path)], check=True)
    return path


def make_music(path: Path, duration: float = 6.0, bpm: float = 120.0) -> Path:
    """Create a stereo 48 kHz WAV with crisp 120 BPM kick pulses (downbeat accented every 4 beats)."""
    sr = sound.RATE
    n = int(round(duration * sr))
    x = np.zeros(n, np.float32)
    beat_sec = 60.0 / bpm
    click_len = int(0.06 * sr)
    ct = np.arange(click_len, dtype=np.float32) / sr
    k = 0
    while k * beat_sec < duration - 0.1:
        start = int(round(k * beat_sec * sr))
        amp = 0.7 if k % 4 == 0 else 0.4
        freq = 75.0 if k % 4 == 0 else 110.0
        pulse = amp * np.sin(2 * np.pi * freq * ct) * np.exp(-ct * 45.0)
        end = min(n, start + click_len)
        x[start:end] += pulse[:end - start]
        k += 1
    stereo = np.stack([x, x], axis=1)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes((np.clip(stereo, -1, 1) * 32767).astype(np.int16).tobytes())
    return path


def make_index(video: Path, words: list[dict], shots: list[dict] | None = None,
               language: str = "en") -> edit.Index:
    """Write a valid v3 index for `video` using its real media probe metadata."""
    info = media.probe(video)
    out = edit.index_dir(video)
    out.mkdir(parents=True, exist_ok=True)
    shots = shots or [{"i": 0, "s": 0.0, "e": info["duration"]}]
    sentences = []
    cur = []
    for k, w in enumerate(words):
        cur.append(k)
        gap = words[k + 1]["s"] - w["e"] if k + 1 < len(words) else 0.0
        if w["w"].endswith((".", "?", "!", "。", "？", "！")) or gap > 1.2 or k + 1 == len(words):
            sentences.append({
                "i": len(sentences),
                "s": words[cur[0]]["s"],
                "e": words[cur[-1]]["e"],
                "w0": cur[0],
                "w1": cur[-1],
                "text": edit.join(words[j]["w"] for j in cur),
                "gap_after": round(gap, 2),
            })
            cur = []
    meta = {
        **info,
        "source": str(video.resolve()),
        "version": edit.VERSION,
        "framx": "test",
        "language": language,
        "language_detected": True,
        "other_languages": {},
        "speech": True,
        "sounds": [],
        "n_words": len(words),
        "n_sentences": len(sentences),
        "n_shots": len(shots),
        "tagged": 0,
        "names": [],
        "glossary": [],
        "name_fixes": [],
        "cloud": {"used": False},
    }
    for name, obj in (("meta", meta), ("words", words), ("sentences", sentences), ("shots", shots)):
        (out / f"{name}.json").write_text(json.dumps(obj))
    return edit.Index(video)


def sample_words() -> list[dict]:
    """Two clean sentences with realistic sound edges and quiet points inside a 3.0 s clip."""
    return [
        {"w": "Hello", "s": 0.30, "e": 0.55, "on": 0.28, "off": 0.60, "cut_after": 0.64, "cut_db": -60.0, "p": 0.95},
        {"w": "world.", "s": 0.68, "e": 1.05, "on": 0.66, "off": 1.12, "cut_after": 1.35, "cut_db": -65.0, "p": 0.96},
        {"w": "Build", "s": 1.70, "e": 1.95, "on": 1.68, "off": 2.00, "cut_after": 2.04, "cut_db": -60.0, "p": 0.92},
        {"w": "fast.", "s": 2.10, "e": 2.50, "on": 2.08, "off": 2.60, "cut_after": 2.85, "cut_db": -65.0, "p": 0.94},
    ]


def ass(w: int, h: int, events: list[str], font: str = "Arial") -> str:
    """An .ass script at w x h with a Caption, a Glow and a Translation style, and these event lines (line 14 on)."""
    style = "&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,2,20,20,40,1"
    return "\n".join(["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "", "[V4+ Styles]",
                      "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
                      "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
                      "Alignment, MarginL, MarginR, MarginV, Encoding",
                      f"Style: Caption,{font},32,{style}", f"Style: Glow,{font},32,{style}", f"Style: Translation,Georgia,22,{style}",
                      "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
                      *events, ""])


def rework(video: Path, *args: str) -> Path:
    """Re-encode a video in place with ffmpeg `args` (by default a grey grade, the sound copied), written to a temporary
    file first and moved over it, as an agent's own pass over a render does."""
    tmp = video.with_name(f".{video.stem}.rework{video.suffix}")
    subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-i", str(video),
                    *(args or ("-vf", "eq=saturation=0", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "copy")),
                    str(tmp)], check=True)
    tmp.replace(video)
    return video
