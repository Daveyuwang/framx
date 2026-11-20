"""Render a cut list from the source video into a new file, with captions from the index burned in."""
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path

from . import edit
from .edit import CACHE
from .media import ffmpeg, probe, rate

FONTS = "/System/Library/Fonts/Supplemental"  # Arial is here on every macOS install


def record_path(output) -> Path:
    """Where render notes what it made, so check_video knows the source and the joins."""
    return CACHE / "renders" / (hashlib.sha1(str(Path(output).expanduser().resolve()).encode()).hexdigest()[:12] + ".json")


def style(w: int, h: int) -> str:
    """Caption style in ASS units of a 288-line frame: bottom centre, white with a black outline;
    on vertical video smaller and higher, clear of the controls phone apps draw at the bottom."""
    size, margin = (12, 52) if h > w else (16, 18)
    return (f"FontName=Arial,Bold=1,FontSize={size},PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
            f"BorderStyle=1,Outline=1.5,Shadow=0,Alignment=2,MarginL=16,MarginR=16,MarginV={margin}")


def render(idx: edit.Index, cuts: list, output, captions=True, size: str | None = None, fit="crop") -> dict:
    out = Path(output).expanduser().resolve()
    if out.suffix.lower() not in (".mp4", ".mov", ".m4v"):
        raise ValueError(f"{output}: the output must be an .mp4, .mov or .m4v file")
    if out == Path(idx.source):
        raise ValueError("the output would overwrite the source video")
    if not cuts:
        raise ValueError("the cut list is empty")
    meta = idx.meta
    if not meta.get("width"):
        raise ValueError(f"{idx.source} has no picture to render")
    w, h = meta["width"], meta["height"]
    if size:
        m = re.fullmatch(r"\s*(\d{2,5})\s*[xX]\s*(\d{2,5})\s*", size)
        if not m:
            raise ValueError(f'size {size!r}: give width x height, such as "1080x1920"')
        w, h = int(m[1]) // 2 * 2, int(m[2]) // 2 * 2  # the encoder needs even sizes
    fps = meta.get("fps") or 30.0
    # Every cut a whole number of frames long, so sound and picture stay together across the joins.
    frames = [max(1, round((edit.secs(e) - edit.secs(s)) * fps)) for s, e in cuts]
    cuts = [[round(edit.secs(s), 3), round(edit.secs(s) + n / fps, 3)] for (s, _), n in zip(cuts, frames)]
    cues = edit.captions(idx, cuts, max_chars=26 if h > w else 42) if captions else []

    args, chains = [ffmpeg(), "-v", "error", "-y"], []
    for i, ((s, e), n) in enumerate(zip(cuts, frames)):
        args += ["-ss", f"{s:.3f}", "-t", f"{e - s + 0.5:.3f}", "-i", idx.source]
        chains.append(f"[{i}:v:0]fps={rate(fps)},trim=end_frame={n},setpts=PTS-STARTPTS[v{i}]")
        if meta["audio"]:
            d = n / fps
            chains.append(f"[{i}:a:0]atrim=duration={d:.6f},asetpts=PTS-STARTPTS,"
                          f"afade=t=in:d=0.01,afade=t=out:st={max(0.0, d - 0.01):.6f}:d=0.01[a{i}]")
    pairs = "".join(f"[v{i}]" + (f"[a{i}]" if meta["audio"] else "") for i in range(len(cuts)))
    chains.append(f"{pairs}concat=n={len(cuts)}:v=1:a={int(meta['audio'])}[cv]" + ("[ca]" if meta["audio"] else ""))
    post = []
    if (w, h) != (meta["width"], meta["height"]):
        if fit == "crop":
            post += [f"scale={w}:{h}:force_original_aspect_ratio=increase", f"crop={w}:{h}"]
        else:
            post += [f"scale={w}:{h}:force_original_aspect_ratio=decrease", f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2"]
        post.append("setsar=1")
    with tempfile.TemporaryDirectory() as tmp:
        if cues:
            (Path(tmp) / "cues.srt").write_text(edit.srt(cues))
            post.append(f"subtitles=filename={tmp}/cues.srt:fontsdir={FONTS}:force_style='{style(w, h)}'")
        chains.append(f"[cv]{','.join(post) or 'null'}[outv]")
        args += ["-filter_complex", ";".join(chains), "-map", "[outv]"] + (["-map", "[ca]"] if meta["audio"] else [])
        args += ["-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p",
                 "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-movflags", "+faststart", str(out)]
        out.parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"ffmpeg failed: {r.stderr[-800:]}")
    srt = None
    if cues:
        srt = out.with_suffix(".srt")
        srt.write_text(edit.srt(cues))
    info = probe(out)
    rec = record_path(out)
    rec.parent.mkdir(parents=True, exist_ok=True)
    rec.write_text(json.dumps({"output": str(out), "mtime": out.stat().st_mtime_ns, "source": idx.source,
                               "cuts": cuts, "cues": cues}))
    return {"output": str(out), "duration": info["duration"], "width": info["width"], "height": info["height"],
            "cuts": cuts, "captions": len(cues), "srt": str(srt) if srt else None, "clipped": edit.clipped(idx, cuts)}


def report(r: dict) -> str:
    caps = f"{r['captions']} caption lines burned in (also in {r['srt']})" if r["captions"] else "no captions"
    lines = [f"wrote {r['output']}: {r['duration']:.2f} s, {r['width']}x{r['height']}, {len(r['cuts'])} cuts, {caps}",
             f"cuts as rendered (whole frames): {json.dumps(r['cuts'])}"]
    if r["clipped"]:
        lines.append("warning, edges that clip a word (plan_cuts moves them clear of the sound):")
        lines += [f"- {m}" for m in r["clipped"]]
    return "\n".join(lines)
