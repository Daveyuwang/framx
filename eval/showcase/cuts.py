"""Build the short edits from local takes. See README for source preparation."""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from framx import render
from sound import score

NAMES = {"paris": "Paris-a-l-envers", "mono": "Mono-M01", "demo": "Framx-Trim"}
FONTS = Path("/System/Library/Fonts")


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def credit(path, tool, **details):
    write(Path(str(path) + ".made.json"), dict(how="code", ai_generated=False, tool=tool, **details))


def font(size, index=0, family="HelveticaNeue"):
    return ImageFont.truetype(str(FONTS / (family + ".ttc")), size, index)


def clip(source, a, b, **kw):
    return {"source": str(source), "in": a, "out": b, "mute": True, "fit": "crop", **kw}


def plate(folder, name, image, start, end, fade):
    p = folder / (name + ".png")
    image.save(p)
    credit(p, "Pillow", source="eval/showcase/cuts.py")
    return dict(image=str(p), box=[0, 0, 1, 1], start=start, end=end, fade=fade)


def paris(root, source, revised):
    court = root / ".plans/paris-after-rain"
    street = court / "original/courtyard.mp4"
    opening = court / "revision/courtyard.mp4" if revised else street
    roof = root / "showcase/Overhead-Paris.mp4"
    image = Image.new("RGBA", (1536, 640), (4, 11, 18, 120))
    draw = ImageDraw.Draw(image)
    title = "PARIS À L’ENVERS"
    face = font(89, 0, "Supplemental/Didot")
    x = (1536 - sum(face.getlength(c) + 11 for c in title) + 11) / 2
    for c in title:
        draw.text((x, 350), c, fill="#fff2d9", font=face, anchor="ls")
        x += face.getlength(c) + 11
    draw.line((721, 398, 815, 398), fill="#dfbf8c", width=2)
    look = dict(saturation=0.80, brightness=-0.02, contrast=1.04)
    video = [
        clip(street, 0, 1.875, zoom=[1.74, 1.53], focus=[0.03, 0.97], look=look),
        clip(opening, 1.875, 4.25, focus=[0.5, 0.75], look=look),
        clip(roof, 0.25, 11.10, speed=1.4, look=dict(saturation=0.88, contrast=1.04)),
        clip(
            street, 9.5, 12, zoom=[1.49, 1.58], focus=[0.5, 1], look=dict(brightness=-0.16, saturation=0.65)
        ),
    ]
    # Keep rain and the final drop on the same clock as the courtyard.
    rain = court / "original/material/courtyard.wav"
    audio = [
        {"source": str(rain), "role": "effect", "start": 0, "out": 4.25, "fade_out": 0.8},
        {"source": str(rain), "role": "effect", "start": 11.5, "in": 9, "out": 12, "fade_in": 0.5},
    ]
    return dict(
        size="1536x640",
        video=video,
        audio=audio,
        fade_in=0.19,
        fade_out=0.38,
        overlays=[plate(source, "paris", image, 12, 14.5, 0.36)],
    ), 14.5


def mono(source, revised):
    dial = source / "dial.mp4"
    credit(dial, "Blender Cycles and FFmpeg", source="eval/showcase/mono.py", frames=[0, 288], fps=24)
    image = Image.new("RGBA", (1280, 720))
    draw = ImageDraw.Draw(image)
    draw.text((92, 368), "mono", fill="#141414", font=font(107, 1), anchor="ls", stroke_width=1)
    draw.text(
        (97, 427),
        "M 01     /     Pocket speaker" if revised else "M 01",
        fill="#191919",
        font=font(25, 10),
        anchor="ls",
    )
    draw.ellipse((98, 236, 120, 258), fill="#ef4917")
    video = [
        clip(dial, 0, 2.5),
        clip(dial, 2.5, 4.5),
        clip(dial, 4.75, 8, speed=3.25 / 3.5),
        clip(dial, 8, 12),
    ]
    return dict(
        size="1280x720",
        video=video,
        fade_out=0.2,
        overlays=[plate(source, "mono" if revised else "mono-early", image, 8.125, 12, 0.25)],
    ), 12


def demo(source, revised):
    movie = source / "demo.mp4"
    credit(movie, "Chrome screencast and FFmpeg", subject="framx local editor", frames=[0, 264], fps=24)
    start = 4.5 if revised else 4.125
    end = 200 / 24
    video = [
        clip(movie, 0, 1),
        clip(movie, 1, 3.25, zoom=[1.82, 1.82], focus=[0, 0.14]),
        clip(movie, 3.25, 4.125, focus=[1, 1], zoom=[1.47, 1.47]),
        clip(movie, start, end, speed=(end - start) / (end - 4.125), focus=[0.55, 0.5], zoom=[1.35, 1.35]),
        clip(movie, end, 236 / 24),
        clip(movie, 236 / 24, 11, focus=[1, 0], zoom=[1.54, 1.54]),
    ]
    label = "Preview the shorter cut" if revised else "Check the new timing"
    titles = [(0.16, 3.06, "Remove the second shot"), (3.3, 8.05, label), (8.36, 11, "Save the 9.8 s cut")]
    overlays = []
    for i, (start, end, text) in enumerate(titles, 1):
        image = Image.new("RGBA", (1440, 900))
        d = ImageDraw.Draw(image)
        w = font(36, 10).getlength(text)
        left = int(720 - (w + 134) / 2)
        d.rounded_rectangle(
            (left, 757, 1440 - left, 840), radius=22, fill="#191923", outline="#666674", width=2
        )
        d.text((left + 25, 798), f"0{i}", font=font(34, 1), anchor="lm", fill="#b5a0ff")
        d.text((left + 91, 798), text, font=font(36, 10), anchor="lm", fill="white")
        overlays.append(plate(source, f"demo-{i}-{int(revised and i == 2)}", image, start, end, 0.14))
    return dict(size="1440x900", video=video, fade_out=0.18, overlays=overlays), 11


def build(root, name, draft):
    work = root / ".plans/milestone-2"
    source = work / "material"
    if name == "paris":
        tl, duration = paris(root, source, not draft)
    elif name == "mono":
        tl, duration = mono(source, not draft)
    else:
        tl, duration = demo(source, not draft)
    music = source / (name + ".wav")
    score(music, name, duration)
    credit(music, "NumPy", source="eval/showcase/sound.py", rate=48000, seed=173)
    tl.update(fps=24, captions=False, purpose="framx short film showcase", loudness=-16)
    tl.setdefault("audio", []).append(dict(source=str(music), role="music", gain=0))
    output = (work / "first" if draft else root / "showcase/milestone-2") / (NAMES[name] + ".mp4")
    output.parent.mkdir(parents=True, exist_ok=True)
    write(output.with_suffix(".json"), tl)
    preview = render.render_timeline(tl, output, dry_run=True, use_defaults=False)
    if abs(preview["duration"] - duration) > 0.001 or preview["duration"] > 15:
        raise ValueError(preview["duration"])
    result = render.render_timeline(tl, output, use_defaults=False)
    print(result["output"], result["duration"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=NAMES)
    parser.add_argument("--first", action="store_true", help="save the comparison version separately")
    args = parser.parse_args()
    build(Path(__file__).resolve().parents[2], args.name, args.first)
