"""Check full exports and build anonymous visual comparisons from the decoded movies."""
import argparse
import shutil
import subprocess
from pathlib import Path

import cv2
import numpy as np

from framx import media

from .models import digest, read, save
from .study import ARMS, HERE, order

CONTROLS = {
    "cal1": "One orange disc travels smoothly from left to right along a marked horizontal track. Show the whole journey.",
    "cal2": "A white moon makes a complete clockwise orbit around a stationary gold circle. Keep both in sight throughout.",
    "sensitivity": "Keep the camera locked. Show one teal square gliding right at constant speed without a stop, jump or cut."
}


def _draw(case):
    horizontal = ("<path d='M60 270H900' stroke='#536682' stroke-width='4'/>" +
                  "".join(f"<path d='M{x} 330v22' stroke='#829bb6' stroke-width='5'/>" for x in range(60, 901, 70)))
    graphics = {
        "cal1": horizontal + """<circle cy='270' r='42' fill='#ff8820'>
             <animate attributeName='cx' from='60' to='900' dur='6s' fill='freeze'/></circle>""",
        "cal2": """<circle cx='480' cy='270' r='77' fill='#f2c359'/>
             <circle cx='480' cy='270' r='199' fill='none' stroke='#526480' stroke-width='4'/>
             <circle cx='480' cy='71' r='33' fill='white'><animateTransform attributeName='transform'
             type='rotate' from='0 480 270' to='360 480 270' dur='6s' fill='freeze'/></circle>""",
        "sensitivity": horizontal + """<rect y='228' width='84' height='84' fill='#18dac3'>
             <animate attributeName='x' from='18' to='858' dur='6s' fill='freeze'/></rect>"""
    }
    return ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 960 540'>"
            "<rect width='960' height='540' fill='#0b192d'/>" + graphics[case] + "</svg>")


def _ff(*args):
    subprocess.run([media.ffmpeg(), "-v", "error", "-nostdin", "-y", *map(str, args)], check=True)


def controls(root):
    # Storage slot names are never shown to a judge.
    for name in CONTROLS:
        save(root / "art" / f"{name}-base.json", dict(status="answered", answer={"svg": _draw(name)}))
    subprocess.run(["node", HERE / "render.cjs", root, *(f"{c}-base" for c in CONTROLS)], check=True)
    out = root / "exports"
    for case in CONTROLS:
        a, b, c, d = [out / f"{case}-{arm}.mp4" for arm in ARMS]
        if case.startswith("cal"):
            shutil.copyfile(a, b)
            for target, extent in ((c, "x=100:y=30:w=760:h=480"), (d, "x=0:y=0:w=iw:h=ih")):
                _ff("-i", a, "-vf", f"drawbox={extent}:color=black:t=fill", "-an", "-c:v", "libx264", target)
        else:
            _ff("-i", a, "-c:v", "libx264", "-crf", "19", b)
            # Preserve both sides of the two-second freeze at their original timestamps.
            _ff("-i", a, "-vf", "loop=loop=48:size=1:start=47,select='not(between(n,96,143))',setpts=N/(24*TB)",
                "-c:v", "libx264", "-crf", "16", c)
            _ff("-i", a, "-i", out / "cal2-base.mp4", "-filter_complex",
                "[0:v][1:v]overlay=enable='between(t,2,3.99)'", "-c:v", "libx264", "-crf", "16", d)


def inspect(path, failure=""):
    """Measure differences at 24 fps. A jump may be an intentional cut."""
    info = media.probe(path)
    v = cv2.VideoCapture(str(path))
    prior = None
    deltas = []
    still = longest = frames = 0
    peak = 0
    try:
        while True:
            ok, frame = v.read()
            if not ok:
                break
            frames += 1
            small = cv2.resize(frame, (320, 180), interpolation=cv2.INTER_AREA)
            if prior is not None:
                change = cv2.absdiff(prior, small)
                delta = float(np.mean(change))
                # Keep sparse motion visible. Distinguish genuine changes from codec shimmer.
                moving = np.count_nonzero(np.max(change, axis=2) > 10)
                peak = max(peak, moving)
                still = still + 1 if moving < 6 and delta < .03 else 0
                longest = max(longest, still)
                deltas.append(delta)
            prior = small
    finally:
        v.release()
    if (info.get("width"), info.get("height"), info.get("fps"), info["audio"], frames) != (960, 540, 24, False, 144):
        failure = failure or "format"
    if abs(info["duration"] - 6) > .01:
        failure = failure or "duration"
    if peak == 0:
        failure = failure or "static"
    largest = max(deltas, default=0)
    threshold = max(5., 10 * float(np.median(deltas))) if deltas else 30.
    return dict(sha256=digest(path.read_bytes()), failure=failure, frames=frames, duration=info["duration"],
                size=[info["width"], info["height"]], fps=info["fps"], audio=info["audio"],
                still_frames=longest, jump=round(largest, 3),
                jump_frame=(deltas.index(largest) + 1) if deltas else 0,
                large_changes=[i + 1 for i, d in enumerate(deltas) if d > threshold])


def check(root):
    data = {}
    for case, arm in [*order(), *((case, arm) for case in CONTROLS for arm in ARMS)]:
        name = f"{case}-{arm}"
        path = root / "exports" / (name + ".mp4")
        encode = {} if case in CONTROLS else read(path.with_suffix(".json"))
        stats = inspect(path, encode.get("failure", ""))
        if encode:
            if stats["sha256"] != encode["mp4"]:
                raise ValueError(f"encoded file changed: {name}")
            stats.update(source_sha256=encode["input"], chrome=encode["chrome"], playwright=encode["playwright"])
        data[name] = stats
    save(root / "checks.json", data)
    print("Export checks", len(data), "including", len(CONTROLS) * 4, "control files")
    for k, row in data.items():
        if row["failure"]:
            print(k, row["failure"])


def sheet(path, label):
    w, h, caption = 288, 162, 24
    page = np.full((6 * (h + caption) + 40, 4 * w, 3), 24, dtype=np.uint8)
    cv2.putText(page, label, (12, 30), cv2.FONT_HERSHEY_SIMPLEX, 1, (255,)*3, 2, cv2.LINE_AA)
    v = cv2.VideoCapture(str(path))
    try:
        for k in range(24):
            for _ in range(6):
                if not v.grab():
                    raise ValueError(f"missing frame: {path.name}")
                if _ == 0:
                    ok, picture = v.retrieve()
                    if not ok:
                        raise ValueError(f"unreadable frame: {path.name}")
                    row, col = divmod(k, 4)
                    y, x = 40 + row * (h + caption), col * w
                    page[y:y + h, x:x + w] = cv2.resize(picture, (w, h), interpolation=cv2.INTER_AREA)
                    cv2.putText(page, f"{label}   {k/4:.2f}s", (x + 8, y + h + 17),
                                cv2.FONT_HERSHEY_SIMPLEX, .5, (225,)*3, 1, cv2.LINE_AA)
    finally:
        v.release()
    return cv2.imencode(".jpg", page, [cv2.IMWRITE_JPEG_QUALITY, 94])[1].tobytes()


def sheets(root, case, order):
    boards = []
    for label, arm in zip("ABCD", order, strict=True):
        path = root / "exports" / f"{case}-{arm}.mp4"
        board = sheet(path, label)
        boards.append(board)
    return boards


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("stage", choices=("controls", "check"))
    args = parser.parse_args()
    (controls if args.stage == "controls" else check)(args.root)
