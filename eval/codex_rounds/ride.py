"""A Mandarin retake with independently timed speech. Generate locally on a Mac."""
from math import cos, pi
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import wave

import numpy as np
from PIL import Image, ImageDraw

LINES = [
    "这个月的夜骑，周六晚上七点开始。",
    "我们在公园东门集合。",
    "报名在周四晚上八点截止。",
    "等一下，这句说错了，我重新说一遍。",
    "报名在周五中午十二点截止。",
    "报名结果会发到你的邮箱。",
    "没收到邮件的话，请检查垃圾箱。",
    "记得带好头盔和车灯。",
    "好，这期就到这里，别忘了点赞关注。",
]
RATE, FPS = 48000, 24
WIDTH, HEIGHT = 960, 540


def speech(tmp, encoder, reference):
    chunks = []
    ref = []
    cursor = .25
    for i, line in enumerate(LINES):
        sound = tmp / f"take-{i}.aiff"
        subprocess.run(["say", "-v", "Tingting", "-r", "204", "-o", str(sound), line], check=True)
        data = subprocess.check_output([encoder, "-v", "error", "-i", str(sound), "-ac", "1",
                                        "-ar", str(RATE), "-f", "s16le", "-"])
        samples = np.frombuffer(data, dtype="<i2")
        voiced = np.where(np.abs(samples.astype(int)) > 130)[0]
        samples = samples[max(0, voiced[0] - RATE // 20):voiced[-1] + RATE // 16]
        stop = cursor + len(samples) / RATE
        ref.append({"start": round(cursor, 6), "end": round(stop, 6), "text": line})
        chunks.extend([bytes(int(.25 * RATE) * 2), samples.tobytes()])
        cursor = stop + .25
    audio = tmp / "narration.wav"
    with wave.open(str(audio), "wb") as stream:
        stream.setparams((1, 2, RATE, 0, "NONE", ""))
        stream.writeframes(b"".join(chunks) + bytes(int(.25 * RATE) * 2))
    reference.write_text(json.dumps(ref, indent=2, ensure_ascii=False) + "\n")
    return audio, round(cursor * FPS)


def landscape():
    rng = np.random.default_rng(71)
    sky = np.linspace([11, 24, 51], [69, 100, 148], HEIGHT).astype(np.uint8)
    base = Image.fromarray(np.repeat(sky[:, None, :], WIDTH, axis=1))
    d = ImageDraw.Draw(base)
    for _ in range(84):
        x, y = rng.integers([0, 0], [WIDTH, 245])
        d.ellipse((x, y, x+2, y+2), fill="#9cb1c8")
    d.ellipse((667, 48, 793, 174), "#fff0c1")
    d.ellipse((696, 30, 800, 140), "#192d51")
    for level, color in enumerate(("#273c64", "#182c4e", "#112341")):
        for x in range(-20, 1000, 40):
            top = int(rng.integers(180+level*42, 315+level*22))
            d.rectangle((x, top, x+50, 420), color)
            for y in range(top+10, 385, 19):
                for a in (7, 19, 31):
                    if rng.random() < .18:
                        d.rectangle((x+a, y, x+a+5, y+8), fill=rng.choice(["#f9bf77", "#7494a9"]))
    d.rectangle((0, 362, WIDTH, HEIGHT), fill="#091932")
    d.rectangle((0, 363, WIDTH, 365), fill="#91b1c3")
    return base


def picture(base, t):
    frame = base.copy()
    d = ImageDraw.Draw(frame)
    # An illuminated route and a moving location marker leave clear space for subtitles.
    for x in range(0, WIDTH+85, 85):
        left = x - int(92*t) % 85
        d.line((left, 393, left+35, 393), fill="#385474", width=3)
    x = 113 + 730 * (1 - cos(pi * t / 18)) / 2
    d.line((0, 363, x, 363), fill="#72ebd0", width=5)
    d.ellipse((x-9, 355, x+9, 373), "#a2ffde")
    d.line((x, 353, x, 275), fill="#72ebd0", width=3)
    d.rounded_rectangle((x-53, 221, x+53, 288), 17, "#72ebd0")
    for cx in (x-22, x+22):
        d.ellipse((cx-13, 251, cx+13, 277), outline="#091932", width=3)
    d.line([(x-22, 264), (x-11, 244), (x+12, 244), (x, 264), (x-22, 264),
            (x-11, 244), (x-16, 236), (x-10, 236)], fill="#091932", width=3)
    d.line([(x+22,264),(x+10,237),(x+18,234)], fill="#091932", width=3)
    d.line([(x-11,244),(x,264)], fill="#091932", width=3)
    return frame


def generate(movie, reference, encoder="ffmpeg"):
    if movie.exists() or reference.exists():
        raise FileExistsError("Use new paths for the source and the private reference.")
    with tempfile.TemporaryDirectory() as tmp:
        audio, frames = speech(Path(tmp), encoder, reference)
        cmd = [encoder, "-v", "error", "-n", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS), "-i", "-", "-i", str(audio),
               "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", str(movie)]
        base = landscape()
        with subprocess.Popen(cmd, stdin=subprocess.PIPE) as p:
            for i in range(frames):
                p.stdin.write(picture(base, i / FPS).tobytes())
            p.stdin.close()
            if p.wait():
                raise RuntimeError("Encoding the source failed.")


if __name__ == "__main__":
    generate(Path(sys.argv[1]), Path(sys.argv[2]))
