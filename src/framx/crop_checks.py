"""Where a crop, a zoom or a camera cuts a person or text that is in the picture."""
import math
import re
import subprocess
from fractions import Fraction
from functools import partial
from pathlib import Path

from . import ocr, sequence, timeline
from .captioning import caption_box, caption_look, spoken_cjk
from .checks import finding
from .media import check_cancel, filtered_size, probe
from .render import crop_window, placed_region
from .spoken_words import speech_of
from .timeline import halves, split


def cut_side(row: dict, *, check_vertical: bool = False) -> str | None:
    """The edge ("left", "right", or with `check_vertical` also "top" or "bottom") where the frame cuts a person
    in one picture, from Apple Vision's boxes. People and faces only: on a picture with no clear subject,
    attention saliency returns a broad box around whatever is there, captions included, and a crop "cuts" it on
    any plain background. A face cut by the edge always counts. A person's body cut by the edge counts unless
    the frame holds their face whole and in its middle half: a close-up crops the shoulders by design, while a
    speaker pushed to the edge is badly framed."""
    at_edge = lambda x: x[0] <= 0.01 or x[0] + x[2] >= 0.99
    side = lambda x: "left" if x[0] <= 0.01 else "right"
    faces = [x for x in row.get("faces", []) if x[3] >= 0.15]
    whole = [f for f in faces if not at_edge(f) and 0.25 <= f[0] + f[2] / 2 <= 0.75]
    for f in faces:
        if at_edge(f):
            return side(f)
        if check_vertical:
            if f[1] <= 0.01:
                return "top"
            if f[1] + f[3] >= 0.99:
                return "bottom"
    for p in row.get("people", []):
        if p[4] >= 0.5 and p[3] >= 0.3 and at_edge(p) and not any(p[0] <= f[0] + f[2] / 2 <= p[0] + p[2] for f in whole):
            return side(p)
    return None


FACE_CUT = 0.2  # share of a face's height a crop may trim at the top or bottom; Vision's box runs from about the brows


def rows_side(faces: list, box) -> str | None:
    """The edge ("top" or "bottom") where the part of the source a crop shows (`box`: left, top, right, bottom, as
    shares) trims FACE_CUT or more of a face Apple Vision found in the source. Faces small in the frame, as in a
    crowd, and faces whose middle is outside the crop's columns do not count."""
    left, top, right, bottom = box
    for f in faces:
        if f[3] < 0.15 * (bottom - top) or not left <= f[0] + f[2] / 2 <= right:
            continue
        if top - max(0.0, f[1]) >= FACE_CUT * f[3]:
            return "top"
        if min(1.0, f[1] + f[3]) - bottom >= FACE_CUT * f[3]:
            return "bottom"
    return None


def rows_cut(c: dict, fps: float, every: float, window, cancel=None) -> list[tuple[float, str | None]]:
    """(time, "top", "bottom" or None) every `every` seconds of a cropped clip whose crop or zoom trims the source's
    rows (rows_side), from the faces Apple Vision finds in the source (after the clip's own filters), where they are
    whole, and the part of the source the clip shows at each frame (`window`: render.crop_window, or half_window for
    one crop of a split). On the rendered frame Vision boxes a face whose eyes the top edge cuts off a little below
    that edge, as if it were whole, so the frame alone cannot tell it from a close-up."""
    from . import follow
    a, span, hits = c["start"] / fps, (c["out"] - c["in"]) / c["speed"], []
    for i, row in enumerate(follow.subjects(c["source"], c["in"], c["out"], every=every * c["speed"],
                                            own=follow.own(c), cancel=cancel)):
        if i * every >= span:
            break
        t = a + (span - i * every if c["reverse"] else i * every)
        hits.append((t, rows_side(row.get("faces", []), window(round((t - a) * fps)))))
    return sorted(hits)


def followed_cut(c: dict, fps: float, window, cancel=None) -> list[tuple[float, str | None]]:
    """(time, "left", "right" or None) for each look at a clip that follows its subject: where the part of the source it
    shows (`window`: render.crop_window) cuts what following keeps in view. A crowd is cut by any crop."""
    from . import follow
    a, span, hits = c["start"] / fps, (c["out"] - c["in"]) / c["speed"], []
    for i, row in enumerate(follow.subjects(c["source"], c["in"], c["out"], own=follow.own(c), cancel=cancel)):
        at = i / follow.FPS / c["speed"]
        if at >= span:
            break
        t = span - at if c["reverse"] else at
        left, _, right, _ = window(round(t * fps))
        hits.append((a + t, follow.cut(follow.subject(row), left, right)))
    return sorted(hits)


def half_window(c: dict, point, size, src_size, k: int | None = None) -> tuple[float, float, float, float]:
    """The part of the source (left, top, right, bottom, as shares) that one crop of a split, `size` in pixels, shows
    at its k-th frame, or at its tightest zoom when k is None, as render cuts it: the picture scaled to cover the crop
    and a window the crop's size centred on its point, kept inside the picture; a steady zoom scales it zoom times
    more, a push in or out then zooms toward the point frame by frame."""
    (w, h), (sw, sh) = size, src_size
    z = c.get("zoom")
    steady = bool(z) and z[0] == z[1]
    s = max(w / sw, h / sh) * (z[0] if steady else 1.0)
    wide, tall = sw * s, sh * s
    left = max(0.0, min(wide - w, point[0] * wide - w / 2)) / wide
    top = max(0.0, min(tall - h, point[1] * tall - h / 2)) / tall
    cw, ch = w / wide, h / tall
    if z and not steady:
        zk = max(z) if k is None else z[0] + (z[1] - z[0]) * min(k, c["frames"] - 1) / max(1, c["frames"] - 1)
        left, top, cw, ch = left + cw * (1 - 1 / zk) * point[0], top + ch * (1 - 1 / zk) * point[1], cw / zk, ch / zk
    return left, top, left + cw, top + ch


def window_side(row: dict, box) -> str | None:
    """The edge where the part of the source a window shows (`box`: left, top, right, bottom, as shares) cuts a person
    Apple Vision found in the source: at the left or right as cut_side finds it in the boxes as the window holds them,
    at the top or bottom as rows_side does. A box the window shows nothing of does not count at the sides."""
    left, top, right, bottom = box
    w, h = right - left, bottom - top

    def shown(b):  # the part of a box inside the window, as shares of the window
        x0, y0, x1, y1 = max(b[0], left), max(b[1], top), min(b[0] + b[2], right), min(b[1] + b[3], bottom)
        return [(x0 - left) / w, (y0 - top) / h, (x1 - x0) / w, (y1 - y0) / h, *b[4:]] if x1 > x0 and y1 > y0 else None

    inside = {key: [s for s in map(shown, row.get(key, [])) if s] for key in ("faces", "people")}
    return cut_side(inside) or rows_side(row.get("faces", []), box)


SCREEN_LINES = 20  # lines of small text in one picture: an app's window has 60 or more, a talk, a match or a film 12 at most


def of_screen(path, t: float, cancel=None) -> bool:
    """Whether the picture at `t` of a file is a recording of a computer screen, by the small text all over it (at most
    3.5% of its height). A person there is in a picture that the screen shows, such as an app's player, and a move onto a
    control next to it cuts them by design. The file is read without the clip's own filters, which may show a part of it."""
    try:
        frames = ocr.ocr_lines(Path(path), "zh", 0, cancel, start=max(0.0, t), length=0.04, rate=25)  # Chinese and English
    except (OSError, RuntimeError):
        return False
    return any(sum(x["conf"] >= 0.5 and x["box"][3] <= 0.035 for x in lines) >= SCREEN_LINES for lines in frames)


CAMERA_MOMENTS = {"start": "where the camera starts", "move": "where its move starts", "landing": "where it lands",
                  "end": "at the clip's end"}


def camera_looks(c: dict, fps: Fraction, cancel=None) -> list[tuple[str, int, dict]]:
    """(moment, the clip's frame, what Apple Vision finds in the picture shown there) for a camera clip, one look at
    each of its first frame, the frame its move starts from, the one it lands on and its last frame (CAMERA_MOMENTS),
    in the picture its own filters make; a camera that holds one window, at its first and last frame. The looks are
    cached, so a dry run and check_video share them. In a recording of a screen (of_screen) nobody counts."""
    from . import follow
    (a, b), windows = c["camera"]["frames"], c["camera"]["windows"]
    moments = {}  # a camera that holds one window is looked at where it starts and at the clip's end
    for name, f in (("start", 0), ("end", c["frames"] - 1)) if windows[0] == windows[1] else \
            (("start", 0), ("move", a), ("landing", b - 1), ("end", c["frames"] - 1)):
        moments.setdefault(f, name)
    # each look is at one moment, and at a frame of a sequence as it was recorded
    own = follow.own({**c, "speed": 1, "reverse": False, "stabilize": None if c["kind"] == "sequence" else c.get("stabilize")})
    out, screen = [], None
    for f, name in moments.items():
        j = c["frames"] - 1 - f if c.get("reverse") else f  # the frame playing forward shows, as render.last_frame has it
        if c["kind"] == "image":
            path, t = c["image"], 0.0
        elif c["kind"] == "freeze":
            path, t = c["source"], c["at"]
        elif c["kind"] == "sequence":
            first, stop = sequence.source_range(c)
            shown = first + math.ceil((j + Fraction(1, 2)) * sequence.playback_rate(c["sequence"], c["speed"]) / fps) - 1
            path, t = str(sequence.frame_path(c["sequence"], min(stop - 1, shown))), 0.0
        else:
            path, t = c["source"], min(c["in"] + float(j / fps) * c["speed"], max(c["in"], c["out"] - float(1 / fps)))
        try:  # 25 a second: a still lasts one such frame, and so may the last frame of a video
            rows = follow.subjects(path, t, t + 0.04, every=0.04, own=own, cancel=cancel)
        except RuntimeError:  # past the last frame the video decodes, which a render holds: as media.frames, look earlier
            rows = follow.subjects(path, max(0.0, t - 0.5), max(0.0, t - 0.5) + 0.04, every=0.04, own=own, cancel=cancel)
        if rows:
            out.append((name, f, rows[0]))
            if screen is None and window_side(rows[0], timeline.camera_at(c, f)):
                screen = of_screen(path, t, cancel)
    return [(name, f, {**row, "people": [], "faces": []}) for name, f, row in out] if screen else out


def camera_cuts(c: dict, looks: list, fps: Fraction) -> list[dict]:
    """Where a camera clip's windows cut a person (window_side), from camera_looks: for each window ("from", which
    the camera starts on, "to", which it lands on, or "both" for a camera that holds one window) and edge, the
    moments and their times in the output."""
    out, held = {}, c["camera"]["windows"][0] == c["camera"]["windows"][1]
    for name, f, row in looks:
        side = window_side(row, timeline.camera_at(c, f))
        if side:
            which = "both" if held else "from" if name in ("start", "move") else "to"
            out.setdefault((which, side), []).append((name, float((c["start"] + f) / fps)))
    return [{"window": which, "side": side, "moments": seen} for (which, side), seen in out.items()]


def camera_findings(k: int, c: dict, cuts: list[dict], fps: Fraction) -> list[dict]:
    """subject_cut problems for video clip k, a camera clip, from camera_cuts: the fix moves the window's point
    toward the cut edge or zooms it out."""
    out = []
    for cut in cuts:
        side, which = cut["side"], cut["window"]
        axis = "y = 0 is the top" if side in ("top", "bottom") else "x = 0 is the left"
        when = " and ".join(f"{CAMERA_MOMENTS[name]} ({t:.2f} s)" for name, t in cut["moments"])
        times = [t for _, t in cut["moments"]]
        where = f"{'at the' if side in ('top', 'bottom') else 'on the'} {side}"
        points = '"from" and "to" points' if which == "both" else f'"{which}" point'
        out.append(finding(f"Subject is cut off {where}",
                           f"the subject is cut by the frame's {side} edge {when}: move the camera's {points} "
                           f"toward the {side} ({axis}), or give it a smaller zoom", min(times), max(times) + float(1 / fps),
                           kind="subject_cut", track=f"video clip {k}", side=side))
    return out


def camera_problems(n: dict, cancel=None) -> list[dict]:
    """The people each camera move cuts, from the looks the render already took."""
    fps = timeline.rate(n)
    return [x for k, c in enumerate(n["video"], 1) if c.get("camera")
            for x in camera_findings(k, c, camera_cuts(c, camera_looks(c, fps, cancel), fps), fps)]


def framing(video: Path, rec: dict | None, cancel=None) -> list[dict]:
    """Where a cropped clip cuts its subject at the frame's edge, the source being the picture the clip's own filters
    make. In a frame narrower than its source (or cropped by the clip's own filters), Apple Vision looks at the
    rendered picture for a face or person cut by an edge. A crop that follows its subject is held to what following
    keeps in view (followed_cut). Where the crop or its zoom trims the source's rows, as in a frame wider than its
    source or a zoomed tall crop, it looks at the source for a face the crop trims at the top or bottom (rows_cut).
    Each crop of a split is looked at as a picture of its own. It looks twice a second, and four times in a clip shorter
    than two seconds, so a cut seen in two looks in a row counts in a quick cut too. A clip with a camera is looked at
    in the source on all four edges of its windows, where the camera starts, where its move starts, where it lands and
    at its end (camera_looks). A recording of a screen (of_screen) has no subject to cut."""
    n = rec and rec.get("timeline")
    if not n:
        return []
    from . import follow
    w, h = n["size"]
    fps = float(Fraction(n["fps"]))
    spans = []
    block = None
    for k, c in enumerate(n["video"], 1):
        two = split(c)
        if c.get("camera"):
            spans.append((k, c, "camera", None, None, False, False))
            continue
        if c["kind"] != "clip":
            continue
        padded = not two and c["fit"] in ("pad", "blur")
        own_crop = re.search(r"(?:^|,)\s*(?:crop|zoompan)\b", c.get("filters") or "")
        if padded and not own_crop:
            continue
        try:
            src = probe(c["source"], cancel=cancel)
            pic = filtered_size(c["source"], c["filters"], c["in"], cancel=cancel) if c.get("filters") else (src["width"], src["height"])
        except (OSError, ValueError):
            continue
        if not pic[0]:
            continue
        cropped = pic != (src["width"], src["height"])  # by the clip's own filters, whose crop the agent placed
        if padded:
            # The render places pictures clear of the configured caption area, even for single-row cues.
            own_cues = (n.get("caption_file") or {}).get("captions") or []
            drawn = len(rec["cues"]) > len(own_cues) if "cues" in rec else n.get("captions")
            if block is None and (drawn or n.get("subtitles")):
                look = caption_look(n, spoken_cjk(speech_of(n)) if n.get("subtitles") else False)
                block = caption_box(n, look, look["rows"])
            spans.append((k, c, "x", None, placed_region(pic, (w, h), block), True, True))
            continue
        filter_crop = cropped or bool(own_crop) \
            or bool(re.search(r"(?:^|,)\s*(?:crop|zoompan)\b", n.get("filters") or ""))
        if two:  # each crop is a picture of its own, checked at the edges where it trims the source
            names = halves((w, h))
            stacked = names[0] == "top"
            a = (h if stacked else w) // 4 * 2  # the crops' sizes, as render makes them
            sizes = [(w, a), (w, h - a)] if stacked else [(a, h), (w - a, h)]
            for half, point, size in zip(names, c["focus"], sizes):
                region = (0, 0, 1, a / h) if half == "top" else (0, a / h, 1, 1 - a / h) if half == "bottom" else \
                    (0, 0, a / w, 1) if half == "left" else (a / w, 0, 1 - a / w, 1)
                win = half_window(c, point, size, pic)  # at its tightest
                if win[2] - win[0] < 0.9 or cropped:
                    spans.append((k, c, "x", half, region, cropped, False))
                if win[3] - win[1] < 0.9:
                    spans.append((k, c, partial(half_window, c, point, size, pic), half, None, cropped, False))
            continue
        ratio = (w / h) / (pic[0] / pic[1])
        view = partial(crop_window, c, (w, h), pic, fps=fps)
        if filter_crop or ratio <= 0.9 and c.get("focus") != "follow":
            spans.append((k, c, "x", None, None, cropped, filter_crop))
        elif ratio <= 0.9:
            spans.append((k, c, "follow", None, view, cropped, False))
        try:
            kept = min(v[3] - v[1] for v in (view(0), view(c["frames"] - 1)))  # rows, at the zoom's tightest
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            continue
        if kept < 0.9:
            spans.append((k, c, view, None, None, cropped, False))
    out = []
    for k, c, how, half, region, cropped, check_v in spans:
        check_cancel(cancel)
        if how == "camera":
            rate = Fraction(n["fps"])
            try:
                looks = camera_looks(c, rate, cancel)
            except (OSError, ValueError):  # a file gone since the render, as probe finds above for other clips
                continue
            out += camera_findings(k, c, camera_cuts(c, looks, rate), rate)
            continue
        a, b = c["start"] / fps, (c["start"] + c["frames"]) / fps
        every = min(0.5, (b - a) / 4)
        if how == "x":
            rows = follow.subjects(str(video), a, b, every=every, region=region, cancel=cancel)
            hits = [(a + i * every, cut_side(row, check_vertical=check_v)) for i, row in enumerate(rows) if a + i * every < b]
        elif how == "follow":
            hits = followed_cut(c, fps, region, cancel)
        else:  # the part of the source shown, whose rows the crop or zoom trims
            hits = rows_cut(c, fps, every, how, cancel=cancel)
        found = cut_findings(k, hits, b, c.get("focus") == "follow", half, least=2 * every,
                             zooms=bool(c.get("zoom")), cropped=cropped, fit=c["fit"])
        if found and not of_screen(c["source"], (c["in"] + c["out"]) / 2, cancel):
            out += found
    return out[:12]


def cut_findings(k: int, hits: list[tuple[float, str | None]], end: float, follows: bool, half: str | None = None,
                 least: float = 1.0, zooms: bool = False, cropped: bool = False, fit: str = "crop") -> list[dict]:
    """Problems for video clip k, from (time, side the frame cuts the subject at, or None) samples ending at `end`,
    for each cut that lasts `least` seconds or more: two samples, since a subject walking out of a shot is brief.
    At a side, a clip with a fixed focus is told first to move it toward the cut side, then to follow the subject;
    a clip that follows, to be split where the subject moves with each part framed on its own. At the top or
    bottom, which following does not move, it is told to move its focus there, or zoom less in a clip that `zooms`.
    One crop of a split (`half`: top, bottom, left or right) is told to move its focus point. The whole picture on a
    background is last. A clip whose own filters crop its picture (`cropped`) is told to move that crop, or to leave
    the framing to "follow"."""
    out, run_start, side = [], None, None
    seam = {"left": "right", "right": "left", "top": "bottom", "bottom": "top"}.get(half)  # where it meets the other crop
    sides = set()
    for t, sd in hits + [(end, None)]:
        if sd:
            sides.add(sd)
            if run_start is None:
                run_start, side = t, sd
        elif run_start is not None:
            if t - run_start >= least - 1e-6:
                split_it = 'split it where the subject moves and frame each part with its own "focus"'
                if half:
                    fix = (f"move the {'first' if half in ('top', 'left') else 'second'} focus point toward the {side}, or "
                           "split the clip where the subject moves and give each part its own two points; one picture in "
                           'place of the split ("focus": [x, y]) is the last resort')
                else:
                    last = '; the whole picture on the clip\'s "background" ("fit": "pad") is the last resort'
                    if cropped:
                        follow_fix = ('give the clip "fit": "crop" with "focus": "follow"' if fit in ("pad", "blur")
                                      else 'let "follow" frame the clip' if follows else 'give the clip "focus": "follow"')
                        fix = (f'that clip\'s own "filters" crop its picture: move their crop toward the {side}, or take the '
                               'crop out of "filters" and ' + follow_fix)
                    elif side in ("top", "bottom"):
                        fix = (f'give that clip a "focus" [x, y] with y toward the {side} (y = 0 is the top)'
                               + (' or a smaller "zoom"' if zooms else "") + f", or {split_it}{last}")
                    elif follows:
                        fix = f"the clip already follows its subject, so {split_it}{last}"
                    else:
                        fix = f'move that clip\'s "focus" toward the {side}, give it "focus": "follow", or {split_it}{last}'
                edge = "seam" if side == seam else f"{side} edge"
                where = f"{'at the' if side in ('top', 'bottom') else 'on the'} {side}"
                if cropped and not half and fit in ("pad", "blur") and len(sides) > 1:
                    edge = " and ".join(sorted(sides)) + " edges"
                    where = "at multiple edges"
                    fix = ('widen the crop in that clip\'s "filters", or remove it and give the clip '
                           '"fit": "crop" with "focus": "follow"')
                out.append(finding(f"Subject is cut off {where}"
                                   + (f" of the {half} half" if half else ""),
                                   f"the subject{f' in the {half} half' if half else ''} is cut by the frame's {edge} at "
                                   f"{run_start:.1f}-{t:.1f} s: {fix}", run_start, t, kind="subject_cut", track=f"video clip {k}",
                                   side="edges" if where == "at multiple edges" else side, half=half))
            run_start = None
            sides.clear()
    return out
