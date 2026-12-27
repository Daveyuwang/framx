"""Render a timeline into a video file: every clip a whole number of frames, the sound mixed to the sample,
text drawn from one subtitle script. The simple case, parts of one video with captions, goes through the
same path."""
import filecmp
import functools
import hashlib
import json
import math
import os
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from fractions import Fraction
from pathlib import Path

import numpy as np

from . import (__version__, caption_presets, edit, file_size, grade as colour_grade, kinetic, memory, records, sequence,
               sound, stabilize, taste, timeline, timeline_diff, usage)
from .edit import index_of
from .storage import cache_dir, link, locked, read_json, record_path, write_json
from .media import (alone, attempts, bt709, check_cancel, ffmpeg, filtered_size, fitted_size, held_frame, named, photo,
                    picture_input, plain, plays, probe, sdr, square, video_input)
from . import auto_frame, captioning, film, follow, footage, hide, screen_text, smooth, spoken_words, subtitle_tracks, timeline_checks


def rendered_here(out: Path) -> bool:
    """Whether framx made this file and nothing changed it since, so a new render may replace it."""
    rec = record_path(out)
    if not rec.exists():
        return False
    try:
        return json.loads(rec.read_text()).get("mtime") == out.stat().st_mtime_ns
    except (OSError, ValueError):
        return False


# s a file's length may differ from its timeline's and still be that edit: a render re-encoded in place (a grade, a
# denoise) keeps its length to the centisecond, and ffmpeg's loudnorm rounds the sound up to the next 0.1 s
SLACK = 0.15


def unlike(info: dict, n: dict, name: str) -> str | None:
    """Why a file, probed as `info`, is no longer the edit timeline `n` makes: another size, or a length more than
    SLACK off. None when it is that edit, its picture or sound perhaps changed (a grade, an effect, new sound)."""
    w, h = n["size"]
    if (info["width"], info["height"]) != (w, h):
        shown = f"{info['width']}x{info['height']}" if info["width"] else "without a picture"
        return (f"{name} is {shown} and the render made {w}x{h}: write a copy at another size to another file, and keep "
                "this one at the size its timeline makes")
    if abs(info["duration"] - n["duration"]) > SLACK:
        return (f"{name} runs {info['duration']:.2f} s and its timeline {n['duration']:.2f} s: your change moved the "
                "timing, so the timeline no longer describes the file. Make that change in the timeline and render "
                "again, or write your version to another file")
    return None


def changed_after(out: Path) -> dict | None:
    """framx's record of a video it rendered that was then changed in place outside framx, keeping the size and length
    its timeline makes: a change adopt can keep. None when framx did not render the file, when nothing changed it
    since, and when it is no longer that edit (unlike), which is then treated as a file framx did not render."""
    try:
        rec = json.loads(record_path(out).read_text())
        if rec.get("mtime") == out.stat().st_mtime_ns or "timeline" not in rec:
            return None
        return None if unlike(probe(out), rec["timeline"], out.name) else rec
    except (OSError, ValueError):
        return None


# An editor's dissolve is a cross-fade; ffmpeg's "dissolve" swaps random pixels, which reads as noise.
XFADE = {"dissolve": "fade", "grain": "dissolve"}

# --- the picture ---

def last_frame(c: dict, fps: Fraction) -> dict:
    """A clip that holds the last frame another clip shows: what a blurred title background starts from. A clip with a
    zoom or a camera holds what it ends on, and a steadied one its correction, except that of a frame sequence."""
    held = {"smooth": False, "stabilize": None if c["kind"] == "sequence" else c.get("stabilize"),
            "zoom": c["zoom"] and [c["zoom"][1]] * 2,
            **({"crop_shot": c} if c["kind"] == "clip" and follow.moves(c) and "crop_path" not in c else {}),
            **({"at": float((c["frames"] - 1) / fps) % probe(c["image"])["duration"]} if c["kind"] == "image" and plays(c["image"]) else {})}
    if c.get("camera"):
        held["camera"] = {**c["camera"], "windows": [list(timeline.camera_at(c, c["frames"] - 1))] * 2}
    if c["kind"] == "sequence":
        seq = c["sequence"]
        first, stop = sequence.source_range(c)
        output = 0 if c["reverse"] else c["frames"] - 1
        # fps keeps the last input whose timestamp rounds to this output tick or earlier.
        boundary = (output + Fraction(1, 2)) * sequence.playback_rate(seq, c["speed"]) / fps
        frame = min(stop - 1, first + math.ceil(boundary) - 1)
        return {**c, "kind": "image", "image": str(sequence.frame_path(seq, frame)), "at": float(frame / Fraction(seq["fps"])),
                **held}
    if c["kind"] == "clip":  # one with filters of its own ends on what these make of all of it
        return {**c, "kind": "freeze", "at": c["in"] if c["reverse"] else max(c["in"], c["out"] - float(Fraction(str(c["speed"])) / fps)), **held,
                **({"whole": c} if c["filters"] else {})}
    return {**c, **held}


def _title_base(video: list[dict], k: int, fps: Fraction) -> dict:
    """Resolve a blurred title card's background frame, walking past earlier title cards."""
    j = k - 1
    while j >= 0 and video[j]["kind"] == "title":
        if video[j]["background"] != "blur":
            return {**video[j], "kind": "color", "color": video[j]["background"], "zoom": None}
        j -= 1
    if j < 0:
        return {**video[k], "kind": "color", "color": "#101014", "zoom": None}
    return last_frame(video[j], fps)


SHORT = 30  # s. Name plates are read beside the people in a clip of this length. A longer one first shows whether its picture is cropped


@functools.lru_cache(maxsize=64)
def _plan(source: str, a: float, b: float, size: tuple[int, int], mtime: int,
          own: tuple | None = None, text: tuple = (), kept: tuple | None = None) -> tuple[tuple, float, float, float]:
    """follow.plan for a clip, with `text` as follow.hold takes it. A name plate that the crop would cut in two stays whole too, where the
    clip shows a known part of the file's picture (footage.kept)."""
    if own and own[0]:  # the picture the clip's own filters make: what graph fits to the frame and follows in
        pw, ph = filtered_size(source, own[0], a)
    else:
        src = probe(source)
        pw, ph = src["width"], src["height"]
    native = min(1.0, (size[0] / size[1]) / (pw / ph)) if pw else 0.5
    with ThreadPoolExecutor(2) as pool:
        cuts, plates = pool.submit(film.cuts, source, a, b), pool.submit(screen_text.plates, source, a, b) if kept and b - a <= SHORT else None
        looks = follow.hold(follow.subjects(source, a, b, own=own), text, native)
    shots, held = [t - a for t in cuts.result()], []
    keys, window, lost = follow.plan(looks, native, shots)
    found = plates.result() if plates else screen_text.plates(source, a, b) if kept and window < 1 else ()
    lines = [(max(start, a) - a, min(end, b) - a, (left - kept[0]) / kept[2], (right - kept[0]) / kept[2]) for start, end, left, right in found]
    while cut := [line for line in lines if line not in held and follow.halved(line, keys, window)]:
        held += cut
        keys, window, lost = follow.plan(follow.hold(looks, held, native), native, shots)
    return tuple(keys), native, window, lost


def planned(c: dict, size) -> tuple[tuple, float, float, float]:
    """The path of a clip's crop: the one its edit keeps, or _plan on the picture its own filters make, run at its speed
    and direction, with the text of a film whole. A part of a shot has its part of the path, and a held frame that of its shot,
    where follow.on_frames finds its place."""
    if whole := c.get("crop_path") or c.get("crop_shot"):
        keys, *seen = [whole[key] for key in ("keys", "native", "window", "lost")] if "crop_path" in c else planned(whole, size)
        if c["kind"] == "clip" or "crop_path" in c:
            keys = tuple(follow.part(keys, *(at - whole["in"] for at in follow.stretch(c))))
        return keys, *seen
    kept = footage.kept(c)
    left, _, across, _ = kept or (0, 0, 1, 1)
    text = tuple((start - c["in"], end - c["in"], (x0 - left) / across, (x1 - left) / across) for start, end, x0, x1 in c.get("crop_text") or ())
    return _plan(c["source"], c["in"], c["out"], tuple(size), Path(c["source"]).stat().st_mtime_ns, follow.own(c), text,
                 None if c.get("stabilize") else kept)


def with_paths(rec: dict) -> dict:
    """A saved edit with the path of each shot that follows its subject, so the next change leaves its framing alone. framx 0.9.3 kept
    the paths beside the edit. Earlier versions kept none, and follow.first_plan finds them again."""
    n, beside = rec.get("timeline") or {}, rec.get("crop_paths") or {}
    video = list(n.get("video") or ())
    for k, c in enumerate(video):
        if c["kind"] != "clip" or not follow.moves(c) or "crop_path" in c:
            continue
        try:
            info = probe(c["source"])
            if "stored" in info and "stored" not in c:
                continue  # it was shown in the wrong shape
            if not (path := beside.get(str(k))):
                pw, ph = filtered_size(c["source"], c["filters"], c["in"]) if c.get("filters") else (info["width"], info["height"])
                native, idx = min(1.0, n["size"][0] / n["size"][1] / (pw / ph)), index_of(c["source"])
                cuts = [shot["s"] - c["in"] for shot in idx.shots if c["in"] < shot["s"] < c["out"]] if idx else []
                keys, window, lost = follow.first_plan(follow.subjects(c["source"], c["in"], c["out"], own=follow.own(c)), native, cuts)
                path = {"keys": [list(key) for key in keys], "native": native, "window": window, "lost": lost}
            video[k] = {**c, "crop_path": {**follow.seen_in(c, n["size"]), "in": c["in"], "out": c["out"], "lost": 0.0, **path}}
        except (OSError, RuntimeError, ValueError):
            continue  # its file is gone
    if video == list(n.get("video") or ()):
        return rec
    paths = [c["crop_path"] for c in video if "crop_path" in c]
    return {**rec, "timeline": {**n, "video": video}, "request": {**(rec.get("request") or {}), "crop_paths": paths}}


def keep_paths(tl: dict, n: dict) -> dict:
    """The request of an edit with the path of every crop that follows its subject, and how every shot with fit="auto" stands in
    its frame. Later versions, previews and checks draw the shots so instead of looking at them again."""
    paths = []
    for c in filter(follow.moves, n["video"]):
        if "crop_path" not in c:
            shot = c.get("crop_shot", c) if c["kind"] == "clip" else c  # the parts of a shot share its path
            if "crop_path" not in shot:
                keys, native, window, lost = planned(shot, n["size"])
                if c["kind"] == "freeze":
                    keys = follow.on_frames(keys, c, float(timeline.rate(n)))
                first, last = follow.stretch(shot)
                shot["crop_path"] = {**follow.seen_in(shot, n["size"]), "in": first, "out": last, "keys": [list(key) for key in keys],
                                     "native": native, "window": window, "lost": lost,
                                     **({"text": shot.pop("crop_text")} if "crop_text" in shot else {})}
            c["crop_path"] = shot["crop_path"]
            c.pop("crop_shot", None)
        if c["crop_path"] not in paths:
            paths.append(c["crop_path"])
    texts = [path for path in tl.get("crop_paths") or () if path.get("text") is not None]
    for c in n["video"] if texts else ():  # a wide version cuts none of the text, and the next tall one needs it again
        if c["kind"] == "clip" and not follow.moves(c) and (text := follow.text_in(texts, c)) is not None:
            paths.append({"footage": follow.seen_in(c, ())["footage"], "in": c["in"], "out": c["out"], "text": text})
    for raw, c in zip(tl.get("video") or (), n["video"]):
        if (raw.get("fit") or tl.get("fit")) != "auto" or c["kind"] not in ("clip", "freeze") or any(map(c.get, ("camera", "zoom", "link", "hdr"))):
            continue
        look, bare = auto_frame.look(c), {**c, "filters": None if c.get("auto_window") or c.get("slide_window") else c["filters"]}
        if follow.own(bare) is None:
            path = follow.known([*paths, *(tl.get("crop_paths") or ())], bare, n["size"], "whole")
            if not path or path["whole"] != look:
                first, last = follow.stretch(c)
                path = {**follow.seen_in(bare, n["size"]), "in": first, "out": last, "whole": look}
            if path not in paths:
                paths.append(path)
    return {**{k: v for k, v in tl.items() if k != "crop_paths"}, **({"crop_paths": paths} if paths else {})}


def follow_plan(c: dict, size: tuple[int, int]) -> tuple[list[tuple[float, float]], float, float]:
    """The crop window's path over a clip that follows its subject (seconds from the clip's in point, x), with
    the window's width as a share of the picture: the one that fills the frame, and the one used (follow.plan). A wider
    one shows the picture smaller, on the clip's background."""
    keys, native, window, _ = planned(c, size)
    return list(keys), native, window


def widened(n: dict) -> list[str]:
    """Notes on clips that a crop does not simply fill the frame with. More than three of a kind share one."""
    notes, fixed, smaller, shares = [], {}, {}, {}
    w, h = n["size"]
    for k, c in enumerate(n["video"], 1):
        if c["kind"] == "freeze":  # it looks as its shot does
            continue
        if c.get("slide_panels"):
            notes.append(f"Shot {k} can put notes below the plot on a phone. Use fit=pad to keep the columns side by side.")
        if slide := c.get("slide_window"):
            notes.append(f"Shot {k} trims dark slide margins to {slide[2]}x{slide[3]}. Check labels on both sides.")
        if window := c.get("auto_window"):
            fixed[k] = (f"Shot {k} uses a fixed {window[2]}x{window[3]} window at {window[0]}, {window[1]} "
                        "with extended edges. Check the subject at both ends.")
        if follow.moves(c):
            _, native, window, _ = planned(c, n["size"])
            if window > native + 0.01:
                bg = c.get("background") or "#000000"
                on = "black" if bg == "#000000" else "a blurred copy of itself" if bg == "blur" else \
                    bg if bg.startswith("#") else Path(bg).name
                shares[k] = native / window
                smaller[k] = (f"Shot {k} shows " + ("the whole picture" if window >= 0.999 else f"{window:.0%} of the picture's width")
                              + f" at {shares[k]:.0%} of the frame's height, on {on} (its \"background\"). A {w}x{h} crop would "
                                'cut its people, a title, caption or name plate in it, or a slide or screen. To fill the frame, give it a fixed '
                                '"focus", or split it and give each part its own.')
    if len(fixed) > 3:
        fixed = {0: f"Shots {_numbers(fixed)} use a fixed window with extended edges. Check the subject at both ends."}
    if len(smaller) > 3:
        smaller = {0: f"Shots {_numbers(smaller)} stand on their \"background\", at {min(shares.values()):.0%} to {max(shares.values()):.0%} "
                      f"of the frame's height. A {w}x{h} crop would cut their people, a title, caption or name plate in them, or a slide or screen. To "
                      'fill the frame with one, give it a fixed "focus", or split it and give each part its own.'}
    return [*notes, *fixed.values(), *smaller.values()]


def _numbers(shots) -> str:
    """Shot numbers in a sentence, such as "2, 5-8 and 11"."""
    runs = []
    for k in shots:
        if runs and k == runs[-1][1] + 1:
            runs[-1][1] = k
        else:
            runs.append([k, k])
    said = [str(a) if a == b else f"{a}-{b}" for a, b in runs]
    return " and ".join([", ".join(said[:-1]), said[-1]] if said[1:] else said)


def follow_expr(c: dict, fps: float, size: tuple[int, int]) -> tuple[str, float, float]:
    """Where the crop window's centre is over a clip that follows its subject, as an expression of the clip's
    own time (the path found in the source, at the clip's speed and direction), with the window's width as a
    share of the picture: the native one, and the one the subject needs (wider shows the picture smaller)."""
    keys, native, window = follow_plan(c, size)
    return follow.expr([(t - c.get("skip_frames", 0) / fps, x) for t, x in follow.on_frames(keys, c, fps)]), native, window


def crop_window(c: dict, size, src_size, k: int, fps: float) -> tuple[float, float, float, float]:
    """The part of the source picture (left, top, right, bottom, as shares) that a cropped clip shows at its k-th
    frame, as graph draws it: the picture scaled to cover the frame, a window the frame's size centred on the focus
    (on the subject's path, in a clip that follows it) and kept inside the picture, then the zoom toward the focus.
    A follow crop that widened shows every row, smaller on its background, and its zoom over the whole frame is left
    out. A clip with a camera shows its camera's window (timeline.camera_at)."""
    if c.get("camera"):
        return timeline.camera_at(c, k)
    (w, h), (sw, sh) = size, src_size
    s = max(w / sw, h / sh)
    wide, tall = sw * s, sh * s
    fx, fy = (0.5, 0.5) if c["focus"] == "follow" else c["focus"]
    x = fx
    if c["focus"] == "follow" and wide > w + 1:  # the window moves along the subject's path, at the clip's speed
        keys, native, window = follow_plan(c, tuple(size))
        x = float(np.interp(k / fps, *zip(*follow.on_frames(keys, c, fps)))) if keys else 0.5
        if window > native + 0.01:
            left = max(0.0, min(1 - window, x - window / 2))
            return left, 0.0, left + window, 1.0
    left, top = max(0.0, min(wide - w, x * wide - w / 2)) / wide, max(0.0, min(tall - h, fy * tall - h / 2)) / tall
    cw, ch = w / wide, h / tall
    if c["zoom"]:
        z0, z1 = c["zoom"]
        z = z0 + (z1 - z0) * min(k, c["frames"] - 1) / max(1, c["frames"] - 1)
        left, top, cw, ch = left + cw * (1 - 1 / z) * fx, top + ch * (1 - 1 / z) * fy, cw / z, ch / z
    return left, top, left + cw, top + ch


EASED = {"linear": "{p}", "ease_in": "pow({p},3)", "ease_out": "1-pow(1-{p},3)",
         "ease_in_out": "if(lt({p},0.5),4*pow({p},3),1-pow(2-2*{p},3)/2)"}  # timeline.eased, as ffmpeg expressions


def camera_filter(c: dict, size, associated: bool = False, repeat: str = "") -> str:
    """Filters that bring a camera clip's picture (after its own filters) to the frame: at each of the clip's frames
    the window timeline.camera_at gives, resampled from the picture's own pixels at sub-pixel precision. perspective
    stretches the window over the whole picture (it keeps its input's size) and a scale brings that to the frame. The
    picture is first made smaller when the tightest window needs fewer of its pixels than it has, given the colours of
    the render and cut to what the windows reach. A still one is only then given its frames, by `repeat`."""
    (w, h), cam, path = size, c["camera"], c.get("source") or c.get("image")
    (pw, ph), (first, last), (a, b) = cam["picture"], cam["windows"], cam["frames"]
    moving = first != last
    share = w / (min(first[2] - first[0], last[2] - last[0]) * pw)  # of the picture's pixels the frame needs
    if share < 0.8:
        pw, ph = (max(2, 2 * round(side * share / 2)) for side in (pw, ph))
    ready = f"scale={pw}:{ph},format={'gbrap' if associated else 'yuv444p:color_spaces=bt709:color_ranges=tv'},"
    half = path and not associated and not c["filters"] and probe(path).get("half_colour")
    if half:  # colour that the file has at half size is moved at half size, with each sample on a pixel, where perspective expects it
        ready += "scale=out_h_chr_pos=0:out_v_chr_pos=0,format=yuv420p,"
    reach = []  # from where to where the windows go, across and down: at least a frame wide and high, in even numbers for the colour
    for i, side, least in ((0, pw, w), (1, ph, h)):
        start, end = min(first[i], last[i]) * side - 6, max(first[i + 2], last[i + 2]) * side + 6  # a cubic reads its neighbours
        spare = max(0, least - (end - start)) / 2
        start = 2 * int(max(0, min(start - spare, side - least)) / 2)
        reach.append((start, 2 * int(min(side, max(end + spare, start + least) + 1) / 2)))
    (left, right), (top, bottom) = reach
    if (right - left, bottom - top) != (pw, ph):
        ready += f"crop={right - left}:{bottom - top}:{left}:{top},"
        first, last = ([(x * side - start) / (end - start) for x, side, (start, end) in zip(window, (pw, ph) * 2, reach * 2)]
                       for window in (first, last))
    p = "1" if b - 1 <= a else f"clip((in-1-{a})/{b - 1 - a},0,1)"  # perspective counts the frames it reads from 1
    ease = EASED[cam["ease"]].format(p="ld(0)")
    if part := cam.get("part"):
        begins, ends = (timeline.eased(q, cam["ease"]) for q in part)
        p, ease = f"{part[0]!r}+{part[1] - part[0]!r}*{p}", f"({ease}-{begins!r})/{ends - begins!r}"
    e = f"st(0,{p});st(0,{ease});" if moving else ""
    edge = lambda i: f"({first[i]!r}*(1-ld(0))+{last[i]!r}*ld(0))" if moving else repr(first[i])
    # perspective reads output pixel x of a window [left, right) at left + x * (right - left) / W (in pixels of its
    # input W wide); moved by half a pixel of each, pixel centres line up: left + (x + 1/2) * (right - left) / W - 1/2
    corner = lambda i, lo, hi, side: f"'{e}{edge(i)}*{side}+0.5*({edge(hi)}-{edge(lo)})-0.5'"
    x0, x1, y0, y2 = corner(0, 0, 2, "W"), corner(2, 0, 2, "W"), corner(1, 1, 3, "H"), corner(3, 1, 3, "H")
    return (f"{ready}{repeat}perspective=x0={x0}:y0={y0}:x1={x1}:y1={y0}:x2={x0}"
            f":y2={y2}:x3={x1}:y3={y2}:interpolation=cubic:sense=source:eval={'frame' if moving else 'init'},"
            f"scale={w}:{h}" + ("" if associated else ":flags=lanczos") + (":in_h_chr_pos=0:in_v_chr_pos=0" if half else ""))


SOFT = 1.5   # frame pixels per pixel of a clip's picture above which a camera window may look soft
FAST = 0.12  # frame widths a second the picture crosses, on average over a camera move, from which the move reads as
# fast: three times the 2 to 4% a second that read as calm in the camera review pilot (eval/results/0.9.3/camera)


def camera_speed(c: dict, size, fps: Fraction) -> tuple[float, float]:
    """How fast a camera clip's picture crosses the frame during its move, on average and at its fastest, in frame
    widths a second, as motion measures a pan: at the corner of the frame that moves most, frame by frame."""
    (w, h), (a, b) = size, c["camera"]["frames"]
    steps, prev = [], timeline.camera_at(c, a)
    for k in range(a + 1, b):
        win = timeline.camera_at(c, k)
        xs = [(win[i] - prev[i]) / (win[2] - win[0]) for i in (0, 2)]
        ys = [(win[i] - prev[i]) / (win[3] - win[1]) * h / w for i in (1, 3)]
        steps.append(max(math.hypot(x, y) for x in xs for y in ys) * float(fps))
        prev = win
    return (sum(steps) / len(steps), max(steps)) if steps else (0.0, 0.0)


def camera_notes(n: dict, cancel=None) -> list[str]:
    """What a dry run and a render say about each clip with a camera: its two windows in the units frames takes for a
    region, when it moves in the output and how, and how far it enlarges the picture's pixels; then notes on a window
    moved inside the picture, a person the start or landing window cuts (crop_checks.camera_cuts), a fast move, and where
    the landing falls against the beats and bars of the music playing there."""
    from . import crop_checks, sound_checks  # crop_checks imports this module
    fps, (w, h), lines = timeline.rate(n), n["size"], []
    box = lambda win: "[" + ", ".join(f"{round(v, 3):g}" for v in (win[0], win[1], win[2] - win[0], win[3] - win[1])) + "]"
    for k, c in enumerate(n["video"], 1):
        cam = c.get("camera")
        if not cam:
            continue
        what = f"video clip {k}: camera"
        (a, b), (pw, _), (first, last) = cam["frames"], cam["picture"], cam["windows"]
        held = first == last
        mags = [w / ((win[2] - win[0]) * pw) for win in ((first,) if held else (first, last))]
        landing = float((c["start"] + b) / fps)  # the window holds "to" from here on, as "land" asks
        lines.append(f"{what} holds region {box(first)}, source pixels {mags[0]:.1f}x" if held else
                     f"{what} region {box(first)} to {box(last)}, {float((c['start'] + a) / fps):.2f}-{landing:.2f} s, "
                     f"{cam['ease']}, source pixels {mags[0]:.1f}x to {mags[1]:.1f}x")
        soft = [m for m in mags if m > SOFT]
        if soft:
            which = "its window enlarges" if held else "both windows enlarge" if len(soft) == 2 else \
                "its start window enlarges" if mags[0] > SOFT else "its landing window enlarges"
            lines.append(f"{what}: {which} the source {' and '.join(f'{m:.1f}x' for m in soft)} and may look soft "
                         f"(above {SOFT:g}x): zoom out or use a larger source")
        for key, win in (("from", first),) if held else (("from", first), ("to", last)):
            centre = ((win[0] + win[2]) / 2, (win[1] + win[3]) / 2)
            if max(abs(p - q) for p, q in zip(cam[key], centre)) > 5e-4:
                lines.append(f'{what}: "{key}" [{cam[key][0]:g}, {cam[key][1]:g}] would leave the picture, so its window '
                             f"is centred at [{centre[0]:.3f}, {centre[1]:.3f}]")
        try:
            cuts = crop_checks.camera_cuts(c, crop_checks.camera_looks(c, fps, cancel), fps)
        except (OSError, RuntimeError, ValueError):
            cuts = []  # Apple Vision could not look: check_video looks again
        for cut in cuts:
            when, which = ", ".join(f"{t:.2f}" for _, t in cut["moments"]), cut["window"]
            window = {"from": "the window it starts on", "to": "the window it lands on", "both": "its window"}[which]
            point = '"from" and "to"' if which == "both" else f'"{which}"'
            lines.append(f"{what}: {window} cuts a person at the {cut['side']} edge ({when} s): move {point} toward the "
                         f"{cut['side']} or zoom out")
        if held:
            continue
        mean, peak = camera_speed(c, (w, h), fps)
        if mean >= FAST:
            lines.append(f"{what}: a fast move, the picture moves {mean:.0%} of the frame's width a second ({peak:.0%} at "
                         "its peak); 2-4% reads as calm: give it more time or less distance")
        music = next((t for t in n["audio"] if t["role"] == "music" and t["start"] <= landing <= t["end"]
                      and timeline.keeps_audio_timing(t.get("filters"))), None)
        try:
            m = sound.music(music["source"], cancel=cancel) if music else None
        except (OSError, RuntimeError, ValueError):
            m = None
        if m and m.get("beats"):
            near = lambda marks: min(marks, key=lambda t: abs(t - landing), default=None)
            say = lambda t: "on" if abs(landing - t) < 0.5 / fps else f"{abs(landing - t):.2f} s {'after' if landing > t else 'before'}"
            beat = near(sound_checks.track_beats(music, m))
            bar = near(sound_checks.track_beats(music, {**m, "beats": m["bars"]}) if m.get("bars") else [])
            if beat is not None:
                lines.append(f"{what} lands at {landing:.2f} s: {say(beat)} a beat of {Path(music['source']).name} "
                             f"({beat:.2f} s)" + (f", {say(bar)} a bar ({bar:.2f} s)" if bar is not None else ""))
    return lines


def lifted(block: list | None, H: str, h: str) -> str:
    """Where the top of a picture h high goes in a frame H high, as an ffmpeg expression of those two names: centred,
    unless its bottom edge would fall in the caption block (`block`, [top, bottom] as shares of the frame's height,
    with 0.02 around it). It then moves up to end 0.02 above the captions when that leaves 0.06 of the frame or more
    above it, and otherwise down so the captions sit on it."""
    centred = f"({H}-{h})/2"
    if not block:
        return centred
    lo, hi = block[0] - 0.02, block[1] + 0.02
    up, down = f"{lo:.4f}*{H}-{h}", f"min({hi:.4f}*{H},{H})-{h}"
    return f"if(between(({H}+{h})/2,{lo:.4f}*{H},{hi:.4f}*{H}),if(gte({up},0.06*{H}),{up},{down}),{centred})"


def placed_region(src: tuple, size: tuple, block: list | None) -> tuple:
    """The foreground rectangle of a pad or blur fit, as frame fractions for subject detection.
    Match placed's aspect-preserving scale, lifted caption clearance and even overlay coordinates."""
    w, h = size
    pw, ph = fitted_size(src, size)
    y = (h - ph) / 2
    if block:
        lo, hi = round(block[0] - 0.02, 4) * h, round(block[1] + 0.02, 4) * h
        if lo <= y + ph <= hi:
            y = lo - ph if lo - ph >= 0.06 * h else min(hi, h) - ph
    return ((w - pw) // 4 * 2 / w, int(y) // 2 * 2 / h, pw / w, ph / h)


def picture_window(n, first, end):
    """Drop clips outside the window, retaining local filter/transition history and the global output clock."""
    if n["filters"]:  # an arbitrary final filter can inspect past or future frames
        return n, 0
    fps = timeline.rate(n)
    video = []
    for k, c in enumerate(n["video"]):
        if c["start"] >= end or c["start"] + c["frames"] <= first:
            continue
        c = dict(c)
        if c["kind"] == "title" and c["background"] == "blur" and "title_base" not in c:
            c["title_base"] = _title_base(n["video"], k, fps)
        video.append(c)
    head = video[0]
    origin = head["start"]
    skip = min(first, video[1]["start"] if len(video) > 1 else first) - origin
    base = head.get("title_base", head)
    animated = plays(base.get("image")) or plays(base.get("background"))
    still = head["kind"] in ("color", "title", "image")
    numbered = head["kind"] == "sequence" and head["speed"] == 1 and not head["reverse"] and Fraction(head["sequence"]["fps"]) == fps
    placed = head["focus"] != "follow" or "crop_path" in head
    plain = not animated and not head["filters"] and not head["zoom"] and placed and not head.get("camera")
    seekable = plain and skip > 2 * fps and head["kind"] == "clip" and not head["reverse"] and head["speed"] == 1 and not head.get("smooth")
    if seekable:
        head.update(seek=head["in"] + float(skip / fps) - 1, skip_frames=skip)
    if skip and (still or numbered or seekable) and plain:
        if numbered:
            start, stop = sequence.source_range(head)
            # Cumulative timeline rounding can leave one more output frame holding the last source frame.
            head["in"] = float(min(start + skip, stop - 1) / fps)
        if head.get("motion"):
            head["motion_offset"] = skip
        origin += skip
        head["frames"] -= skip
    head["transition"] = None
    overlays = []
    for o in n["overlays"]:
        a, b = timeline.overlay_frames(o, fps)
        if b > first and a < end:
            overlays.append(o)
    return {**n, "video": video, "overlays": overlays, "frames": end - origin,
            "has_transition": any(c["transition"] for c in n["video"])}, origin


# Spatial filters must carry associated RGB and coverage together until the source is fitted.
PREMULTIPLY = "format=gbrap16le,premultiply=inplace=1:planes=7"
UNPREMULTIPLY = "format=gbrap16le,unpremultiply=inplace=1:planes=7,format=rgba"
# Left to itself, ffmpeg takes a layer's colours as already mixed with black once another picture in the graph is, and darkens it.
OVER = "overlay=alpha=straight"


def _again(path, seconds) -> tuple[list[str], str]:
    """What makes FFmpeg play a picture file over and over for so many seconds: options before the file and a filter behind it. It
    hangs when it is told to read an animated WebP or PNG again."""
    if not plays(path):
        return [], ""
    return (["-stream_loop", "-1", "-t", seconds], "") if str(path).lower().endswith(".gif") else ([], "loop=-1:32767,")


def _in_709(o) -> bool:
    """Whether a video or a picture on top reaches the frame in BT.709, as one in HDR does too."""
    return "sequence" not in o and bool(o.get("hdr") or probe(footage.file_of(o)).get("matrix") == "bt709")


def _drawn(c) -> list[str]:
    """How this version draws what an older one drew in another way: the blurred surround of a picture, which used to keep sharper
    shapes and harder colours, a look, which used to be slightly green, a camera move, whose colours used to be converted last, a
    steadied shot, by the version that planned its path, smooth motion, by the version that drew it, an HDR recording with
    transparency or on top, whose lower part used to be missing, a card over a blurred shot, which used to be nearly grey and
    without the shot's own filters, look and zoom, a picture on top, which used to be slightly darker, a movie in other primaries,
    which used to be paler, and an animated WebP or PNG, which used to stand still. Frames from then are not used again beside new ones."""
    blurred = c.get("fit") == "blur" or c.get("background") == "blur"
    clear = blurred and (c.get("alpha") or c.get("image") and probe(c["image"])["alpha"])
    return (["defocus-v5"] * blurred + ["straight"] * bool(clear) + ["tones"] * bool(c.get("look"))
            + ["move-v2"] * bool(c.get("camera")) + [f"steady-v{stabilize.VERSION}"] * bool(c.get("stabilize"))
            + [f"smooth-v{smooth.VERSION}"] * bool(c.get("smooth")) + ["whole"] * bool(c.get("hdr") and (c["kind"] == "media" or c.get("alpha")))
            + ["card-v2"] * (c["kind"] == "title" and blurred) + ["layer-v2"] * (c["kind"] == "media" and _in_709(c))
            + ["plays"] * any(_again(p, "")[1] for p in (c.get("image"), c.get("background"), c.get("still") and c["path"]))
            + ["p3" if told == "smpte432" else told for told in (
                c["kind"] in ("clip", "freeze", "media") and "sequence" not in c and probe(footage.file_of(c)).get("primaries"),) if told])


def _defocus(tag, w, h, edges):
    """Blend a soft edge field into the cover blur without repeating a second sharp subject. The dimming counts in video levels,
    also for a photo or a recording that keeps full range. The blur counts in the pixels of 4:2:0, also for a picture whose
    colours are not halved, such as a PNG."""
    bw, bh = fitted_size((w, h), (30, 30), cover=True, div=2)
    cover = (f"scale={bw}:{bh}:force_original_aspect_ratio=increase:flags=area:out_range=tv,format=yuv420p,"
             f"crop={bw}:{bh},boxblur=lr=5:lp=2:cr=2:cp=2")
    if edges:
        # Average the outer strips, soften across the centre behind the
        # subject, and work at thumbnail size until the last scale.
        if edges == "vertical":
            small, first, last, stack = f"{bw}:72", "iw:2:0:0", "iw:2:0:ih-2", "vstack"
        else:
            small, first, last, stack = f"72:{bh}", "2:ih:0:0", "2:ih:iw-2:0", "hstack"
        cover = (f"split[{tag}all][{tag}edge];[{tag}all]{cover}[{tag}soft];"
                 f"[{tag}edge]scale={small}:flags=area:out_range=tv,split[{tag}l][{tag}r];"
                 f"[{tag}l]crop={first}[{tag}lo];[{tag}r]crop={last}[{tag}hi];"
                 f"[{tag}lo][{tag}hi]{stack},scale={bw}:{bh}:flags=neighbor,"
                 f"boxblur=lr=4:lp=2:cr=2:cp=2[{tag}colors];"
                 f"[{tag}soft][{tag}colors]blend=all_opacity=.35")
    # Dim bright regions while retaining colour in dark canvases.
    return (cover + ",lutyuv=y='val-clip((val-44)*.5,0,29)':u='.92*(val-128)+128.5':v='.92*(val-128)+128.5',"
            f"scale={w}:{h}:flags=bilinear,setsar=1")


def panel_layout(clip, size, top):
    """Stack a chart above its notes only when both can grow on a phone."""
    chart, *notes = clip["slide_panels"]
    w, h = size
    width = clip["slide_window"][2]
    base = w / width
    # Reserve the minimum legible sizes before allocating whitespace. Space
    # for the captions counts twice, with single gaps above and between tiles.
    minimum = 2 * math.ceil(chart[3]*1.1*base/2)
    note_height = max(p[3] for p in notes)
    required = minimum + 2 * math.ceil(note_height*base/2)
    gap = int(min(.013*h, (top*h-required)/4))//2*2
    if gap < .006*h:
        return None
    room = int(top*h)//2*2 - 2*gap
    available = room-2*gap
    shared = available/(chart[3]+note_height)
    ratio = min((.98*w-gap*(len(notes)-1)) / sum(p[2] for p in notes),
                1.32*base, shared, (available-minimum)/note_height)
    def dims(box, scale):
        return tuple(int(side * scale) // 2 * 2 for side in box[2:])
    sizes = [dims(item, ratio) for item in notes]
    foot = max(sh for sw, sh in sizes)
    large = min(.96*w/chart[2], (available-foot)/chart[3])
    if (large < 1.1*base or any(min(sw, sh) < 8 or sw < box[2]*base or sh < box[3]*base
                               for (sw, sh), box in zip(sizes, notes))):
        return None
    return [dims(chart, large), *sizes], foot, gap, (room+gap)//2


def blend_patch(parts: list, cur: str, k: int, mode: str, box: tuple, size: tuple, moving: tuple | None = None) -> str:
    """Blend the fitted foreground into the intersecting region of the active backdrop frames. A moving foreground
    has a patch `box` that holds every place it goes, and `moving`, the x and y expressions that put the top left
    of the foreground there each frame."""
    bx, by, bw, bh = box
    w, h = size
    # Match the 4:2:0 overlay's placement on even coordinates, including a centred contain fit.
    left, top = bx // 2 * 2, by // 2 * 2
    pw, ph = (bw + 1) // 2 * 2, (bh + 1) // 2 * 2
    cw, ch = min(pw, w - left), min(ph, h - top)
    px = f"trunc(({bx % 2}+({bw}-iw)/2)/2)*2"
    py = f"trunc(({by % 2}+({bh}-ih)/2)/2)*2"
    # Blend unassociated SDR RGB. Composite the result with the effective matte at full
    # chroma resolution, then average back to the delivery grid. This keeps hidden RGB
    # from bleeding into neighbouring opaque pixels at a transparent edge.
    parts.append(f"[{cur}]split[under{k}][region{k}]")
    bg = f"[region{k}]crop={cw}:{ch}:{left}:{top},scale=flags=neighbor,format=yuv444p"
    fg = f"[o{k}]pad={pw}:{ph}:'{px}':'{py}':color=black@0,crop={cw}:{ch}:0:0:exact=1"
    if moving:  # drawn on a clear patch, which copies its straight colour and coverage exactly
        fg = (f"[o{k}]split[o{k}a][o{k}b];[o{k}a]lutrgb=r=0:g=0:b=0:a=0,scale={cw}:{ch}:flags=neighbor[canvas{k}];"
              f"[canvas{k}][o{k}b]{OVER}:x='{moving[0]}':y='{moving[1]}':format=rgb")
    if mode == "normal":
        parts += [f"{bg}[patch{k}]", f"{fg}[covered{k}]"]
    else:
        ffmpeg_mode = "addition" if mode == "add" else mode
        # Match the foreground's preroll at PTS -1, even for a preview starting after its EOF.
        parts += [f"{bg},split[patch{k}][rgb{k}]", f"[rgb{k}]format=gbrp,tpad=start=1,setpts='if(N,PTS-1,-1)'[back{k}]",
                  f"{fg},split[col{k}][matte{k}]", f"[col{k}]format=gbrp[front{k}]", f"[matte{k}]alphaextract[alpha{k}]",
                  f"[back{k}][front{k}]blend=all_mode={ffmpeg_mode}:shortest=1,format=rgba[mixed{k}]",
                  f"[mixed{k}][alpha{k}]alphamerge=shortest=1[covered{k}]"]
    # End the converted patch with its foreground. The outer overlay passes through the remaining backdrop.
    parts.append(f"[patch{k}][covered{k}]{OVER}:format=yuv444:shortest=1,"
                 f"scale=flags=area,format=yuv420p[layer{k}]")
    parts.append(f"[under{k}][layer{k}]{OVER}:x={left}:y={top}:eof_action=pass[b{k}]")
    return f"b{k}"


def _alpha_fades(layer, duration):
    intro, outro = timeline.overlay_fades(layer)
    if intro:
        yield f"fade=t=in:st=0:d={intro:g}:alpha=1"
    if outro:
        yield f"fade=t=out:st={max(0.0, duration - outro):.3f}:d={outro:g}:alpha=1"


def graph(n: dict, block: list | None = None, *, origin=0, text=(), tmp=None, cancel=None, pcm=None) -> tuple[list[str], str]:
    """ffmpeg inputs and the filter graph that draws the timeline's picture into [vout], before text. A picture that
    leaves part of the frame is placed clear of the caption block `block` (lifted). The `text` filters draw the
    words between the overlays below them and those above_captions. A looped sequence links its frames in `tmp`."""
    w, h = n["size"]
    fps = timeline.rate(n)
    rate, sec = n["fps"], lambda f: f"{float(f / fps):.6f}"
    clock = f"settb={fps.denominator}/{fps.numerator}"
    held = lambda frames: f"loop=-1:1,{clock},setpts=N,fps={rate},trim=end_frame={frames}"  # one picture for that many frames
    # One picture that ends by itself. Without it a later filter can close the file before its end is read, and ffmpeg 9 then
    # sometimes waits for that file forever.
    single = "loop=-1:1,trim=end_frame=1"
    ins, parts, count = [], [], [0]

    def source(c: dict, course=None) -> str:
        k = count[0]
        count[0] += 1
        if c["kind"] == "title" and c.get("motion"):
            target = Path(tmp) / f"motion{k}.mp4"
            # Stop at the last requested frame unless a filter needs later input.
            visible = n["frames"] + origin - c["start"] - c.get("motion_offset", 0)
            length = c["frames"] if c["filters"] or c["zoom"] else min(c["frames"], visible)
            levels = kinetic.spectrum(pcm, c, fps, length, cancel) if kinetic.reactive(c) else None
            kinetic.draw_clip(c, (w, h), fps, target, length, cancel, levels=levels)
            ins.extend(["-i", str(target)])
        elif c["kind"] == "sequence":
            first, stop = sequence.source_range(c)
            ins.extend(sequence.inputs(c["sequence"], first, stop - first, c["speed"]))
            if course:
                return f"[{k}:v:0]null{stabilize.filters(c, course, tmp)[1]},"
        elif c["kind"] == "clip":
            args, clock_filter = smooth.reading(c, fps, cancel) if c.get("smooth") else \
                picture_input(c["source"], c["in"], c, near=c.get("seek"), speed=c["speed"])
            ins.extend(args)
            ahead, after = stabilize.filters(c, course, tmp, smooth.drawn(c, fps, cancel) if c.get("smooth") else None) \
                if course else ("", "")
            return f"[{k}:v:0]{ahead}{clock_filter}{after},"
        elif c["kind"] == "freeze":
            args, hold = held_frame(c["source"], c["at"], c, steady=stabilize.filters({**c, "in": c["at"]}, course, tmp) if course else ("", ""))
            ins.extend(args)
            return f"[{k}:v:0]{hold},"
        elif c["kind"] == "image":
            again, loop = _again(c["image"], sec(c["frames"] + 2))
            ins.extend([*again, "-i", photo(c["image"], cancel=cancel)])
            return f"[{k}:v:0]{loop}"
        else:
            # one frame, converted from RGB for its exact colour
            ins.extend(["-f", "lavfi", "-i", f"color=c=0x{c['color'].lstrip('#')[:6]}:s={w}x{h}:r={rate},trim=end_frame=1,format=gbrp,{bt709()}"])
        return f"[{k}:v:0]"

    def cropped(fx, fy, cw: int, ch: int, k: float = 1.0) -> str:
        """The picture filling cw x ch: scaled up (k times more for a steady zoom), then a window that size centred on
        the focus point, kept inside it."""
        return (f"scale={round(cw * k / 2) * 2}:{round(ch * k / 2) * 2}:force_original_aspect_ratio=increase,"
                f"crop={cw}:{ch}:'max(0,min(iw-ow,{fx}*iw-ow/2))':'max(0,min(ih-oh,{fy}*ih-oh/2))'")

    def zoomed(z: list, fx, fy, zw: int, zh: int, frames: int, associated=False, still=False) -> str:
        """A push in or out over the clip, from z[0] to z[1], toward the focus point."""
        # Keep coverage and colour at full resolution and avoid ringing on sharp alpha edges.
        scale = f"scale={2 * zw}:{2 * zh}" + (":flags=bilinear,format=yuva444p" if associated else "") + (f",{held(frames)}" if still else "")
        return (f"{scale},zoompan=z='{z[0]}+({z[1]}-{z[0]})*on/{max(1, frames - 1)}':x='(iw-iw/zoom)*{fx}'"
                f":y='(ih-ih/zoom)*{fy}':d=1:s={zw}x{zh}:fps={rate}")

    def push(c: dict, frames: int, still=False) -> list[str]:
        """A clip's zoom. A split zooms each crop itself."""
        if not c["zoom"] or timeline.split(c):
            return []
        fx, fy = (0.5, 0.5) if c["focus"] == "follow" else c["focus"]
        return [zoomed(c["zoom"], fx, fy, w, h, frames, still=still)]

    def placed(label: str, f: str, c: dict, tag: str, associated=False) -> str:
        """The picture brought by `f` to a size that leaves part of the frame, lifted clear of the captions, over the
        clip's background: a colour, a blurred copy of the picture, or a picture file."""
        bg = "blur" if c["fit"] == "blur" else c.get("background") or "#000000"
        x, y = "(W-w)/2", lifted(block, "H", "h")
        options = ""
        if associated:
            f += "," + UNPREMULTIPLY
            # Keep placement on the delivery grid, but composite coverage before subsampling colour.
            x, y = f"2*trunc(({x})/2)", f"2*trunc(({y})/2)"
            options = ":format=yuv444,scale=flags=area,format=yuv420p"
        elif bg == "blur" and c.get("hdr"):  # it is brought to SDR with its background, from all ten bits
            options = ":format=yuv420p10"
        if bg.startswith("#"):  # a colour source rather than pad, so the colour shows through a transparent picture too
            pic = source({"kind": "color", "color": bg})
            parts.append(f"{pic}{held(c['frames'])},setsar=1[{tag}bg];{label}{f}[{tag}fg]")
        elif bg == "blur" and c.get("auto_surround"):
            # A soft field of colours from the whole shot, without duplicating
            # faces or titles. Downsample before blurring even on a 4K canvas.
            parts.append(f"{label}split[{tag}a][{tag}b];[{tag}a]scale=12:12:flags=area:out_range=tv,format=yuv420p,"
                         f"boxblur=lr=2:lp=2:cr=1:cp=2,lutyuv=y='val-40.3':u='.76*(val-128)+128.5':v='.76*(val-128)+128.5',"
                         f"scale={w}:{h}:flags=bilinear,setsar=1[{tag}bg];[{tag}b]{f}[{tag}fg]")
        elif bg == "blur":
            field = _defocus(tag, w, h, c.get("blur_edges"))
            parts.append(f"{label}split[{tag}a][{tag}b];[{tag}a]{field}[{tag}bg];[{tag}b]{f}[{tag}fg]")
        else:
            pic, fill = source({"kind": "image", "image": bg, "frames": c["frames"]}), f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1"
            fill = f"fps={rate},trim=end_frame={c['frames']},{fill}" if plays(bg) else f"{fill},{held(c['frames'])}"
            parts.append(f"{pic}{fill}[{tag}bg];{label}{f}[{tag}fg]")
        parts.append(f"[{tag}bg][{tag}fg]{OVER}:x='{x}':y='{y}'{options}[{tag}f]")
        return f"[{tag}f]"

    def fitted(label: str, c: dict, tag: str, associated: bool, repeat: str = "") -> str:
        """Filters that bring a picture to the output size the way the clip asks, from `label` to a new label."""
        if associated:
            parts.append(f"{label}{PREMULTIPLY}[{tag}associated]")
            label = f"[{tag}associated]"
        if c.get("camera"):  # the window moving in the picture's own pixels
            if associated:
                return placed(label, camera_filter(c, (w, h), associated, repeat), c, tag, associated)
            parts.append(f"{label}{camera_filter(c, (w, h), repeat=repeat)}[{tag}f]")
            return f"[{tag}f]"
        if timeline.split(c):  # two crops, each around its point and zoomed on its own, stacked or side by side
            stacked = timeline.halves((w, h))[0] == "top"
            a = (h if stacked else w) // 4 * 2  # even sizes, as the encoder needs
            sizes = [(w, a), (w, h - a)] if stacked else [(a, h), (w - a, h)]
            z = c.get("zoom")
            steady = z and z[0] == z[1]  # a tighter crop centred on the point; a push in or out goes toward it
            each = [cropped(x, y, pw, ph, z[0] if steady else 1.0) + (f",{zoomed(z, x, y, pw, ph, c['frames'], associated)}" if z and not steady else "")
                    for (x, y), (pw, ph) in zip(c["focus"], sizes)]
            parts.append(f"{label}split[{tag}a][{tag}b];[{tag}a]{each[0]}[{tag}p];[{tag}b]{each[1]}[{tag}q];"
                         f"[{tag}p][{tag}q]{'vstack' if stacked else 'hstack'}[{tag}split]")
            return placed(f"[{tag}split]", "null", c, tag, associated) if associated else f"[{tag}split]"
        fx, fy = (0.5, 0.5) if c["focus"] == "follow" else c["focus"]
        if follow.moves(c):
            path, native, window = follow_expr(c, float(fps), (w, h))
            fx = "(" + path + ")"
            if window > native + 0.01:  # the subject needs more than the frame holds: show the picture a little
                fw = round(w * 1 / window / 2) * 2  # smaller, on the background, and follow inside it
                return placed(label, f"scale={fw}:-2,crop={w}:'min(ih,{h})':'max(0,min(iw-ow,{fx}*iw-ow/2))':'(ih-oh)/2'", c, tag, associated)
        if c.get("slide_panels") and block and (plan := panel_layout(c, (w, h), block[0])):
            sizes, foot, gap, center = plan
            count = len(sizes)
            inputs = [f"[{tag}panel{i}]" for i in range(count)]
            parts.append(f"{label}split={count}" + "".join(inputs))
            rows = []
            for i, (tile, crop, size) in enumerate(zip(inputs, c["slide_panels"], sizes)):
                x, y, cw, ch = crop
                tw, th = size
                name = f"[{tag}piece{i}]"
                if i:
                    align = "oh-ih" if th < foot*.45 else "0"
                    extra = f"pad={tw+(gap if i>1 else 0)}:{foot}:ow-iw:{align}"
                else:
                    extra = f"pad={w}:{th+gap}:(ow-iw)/2:0"
                parts.append(f"{tile}crop={cw}:{ch}:{x}:{y},scale={tw}:{th},setsar=1,{extra}{name}")
                rows.append(name)
            stack = f"hstack=inputs={count-1}," if count > 2 else ""
            parts.append("".join(rows[1:])+f"{stack}pad={w}:{foot}:(ow-iw)/2:0[{tag}notes]")
            parts.append(f"{rows[0]}[{tag}notes]vstack,pad={w}:{h}:0:{center}-ih/2[{tag}f]")
            return f"[{tag}f]"
        if c.get("caption_safe") == "lower_third" and block and .45 <= block[0] < block[1] <= .70:
            parts.append(f"{label}scale={w}:{h},setsar=1[{tag}f]")
            return f"[{tag}f]"
        if c.get("caption_safe") and block and block[0] > .32:
            # Fit above the first line. Keep the surround quiet on data-heavy shots.
            room = int((block[0] - .025) * h) // 2 * 2
            y = f"'min({room}-ih,(oh-ih)/2)'" if h >= w else f"({room}-ih)/2"
            parts.append(f"{label}scale={w}:{room}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                         f"pad={w}:{h}:(ow-iw)/2:{y}:color=black,setsar=1[{tag}f]")
            return f"[{tag}f]"
        if window := c.get("auto_window"):
            fw, fh = fitted_size(window[2:], (w, h), div=2)
            _, y, _, _ = placed_region(window[2:], (w, h), block)
            x = (w - fw) // 4 * 2
            top = min(h - fh, max(0, round(y * h)))
            fill = f"fillborders=left={x}:right={w-fw-x}:top={top}:bottom={h-fh-top}:mode=smear"
            parts.append(f"{label}scale={fw}:{fh},pad={w}:{h}:{x}:{top},{fill},setsar=1[{tag}f]")
            return f"[{tag}f]"
        # Without room beside the picture there is no background to draw.
        if c["fit"] in ("pad", "blur") and (associated or c["filters"] or c.get("hdr") or fitted_size(auto_frame.picture_size(c), (w, h)) != (w, h)):
            return placed(label, f"scale={w}:{h}:force_original_aspect_ratio=decrease", c, tag, associated)
        if associated:
            return placed(label, cropped(fx, fy, w, h), c, tag, associated)
        parts.append(f"{label}{cropped(fx, fy, w, h)}[{tag}f]")
        return f"[{tag}f]"

    def blend_window(cur, k, mode, box, first, end, moving=None):
        # segment routes frames in order. Trimming a second copy of the backdrop would queue
        # its whole lead-in while the final overlay waits for the first blended frame.
        start, stop = max(0, first - origin), min(n["frames"], end - origin)
        if start >= stop or box[0] >= w or box[1] >= h:
            parts.append(f"[o{k}]nullsink")
            return cur
        cuts = [frame for frame in (start, stop) if 0 < frame < n["frames"]]
        if not cuts:
            return blend_patch(parts, cur, k, mode, box, (w, h), moving)
        segments = [f"s{k}_{j}" for j in range(len(cuts) + 1)]
        parts.append(f"[{cur}]segment=frames={'|'.join(map(str, cuts))}" + "".join(f"[{s}]" for s in segments))
        active = 1 if start else 0
        segments[active] = blend_patch(parts, segments[active], k, mode, box, (w, h), moving)
        for j, segment in enumerate(segments):
            parts.append(f"[{segment}]setpts=PTS-STARTPTS[part{k}_{j}]")
        joined = "".join(f"[part{k}_{j}]" for j in range(len(segments)))
        parts.append(f"{joined}concat=n={len(segments)}:v=1:a=0,{clock},setpts=N+{origin}[joined{k}]")
        return f"joined{k}"

    def playing(c) -> str:
        """A clip's pictures at the rate of the movie. One extra source frame lets fps emit a picture even for a cut in the held tail."""
        timing = f"tpad=stop_mode=clone:stop=1,fps={rate}"
        if "seek" in c:
            timing += f",tpad=stop_mode=clone:stop=-1,trim=start_pts={c['skip_frames']},setpts=PTS-STARTPTS"
        else:
            timing += ":start_time=0,tpad=stop_mode=clone:stop=-1"
        return f"{timing},trim=end_frame={c['frames']}" + (",reverse" if c["reverse"] else "")

    labels = []
    for k, c in enumerate(n["video"]):
        tag, frames = f"c{k}", c["frames"]
        shot = c.get("title_base") or _title_base(n["video"], k, fps) if c["kind"] == "title" and c["background"] == "blur" else None
        base = {**shot, "frames": frames} if shot else {**c, "kind": "color", "color": c["background"]} if c["kind"] == "title" else c
        course = stabilize.course(base, cancel) if base.get("stabilize") else None
        whole = (shot or {}).get("whole")
        label = source(c if c.get("motion") else whole or shot or base, course)
        if ended := shot and plays(shot.get("image")):  # the card holds the picture that a GIF ended on
            label += f"fps={rate},tpad=stop_mode=clone:stop={shot['frames']},trim=start_frame={shot['frames'] - 1},"
        if base["kind"] == "sequence":
            # The selected source frames already have their playback rate. Extend the last one before fps
            # so even a selection shorter than half an output frame has a picture to show.
            head = f"tpad=stop_mode=clone:stop=-1,fps={rate},trim=end_frame={frames}" + (",reverse" if base["reverse"] else "")
        elif base["kind"] == "clip":
            head = playing(base)
        elif base["kind"] == "image" and plays(base["image"]) and not ended:
            head = f"fps={rate},tpad=stop_mode=clone:stop={frames},trim=end_frame={frames}"
        else:  # a motion title comes as a movie of its own
            head = f"fps={rate},trim=end_frame={frames}" if c.get("motion") else held(frames)
        # A still picture is fitted and coloured once, then repeated, unless something on the way changes from frame to frame.
        cam = base.get("camera")
        moving = bool(cam) and cam["windows"][0] != cam["windows"][1]
        still = base["kind"] in ("image", "freeze") and not (
            plays(base.get("image")) and not ended or plays(base.get("background")) or c["filters"] or base.get("hide")
            or moving and base.get("background") == "blur" or timeline.split(base) and base["zoom"])
        if still:
            head, base = single, base if moving else {**base, "frames": 1}
        grade = colour_grade.filters(c, tmp)
        pic = base["kind"] != "color"
        associated = bool(base.get("alpha") or "sequence" in base and (base["filters"] or c["filters"]))  # it can be transparent
        # a picture placed over a colour or card of the agent's (fit pad, or a follow crop that widened) is graded and
        # brought to SDR on its own, so the background keeps its colours; a blurred copy of itself is graded with it
        shows = base.get("fit") == "pad" or (associated and base.get("fit") == "crop") or (
            follow.moves(base) and (lambda _, native, window: window > native + 0.01)(*follow_expr(base, float(fps), (w, h))))
        over = pic and shows and base.get("background") != "blur"
        own = [c["filters"], grade if over else ""]  # before it is fitted
        if c["filters"] and not pic:
            own.append(f"scale={w}:{h}")
        if shot:
            look = colour_grade.filters(shot, tmp)
            own = [look if over else "", *own]
            if whole:  # as in the shot itself, which holds the last picture that they give
                head, last = playing(whole), whole["frames"]
                own = [f"{clock},{shot['filters']},fps={rate},tpad=stop_mode=clone:stop=-1,tpad=stop={last},"
                       f"trim=start_frame={last - 1}:end_frame={last},{held(1 if still else frames)}", *own]
            elif pic and shot["filters"]:  # they draw the shot's last picture at its time there, and some wait for a few more
                head = "loop=-1:1,trim=end_frame=4"
                own = [f"{clock},setpts=N+{shot['frames'] - 1},{shot['filters']},tpad=stop=1,{held(1 if still else frames)}", *own]
        own = "".join(f",{x}" for x in own if x)
        to_sdr = sdr(base.get("hdr"), alpha=bool(base.get("alpha_decoder")))  # at the output size, unless the clip's own filters
        # need the SDR picture, or a background would be read as HDR with it, or a camera reads 8-bit pictures
        if course:  # steadied in SDR
            to_sdr = ""
        early = to_sdr if own or over or base.get("camera") else ""
        # a camera counts the clip's frames as they reach it: after filters of the clip's own, one picture per frame
        steady = f",fps={rate},tpad=stop_mode=clone:stop=-1,tpad=stop={frames},trim=end_frame={frames},setpts=N" \
            if base.get("camera") and pic and c["filters"] else ""
        if base.get("hide"):  # before anything else changes the picture
            count_shown = frames if c["filters"] else min(frames, n["frames"] + origin - max(origin, c["start"]))
            label, head = hide.cover(parts, f"{label}{head},", whole or base, fps, whole["frames"] if whole else count_shown, Path(tmp), tag,
                                     cancel, course), "null"
        parts.append(f"{label}{head}{early},setpts=PTS-STARTPTS{own}{steady}[{tag}h]")
        label = fitted(f"[{tag}h]", base, tag, associated, f"{held(frames)}," if still and moving else "") if pic else f"[{tag}h]"
        tail = [to_sdr[1:]] if to_sdr and not early else []
        if shot:  # blurred and darkened under the card's text
            tail += [*push(shot, 1), *[look] * bool(look and not over), bt709("yuv444p"),  # drawbox fades each halved colour four times
                     f"boxblur=lr={max(2, min(w, h) // 40)}:lp=2", "drawbox=x=0:y=0:w=iw:h=ih:color=black@0.55:t=fill"]
        tail += (pushed := push(c, frames, still))
        if grade and not over:
            tail.append(grade)
        if c["filters"]:
            # Keep the cut on its frame. Hold the last filtered picture, or show black if the filter emitted none.
            tail += [f"fps={rate}", "tpad=stop_mode=clone:stop=-1", f"tpad=stop={frames}", f"trim=end_frame={frames}", "setpts=N"]
        parts.append(f"{label}{','.join(tail + ['setsar=1', bt709(), held(frames) if still and not (pushed or moving) else clock])}[{tag}]")
        labels.append(tag)

    groups = []  # runs of clips joined by straight cuts; a transition starts a new run
    for k, c in enumerate(n["video"]):
        if c["transition"] or not groups:
            groups.append([k])
        else:
            groups[-1].append(k)
    names = []
    for j, g in enumerate(groups):
        if len(g) == 1:
            names.append(labels[g[0]])
        else:
            # concat estimates a one-frame segment as zero duration. Number the joined CFR frames
            # directly so hard cuts and subsequent transitions keep their timeline frame numbers.
            parts.append("".join(f"[{labels[k]}]" for k in g) + f"concat=n={len(g)}:v=1:a=0,{clock},setpts=N[g{j}]")
            names.append(f"g{j}")
    cur, have = names[0], sum(n["video"][k]["frames"] for k in groups[0])
    for j, g in enumerate(groups[1:], 1):
        t = n["video"][g[0]]["transition"]
        parts.append(f"[{cur}][{names[j]}]xfade=transition={XFADE.get(t['type'], t['type'])}:duration={sec(t['frames'])}:offset={sec(have - t['frames'])}[x{j}]")
        cur, have = f"x{j}", have - t["frames"] + sum(n["video"][k]["frames"] for k in g)
    # xfade works in 4:4:4. Keep its chroma conversion even if this window falls between transitions.
    working = "format=yuv444p," if n.get("has_transition") or any(c["transition"] for c in n["video"]) else ""
    parts.append(f"[{cur}]{working}format=yuv420p,fps={rate},trim=end_frame={n['frames']},setpts=PTS-STARTPTS+{origin}[base]")
    cur = "base"
    # A media overlay reads its file and, on a plain colour of its own, that colour. _encode adds the mix, then the voices.
    sound_at = count[0] + sum(1 + bool(o.get("background")) for o in n["overlays"] if o["kind"] == "media")

    def pixels(box) -> tuple[int, int, int, int]:
        return round(box[0] * w), round(box[1] * h), round(box[2] * w), round(box[3] * h)

    def track(o, lo, hi) -> list:
        """A moving overlay's box in pixels at frame lo, then at each later frame before hi where it changes."""
        a, b = timeline.overlay_frames({"start": o["move"]["during"][0], "end": o["move"]["during"][1]}, fps)
        out = [(lo, pixels(timeline.box_at(o, lo, fps)))]
        for f in range(max(lo + 1, a), min(hi, b)):
            box = pixels(timeline.box_at(o, f, fps))
            if box != out[-1][1]:
                out.append((f, box))
        return out

    def stepped(steps, pick, zero: int) -> str:
        """An expression of t, on a clock that reads 0 at timeline frame `zero`, holding pick(value) from the frame of
        each (frame, value) step on. It searches the steps by halves: ffmpeg refuses an expression 99 terms deep."""
        held = [(f, pick(value)) for f, value in steps]
        held = held[:1] + [step for step, before in zip(held[1:], held) if step[1] != before[1]]

        def search(lo: int, hi: int) -> str:
            if hi - lo == 1:
                return str(held[lo][1])
            mid = (lo + hi) // 2
            return (f"if(lt(t,{float((held[mid][0] - zero - Fraction(1, 2)) / fps):.6f}),"
                    f"{search(lo, mid)},{search(mid, hi)})")
        return search(0, len(held))

    texted = not text
    for k in sorted(range(len(n["overlays"])), key=lambda k: bool(n["overlays"][k].get("above_captions"))):
        o = n["overlays"][k]
        if not texted and o.get("above_captions"):  # the words go over the overlays listed below them
            parts.append(f"[{cur}]{','.join(text)}[texted]")
            cur, texted = "texted", True
        first, end = timeline.overlay_frames(o, fps)
        enable = f"gte(n,{first - origin})*lt(n,{end - origin})"
        if o["kind"] == "waveform":
            bx, by, bw, bh = (round(o["box"][0] * w), round(o["box"][1] * h), round(o["box"][2] * w), round(o["box"][3] * h))
            dur = o["end"] - o["start"]
            # showwaves draws at the timeline's rate itself; an fps filter after it made ffmpeg 9 repeat the last
            # picture for over half an hour of frames, which used up the Mac's memory on a 1080x1920 render
            f = [f"atrim=start={o['start']:.3f}:end={o['end']:.3f}", "asetpts=PTS-STARTPTS", "aformat=channel_layouts=mono",
                 f"showwaves=s={bw}x{bh}:mode=cline:rate={rate}:scale=sqrt:draw=full:colors=0x{o['color'].lstrip('#')}",
                 "format=rgba"]
            if o["opacity"] < 1:
                f.append(f"colorchannelmixer=aa={o['opacity']:g}")
            f.extend(_alpha_fades(o, dur))
            parts.append(f"[{sound_at + (o['waveform'] == 'voices')}:a:0]{','.join(f)},{clock},setpts=PTS-STARTPTS+{first}[o{k}]")
            parts.append(f"[{cur}][o{k}]{OVER}:x={bx}:y={by}:enable='{enable}'"
                         f":eof_action=pass[b{k}]")
            cur = f"b{k}"
            continue
        if o["kind"] != "media":
            continue
        i, dur = count[0], o["end"] - o["start"]
        count[0] += 1
        skip, speed, loop = 0, o.get("speed", 1), o.get("loop", False)
        played = dur * speed  # seconds of the source on screen
        if seq := o.get("sequence"):
            offset = sequence.boundary(seq, o["in"])
            if loop:  # one pass of its frames from the in point, which image2 reads again from the first
                folder = Path(tmp) / f"loop{k}"
                folder.mkdir()
                ext = Path(seq["pattern"]).suffix
                for j in range(seq["count"] - offset):
                    (folder / f"{j:08d}{ext}").symlink_to(sequence.frame_path(seq, offset + j))
                pace = sequence.playback_rate(seq, speed)
                ins.extend(["-f", "image2", "-pattern_type", "sequence", "-framerate", str(pace), "-loop", "1",
                            "-start_number", "0", "-start_number_range", "1",
                            "-t", f"{float((math.ceil(Fraction(str(dur)) * pace) + 1) / pace):.9f}", "-i", str(folder / f"%08d{ext}")])
            else:
                stop = max(offset + 1, sequence.boundary(seq, o["in"] + played))
                if origin and speed == 1 and not o["filters"] and not o["fade"] and Fraction(seq["fps"]) == fps:
                    skip = min(stop - offset - 1, max(0, origin - first - 1))
                ins.extend(sequence.inputs(seq, offset + skip, stop - offset - skip, speed))
        elif o["still"]:
            again, relative = _again(o["path"], f"{dur + 0.5:.3f}")
            ins.extend([*again, "-i", photo(o["path"], cancel=cancel)])
        elif loop and not o["in"]:  # ffmpeg reads the file again from its start each time it ends
            ins.extend(["-stream_loop", "-1", "-t", f"{played + 0.5:.3f}", *video_input(o["path"], o)])
            info = probe(o["path"], cancel=cancel)
            relative = "null" + named(info) + plain(info) + square(info)
        else:
            args, relative = smooth.reading(o, fps, cancel) if o.get("smooth") else picture_input(o["path"], o["in"], o, speed=1 if loop else speed)
            ins.extend(args)
        bx, by, bw, bh = pixels(o["box"])
        f = [f"fps={rate}"]
        if seq:
            f = ["tpad=stop_mode=clone:stop=-1", *f, f"trim=end_frame={max(1, math.ceil(dur * fps) - skip)}"]
        elif loop:
            # Buffer only the visible pass. Repeating preroll would bring pictures before the in point back
            # into later passes. Fit whole frames to the pass duration before applying playback speed.
            one_pass = [relative]
            if o["in"]:
                length, pace = timeline.loop_pass(probe(o["path"], cancel=cancel), o["in"])
                one_pass += [f"fps={pace}:start_time=0", "tpad=stop_mode=clone:stop=-1",
                            f"trim=end_frame={length}", f"loop=loop=-1:size={length}", "settb=AVTB"]
            f = [*one_pass, *([f"setpts=(PTS-STARTPTS)/{speed:g}"] if speed != 1 else []),
                 *f, f"trim=end_frame={math.ceil(dur * fps)}"]
        elif not o["still"]:
            f = [relative, f"fps={rate}:start_time=0", f"trim=duration={dur + 0.5:.6f}"]
        moves = track(o, first, end) if o.get("move") else None  # over all its frames: a preview cuts the same patch
        sizes = {box[2:] for _, box in moves} if moves else {(bw, bh)}
        resized = len(sizes) > 1
        still = o["still"] and not plays(o["path"])
        repeat, once = held(math.ceil((dur + 0.5) * fps)), still and not (resized or o.get("hide") or o["filters"] or plays(o.get("background")))
        if still:
            f = [single if once else repeat]
        elif o["still"]:
            f = [f"{relative}fps={rate}", f"tpad=stop_mode=clone:stop_duration={dur + 0.5:.3f}", f"trim=duration={dur + 0.5:.3f}"]
        input_label = f"[{i}:v:0]"
        if o.get("hide"):
            count_shown = (end if o["filters"] else min(end, n["frames"] + origin)) - first - skip
            input_label, f = hide.cover(parts, f"{input_label}{','.join(f)},", {**o, "skip_frames": skip}, fps, count_shown, Path(tmp),
                                        f"o{k}", cancel), ["null"]
        if o.get("filters"):
            # select can forward the input EOF long after its last picture. Interleave each
            # picture with its end timestamp, then discard the markers. The last marker sets EOF.
            parts.append(f"{input_label}{','.join(f)},{o['filters']},split[pic{k}][clock{k}]")
            parts.append(f"[pic{k}]metadata=mode=add:key=framx.picture:value=1[real{k}]")
            # settb rounds the start to the nearest microsecond. Round the end down before
            # fps rounds it up to the first timeline frame outside the half-open interval.
            duration = f"1/(TB*if(gt(FRAME_RATE,0),FRAME_RATE,{rate}))"
            parts.append(f"[clock{k}]settb=AVTB,setpts='PTS+{duration}-0.5'[ends{k}]")
            parts.append(f"[real{k}][ends{k}]interleave,metadata=mode=select:key=framx.picture,"
                         f"fps={rate}:eof_action=pass[timed{k}]")
            input_label, f = f"[timed{k}]", []
        cover, whole = o.get("fit") == "cover", o.get("fit") in ("pad", "blur")
        if whole:  # over the entire frame, on a background of its own like a shot
            parts.append(f"{input_label}{','.join(f) or 'null'}{sdr(o.get('hdr'))}[whole{k}]")
            input_label, f = fitted(f"[whole{k}]", {**o, "focus": [.5, .5], "frames": 1 if once else end - first}, f"o{k}", False), []
        aspect = "increase" if cover else "decrease"
        even = ":force_divisible_by=2" if o.get("hdr") else ""  # zscale needs even dimensions for 4:2:0
        sw, sh = (bw, bh) if resized else next(iter(sizes))
        if resized:  # each picture resized for its own frame, on a clock that starts at frame first + skip
            scale = (f"scale=w='{stepped(moves, lambda b: b[2], first + skip)}':h='{stepped(moves, lambda b: b[3], first + skip)}'"
                     f":force_original_aspect_ratio={aspect}{even}:eval=frame")
        else:
            scale = f"scale={sw}:{sh}:force_original_aspect_ratio={aspect}{even}"
        local = ["setpts=PTS-STARTPTS"] if resized else []
        mode = o.get("blend", "normal")
        opaque_normal = whole or mode == "normal" and not (o.get("alpha", True) or o["filters"])
        # A video in BT.709 keeps its own kind of colours. The way through RGB would make it two levels darker than a shot.
        coded = opaque_normal and _in_709(o)
        clear = "format=yuva420p:color_spaces=bt709:color_ranges=tv" if coded else "format=rgba"
        if whole:
            f.append(clear)
        elif opaque_normal:
            if resized and o.get("hdr"):  # zscale keeps the size it starts with: bring the picture to SDR, then resize it
                f += [sdr(o["hdr"], alpha=True).lstrip(","), *local, scale, clear]
            else:
                f += [*local, scale + sdr(o.get("hdr"), alpha=True), clear]
        else:
            # Resize associated colour and coverage together so invisible source RGB cannot tint a visible edge.
            if o.get("hdr"):
                f.append(sdr(o["hdr"], alpha=True, rgb=True).lstrip(","))
            # A resized picture fills a fixed frame from its top left, so the filters after it see one size.
            fixed = [f"pad={max(x for x, _ in sizes)}:{max(y for _, y in sizes)}:0:0:eval=frame:color=black@0"] if resized else []
            f += [*local, PREMULTIPLY, scale, *fixed, UNPREMULTIPLY]
        if cover:
            fx, fy = o.get("focus") or (.5, .5)
            f.append(f"crop={sw}:{sh}:'max(0,min(iw-ow,{fx}*iw-ow/2))':'max(0,min(ih-oh,{fy}*ih-oh/2))'")
        if o["opacity"] < 1:
            f.append(f"lutyuv=a=val*{o['opacity']:g}" if coded else f"colorchannelmixer=aa={o['opacity']:g}")
        if once:
            f.append(repeat)
        f.extend(_alpha_fades(o, dur))
        if opaque_normal and resized:  # the converter ffmpeg would add for overlay keeps the first size
            f += ["scale=w=iw:h=ih:eval=frame", "format=yuva420p"]
        foreground = f"{input_label}{','.join(f)},{clock}"
        if opaque_normal:
            parts.append(f"{foreground},setpts=PTS-STARTPTS+{first + skip}[o{k}]")
            if moves:  # the backdrop's clock reads timeline frames
                bx, by, bw, bh = (f"({stepped(moves, lambda b, c=c: b[c], 0)})" for c in range(4))
            parts.append(f"[{cur}][o{k}]{OVER}:x='{bx}+({bw}-w)/2':y='{by}+({bh}-h)/2':enable='{enable}'"
                         f":eof_action=pass[b{k}]")
            cur = f"b{k}"
        else:
            # Framesync needs a first sample to recognize an empty secondary stream's EOF.
            # Put a transparent frame before the timeline, then retain the filtered frame spacing.
            parts.append(f"{foreground},tpad=start=1:color=black@0,"
                         f"setpts='if(eq(N,0),-1,if(eq(N,1),{first + skip},PREV_OUTPTS+(PTS-PREV_INPTS)))'[o{k}]")
            if not moves:
                cur = blend_window(cur, k, mode, (bx, by, bw, bh), first, end)
                continue
            # One patch holds every place the picture goes. Each frame puts the picture where the static
            # path would centre it in that frame's box, with ffmpeg's own fitted size.
            if o["filters"]:
                src = filtered_size(str(sequence.frame_path(seq, offset)) if seq else o["path"], o["filters"], 0 if seq else o["in"])
            else:
                src = (seq["width"], seq["height"]) if seq else (lambda info: (info["width"], info["height"]))(probe(o["path"]))
            div = 2 if o.get("hdr") else 1

            def spot(b):
                iw, ih = (sw, sh) if cover else fitted_size(src, b[2:], div=div)
                return (b[0] // 2 * 2 + math.trunc((b[0] % 2 + (b[2] - iw) / 2) / 2) * 2,
                        b[1] // 2 * 2 + math.trunc((b[1] % 2 + (b[3] - ih) / 2) / 2) * 2)
            left, top = min(b[0] // 2 * 2 for _, b in moves), min(b[1] // 2 * 2 for _, b in moves)
            right = max(b[0] // 2 * 2 + (b[2] + 1) // 2 * 2 for _, b in moves)
            bottom = max(b[1] // 2 * 2 + (b[3] + 1) // 2 * 2 for _, b in moves)
            spots = [(f, spot(b)) for f, b in moves]
            cur = blend_window(cur, k, mode, (left, top, right - left, bottom - top), first, end,
                               (stepped(spots, lambda p: p[0] - left, 0), stepped(spots, lambda p: p[1] - top, 0)))
    if not texted:
        parts.append(f"[{cur}]{','.join(text)}[texted]")
        cur = "texted"
    parts.append(f"[{cur}]null[vout]")
    return ins, ";".join(parts)


def card_still(n: dict, index: int, dest: Path):
    """Draw a project card before transitions, connected layers, captions and output effects."""
    clip = {**n["video"][index], "start": 0, "transition": None}
    if clip["kind"] == "title" and clip["background"] == "blur":
        clip["title_base"] = _title_base(n["video"], index, timeline.rate(n))
    card = {**n, "video": [clip], "frames": clip["frames"], "overlays": [], "subtitles": [], "filters": None}
    middle = clip["frames"] // 2
    pic, origin = picture_window(card, middle, middle + 1)
    with tempfile.TemporaryDirectory() as tmp:
        pcm = None
        if kinetic.reactive(clip):
            first = round(n["video"][index]["start"] / timeline.rate(n) * sound.RATE)
            pcm = sound.mix(n)[0][first:]
        inputs, filters = graph(pic, origin=origin, tmp=tmp, pcm=pcm)
        text = captioning.script(card, []) if clip["kind"] == "title" else None
        draw = ""
        if text:
            (Path(tmp) / "card.ass").write_text(text)
            draw = f"subtitles=filename=card.ass:fontsdir={captioning.FONTS},"
        filters += f";[vout]{draw}trim=start_frame={middle - origin}[card]"
        subprocess.run([ffmpeg(), "-v", "error", "-y", *inputs, "-filter_complex", filters, "-map", "[card]",
                        "-frames:v", "1", str(dest)], cwd=tmp, check=True)
    if not dest.is_file():
        raise ValueError(f"could not draw project card for clip {index + 1}")


# --- rendering ---


HISTORY_LIMIT = 20  # previous timeline snapshots kept per rendered output for Revert


def _snapshot(rec: dict, seq: int) -> dict:
    tl = rec["timeline"]
    st = rec.get("settings") or {}
    snap = {"id": f"v{seq}", "time": rec.get("rendered_at") or time.time(), "by": rec.get("by") or "agent",
            "duration": round(float(tl["duration"]), 2),
            "size": st.get("size") or f"{tl['size'][0]}x{tl['size'][1]}",
            "clips": len(tl.get("video") or []), "request": rec["request"], "outside": rec.get("outside")}
    if rec.get("source_files"):
        snap["source_files"] = rec["source_files"]
    if rec.get("typed_subtitles"):
        snap["typed_subtitles"] = rec["typed_subtitles"]
    sequences = []
    for track, layer, item in (
        *((f"video clip {i + 1}", "video", c) for i, c in enumerate(tl.get("video") or ())),
        *((f"overlay {i + 1}", "overlay", o) for i, o in enumerate(tl.get("overlays") or ())),
    ):
        if s := item.get("sequence"):
            entry = {
                "track": track, "layer": layer,
                "pattern": s["pattern"], "start_number": s["start_number"],
                "count": s["count"], "fps": s["fps"], "identity": s["identity"],
            }
            if lk := item.get("link"):
                entry.update(id=lk["id"], take=lk["take"], stage=lk["stage"])
            sequences.append(entry)
    if sequences:
        snap["sequences"] = sequences
    if shots := records.snapshot_shots(tl):
        snap["shots"] = shots
    return snap


def _speaks(tl: dict) -> bool:
    """Whether a timeline has narration, or footage with its sound on whose words are known."""
    rows = lambda track: [x for x in tl.get(track) or [] if isinstance(x, dict)]
    heard = [c for c in rows("video") if not (c.get("mute") or c.get("reverse"))] + [o for o in rows("overlays") if o.get("mute") is False]
    return any(a.get("role") == "voice" for a in rows("audio")) or any(
        (idx := index_of(str(Path(x["source"]).expanduser().resolve()))) and idx.words
        for x in heard if x.get("source") and "at" not in x)


def with_defaults(tl: dict, kept: dict) -> tuple[dict, dict]:
    """The timeline with the settings the user keeps (memory.defaults) wherever it says nothing, and those it took."""
    tl, applied, kept = dict(tl), {}, {} if tl.get("codec") == "copy" else dict(kept)  # copied streams stay as they are
    if tl.get("caption_file") and tl.get("captions") is not True:  # the agent's own script captions the video
        tl["captions"] = False
        kept.pop("caption_style", None)
    if (kept.get("captions") or kept.get("voice_clean")) and not _speaks(tl):  # nothing to caption or to clean
        kept = {k: v for k, v in kept.items() if k not in ("captions", "voice_clean")}
    for field in taste.DEFAULTABLE:
        if field in kept and tl.get(field) is None:
            tl[field] = applied[field] = kept[field]
    own, style = tl.get("caption_style"), kept.get("caption_style")
    if isinstance(own, dict) and isinstance(style, dict) and own is not style:  # the agent's keys over the user's look
        extra = {k: v for k, v in style.items() if k not in own and k not in timeline.PER_VIDEO and v is not None}
        if extra:
            tl["caption_style"], applied["caption_style"] = {**extra, **own}, extra
    if look := kept.get("title_style"):
        titles = [timeline.styled(o, look) if isinstance(o, dict) and o.get("text") else o for o in tl.get("overlays") or []]
        if titles != (tl.get("overlays") or []):
            tl["overlays"], applied["title_style"] = titles, look
    clips = [c for c in tl.get("video") or [] if isinstance(c, dict)]
    if kept.get("reframe") and tl.get("focus") is None and not any(c.get("focus") for c in clips) \
            and not (clips and all(c.get("camera") for c in clips)):  # a camera clip frames itself
        tl["focus"] = "follow" if kept["reframe"] == "follow" else [0.5, 0.5]
        applied["reframe"] = kept["reframe"]
    is_music = lambda a: isinstance(a, dict) and a.get("pin") is None and a.get("role", "music") == "music"
    for field, key in (("duck", "duck"), ("music_fade", "fade_out")):
        if field in kept and any(is_music(a) and key not in a for a in tl.get("audio") or []):
            tl["audio"] = [{**a, key: kept[field]} if is_music(a) and key not in a else a
                           for a in tl["audio"]]
            applied[field] = kept[field]
    if "music" in kept and any(is_music(a) and "gain" not in a and a.get("under") is None
                               for a in tl.get("audio") or []):
        tl["audio"] = [{**a, "under": kept["music"]} if is_music(a) and "gain" not in a
                       and a.get("under") is None else a for a in tl["audio"]]
        applied["music"] = kept["music"]
    return tl, applied


def previous_srt(movie, record, writing):
    """Only replace or remove an SRT that still matches what framx wrote."""
    path = movie.with_suffix(".srt")
    if not os.path.lexists(path):
        return False
    expected = (record or {}).get("srt_hash")
    if not expected and record and record.get("cues"):  # older renders wrote only recorded speech
        expected = _digest(edit.srt(record["cues"]))
    if not expected and not writing:
        return False
    if expected and not path.is_symlink() and path.is_file():
        try:
            if expected == _digest(path.read_text()):
                return True
        except (OSError, UnicodeError):
            pass
    raise ValueError(f"{path.name} was edited elsewhere or belongs to another file. "
                     "Choose a new movie name or move the subtitle file before saving.")


def picture_graph(n, pic, origin, captioned, preview_frames, tmp, cancel=None, pcm=None):
    """Shared output clock, compositing and lettering for exports and sampled previews."""
    first, end = preview_frames or (0, n["frames"])
    cues, look = captioned
    text = captioning.script(n, *captioned)
    words = ([f"subtitles=filename=text.ass:fontsdir={captioning.FONTS}"] if text else []) \
        + (["subtitles=filename=own.ass"] if n.get("caption_file") else [])  # the agent's own script, over framx's text
    above = any(o.get("above_captions") for o in pic["overlays"])  # then graph draws the words under those overlays
    ins, filters = graph(pic, captioning.caption_box(n, look, look["rows"]) if cues or n["subtitles"] else None, origin=origin,
                         text=words if above else (), tmp=tmp, cancel=cancel, pcm=pcm)
    if text:
        (Path(tmp) / "text.ass").write_text(text)
    if n.get("caption_file"):
        own = subtitle_tracks.written(n["caption_file"]["path"])
        (Path(tmp) / "own.ass").write_text(own if "ycbcr matrix:" in own.lower() else f"{own}\n[Script Info]\n{captioning.RGB}\n")
    post = [] if above else words
    if n["fade_in"]:
        post.append(f"fade=t=in:st=0:d={n['fade_in']:g}")
    if n["fade_out"]:
        post.append(f"fade=t=out:st={max(0.0, n['duration'] - n['fade_out']):.3f}:d={n['fade_out']:g}")
    if n["filters"]:
        # Restore the timeline clock before counting frames. A low-rate filter can round
        # away part of the last frame interval, so hold its last picture to the edit's end.
        post += [str(n["filters"]), f"fps={n['fps']}:start_time=0", "tpad=stop_mode=clone:stop=-1",
                 f"tpad=stop={end}"]
    if preview_frames:
        post += [f"trim=start_frame={first - origin}:end_frame={end - origin}", "setpts=PTS-STARTPTS"]
    else:
        post.append(f"trim=end_frame={end}")
    filters += f";[vout]{','.join(post + [bt709()])}[outv]"
    return ins, filters


def _patch_titles(filters, source, n, regions, colours):
    """Restore old text and draw new text from the clean graph over the verified first cut."""
    w, h = n["size"]
    fps = float(timeline.rate(n))
    # Decode the old movie once. Each patch comes from the same, fully composited new picture.
    graph = [filters, "[outv]split=2[oldbox][newbox]", f"[{source}:V:0]setpts=PTS-STARTPTS{colours},{bt709()}[base0]"]
    for i, (label, region) in enumerate(zip(("oldbox", "newbox"), regions, strict=True)):
        x, y, width, height, start, end = region
        # Expand the measured region by two pixels, rounding out to 4:2:0 chroma boundaries.
        right, bottom = min(w, (x + width + 3) // 2 * 2), min(h, (y + height + 3) // 2 * 2)
        x, y = max(0, (x - 2) // 2 * 2), max(0, (y - 2) // 2 * 2)
        graph.append(f"[{label}]crop={right-x}:{bottom-y}:{x}:{y}[patch{i}]")
        graph.append(f"[base{i}][patch{i}]{OVER}:x={x}:y={y}:eof_action=endall:format=yuv420:"
                     f"enable='between(t,{(start-.5)/fps:.9f},{(end-.5)/fps:.9f})'[base{i+1}]")
    return ";".join(graph)


def _no_soundtrack(n):
    """Don't synthesize an AAC stream when no source contributes sound."""
    return not (n["audio"]
                or any(c["kind"] == "clip" and not c["mute"] for c in n["video"])
                or any(o["kind"] == "media" and not o["still"] and not o["mute"] for o in n["overlays"]))


def _encode_default(args, tmp, err_path, dur_us, report, cancel, file_limit):
    report(0.2, "encoding video")
    for command in attempts(args):
        delivered = 0
        last_report = time.monotonic()
        with err_path.open("w") as err_file, subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=err_file, text=True, cwd=tmp
        ) as proc:
            try:
                assert proc.stdout is not None
                for line in proc.stdout:
                    if cancel and cancel.is_set():
                        proc.terminate()
                        try:
                            proc.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            proc.wait(timeout=2)
                        raise RuntimeError("render cancelled")
                    if line.startswith("frame="):
                        delivered = int(line.split("=", 1)[1])
                    if line.startswith("out_time_us="):
                        raw_us = line.split("=", 1)[1].strip()
                        if raw_us.lstrip("-").isdigit():
                            now = time.monotonic()
                            if now - last_report >= 1.0:
                                span = .55 if file_limit else .75
                                frac = min(.2 + span, .2 + span * max(0, int(raw_us)) / dur_us)
                                report(frac, "encoding video")
                                last_report = now
                code = proc.wait()
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=2)
        if not code:
            return delivered
    err_txt = err_path.read_text(errors="replace") if err_path.exists() else ""
    raise RuntimeError(f"ffmpeg failed: {err_txt[-800:]}")


def _encode(n: dict, out: Path, captioned: tuple[list, dict], draft: bool, report=lambda frac, msg: None,
            cancel: threading.Event | None = None, preview_frames=None, *,
            copy_picture=None, copy_mix=None, copy_from=None, title_regions=(), file_limit=None, edit_points=False,
            size_reference=None, silent=False) -> dict:
    out = Path(out).expanduser().resolve()
    report(0.05, "building timeline graph")
    if cancel and cancel.is_set():
        raise RuntimeError("render cancelled")
    first, end = preview_frames or (0, n["frames"])
    pic, origin = picture_window(n, first, end) if preview_frames else (n, 0)
    with tempfile.TemporaryDirectory() as tmp:
        # Reactive art needs the same full-clock PCM that goes to the encoder.
        # A text-only revision may still copy the known-good encoded sound.
        waves = [o["waveform"] for o in pic["overlays"] if o["kind"] == "waveform"]
        pcm, tracks, preview = None, None, None
        if not copy_picture and any(kinetic.reactive(c) for c in pic["video"]):
            if preview_frames or copy_mix:
                preview = sound.preview_pcm(n, Path(tmp), "voices" in waves, cancel=cancel)
                pcm = np.memmap(preview[0], dtype="<f4", mode="r").reshape(-1, 2)
            else:
                tracks = sound.mix(n, voices="voices" in waves, cancel=cancel)
                pcm = tracks[0]
        skip = []
        if copy_from is not None:  # the copied streams are one range of a longer movie
            from . import smart_copy
            skip = smart_copy.seek(copy_from, timeline.rate(n))
        if copy_picture:
            ins = copy_picture if isinstance(copy_picture, list) else [*skip, *alone(copy_picture, "v"), "-i", str(copy_picture)]
        else:
            ins, filters = picture_graph(n, pic, origin, captioned, preview_frames, tmp, cancel=cancel, pcm=pcm)
        report(0.12, "mixing sound")
        if cancel and cancel.is_set():
            raise RuntimeError("render cancelled")
        raw = ["-f", "f32le", "-ar", str(sound.RATE), "-ac", "2"]
        a, b = (round(frame / timeline.rate(n) * sound.RATE) for frame in (first, end))
        k = sum(1 for a in ins if a == "-i")
        audio_filters = []
        if copy_mix:
            prior, stats = copy_mix
            sounds = [*skip, *alone(prior, "a"), "-i", str(prior)]
            if title_regions:
                filters = _patch_titles(filters, k, n, title_regions, named(probe(prior)))
        elif silent:
            sounds, stats = [], {}
        elif preview_frames:
            mixfile, voicefile, method = preview or sound.preview_pcm(n, Path(tmp), "voices" in waves, cancel=cancel)
            stats = {"mix": method}
            sounds = raw + ["-i", str(mixfile)] if waves else []
            if "voices" in waves:
                sounds += raw + ["-i", str(voicefile)]
            k += sounds.count("-i")
            sounds += raw + ["-skip_initial_bytes", str(a * 8), "-i", str(mixfile)]
            audio_filters = ["-af", f"atrim=end_sample={b - a}"]
        else:
            mixed, stats, *voices = tracks or sound.mix(n, voices="voices" in waves, cancel=cancel)
            mixed.tofile(Path(tmp) / "mix.f32")
            sounds = raw + ["-i", "mix.f32"]
            if voices:
                voices[0].tofile(Path(tmp) / "voices.f32")
                sounds += raw + ["-i", "voices.f32"]
            del mixed, voices, tracks, pcm  # an hour of it fills 1.4 GB
        out.parent.mkdir(parents=True, exist_ok=True)
        part = out.with_name(f".{out.stem}.{os.getpid()}.{threading.get_ident()}.tmp{out.suffix}")
        err_path = Path(tmp) / "ffmpeg.err"
        try:
            sequences = [item["sequence"] for item in (*n["video"], *n["overlays"]) if "sequence" in item]
            lossless = preview_frames and out.suffix.lower() == ".mov"
            # Keep fine texture in a master that may be resized or edited again.
            # An explicit byte limit still takes precedence in file_size.fit.
            hevc = n.get("codec") == "hevc" and not draft and not preview_frames
            crf = "28" if draft else "21" if hevc else "17"
            if title_regions:
                # High-detail first cuts need more bits to preserve their texture across a second encode.
                pixels = n["frames"] * math.prod(n["size"])
                density = Path(prior).stat().st_size * 8 / pixels
                crf = "12" if density >= .25 else "13" if density >= .16 else "14"
            video_quality = ["-qp", "0"] if lossless else ["-crf", crf]
            if edit_points and not (lossless or copy_picture or draft):
                from . import smart_copy
                video_quality += smart_copy.encoder_options(n, first)
            audio_codec = ["-c:a", "pcm_f32le"] if lossless else sound.aac(b - a)
            # Trellis and a longer look ahead make veryfast at CRF 17 look like fast at CRF 18, in about half the time.
            codec = (["libx265", "-tag:v", "hvc1", "-x265-params", "log-level=error:pools=4", "-preset", "fast"] if hevc else
                     ["libx264", "-preset", "ultrafast"] if draft else
                     ["libx264", "-preset", "veryfast", "-trellis", "1", "-rc-lookahead", "20"])
            picture = ["-map", "0:v:0", "-c:v", "copy"] if copy_picture else [
                "-filter_complex", filters, "-map", "[base2]" if title_regions else "[outv]", "-c:v", *codec,
                "-pix_fmt", "yuv420p"]
            audio = ["-c:a", "copy"] if copy_mix else [*audio_codec, "-ar", "48000"]
            graph_args = [ffmpeg(), "-nostdin", "-v", "error", *(["-xerror"] if sequences else []),
                          "-y", *ins, *sounds, *picture]
            if silent or not preview_frames and _no_soundtrack(n):
                mux = ["-an", "-movflags", "+faststart"]
                stats = {**stats, "omitted": True}
            else:
                mux = ["-map", f"{k}:a:0", *audio, "-movflags", "+faststart", *audio_filters]
            if copy_from is not None:
                # Drop later pictures by display time. A -frames limit also takes the last partial sound packet.
                last = float((n["frames"] - Fraction(1, 2)) / timeline.rate(n))
                mux += ["-bsf:v", f"noise=drop=gte(pts*tb\\,{last:.6f})", "-t", f"{float(n['frames'] / timeline.rate(n)):.6f}"]
            args = [*graph_args, *([] if copy_picture else video_quality), *mux, "-progress", "pipe:1", "-nostats", str(part)]
            dur_us = max(1.0, float((end - first) / timeline.rate(n)) * 1_000_000.0)
            if size_reference is None:
                delivered = _encode_default(args, tmp, err_path, dur_us, report, cancel, file_limit)
                if delivered != end - first and (preview_frames or sequences):
                    raise RuntimeError(f"ffmpeg delivered {delivered} of {end - first} requested frames")
            if file_limit:
                file_size.fit(part, file_limit, graph_args, mux, dur_us / 1_000_000, tmp, report, cancel,
                              reference=size_reference)
            for seq in sequences:
                sequence.check_current(seq)
            if preview_frames and not silent:
                try:
                    link(part, out)
                except FileExistsError:
                    raise ValueError("a range preview needs a new output file") from None
            else:
                part.replace(out)
            report(0.98, "finalising output")
        finally:
            part.unlink(missing_ok=True)
    return stats


def frame_range(n, bounds):
    if not isinstance(bounds, (tuple, list)) or len(bounds) != 2 or any(type(i) is not int for i in bounds) \
            or not 0 <= bounds[0] < bounds[1] <= n["frames"]:
        raise ValueError(f"preview_frames needs [start, end) in output frames between 0 and {n['frames']}")
    return tuple(bounds)


def render_preview(tl: dict, out: Path, fixes: list, preview_frames=None, *, prev=None, cancel=None) -> dict:
    """Encode the draft and map its playback times to the edited source recordings."""
    tl, _ = with_defaults(tl, {})
    n = timeline.normalize(tl)
    bounds = frame_range(n, preview_frames) if preview_frames is not None else None
    speech = spoken_words.speech_of(n, require_word_times=n["captions"] is not False)
    spoken_words.respell(speech, fixes)
    _encode(n, out, captioning.placed_captions(n, speech, prev, cancel=cancel), draft=True, preview_frames=bounds, cancel=cancel)
    res = {"spans": timeline.times(n), **({"preview_frames": list(bounds), "fps": n["fps"]} if bounds else {}),
           "sourceStarts": [c["in"] if c["kind"] == "clip" and not c["mute"] and not c["reverse"] else None
                            for c in n["video"]]}
    if shots := records.status(n, prev=prev, check_prev_identity=False):
        res["shots"] = shots
    return res


def draft_sheet(n, captioned, indices, report, cancel):
    """Use the exact normalized plan, including profile defaults and computed caption breaks."""
    from . import media

    n = smooth.sketch(n)
    with tempfile.TemporaryDirectory(prefix="framx-samples-") as folder:
        cells = []
        fps = timeline.rate(n)
        for i, k in enumerate(indices):
            media.check_cancel(cancel)
            report(.1 + .8 * i / len(indices), f"Previewing frame {k}")
            path = Path(folder) / f"{i}.mp4"
            _encode(n, path, captioned, True, preview_frames=(k, k + 1), cancel=cancel)
            cells.append((str(path), 0, f"{float(k/fps):.3f} s"))
        return media.grid(cells, cols=min(3, len(indices)), row_height=320, cancel=cancel)


def media_labels(n):
    """File names shown in the review, including those that follow a relink."""
    own = n.get("caption_file")
    return {"caption_file": own and Path(own["path"]).name,
            "clips": [timeline.name_of(c) for c in n["video"]],
            "transitions": [f"{c['transition']['type']} {c['transition']['frames'] / float(timeline.rate(n)):.2f} s into "
                            f"{timeline.name_of(c).split(' [')[0]}" for c in n["video"] if c["transition"]],  # by file: trims and moves leave it
            "sound": [Path(a["source"]).name for a in n["audio"]]}


def review_settings(tl, n, captions, music):
    simple = timeline.cuts_of(n)
    card = n["video"][-1] if n["video"][-1]["kind"] == "title" else None  # an end card is a title that closes the video
    w, h = n["size"]
    return {"cuts": simple[1] if simple else None, "captions": captions, **media_labels(n),
            "size": f"{w}x{h}",
            "fit": "auto" if tl.get("fit") == "auto" else n["video"][0]["fit"], "focus": tl.get("focus"), "end_card": card["title"] if card else [],
            "length": tl.get("length"), "purpose": n["purpose"], "music": music,
            "text": [o["text"] for o in n["overlays"] if o["kind"] == "text"],  # what review compares against
            "text_looks": [{**{k: o[k] for k in timeline.TITLE_KEYS}, "background": o["background"] or "none",
                            **({"size": None} if timeline.is_label(o) or "panel" in o else {})}
                           for o in n["overlays"] if o["kind"] == "text"],
            **({"muted": muted} if (muted := spoken_words.muted(n)) else {}), **timeline_checks.taste(n)}


def _movies() -> Path:
    """The record of every movie framx published, filed by the movie's length in bytes. framx 0.9 gave MOV and M4V files no hash. Those
    that had left their place by the first look are filed by their date."""
    folder = cache_dir() / "movies"
    if not (seen := folder / "seen").exists():  # the first look after an update files the movies rendered before it
        folder.mkdir(parents=True, exist_ok=True)
        for rec in (cache_dir() / "renders").glob("*.json"):
            try:
                remember_movie(rec, json.loads(rec.read_text()), folder)
            except (OSError, ValueError):
                continue
        seen.touch()
    return folder


def remember_movie(rec, data, folder=None, *, keep_existing=False):
    """File a published movie's record under its length, so a renamed, moved or copied file can find its edit."""
    if not data.get("output") or rec != record_path(data["output"]):
        return
    output, kept = Path(data["output"]), {k: v for k, v in data.items() if k != "history"}
    if not data.get("movie_hash") and not (folder and output.suffix.lower() in (".mov", ".m4v") and data.get("mtime") and "timeline" in data):
        return
    try:
        if not output.exists() and not data.get("movie_hash"):
            write_json(folder / "dated" / f"{data['mtime']}.json", kept)
            return
        stat = output.stat()
        if stat.st_mtime_ns == data.get("mtime"):
            if not data.get("movie_hash"):
                kept["movie_hash"] = _movie_hash(output)
                write_json(rec, {**data, "movie_hash": kept["movie_hash"]})
            filed = (folder or _movies()) / f"{stat.st_size}-{kept['movie_hash'][:16]}.json"
            if not keep_existing or not filed.exists():
                write_json(filed, kept)
    except OSError:
        pass  # Auxiliary cache failure must not roll back the movie or its history.


def keep_versions(rec):
    """File a movie's record with its versions, before another movie takes the name. A backup of it that is put back has them again."""
    data = read_json(rec) or {}
    for filed in _movies().glob(f"*-{data['movie_hash'][:16]}.json") if data.get("movie_hash") and data.get("history") else ():
        write_json(filed, data)


def moved_record(path):
    """The edit behind a renamed, moved or copied movie, found by its exact bytes. A copy of an earlier version finds
    that version. The original's record stays as it is, and this gives no right to render over the file."""
    path = Path(path)
    try:
        stat = path.stat()
        if rendered_here(path):
            return None
        filed = list(_movies().glob(f"{stat.st_size}-*.json"))
        digest = _movie_hash(path) if filed else ""
        data = next((json.loads(f.read_text()) for f in filed if f.stem.endswith(digest[:16])), None)
        if not data and (data := read_json(_movies() / "dated" / f"{stat.st_mtime_ns}.json")):  # moving a file keeps its date
            digest = _movie_hash(path)
            data["movie_hash"] = digest
        if not data or data["movie_hash"] != digest:
            return None
        original = record_path(data["output"])
        try:  # its own record also has the versions, unless a newer movie took its place
            now = json.loads(original.read_text())
            mine = now.get("movie_hash") == digest or not now.get("movie_hash") and now.get("mtime") == stat.st_mtime_ns
            data = {**now, "movie_hash": digest} if mine and not now.get("outside") else data
        except (OSError, ValueError):
            pass
        return {**data, "output": str(path), "mtime": stat.st_mtime_ns,
                **({"renamed": data["output"]} if original != record_path(path) else {})}
    except (OSError, ValueError, KeyError):
        return None


def has_edit(path):
    return record_path(path).is_file() or moved_record(path) is not None


def saved_movies(likely):
    """The records of movies that are still as framx wrote them. `likely` reads each record's text first, since parsing
    them all takes longer."""
    for path in (cache_dir() / "renders").glob("*.json"):
        try:
            text = path.read_bytes()
            if not likely(text):
                continue
            rec = json.loads(text)
            if all(rec[k] for k in ("request", "timeline", "rendered_at")) and rec["mtime"] == Path(rec["output"]).stat().st_mtime_ns:
                yield rec
        except (OSError, ValueError, KeyError):
            continue  # the movie moved, or a much older framx made it


def save_record(rec: Path, data: dict, *, own=()) -> list | None:
    """Write a render's record, keeping the one it replaces in its history. A movie that takes this name from an earlier
    cut brings its ``own`` versions along. Returns the changes made outside framx that the replaced version had (adopt),
    read under the same lock as the write, so an adopt that landed while this render was encoding is reported too."""
    prev = None
    with locked():  # before or after an adopt of the record it replaces, never in the middle of one
        history, next_ver = list(data.get("history") or []), int(data.get("next_version") or 1)
        if rec.exists():
            try:
                prev = json.loads(rec.read_text())
                history = list(prev.get("history") or [])
                next_ver = int(prev.get("next_version") or (len(history) + 1))
                if prev.get("request") and prev.get("timeline"):
                    history = (history + [_snapshot(prev, next_ver)])[-HISTORY_LIMIT:]
                    next_ver += 1
                for save in own:
                    if save not in history:  # a copy shares the versions from before
                        history = (history + [{**save, "id": f"v{next_ver}"}])[-HISTORY_LIMIT:]
                        next_ver += 1
            except (OSError, ValueError, KeyError):
                history, next_ver = [], 1
        if isinstance(prev, dict) and prev.get("first_version"):
            data = {"first_version": prev["first_version"], **data}
        write_json(rec, {**data, "next_version": next_ver, "history": history})
        remember_movie(rec, data)
    return prev.get("outside") if isinstance(prev, dict) else None


def _blocks_captions(o: dict) -> bool:
    """Whether a text overlay sits in the lower part of the frame (from 0.40 of its height down), where captions are."""
    if o["kind"] != "text":
        return False
    pos = o["position"]
    return not pos.startswith("top") if isinstance(pos, str) else pos[1] >= 0.40


SLOW = 20.0  # s: after a full render this long, a render that changes a fifth of the frames or less suggests a preview
LONG = 60.0  # s: a dry run of an edit this long to a file framx has not rendered says how to preview a part first
PICTURE_ONLY = ("fit", "slide_window", "slide_panels", "auto_window", "auto_surround", "blur_edges", "caption_safe", "focus", "crop_path", "crop_shot", "crop_text", "zoom", "camera", "look", "lut", "stabilize", "filters", "background", "hdr", "alpha", "alpha_decoder", "stored", "link", "hide", "smooth")  # clip fields no sound uses


def _stamp(path) -> list | None:
    """A file's identity on disk, which changes when the file is rewritten or replaced; None for anything else."""
    try:
        st = Path(path).stat() if isinstance(path, str) and path.startswith("/") else None
    except OSError:
        return None
    return st and [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


def _subtitle_range(lines, n, required):
    """Validate a new script against the frames libass can actually display.

    A longer timeline may intentionally contain unused lines for a later edit.
    Keep those lines in the record, and disclose how many are outside the cut.
    """
    if not lines:
        return None
    rate = timeline.rate(n)
    hidden = len(lines) - len(n["subtitles"])
    for start, end, _ in n["subtitles"]:
        a, b = captioning.subtitle_frames(start, end, rate)
        if a >= min(b, n["frames"]):
            hidden += 1
    duration = n["duration"]
    if hidden:
        note = f"{hidden} of {len(lines)} subtitles have no visible frame in the {duration:.3f} s edit."
        if required:
            raise ValueError(note + " Use output seconds for subtitles. Use cuts to keep ranges and remove "
                             "to drop them. No movie was written.")
        return note
    if any(float(c["end"]) > duration + 1/float(rate) + 1e-6 for c in lines):
        return f"Subtitle timing extends past the {duration:.3f} s edit. The exported track stops at the last frame."
    return None


def _heard(n) -> tuple:
    """What a timeline mixes: the clips and the overlays that have sound, and what holds for all of the mix."""
    clips = [{**({k: v for k, v in c.items() if k not in PICTURE_ONLY} if c["kind"] == "clip" and not c["mute"] else {}),
              "transition": c["transition"] and c["transition"]["frames"]} for c in n["video"]]  # the mix ramps over its frames
    return (clips, [o for o in n["overlays"] if o["kind"] == "media" and not o["mute"] and not o["still"]],
            [n[k] for k in ("frames", "audio", "fade_in", "fade_out", "loudness")])


def frame_layout(n: dict, captioned: tuple[list, dict]) -> dict:
    """What decides a render's frames, kept in its record so the next render to that output can say which frames
    differ: a digest of what reaches every frame ("whole"), and each clip, overlay, fade and line of text as the output
    frames [a, b) it covers with a digest of what it draws there ("parts"). Sound counts as reaching every frame, since
    loudness, ducking and fades work across the whole mix. A part that overlaps an earlier one carries it, since the
    order decides which shows on top, and lines of text drawn without a position on one layer that overlap in time are
    one part, since libass moves them apart."""
    fps, total = timeline.rate(n), n["frames"]
    cues, look = captioned
    clips, voiced, _ = in_mix = _heard(n)
    heard = sorted({c["source"] for c in clips if "source" in c} | {a["source"] for a in n["audio"]} | {o["path"] for o in voiced})
    mixed = heard and [*in_mix, [_stamp(p) for p in heard], sound.plays(n)]  # plays() reads the sources' indexes
    if mixed and n.get("voice_clean"):
        mixed.append("voice_clean")
    head, _, events = (captioning.script(n, cues, look) or "").partition("[Events]")
    styles = dict(line[7:].split(",", 1) for line in head.splitlines() if line.startswith("Style: "))
    own = n["caption_file"]
    box = captioning.caption_box(n, look, look["rows"]) if cues or n["subtitles"] else None
    # An overlay-only script adds a header but draws nothing beyond the
    # timed events. Their individual digests already include their styles.
    shared_styles = bool(cues or n["subtitles"] or any(c["kind"] == "title" and not c.get("motion") for c in n["video"]))
    every = [__version__, "held-pictures", "bt709", n["size"], n["fps"], n["filters"], n["caption_style"],
             *["straight"] * any("straight" in _drawn(c) for c in n["video"]),  # it used to darken every other layer
             any(c["transition"] for c in n["video"]),  # any transition sends every frame through 4:4:4
             box,  # pictures are placed clear of it
             [line for line in head.splitlines() if not line.startswith("Style: T")] if shared_styles else [], own and [own, _stamp(own["path"])]]
    parts, shots = [], []
    for k, c in enumerate(n["video"]):
        base = _title_base(n["video"], k, fps) if c["kind"] == "title" and c["background"] == "blur" else {}
        files = [_stamp(p) for p in (c.get("source"), c.get("image"), c.get("background"), base.get("source"), base.get("image"))]
        picture = [c, base, files]
        if c.get("slide_panels"):
            picture.append("stack-v2")
        if version := kinetic.art_version(c):
            picture.append(version)
        picture += _drawn(c)
        parts.append([c["start"], c["start"] + c["frames"], _digest(picture)])
        shots.append([c["start"], c["start"] + c["frames"], picture])
    drawn = []
    for o in n["overlays"]:
        if o["kind"] != "text":  # text overlays are lines of the script
            a, b = timeline.overlay_frames(o, fps)
            drawn.append([a, b, _digest([o, _stamp(o.get("path")), *_drawn(o), [d for x, y, d in drawn if x < b and a < y]])])
    parts += drawn
    if n["fade_in"]:
        parts.append([0, math.ceil(n["fade_in"] * fps) + 1, _digest(["fade_in", n["fade_in"]])])
    if n["fade_out"]:
        parts.append([math.floor((n["duration"] - n["fade_out"]) * fps) - 1, total, _digest(["fade_out", n["fade_out"], total])])
    lines = []
    for line in events.splitlines():
        if line.startswith("Dialogue: "):  # Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
            layer, s, e, style, *rest = line[10:].split(",", 9)
            lines.append([layer, *captioning.shown_frames(s, e, fps), "\\pos(" in rest[-1],
                          [layer, s, e, styles[style] if style.startswith("T") else style, rest]])
    placed = []
    for k, line in enumerate(lines):  # a line at a position: over the earlier ones it overlaps
        layer, a, b, fixed, key = line
        if fixed:
            placed.append((line, [x for x in lines[:k] if x[0] == layer and x[1] < b and a < x[2]]))
            parts.append([a, b, _digest([key, [x[4] for x in placed[-1][1]]])])
    runs = []  # lines without a position, by layer and start (ties in script order), grouped while they overlap
    for line in sorted((x for x in lines if not x[3]), key=lambda x: (x[0], x[1])):
        layer, a, b, *_ = line
        if runs and runs[-1][0] == layer and a < runs[-1][2]:
            runs[-1][2] = max(runs[-1][2], b)
            runs[-1][3].append(line)
        else:
            runs.append([layer, a, b, [line]])
    parts += [[a, b, _digest([line[4] for line in together])] for _, a, b, together in runs]
    # Reusing encoded streams needs stronger evidence than the changed-frame estimate.
    common = [__version__, n["fps"], n["frames"], _stamp(ffmpeg())]
    streams = {}
    from . import recut
    # A waveform reads the raw mix or the isolated voice stem while drawing the picture.
    waves = any(o["kind"] == "waveform" for o in n["overlays"])
    if not waves and not any(a.get("filters") for a in n["audio"]):
        streams["mix"] = _digest([common, mixed])
    visual = n["video"] + n["overlays"]
    if not (waves or any(kinetic.reactive(c) for c in n["video"]) or not all(recut.alone(c.get("filters")) for c in (n, *visual)) or
            any(c.get("stabilize") or c.get("sequence") or c.get("focus") == "follow" and "crop_path" not in c for c in visual)):
        files = [_stamp(c.get(key)) for c in visual for key in ("source", "image", "path", "background")]
        picture = [{k: v for k, v in c.items() if k not in timeline.SOUND} for c in visual]
        if revisions := [v for c in n["video"] if (v := kinetic.art_version(c))]:
            picture.append(revisions)
        picture += sorted({mark for c in visual for mark in _drawn(c)})
        if n.get("codec"):
            picture.append(n["codec"])
        if n["filters"] or own:
            picture.append([n["filters"], own and [own, _stamp(own["path"])]])
        streams["picture"] = _digest([common, files, picture, n["size"], n["fade_in"], n["fade_out"],
                                      head, events, box])
    reuse = None
    if not (waves or own or n["filters"] or any(kinetic.reactive(c) for c in n["video"])):
        from . import partial
        reuse = partial.pieces(n, [every, _stamp(ffmpeg()), n.get("codec")], shots, placed, runs)
    return {"whole": _digest([every, mixed]), "parts": parts, "streams": streams, "reuse": reuse}


def _movie_hash(path):
    with Path(path).open("rb") as movie:
        return hashlib.file_digest(movie, "sha256").hexdigest()


def reusable_stream(previous, path, layout, *, whole=False):
    """Only copy from a verified, full-quality MP4. Never chain from adopted or legacy renders."""
    if not previous or previous.get("outside") or not previous.get("movie_hash") or Path(path).suffix.lower() != ".mp4":
        return None
    keys = previous.get("layout", {}).get("streams", {})
    same = [k for k, v in layout["streams"].items() if keys.get(k) == v]
    if whole and set(same) == {"picture", "mix"} and previous.get("sound"):
        same = ["movie"]
    if len(same) != 1 or (same[0] == "mix" and not previous.get("sound")):
        return None
    try:
        return same[0] if previous["movie_hash"] == _movie_hash(path) else None
    except OSError:
        # The record can outlive a deleted delivery. The source timeline can still render.
        return None


def unedited(rec: dict, n: dict, cues: list, events: list) -> list[str]:
    """The streams of a movie that an edit leaves alone: "picture", "mix". Its record says the same about them as the new timeline,
    and no file in them was touched since. An update of framx draws and mixes in its own way, but a change to the music leaves
    the picture as the user approved it, and a new title leaves the sound."""
    def brief(value):
        """Without empty fields, and with times to the millisecond: another framx may write these in another way."""
        if isinstance(value, dict):
            return {k: v for k in value if (v := brief(value[k]))}
        if isinstance(value, (list, tuple)):
            return [brief(v) for v in value]
        return round(value, 3) if isinstance(value, float) else value

    def touched(value):
        if isinstance(value, (dict, list)):
            return any(map(touched, value.values() if isinstance(value, dict) else value))
        # A verified copy on another drive has a new change time even when its bytes are identical.
        if isinstance(value, str) and (known := rec.get("source_files", {}).get(value)):
            return _stamp(value) != known["stamp"]
        return bool(stamp := _stamp(value)) and stamp[-1] / 1e9 > rec["rendered_at"] - rec["took"]

    def picture(tl):
        """Transparency is left out. An older framx may have missed that of the same file."""
        return ([{k: v for k, v in c.items() if k not in (*timeline.SOUND, "alpha")} for c in tl["video"] + tl["overlays"]],
                {k: v for k, v in tl.items() if k not in ("video", "overlays", "audio", "loudness", "voice_clean")})

    def captions():
        """An update can also time the same words anew. That is no reason to touch the picture either."""
        words = lambda lines: "".join("".join(text.split()) for *_, text in lines)
        return brief(rec["cues"]) == brief(cues) or \
            words(rec["cues"]) == words(cues) and captioning.plain(captioning.caption_cues(then, spoken_words.speech_of(then))[0]) == cues
    same = []
    try:
        then = rec["timeline"]
        if (now := brief([*_heard(n), n.get("voice_clean")])) == brief([*_heard(then), then.get("voice_clean")]) and not touched(now):
            same.append("mix")
        now, looks = brief(picture(n)), lambda tl: brief(picture(tl))
        # Another framx may have worked out other fields for the same request, so this one does it again.
        if (looks(then) == now or rec.get("framx") != __version__ and looks(timeline.normalize(rec["request"])) == now) \
                and not touched(now) and brief(rec.get("word_events") or rec.get("written") or []) == brief(events) and captions():
            same.append("picture")
    except (LookupError, OSError, ValueError):  # a record from before these fields, or a file of it is gone
        pass
    return same


def _same_frame_file(a: Path, b: Path) -> bool:
    try:
        sa, sb = a.stat(), b.stat()
    except OSError:
        return False
    if sa.st_dev == sb.st_dev and sa.st_ino == sb.st_ino:
        return True
    if sa.st_size != sb.st_size:
        return False
    try:
        return filecmp.cmp(a, b, shallow=False)
    except OSError:
        return False


def _narrow_linked_clip(old_c: dict, new_c: dict, fps: Fraction) -> list[list[int]] | None:
    """When `new_c` is a partial re-render take based on `old_c`, verify every played frame outside
    `base.rendered` matches the base take on disk (with unchanged identity) and return exact changed
    output intervals, or None when narrowing cannot be proven exact."""
    if old_c.get("kind") != "sequence" or new_c.get("kind") != "sequence":
        return None
    old_seq, new_seq = old_c.get("sequence"), new_c.get("sequence")
    old_link, new_link = old_c.get("link"), new_c.get("link")
    if not (old_seq and new_seq and old_link and new_link):
        return None
    base = new_link.get("base")
    if not isinstance(base, dict) or base.get("rendered") is None or not base.get("pattern"):
        return None
    if new_link["id"] != old_link["id"] or base.get("take") != old_link["take"]:
        return None
    if str(Path(base["pattern"]).resolve()) != str(Path(old_seq["pattern"]).resolve()):
        return None
    if new_c.get("reverse") or new_c.get("stabilize") or new_c.get("filters"):
        return None
    skip = ("sequence", "link", "source")
    if {k: v for k, v in old_c.items() if k not in skip} != {k: v for k, v in new_c.items() if k not in skip}:
        return None
    if any(old_seq[k] != new_seq[k] for k in ("start_number", "count", "fps", "width", "height", "alpha")):
        return None
    if sequence.playback_rate(new_seq, new_c.get("speed", 1)) != fps:
        return None
    try:
        if sequence.inspect(old_seq, headers=False)["identity"] != old_seq["identity"]:
            return None
    except ValueError:
        return None
    first_idx, stop_idx = sequence.source_range(new_c)
    start_num = new_seq["start_number"]
    out_start = new_c["start"]
    out_frames = new_c["frames"]
    rendered = base["rendered"]
    for o in range(out_frames):
        idx = min(stop_idx - 1, first_idx + o)
        proj_f = start_num + idx
        if any(a <= proj_f < b for a, b in rendered):
            continue
        if not _same_frame_file(sequence.frame_path(new_seq, idx), sequence.frame_path(old_seq, idx)):
            return None
    narrowed: list[list[int]] = []
    for o in range(out_frames):
        idx = min(stop_idx - 1, first_idx + o)
        proj_f = start_num + idx
        if any(a <= proj_f < b for a, b in rendered):
            f_out = out_start + o
            if narrowed and narrowed[-1][1] == f_out:
                narrowed[-1][1] = f_out + 1
            else:
                narrowed.append([f_out, f_out + 1])
    return narrowed


def changed_ranges(rec: dict, layout: dict, total: int, *, timeline_now: dict | None = None) -> list[list[int]]:
    """Disjoint half-open intervals where the new layout can affect the output."""
    if rec["layout"]["whole"] != layout["whole"] or rec.get("outside"):
        return [[0, total]]
    old_parts = [tuple(p) for p in rec["layout"]["parts"]]
    new_parts = [tuple(p) for p in layout["parts"]]
    old, new = Counter(old_parts), Counter(new_parts)
    old_only, new_only = old - new, new - old
    extra: list[list[int]] = []
    prev_n = rec.get("timeline")
    if (timeline_now is not None and isinstance(prev_n, dict)
            and prev_n.get("fps") == timeline_now.get("fps")
            and prev_n.get("size") == timeline_now.get("size")
            and len(old_parts) >= len(prev_n.get("video") or ())
            and len(new_parts) >= len(timeline_now.get("video") or ())):
        fps = timeline.rate(timeline_now)
        old_by_span: dict[tuple[int, int], list[tuple[int, dict]]] = {}
        for ko, oc in enumerate(prev_n["video"]):
            old_by_span.setdefault((oc["start"], oc["start"] + oc["frames"]), []).append((ko, oc))
        for kn, nc in enumerate(timeline_now["video"]):
            new_p = new_parts[kn]
            if new_only[new_p] <= 0:
                continue
            for ko, oc in old_by_span.get((nc["start"], nc["start"] + nc["frames"]), ()):
                old_p = old_parts[ko]
                if old_only[old_p] <= 0:
                    continue
                narrowed = _narrow_linked_clip(oc, nc, fps)
                if narrowed is not None:
                    old_only[old_p] -= 1
                    new_only[new_p] -= 1
                    extra.extend(narrowed)
                    break
    spans = [(s, e) for s, e, _ in (old_only + new_only)] + [(s, e) for s, e in extra]
    ranges = []
    for start, end in sorted(spans):
        a = min(max(0, start), total - 1)
        b = max(a + 1, min(total, end))
        if ranges and a <= ranges[-1][1]:
            ranges[-1][1] = max(ranges[-1][1], b)
        else:
            ranges.append([a, b])
    return ranges


def _bounds(ranges: list[list[int]]) -> list[int] | None:
    return [ranges[0][0], ranges[-1][1]] if ranges else None


def _reshaped(n: dict, tl: dict, before: dict | None) -> list[str]:
    """The files that an older framx showed in the wrong shape in this edit, since their pixels are not square."""
    clips = lambda edit: [(c.get("source") or c.get("path"), c) for track in ("video", "overlays") for c in edit.get(track) or []]
    was = {path for path, c in clips((before or {}).get("timeline") or {}) if "stored" not in c}
    # A filter of the edit that names the shape of the pixels had set it right.
    return sorted({Path(path).name for (path, c), (_, raw) in zip(clips(n), clips(tl))
                   if path in was and "stored" in c and "setsar" not in (raw.get("filters") or "")})


@contextmanager
def _staged_movie(out, words, cancel):
    """Keep the previous movie until encoding, subtitle muxing and source checks have all succeeded."""
    out.parent.mkdir(parents=True, exist_ok=True)
    # Delivery already owns a private directory. Keep the encoder's work in that directory
    # so hosts can observe an active export and cancel it without a second staging tree.
    pending = out.with_name(f".framx-{secrets.token_hex(12)}{out.suffix}")
    try:
        yield pending
        check_cancel(cancel)
        write_json(out.with_suffix(".words.json"), words)
        pending.replace(out)
    finally:
        pending.unlink(missing_ok=True)


def render_timeline(tl: dict, output, draft=False, dry_run=False, by: str = "agent", use_defaults: bool = True,
                    private_record: Path | None = None, fixes=(), report=lambda frac, msg: None,
                    cancel: threading.Event | None = None, preview_frames=None, *, reuse_from=None, title_regions=(), source_mix=None,
                    max_duration=None, file_limit=None, require_subtitles=False, on_plan=None, excerpt=None,
                    typed_subtitles=None) -> dict:
    """Render a timeline. Settings it leaves out (size, fit, captions) come from the user's profile for its
    purpose (unless use_defaults is False, such as when reverting to an earlier snapshot). With dry_run,
    nothing is rendered: the result says what would play. A full render or dry run to a file framx rendered before
    also says which of its frames this timeline changes ("changed"); a dry run of a long edit to a file framx has not
    rendered says how to look at part of it first."""
    began = time.monotonic()
    tl = subtitle_tracks.imported(caption_presets.import_words(tl, output))
    tl, applied = with_defaults(tl, memory.defaults(tl.get("purpose")) if use_defaults else {})
    out, prev = Path(output).expanduser().resolve(), None
    if not private_record and out.is_file():
        try:
            prev = json.loads(record_path(out).read_text())
        except (OSError, ValueError):
            pass
    before = reuse_from[1] if reuse_from else prev
    if before:
        before = with_paths(before)
    if before and "crop_paths" not in tl:  # an older framx saved the edit, or the agent wrote the timeline out anew
        saved = before.get("request") or {}
        alike = all(tl.get(key) == saved.get(key) for key in ("fit", "background"))
        tl = {**tl, "crop_paths": saved.get("crop_paths"), **({"framed": saved["framed"]} if alike and "framed" in saved else {})}
    require_copy = isinstance(tl, dict) and tl.get("codec") == "copy"
    if require_copy:
        # The guarantee is for this operation. Keep the encoding choice on later revisions.
        if file_limit or draft or preview_frames or not private_record:
            raise ValueError("Use codec copy with edit_video, without a byte limit or a partial preview.")
        tl = {k: v for k, v in tl.items() if k != "codec"}
        if reuse_from and reuse_from[1]["timeline"].get("codec") == "hevc":
            tl["codec"] = "hevc"
    audition_info = None
    if isinstance(tl, dict) and tl.get("audition") is not None:
        if not isinstance(tl.get("video"), list) or not tl.get("video"):
            raise ValueError('the timeline needs "video": a list with at least one clip')
        clip_num = timeline._validate_audition(tl["audition"], tl["video"])
        plan = timeline.audition_plan(tl, clip_num - 1, strict_snap=False, allow_slot_sound_change=True)
        tl = plan["request"]
        n = plan["after"]
        audition_info = {
            "clip": clip_num,
            "fps": n["fps"],
            "original": timeline.name_of(plan["before"]["video"][clip_num - 1]),
            "alternative": timeline.name_of(n["video"][clip_num - 1]),
            "keep_clip": tl["video"][clip_num - 1],
            "pinned_top": plan["pinned_top"],
            "neighbour_window": plan["neighbour_window"],
            "change_window": plan["change_window"],
            "moved_cuts": plan["moved_cuts"],
            "audio_changes": plan["audio_changes"],
            "dropped_splits": plan["dropped_splits"],
            "speech_warning": timeline_checks.audition_speech_warning(plan["before"], clip_num - 1),
        }
    else:
        n = timeline.normalize(tl)
    caption_note = _subtitle_range(tl.get("subtitles"), n, require_subtitles)
    tl = subtitle_tracks.anchored(timeline.saved_text(tl, n), n)
    if "caption_words" in n:
        tl = {**tl, "caption_words": n["caption_words"]}
    if max_duration is not None:
        planned = float(n["frames"] / timeline.rate(n))
        if planned > max_duration + 1e-9:
            raise ValueError(f"The cut runs {planned:.3f} s, over the {max_duration:g} s limit. "
                             "Shorten a range or choose fewer passages. No movie was written.")
    timeline.check_fonts(n)
    if out.suffix.lower() not in (".mp4", ".mov", ".m4v"):
        raise ValueError(f"{output}: the output must be an .mp4, .mov or .m4v file")
    raw_sources = {c.get("source") or c.get("image") for c in n["video"]} | {a["source"] for a in n["audio"]} \
        | {o.get("path") for o in n["overlays"]}
    sources = {str(Path(p).expanduser().resolve()) for p in raw_sources if p}
    if str(out) in sources:
        raise ValueError("the output would overwrite one of the timeline's own files")
    if preview_frames is not None:
        first, end = frame_range(n, preview_frames)
        if out.exists() and not dry_run:
            raise ValueError("a range preview needs a new output file")
        result = {"output": str(out), "preview_frames": [first, end], "fps": n["fps"], "dry_run": dry_run,
                  "duration": float((end - first) / timeline.rate(n))}
        if audition_info is not None:
            result["audition"] = audition_info
        if shots := records.status(n):
            result["shots"] = shots
        if not dry_run:
            speech = spoken_words.speech_of(n, require_word_times=n["captions"] is not False)
            spoken_words.respell(speech, fixes)
            result.update(_encode(n, out, captioning.placed_captions(n, speech, before, cancel=cancel), draft=True, report=report, cancel=cancel,
                                  preview_frames=(first, end)))
        usage.note("render", mode="preview", frames=end - first, seconds=round(time.monotonic() - began, 2))
        return result
    if out.exists() and not rendered_here(out):
        if changed_after(out):
            raise ValueError(f"{out} changed after framx rendered it, and a render would replace that change: call adopt "
                             "with what you changed to keep it as this render, or remove the file first to render it "
                             "again, or give another output path")
        raise ValueError(f"{out} already exists and framx did not render it: give another output path, or remove the file first")
    w, h = n["size"]
    fps = timeline.rate(n)
    speech, spans = spoken_words.speech_of(n, require_word_times=True), timeline.times(n)
    spoken_words.respell(speech, fixes)
    captioned = captioning.placed_captions(n, speech, before, lambda share: report(.04 * share, "looking for text in the picture"), cancel)
    cues, look = captioning.plain(captioned[0]), captioned[1]
    pops = [[round(a, 6), round(b, 6), edit.join(w[2] for w in words).strip()] for _, e, rows in captioning.on_frames(n, captioned[0])
            for a, b, words in caption_presets.pop_events(rows, e, fps)] if look.get("preset") == "word-pop" else []
    written = []
    if timeline.by_word(n):  # the user's lines, not captions of the speech
        written, cues = pops or cues, []
    own = n["caption_file"] or {}
    both = next(([s, e] for s, e, _ in own.get("captions") or [] if any(a < e and b > s for a, b, _ in cues)), None)
    if both:
        raise ValueError(f"captions is true and caption_file has Caption lines at {both[0]:.2f}-{both[1]:.2f} s: two captions "
                         "of the speech would be drawn at once; set captions to false, or give the file's other lines "
                         "another style than Caption")
    drawn = sorted(cues + [tuple(x) for x in own.get("captions") or []])  # framx's captions and the agent's
    lines = captioning.subtitle_lines(n, drawn)
    issues = timeline_checks.timeline_findings(n, speech, captioned)
    clipped = [issue["detail"] for issue in issues]
    played = spoken_words.played_words(n, speech)
    notes = ["caption_file: none of its lines use the style Caption, so check_video compares none of them with the "
             "speech; give the lines that caption the speech the style Caption"] if own and not drawn and played else []
    if caption_note:
        notes.append(caption_note)
    notes += captioning.emoji_note(n, cues)
    stacked = [k for k, c in enumerate(n["video"], 1) if timeline.split(c)] if h >= w else []
    if stacked and (cues or n["subtitles"]) and look["bottom"] != look["seam"] and not (n["caption_style"] or {}).get("position"):
        notes.append(f"video clip {stacked[0]} stacks two crops and other clips show one picture, so the captions keep their "
                     f"usual place, over the lower crop: give caption_style \"position\": {look['seam']:g} to put them on "
                     "the seam between the crops, for the whole video")
    if moved := [f"{s:.1f}-{e:.1f} s" for s, e, bottom in n.get("caption_places") or [] if bottom]:
        notes.append(f"Captions at {', '.join(moved[:4])}{', …' * (len(moved) > 4)} keep clear of text that is already in the picture. "
                     "caption_style position would keep every line in one place.")
    from .picture_checks import flat_grounds  # loads OpenCV
    if ground := flat_grounds(n, cancel):  # an opaque overlay on a flat ground may have lost its transparency
        notes.append(ground)
    notes += smooth.advice(tl, n, before)
    notes += hide.elsewhere(tl, n, before) + spoken_words.heard_elsewhere(tl, n, before)
    notes += kinetic.letters_note(n)
    if before and any(follow.moves(c) and "crop_path" not in c for c in (before.get("timeline") or {}).get("video", [])):
        notes.append("An older framx saved this edit. Its shots that follow a subject are framed again, so look at them.")
    if names := _reshaped(n, tl, before):
        notes.append(f"An older framx showed {', '.join(names)} too narrow or too wide, since its pixels are not square. "
                     "It has its true shape now, so look at the framing.")
    tl = hide.settled(keep_paths(tl, n), n)
    result = {"output": str(out), "duration": n["duration"], "width": w, "height": h, "timeline": n, "captions": len(lines),
              "speech_captions": len(drawn), "timeline_findings": issues,
              "clipped": clipped, "widened": widened(n), "camera": camera_notes(n, cancel), "notes": notes, "applied": applied,
              "described": timeline.describe(n),
              "srt": None, "sound": None, "draft": draft, "dry_run": dry_run, "words": None, "changed": None,
              "corrected": spoken_words.corrected(n, speech)}
    if on_plan is not None:
        on_plan(n, captioned)
    if dry_run and (cues or n["subtitles"]):
        # Report the computed geometry, including changes made by a resize.
        top, bottom = captioning.caption_box(n, look, look["rows"])
        large = caption_presets.ALONE if look.get("preset") == "word-pop" else 1
        result["caption_layout"] = {"top": top, "bottom": bottom, "font_px": round(look["size"] * large),
                                    "rows": look["rows"] // large, "phone": captioning.feed(w, h)}
    if story := timeline_checks.story_notes(tl, n, audition_clip=(audition_info["clip"] - 1 if audition_info else None)):
        result["story"] = story
    if audition_info is not None:
        result["audition"] = audition_info
    had_srt = not private_record and previous_srt(out, prev, bool(lines))
    # every word as it plays, for captions the agent writes itself (caption_file); a proposal's is published with it
    grouped = captioned[0] if n["captions"] is not False else \
        captioning.caption_cues({**n, "phrased": captioning.by_phrase(n, before)}, speech, grouped=True, cancel=cancel)[0]
    for track in n.get("subtitle_tracks") or []:
        if track.get("source") == subtitle_tracks.SPEECH:
            track["lines"] = [list(line) for line in captioning.plain(grouped)]
    words, path = captioning.words_of(out, n, played, grouped), out.with_suffix(".words.json")
    result["words"] = {"path": str(path), "words": len(words["words"]), "captions": len(words["cues"])}
    layout = frame_layout(n, captioned)
    if file_limit:
        layout["reuse"] = None  # an export squeezed into a size is no source of frames for one that is not
    made = (before or {}).get("layout") or {}
    keys = made.get("streams") or {}
    other = [name for name, key in layout["streams"].items() if keys.get(name) != key]
    if kept := [name for name in (unedited(before, n, drawn, pops or written) if keys and other else []) if name in other]:  # another framx made it
        before = {**before, "layout": {**made, "streams": {**keys, **{name: layout["streams"][name] for name in kept}}}}
    if shots := records.status(n, prev=prev, check_prev_identity=dry_run):
        result["shots"] = shots
    if prev and prev.get("layout"):  # the last render to this file, by a framx that keeps its layout
        ranges = changed_ranges(prev, layout, n["frames"], timeline_now=n)
        result["changed"] = {"frames": _bounds(ranges), "ranges": ranges, "of": n["frames"], "fps": n["fps"],
                             "took": prev["took"]}
    elif dry_run and not prev and n["duration"] >= LONG:  # its first full render is still to come
        notes.append(f"a full render encodes all {n['frames']} frames: to look at a part you changed before rendering them "
                     f"all, render preview_frames: [start, end] in output frames ({n['fps']} per second) to a new output path")
    packet_source = None
    tracks = [track for track in n.get("subtitle_tracks") or [] if track["lines"]]
    # For an ordinary mute, retain title edit points. Explicit copy, audio mixing and subtitle tracks favour original packets.
    if (private_record and not (reuse_from or preview_frames or draft or file_limit or cues or n.get("codec"))
            and out.suffix.lower() == ".mp4" and
            (require_copy or not dry_run and (tracks or not _no_soundtrack(n) and (
                n["audio"] or n.get("voice_clean") or n["loudness"] is not None or any(c.get("mute_at") for c in n["video"]))))):
        from . import smart_copy
        packet_source = smart_copy.original_picture(n, cancel, part=require_copy)
    if require_copy:
        if reuse_from:
            source = reuse_from[0]
            mp4 = out.suffix.lower() == ".mp4"
            if not mp4 or reusable_stream(before, source, layout, whole=True) not in ("picture", "movie"):
                if mp4 and excerpt:
                    from . import smart_copy
                    packet_source = smart_copy.excerpt(source, excerpt["first"], n, cancel)
                if not packet_source:
                    raise ValueError("codec copy needs an unchanged picture, whole or one range of it. "
                                     "Omit codec to re-encode the edit.")
        elif not packet_source:
            raise ValueError("codec copy needs one range of a constant-rate H.264 MP4 at its original size, saved as MP4. "
                             "Omit codec to re-encode with these changes.")
    if dry_run:
        write_json(path, words)
        usage.note("render", mode="dry_run", frames=n["frames"], changed=(result["changed"] or {}).get("frames"), seconds=round(time.monotonic() - began, 2))
        return result
    rec = private_record or record_path(out)
    source, baseline = reuse_from[0] if reuse_from else out, before
    # Save As keeps unchanged, independently verified streams in a new file.
    whole = bool(reuse_from and private_record and not preview_frames and not out.exists())
    reused = None if draft or out.suffix.lower() != ".mp4" else reusable_stream(baseline, source, layout, whole=whole)
    # A legacy silent edit may have a dummy AAC track. Preserve the requested
    # stream layout even when a previous timeline has the same mix signature.
    if reused in ("mix", "movie") and bool(baseline["sound"].get("omitted")) != _no_soundtrack(n):
        reused = None
    # Never patch an earlier patch. Re-render from clean sources and run the same delivery checks.
    if title_regions and (not private_record or not reuse_from or reused != "mix" or kept or baseline.get("patched_title")
                          or _digest({**baseline["timeline"], "overlays": []}) != _digest({**n, "overlays": []})):
        title_regions = ()
    size_reference = None
    if file_limit:
        if tracks:
            file_limit["subtitle_bytes"] = subtitle_tracks.room(tracks)  # they go in after the picture is encoded
        if reused == "movie" and Path(source).stat().st_size > file_limit["max_bytes"] - file_limit.get("subtitle_bytes", 0):
            # Both streams match. Size the container and audio directly from
            # the verified previous export, then run two passes on the sources.
            size_reference = Path(source)
            reused = "mix"
        title_regions = ()
        if reused == "picture":
            reused = None
    # The prior file also supplies verified picture regions. Silent versions
    # can use those pixels without claiming to have copied an audio stream.
    same_mix = reused == "mix"
    if same_mix and _no_soundtrack(n):
        reused = None
    result["reused"] = reused
    if reused:
        report(0.03, f"Reusing the unchanged {reused}")
    edit_points = bool(private_record and by == "agent" and not file_limit and not draft
                       and out.suffix.lower() == ".mp4" and n["duration"] <= 90
                       and not title_regions and not preview_frames and not n.get("codec"))
    if require_copy and reused not in ("picture", "movie") and not packet_source:
        raise ValueError("The source changed before copying. Check the latest edit.")
    held = [track for track in baseline["timeline"].get("subtitle_tracks") or [] if track["lines"]] if reused == "movie" else []
    from . import relink
    with _staged_movie(out, words, cancel) as bare, relink.recording(n, before, cancel, draft) as source_files:
        if reused == "movie":
            shutil.copyfile(source, bare)
            if _movie_hash(bare) != baseline["movie_hash"]:
                raise ValueError("The earlier export changed during copying. Reopen it before editing.")
            if file_limit:
                file_limit["original_bytes"] = bare.stat().st_size
            stats = baseline["sound"]
        else:
            copy_from = packet_source[2] if packet_source else None
            if copy_from is not None:
                # A trim keeps the original sound packets as well, unless the edit asks for another mix.
                span = float(copy_from / fps), float(n["frames"] / fps)
                if not reuse_from:
                    source_mix = sound.original_aac(n, cancel=cancel, part=True)
                elif excerpt["sound"] and probe(source)["audio"]:
                    source_mix = sound.copied(source, *span, cancel=cancel)
                result["copied_span"] = span
            copy_picture = source if reused == "picture" else packet_source[0] if packet_source else None

            def ahead(work, says) -> bool:
                """Do what the picture needs before it is encoded, and leave the encode the rest of the progress."""
                nonlocal report
                rest = report
                if copy_picture or not work(n, lambda share: rest(.04 + .36 * share, says), cancel):
                    return False
                report = lambda frac, msg: rest(.4 + .6 * frac, msg)
                return True
            ahead(smooth.prepare, "drawing slow motion")
            if ahead(hide.find, "looking for faces"):
                notes += hide.told(n, before and before.get("timeline"), cancel)
            copy_mix = (source, baseline["sound"]) if same_mix else source_mix
            some = None
            if not (copy_picture or file_limit or title_regions or n.get("codec")) and out.suffix.lower() == ".mp4":
                from . import partial
                kept = (not draft and baseline and not (baseline.get("outside") or baseline.get("patched_title"))
                        and Path(source).is_file() and baseline.get("movie_hash") == _movie_hash(source))
                write = functools.partial(_encode, n, captioned=captioned, draft=draft, cancel=cancel, edit_points=edit_points)
                some = partial.encode(n, layout, baseline if kept else None, source, bare, write, sound=copy_mix, report=report, cancel=cancel)
            if some:
                stats, copied, encoded = some
                if encoded < n["frames"]:
                    result["encoded"] = encoded
                if copied:
                    result.update(copied_ranges=copied, copied_frames=max(copied, key=lambda span: span[1] - span[0]))
            else:
                stats = _encode(n, bare, captioned, draft, report=report, cancel=cancel, copy_picture=copy_picture,
                                copy_mix=copy_mix, copy_from=copy_from, title_regions=title_regions, file_limit=file_limit,
                                edit_points=edit_points, size_reference=size_reference)
        if tracks != held and not draft:
            report(0.98, "Adding the subtitle tracks")
            subtitle_tracks.write(bare, bare, tracks, cancel)
            if reused == "movie":
                result["reused"] = "streams"
    if packet_source or (require_copy and reused == "picture"):
        from . import smart_copy
        expected = packet_source[1] if packet_source else smart_copy.packets(source, n, cancel)
        if not expected or smart_copy.packets(out, n, cancel) != expected:
            raise ValueError("The output picture packets or their timing changed during copy. No movie was published.")
        result["same_video_packets"] = True
    if reused in ("picture", "movie"):
        # The record says how this picture was drawn, and when its captions show.
        if keys.get("picture") != layout["streams"]["picture"]:  # by another framx: the next change of the picture draws all of it
            layout["whole"] = made.get("whole")
        layout = {**layout, "reuse": made.get("reuse"), "streams": {**layout["streams"], "picture": keys.get("picture")}}
        drawn = [tuple(line) for line in baseline["cues"]]
        lines = captioning.subtitle_lines(n, drawn)
        result.update(captions=len(lines), speech_captions=len(drawn), title_edit_points=baseline.get("title_edit_points", []))
        if require_copy:
            result["same_video_packets"] = True
    elif edit_points and not packet_source:
        from . import smart_copy
        result["title_edit_points"] = smart_copy.boundaries(n)
    srt = edit.srt(lines)
    if lines:
        result["srt"] = str(out.with_suffix(".srt"))
        out.with_suffix(".srt").write_text(srt)
    elif had_srt:
        out.with_suffix(".srt").unlink(missing_ok=True)
    info = probe(out)
    cards = [[round(s, 3), round(e, 3)] for c, (s, e) in zip(n["video"], spans) if c["kind"] == "title"]
    first = next((c["source"] for c in n["video"] if c["kind"] == "clip"), None)
    music = next((t["under"] for a, t in zip(n["audio"], stats["tracks"]) if a["role"] == "music" and t["under"] is not None), None)
    settings = review_settings(tl, n, bool(cues) or n["captions"] is True, music)
    if typed_subtitles is None and before:
        typed_subtitles = timeline_diff.typed_subtitles(before, tl)
    rec.parent.mkdir(parents=True, exist_ok=True)
    replaced = save_record(rec, {
        "output": str(out), "mtime": out.stat().st_mtime_ns, "rendered_at": time.time(), "by": by, "framx": __version__,
        "source": first, "timeline": n, "request": tl, "cues": drawn,
        **({"source_files": source_files} if source_files else {}),
        **({"corrected": result["corrected"]} if result["corrected"] else {}),
        **({"word_events": pops} if pops and cues else {}),
        **({"written": written} if written else {}),  # what shows at a time of the written lines
        **({"typed_subtitles": typed_subtitles} if typed_subtitles else {}),
        **({"srt_hash": _digest(srt)} if lines else {}),
        **({"title_edit_points": result["title_edit_points"]} if result.get("title_edit_points") else {}),
        **({"dialogue": captioning.plain(grouped)} if grouped and not cues else {}),
        "cuts": [[c["in"], c["out"]] for c in n["video"] if c["kind"] == "clip"],
        "joins": [round(s + (c["transition"]["frames"] / fps / 2 if c["transition"] else 0), 3)  # a transition's middle
                  for k, (c, (s, _)) in enumerate(zip(n["video"], spans)) if k and k not in timeline.seamless(n)],
        "findings": issues, "card": cards[-1] if n["video"][-1]["kind"] == "title" else None,
        "text_spans": cards + [[o["start"], o["end"]] for o in n["overlays"] if _blocks_captions(o)] + [x[:2] for x in n["subtitles"]],
        "caption_box": baseline.get("caption_box") if reused in ("picture", "movie") else
        [0.0, 1.0] if own.get("captions") else  # the agent's captions may sit anywhere: read the whole frame
        captioning.caption_box(n, look, captioning.rows_high(n, look, captioned[0]))
        if cues or n["subtitles"] else None,
        **({"patched_title": True} if title_regions or (reused in ("picture", "movie") and baseline.get("patched_title")) else {}),
        "movie_hash": None if draft else _movie_hash(out), "reused": result["reused"],
        "sound": stats, "settings": settings, "layout": layout, "took": round(time.monotonic() - began, 2)})
    result.update(duration=info["duration"], sound=stats, replaced=None if private_record else replaced)
    report(1.0, "done")
    usage.note("render", mode="draft" if draft else "full", frames=n["frames"], changed=(result["changed"] or {}).get("frames"), seconds=round(time.monotonic() - began, 2))
    return result


def render(idx: edit.Index, cuts: list, output, captions: bool | None = None, size: str | None = None,
           fit: str | None = None, focus: list[float] | None = None, end_card: list[str] | None = None,
           card_seconds=2.0, length: float | None = None, purpose: str | None = None, limit: bool = True,
           audio: list | None = None, draft: bool = False, dry_run: bool = False, caption_style: dict | None = None,
           caption_file: str | None = None, report=lambda frac, msg: None,
           cancel: threading.Event | None = None, preview_frames=None) -> dict:
    """The simple case: parts of one video back to back. With `length`, the video comes out that long: the end
    card lasts whatever the cuts leave, 1 to 3 s, and without a card the cuts must already add up to it.
    Unless limit is False (the user's own edit), cuts over twice the length the user keeps for this purpose
    are refused when length is not given. `audio` adds music or other sound, and `caption_style` and
    `caption_file` set how the captions look and the agent's own script, as in a timeline."""
    if not cuts:
        raise ValueError("the cut list is empty")
    fps = idx.meta.get("fps") or 30.0
    cuts = [[round(edit.secs(s), 3), round(edit.secs(e), 3)] for s, e in cuts]
    content = sum(max(1, round((e - s) * fps)) for s, e in cuts) / fps
    if limit and length is None and (why := memory.too_long(purpose, content)):
        raise ValueError(why)
    tl = timeline.from_cuts(idx.source, cuts, fps, captions, size, fit, focus, end_card, card_seconds, length, purpose)
    tl.update(length=length, audio=audio or [], caption_style=caption_style, caption_file=caption_file)
    return render_timeline(tl, output, draft=draft, dry_run=dry_run, report=report, cancel=cancel, preview_frames=preview_frames)


def changed_line(ch: dict) -> str:
    """What a render's "changed" says, with the call that previews the change when a full render is slow."""
    if not ch["frames"]:
        return "no frame changed since the last render to this path"
    (a, b), total, fps = ch["frames"], ch["of"], Fraction(ch["fps"])
    ranges = ch.get("ranges") or []
    if len(ranges) > 1:
        spans = ", ".join(f"[{s}, {e})" for s, e in ranges[:8])
        if len(ranges) > 8:
            spans += f" and {len(ranges) - 8} more ranges"
        return f"frames {spans} of {total} may differ since the last render to this path. Preview each range separately."
    line = f"frames [{a}, {b}) of {total} ({float(a / fps):.2f}-{float(b / fps):.2f} s) changed since the last render to this path"
    if ch["took"] >= SLOW and 5 * (b - a) < total:
        line += (f", which took {ch['took']:.0f} s: to look at them before rendering the whole edit, render "
                 f"preview_frames: [{a}, {b}] to a new output path")
    return line


def report(r: dict) -> str:
    if "preview_frames" in r:
        first, end = r["preview_frames"]
        where = "dry run" if r["dry_run"] else f"{r['output']} ({r['mix']})"
        lines = [f"Range preview [{first}, {end}) at {r['fps']} fps, {r['duration']:.3f} s: {where}"]
        if r.get("audition"):
            lines += timeline_checks.audition_lines(r["audition"])
        lines += records.shot_lines(r.get("shots"))
        return "\n".join(lines)
    n = r["timeline"]
    if r["dry_run"]:
        lines = ["not rendered (dry run). It would play:", r["described"]]
    else:
        caps = f"{r['captions']} caption lines burned in (also in {r['srt']})" if r["captions"] else "no captions"
        lines = [f"wrote {r['output']}: {r['duration']:.2f} s, {r['width']}x{r['height']}, {len(n['video'])} clips, {caps}"
                 + (" (draft quality)" if r["draft"] else ""), r["described"]]
        if r.get("reused"):
            lines.append(f"Copied the unchanged {r['reused']} stream without re-encoding.")
        if r.get("encoded"):
            lines.append(f"Encoded {r['encoded']} of {n['frames']} frames. The others are copied from the earlier version.")
        simple = timeline.cuts_of(n)
        if simple:
            f = timeline.rate(n)
            exact = [[c["in"], round(c["in"] + float(c["frames"] / f), 3)] for c in n["video"] if c["kind"] == "clip"]
            lines.append(f"cuts as rendered (whole frames): {json.dumps(exact)}")
        s = r["sound"]
        if s and s["loudness"] is not None:
            lines.append(f"sound: {s['loudness']:.1f} LUFS, peak {s['peak']:.1f} dBFS"
                         + (f", moved {s['change']:+.1f} dB toward {s['target']:g} LUFS" if s["target"] is not None and s["change"] else "")
                         + (f", the loudest peaks limited by up to {s['limited']:g} dB" if s.get("limited") else "")
                         + (f", {s['held_back']:.1f} dB short of the target so the peaks do not distort" if s["held_back"] > 0.5 else "")
                         + (f", music ducked for {s['ducked']:.1f} s" if s["ducked"] else ""))
            for a, t in zip(n["audio"], s["tracks"]):
                if a["under"] is not None and t["under"] is None and a["role"] != "voice" and not a.get("lost"):
                    lines.append(f"{Path(a['source']).name}: the clips are silent, so there are no voices to sit under "
                                 "and it keeps its own level")
    if r.get("changed"):
        lines.insert(2, changed_line(r["changed"]))
    lines += ((r.get("widened") or []) + (r.get("camera") or []) + (r.get("story") or [])
              + records.shot_lines(r.get("shots")) + (r.get("notes") or []))
    if r.get("audition"):
        lines += timeline_checks.audition_lines(r["audition"])
    if r.get("replaced"):
        lines.append(f"this replaced a version with changes made outside framx ({'; '.join(r['replaced'])}), which are not "
                     "in this render: make them again and adopt it, or put them in the timeline")
    if r.get("words"):
        lines.append(f"words as they play, in output seconds: {r['words']['path']} ({r['words']['words']} words, "
                     f"{r['words']['captions']} captions as framx groups them)")
    if r["applied"]:
        lines.append("from the user's profile: " + taste.in_words(r["applied"]))
    if r["clipped"]:  # first, after the file line, so they are read
        lines[1:1] = [f"problems to fix before you hand it over ({len(r['clipped'])}):"] + [f"{k}. {m}" for k, m in enumerate(r["clipped"], 1)]
    return "\n".join(lines)
