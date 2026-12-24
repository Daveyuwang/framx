"""Encode only the frames an edit changes, and a long edit in parts. Copy the other frames from the movie it started from, and
tell checks which they are.

A frame shows the shots, pictures and lines that cover it, each at some distance from its start. Where all of that matches
the earlier movie, its encoded frame is used again, also after a cut has moved it. A copy starts and ends on a keyframe.
"""
from bisect import bisect_left, bisect_right
from fractions import Fraction
from itertools import pairwise
from math import prod
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

import numpy as np

from . import kinetic, media, recut, smart_copy, timeline
from .render import _digest, _drawn, _stamp, picture_window

SHORTEST = 1  # s. Copying less than this takes about as long as encoding it
PIXELS = 24 * 1920 * 1080  # in one encode. FFmpeg holds up to 25 pictures of every shot from the start: 8 GB for 100 shots in HD
FEW = 8  # frames. A shorter stretch has no room for x264's usual frame order, and its neighbours' times would drift
# All an ordinary shot sets. Each of its moments looks the same however long it plays. A push in, for one, does not.
ORDINARY = {"kind", "source", "in", "out", "frames", "speed", "fit", "focus", "look", "lut", "hdr", "background", "blur_edges",
            "auto_surround", "crop_path", "hide"}


def pieces(n, common, shots, placed, runs):
    """What decides the picture, kept in a render's record: a digest of what reaches every frame, and the frames each
    shot, picture, fade and line of text covers with a digest of what it draws and the frame it counts from, wherever in
    the cut it plays. A shot counts from where its video would start, so all shots of one take count alike."""
    fps, rows = timeline.rate(n), []

    def add(a, b, *what, at=None):
        rows.append([a, b, _digest(what), a if at is None else at])
    for a, b, (shot, base, *more) in shots:
        if shot["kind"] == "sequence":  # its frames can be drawn again under the same names
            rows.append([a, b, None, a])
            continue
        for first, end, at, moment in _takes(shot, fps):
            add(a + first, a + end, moment, _alone(base), more, at=a + at)
    pictures = len(rows)
    for a, _, (shot, *_) in shots:
        if shot["transition"]:
            add(a, a + shot["transition"]["frames"], shot["transition"])
    for o in n["overlays"]:
        if o["kind"] == "text":  # a line of the script
            continue
        a, b = timeline.overlay_frames(o, fps)
        move = o.get("move")
        if move:
            begin, land = timeline.overlay_frames(dict(zip(("start", "end"), move["during"])), fps)
            move = {**move, "during": [begin - a, land - a]}
        add(a, b, {k: v for k, v in o.items() if k not in ("start", "end", *timeline.SOUND)}, move, b - a, round(o["end"] - o["start"], 3),
            _stamp(o.get("path")), *_drawn(o))
        if o.get("sequence"):
            rows[-1][2] = None
    if n["fade_in"]:
        add(0, round(n["fade_in"] * fps) + 2, "fade in", n["fade_in"])
    if n["fade_out"]:
        add(n["frames"] - round(n["fade_out"] * fps) - 2, n["frames"], "fade out", n["fade_out"])

    def text(line, at):
        layer, a, b, _, (_, _, _, *key) = line
        return [layer, a - at, b - at, key]
    for line, under in placed:
        add(line[1], line[2], text(line, line[1]), [text(x, line[1]) for x in under])
    for _, a, b, together in runs:
        add(a, b, [text(x, a) for x in together])
    return {"common": _digest(["counted by takes", common]), "shots": pictures, "pieces": rows}


def _alone(shot):
    """A shot without its sound and its place in the cut."""
    shot = {k: v for k, v in shot.items() if k not in timeline.SOUND and k not in ("start", "transition")}
    if (shot.get("kind") == "clip" and (shot["focus"] != "follow" or "crop_path" in shot)
            and all(k in ORDINARY or not v or _even(k, v) for k, v in shot.items())):
        del shot["out"], shot["frames"]
    return shot


def _even(key, value):
    """Whether a setting that can move the picture leaves it alone here: a tighter crop, or filters that ignore the time."""
    return key == "zoom" and value[0] == value[1] or key == "filters" and recut.steady(value)


def _takes(shot, fps):
    """A shot as stretches [first, end) of its frames, each with the frame it counts from and what it shows. An ordinary shot
    that plays its video picture by picture counts from the video's first one."""
    alone, count = _alone(shot), shot["frames"]
    plain = shot["kind"] == "clip" and "out" not in alone and shot["speed"] == 1 and not str(shot["background"]).lower().endswith(".gif")
    if plain and (seen := media.shown(shot["source"], shot["in"], np.arange(count), fps)) is not None:
        starts = np.flatnonzero(np.diff(seen, prepend=seen[0] - 2) != 1)  # where a picture is held or left out
        if len(starts) <= 1 + count / fps:
            del alone["in"]
            return [(int(a), int(b), int(a - seen[a]), alone) for a, b in pairwise([*starts, count])]
    return [(0, count, 0, alone)]


def _stretches(layout):
    """[first, end, the frame the shot counts from, what covers these frames, placed from there]."""
    rows, now = layout["pieces"], []
    ahead = sorted(range(len(rows)), key=lambda i: rows[i][0])
    for a, b in pairwise(sorted({x for row in rows for x in row[:2]})):
        now = [i for i in now if rows[i][1] > a]
        while ahead and rows[ahead[0]][0] <= a:
            now.append(ahead.pop(0))
        cover = [rows[i] for i in sorted(now)]  # from the shot up
        if now and min(now) < layout["shots"] and None not in (key for _, _, key, *_ in cover):
            at = cover[0][-1]
            yield a, b, at, tuple((x - at, key) for *_, key, x in cover)


def shared(new, old):
    """The new frames the old movie holds, as [first, end, shift] in order. Frame k is its frame k + shift."""
    if new["common"] != old["common"]:
        return []
    had, runs = {}, []
    for a, b, at, cover in _stretches(old):
        had.setdefault(cover, []).append((a - at, b - at, at))
    for a, b, at, cover in _stretches(new):
        found = {}
        for x, y, was in had.get(cover, ()):
            first, end = max(a, x + at), min(b, y + at)
            if first < end:
                found.setdefault(was - at, []).append([first, end])
        if not found:
            continue
        going = runs[-1][2] if runs else None
        shift, same = max(found.items(), key=lambda x: (sum(e - f for f, e in x[1]), x[0] == going))  # a shot can play twice
        for first, end in same:
            if runs and runs[-1][1:] == [first, shift]:
                runs[-1][1] = end
            else:
                runs.append([first, end, shift])
    return runs


def _packets(path, rate, cancel):
    """The picture's format with its size and colours, and its frames as sent: (frame, whether a copy can start there,
    length, size, checksum). A keyframe counts with the stream headers it is decoded with."""
    listing = media.capture([media.ffmpeg(), "-nostdin", "-hide_banner", "-xerror", "-i", str(path), "-map", "0:v:0", "-c:v", "copy",
                             "-bsf:v", "h264_mp4toannexb", "-f", "framecrc", "-"], cancel=cancel, text=True, check=True)
    form = re.search(r"Video: (h264 .*?), [\d.]+ kb/s", listing.stderr)
    step = Fraction(re.search(r"^#tb 0: (\d+/\d+)$", listing.stdout, re.M)[1]) * rate
    rows = [(int(pts) * step, "F=" not in rest, int(length) * step, int(size), check) for pts, length, size, check, rest in
            re.findall(r"^0,\s*-?\d+,\s*(-?\d+),\s*(\d+),\s*(\d+), (0x[0-9a-f]+)(.*)$", listing.stdout, re.M)]
    return form and form[1], rows


def _groups(rows):
    """What was sent for each group of frames, from a keyframe to the next, by its first frame. None at all when a group
    needs frames of the one before it."""
    starts, groups = [i for i, (_, key, *_) in enumerate(rows) if key], {}
    for i, j in pairwise([*starts, len(rows)]):
        first = rows[i][0]
        groups[int(first)] = group = [(frame - first, *rest) for frame, _, *rest in rows[i:j]]
        if sorted(frame for frame, *_ in group) != list(range(len(group))):
            return {}
    return groups


def unchanged(before, after, n, spans, cancel=None):
    """The groups of frames that hold the encoded pictures of the movie this one was made from, as (first, end, shift).
    Frame k is its frame k + shift. `spans` says where to look (timeline_diff.aligned). Also gives how many frames each
    movie has. One group is always left out, so that a decode of the rest shows the clock of both."""
    try:
        (form, old), (ours, new) = (_packets(path, timeline.rate(n), cancel) for path in (before, after))
    except (OSError, subprocess.SubprocessError):
        return [], (0, 0)
    sizes = len(old), len(new)
    if len(old) == len(new):
        spans = [(0, len(new), 0)]
    if not form or form != ours or any(sorted(k for k, *_ in rows) != list(range(len(rows))) or {row[2] for row in rows} != {1}
                                       for rows in (old, new)) or any(end > len(new) or end + shift > len(old) for _, end, shift, *_ in spans):
        return [], sizes
    moved = np.full(len(new), len(old))  # by how much each frame was later. This much means that it is new
    for first, end, shift, *_ in spans:
        moved[first:end] = shift
    had, same = _groups(old), []
    for first, group in _groups(new).items():
        end, shift = first + len(group), int(moved[first])
        if had.get(first + shift) == group and (moved[first:end] == shift).all():
            same.append((first, end, shift))
    return same[:-1], sizes


def leave_out(seen, rate):
    """FFmpeg options that drop frames of the next input before they are decoded, where `seen` is False. They fill groups."""
    gaps = np.flatnonzero(np.diff(seen, prepend=True, append=True)).reshape(-1, 2).tolist()
    drop = [f"gte(pts*tb*{rate}\\,{a}-.5)*lt(pts*tb*{rate}\\,{b}-.5)" for a, b in gaps]
    return ["-bsf:v:0", f"noise=drop={media.added(drop)}"] if drop else []


def _again(n, frame):
    """What starting an encode here costs, counted in encoded frames. A shot whose crop moves is drawn from its first frame
    on, which takes about half as long as encoding it. A picture on top is read from its start, at about a sixth."""
    window, origin = picture_window(n, frame, frame + 1)
    on_top = [timeline.overlay_frames(o, timeline.rate(n))[0] for o in window["overlays"] if o["kind"] == "media"]
    return .55 * (frame - origin) + sum(.15 * (frame - first) for first in on_top)


def _copies(n, runs, rows):
    """The runs as [start, stop, shift] in the old movie, from keyframe to keyframe. There is no gap between two of them,
    or one of at least FEW frames. A copy that saves less than starting to encode again after it is left out."""
    keys, end, frames, at = sorted(int(frame) for frame, key, *_ in rows if key), len(rows), n["frames"], 0

    def after(frame):
        k = bisect_left(keys, frame)
        return keys[k] if k < len(keys) else end

    def before(frame):
        return end if frame == end else keys[bisect_right(keys, frame) - 1]
    for a, b, shift in runs:
        start, stop = after(a + shift), before(b + shift)
        if at < start - shift < at + FEW:
            start = after(at + FEW + shift)
        if frames - FEW < stop - shift < frames:
            stop = before(max(0, frames - FEW + shift))
        if stop - start >= SHORTEST * timeline.rate(n) and (stop - shift == frames or stop - start >= _again(n, stop - shift)):
            yield start, stop, shift
            at = stop - shift


def _join(parts, rate, folder, cancel):
    """FFmpeg input that plays (movie, first frame, frames) after one another. Each starts on a keyframe, and FFmpeg writes
    the stream headers before every keyframe, since those of a recording can differ from ours."""
    lines = ["ffconcat version 1.0"]
    for i, (path, first, count) in enumerate(parts):
        part = folder / f"clip{i}.mp4"
        smart_copy._run(*smart_copy.seek(first, rate), "-i", path, "-map", "0:v:0", "-frames:v", count, "-c:v", "copy", part,
                        cancel=cancel)
        lines += [f"file {part.name}", f"duration {float(count / rate):.9f}"]
    listing = folder / "parts"
    listing.write_text("\n".join(lines) + "\n")
    return ["-f", "concat", "-i", str(listing)]


def _parts(n, first, end):
    """A range as [first, end) parts, each with few enough shots for one encode. A part ends at a straight cut."""
    whole = n["filters"] or any(o["kind"] == "waveform" for o in n["overlays"]) or any(map(kinetic.reactive, n["video"]))
    edges, held = [first], 0
    for c in n["video"]:
        start = c["start"]
        if whole or start >= end or start + c["frames"] <= first:
            continue
        info = media.probe(c["source"]) if c["kind"] == "clip" else {"width": 0, "height": 0}
        size = max(prod(n["size"]), info["width"] * info["height"], PIXELS / 100)  # every shot is an open file too
        if held + size > PIXELS and edges[-1] + FEW <= start <= end - SHORTEST * timeline.rate(n) and not c["transition"]:
            edges.append(start)
            held = 0
        held += size
    return list(pairwise([*edges, end]))


def encode(n, layout, saved, base, out, write, *, sound=None, report=lambda frac, msg: None, cancel=None):
    """Write `out` in parts, with the frames it still shows of `base`, whose record is `saved`, if there is one. `write` encodes a
    range, or the sound beside a finished picture. Returns the sound's measurements, the frames copied in place and how many were
    encoded, or None when a single encode does it or something does not match."""
    new, old = layout.get("reuse"), (saved or {}).get("layout", {}).get("reuse")
    rate, total, form, copies = timeline.rate(n), n["frames"], None, []
    runs = shared(new, old) if new and old else []
    try:
        if runs:
            form, rows = _packets(base, rate, cancel)
            # A recording can name other colours, and one stream has room for one name.
            steady = form and "(tv, bt709, progressive)" in form and sorted(k for k, *_ in rows) == list(range(saved["timeline"]["frames"]))
            copies = list(_copies(n, runs, rows)) if steady else []
        if not copies:
            form = None
            if len(_parts(n, 0, total)) == 1:
                return None
        changed = total - sum(stop - start for start, stop, _ in copies)
        with TemporaryDirectory(prefix=".framx-", dir=out.parent) as name:
            folder, at, done, parts, sent = Path(name), 0, 0, [], []
            for start, stop, shift in [*copies, (None, None, None)]:
                until = total if start is None else start - shift
                for first, end in _parts(n, at, until) if at < until else ():
                    part = folder / f"new{first}.mp4"
                    write(part, preview_frames=(first, end), silent=True,
                          report=lambda f, s: report(.9 * (done + f * (end - first)) / changed, s))
                    ours, own = _packets(part, rate, cancel)
                    form = form or ours
                    if ours != form:
                        return None
                    parts.append((part, 0, end - first))
                    sent += [(frame + first, *rest) for frame, *rest in own]
                    done += end - first
                if start is not None:
                    parts.append((base, start, stop - start))
                    sent += [(frame - shift, *rest) for frame, *rest in rows if start <= frame < stop]
                    at = stop - shift
            made = folder / out.name
            stats = write(made, copy_picture=_join(parts, rate, folder, cancel), copy_mix=sound,
                          report=lambda f, s: report(.9 + .1 * f, s))
            if _packets(made, rate, cancel) != (form, sent):
                return None
            made.replace(out)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        media.check_cancel(cancel)
        return None
    return stats, [[start, stop] for start, stop, shift in copies if not shift], changed
