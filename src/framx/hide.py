"""Faces and areas of a picture that nobody should see, under a strong blur. It is laid over the footage's own picture, before
a shot crops, zooms or fits it, so it stays on its subject in every cut and shape of the movie.

Apple Vision finds the faces on this Mac, in ten pictures a second. A face is followed from one to the next, also while it
turns away for a moment, and covered a little early and late. Tiny, blurred and turned faces can still be missed."""
from bisect import bisect_left, bisect_right
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import tempfile

import numpy as np

from . import footage, smooth, stabilize
from .media import check_cancel, compile_swift, ffmpeg, named, picture_input, piped, plays, probe, sdr
from .storage import cache_dir, read_json, write_json

RATE = 10        # pictures looked at in a second
CHUNK = 5        # s. What was found is kept for this much of a file at a time, for the next cut from it
LARGEST = 1920   # pixels on the long side of the pictures looked at
GAP = 10         # a face can stay unseen for this many looks and is still the same one
HOLD = 3         # and is covered for this many looks before the first and after the last
NEAR, FAR = 1.0, 2.0  # how far a face moves in its own widths, across a gap and from one look to the next
BLURS = 48, 24, 12, 6  # how often the reach of each blur fits along the short side of the picture, from fine to coarse
WIDEST = 6, 1    # and how often it may fit across a face and across an area. A larger one gets the next blur
MASK = 480       # pixels on the long side of the mask
CLOSE = 1e-3     # s
AGAIN = 2, 240   # pictures of a finished movie looked at in a second, and at most
BESIDE = 2       # s. Faces that still show this close to each other are told as one place


def read(value, what: str, still=False) -> dict | None:
    """What to hide in one picture: its faces, and areas as [x, y, width, height, first, last] in shares of the file's own
    picture and seconds of the file. None when it shows everything."""
    rows = [value] if isinstance(value, (str, dict)) or value and all(type(v) in (int, float) for v in value) else value or []
    faces, areas = False, []
    for row in rows:
        row = {"box": row} if isinstance(row, (list, tuple)) else row
        if row == "faces":
            faces = True
        elif isinstance(row, dict) and "box" in row and not set(row) - {"box", "in", "out"}:
            from .timeline import check_area, num
            check_area(row["box"], f"{what} hide")
            first, last = (num(row[key], f"{what} hide {key}", 0) if key in row else None for key in ("in", "out"))
            if still and (first, last) != (None, None):
                raise ValueError(f"{what}: a picture has no seconds. Leave out in and out of the area to hide.")
            if last is not None and last <= (first or 0):
                raise ValueError(f"{what}: the area to hide must end after it starts.")
            areas.append([*map(float, row["box"]), first, last])
        else:
            raise ValueError(f'{what}: hide takes "faces" and areas such as {{"box": [0.6, 0.05, 0.3, 0.08], "in": 3, "out": 8}}, '
                             "in shares of the file's own picture and seconds of the file.")
    return {"faces": faces, "areas": areas} if faces or areas else None


def on_screen(value) -> tuple[list, object]:
    """Tell apart what a change to a movie asks to hide: areas of its frame, as (box, start, end), and "faces" or [] for all of it."""
    from .timeline import check_area, num
    if value is None or value in ("faces", [], False):
        return [], value
    areas, rows = [], [value] if isinstance(value, dict) or isinstance(value, list) and all(type(v) in (int, float) for v in value) else value
    for row in rows if isinstance(rows, list) else [rows]:
        row = {"box": row} if isinstance(row, list) else row
        if row == "faces":
            continue
        if not isinstance(row, dict) or "box" not in row or set(row) - {"box", "start", "end"}:
            raise ValueError('hide takes "faces", areas such as {"box": [0.6, 0.05, 0.35, 0.06], "start": 3, "end": 8} in fractions of the '
                             "frame and seconds of the video you give, or [] to show everything again.")
        check_area(row["box"], "hide")
        start, end = num(row.get("start", 0), "hide start", 0), num(row["end"], "hide end", 0) if "end" in row else math.inf
        if end <= start:
            raise ValueError("The area to hide must end after it starts.")
        areas.append((row["box"], start, end))
    return areas, "faces" if "faces" in rows else None


def placed(saved: dict, areas: list, cancel=None) -> tuple[dict, list[str]]:
    """The edit of a `saved` movie with areas of its frame hidden as well, and what to look at in the result. Each area goes on the
    footage that shows there. It stays on it when a later edit cuts, crops or zooms the shot."""
    from . import captioning
    request, n = saved["request"], saved["timeline"]
    if any(len(n.get(track) or []) != len(request.get(track) or []) for track in ("video", "overlays")):
        raise ValueError("The saved record does not list the same shots and layers as its timeline.")
    look = captioning.caption_look(n)
    block = captioning.caption_box(n, look, look["rows"]) if saved.get("cues") or n.get("subtitles") else None
    shown, notes = {track: [None] * len(request.get(track) or []) for track in ("video", "overlays")}, []
    for box, start, end in areas:
        for track, i, area, moves in footage.under(n, box, start, end, block, cancel):
            now = shown[track][i] or n[track][i].get("hide") or {"faces": False, "areas": []}
            shown[track][i] = {**now, "areas": [*now["areas"], area]}
            if moves:
                notes.append(f"The picture moves under an area in {'video clip' if track == 'video' else 'overlay'} {i + 1}. The blur is on what "
                             "was in the box at first, so look at the result.")
    return changed(request, shown), notes


def asked(request: dict, value) -> dict:
    """An edit that hides every face from now on, or that shows everything again."""
    # Only a frame sequence stays as it was: framx does not look for faces there.
    keeps = lambda item: value and (item.get("hide") or "sequence" in item)
    items = {track: [{k: v for k, v in item.items() if k != "hide" or keeps(item)} for item in request[track]]
             for track in ("video", "overlays") if request.get(track)}
    return {**{k: v for k, v in request.items() if k != "hide"}, **items, **({"hide": "faces"} if value else {})}


def of(item: dict, everywhere: dict | None, what: str) -> dict | None:
    """What one shot or overlay hides: what it names itself, and its faces when the whole timeline hides them."""
    from .timeline import IMAGES
    if item.get("hide") in ([], False):
        return None
    file = str(item.get("source") or item.get("image") or "")
    own = read(item.get("hide"), what, still=file.lower().endswith(IMAGES) and not plays(file))
    if "sequence" in item and (own["faces"] if own else everywhere):
        raise ValueError(f'{what}: framx looks for faces in videos and pictures. In a frame sequence, give the areas to hide, or '
                         '"hide": [] to show all of it.')
    faces = bool(own and own["faces"] or everywhere and "sequence" not in item)
    return {"faces": faces, "areas": own["areas"] if own else []} if faces or own else None


def changed(request: dict, shown: dict) -> dict:
    """An edit in which some pictures hide something else. `shown` has {"faces": …, "areas": […]} for the shots and overlays that
    changed and None for the others. When every picture hides its faces the timeline says so once, which counts for later shots too."""
    everywhere, none = read(request.get("hide"), "timeline"), {"faces": False, "areas": []}
    tracks = {track: [(item, (now or of(item, everywhere, track) or none) if {"source", "image", "sequence"} & item.keys() else none)
                      for item, now in zip(request[track], rows or [None] * len(request[track]))]
              for track, rows in shown.items() if request.get(track)}
    faces = [now["faces"] for items in tracks.values() for item, now in items if "source" in item or "image" in item]
    every, out = bool(faces) and all(faces), {k: v for k, v in request.items() if k != "hide"}
    hiding = {item.get("source") or item.get("image") for items in tracks.values() for item, now in items if now["faces"] or now["areas"]}
    for track, items in tracks.items():
        out[track] = []
        for row, (item, now) in zip(shown[track] or [None] * len(items), items):
            if row is None and every == bool(everywhere):
                out[track].append(item)
                continue
            own = ["faces"] * (now["faces"] and not every) + [
                {"box": box, **{k: v for k, v in (("in", first), ("out", last)) if v is not None}} for *box, first, last in now["areas"]]
            shows = row is not None and not now["faces"] and (item.get("source") or item.get("image")) in hiding  # though another hides it
            out[track].append({**{k: v for k, v in item.items() if k != "hide"},
                               **({"hide": own} if own or shows or every and "sequence" in item else {})})
    return {**out, **({"hide": "faces"} if every else {})}


def as_text(item: dict) -> str:
    """What a shot or an overlay hides, to go after its name."""
    found = item.get("hide") or {"faces": False, "areas": []}
    count = len(found["areas"])
    what = ["faces"] * found["faces"] + [f"{count} area{'s' * (count > 1)}"] * bool(count)
    return f", {' and '.join(what)} blurred" if what else ""


def _look(path, start, length, cancel, rate=RATE) -> tuple[list, list]:
    """The faces in each look at a part of a file, and the seconds from its start when the shot changes."""
    info = probe(path, cancel=cancel)
    share = min(1, LARGEST / max(info["width"], info["height"]))
    w, h = (max(2, round(side * share / 2) * 2) for side in (info["width"], info["height"]))
    early = min(start, 2 / rate)  # a cut at the very start only shows beside the picture before it
    args, clock = picture_input(path, start - early, info)
    end = early + min(length, max(0, info["duration"] - start) + 1 / rate)
    graph = (f"[0:v:0]{clock},split[all][each];[all]fps={rate:g}:start_time=0:round=up,trim=duration={end:g},"
             f"scale={w}:{h}{sdr(info['hdr'])},format=bgra[looks];"
             f"[each]trim=duration={end:g},scale=320:-2,select='gt(scene,0.3)',metadata=print:file=cuts.txt,nullsink")
    helper = compile_swift("faces.swift", "faces", 'hide "faces"', cancel=cancel)
    with tempfile.TemporaryDirectory() as tmp:
        found, (unread,), said = piped(
            [ffmpeg(), "-v", "error", "-nostdin", *args, "-filter_complex", graph, "-map", "[looks]", "-f", "rawvideo", "-"],
            [helper, str(w), str(h)], cancel=cancel, cwd=tmp)
        rows = [json.loads(line) for line in found.stdout.splitlines()][round(early * rate):]
        if found.returncode or unread or not (rows or start):
            raise RuntimeError(f"framx could not look for faces in {Path(path).name}. {said[-300:]}")
        listing = Path(tmp) / "cuts.txt"
        cuts = [float(t) - early for t in re.findall(r"pts_time:([\d.]+)", listing.read_text())] if listing.exists() else []
    # The last picture stays when the sound goes on, also for longer than this part.
    rows = rows or _look(path, max(0, start - CHUNK), CHUNK, cancel, rate)[0][-1:]
    rows += [rows[-1]] * (round(length * rate) - len(rows))
    return rows, [t for t in cuts if t > -CLOSE]


def _chunks(path, start, end) -> range:
    """The parts of a file looked at for its moments from start to end, and a little more, so that a moment is covered alike in
    every cut."""
    beside, last = (GAP + HOLD) / RATE, max(0, probe(path)["duration"] - CLOSE)
    first, stop = (int(min(max(0, at), last) // CHUNK) for at in (start - beside, end + beside))
    return range(first, stop + 1)


def _looks(path, start, end, cancel=None, seen=lambda: None) -> tuple[int, list, list]:
    """The number of the first look, the faces in each look from there on, and the seconds of the file when its shot changes.
    `seen` is called after each part of the file."""
    st = Path(path).stat()
    folder = cache_dir() / "hide" / hashlib.sha1(f"{path}|{st.st_size}|{st.st_mtime_ns}|1".encode()).hexdigest()[:16]
    chunks = _chunks(path, start, end)
    first, parts = chunks[0], [read_json(folder / f"{i}.json") for i in chunks]
    for k, part in enumerate(parts):
        if not part:  # a minute of the file at a time
            missing = next((i for i, other in enumerate(parts[k:k+60//CHUNK]) if other), len(parts[k:k+60//CHUNK]))
            rows, cuts = _look(path, (first + k) * CHUNK, missing * CHUNK, cancel)
            for i in range(missing):
                parts[k + i] = {"faces": rows[i * CHUNK * RATE:(i + 1) * CHUNK * RATE],
                                "cuts": [round((first + k) * CHUNK + t, 3) for t in cuts if i * CHUNK <= t + CLOSE < (i + 1) * CHUNK]}
                write_json(folder / f"{first+k+i}.json", parts[k + i], compact=True)
        seen()
    return first * CHUNK * RATE, [row for part in parts for row in part["faces"]], [t for part in parts for t in part["cuts"]]


def _follow(rows, shots) -> list[list]:
    """Each face from look to look, as (look, box). The closest pairs go first. A face is expected where it was or where its
    last move takes it, so that a fast pan does not lose it. Nobody crosses into another shot."""
    going, done = [], []
    middle = lambda boxes: boxes[..., :2] + boxes[..., 2:] / 2
    for i, boxes in enumerate(rows):
        boxes, taken = np.array(boxes, float).reshape(-1, 4), set()
        on = [i - track[-1][0] <= GAP and shots[track[-1][0]] == shots[i] for track in going]
        done += [track for track, here in zip(going, on) if not here]
        going = [track for track, here in zip(going, on) if here]
        if going and len(boxes):
            last, ago = np.array([track[-1][1] for track in going]), np.array([i - track[-1][0] for track in going])
            move = np.array([(middle(track[-1][1]) - middle(track[-2][1])) / (track[-1][0] - track[-2][0]) if len(track) > 1 else (0, 0)
                             for track in going]) * np.minimum(ago, 3)[:, None]
            size = (last[:, None, 2:] + boxes[None, :, 2:]) / 2
            apart = np.minimum(*((np.abs(middle(last)[:, None] + way[:, None] - middle(boxes)[None]) / size).max(2) for way in (0 * move, move)))
            grown = boxes[None, :, 2] / last[:, None, 2]
            apart[(grown < .5) | (grown > 2) | (apart > np.where(ago == 1, FAR, NEAR)[:, None])] = np.inf
            for a, b in zip(*np.unravel_index(np.argsort(apart, axis=None), apart.shape)):
                if np.isfinite(apart[a, b]) and going[a][-1][0] < i and b not in taken:
                    going[a].append((i, boxes[b]))
                    taken.add(b)
        going += [[(i, box)] for k, box in enumerate(boxes) if k not in taken]
    return done + going


def faces(path, start: float, end: float, cancel=None) -> list[tuple]:
    """The faces in video[start:end] as (first, last, times, edges): the seconds of the file between which each is covered,
    and the left, top, right and bottom edge around it at some of these times, wide enough for its moves in between."""
    zero, rows, cuts = _looks(path, start, end, cancel)
    tracks = _follow(rows, [bisect_right(cuts, (zero + i) / RATE + CLOSE) for i in range(len(rows))])
    out = []
    for track in tracks:
        at, boxes = [zero + i for i, _ in track], np.array([box for _, box in track])
        spare = HOLD if len(track) > 1 else 1  # a face seen once is often none
        looks = np.arange(at[0] - spare, at[-1] + spare + 1)
        edges = np.stack([np.interp(looks, at, edge) for edge in (*boxes[:, :2].T, *(boxes[:, :2] + boxes[:, 2:]).T)])
        beside = lambda x: np.stack([x[:, k:x.shape[1] - 2 + k] for k in range(3)])  # each look with the ones before and after it
        wide = beside(np.pad(edges, ((0, 0), (2, 2)), mode="edge"))
        edges = beside(np.concatenate([wide.min(0)[:2], wide.max(0)[2:]])).mean(0)
        a, b = bisect_right(cuts, at[0] / RATE + CLOSE), bisect_left(cuts, at[-1] / RATE + CLOSE)
        first, last = max([looks[0] / RATE, *cuts[max(0, a - 1):a]]), min([looks[-1] / RATE, *cuts[b:b + 1]])
        if first < end + CLOSE and last > start - CLOSE:
            out.append((first, last, looks / RATE, edges))
    return out


def _faceless(item) -> bool:
    return bool((item.get("hide") or {}).get("faces"))


def _shown(n) -> list[tuple]:
    """The shots and overlays of a timeline that show a video or a picture, as (name, track, index, item, file, start, end). The last
    two are the seconds of the file that show."""
    out = []
    for name, track in (("video clip", "video"), ("overlay", "overlays")):
        for k, c in enumerate(n.get(track) or []):  # an old edit may have been saved without them
            if c["kind"] not in ("clip", "freeze", "image", "media") or "sequence" in c:
                continue
            path = footage.file_of(c)
            whole = probe(path)["duration"]
            if c["kind"] == "clip":
                part = c["in"], c["out"]
            elif c["kind"] == "freeze":
                part = c["at"], c["at"]
            elif c["kind"] == "image" or c["still"]:
                part = 0, whole
            else:
                part = c["in"], whole if c.get("loop") else min(whole, c["in"] + (c["end"] - c["start"]) * c.get("speed", 1))
            out.append((f"{name} {k + 1}", track, k, c, path, *part))
    return out


def _parts(n) -> list[tuple]:
    """What a timeline shows with hidden faces, as (name, file, start, end) for each shot and overlay."""
    return [(name, path, start, end) for name, _, _, c, path, start, end in _shown(n) if _faceless(c)]


def share(tl: dict, n: dict):
    """What one shot or overlay hides in some seconds of a file, hide in every other that shows them, such as a frame held from the
    shot. One with a `hide` of its own decides for itself. This changes `n`, which plays the edit `tl`."""
    from .timeline import HELD
    rows = [(tl[track][k].get("hide"), c, *part) for _, track, k, c, *part in _shown(n)] if any(
        item.get("hide") for track in ("video", "overlays") for item in tl.get(track) or []) else []
    for own, c, path, start, end in rows:
        beside, edge = (HELD, CLOSE) if start == end else (0, -CLOSE)
        faces, areas = bool(c.get("hide")), []
        for theirs, other, file, a, b in rows if own is None else ():
            meets = lambda first=None, last=None: ((a - beside if first is None else first) < end + edge
                                                   and (b + beside if last is None else last) > start - edge)
            if theirs and file == path:
                faces = faces or other["hide"]["faces"] and meets()
                areas += [area for area in other["hide"]["areas"] if meets(*area[4:]) and area not in areas]
        if own is None and (faces or areas):
            c["hide"] = {"faces": faces, "areas": areas}


def settled(tl: dict, n: dict) -> dict:
    """The edit with what its shots and overlays hide only because others do (share) as their own, so that it stays when those go."""
    everywhere = read(tl.get("hide"), "timeline")
    rows = {track: [c["hide"] if item.get("hide") is None and c.get("hide") not in (None, everywhere) else None
                    for item, c in zip(tl.get(track) or [], n[track])] for track in ("video", "overlays")}
    return changed(tl, rows) if any(map(any, rows.values())) else tl


def elsewhere(tl: dict, n: dict, before: dict | None = None) -> list[str]:
    """Where an edit shows other seconds of a file in which it hides an area, and hides none. What the record `before` had is not
    named again."""
    def bare(tl, n):
        rows = [(name, path, round(start, 1), round(end, 1), (c.get("hide") or {}).get("areas"), tl[track][k].get("hide"))
                for name, track, k, c, path, start, end in _shown(n) if k < len(tl.get(track) or [])]
        hiding = {path: name for name, path, _, _, areas, _ in reversed(rows) if areas}
        return {(path, *part): (name, hiding[path]) for name, path, *part, areas, own in rows if path in hiding and not areas and own is None}
    known, told = bare(*((before or {}).get(key) or {} for key in ("request", "timeline"))), {}
    for (path, *part), (name, hiding) in bare(tl, n).items():
        if (path, *part) not in known:
            told.setdefault((path, hiding), []).append(name)
    several = lambda names: ", ".join(names) if len(names) < 4 else f"{len(names)} other clips"
    return [f"{several(names)} show{'s' * (len(names) == 1)} another part of {Path(path).name} with no area blurred. Check that what "
            f"{hiding} hides does not show there." for (path, hiding), names in told.items()]


def find(n, report=lambda share: None, cancel=None) -> bool:
    """Look for the faces a timeline hides before its render needs them. `report` takes the share done. Whether it hides any."""
    parts, done = _parts(n), 0
    total = sum(len(_chunks(path, start, end)) for _, path, start, end in parts)

    def seen():
        nonlocal done
        done += 1
        report(done / total)
    for _, path, start, end in parts:
        _looks(path, start, end, cancel, seen)
    return bool(parts)


def told(n, before=None, cancel=None) -> list[str]:
    """In which shots and overlays faces are hidden and in which none was found, unless the edit `before` hid them in the same
    files."""
    parts, known = _parts(n), {path for _, path, *_ in _parts(before)} if before else ()
    if all(path in known for _, path, *_ in parts):
        return []
    found = [bool(faces(path, start, end, cancel)) for _, path, start, end in parts]
    names = lambda which: ", ".join(name for (name, *_), hit in zip(parts, found) if hit == which)
    return ([f"Faces are blurred in {names(True)}. Tiny, blurred or turned faces can be missed, so look through the movie "
             "before it is shared."] if any(found) else []) + ([f"No face was found in {names(False)}."] if not all(found) else [])


def left(movie, n, checked=(), cancel=None) -> list[tuple]:
    """When a finished movie still shows a face while everything in the frame hides them, as (start, end) in seconds.
    `checked` are frames that were looked at in an earlier movie."""
    fps, look = float(Fraction(n["fps"])), np.zeros(n["frames"], bool)
    shown = [(c["start"], c["start"] + c["frames"], c) for c in n["video"]] \
        + [(int(o["start"] * fps), math.ceil(o["end"] * fps), o) for o in n["overlays"]]
    for first, end, item in shown:
        look[first:end] |= _faceless(item)
    for first, end in [*checked, *((first, end) for first, end, item in shown
                                   if not _faceless(item) and item["kind"] not in ("title", "color", "text", "waveform"))]:
        look[first:end] = False
    if not look.any():
        return []
    rate = min(AGAIN[0], AGAIN[1] * fps / n["frames"])
    first, last = (int(k / fps * rate) for k in np.flatnonzero(look)[[0, -1]])
    rows, _ = _look(movie, first / rate, (last + 1 - first) / rate, cancel, rate)
    out = []
    for i, found in enumerate(rows, first):
        if found and look[min(len(look) - 1, int(i / rate * fps + CLOSE))]:
            at, end = i / rate, min(n["frames"] / fps, (i + 1) / rate)
            if out and at - out[-1][1] <= BESIDE:
                at = out.pop()[0]
            out.append((at, end))
    return out


def _shapes(c, path, info, fps, count, cancel, course=None) -> list[tuple]:
    """What to cover on each frame, as (whether it is a face, left, top, right, bottom). With the `course` of a steadied shot, where
    that lies once its picture has moved."""
    if c.get("smooth"):  # a frame between two recorded pictures shows something of both
        times, due = smooth.moments(c, fps, count, cancel)
    else:
        times = footage.moments(c, path, info, float(fps), count)
        due = times + (abs(float(times[1] - times[0])) / 2 if len(times) > 1 else 0)  # a frame can show what is due half a frame later
    out = [() for _ in times]
    whole = footage.length(c, info)  # an overlay that goes on longer holds the last picture
    times, due = np.minimum(times, whole), np.minimum(due, whole)
    found = faces(path, float(times.min()), float(due.max()), cancel) if c["hide"]["faces"] else []
    for first, last, at, edges in found:
        on = np.flatnonzero((due > first - CLOSE) & (due < last + CLOSE))
        middle = due[on] - .5 / (info["fps"] or 30)
        for k, box in zip(on, np.stack([np.interp(middle, at, edge) for edge in edges], 1).tolist()):
            out[k] += (True, *box),
    for x, y, w, h, first, last in c["hide"]["areas"]:
        stop = np.inf if last is None or last > whole - CLOSE else last
        for k in np.flatnonzero((due > (first or 0) - CLOSE) & (times < stop - CLOSE)):
            out[k] += (False, x, y, x + w, y + h),
    if course:
        out = [tuple((face, *stabilize.carried(course, box, a - CLOSE, b + CLOSE)) for face, *box in row) for row, a, b in zip(out, times, due)]
    return out


def _strength(shape, w, h, k) -> float:
    """How much of the k-th blur suits a face or an area, from 0 to 1. A finer one could still show who a large face is, and a
    coarser one makes a small face a grey patch. Between two sizes, one fades into the other."""
    face, left, top, right, bottom = shape
    across = (max if face else min)((right - left) * w, (bottom - top) * h) / min(w, h)
    large = lambda blur: min(1, max(0, across * blur - WIDEST[not face] + 1))  # for this blur
    if k + 1 < len(BLURS) and large(BLURS[k]) == 1:
        return 0
    return large(BLURS[k - 1]) if k else 1


def _drawn(shapes, w, h, k) -> np.ndarray:
    """A picture that is white over what gets the k-th blur: ovals around faces with a soft edge, and areas."""
    out = np.zeros((h, w), np.uint8)
    for shape in shapes:
        full, (face, left, top, right, bottom) = 255 * _strength(shape, w, h, k), shape
        left, top, right, bottom = left * w, top * h, right * w, bottom * h
        if face:
            cx, cy, rx, ry = (left + right) / 2, (top + bottom) / 2, .75 * (right - left) + 1, .85 * (bottom - top) + 1
            left, top, right, bottom = cx - 1.2 * rx, cy - 1.2 * ry, cx + 1.2 * rx, cy + 1.2 * ry
        # A pixel more on each side, since the enlarged mask is blended with what is beside it.
        x0, x1, y0, y1 = max(0, int(left) - 1), min(w, int(right) + 2), max(0, int(top) - 1), min(h, int(bottom) + 2)
        if not full or x0 >= x1 or y0 >= y1:
            continue
        if face:
            far = ((np.arange(x0, x1) + .5 - cx) / rx) ** 2 + (((np.arange(y0, y1) + .5 - cy) / ry) ** 2)[:, None]
            full = np.clip((1.44 - far) / .44, 0, 1) * full
        out[y0:y1, x0:x1] = np.maximum(out[y0:y1, x0:x1], full)
    return out


def _write(rows, w, h, k, rate, target, cancel):
    """Keep the masks of the k-th blur as a lossless movie."""
    with tempfile.TemporaryFile() as log, subprocess.Popen(
            [ffmpeg(), "-v", "error", "-nostdin", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{w}x{h}", "-framerate", str(rate), "-i", "-",
             "-c:v", "libx264", "-preset", "ultrafast", "-qp", "0", "-threads", "2", str(target)], stdin=subprocess.PIPE, stderr=log) as writer:
        try:
            last = None
            for row in rows:
                check_cancel(cancel)
                if row != last:
                    last, mask = row, _drawn(row, w, h, k).tobytes()
                writer.stdin.write(mask)
            writer.stdin.close()
        except BrokenPipeError:
            pass
        except BaseException:
            writer.kill()
            raise
        if writer.wait():
            log.seek(0)
            raise RuntimeError("framx could not draw what to hide. " + log.read().decode(errors="replace")[-300:])


def cover(parts: list, picture: str, c: dict, fps, count: int, folder: Path, tag: str, cancel=None, course=None) -> str:
    """Blur what a shot or an overlay hides, on the first `count` frames it shows. `picture` is what FFmpeg reads it with,
    one picture per frame, steadied along `course` if there is one. Each mask is a small movie, or one picture when nothing
    moves. Returns the filters to go on with."""
    path = footage.file_of(c)
    info = probe(path, cancel=cancel)
    rows = _shapes(c, path, info, fps, count, cancel, course)
    if course:
        info = {**info, "matrix": course.matrix}
    if all(row == rows[0] for row in rows):
        rows = rows[:1]
    share = min(1, MASK / max(info["width"], info["height"]))
    w, h = (max(2, round(side * share / 2) * 2) for side in (info["width"], info["height"]))
    size, clock = f"{info['width']}:{info['height']}", f"settb={fps.denominator}/{fps.numerator},setpts=N"
    picture += f"{clock}{named(info) or ',format=' + ('gbrap' if info['alpha'] else 'gbrp')},"
    for k, blur in enumerate(BLURS):
        if not any(_strength(shape, w, h, k) for row in rows for shape in row):
            continue
        t, target = f"{tag}hide{blur}", folder / f"{tag}hide{blur}.mp4"
        _write(rows, w, h, k, fps, target, cancel)
        # Every plane takes the mask, and the picture is not converted: outside the mask it keeps its values.
        planes = f"split=3[{t}y][{t}u][{t}v];[{t}y][{t}u][{t}v]mergeplanes=0x001020:yuv444p,setparams=colorspace={info['matrix']}:range=tv," \
            if info.get("matrix") else ""
        sigma = 320 / info["width"] * min(info["width"], info["height"]) / blur
        parts += [f"{picture}split[{t}all][{t}near]",
                  f"[{t}near]scale=320:-2:flags=area,gblur=sigma={sigma:.3f},scale={size}:flags=bilinear[{t}soft]",
                  f"movie={target.name},{clock},format=gray,{planes}scale={size}:flags=bilinear[{t}mask]"]
        picture = f"[{t}all][{t}soft][{t}mask]maskedmerge=planes=7,{clock},"
    return picture
