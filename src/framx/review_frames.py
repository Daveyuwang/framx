"""Small, time-labelled contact sheets sampled from the actual exports, never the sources."""
import io
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import media, render, timeline


def title_fits(n, title, position, cancel):
    """Measure the whole glyph run with the renderer's own font fallback, outline and backing."""
    w, h = n["size"]
    sample = dict(title, position="center", start=0, end=1, fade=0)
    mask = dict(n, video=[], overlays=[sample], subtitles=[])
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "title.ass").write_text(render.script(mask, []))
        r = media.capture([media.ffmpeg(), "-v", "error", "-nostdin", "-f", "lavfi", "-i",
                           f"color=black@0:s={w}x{h},format=rgba", "-vf",
                           f"subtitles=filename=title.ass:fontsdir={render.FONTS}:alpha=1,alphaextract",
                           "-frames:v", "1", "-pix_fmt", "gray", "-f", "rawvideo", "-"],
                          cwd=folder, cancel=cancel)
    if r.returncode or len(r.stdout) != w * h:
        return False
    box = Image.frombytes("L", (w, h), r.stdout).getbbox()
    if not box:
        return False
    left, top, right, bottom = box
    dx, dy = round(w * position[0]) - w // 2, round(h * position[1]) - h // 2
    return (0 < left and 0 < top and right < w and bottom < h
            and 0 < left + dx and 0 < top + dy and right + dx < w and bottom + dy < h)


def pick(n, limit=12, *, changed=None, evidence=None):
    """Prefer an example of each shot and title to repeated frames of long shots."""
    total, rate = n["frames"], timeline.rate(n)
    chosen = set()

    def add(frame):
        if 0 <= frame < total and len(chosen) < limit:
            chosen.add(frame)

    def spread(points):
        candidates = {f for f in points if 0 <= f < total} - chosen
        while candidates and len(chosen) < limit:
            best = max(candidates, key=lambda f: (min(abs(k - f) for k in chosen), -f))
            add(best)
            candidates.remove(best)

    if changed:
        # Sample the actual differences, including the shortest edit, with context on both sides.
        start, end = changed[0][0], changed[-1][1]
        add((start + changed[0][1] - 1) // 2)
        add(evidence)
        add(end - 1)
        add(start - max(1, round(rate / 4)))
        add(end + round(rate / 4))
        spread((a + b - 1) // 2 for a, b in changed)
    else:
        start, end = 0, total
        add(0)
        add(total - 1)
    spans = [(c["start"], c["start"] + c["frames"]) for c in n["video"]]
    spans.extend(timeline.overlay_frames(o, rate) for o in n["overlays"])
    spans = [(max(a, start), min(b, end)) for a, b in spans if a < end and b > start]
    spread((a + b - 1) // 2 for a, b in spans)
    spread([v for a, b in spans for v in (a, b - 1)])
    spread(round(start + (end - start - 1) * i / (2 * limit)) for i in range(2 * limit + 1))
    spread(round((total - 1) * i / (2 * limit)) for i in range(2 * limit + 1))
    return sorted(chosen)


def _sample(path, frames, size, cancel):
    """Select on decoded frame number in one pass, even for fractional frame rates."""
    select = "+".join(f"eq(n,{f})" for f in frames)
    w, h = size
    args = [media.ffmpeg(), "-v", "error", "-xerror", "-nostdin", "-i", str(path), "-map", "0:V:0",
            "-vf", f"select='{select}',scale={w}:{h}:flags=area", "-frames:v", str(len(frames)),
            "-fps_mode", "passthrough", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
    result = media.capture(args, cancel=cancel)
    step = w * h * 3
    if result.returncode or len(result.stdout) != len(frames) * step:
        raise ValueError("Could not read every requested frame. Your edit is unchanged.")
    return [Image.frombytes("RGB", size, result.stdout[i:i + step]) for i in range(0, len(result.stdout), step)]


def sheet(n, paths, frames, cancel=None):
    """One JPEG. A and B have the same scale, frame numbers and compression settings."""
    w, h = n["size"]
    scale = min(320 / max(w, h), (65000 / (w * h)) ** .5)
    size = max(1, round(w * scale)), max(1, round(h * scale))
    w, h = size
    cols = (6 if w < h else 4) if len(paths) == 2 else (4 if w < h else 3)
    cols = min(cols, len(paths) * len(frames))
    rows = (len(paths) * len(frames) + cols - 1) // cols
    cell = max(135, w)
    board = Image.new("RGB", (cols * cell, rows * (h + 21)), "#191919")
    draw, font = ImageDraw.Draw(board), ImageFont.load_default(size=14)
    for j, path in enumerate(paths):
        side = ("AB"[j] + "  ") if len(paths) == 2 else ""
        for i, picture in enumerate(_sample(path, frames, size, cancel)):
            row, col = divmod(i * len(paths) + j, cols)
            x, y = col * cell, row * (h + 21)
            draw.text((x + 4, y + 2), f"{side}F{frames[i]}  {float(frames[i] / timeline.rate(n)):.2f}s",
                      font=font, fill="white")
            board.paste(picture, (x + (cell - w) // 2, y + 21))
    buffer = io.BytesIO()
    board.save(buffer, "JPEG", quality=89)
    return buffer.getvalue()
