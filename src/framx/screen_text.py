"""Text that is already in the footage, such as a name plate or burned-in subtitles, and where captions go to leave it readable."""
import hashlib
import json
import math
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from . import captioning, edit, footage, media, timeline
from .storage import cache_dir, write_json

BLOCK = 2     # seconds of a video that are read and kept together
GROUP = 20    # seconds of footage, from one shot or several, that are read in one go
WHOLE = 0, 1  # the picture from top to bottom
LOWER = .5, 1  # and its lower half, where name plates stand
STEP = 28     # of 255 levels between neighbouring pixels: the edge of a letter
GAP = .02     # of the frame's height, between a caption and what it keeps clear of
APART = 3     # seconds. Captions that cover text and are closer together than this move as one, with those between them
HIGHEST = .4  # of the frame's height: a caption over a line of text starts no higher. The top of the frame is another place
LOWEST = .95  # where captions can end when they go below a line of text
PLATE = .12   # of the picture's height: how high a line of a name plate is at most


# --- what the footage shows ---

def _looks(path, start, end, folder, cancel) -> tuple[list, list, np.ndarray]:
    """Two pictures of every second of a stretch: their times, their files and the _edges in them. Only its keyframes where they are
    about a second apart, since those take a fraction of the time."""
    info, keys, planes = media.probe(path, cancel=cancel), media.keyframes(path), media.av1_planes(path)
    end = min(end, info["duration"] or end)
    quick = keys is not None and np.diff([start, *keys[(keys > start) & (keys < end)], end]).max() <= 1.2
    w, h = (max(4, round(240 * side / max(info["width"], info["height"])) * 4) for side in (info["width"], info["height"]))
    folder.mkdir()
    r = media.capture([media.ffmpeg(), "-v", "error", "-nostdin", *(["-skip_frame", "nokey"] if quick else []),
                       "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", *(media.SOFTWARE if planes else []),
                       *media.video_input(path, info), "-an", "-filter_complex",
                       f"[0:v:0]select='isnan(prev_selected_t)+gte(t-prev_selected_t,.45)',settb=1/1000,scale={w}:{h}{media.sdr(info['hdr'])},"
                       f"split[a][b];[a]format=yuvj420p[read];[b]scale={w // 2}:{h // 2}:flags=area,format=gray[small]",
                       "-map", "[read]", "-fps_mode", "passthrough", "-enc_time_base", "1/1000", "-frame_pts", "1", "-q:v", "4",
                       f"{folder}/%d.jpg", "-map", "[small]", "-fps_mode", "passthrough", "-f", "rawvideo", "-"], cancel=cancel)
    if r.returncode:
        raise RuntimeError(f"ffmpeg could not read {path.name}: {r.stderr.decode(errors='replace')[-300:]}")
    files = sorted(folder.glob("[!.]*.jpg"), key=lambda file: int(file.stem))
    return [start + int(file.stem) / 1000 for file in files], files, _edges(np.frombuffer(r.stdout, np.uint8).reshape(-1, h // 2, w // 2))


def _edges(gray) -> np.ndarray:
    """Where pictures get brighter or darker to the right and below, as bits: what letters are made of."""
    gray = gray.astype(np.int16)
    right, below = np.diff(gray, axis=2, append=gray[:, :, -1:]), np.diff(gray, axis=1, append=gray[:, -1:])
    return np.packbits([right > STEP, right < -STEP, below > STEP, below < -STEP], axis=0)[0]


def _moments(edges, times, part, done) -> list[int]:
    """The looks that are worth reading, a second apart or more: in this part of the picture something new stands still, as dense as
    letters. `done` have been read."""
    if len(edges) == 1:
        return [] if done else [0]
    top, bottom = (round(side * edges.shape[1]) for side in part)
    edges = edges[:, min(top, edges.shape[1] - 10):max(bottom, 10)]
    out, known, last = [], np.zeros_like(edges[0]), -1
    for k in range(1, len(edges)):
        still = edges[k] & edges[k - 1]
        sums = np.pad(np.cumsum(np.cumsum((still & ~known) > 0, 0), 1), ((1, 0), (1, 0)))
        if k not in done and (sums[10:, 40:] - sums[:-10, 40:] - sums[10:, :-40] + sums[:-10, :-40]).max() <= 100:  # a quarter of 40 by 10 pixels
            known = known & (edges[k] | edges[k - 1])
        elif k in done or last < 0 or times[k] - times[last] > .9:
            known, last = still, k
            out += [k] * (k not in done)
    return out


def _find(what, files, cancel) -> list[list]:
    """The boxes of the text or the faces in each picture."""
    if not files:
        return []
    helper = media.compile_swift("titles.swift", "titles", "keeping captions clear of text in the picture", cancel=cancel)
    r = media.capture([helper, f"--{what}"], input="\n".join(map(str, files)), cancel=cancel, text=True)
    rows = [json.loads(line) for line in r.stdout.splitlines()]
    if r.returncode or len(rows) != len(files):
        raise RuntimeError(f"Apple Vision could not read the pictures: {r.stderr[-300:]}")
    return rows


def _standing(edges, k, box) -> list[tuple]:
    """The first and the last look that have a line of text found in look k. None when it moves."""
    _, h, w = edges.shape
    part = np.s_[int(box[1] * h):math.ceil(box[3] * h), int(box[0] * w):math.ceil(box[2] * w)]
    here = edges[:, *part] & edges[k][part] & edges[max(0, k - 1)][part]  # what it has in common with each look
    share = np.count_nonzero(here, axis=(1, 2)) / max(1, np.count_nonzero(edges[k][part]))
    gone = np.flatnonzero(share < .5 * share[k])
    return [(max(gone[gone < k], default=-1) + 1, min(gone[gone > k], default=len(edges)) - 1, box)] if share[k] >= .4 else []


def plate(line) -> bool:
    """Whether a line that seen gives is part of a name plate, or of another caption that was put on the footage: level, not large, and
    in the lower half of the picture. A sign there that looks so is rare."""
    top, bottom, level = line[2][1], line[2][3], line[5]
    return level and top + bottom >= 1 and bottom - top <= PLATE


def _same(one, other) -> bool:
    """Whether two boxes are around the same line."""
    across, down = min(one[2], other[2]) - max(one[0], other[0]), min(one[3], other[3]) - max(one[1], other[1])
    both = max(0, across) * max(0, down)
    return both > .5 * ((one[2] - one[0]) * (one[3] - one[1]) + (other[2] - other[0]) * (other[3] - other[1]) - both)


def _read(jobs, cancel) -> list[tuple]:
    """What stretches of videos show, each (path, start, end, part): the lines of text that stand still, as [from, to, box, first,
    last, level], and the faces, as [seconds, box]. Boxes are (left, top, right, bottom) in shares of the picture. The line was seen
    from `first` to `last`, and can have stood there from `from` to `to`. Titles stand still, and signs do when the camera does. Text
    that was put on the footage is `level` too, and sure to be text. While no text shows in `part`, from top to bottom, text elsewhere
    can be missing, and faces are. The last value says which part is complete."""
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(3) as pool:
        looks = list(pool.map(lambda i: _looks(*jobs[i][:3], Path(folder) / str(i), cancel), range(len(jobs))))
        parts, lines, done, left = [job[3] for job in jobs], [[] for _ in jobs], [[] for _ in jobs], range(len(jobs))
        while left:
            asked = [(i, k) for i in left for times, _, edges in [looks[i]] if times for k in _moments(edges, times, parts[i], done[i])]
            for (i, k), boxes in zip(asked, _find("text", [looks[i][1][k] for i, k in asked], cancel)):
                done[i].append(k)
                for x, y, w, h, level in boxes:
                    box = max(0, x), max(0, y), min(1, x + w), min(1, y + h)
                    if .018 <= h <= .45 and w >= .06 and not any(a <= k <= b and _same(box, other) for a, b, other, _ in lines[i]):
                        lines[i] += [(*stands, bool(level)) for stands in _standing(looks[i][2], k, box)]
            left = [i for i in left if parts[i] != WHOLE and any(box[1] < parts[i][1] and box[3] > parts[i][0] for _, _, box, _ in lines[i])]
            for i in left:
                parts[i] = WHOLE
        shown = [(i, k) for i, (times, *_) in enumerate(looks) if lines[i] and parts[i] == WHOLE for k in range(len(times))]
        faces = [[] for _ in jobs]
        for (i, k), boxes in zip(shown, _find("faces", [looks[i][1][k] for i, k in shown], cancel)):
            faces[i] += [[looks[i][0][k], (x, y, x + w, y + h)] for x, y, w, h in boxes]
    out = []
    for i, (_, start, end, _) in enumerate(jobs):
        around = [start, *looks[i][0], end]  # a line can come and go at any moment between two looks
        out.append(([[around[a], around[b + 2], box, around[a + 1], around[b + 1], level] for a, b, box, level in lines[i]], faces[i], parts[i]))
    return out


def seen(wanted, cancel=None, report=lambda share: None) -> list[tuple[list, list]]:
    """The lines and faces that _read finds in stretches of videos and in pictures, each (path, start, end, part). Every two seconds of
    a file are read once and kept."""
    files, stretches = {}, []
    for path, start, end, part in wanted:
        if (path := Path(path).expanduser().resolve()) not in files:
            stat = path.stat()
            store = cache_dir() / "text" / (hashlib.sha1(f"3|{path}|{stat.st_size}|{stat.st_mtime_ns}".encode()).hexdigest()[:16] + ".json")
            try:
                kept = {int(k): block for k, block in json.loads(store.read_text()).items()}
            except (OSError, ValueError):
                kept = {}
            files[path] = store, kept, {}
        _, kept, need = files[path]
        blocks = range(int(max(0, start) // BLOCK), math.ceil(min(end, media.probe(path, cancel=cancel)["duration"] or BLOCK) / BLOCK))
        stretches.append((kept, blocks, start, end))
        for k in blocks:
            had = kept[k]["part"] if k in kept else part  # what another frame shape needed
            if k not in kept or had[0] > part[0] or had[1] < part[1]:
                tops, bottoms = zip(part, had, need.get(k, part))
                need[k] = min(tops), max(bottoms)
    groups = []
    for path, (_, _, need) in files.items():
        run = None
        for k in sorted(need):
            if run and run[2] == k * BLOCK < run[1] + GROUP:
                run[2:] = (k + 1) * BLOCK, (min(run[3][0], need[k][0]), max(run[3][1], need[k][1]))
                continue
            run = [path, k * BLOCK, (k + 1) * BLOCK, need[k]]
            if groups and sum(b - a for _, a, b, _ in groups[-1]) < GROUP:
                groups[-1].append(run)
            else:
                groups.append([run])
    with ThreadPoolExecutor(3) as pool:  # some groups are read while others are decoded
        for count, (group, found) in enumerate(zip(groups, pool.map(lambda group: _read(group, cancel), groups)), 1):
            for (path, start, end, _), (lines, faces, part) in zip(group, found):
                store, kept, _ = files[path]
                for a in range(start, end, BLOCK):
                    b = a + BLOCK
                    kept[a // BLOCK] = {"part": part, "lines": [[max(a, s), min(b, e), *rest] for s, e, *rest in lines if s < b and e > a],
                                        "faces": [[t, box] for t, box in faces if a <= t < b]}
                write_json(store, kept, compact=True)
            report(count / len(groups))
    out = []
    for kept, blocks, start, end in stretches:
        lines, ends = [], {}
        for s, e, box, first, last, level in (line for k in blocks for line in kept[k]["lines"]):  # one line again where a block ends
            if row := next((row for row in ends.get(s, []) if _same(row[2], box)), None):
                row[1], row[4], row[5] = e, last, row[5] or level
            else:
                lines.append(row := [s, e, box, first, last, level])
            ends.setdefault(e, []).append(row)
        out.append(([row for row in lines if row[0] < end and row[1] > start],
                    [face for k in blocks for face in kept[k]["faces"] if start - .5 <= face[0] <= end + .5]))
    return out


def plates(path, start, end, cancel=None) -> list[tuple]:
    """The lines of name plates, and of other captions that were put on the footage, in a stretch of a video: (from, to, left, right)."""
    [(lines, _)] = seen([(path, start, end, LOWER)], cancel)
    return [(line[0], line[1], line[2][0], line[2][2]) for line in lines
            if plate(line) and line[3] < end - .01 and line[4] > start + .01]  # and not just in the shot before or after


# --- where it shows in a movie ---

def _in_frame(n, spans, block, band=None, cancel=None, report=lambda share: None) -> tuple[list, list]:
    """The lines of text and the faces that a movie's pictures show at these times, as [start, end, box] in seconds and pixels. With
    `band`, from one height to another in the frame, only the text there is needed."""
    def rects(c, a, frames):
        """Where the whole picture and its visible part are at the start, in the middle and at the end of these frames of a shot, which
        can move or zoom."""
        return [footage.placement(c, n, int(k), a, block, cancel) for k in sorted({frames[0], frames[len(frames) // 2], frames[-1]})]
    fps, shots, wanted, texts, faces, covers = timeline.rate(n), [], [], [], [], []
    rows = [(c, c["start"], c["start"] + c["frames"]) for c in n["video"]]
    rows += [(o, *timeline.overlay_frames(o, fps)) for o in sorted(n["overlays"], key=lambda o: bool(o.get("above_captions")))]
    for c, a, b in reversed(rows):  # from the top
        if c["kind"] not in ("clip", "freeze", "image", "media") or "sequence" in c:
            continue
        now = np.arange(a, b) / float(fps)
        on = np.flatnonzero(np.any([(now >= s) & (now < e) for s, e in spans], axis=0))
        path = footage.file_of(c)
        info = media.probe(path, cancel=cancel)
        if not len(on) or min(info["width"], info["height"]) < 240 or footage._unclear(c, n):  # too small to read, or somewhere else
            continue
        part = WHOLE
        if band:  # the rows of the file that show there, and one of text around them
            meet = [[(y - whole[1]) / (whole[3] - whole[1]) for y in band] for whole, shown in rects(c, a, on) if shown[1] < band[1] and shown[3] > band[0]]
            if not meet:
                continue
            part = max(0, min(top for top, _ in meet) - .03), min(1, max(bottom for _, bottom in meet) + .03)
        at = np.broadcast_to(footage.moments(c, path, info, float(fps), b - a), b - a)
        shots.append((c, a, now, on, at))
        wanted.append((path, float(at[on].min()), float(at[on].max()) + .01, part))
    for (c, a, now, on, at), (lines, looks) in zip(shots, seen(wanted, cancel, report)):
        for found, known in ((texts, lines), (faces, [[t - .3, t + .3, box] for t, box in looks])):
            for s, e, box, *_ in known:
                if not len(here := on[(at[on] >= s) & (at[on] <= e)]):
                    continue
                boxes = []
                for whole, shown in rects(c, a, here):
                    edges = [whole[j % 2] + box[j] * (whole[j % 2 + 2] - whole[j % 2]) for j in range(4)]
                    boxes.append((*map(max, edges[:2], shown[:2]), *map(min, edges[2:], shown[2:])))
                left, top, right, bottom = where = [side(edge) for side, edge in zip((min, min, max, max), zip(*boxes))]
                start, end = float(now[here[0]]), float(now[here[-1]] + 1 / fps)
                hidden = any(s <= start and end <= e and x0 <= (left + right) / 2 <= x1 and y0 <= (top + bottom) / 2 <= y1
                             for s, e, (x0, y0, x1, y1) in covers)
                if min(right - left, bottom - top) > 4 and not hidden:
                    found.append([start, end, where])
        if c["kind"] == "media" and "move" not in c and footage._opaque(c):
            covers.append((float(now[0]), float(now[-1] + 1 / fps), rects(c, a, [0])[0][1]))
    return texts, faces


# --- where the captions go ---

def _captions(n, cues, look) -> list[dict]:
    """The captions with the room their letters take: start, end, height as a share of the frame's, and width in pixels. Lines that
    are up together count as one."""
    room = n["size"][0] - look["left"] - look["right"]
    whole, out = look.get("preset") in ("word-pop", "bilingual-stack"), []
    for start, end, text in sorted([*cues, *([] if timeline.by_word(n) else n["subtitles"])], key=lambda line: (line[0], line[1])):
        lines = edit.written_lines(text, look["max_chars"], look["keywords"]) if isinstance(text, str) else \
            [edit.join(word[2] for word in row) for row in text]
        wide = [edit.width(line) * look["size"] * look["per"] for line in lines]
        line = {"start": start, "end": end, "rows": sum(max(1, math.ceil(x / room)) for x in wide), "wide": min(room, max(wide, default=0))}
        if whole:
            line.update(rows=look["rows"], wide=room)
        if out and start < out[-1]["end"] - .001:
            last = out[-1]
            last.update(end=max(last["end"], end), wide=max(last["wide"], line["wide"]), rows=look["rows"] if whole else last["rows"] + line["rows"])
        else:
            out.append(line)
    for line in out:
        line["high"] = look["size"] * line["rows"] / n["size"][1]
    return out


def _own(n, box) -> list[list]:
    """The movie's titles and small pictures, which a caption that moves keeps clear of too."""
    w, h = n["size"]
    out = []
    for o in n["overlays"]:
        if o["kind"] == "text":
            size, lines = captioning.text_pixels(o, n), captioning.title_rows(o, n)
            (x, align), y = captioning.text_anchor(o), captioning.text_y(o, n, box) * h
            across, down = .67 * size * max(map(edit.width, lines)), .6 * size * len(lines)
            left = x * w - {4: 0, 5: across / 2, 6: across}[align]
            out.append([o["start"], o["end"], [left, y - down, left + across, y + down]])
        elif o["box"][2] * o["box"][3] <= .25:
            x, y, across, down = o["box"]
            out.append([o["start"], o["end"], [x * w, y * h, (x + across) * w, (y + down) * h]])
    return out


def places(n, cues, look, cancel=None, report=lambda share: None) -> list[list]:
    """The captions that would cover text in the picture, as [start, end, bottom]: where they end instead, as a share of the frame's
    height. None where no other place is better, and where the caption style names the place."""
    (w, h), usual, lines = n["size"], look["bottom"], _captions(n, cues, look)
    if not lines:
        return []
    block = captioning.caption_box(n, look, look["rows"])
    middle, border, feed = (look["left"] + w - look["right"]) / 2, .3 * look["size"] / h if look["box"] else 0, captioning.feed(w, h)

    def look_at(lines, band=None, report=lambda share: None):
        """Give each caption what is up with it for longer than a moment."""
        texts, faces = _in_frame(n, [(line["start"], line["end"]) for line in lines], block, band, cancel, report)
        for name, rows in (("texts", texts), ("taken", [*texts, *_own(n, block)]), ("faces", faces)):
            for line in lines:
                line[name] = [box for s, e, box in rows
                              if min(e, line["end"]) - max(s, line["start"]) >= min(.3, .5 * (line["end"] - line["start"]))]

    def meets(line, bottom, box):
        """The pixels of a box that a caption covers when it ends there."""
        across = min(box[2], middle + line["wide"] / 2) - max(box[0], middle - line["wide"] / 2)
        return max(0, across) * max(0, min(box[3], (bottom + border) * h) - max(box[1], (bottom - line["high"] - border) * h))

    def hides(line, bottom, name="taken"):
        """How much text a caption covers there: 1 when that is a third of its own size."""
        return min(1, 3 * sum(meets(line, bottom, box) for box in line[name]) / max(1, line["wide"] * line["high"] * h))

    def settle(group):
        """Give captions in a row the place that costs least, and another to those that still cover text there."""
        high = max(line["high"] for line in group) + border
        boxes = [box for line in group for box in line["taken"]]
        above = [y for box in boxes if (y := math.floor(100 * (box[1] / h - GAP - border)) / 100) - high >= HIGHEST]
        below = [] if feed else [y for box in boxes if usual < (y := math.ceil(100 * (box[3] / h + GAP + high)) / 100) <= LOWEST]

        def cost(bottom):
            face = [max((meets(line, bottom, box) / ((box[2] - box[0]) * (box[3] - box[1])) for box in line["faces"]), default=0) for line in group]
            each = [hides(line, bottom) + .5 * share for line, share in zip(group, face)]
            return np.average(each, weights=[line["end"] - line["start"] for line in group]) + .4 * abs(usual - bottom), bottom
        bottom = min({usual, round((.12 if feed else .05) + high, 2), *above, *below}, key=cost)
        left = [line for line in group if hides(line, bottom) > .3]
        for line in group:
            line["bottom"] = bottom
        if len(left) < len(group):
            for run in _runs(left, 0):
                settle(run)
        elif bottom == usual:
            for line in group:
                line["bottom"] = None
    look_at(lines, (min(block[0], usual - .25) * h, (usual + border) * h), report)  # with room for larger captions later
    for i, line in enumerate(lines):
        line.update(at=i, bottom=usual)
    if (n["caption_style"] or {}).get("position"):
        for line in lines:
            line["bottom"] = None if hides(line, usual, "texts") > .3 else usual
    elif moving := [lines[run[0]["at"]:run[-1]["at"] + 1] for run in _runs([line for line in lines if hides(line, usual, "texts") > .05], APART)]:
        look_at([line for group in moving for line in group])
        for group in moving:
            settle(group)
    out = []
    for before, line in zip([None, *lines], lines):
        if line["bottom"] == usual:
            continue
        if before and before["bottom"] == line["bottom"]:
            out[-1][1] = line["end"]
        else:
            out.append([line["start"], line["end"], line["bottom"]])
    return out


def _runs(lines, apart) -> list[list]:
    """These captions as rows of neighbours, and of those that are close together in time."""
    out = []
    for line in lines:
        if out and (line["at"] == out[-1][-1]["at"] + 1 or line["start"] - out[-1][-1]["end"] < apart):
            out[-1].append(line)
        else:
            out.append([line])
    return out
