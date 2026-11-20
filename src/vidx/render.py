"""Render a cut list from the source video into a new file, with captions from the index burned in."""
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path

from . import edit, feedback
from .edit import CACHE
from .media import ffmpeg, probe, rate

FONTS = "/System/Library/Fonts/Supplemental"  # Arial is here on every macOS install


def record_path(output) -> Path:
    """Where render notes what it made, so check_video knows the source and the joins."""
    return CACHE / "renders" / (hashlib.sha1(str(Path(output).expanduser().resolve()).encode()).hexdigest()[:12] + ".json")


def rendered_here(out: Path) -> bool:
    """Whether vidx made this file and nothing changed it since, so a new render may replace it."""
    rec = record_path(out)
    return rec.exists() and json.loads(rec.read_text()).get("mtime") == out.stat().st_mtime_ns


def style(w: int, h: int) -> str:
    """Caption style in ASS units of a 288-line frame: bottom centre, white with a black outline;
    on vertical video smaller and higher, clear of the controls phone apps draw at the bottom."""
    size, margin = (12, 52) if h > w else (16, 18)
    return (f"FontName=Arial,Bold=1,FontSize={size},PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
            f"BorderStyle=1,Outline=1.5,Shadow=0,Alignment=2,MarginL=16,MarginR=16,MarginV={margin}")


def card_ass(lines: list[str], w: int, h: int, t0: float, t1: float) -> str:
    """An ASS script for the end card: the first line large and bold, the rest smaller, centred, fading in."""
    clean = lambda s: " ".join(s.replace("\\", "/").replace("{", "(").replace("}", ")").split())

    def ts(t):
        cs = round(t * 100)
        return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"
    unit, margin = min(w, h), round(w * 0.08)
    style = lambda name, size, colour, bold: (f"Style: {name},Arial,{size},{colour},&H00FFFFFF,&H00000000,&H00000000,"
                                              f"{bold},0,0,0,100,100,0,0,1,0,0,5,{margin},{margin},0,1")
    text = "{\\fad(250,0)}" + clean(lines[0]) + ("\\N{\\rLine}" + "\\N".join(map(clean, lines[1:])) if lines[1:] else "")
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 0", "",
        "[V4+ Styles]",
        ("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
         "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, "
         "MarginV, Encoding"),
        style("Title", round(unit * 0.09), "&H00FFFFFF", -1),
        style("Line", round(unit * 0.055), "&H00E6E6E6", 0), "",
        "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        f"Dialogue: 0,{ts(t0)},{ts(t1)},Title,,0,0,0,,{text}", ""])


def render(idx: edit.Index, cuts: list, output, captions: bool | None = None, size: str | None = None,
           fit: str | None = None, focus: list[float] | None = None, end_card: list[str] | None = None,
           card_seconds=2.0, length: float | None = None, purpose: str | None = None, limit: bool = True) -> dict:
    """With `length`, the video comes out that long: the end card lasts whatever the cuts leave, 1 to 3 s, and
    without a card the cuts must already add up to it. Captions, size and fit left as None come from the
    user's profile for this purpose, else captions on, the source size and crop; size "source" keeps the
    source size. Unless limit is False (the user's own edit), cuts over twice the length the user keeps for
    this purpose are refused when length is not given."""
    given = {"captions": captions, "size": size, "fit": fit}
    applied = {f: v for f, v in feedback.defaults(purpose).items() if f in given and given[f] is None}
    use = {**given, **applied}
    captions, fit = use["captions"] is not False, use["fit"] or "crop"
    size = None if use["size"] and use["size"].strip().lower() == "source" else use["size"]
    out = Path(output).expanduser().resolve()
    if out.suffix.lower() not in (".mp4", ".mov", ".m4v"):
        raise ValueError(f"{output}: the output must be an .mp4, .mov or .m4v file")
    if out == Path(idx.source):
        raise ValueError("the output would overwrite the source video")
    if out.exists() and not rendered_here(out):
        raise ValueError(f"{out} already exists and vidx did not render it: give another output path, "
                         "or remove the file first")
    if not cuts:
        raise ValueError("the cut list is empty")
    if focus is not None and (len(focus) != 2 or not all(0 <= f <= 1 for f in focus)):
        raise ValueError("focus: give [x, y], each from 0 to 1, where [0, 0] is the top left of the source picture")
    card = [line.strip() for line in end_card or [] if line.strip()]
    if len(card) > 4:
        raise ValueError("end_card: give at most 4 lines")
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
    content = sum(frames) / fps  # length before the end card
    if limit and length is None and (why := feedback.too_long(purpose, content)):
        raise ValueError(why)
    if length is not None:
        left = length - content
        if card and not 1.0 <= left <= 3.0:
            raise ValueError(f"the cuts run {content:.2f} s, which leaves {left:.2f} s of the {length:g} s for the end card, "
                             f"and a card needs 1 to 3 s: {'drop' if left < 1 else 'add'} about {abs(left - 2):.1f} s of "
                             f"speech (plan_cuts with target {length - 2:g}), or leave out length")
        if not card and abs(left) > 0.1:
            raise ValueError(f"the cuts run {content:.2f} s, not {length:g} s: fit them with plan_cuts (target {length:g}), "
                             "or add an end card to take up 1 to 3 s")
        card_seconds = left
    if card and not 0.5 <= card_seconds <= 10:
        raise ValueError("card_seconds: give 0.5 to 10 seconds")
    card_frames = round(card_seconds * fps) if card else 0  # whole frames, so the total comes out exact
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
        if fit == "crop":  # the crop window centred on the focus point, kept inside the picture
            fx, fy = focus or (0.5, 0.5)
            post += [f"scale={w}:{h}:force_original_aspect_ratio=increase",
                     f"crop={w}:{h}:'max(0,min(iw-ow,{fx}*iw-ow/2))':'max(0,min(ih-oh,{fy}*ih-oh/2))'"]
        else:
            post += [f"scale={w}:{h}:force_original_aspect_ratio=decrease", f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2"]
        post.append("setsar=1")
    card_end = content + card_frames / fps
    with tempfile.TemporaryDirectory() as tmp:
        if card:  # hold the last picture, captions not yet drawn on it
            post.append(f"tpad=stop_mode=clone:stop={card_frames}")
        if cues:
            (Path(tmp) / "cues.srt").write_text(edit.srt(cues))
            post.append(f"subtitles=filename={tmp}/cues.srt:fontsdir={FONTS}:force_style='{style(w, h)}'")
        if card:  # blurred and darkened under the card's text
            (Path(tmp) / "card.ass").write_text(card_ass(card, w, h, content, card_end))
            on = f"enable='gte(t,{content:.3f})'"
            post += [f"boxblur=lr={max(2, min(w, h) // 40)}:lp=2:{on}",
                     f"drawbox=x=0:y=0:w=iw:h=ih:color=black@0.55:t=fill:{on}",
                     f"subtitles=filename={tmp}/card.ass:fontsdir={FONTS}"]
        chains.append(f"[cv]{','.join(post) or 'null'}[outv]")
        sound = "[ca]"
        if card and meta["audio"]:
            chains.append(f"[ca]apad=pad_dur={card_frames / fps:.6f}[cpa]")
            sound = "[cpa]"
        args += ["-filter_complex", ";".join(chains), "-map", "[outv]"] + (["-map", sound] if meta["audio"] else [])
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
    span = [round(content, 3), round(card_end, 3)] if card else None
    settings = {"cuts": cuts, "captions": captions, "size": f"{w}x{h}", "fit": fit, "focus": focus, "end_card": card,
                "length": length, "purpose": purpose}  # what review starts from and compares against
    rec.write_text(json.dumps({"output": str(out), "mtime": out.stat().st_mtime_ns, "source": idx.source,
                               "cuts": cuts, "cues": cues, "card": span, "settings": settings}))
    return {"output": str(out), "duration": info["duration"], "width": info["width"], "height": info["height"],
            "cuts": cuts, "captions": len(cues), "srt": str(srt) if srt else None, "clipped": edit.clipped(idx, cuts),
            "card": card, "card_span": span, "applied": applied}


def report(r: dict) -> str:
    caps = f"{r['captions']} caption lines burned in (also in {r['srt']})" if r["captions"] else "no captions"
    lines = [f"wrote {r['output']}: {r['duration']:.2f} s, {r['width']}x{r['height']}, {len(r['cuts'])} cuts, {caps}",
             f"cuts as rendered (whole frames): {json.dumps(r['cuts'])}"]
    if r["applied"]:
        lines.append("from the user's profile: " + ", ".join(f"{feedback.LABEL[f]} {feedback.show(f, v)}"
                                                              for f, v in r["applied"].items()))
    if r["card"]:
        lines.append(f"end card from {r['card_span'][0]:.2f} to {r['card_span'][1]:.2f} s: " + " / ".join(r["card"]))
    if r["clipped"]:
        lines.append("warning, edges that clip a word (plan_cuts moves them clear of the sound):")
        lines += [f"- {m}" for m in r["clipped"]]
    return "\n".join(lines)
