"""Choose one stable window per shot, extending plain edges when changing aspect ratio."""
import io
import re
import subprocess
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

from . import media


SLIDE_LABELS = {"chart", "diagram", "presentation", "spreadsheet"}


def _room_for_captions(clips, shots):
    """Use a single stable band only with positive evidence for every selected shot."""
    avoid = SLIDE_LABELS | {"document", "screenshot"}
    found = False
    for clip in clips:
        cursor = clip["in"]
        for shot in shots:
            if shot["e"] <= cursor or shot["s"] >= clip["out"]:
                continue
            tags = shot.get("tags") or {}
            if (shot["s"] > cursor + .001 or not tags.get("clear_caption_band") or
                    tags.get("people") or tags.get("faces") or
                    avoid.intersection(tags.get("labels") or [])):
                return False
            found = found or bool(tags.get("lower_third"))
            cursor = shot["e"]
        if cursor < clip["out"] - .001:
            return False
    return found


def graphic_spans(shots):
    """Merge adjacent slides and shots with text in the caption area."""
    spans = []
    for shot in shots:
        tags = shot.get("tags") or {}
        labels = set(tags.get("labels") or [])
        slide = labels.intersection(SLIDE_LABELS)
        text = tags.get("text") or ""
        # Old indexes have the actual words but no position. Treat a prominent
        # on-screen link conservatively until the next indexing pass.
        occupied = tags.get("lower_third")
        if occupied is None:
            occupied = len(text) >= 24 and re.search(r"(?:https?://|www\.)\S+", text, re.I)
        if not slide and not occupied and not ({"document", "screenshot"} <= labels and len(text) >= 24):
            continue
        if tags.get("faces") or tags.get("people"):
            continue
        if spans and shot["s"] <= spans[-1][1] + .001:
            spans[-1][1] = shot["e"]
        else:
            spans.append([shot["s"], shot["e"]])
    return spans


def protect_graphics(request, shots):
    """Reserve room under indexed slides without shrinking the adjacent talking heads.

    Save the boundaries with the edit so playback never depends on a later index.
    Adjacent pieces remain a single sound run.
    """
    spans = graphic_spans(shots)
    if not spans:
        return request
    if _room_for_captions(request["video"], shots):
        return {**request, "video": [{**clip, "caption_safe": "lower_third"} for clip in request["video"]]}
    video = []
    for clip in request["video"]:
        start, end = clip["in"], clip["out"]
        cursor = start
        for a, b in spans:
            left, right = max(a, cursor), min(b, end)
            if right-left < .4:
                continue
            # Absorb a boundary within two or three frames to avoid a flash cut.
            if left - cursor >= .12:
                video.append({**clip, "in": cursor, "out": left})
            else:
                left = cursor
            if end - right < .12:
                right = end
            video.append({**clip, "in": left, "out": right, "caption_safe": True})
            cursor = right
        if cursor < end:
            video.append({**clip, "in": cursor})
    return {**request, "video": video}


@lru_cache(maxsize=128)
def _slide_edges(path, stamp, start, end):
    # A logo or annotation can appear on just one frame. Use every frame's
    # outermost lit pixels, never a mean over a column or a few thumbnails.
    # Skip two scan lines at each edge when detecting analogue border noise.
    try:
        result = media.capture([media.ffmpeg(), "-nostdin", "-v", "error", "-xerror", "-ss", str(start),
                                "-i", str(path), "-map", "0:v:0", "-an", "-vf",
                                f"trim=duration={end-start:.6f},crop=iw:ih-4:0:2,bbox=min_val=30,metadata=print:file=-",
                                "-frames:v", "2401", "-f", "null", "-"], text=True, timeout=6)
    except (subprocess.TimeoutExpired, OSError):
        return None
    left = re.findall(r"(?m)^lavfi\.bbox\.x1=(\d+)$", result.stdout)
    right = re.findall(r"(?m)^lavfi\.bbox\.x2=(\d+)$", result.stdout)
    if result.returncode or result.stderr or not 1 <= len(left) == len(right) <= 2400:
        return None
    return min(map(int, left)), max(map(int, right)) + 1


def slide_window(clip, src):
    """Enlarge slides on phones without changing the diagram or moving any labels."""
    if (not src or clip["kind"] != "clip" or clip["out"] - clip["in"] > 40
            or any(clip.get(key) for key in ("stabilize", "filters", "hdr", "link", "reverse"))):
        return None
    width, height = src["width"], src["height"]
    if width < 320 or height < 120 or width < height * 1.25:
        return None
    path = Path(clip["source"])
    stat = path.stat()
    edges = _slide_edges(path, (stat.st_size, stat.st_mtime_ns), clip["in"], clip["out"])
    if not edges:
        return None
    # Keep a margin on both sides and limit magnification even on dark slides.
    margin = max(8, int(.02 * width))
    x = max(0, min(int(width * .16), edges[0] - margin)) // 2 * 2
    right = min(width, max(int(width * .84), edges[1] + margin + 1)) // 2 * 2
    if right - x <= width * .92:
        return [x, 0, right - x, height // 2 * 2]
    return None


def _runs(active):
    edges = np.flatnonzero(np.diff(np.r_[False, active, False]))
    return [(int(a), int(b)) for a, b in edges.reshape(-1, 2)]


def _sweep_only(strip):
    """Permit a broad, smooth band crossing the gap. Reject even a one-frame pointer or label."""
    active = strip > 16
    spans = _runs(active.any(axis=(1, 2)))
    if not spans or sum(b-a for a, b in spans) > len(strip)/5:
        return False
    for a, b in spans:
        if a == 0 or b == len(strip) or b-a < 4:
            return False
        top, bottom = np.flatnonzero(active[a:b].any(axis=(0, 2)))[[0, -1]]
        if bottom-top < .05*strip.shape[1] or not active[a:b, top:bottom+1].all():
            return False
        band = strip[a:b, top:bottom+1]
        # A translucent wipe can vary across the gap, but its columns must be
        # nearly uniform and the light must change over the course of the wipe.
        # The outer scan lines of the band can be antialiased. Keep the
        # cross-column test there too so an isolated mark still vetoes a cut.
        if (np.ptp(band[:, 1:-1], axis=1).max() > 16
                or np.abs(np.diff(band.astype(np.int16), axis=2)).max() > 24
                or np.ptp(band.mean(axis=(1, 2))) < 32):
            return False
    return True


def _panels(frames, width, height):
    """Find a persistent light plot beside separate notes on a black slide."""
    _, rows, cols = frames.shape
    lit = frames.max(axis=0) > 21
    white = np.mean(frames[::max(1, len(frames)//12)] > 175, axis=(0, 1))
    boards = [(a, b) for a, b in _runs(white > .52) if b-a > .27*cols]
    if len(boards) != 1:
        return []
    left, right = boards[0]
    flip = left < cols-right
    if flip:
        lit = lit[:, ::-1]
        left = cols-right

    def gutter(empty):
        return max(((a+b)//2 for a, b in _runs(empty)
                    if b-a >= .024*cols and a > .19*cols and left-.05*cols < b <= left), default=None)

    # Prefer a completely empty gutter. Never infer that a rare nonempty
    # frame is disposable. Check any candidate wipe at its native resolution.
    mid = gutter(~lit.any(axis=0))
    sweep = mid is None
    if sweep:
        columns = (frames.max(axis=1) > 21).mean(axis=0)
        mid = gutter((columns[::-1] if flip else columns) <= .2)
        if mid is None:
            return []
    left_col = lit[:, :mid]
    gaps = [(a+b)//2 for a, b in _runs(~left_col.any(axis=1)) if b-a >= .07*rows and a and b < rows]
    if len(gaps) > 2:
        return []
    boxes = [(mid, 0, cols, rows)]
    for a, b in zip([0, *gaps], [*gaps, rows]):
        y, x = np.nonzero(left_col[a:b])
        if not len(y):
            return []
        boxes.append((max(0, int(x.min())-3), max(a, a+int(y.min())-3),
                      min(mid, int(x.max())+4), min(b, a+int(y.max())+4)))
    # Crop only blank margins. Floor left/top and round up right/bottom for 4:2:0.
    panels = []
    for x, y, r, b in boxes:
        if flip:
            x, r = cols-r, cols-x
        x0, y0 = 2*(x*width//(2*cols)), 2*(y*height//(2*rows))
        x1, y1 = 2*(-(-r*width//(2*cols))), 2*(-(-b*height//(2*rows)))
        panels.append([x0, y0, x1-x0, y1-y0])
    if not sweep:
        return panels, None
    # Overlap only in the certified gap, keeping the normal two-pixel guards.
    # Where a note never reaches the gap, its unused margin is still checked.
    seam = 2*((cols-mid if flip else mid)*width//(2*cols))
    for i, p in enumerate(panels):
        left = (i != 0) != flip
        if left and abs(p[0]+p[2]-seam) <= 2:
            p[2] += 2
        elif not left and abs(p[0]-seam) <= 2:
            p[0] -= 2
            p[2] += 2
    return panels, seam


@lru_cache(maxsize=64)
def _slide_panels(path, stamp, start, end, window):
    x, y, width, height = window
    cols, rows = 320, round(160*height/width)*2
    if rows < 96 or rows > 260 or end-start > 18:
        return []
    box = f"trim=duration={end-start:.6f},crop={width}:{height}:{x}:{y}"
    cmd = [media.ffmpeg(), "-v", "error", "-nostdin", "-xerror", "-ss", str(start), "-i", str(path),
           "-map", "0:v:0", "-an", "-vf"]
    try:
        raw = media.capture([*cmd, f"{box},scale={cols}:{rows}:flags=area,format=gray", "-frames:v", "1001",
                             "-fps_mode", "passthrough", "-f", "rawvideo", "-"], timeout=5)
        if raw.returncode or not raw.stdout or len(raw.stdout) % (rows*cols):
            return []
        frames = np.frombuffer(raw.stdout, dtype=np.uint8).reshape(-1, rows, cols)
        if not 2 <= len(frames) <= 1000 or not (candidate := _panels(frames, width, height)):
            return []
        panels, seam = candidate
        if seam is not None:
            half = max(4, 2*(width//200))
            size = 2*half*height*len(frames)
            if size > 32*1024**2:
                return []
            band = f"{box},crop={2*half}:ih:{seam-half}:0,format=gray"
            data = media.capture([*cmd, band, "-frames:v", str(len(frames)+1),
                                  "-fps_mode", "passthrough", "-f", "rawvideo", "-"], timeout=5)
            if data.returncode or data.stderr or len(data.stdout) != size:
                return []
            strip = np.frombuffer(data.stdout, np.uint8).reshape(-1, height, 2*half)
            if not _sweep_only(strip[:, 2:-2]):
                return []
        # Confirm at full resolution, leaving a two-pixel guard inside each seam.
        # Reject the split if any frame would hide even a single lit pixel.
        masks = []
        for px, py, pw, ph in panels:
            a, b = px + (2 if px else 0), py + (2 if py else 0)
            r, d = px+pw - (2 if px+pw < width else 0), py+ph - (2 if py+ph < height else 0)
            masks.append(f"drawbox={a}:{b}:{r-a}:{d-b}:color=black:t=fill")
        # Ignore the same top and bottom scan-line noise as _slide_edges.
        verify = ",".join([box, *masks, "crop=iw:ih-4:0:2", "bbox=min_val=30", "metadata=mode=add:key=seen:value=1",
                           "metadata=print:file=-"])
        result = media.capture([*cmd, verify, "-fps_mode", "passthrough", "-f", "null", "-"], text=True, timeout=5)
        if (result.returncode or result.stderr or result.stdout.count("seen=1") != len(frames)
                or "lavfi.bbox." in result.stdout):
            return []
        return panels
    except (subprocess.TimeoutExpired, OSError):
        return []


def slide_panels(clip, window):
    path = Path(clip["source"])
    stat = path.stat()
    return _slide_panels(path, (stat.st_ino, stat.st_size, stat.st_mtime_ns), clip["in"], clip["out"], tuple(window))


def _face_center(rows, width, *, ceiling=.63):
    """Find one fixed crop that leaves breathing room on both sides of the presenter."""
    if len(rows) < 3:
        return
    centers, left, right = [], 0., 1.
    for row in rows:
        faces = row.get("faces", [])
        if len(faces) != 1 or sum(box[4] >= .5 for box in row.get("people", [])) > 1:
            return
        x, y, w, h = faces[0]
        if not (.11 <= h and y >= .015 and y + h < ceiling and 0 <= x < x+w <= 1):
            return
        # A corner close-up should not become an extreme close-up. Keep room for shoulders.
        if not .06 * width <= w <= .58 * width:
            return
        centers.append(x + w/2)
        left = max(left, x + w + .15*width)
        right = min(right, x - .15*width)
    if max(centers)-min(centers) > .25*width:
        return
    middle = min(1 - width/2, max(width/2, (min(centers) + max(centers))/2))
    if middle + width/2 >= left and middle - width/2 <= right:
        return round(middle, 6)


def _presenter_only(shots, start, end):
    cursor = start
    for shot in shots:
        if shot["e"] <= cursor or shot["s"] >= end:
            continue
        tags = shot.get("tags") or {}
        if (shot["s"] > cursor+.001 or tags.get("faces") != 1 or tags.get("people", 0) > 1
                or tags.get("text") or tags.get("lower_third")
                or (SLIDE_LABELS | {"document", "screenshot"}).intersection(tags.get("labels") or [])):
            return False
        cursor = shot["e"]
    return cursor >= end-.001


def frame_presenters(tl, size, skip=(), *, cancel=None):
    """Commit an explicit focus in a new auto layout only. Reopening never reruns detection."""
    from . import edit, follow
    dimensions = re.fullmatch(r"([1-9]\d{1,4})x([1-9]\d{1,4})", str(size))
    if (not dimensions or tl.get("focus") or tl.get("caption_file") or tl.get("filters")
            or not (tl.get("captions") or tl.get("subtitles"))):
        return
    w, h = map(int, dimensions.groups())
    if w > h:
        return
    ceiling = (tl.get("caption_style") or {}).get("position")
    # Unknown or high custom captions need an explicit framing decision.
    if ceiling is not None and (type(ceiling) not in (float, int) or ceiling < .7):
        return
    indexes = {}
    for i, clip in enumerate(tl["video"]):
        path = clip.get("source")
        if (not path or str(i) in skip or clip.get("fit") not in (None, "auto") or "at" in clip
                or any(clip.get(k) for k in ("region", "camera", "focus", "zoom", "caption_safe", "filters"))):
            continue
        try:
            if path not in indexes:
                indexes[path] = edit.Index(path)
            index = indexes[path]
            if not index.meta.get("speech"):
                continue
            ratio = w * index.meta["height"] / (h * index.meta["width"])
            start, end = clip.get("in", 0), clip.get("out", index.meta["duration"])
            if (not .16 <= ratio < .84 or not 1 <= end-start <= 120
                    or not _presenter_only(index.shots, start, end)):
                continue
            # Cap the number of samples for long takes. Multiple destinations share this cache.
            every = max(.25, (end-start) / 40)
            rows = follow.subjects(path, start, end, every=every, cancel=cancel)
            if len(rows) < (end-start) / every - 1:
                continue
            center = _face_center(rows, ratio, ceiling=min(.63, (ceiling or .73) - .12))
            if center is not None:
                clip.update(fit="crop", focus=[center, .5])
        except (OSError, ValueError, LookupError, RuntimeError, subprocess.SubprocessError):
            media.check_cancel(cancel)  # missing index or unavailable Vision, retain the full composition


def _bounds(image):
    # Read the two edges that would extend. Busy edges would turn into visible streaks.
    w = image.shape[1]
    for band in (image[:3], image[-3:]):
        rgb = band.reshape(-1, 3)
        if (rgb.max(axis=0) - rgb.min(axis=0)).max() > 22:
            return None
    # A studio wall can vary vertically. Compare each row to its own background on both sides.
    left = np.median(image[:, :4], axis=1)
    right = np.median(image[:, -4:], axis=1)
    wall = ((left + right) / 2)[:, None, :]
    visible = np.any(abs(image - wall) > 26, axis=2)
    cols = np.where(visible.sum(axis=0) >= 2)[0]
    if len(cols) == 0 or cols[0] < 4 or cols[-1] >= w - 4:
        return 0., 1.
    return cols[0] / w, (cols[-1] + 1) / w


@lru_cache(maxsize=256)
def _bounds_across(path, stamp, start, end, sideways):
    # Keep geometry only. Include the ends and never pan in response to a noisy estimate.
    offset = min(.07, (end - start) / 4)
    times = np.linspace(start + offset, end - offset, min(9, max(3, round(end-start)+2)))
    left, right = 1., 0.
    extend, colours = True, []
    for _, data in media.frames(path, times.tolist(), width=320):
        with Image.open(io.BytesIO(data)) as image:
            rgb = np.asarray(image.convert("RGB"), dtype=np.int16)
        if sideways:
            rgb = rgb.transpose(1, 0, 2)
        # An isolated light or star on a plain canvas would smear into a line.
        # Only extend with a solid if the same colour dominates both edges over time.
        edges = np.concatenate([rgb[:4], rgb[-4:]]).reshape(-1, 3)
        typical = np.median(edges, axis=0)
        uniform = (np.max(abs(edges-typical), axis=1) <= 12).mean() >= .97
        spans = _bounds(rgb)
        if spans is None:
            extend = False
        else:
            left, right = min(left, spans[0]), max(right, spans[1])
        if uniform:
            colours.append(typical)
        if not extend and not uniform:
            return None
    if extend:
        return float(left), float(right)
    if len(colours) == len(times) and np.ptp(colours, axis=0).max() <= 12:
        rgb = np.round(np.median(colours, axis=0)).astype(int)
        if rgb.max() > 16:
            return "#%02X%02X%02X" % tuple(rgb)
    return None


def window(clip, src, output):
    """An even source window, a stable canvas colour, or None to keep the entire frame over blur."""
    if not src or clip["kind"] != "clip" or any(clip.get(key) for key in ("stabilize", "filters", "camera", "zoom", "link", "hdr")):
        return None
    w, h = src["width"], src["height"]
    ratio = output[0] / output[1]
    if w < 64 or h < 64 or abs(w / h / ratio - 1) < .02:
        return None
    sideways = w / h < ratio
    path = Path(clip["source"])
    stat = path.stat()
    bounds = _bounds_across(path, (stat.st_mtime_ns, stat.st_size), clip["in"], clip["out"], sideways)
    if not bounds or isinstance(bounds, str):
        return bounds
    if sideways:
        w, h, ratio = h, w, 1 / ratio
    left, right = bounds
    # Leave space for movement outside the samples. Never remove more than 40% of a dimension.
    extent = min(w, max(w * .6, (right - left + .14) * w, h * ratio))
    width = min(w // 2 * 2, 2 * round(extent / 2))
    x = min((w - width) // 2 * 2, max(0, 2 * round(((left + right) * w - width) / 4)))
    return [0, x, h // 2 * 2, width] if sideways else [x, 0, width, h // 2 * 2]
