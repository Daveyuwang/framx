"""Choose one stable window per shot, extending plain edges when changing aspect ratio."""
import io
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache, partial
from pathlib import Path

import numpy as np
from PIL import Image

from . import media, sequence


PICTURES = ("source", "image", "sequence")
WHOLE = 0, 0, 1, 1  # a picture as a part of itself: x, y, width and height in shares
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
                                *(media.SOFTWARE if media.av1_planes(path) else []), "-i", str(path), "-map", "0:v:0", "-an", "-vf",
                                f"trim=duration={end-start:.6f}{media.square(media.probe(path))},crop=iw:ih-4:0:2,bbox=min_val=30,metadata=print:file=-",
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
    box = f"trim=duration={end-start:.6f}{media.square(media.probe(path))},crop={width}:{height}:{x}:{y}"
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


def picture_size(c, cancel=None):
    """The width and height of a normalized shot's or layer's picture, after its filters and region."""
    seq = c.get("sequence")
    path = sequence.frame_path(seq, 0) if seq else c.get("source") or c.get("image") or c["path"]
    if c["filters"]:
        return media.filtered_size(path, c["filters"], 0 if seq else c.get("in", c.get("at", 0)), cancel=cancel)
    info = seq or media.probe(path, cancel=cancel)
    return info["width"], info["height"]


def _fills(c, size, chosen, cancel):
    """Whether a crop should fill a narrower frame with a normalized shot. A photo, a slide and a screen recording keep
    their whole picture, and so does a product or a chart on a plain background without a `chosen` focus."""
    from . import follow, footage
    if c["kind"] != "clip" or c.get("caption_safe"):
        return False
    try:
        (w, h), (width, height) = size, picture_size(c, cancel)
        if not width or w * height > .98 * h * width:
            return False
        follow.tool(cancel)
        look = partial(follow.subjects, c["source"], c["in"], c["out"], cancel=cancel)
        most = lambda looks, what: sum(bool(row.get(what)) for row in looks) > len(looks) / 2
        looks = look(own=follow.own(c))
        if most(looks, "screen") or c["filters"] and most(look(), "screen"):  # a part of a page can look like a photo
            return False
        bare = {**c, "zoom": None, "filters": None, "stabilize": None, "hdr": False}  # a ground stays plain under all of these
        return bool(chosen) or most(looks, "faces") or not window(bare, media.probe(c["source"]), size, footage.kept(c) or WHOLE)
    except (OSError, ValueError, RuntimeError):
        return False  # without Apple's compiler the picture stays whole


def _shape(size):
    shape = re.fullmatch(r"([1-9]\d{1,4})x([1-9]\d{1,4})", str(size))
    return tuple(map(int, shape.groups())) if shape else None


def reshapes(size, saved):
    """Whether `size` gives a `saved` edit a frame of another shape."""
    (w, h), (ow, oh) = _shape(size) or (0, 0), saved["timeline"]["size"]
    return bool(w) and abs(w * oh - h * ow) >= .02 * w * oh


def by_framx(tl) -> tuple:
    """The fields of an edit that `fill` chose for its frame. framx 0.10.0 and earlier left no note of them."""
    return tuple(tl.get("framed") or ()) or ("fit", "background") * (tl.get("fit") == "crop" and tl.get("background") == "blur")


def reopen(tl):
    """Take back what `fill` chose for the frame that an edit has, so that another shape or a wish of the user's gets its own. This
    changes `tl`."""
    fields = by_framx(tl)
    for key in (*fields, "framed"):
        tl.pop(key, None)
    for clip in tl["video"] if fields else ():
        for key, value in (("fit", "auto"), ("focus", "follow")):
            if clip.get(key) == value:
                del clip[key]


def surround(tl):
    """Let crops that widen stand on a blurred copy of their picture where an edit names no background. This changes `tl`."""
    from . import timeline
    if tl.get("background"):
        return
    for clip in tl["video"]:
        if timeline.picture_fit(clip.get("fit")) == "pad" and not clip.get("background"):
            clip["background"] = "#000000"  # as its own bars are drawn
    tl.update(background="blur", framed=[*(tl.get("framed") or ()), "background"])


def fill(tl, size, graphics=(), *, finished=False, cancel=None):
    """Decide fit="auto" for a new layout: a crop fills a narrower frame, follows what each shot is about and widens over a
    blurred surround where it would cut that (follow.plan). The shots that keep their whole picture stay on "auto", and
    those under `graphics` (overlay, start, end) drawn across the picture go over blur. With `finished`, `tl` plays a file that
    can have many shots, and text in them that a crop leaves whole (film.split). The choice is saved with the edit, so an older
    one opens as it was. `framed` names the fields that it filled in (reopen)."""
    from . import film, follow, timeline
    counts = film.split(tl, cancel) if finished else [0] * len(tl["video"])
    try:
        now = timeline.normalize({**tl, "fit": "crop"}) if _shape(size) else {"video": []}
    except ValueError:
        return  # the render names what is wrong
    shots = now["video"]
    for clip, (start, end) in zip(tl["video"], timeline.times(now) if graphics else ()):
        if (any(map(clip.get, PICTURES)) and not clip.get("camera") and not timeline.split(clip)
                and any(start < b and a < end for _, a, b in graphics)):
            clip["fit"] = "blur"
    lead = [k if (j := timeline.framed_with(tl, shots, k)) is None else j for k in range(len(shots))]  # a held frame goes along with its shot
    open_ = [(clip, shots[j].get("crop_shot", shots[j]), bool(clip.get("focus") or tl.get("focus"))) for clip, j in zip(tl["video"], lead)
             if any(map(clip.get, PICTURES)) and (tl["video"][j].get("fit") or "auto") == "auto" and not clip.get("camera")]
    asked = {(id(c), chosen): c for _, c, chosen in open_}  # one answer for all parts of a shot
    with ThreadPoolExecutor(3) as pool:
        fills = dict(zip(asked, pool.map(lambda key: _fills(asked[key], _shape(size), key[1], cancel), asked)))
    whole = [clip for clip, c, chosen in open_ if not fills[id(c), chosen]]
    near = [(clip, c) for clip, c, chosen in open_ if fills[id(c), chosen] and not chosen and c["focus"] != "follow"]
    for clip, c in near:  # by itself a crop to a frame almost as wide as the picture keeps the middle
        clip["focus"] = c["focus"] = "follow"
    moving = [(clip, c, count) for clip, c, count in zip(tl["video"], shots, counts) if count and follow.moves(c) and clip not in whole]
    try:
        if moving:
            tl["crop_paths"] = [*(tl.get("crop_paths") or ()), *film.texts([row[1:] for row in moving], cancel)]
    except (OSError, RuntimeError):  # nothing to read text with
        whole += [clip for clip, *_ in moving]
    if len(whole) < len(open_):
        tl.update(fit="crop", framed=["fit"])
        surround(tl)
        for clip in whole:
            clip["fit"] = "auto"


def fill_overlays(tl, given=(), *, cancel=None):
    """Decide fit="auto" for the pictures over an edit, without those `given` by a saved one. A video that a steady crop can
    fill its box with gets that crop, around its `focus` or its subject. The others stay on "auto", whole on a background of
    their own."""
    from . import follow, render, timeline
    open_ = [k for k, o in enumerate(tl.get("overlays") or []) if o.get("fit") == "auto" and o not in given]
    try:
        now = timeline.normalize(tl) if open_ else None
    except ValueError:
        return  # the render names what is wrong
    for k in open_:
        raw, o = tl["overlays"][k], now["overlays"][k]
        if o["kind"] != "media" or o["alpha"] or o["still"] or "sequence" in o or "move" in o:
            continue
        w, h = size = [2 * round(side * share / 2) for side, share in zip(now["size"], o["box"][2:])]
        end = min(o["in"] + (o["end"] - o["start"]) * o.get("speed", 1), media.probe(o["path"])["duration"])
        clip = {"source": o["path"], "in": o["in"], "out": end, **{key: raw[key] for key in ("filters", "region") if raw.get(key)}}
        [c] = timeline.normalize({"size": f"{w}x{h}", "video": [clip]})["video"]
        width, height = picture_size(c, cancel)
        if abs(w * height - h * width) < .02 * w * height:
            raw["fit"] = "cover"
        elif _fills(c, size, raw.get("focus"), cancel):
            if raw.get("focus"):
                raw["fit"] = "cover"
                continue
            across = np.array([.5])
            if follow.moves(c):
                keys, native, share = render.follow_plan(c, size)
                across = np.interp(np.linspace(0, c["out"] - c["in"], 9), *zip(*keys))
                if share > native + .01 or np.ptp(across) > share / 2:
                    continue  # only a wider crop, or one that moves, keeps the subject in
            raw.update(fit="cover", focus=[round(float(np.median(across)), 4), .5])


def carry_framing(tl, saved, size, cancel=None):
    """Take the zoom and the focus point of each shot of a `saved` edit over to a frame of another shape. The part that a zoom
    shows at its widest becomes the shot's picture, for a crop or bars to fit. Where the sides are cut for the first time, a
    point that only placed the zoom, or the middle, says nothing about them, and the crop follows the subject instead.
    Returns the shots that push in or out, each with the point it aims at and the size of its picture."""
    from . import timeline
    (nw, nh), (w, h) = _shape(size), saved["timeline"]["size"]
    was = timeline.normalize({**tl, "size": f"{w}x{h}", "fit": saved["request"].get("fit") or "crop"})
    pushes = []
    for k, (clip, c) in enumerate(zip(tl["video"], was["video"])):
        point, zoom = c["focus"], c["zoom"] or [1, 1]
        if c["kind"] == "freeze" and (j := timeline.taken_from(was["video"], k)) is not None and was["video"][j]["focus"] == point:
            zoom = [*zoom, *(was["video"][j]["zoom"] or zoom)]  # it is a moment of that shot's zoom
        if (point == "follow" or timeline.split(c) or not any(map(clip.get, PICTURES))
                or not (c["zoom"] or clip.get("focus"))):
            continue
        width, height = picture_size(c, cancel)
        if c["fit"] != "crop" and abs(w * height - h * width) > .02 * w * height:
            continue  # it had bars, and zoomed them too
        steady, near = min(zoom) == max(zoom), min(zoom)
        if near > 1:
            left, top, across, down = clip.get("region") or (0, 0, 1, 1)
            clip["region"] = [round(v, 6) for v in (left + across * point[0] * (1 - 1 / near), top + down * point[1] * (1 - 1 / near),
                                                    across / near, down / near)]
        if steady:
            clip.pop("zoom", None)
        else:
            clip["zoom"] = [edge / near for edge in zoom[:2]]
            pushes.append((clip, point, (width, height)))
        sides = nw * height / (nh * width)  # the share of the picture's width that a crop to the new frame keeps
        if sides < .98 < w * height / (h * width) and (steady and near > 1 or abs(point[0] - .5) < .05
                                                       or not steady and not sides / 2 <= point[0] <= 1 - sides / 2):
            clip.pop("focus", None)
    return pushes


def aim(clip, point, picture, size):
    """Point a push in over bars at the same place in the picture."""
    from . import render
    x, y, across, down = render.placed_region(picture, _shape(size), None)
    clip["focus"] = [round(x + point[0] * across, 4), round(y + point[1] * down, 4)]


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
        return 0., 1., 0., 1.
    rows = np.where(visible.sum(axis=1) >= 2)[0]
    top, bottom = (rows[0], rows[-1] + 1) if len(rows) else (0, len(image))
    return cols[0] / w, (cols[-1] + 1) / w, top / len(image), bottom / len(image)


@lru_cache(maxsize=256)
def _bounds_across(path, stamp, start, end, sideways, kept):
    # Keep geometry only. Include the ends and never pan in response to a noisy estimate.
    offset = min(.07, (end - start) / 4)
    times = np.linspace(start + offset, end - offset, min(9, max(3, round(end-start)+2)))
    left, right, top, bottom = 1., 0., 1., 0.
    extend, colours = True, []
    for at in times.tolist():  # one at a time, as the first often decides
        [(_, data)] = media.frames(path, [at], width=320)
        with Image.open(io.BytesIO(data)) as image:
            rgb = np.asarray(image.convert("RGB"), dtype=np.int16)
        x, y, across, down = (round(share * side) for share, side in zip(kept, 2 * rgb.shape[1::-1]))
        rgb = rgb[y:y + down, x:x + across]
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
            left, right, top, bottom = min(left, spans[0]), max(right, spans[1]), min(top, spans[2]), max(bottom, spans[3])
        if uniform:
            colours.append(typical)
        if not extend and not uniform:
            return None
    if extend:
        return float(left), float(right), float(top), float(bottom)
    if len(colours) == len(times) and np.ptp(colours, axis=0).max() <= 12:
        rgb = np.round(np.median(colours, axis=0)).astype(int)
        if rgb.max() > 16:
            return "#%02X%02X%02X" % tuple(rgb)
    return None


def window(clip, src, output, kept=WHOLE):
    """An even source window, a stable canvas colour, or None to keep the entire frame over blur. `kept` is the part of the file's
    picture that counts, without a film's black bars."""
    if not src or clip["kind"] != "clip" or any(clip.get(key) for key in ("stabilize", "filters", "camera", "zoom", "link", "hdr")):
        return None
    w, h = src["width"] * kept[2], src["height"] * kept[3]
    ratio = output[0] / output[1]
    if w < 64 or h < 64 or abs(w / h / ratio - 1) < .02:
        return None
    sideways = w / h < ratio
    path = Path(clip["source"])
    stat = path.stat()
    bounds = _bounds_across(path, (stat.st_mtime_ns, stat.st_size), clip["in"], clip["out"], sideways, kept)
    if not bounds or isinstance(bounds, str):
        return bounds
    if sideways:
        w, h, ratio = h, w, 1 / ratio
    left, right, *_ = bounds
    # Leave space for movement outside the samples. Never remove more than 40% of a dimension.
    extent = min(w, max(w * .6, (right - left + .14) * w, h * ratio))
    width = min(w // 2 * 2, 2 * round(extent / 2))
    x = min((w - width) // 2 * 2, max(0, 2 * round(((left + right) * w - width) / 4)))
    return [0, x, h // 2 * 2, width] if sideways else [x, 0, width, h // 2 * 2]


def look(c) -> dict:
    """How a normalized shot with fit="auto" stands in its frame, without what its request says of that."""
    own = "filters" if c.get("auto_window") or c.get("slide_window") else "background" if c["fit"] == "pad" and c.get("caption_safe") is not True else "fit"
    return {key: c[key] for key in ("fit", own, "caption_safe", "auto_window", "auto_surround", "slide_window", "slide_panels") if c.get(key)}


def product(clip, src, output):
    """The part of its picture, as shares, that the product in a window takes up: (left, top, right, bottom)."""
    path, sideways = Path(clip["source"]), src["width"] / src["height"] < output[0] / output[1]
    stat = path.stat()
    left, right, top, bottom = _bounds_across(path, (stat.st_mtime_ns, stat.st_size), clip["in"], clip["out"], sideways, WHOLE)
    return (top, left, bottom, right) if sideways else (left, top, right, bottom)
