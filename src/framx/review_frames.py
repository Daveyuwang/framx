"""Small, time-labelled contact sheets sampled from the actual exports, never the sources."""
import io
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import captioning, edit, media, revision, timeline


def title_bounds(n, title, cancel):
    return titles_bounds(n, [title], cancel)[0]


def titles_bounds(n, titles, cancel):
    """Measure whole glyph runs with the renderer's own font fallback, outline and backing. Each is given from the point
    where its title is drawn, or as None when it reaches an edge."""
    w, h = n["size"]
    samples = [dict(title, position="center" if captioning.text_anchor(title)[1] == 5 else title["position"], start=k, end=k + 1, fade=0)
               for k, title in enumerate(titles)]
    bounds = []
    for sample, box in zip(samples, _lettering(dict(n, video=[], overlays=samples, subtitles=[]), len(samples), cancel)):
        left, top, right, bottom = box or (0, 0, w, h)
        x, y = round(w * captioning.text_anchor(sample)[0]), round(h * captioning.text_y(sample, n, None))
        bounds.append((left - x, top - y, right - x, bottom - y) if 0 < left and 0 < top and right < w and bottom < h else None)
    return bounds


def captions_top(n, spoken, cancel):
    """Where the highest caption starts, as a share of the frame's height: the longest written lines, or two rows of speech."""
    lines = sorted((text for *_, text in n["subtitles"]), key=edit.width)[-6:]
    if spoken or not lines:
        lines = ["Hg\nHg", *lines]
    shown = [(k, k + 1, text) for k, text in enumerate(lines)]
    boxes = _lettering(dict(n, video=[], overlays=[], subtitles=shown, captions=False), len(shown), cancel)
    return min((box[1] / n["size"][1] for box in boxes if box), default=None)


def _lettering(n, seconds, cancel):
    """The rectangle around the text that a timeline draws at each full second, None where it draws none."""
    w, h = n["size"]
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "text.ass").write_text(captioning.script(n, []))
        r = media.capture([media.ffmpeg(), "-v", "error", "-nostdin", "-f", "lavfi", "-i",
                           f"color=black@0:s={w}x{h}:r=1,format=rgba", "-vf",
                           f"subtitles=filename=text.ass:fontsdir={captioning.FONTS}:alpha=1,alphaextract",
                           "-frames:v", str(seconds), "-pix_fmt", "gray", "-f", "rawvideo", "-"],
                          cwd=folder, cancel=cancel)
    if r.returncode or len(r.stdout) != w * h * seconds:
        return [None] * seconds
    return [Image.frombytes("L", (w, h), r.stdout[k * w * h:(k + 1) * w * h]).getbbox() for k in range(seconds)]


def title_fits(n, title, position, cancel):
    return fits_at(n, title_bounds(n, title, cancel), position)


def fits_at(n, bounds, position):
    if bounds is None:
        return False
    w, h = n["size"]
    left, top, right, bottom = bounds
    x, y = round(w * position[0]), round(h * position[1])
    return 0 < left + x and 0 < top + y and right + x < w and bottom + y < h


def title_regions(before, after, cancel):
    """Bound both glyph runs on the native ASS clock. Leave the surrounding picture measurable."""
    if (before["size"] != after["size"] or before["frames"] != after["frames"]
            or timeline.rate(before) != timeline.rate(after)):
        return ()
    w, h = before["size"]
    regions = []
    for n in (before, after):
        if (n["filters"] or n["subtitles"] or n["caption_file"] or n["captions"]
                or len(n["overlays"]) != 1 or n["overlays"][0]["kind"] != "text"):
            return ()
        title = n["overlays"][0]
        bounds = title_bounds(n, title, cancel)
        xy = (captioning.text_anchor(title)[0], captioning.text_y(title, n, None))
        if not fits_at(n, bounds, xy):
            return ()
        left, top, right, bottom = bounds
        x, y = round(w * xy[0]), round(h * xy[1])
        a, z = captioning.text_frames(title["start"], title["end"], timeline.rate(n))
        if x + left < 2 or y + top < 2 or x + right > w - 2 or y + bottom > h - 2 or a >= z:
            return ()
        regions.append((x + left - 2, y + top - 2, right - left + 4, bottom - top + 4, a, z))
    if sum(dw * dh for _, _, dw, dh, _, _ in regions) > .25 * w * h:
        return ()
    return tuple(regions)


def title_context(paths, records, index, cancel):
    """A disappearing title can account for lost edges. Verify the area around it at native size."""
    n = records[0]["timeline"]
    if n["filters"]:
        return None
    w, h = n["size"]
    first = n["overlays"][index]
    bounds = title_bounds(n, first, cancel)
    if not bounds:
        return None
    left, top, right, bottom = bounds
    masks = []
    for rec in records:
        o = rec["timeline"]["overlays"][index]
        x, align = captioning.text_anchor(o)
        if align != captioning.text_anchor(first)[1]:
            return None
        x = round(w * x)
        y = round(h * captioning.text_y(o, n, rec.get("caption_box")))
        a, b = timeline.overlay_frames(o, timeline.rate(n))
        masks.append((x + left - 2, y + top - 2, right - left + 4, bottom - top + 4, a, b))
    if sum(dw * dh for _, _, dw, dh, _, _ in masks) > .25 * w * h:
        return None
    return min(revision.native_similarity(paths, n["frames"], cancel, masks=masks))


def swapped_similarity(paths, n, index, cancel):
    """Match the two silent shots on their own clocks. Exclude edits under other visible layers."""
    left, right = n["video"][index:index+2]
    a, b, c = left["start"], right["start"], right["start"] + right["frames"]
    if n["caption_file"] or n["subtitles"] or n["filters"] or n["captions"] or n["fade_in"] or n["fade_out"]:
        return None
    if any(s < c and e > a for s, e in (timeline.overlay_frames(o, timeline.rate(n)) for o in n["overlays"])):
        return None
    if b != a + left["frames"] or c > n["frames"]:
        return None
    return min(min(revision.native_similarity(paths, length, cancel, offsets=(old, new)))
               for old, new, length in ((a, a + right["frames"], b - a), (b, a, c - b)))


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
    return samples(["-i", str(path), "-map", "0:V:0"], frames, size, cancel, colours=media.named(media.probe(path)))


def samples(inputs, frames, size, cancel, *, graph=None, cwd=None, colours=""):
    """Return the same RGB samples from a file or from the renderer before encoding."""
    select = media.added([f"eq(n,{f})" for f in frames])
    w, h = size
    resize = f"select='{select}'{colours},scale={w}:{h}:flags=area"
    filters = (["-filter_complex", graph + f";[outv]{resize}[samples]", "-map", "[samples]"]
               if graph else ["-vf", resize])
    args = [media.ffmpeg(), "-v", "error", "-xerror", "-nostdin", *inputs, *filters,
            "-frames:v", str(len(frames)), "-fps_mode", "passthrough", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
    result = media.capture(args, cancel=cancel, cwd=cwd)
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
