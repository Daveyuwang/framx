"""What the picture of a finished video shows: one that stands still, blank or missing frames, a jump in exposure, flicker,
transparency that was lost, text that is hard to read or that an image generator garbled."""
import math
import os
import re
import subprocess
import tempfile
import threading
from fractions import Fraction
from functools import partial
from pathlib import Path

import cv2
import numpy as np

from . import sequence, timeline
from .checks import finding
from .media import added, capture, check_cancel, ffmpeg, held_frame, probe, square, video_input
from .ocr import caption_bands, ocr_lines, tokens

STILL_RATE = 2      # pictures a second the still check compares
STILL_WIDTH = 160   # pixels across: a small picture-in-picture or a thin waveform still shows its movement
MOVES = 1.0         # mean change in grey level over the 4x4 block of the frame that changes most: movement
NEW_PICTURE = 0.10  # share of the frame that changes at once at a cut or a new card
SUSTAINED = 4       # changes in a row (2 s) that make movement, unlike a label swapped or a title fading in on a card
STILL_NOTE = 3.0    # a still stretch this long is measured
STILL_LONG = 10.0   # one this long and over half the video is a problem
# On four rounds of an agent benchmark (40 clips) these flagged the four Mandarin readings delivered as one card with
# changing captions (39 of 40 s still) and no other clip; a keynote with a small speaker inset and an audiogram with
# a thin waveform never stood still, and end cards measured 2 to 8 s.


def still_spans(change, area) -> list[tuple[float, float]]:
    """Where the picture stands still, as (start, end) seconds, from each pair of frames 1/STILL_RATE s apart: how much
    its most changed block changes and what share of the frame changes. A change breaks a still stretch when it changes
    NEW_PICTURE of the frame or more (a cut, a new card) or when SUSTAINED pairs in a row change (movement); a few
    changes in a small part of the frame, such as a label swapped on a card, do not."""
    moving = [c >= MOVES for c in change]
    breaks, k = [False] * len(moving), 0
    while k < len(moving):
        if not moving[k]:
            k += 1
            continue
        j = k
        while j < len(moving) and moving[j]:
            j += 1
        for i in range(k, j):
            breaks[i] = j - k >= SUSTAINED or area[i] >= NEW_PICTURE
        k = j
    out, start = [], None
    for i, b in enumerate([*breaks, True]):
        if not b and start is None:
            start = i
        elif b and start is not None:
            out.append((start / STILL_RATE, i / STILL_RATE))
            start = None
    return out


def still_mask(rec: dict | None, r: dict, h: int, w: int) -> np.ndarray:
    """The part of a (h, w) frame the still check leaves out, where captions change while the picture stands still:
    the caption bands a render drew, 2% wider each way, or, for the agent's own caption_file (drawn anywhere) and a
    file with no captions framx drew, everywhere OCR read a caption line in the whole video. Never frame by frame: a
    caption OCR missed for a moment would read as movement."""
    m = np.zeros((h, w), bool)
    if (bands := caption_bands(rec)) and list(bands[0]) != [0.0, 1.0]:
        for top, bottom in bands:
            m[max(0, int((top - 0.02) * h)):min(h, int(np.ceil((bottom + 0.02) * h))), :] = True
        return m
    for left, top, right, bottom in r.get("caption_boxes") or []:
        m[max(0, int((top - 0.01) * h)):min(h, int(np.ceil((bottom + 0.01) * h))),
          max(0, int((left - 0.01) * w)):min(w, int(np.ceil((right + 0.01) * w)))] = True
    return m


def still_picture(video: Path, rec: dict | None, r: dict, cancel=None) -> tuple[list[dict], list[str]]:
    """(problems, measurements): where nothing in the frame but the captions changes. A still stretch of STILL_NOTE s
    is measured; one of STILL_LONG s that is over half the video is a problem: a voice over one unchanging card."""
    p = probe(video, cancel=cancel)
    if not p["width"] or not p["duration"]:
        return [], []
    h = max(4, round(p["height"] * STILL_WIDTH / p["width"] / 2) * 2)
    proc = capture([ffmpeg(), "-v", "error", "-i", str(video), "-an", "-vf",
                           f"fps={STILL_RATE},scale={STILL_WIDTH}:{h},format=gray", "-f", "rawvideo", "-"],
                          cancel=cancel)
    if proc.returncode:
        detail = proc.stderr.decode("utf-8", "replace").strip()[-300:] or f"exit {proc.returncode}"
        raise RuntimeError(f"ffmpeg still-picture check failed (exit {proc.returncode}): {detail}")
    raw = proc.stdout
    size = h * STILL_WIDTH
    frames = np.frombuffer(raw[:len(raw) // size * size], np.uint8).reshape(-1, h, STILL_WIDTH).astype(np.int16)
    keep = ~still_mask(rec, r, h, STILL_WIDTH)
    if len(frames) < 2 or keep.mean() < 0.2:
        return [], []
    d = np.abs(np.diff(frames, axis=0))
    bh, bw, change = h // 4, STILL_WIDTH // 4, np.zeros(len(d))
    for i in range(4):
        for j in range(4):
            k = keep[i * bh:(i + 1) * bh, j * bw:(j + 1) * bw]
            if k.mean() >= 0.2:  # a block mostly under the captions says little
                change = np.maximum(change, d[:, i * bh:(i + 1) * bh, j * bw:(j + 1) * bw][:, k].mean(axis=1))
    area = (d[:, keep] > 12).mean(axis=1)
    spans = [(a, b) for a, b in still_spans(change, area) if b - a >= STILL_NOTE]
    if not spans:
        return [], []
    dur = p["duration"]
    a, b = max(spans, key=lambda s: s[1] - s[0])
    details = [f"picture still (nothing but the captions changes) for {STILL_NOTE:g} s or more at "
               + ", ".join(f"{s:.1f}-{e:.1f}" for s, e in spans[:8]) + f" s, the longest {b - a:.1f} s of {dur:.1f} s"]
    if b - a < STILL_LONG or b - a <= dur / 2:
        return [], details
    return [finding("Picture stands still",
                    f"the picture stands still for {b - a:.1f} s of the {dur:.1f} s ({a:.1f}-{b:.1f} s): nothing in the "
                    "frame changes but the captions, so a viewer has nothing to watch. Give the voice something that "
                    'moves with it: a waveform overlay ({"waveform": "voices", "box": [x, y, width, height]}, clear of the '
                    "captions), a new card or picture for each part of what is said, or pictures or footage under the "
                    "voice that you find or make; or tell the user why the picture stays still", a, b, kind="still_picture")], details


# --- the picture: the frames framx rendered, the transparency it drew, and what a viewer may trip over ---

SCAN_WIDTH = 160    # pixels across of the small frames the picture checks measure, every frame of the video
FLAT_SHARE = 0.995  # share of a frame within FLAT_LEVELS of its median colour that makes it a single colour: all but
# a speck, so a plain picture with a small moving square (0.7% of the frame) or a slide with a line of text is not one
FLAT_LEVELS = 8     # 8-bit levels from the median colour that still count as that colour
BLANK = 0.5         # s of a single colour, with no colour clip, title card or fade to explain it, worth a word
JUMP_SPAN = 0.5     # s either side of a cut whose frames are compared, past any transition
JUMP_LUMA = 0.2     # change in mean luma (black 0, white 1) across a cut worth a word
JUMP_TINT = 0.05    # change in mean colour offset (Cb and Cr, shares of the colour range) across a cut worth a word
FLICKER = 4         # 8-bit levels the mean luma moves from frame to frame, up and down in turn, that make flicker
FLICKER_RUN = 8     # such changes in a row that make a flickering stretch
LOW_CONTRAST = 3.0  # WCAG contrast below which even large text is hard to read
AI_TEXT_RATE = 2    # frames a second OCR reads inside AI-generated clips
SEEN_TWICE = 2      # reads of a line it takes to list it as text in an AI-generated picture: one read may be a texture
KEYS = re.compile(r"key|alphamerge|maskedmerge|alphaextract")  # filters that make part of a picture transparent
# Where an overlay's picture is transparent, an adopted change must leave the picture under it: compared in blocks of
# 4x4 pixels with the render drawn again, after the rest of the picture is matched to it (so a grade passes), the part
# is drawn opaque when OPAQUE_SHARE of its blocks differ by more than OPAQUE_LEVELS and it differs on average
# OPAQUE_RATIO times as much as the rest of the picture does.
OPAQUE_LEVELS = 12
OPAQUE_SHARE = 0.5
OPAQUE_RATIO = 3.0
# why a render's timeline may not draw again: a file gone, or a record an older framx wrote; then it is said, not checked
UNDRAWN = (OSError, RuntimeError, ValueError, KeyError, TypeError)


def scan_size(p: dict) -> tuple[int, int]:
    """(width, height) of the small frames: SCAN_WIDTH across, a height divisible by 4 for 4x4 blocks and colour."""
    return SCAN_WIDTH, max(4, round(p["height"] * SCAN_WIDTH / p["width"] / 4) * 4)


def planes(raw: bytes, w: int, h: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The y, u and v planes of one yuv420p frame."""
    a = np.frombuffer(raw, np.uint8)
    return (a[:w * h].reshape(h, w), a[w * h:w * h * 5 // 4].reshape(h // 2, w // 2),
            a[w * h * 5 // 4:w * h * 3 // 2].reshape(h // 2, w // 2))


def scan(video: Path, size: tuple[int, int], keep: np.ndarray, picks=(), cancel=None) -> dict:
    """Every frame the file holds, in one decode: each one's time and, measured small (size) over the part `keep`
    leaves clear of the captions, its exposure (motion.exposure), the share of it at its median colour and that
    colour; and the frames numbered in `picks` at full size, as (y, u, v) planes."""
    from .motion import exposure
    w, h = size
    p = probe(video, cancel=cancel)
    full_w, full_h = p["width"], p["height"]
    picks = sorted(set(picks))
    chosen = added([f"eq(n,{k})" for k in picks])
    graph = (f"[0:v:0]showinfo=checksum=0{square(p)},split=2[a][b];[a]scale={w}:{h}:flags=area:out_range=tv,format=yuv420p[s];"
             + (f"[b]select='{chosen}',scale=out_range=tv,format=yuv420p[k]" if picks else "[b]nullsink"))
    keep_uv = keep.reshape(h // 2, 2, w // 2, 2).all(axis=(1, 3))
    stats, held = [], []

    def measure(chunk):
        a = np.frombuffer(b"".join(chunk), np.uint8).reshape(len(chunk), -1)
        y = a[:, :w * h].reshape(-1, h, w)[:, keep]
        u = a[:, w * h:w * h * 5 // 4].reshape(-1, h // 2, w // 2)[:, keep_uv]
        v = a[:, w * h * 5 // 4:].reshape(-1, h // 2, w // 2)[:, keep_uv]
        mid = [np.median(x, axis=1, keepdims=True) for x in (y, u, v)]
        near = lambda x, m: np.abs(x.astype(np.int16) - m) <= FLAT_LEVELS
        flat = np.minimum(near(y, mid[0]).mean(axis=1), (near(u, mid[1]) & near(v, mid[2])).mean(axis=1))
        for k in range(len(chunk)):
            stats.append((*exposure(y[k], u[k], v[k]), flat[k], *(float(m[k, 0]) for m in mid)))

    out, into = os.pipe() if picks else (None, None)
    with tempfile.TemporaryFile() as errors:
        try:
            proc = subprocess.Popen([ffmpeg(), "-nostdin", "-nostats", "-v", "info", "-i", str(video), "-filter_complex", graph,
                                     "-map", "[s]", "-fps_mode", "passthrough", "-f", "rawvideo", "pipe:1",
                                     *(["-map", "[k]", "-fps_mode", "passthrough", "-f", "rawvideo", f"pipe:{into}"] if picks else [])],
                                    stdout=subprocess.PIPE, stderr=errors, pass_fds=(into,) if picks else (),
                                    start_new_session=True)
        finally:
            if into is not None:
                os.close(into)

        def drain():
            size_full = full_w * full_h * 3 // 2
            with os.fdopen(out, "rb") as f:
                while len(b := f.read(size_full)) == size_full:
                    held.append(planes(b, full_w, full_h))
        reader = threading.Thread(target=drain, daemon=True) if picks else None
        if reader:
            reader.start()
        frame, chunk = w * h * 3 // 2, []
        try:
            while len(b := proc.stdout.read(frame)) == frame:
                chunk.append(b)
                if len(chunk) == 128:
                    check_cancel(cancel)
                    measure(chunk)
                    chunk = []
            if chunk:
                measure(chunk)
        except BaseException:
            proc.kill()
            raise
        finally:
            proc.stdout.close()
            proc.wait()
            if reader:
                reader.join()
        errors.seek(0)
        log = errors.read().decode("utf-8", "replace")
    if proc.returncode or not stats:
        detail = "\n".join(x for x in log.splitlines() if "showinfo" not in x).strip()[-300:]
        raise RuntimeError(f"ffmpeg could not decode the picture of {video.name} to check it: {detail}")
    a = np.array(stats)
    times = [float(x) for x in re.findall(r"n:\s*\d+ pts:\s*\S+ pts_time:\s*(-?[0-9.]+)", log)]
    if len(times) != len(a):  # a frame without a time: count them at the probed rate
        times = list(np.arange(len(a)) / (p["fps"] or 30))
    return {"times": np.array(times), "luma": a[:, 0], "black": a[:, 1], "white": a[:, 2], "cb": a[:, 3], "cr": a[:, 4],
            "flat": a[:, 5], "colour": a[:, 6:9], "picks": dict(zip(picks, held))}


def missing_frames(n: dict, times: np.ndarray) -> tuple[dict | None, str | None]:
    """(problem, measurement): frames the render made that the file no longer has, and where they went missing; or
    frames it has that the render did not make."""
    fps, want, got = timeline.rate(n), n["frames"], len(times)
    if got > want:
        return None, f"frames: the file has {got} frames where framx rendered {want}: some frames repeat"
    if got == want:
        return None, None
    step, end = float(1 / fps), float(want / fps)
    gaps = ([(0.0, float(times[0]))] if times[0] > step / 2 else []) \
        + [(float(a) + step, float(b)) for a, b in zip(times[:-1], times[1:]) if b - a > 1.5 * step] \
        + ([(float(times[-1]) + step, end)] if end - (times[-1] + step) > step / 2 else [])
    if gaps:
        where = "missing at " + ", ".join(f"{a:.2f}-{b:.2f} s" for a, b in gaps[:6])
        at, stop = gaps[0][0], gaps[-1][1]
    else:
        where = f"dropped throughout: it plays {got / end:.3g} frames a second where the render made {float(fps):g}"
        at, stop = 0.0, end
    return finding("Frames missing", f"frames are missing: the file has {got} of the {want} frames framx rendered, {where}. "
                   "The change made to it after the render dropped them, so the edit ends early or jumps: make that change in "
                   "the timeline and render again, or redo it keeping every frame", at, stop, kind="frames_missing"), None


def ranges(frames, gap: int = 12) -> list[tuple[int, int]]:
    """The frames as [start, end) runs, one run while they are fewer than `gap` frames apart."""
    out = []
    for f in sorted(set(frames)):
        if out and f - out[-1][1] < gap:
            out[-1][1] = f + 1
        else:
            out.append([f, f + 1])
    return [(a, b) for a, b in out]


def drawn_again(rec: dict, tl: dict, frames, size: tuple[int, int], cancel=None) -> dict:
    """Output frames of the timeline `tl`, the request of a render's record or a change of it, drawn again through framx's
    lossless range preview: {frame: (y, u, v)} at full size."""
    from .render import render_timeline
    w, h = size
    got = {}
    with tempfile.TemporaryDirectory() as tmp:
        for i, (a, b) in enumerate(ranges(frames)):
            out = Path(tmp) / f"{i}.mov"
            render_timeline(tl, out, use_defaults=False, preview_frames=[a, b], reuse_from=(None, rec), cancel=cancel)
            want = [f for f in sorted(set(frames)) if a <= f < b]
            r = capture([ffmpeg(), "-v", "error", "-i", str(out), "-vf",
                         "select='" + added([f"eq(n,{f - a})" for f in want]) + "',format=yuv420p",
                         "-fps_mode", "passthrough", "-f", "rawvideo", "-"], cancel=cancel)
            if r.returncode:
                raise RuntimeError(f"ffmpeg could not read a preview: {r.stderr.decode('utf-8', 'replace').strip()[-300:]}")
            one = w * h * 3 // 2
            for j, f in enumerate(want[:len(r.stdout) // one]):
                got[f] = planes(r.stdout[j * one:(j + 1) * one], w, h)
    return got


def shown_in(n: dict, rec: dict) -> list[tuple]:
    """(start, end, text) of every line framx drew: captions, text overlays, title cards, subtitles, the caption file."""
    own = n.get("caption_file") or {}
    lines = [tuple(x) for x in rec.get("cues") or []] + [tuple(x) for x in n.get("subtitles") or []] \
        + [tuple(x) for x in (own.get("captions") or []) + (own.get("other") or [])] \
        + [(o["start"], o["end"], o["text"]) for o in n["overlays"] if o["kind"] == "text"]
    return lines + [(s, e, " ".join(c["title"])) for c, (s, e) in zip(n["video"], timeline.times(n)) if c["kind"] == "title"]


def colour_name(y: float, u: float, v: float) -> str:
    if abs(u - 128) <= 6 and abs(v - 128) <= 6:
        if y <= 24:
            return "black"
        if y >= 228:
            return "white"
        return "grey"
    r, g, b = (int(round(255 * c)) for c in rgb_of(np.array(y), np.array(u), np.array(v)))
    return f"#{r:02X}{g:02X}{b:02X}"


def rgb_of(y, u, v) -> np.ndarray:
    """sRGB from 0 to 1 of 8-bit video-level BT.709 values (arrays of one shape)."""
    y, u, v = (np.asarray(y, float) - 16) / 219, (np.asarray(u, float) - 128) / 224, (np.asarray(v, float) - 128) / 224
    return np.clip(np.stack([y + 1.5748 * v, y - 0.1873 * u - 0.4681 * v, y + 1.8556 * u], -1), 0, 1)


def luminance(rgb) -> np.ndarray:
    """WCAG relative luminance of sRGB values from 0 to 1."""
    rgb = np.asarray(rgb, float)
    return np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4) @ np.array([0.2126, 0.7152, 0.0722])


# Gate: a transparent part of an overlay drawn opaque by a change made after the render.

def alpha_samples(n: dict) -> dict:
    """{overlay: three output frames} for each picture overlay with transparency: after it starts, its middle and
    before it ends."""
    out = {}
    for k, o in enumerate(n["overlays"]):
        a, b = timeline.overlay_frames(o, timeline.rate(n))
        b = min(b, n["frames"])
        if o["kind"] == "media" and o.get("alpha") and b > a:
            edge = max(1, (b - a) // 10)
            out[k] = sorted({min(a + edge, b - 1), (a + b) // 2, max(a, b - 1 - edge)})
    return out


def mask_timeline(n: dict, req: dict, k: int) -> dict:
    """Overlay k alone over black and made opaque, in the place and size the render gives it after its own filters:
    mid grey where its picture is transparent, white where it is not."""
    o = dict(req["overlays"][k])
    # 8-bit grey before the levels: ProRes 4444 decodes with 12-bit alpha, where 255 and 128 would draw near black
    o.update(filters=",".join(x for x in (o.get("filters"), "alphaextract,format=gray", "lutyuv=y='if(gt(val,0),255,128)'") if x),
             opacity=1, fade=0, blend="normal", mute=True)
    w, h = n["size"]
    return {"size": f"{w}x{h}", "fps": n["fps"], "captions": False, "overlays": [o],
            "video": [{"color": "#000000", "duration": float(Fraction(n["frames"]) / timeline.rate(n))}]}


def blocks(planes_: tuple, f: int = 4) -> np.ndarray:
    """A frame's (y, u, v) as the means of f x f blocks: (rows, columns, 3)."""
    y, u, v = planes_
    hh, ww, g = y.shape[0] // f, y.shape[1] // f, f // 2
    return np.stack([y[:hh * f, :ww * f].reshape(hh, f, ww, f).mean(axis=(1, 3)),
                     u[:hh * g, :ww * g].reshape(hh, g, ww, g).mean(axis=(1, 3)),
                     v[:hh * g, :ww * g].reshape(hh, g, ww, g).mean(axis=(1, 3))], -1)


def opaque_difference(shown: tuple, under: tuple, mask: np.ndarray, band=None, f: int = 4):
    """How the file's frame (shown) differs from the render drawn again (under) where the overlay's picture is
    transparent (mid grey in the mask frame) and in the rest of the picture (black there), after the rest is matched
    to the render: (share of the transparent part's blocks beyond OPAQUE_LEVELS, its mean difference, the rest's
    mean difference, the median colour the file shows there), or None when either part is too small to tell."""
    hh, ww = mask.shape[0] // f, mask.shape[1] // f
    whole = lambda m: m[:hh * f, :ww * f].reshape(hh, f, ww, f).all(axis=(1, 3)).astype(np.uint8)
    inner = lambda m: cv2.erode(m, np.ones((3, 3), np.uint8)).astype(bool)
    clear, rest = inner(whole((mask > 60) & (mask < 190))), inner(whole(mask < 40))
    if band:  # the caption band: captions are drawn from the sources' transcripts, which may have changed since
        clear[int(band[0] * hh):int(np.ceil(band[1] * hh))] = False
        rest[int(band[0] * hh):int(np.ceil(band[1] * hh))] = False
    if clear.sum() < 16 or rest.sum() < 64:
        return None
    a, b = blocks(shown, f), blocks(under, f)
    fit = lambda m: np.c_[b[m], np.ones(int(m.sum()))]
    mapping = np.linalg.lstsq(fit(rest), a[rest], rcond=None)[0]
    err = np.abs(a[rest] - fit(rest) @ mapping).max(axis=1)
    ok = err <= max(3 * float(np.median(err)), 2.0)  # a change of its own somewhere in the picture does not skew the match
    if ok.sum() >= 64:
        mapping = np.linalg.lstsq(fit(rest)[ok], a[rest][ok], rcond=None)[0]
    off = lambda m: np.abs(a[m] - fit(m) @ mapping).max(axis=1)
    there, elsewhere = off(clear), off(rest)
    return float((there > OPAQUE_LEVELS).mean()), float(there.mean()), float(elsewhere.mean()), np.median(a[clear], axis=0)


def changed_input(path: Path, rendered_at: float, source_files) -> bool:
    """A relinked copy can have a newer timestamp. Its complete verified file identity must still match."""
    from .render import _stamp
    if expected := (source_files or {}).get(str(path)):
        return _stamp(str(path)) != expected["stamp"]
    return not path.is_file() or path.stat().st_mtime > rendered_at


def changed_since(n: dict, rendered_at: float, source_files=None) -> str | None:
    """A file the timeline draws that is gone or changed since the render, by name: drawn again, it would differ. A
    numbered sequence goes by its pattern's name, and is gone or changed when any of its frames is."""
    from . import grade
    for clip in n["video"]:
        if stored := clip.get("lut"):
            path = clip["look"]["lut"]
            try:
                if grade.inspect(path) != stored:
                    return Path(path).name
            except ValueError:
                return Path(path).name
    drawn = {}  # each file, or sequence of frames, once: its name and its files
    for f in [c.get("sequence") or c.get("source") or c.get("image") for c in n["video"]] \
            + [c.get("background") for c in n["video"]] + [o.get("sequence") or o.get("path") for o in n["overlays"]] \
            + [(n.get("caption_file") or {}).get("path")]:
        if isinstance(f, dict):
            drawn.setdefault((f["pattern"], f["start_number"], f["count"]),
                             (Path(f["pattern"]).name, map(partial(sequence.frame_path, f), range(f["count"]))))
        elif f and isinstance(f, str) and not f.startswith("#") and f != "blur":
            drawn.setdefault(f, (Path(f).name, [Path(f)]))
    for name, files in drawn.values():
        for path in files:
            try:
                if changed_input(path, rendered_at, source_files):
                    return name
            except OSError:
                return name
    return None


def transparency(n: dict, rec: dict, samples: dict, shown: dict, cancel=None) -> tuple[list[dict], list[str]]:
    """(problems, measurements): each picture overlay with transparency compared, in its sample frames, with the
    render drawn again; a change made after the render that fills its transparent parts is a problem."""
    req, size, fps = rec["request"], n["size"], timeline.rate(n)
    if n["filters"]:  # they may move the picture, and the overlay's place with it
        return [], ["transparency: not compared with the render, since the timeline's filters apply to the whole picture"]
    if gone := changed_since(n, rec.get("rendered_at") or 0.0, rec.get("source_files")):
        return [], [f"transparency: not compared with the render, since {gone} changed after it"]
    band = rec.get("caption_box") if rec.get("caption_box") != [0.0, 1.0] else None
    try:
        under = drawn_again(rec, req, [f for fs in samples.values() for f in fs], size, cancel)
    except UNDRAWN as e:
        return [], [f"transparency: not compared with the render, which could not be drawn again: {str(e)[:200]}"]
    problems, lines = [], []
    for k, frames in samples.items():
        o = n["overlays"][k]
        name = Path(o["path"]).name
        try:
            mask = drawn_again(rec, mask_timeline(n, req, k), frames, size, cancel)
        except UNDRAWN as e:
            lines.append(f"transparency: overlay {k + 1} ({name}) not compared: {str(e)[:200]}")
            continue
        got = [(f, d) for f in frames if f in shown and f in under and f in mask
               and (d := opaque_difference(shown[f], under[f], mask[f][0], band)) is not None]
        if not got:
            continue
        bad = [(f, d) for f, d in got if d[0] >= OPAQUE_SHARE and d[1] >= OPAQUE_RATIO * max(d[2], 1.0)]
        there, elsewhere = max(d[1] for _, d in got), max(d[2] for _, d in got)
        lines.append(f"transparency: overlay {k + 1} ({name}) compared with the render in {len(got)} frames: where it is "
                     f"transparent the file differs by up to {there:.1f} levels, elsewhere by up to {elsewhere:.1f}")
        if bad:
            at = ", ".join(f"{float(f / fps):.2f}" for f, _ in bad)
            problems.append(finding("Transparent region drawn opaque",
                                    f"overlay {k + 1} ({name}) is drawn opaque where its picture is transparent: at {at} s "
                                    f"the file shows {colour_name(*bad[0][1][3])} there, where the render shows the picture "
                                    "under the overlay. The change made to the file after the render lost the overlay's "
                                    "transparency: make that change in the timeline and render again, or redo it keeping "
                                    "the overlay's alpha", o["start"], o["end"], kind="transparency_lost"))
    return problems, lines


# Measurements: reported with where they are, never a reason to hold the video back.

def blank_spans(s: dict, n: dict | None) -> list[str]:
    """Stretches of BLANK s or more where the picture is one colour, with no colour clip, title card or fade there."""
    times = s["times"]
    explained = np.zeros(len(times), bool)
    if n:
        fps = float(timeline.rate(n))
        spans = [(a, b) for c, (a, b) in zip(n["video"], timeline.times(n)) if c["kind"] in ("color", "title")]
        spans += [(0.0, n["fade_in"]), (n["duration"] - n["fade_out"], n["duration"])]
        spans += [(c["start"] / fps, (c["start"] + c["transition"]["frames"]) / fps) for c in n["video"]
                  if c["transition"] and c["transition"]["type"] in ("fadeblack", "fadewhite")]
        for a, b in spans:
            explained |= (times >= a - 1e-6) & (times < b - 1e-6)
    blank = (s["flat"] >= FLAT_SHARE) & ~explained
    step = float(np.median(np.diff(times))) if len(times) > 1 else 1 / 30
    out, k = [], 0
    while k < len(times):
        if not blank[k]:
            k += 1
            continue
        j = k + 1
        while j < len(times) and blank[j] and np.abs(s["colour"][j] - s["colour"][k]).max() <= FLAT_LEVELS:
            j += 1
        a, b = float(times[k]), float(times[j - 1]) + step
        if b - a >= BLANK:
            out.append(f"{colour_name(*s['colour'][k])} for {b - a:.1f} s at {a:.2f}-{b:.2f} s")
        k = j
    return out


def cut_windows(n: dict | None, r: dict, duration: float) -> list[tuple[float, float, float, float, float]]:
    """(cut, before from, before to, after from, after to) in seconds, for each cut between two pictures: the
    timeline's joins between clips of footage or stills, past any transition, or the cuts seen in a file framx did not
    render."""
    if not n:
        cuts = [0.0, *(r.get("cuts") or []), duration]
        return [(t, max(cuts[i - 1], t - JUMP_SPAN), t - 0.05, t + 0.05, min(cuts[i + 1], t + JUMP_SPAN))
                for i, t in enumerate(cuts) if 0 < i < len(cuts) - 1]
    fps, span, out = float(timeline.rate(n)), round(JUMP_SPAN * float(timeline.rate(n))), []
    pictures = ("clip", "freeze", "image", "sequence")
    for k in range(1, len(n["video"])):
        a, b = n["video"][k - 1], n["video"][k]
        if k in timeline.seamless(n) or a["kind"] not in pictures or b["kind"] not in pictures:
            continue
        joined = b["transition"]["frames"] if b["transition"] else 0
        settled = a["start"] + (a["transition"]["frames"] if a["transition"] else 0)
        before, after = max(settled, b["start"] - span), min(b["start"] + b["frames"], b["start"] + joined + span)
        if b["start"] > before and after > b["start"] + joined:
            out.append(((b["start"] + joined / 2) / fps, before / fps, b["start"] / fps, (b["start"] + joined) / fps, after / fps))
    return out


def exposure_jumps(s: dict, n: dict | None, r: dict) -> list[str]:
    """Cuts across which the exposure or the tint of the picture jumps (motion.exposure, frames averaged each side)."""
    t, out = s["times"], []
    for cut, a0, a1, b0, b1 in cut_windows(n, r, float(t[-1]) if len(t) else 0.0):
        before, after = (t >= a0) & (t < a1), (t >= b0) & (t < b1)
        if not before.any() or not after.any():
            continue
        luma = [float(s["luma"][m].mean()) for m in (before, after)]
        cb, cr = (float(s[x][after].mean() - s[x][before].mean()) for x in ("cb", "cr"))
        said = []
        if abs(luma[1] - luma[0]) >= JUMP_LUMA:
            said.append(f"{'brighter' if luma[1] > luma[0] else 'darker'}, mean luma {luma[0]:.2f} to {luma[1]:.2f}")
        if math.hypot(cb, cr) >= JUMP_TINT:
            said.append(("bluer" if cb > 0 else "yellower") if abs(cb) >= abs(cr) else ("redder" if cr > 0 else "greener"))
            said[-1] += f" by {math.hypot(cb, cr):.2f}"
        if said:
            out.append(f"{cut:.2f} s ({a0:.2f}-{b1:.2f} s): {' and '.join(said)}")
    return out


def flicker_spans(s: dict) -> list[str]:
    """Stretches where the mean luma moves FLICKER levels or more up and down in turn, frame after frame."""
    t, d = s["times"], np.diff(s["luma"] * 219)
    big, out, start = np.abs(d) >= FLICKER, [], None
    step = float(np.median(np.diff(t))) if len(t) > 1 else 1 / 30
    for i in range(len(d) + 1):
        if i < len(d) and big[i] and start is not None and np.sign(d[i]) == -np.sign(d[i - 1]):
            continue
        if start is not None and i - start >= FLICKER_RUN:
            out.append(f"{float(t[start]):.2f}-{float(t[i]) + step:.2f} s ({i - start} changes of "
                       f"{float(np.abs(d[start:i]).mean()):.0f} levels on average)")
        start = i if i < len(d) and big[i] else None
    return out


def text_samples(n: dict) -> dict:
    """{overlay: its middle frame} for each text overlay drawn without a box of its own."""
    out = {}
    for k, o in enumerate(n["overlays"]):
        a, b = timeline.overlay_frames(o, timeline.rate(n))
        b = min(b, n["frames"])
        if o["kind"] == "text" and o["text"] and not o["background"] and o["opacity"] > 0 and b > a:
            out[k] = (a + b) // 2
    return out


def text_contrast(o: dict, n: dict, band, shown: tuple, under: tuple) -> float | None:
    """The WCAG contrast of text overlay `o` against the picture under it, from the same frame drawn without the
    text: over the worst tenth of the picture around the letters, each point counting the better of the text's colour
    and the black outline framx draws around unboxed text (WCAG counts a narrow border as part of the letter). The
    letters are where the frame differs from that one. None when they cannot be told apart from the picture."""
    from .captioning import text_y, title_rows
    w, h = n["size"]
    size = min(w, h) * o["size"]
    reach = size * (0.8 * len(title_rows(o, n)) + 0.5)
    middle = text_y(o, n, band) * h
    top, bottom = max(0, int(middle - reach)), min(h, int(middle + reach) + 1)
    letters = np.abs(shown[0][top:bottom].astype(np.int16) - under[0][top:bottom]) > 40
    if letters.sum() < 20 or letters.mean() > 0.5:
        return None
    rows, cols = np.nonzero(letters)
    pad = int(size * 0.25)
    r0, r1 = max(0, rows.min() - pad), min(bottom - top, rows.max() + pad + 1)
    c0, c1 = max(0, cols.min() - pad), min(w, cols.max() + pad + 1)
    around = ~cv2.dilate(letters[r0:r1, c0:c1].astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    rows_, cols_ = slice(top + r0, top + r1), slice(c0, c1)
    up = lambda p: p.repeat(2, axis=0).repeat(2, axis=1)[rows_, cols_]
    picture = luminance(rgb_of(under[0][rows_, cols_], up(under[1]), up(under[2]))[around])
    if picture.size < 20:
        return None
    a = o["opacity"]  # partly transparent text, and its outline, show the picture through them
    text = a * float(luminance([int(o["color"][i:i + 2], 16) / 255 for i in (1, 3, 5)])) + (1 - a) * picture
    ratio = lambda x: (np.maximum(x, picture) + 0.05) / (np.minimum(x, picture) + 0.05)
    return float(np.percentile(np.maximum(ratio(text), ratio((1 - a) * picture)), 10))


def contrasts(n: dict, rec: dict, samples: dict, shown: dict, cancel=None) -> str | None:
    """Each text overlay's contrast against the picture under it, those below LOW_CONTRAST marked."""
    req = rec["request"]
    quiet = {**req, "overlays": [{**o, "opacity": 0} if o.get("text") else o for o in req.get("overlays") or []]}
    try:
        under = drawn_again(rec, quiet, samples.values(), n["size"], cancel)
    except UNDRAWN as e:
        return f"text contrast: not measured, the frames could not be drawn again without the text: {str(e)[:200]}"
    band = rec.get("caption_box") if rec.get("caption_box") != [0.0, 1.0] else None
    said = []
    for k, f in samples.items():
        o = n["overlays"][k]
        c = text_contrast(o, n, band, shown[f], under[f]) if f in shown and f in under else None
        if c is not None:
            name = o["text"] if len(o["text"]) <= 30 else o["text"][:28] + "..."
            said.append(f"'{name}' {c:.1f}:1 at {o['start']:.2f}-{o['end']:.2f} s"
                        + (", too low: give it a background, or a colour further from the picture's" if c < LOW_CONTRAST else ""))
    return ("text contrast (WCAG, the letters with their black outline against the worst tenth of the picture around "
            "them); below 3:1 even large text is hard to read: " + "; ".join(said)) if said else None


def ai_text(video: Path, rec: dict, lang: str, cancel=None) -> str | None:
    """Lines OCR reads inside the clips and overlays whose .made.json says AI-generated, other than framx's own text:
    generated pictures often letter signs and labels with misspelt or made-up words."""
    from .generate import ai, made
    n = rec["timeline"]
    spans = [(s, e, Path(c.get("source") or c.get("image")).name) for c, (s, e) in zip(n["video"], timeline.times(n))
             if (c.get("source") or c.get("image")) and ai(made(c.get("source") or c.get("image")))]
    spans += [(o["start"], o["end"], Path(o["path"]).name) for o in n["overlays"] if o["kind"] == "media" and ai(made(o["path"]))]
    if not spans:
        return None
    drawn = shown_in(n, rec)
    seen = {}
    for s, e, name in spans:
        for i, lines in enumerate(ocr_lines(video, lang, 0.0, cancel, start=s, length=e - s, rate=AI_TEXT_RATE)):
            t = s + i / AI_TEXT_RATE
            ours = {x for a, b, text in drawn if a - 0.2 <= t <= b + 0.2 for x in tokens(text)}
            for line in lines:
                got = tokens(line["text"])
                if line["conf"] >= 0.5 and got and len(set(got) & ours) < 0.6 * len(set(got)):
                    seen.setdefault((" ".join(got), name), []).append((t, line["text"]))
    said = [f"'{reads[0][1]}' at {reads[0][0]:.2f}-{reads[-1][0] + 1 / AI_TEXT_RATE:.2f} s in {name}"
            for (_, name), reads in seen.items() if len(reads) >= SEEN_TWICE]
    return ("text in AI-generated pictures, for review (generated lettering is often misspelt or made up): "
            + "; ".join(said[:8])) if said else None


def first_picture(o: dict, cancel=None) -> np.ndarray | None:
    """The first picture an overlay shows, as rgb at most 320 pixels across."""
    seq = o.get("sequence")
    path = str(sequence.frame_path(seq, sequence.boundary(seq, o["in"]))) if seq else o["path"]
    p = probe(path, cancel=cancel)
    if not p["width"]:
        return None
    w = min(320, p["width"]) // 2 * 2
    h = max(2, round(p["height"] * w / p["width"] / 2) * 2)
    args, frame = (video_input(path, p), "null") if o["still"] or seq else held_frame(path, o["in"], p)
    r = capture([ffmpeg(), "-v", "error", *args, "-frames:v", "1",
                 "-vf", f"{frame},scale={w}:{h}:flags=area,format=rgb24", "-f", "rawvideo", "-"], cancel=cancel)
    return np.frombuffer(r.stdout, np.uint8).reshape(h, w, 3) if not r.returncode and len(r.stdout) == w * h * 3 else None


def flat_border(pic: np.ndarray) -> str | None:
    """The colour of a picture's border when the border is one flat colour around a picture that is not: a graphic
    on a plain ground, as one saved without its transparency looks."""
    h, w, _ = pic.shape
    e = max(2, round(0.03 * min(h, w)))
    ring = np.concatenate([pic[:e].reshape(-1, 3), pic[-e:].reshape(-1, 3), pic[e:-e, :e].reshape(-1, 3),
                           pic[e:-e, -e:].reshape(-1, 3)]).astype(np.int16)
    ground = np.median(ring, axis=0)
    if (np.abs(ring - ground).max(axis=1) <= 12).mean() < 0.97:
        return None
    inner = pic[e:-e, e:-e].reshape(-1, 3).astype(np.int16)
    if (np.abs(inner - ground).max(axis=1) > 24).mean() < 0.05:
        return None  # a plain picture, not a graphic on a ground
    r, g, b = (int(x) for x in ground)
    if max(r, g, b) - min(r, g, b) <= 12:
        return "black" if max(r, g, b) <= 24 else "white" if min(r, g, b) >= 232 else "grey"
    return f"#{r:02X}{g:02X}{b:02X}"


def flat_grounds(n: dict, cancel=None) -> str | None:
    """Opaque picture overlays, drawn plainly with no key filter, whose picture sits on a flat ground: their
    transparency may have been lost when they were saved."""
    said = []
    for k, o in enumerate(n["overlays"]):
        if (o["kind"] != "media" or o.get("alpha") or o["blend"] != "normal" or o["fit"] in ("pad", "blur")
                or KEYS.search(o["filters"] or "")):
            continue
        pic = first_picture(o, cancel)
        ground = flat_border(pic) if pic is not None else None
        if ground:
            said.append(f"overlay {k + 1} ({Path(o['path']).name}) at {o['start']:.2f}-{o['end']:.2f} s sits on a flat "
                        f"{ground} ground")
    return ("opaque overlay with a flat border, no blend and no key: " + "; ".join(said) + ". If that ground was meant to "
            "be transparent, the picture lost its alpha: use a PNG with transparency, ProRes 4444 or WebM with alpha, set "
            "blend, or key the colour out with filters") if said else None


def picture_problems(video: Path, rec: dict | None, r: dict, cancel=None) -> tuple[list[dict], list[str]]:
    """(problems, measurements) of the picture, from one decode of every frame. Problems only on the evidence of the
    render's record: frames it made that the file lacks, and an overlay's transparent parts that a change made after
    the render drew opaque. Measured, with where: stretches of a single colour, exposure and tint jumps at cuts,
    flicker, the contrast of text overlays, text inside AI-generated pictures, and opaque overlays on a flat ground."""
    p = probe(video, cancel=cancel)
    if not p["width"] or not p["height"]:
        return [], []
    n = (rec or {}).get("timeline")
    size = scan_size(p)
    keep = ~still_mask(rec, r, size[1], size[0])
    if keep.mean() < 0.2:
        keep[:] = True
    alpha = alpha_samples(n) if n and rec.get("outside") and rec.get("request") else {}
    texts = text_samples(n) if n and rec.get("request") else {}
    s = scan(video, size, keep, [f for fs in alpha.values() for f in fs] + list(texts.values()), cancel)
    problems, lines = [], []
    aligned = True
    if n:
        gap, extra = missing_frames(n, s["times"])
        problems += [gap] if gap else []
        lines += [extra] if extra else []
        aligned = not gap and not extra  # the frames picked by number are the render's own
    if alpha and aligned:
        check_cancel(cancel)
        found, said = transparency(n, rec, alpha, s["picks"], cancel)
        problems += found
        lines += said
    if blank := blank_spans(s, n):
        lines.append("single colour, with no colour clip, title card or fade there: " + "; ".join(blank[:8]))
    if jumps := exposure_jumps(s, n, r):
        lines.append("exposure jumps at cuts: " + "; ".join(jumps[:8]))
    if flicker := flicker_spans(s):
        lines.append("flicker: the brightness goes up and down frame after frame at " + "; ".join(flicker[:8]))
    if texts and aligned:
        check_cancel(cancel)
        lines += [c] if (c := contrasts(n, rec, texts, s["picks"], cancel)) else []
    if n:
        check_cancel(cancel)
        lines += [t] if (t := ai_text(video, rec, r.get("lang", "en"), cancel)) else []
        lines += [g] if (g := flat_grounds(n, cancel)) else []
    return problems, lines
