"""Material provenance records (<file>.made.json) and linked shot records.

This module intentionally avoids heavy imports such as httpx so timeline normalization and
checks can read .made.json files with minimal overhead.
"""
import json
import math
import os
import re
import shlex
from fractions import Fraction
from pathlib import Path

from . import sequence

SHOT_KEYS = frozenset((
    "id", "take", "stage", "frames", "fps", "size", "alpha",
    "project", "inputs", "timing", "protect", "params", "base", "rebuild",
))
SHOT_STAGES = ("preview", "final")
BASE_KEYS = frozenset(("take", "pattern", "rendered"))
_FPS_RE = re.compile(r"^\d+(?:/\d+)?$")


# --- how a file was made ---

def made_path(file) -> Path:
    p = Path(file)
    return p.with_name(p.name + ".made.json")


def made(file) -> dict | None:
    """The record of how a file was made, written by generate or by the agent, or None."""
    path = made_path(file)
    try:
        rec = json.loads(path.read_text())
        return rec if isinstance(rec, dict) else None
    except (OSError, ValueError):
        return None


def ai(rec: dict | None) -> bool:
    """Whether a record says its file is AI-generated: true, or "true" or "yes" as an agent may write it ("False" is not)."""
    v = (rec or {}).get("ai_generated")
    return v is True or (isinstance(v, str) and v.strip().lower() in ("true", "yes"))


def made_note(file) -> str | None:
    """A few words on where a file came from, from its record."""
    rec = made(file)
    if not rec:
        return None
    if ai(rec):
        return f"AI-generated with {rec.get('model') or rec.get('tool') or 'a generator'}"
    how = rec.get("how")
    if how == "download":
        return f"downloaded from {rec.get('source') or 'the web'}" + (f", {rec['license']}" if rec.get("license") else "")
    if how == "code":
        return f"made with {rec.get('tool') or 'code'}"
    return f"made by {how}" if how else "with a record of how it was made"


def provenance(n: dict) -> str | None:
    """A measurement for check_video: the timeline's AI-generated files, and the files from a material folder with no
    record of how they were made."""
    files = [c.get("source") or c.get("image") for c in n["video"]] + [o.get("path") for o in n["overlays"]] \
        + [a["source"] for a in n["audio"]] + [c.get("background") for c in n["video"]]
    seen, found, bare = set(), [], []
    for f in files:
        if not f or not isinstance(f, str) or f.startswith("#") or f == "blur" or f in seen:
            continue
        seen.add(f)
        rec = made(f)
        if ai(rec):
            found.append(f"{Path(f).name} ({rec.get('model') or 'a generator'})")
        elif not rec and "material" in Path(f).parent.parts:
            bare.append(Path(f).name)
    if not found and not bare:
        return None
    return "material: " + "; ".join(x for x in (
        f"AI-generated: {', '.join(found)}" if found else "",
        f"no record of how they were made or where they came from (write <file>.made.json beside each): {', '.join(bare)}"
        if bare else "") if x)


# --- linked shots ---

def _resolve_rel(raw: str, base_dir: Path) -> str:
    p = Path(raw).expanduser()
    return str((p if p.is_absolute() else base_dir / p).resolve())


def _nonempty_str(v, what: str) -> str:
    if not isinstance(v, str) or not v.strip():
        raise ValueError(f"{what}: give a non-empty string, not {v!r}")
    return v.strip()


def _parse_rational_fps(v, what: str) -> Fraction:
    if not isinstance(v, str) or not _FPS_RE.fullmatch(v.strip()):
        raise ValueError(f'{what}: give a rational string such as "24" or "30000/1001", not {v!r}')
    try:
        fps = Fraction(v.strip())
    except (ValueError, ZeroDivisionError):
        raise ValueError(f'{what}: give a rational string such as "24" or "30000/1001", not {v!r}') from None
    if not 1 <= fps <= 120:
        raise ValueError(f"{what}: {v!r} must be between 1 and 120 fps")
    return fps


def _media_fps(val) -> Fraction | None:
    """Snap a float fps probed from a video file the same way timeline.normalize does."""
    if val is None:
        return None
    for base in (24, 30, 60, 120):
        if abs(val - base * 1000 / 1001) < 0.01:
            return Fraction(base * 1000, 1001)
    return Fraction(val).limit_denominator(1001)


def _aspect_matches(media_size: tuple[int, int], final_size: tuple[int, int]) -> bool:
    """Whether preview dimensions match the final aspect ratio within 1% or 2 px even-rounding tolerance."""
    mw, mh = media_size
    sw, sh = final_size
    target_ratio = sw / sh
    rel_diff = abs((mw / mh) - target_ratio) / target_ratio
    if rel_diff <= 0.01:
        return True
    exp_w = mh * target_ratio
    exp_h = mw / target_ratio
    return abs(mw - exp_w) <= 2.0 and abs(mh - exp_h) <= 2.0


def _validate_ranges(raw, bounds: tuple[int, int], what: str) -> list[list[int]]:
    first, end = bounds
    if not isinstance(raw, list):
        raise ValueError(f"{what}: give a list of [start, end) integer frame ranges inside [{first}, {end})")
    out: list[list[int]] = []
    for entry in raw:
        if (not isinstance(entry, (list, tuple)) or len(entry) != 2
                or type(entry[0]) is not int or type(entry[1]) is not int
                or entry[0] >= entry[1]):
            raise ValueError(f"{what}: entry {entry!r}: give [start, end) integer frame ranges with start < end")
        a, b = entry
        if a < first or b > end:
            raise ValueError(f"{what}: [{a}, {b}) is outside frames [{first}, {end})")
        out.append([a, b])
    return out


def validate_shot(shot, record_path: Path | str, *, what: str, seq: dict | None = None,
                  media: dict | None = None) -> dict:
    """Validate a `shot` block from `<pattern>.made.json` or `<file>.made.json` against the inspected
    sequence or probed movie, and return a normalized plain-JSON `link` dict with absolute paths."""
    record_path = Path(record_path)
    if not isinstance(shot, dict):
        raise ValueError(f'{what}: shot in {record_path.name} must be an object with id, take, stage, frames, fps, size and alpha')
    bad = sorted(set(shot) - SHOT_KEYS)
    if bad:
        raise ValueError(f"{what}: shot takes {', '.join(sorted(SHOT_KEYS))}, not {', '.join(map(str, bad))}")

    shot_id = _nonempty_str(shot.get("id"), f"{what}: shot id")
    take = _nonempty_str(shot.get("take"), f"{what}: shot take")
    stage = shot.get("stage")
    if stage not in SHOT_STAGES:
        raise ValueError(f'{what}: shot stage {stage!r}: give "preview" or "final"')

    raw_frames = shot.get("frames")
    if (not isinstance(raw_frames, (list, tuple)) or len(raw_frames) != 2
            or type(raw_frames[0]) is not int or type(raw_frames[1]) is not int
            or raw_frames[0] < 0 or raw_frames[1] <= raw_frames[0]):
        raise ValueError(f"{what}: shot frames {raw_frames!r}: give [first, end) as nonnegative integers with first < end")
    first, end = raw_frames

    shot_fps = _parse_rational_fps(shot.get("fps"), f"{what}: shot fps")
    fps_str = f"{shot_fps.numerator}/{shot_fps.denominator}" if shot_fps.denominator != 1 else str(shot_fps.numerator)

    raw_size = shot.get("size")
    if (not isinstance(raw_size, (list, tuple)) or len(raw_size) != 2
            or type(raw_size[0]) is not int or type(raw_size[1]) is not int
            or raw_size[0] < 16 or raw_size[1] < 16):
        raise ValueError(f"{what}: shot size {raw_size!r}: give [width, height] integers of at least 16")
    sw, sh = raw_size

    shot_alpha = shot.get("alpha")
    if type(shot_alpha) is not bool:
        raise ValueError(f"{what}: shot alpha {shot_alpha!r}: give true or false")

    if seq is not None:
        mw, mh = seq["width"], seq["height"]
        seq_first = seq["start_number"]
        seq_missing = int(seq.get("missing") or 0)
        seq_end = seq["end_number"] if seq.get("end_number") is not None else seq_first + seq["count"]
        if [first, end] != [seq_first, seq_end]:
            if seq_missing:
                raise ValueError(
                    f"{what}: shot frames [{first}, {end}) do not match sequence frames [{seq_first}, {seq_end}) "
                    f"(start_number {seq_first}, {seq['count']} frames spanning {seq_first}-{seq_end - 1}, missing {seq_missing})"
                )
            raise ValueError(
                f"{what}: shot frames [{first}, {end}) do not match sequence frames [{seq_first}, {seq_end}) "
                f"(start_number {seq['start_number']}, count {seq['count']})"
            )
        seq_fps = Fraction(seq["fps"])
        if shot_fps != seq_fps:
            raise ValueError(f"{what}: shot fps {fps_str} does not match sequence fps {seq['fps']}")
        actual_alpha = bool(seq["alpha"])
        if shot_alpha != actual_alpha:
            raise ValueError(
                f"{what}: shot alpha is {str(shot_alpha).lower()}, but the sequence frames "
                f"{'have' if actual_alpha else 'do not have'} an alpha channel"
            )
        subject, be, have = "sequence frames", "are", "have"
    elif media is not None:
        mw, mh = media["width"], media["height"]
        actual_fps = _media_fps(media.get("fps"))
        if actual_fps is not None and shot_fps != actual_fps:
            raise ValueError(f"{what}: shot fps {fps_str} does not match video fps {actual_fps}")
        actual_alpha = bool(media.get("alpha"))
        if shot_alpha != actual_alpha:
            raise ValueError(
                f"{what}: shot alpha is {str(shot_alpha).lower()}, but {Path(media['path']).name} "
                f"{'has' if actual_alpha else 'does not have'} an alpha channel"
            )
        subject, be, have = Path(media["path"]).name, "is", "has"
    else:
        mw, mh = sw, sh
        subject, be, have = "media", "is", "has"

    if stage == "final" and (mw, mh) != (sw, sh):
        raise ValueError(
            f'{what}: shot size is {sw}x{sh} for stage "final", but {subject} {be} {mw}x{mh}'
        )
    if stage == "preview" and not _aspect_matches((mw, mh), (sw, sh)):
        raise ValueError(
            f'{what}: preview {subject} ({mw}x{mh}) {have} a different aspect ratio from shot size {sw}x{sh}; '
            "keep the final aspect ratio so framing stays identical when swapped"
        )

    base_dir = record_path.parent
    link: dict = {
        "id": shot_id,
        "take": take,
        "stage": stage,
        "frames": [first, end],
        "fps": fps_str,
        "size": [sw, sh],
        "media_size": [mw, mh],
        "alpha": shot_alpha,
        "record": str(record_path.resolve()),
    }

    if seq is None and media is not None:
        if media.get("duration") is not None:
            link["media_duration"] = float(media["duration"])
        try:
            st = os.stat(media["path"])
        except OSError:
            st = None
        if st is not None:
            link["media_stat"] = [st.st_size, st.st_mtime_ns]

    if shot.get("project") is not None:
        proj = _nonempty_str(shot["project"], f"{what}: shot project")
        link["project"] = _resolve_rel(proj, base_dir)

    inputs_out: dict[str, list[int]] = {}
    if shot.get("inputs") is not None:
        raw_inputs = shot["inputs"]
        if not isinstance(raw_inputs, dict):
            raise ValueError(f"{what}: shot inputs must be an object mapping file paths to [size_bytes, mtime_ns]")
        for raw_key, stamp in raw_inputs.items():
            key = _nonempty_str(raw_key, f"{what}: shot inputs path")
            if (not isinstance(stamp, (list, tuple)) or len(stamp) != 2
                    or type(stamp[0]) is not int or type(stamp[1]) is not int
                    or stamp[0] < 0 or stamp[1] < 0):
                raise ValueError(
                    f"{what}: shot inputs[{raw_key!r}] must be [size_bytes, mtime_ns] nonnegative integers, not {stamp!r}"
                )
            inputs_out[_resolve_rel(key, base_dir)] = [stamp[0], stamp[1]]
    link["inputs"] = inputs_out

    timing_out: dict[str, int | float] = {}
    if shot.get("timing") is not None:
        raw_timing = shot["timing"]
        if not isinstance(raw_timing, dict):
            raise ValueError(f"{what}: shot timing must be an object mapping mark names to frame numbers inside [{first}, {end})")
        for raw_name, val in raw_timing.items():
            name = _nonempty_str(raw_name, f"{what}: shot timing mark")
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
                raise ValueError(f"{what}: shot timing {name!r}: give a frame number inside [{first}, {end}), not {val!r}")
            if not (first <= val < end):
                raise ValueError(
                    f"{what}: shot timing {name!r} ({val:g}) is outside frames [{first}, {end}) "
                    f"(valid frame numbers are {first} to {end - 1})"
                )
            timing_out[name] = val if type(val) is int else float(val)
    link["timing"] = timing_out

    if shot.get("protect") is not None:
        link["protect"] = _validate_ranges(shot["protect"], (first, end), f"{what}: shot protect")
    else:
        link["protect"] = []

    if shot.get("params") is not None:
        if not isinstance(shot["params"], dict):
            raise ValueError(f"{what}: shot params must be a JSON object")
        link["params"] = dict(shot["params"])

    if shot.get("base") is not None:
        raw_base = shot["base"]
        if not isinstance(raw_base, dict):
            raise ValueError(f"{what}: shot base must be an object with take, optional pattern and optional rendered ranges")
        bad_base = sorted(set(raw_base) - BASE_KEYS)
        if bad_base:
            raise ValueError(f"{what}: shot base takes {', '.join(sorted(BASE_KEYS))}, not {', '.join(map(str, bad_base))}")
        base_out: dict = {"take": _nonempty_str(raw_base.get("take"), f"{what}: shot base take")}
        if raw_base.get("pattern") is not None:
            pat = _nonempty_str(raw_base["pattern"], f"{what}: shot base pattern")
            base_out["pattern"] = _resolve_rel(pat, base_dir)
        if raw_base.get("rendered") is not None:
            base_out["rendered"] = _validate_ranges(raw_base["rendered"], (first, end), f"{what}: shot base rendered")
        link["base"] = base_out

    if shot.get("rebuild") is not None:
        raw_rebuild = shot["rebuild"]
        if (not isinstance(raw_rebuild, list) or not raw_rebuild
                or not all(isinstance(arg, str) and arg != "" for arg in raw_rebuild)):
            raise ValueError(f"{what}: shot rebuild must be a non-empty list of command strings")
        link["rebuild"] = list(raw_rebuild)

    return link


def read_shot(file, *, what: str, seq: dict | None = None, media: dict | None = None) -> dict | None:
    """Read and validate the optional `shot` block from `<file>.made.json`, or return None when absent."""
    rec = made(file)
    if not rec or rec.get("shot") is None:
        return None
    return validate_shot(rec["shot"], made_path(file), what=what, seq=seq, media=media)


# --- status ---

def _overlay_frames(o: dict, fps: Fraction) -> tuple[int, int]:
    """Match timeline.overlay_frames without importing timeline at module load time."""
    def boundary(seconds):
        ticks = Fraction(str(seconds)) * fps
        nearest = round(ticks)
        return nearest if abs(ticks - nearest) <= 2 * math.ulp(ticks) else math.ceil(ticks)
    return boundary(o["start"]), boundary(o["end"])


def _discrete_tick(k: Fraction, out_frames: int, fps: Fraction, play_rate: Fraction, reverse: bool) -> int:
    """Exact inverse of render.last_frame: first output tick showing source frame k (forward or reversed)."""
    if reverse:
        o_last = min(out_frames - 1, max(0, math.floor((k + 1) * fps / play_rate - Fraction(1, 2))))
        return (out_frames - 1) - o_last
    return min(out_frames - 1, max(0, math.floor(k * fps / play_rate + Fraction(1, 2))))


def _item_timing(item: dict, layer: str, fps: Fraction, total_frames: int) -> tuple[list[int], list[int], dict[str, float | None]]:
    """Compute (output_frames [a, b), used_frames [first, end), marks {name: output_s | None}) for a linked item."""
    link = item["link"]
    f0, f1 = link["frames"]
    timing = link.get("timing") or {}

    if layer == "video":
        out_start = item["start"]
        out_frames = item["frames"]
        out_end = out_start + out_frames
        reverse = bool(item.get("reverse"))
        speed = item.get("speed", 1)
    else:
        raw_a, raw_b = _overlay_frames(item, fps)
        out_start = max(0, raw_a)
        out_end = min(total_frames, raw_b)
        out_frames = max(0, out_end - out_start)
        reverse = False
        speed = item.get("speed", 1)

    seq = item.get("sequence")
    if seq is not None:
        if layer == "video":
            first_idx, stop_idx = sequence.source_range(item)
        else:
            first_idx = sequence.boundary(seq, item.get("in", 0))
            if item.get("loop"):
                stop_idx = seq["count"]
            elif out_frames <= 0:
                stop_idx = first_idx
            else:
                dur = Fraction(out_frames, 1) / fps
                play_rate = sequence.playback_rate(seq, speed)
                stop_idx = min(seq["count"], first_idx + max(1, math.ceil(dur * play_rate - Fraction(1, 10**8))))
        used_first = seq["start_number"] + first_idx
        used_end = seq["start_number"] + stop_idx
        play_rate = sequence.playback_rate(seq, speed)

        marks: dict[str, float | None] = {}
        for name, mark in timing.items():
            if out_frames <= 0 or not (used_first <= mark < used_end):
                marks[name] = None
                continue
            k = Fraction(mark) - Fraction(used_first) if type(mark) is int else Fraction(str(mark)) - Fraction(used_first)
            if type(mark) is int:
                o = _discrete_tick(k, out_frames, fps, play_rate, reverse)
                marks[name] = round(float(Fraction(out_start + o, 1) / fps), 6)
            else:
                dt = k / play_rate
                t = (Fraction(out_end, 1) / fps - dt) if reverse else (Fraction(out_start, 1) / fps + dt)
                marks[name] = round(float(t), 6)
        return [out_start, out_end], [used_first, used_end], marks

    shot_fps = Fraction(link["fps"])
    if layer == "video" and item.get("kind") == "freeze":
        at_s = Fraction(str(item["at"]))
        used_first = f0 + round(at_s * shot_fps)
        used_end = used_first + 1
        marks = {name: (round(float(Fraction(out_start, 1) / fps), 6) if used_first <= mark < used_end and out_frames > 0 else None)
                 for name, mark in timing.items()}
        return [out_start, out_end], [used_first, used_end], marks

    in_s = Fraction(str(item.get("in", 0)))
    speed_f = Fraction(str(speed))
    if layer == "video":
        out_s = Fraction(str(item["out"]))
        used_first = f0 + round(in_s * shot_fps)
        used_end = f0 + max(round(in_s * shot_fps) + 1, round(out_s * shot_fps))
    else:
        used_first = f0 + round(in_s * shot_fps)
        if item.get("loop"):
            used_end = f1
        elif out_frames <= 0:
            used_end = used_first
        else:
            span = Fraction(out_frames, 1) / fps
            media_dur = link.get("media_duration")
            if media_dur is not None:
                avail = max(Fraction(0), (Fraction(str(media_dur)) - in_s) / speed_f)
                span = min(span, avail)
            if span <= 0:
                used_end = used_first
            else:
                used_end = f0 + max(round(in_s * shot_fps) + 1, round((in_s + span * speed_f) * shot_fps))

    marks = {}
    clip_start_s = Fraction(out_start, 1) / fps
    clip_end_s = Fraction(out_end, 1) / fps
    play_rate = shot_fps * speed_f
    for name, mark in timing.items():
        if out_frames <= 0 or not (used_first <= mark < used_end):
            marks[name] = None
            continue
        if type(mark) is int:
            k = Fraction(mark) - Fraction(used_first)
            o = _discrete_tick(k, out_frames, fps, play_rate, reverse)
            marks[name] = round(float(Fraction(out_start + o, 1) / fps), 6)
        else:
            mark_offset = Fraction(str(mark)) - Fraction(f0)
            mark_src_s = mark_offset / shot_fps
            dt = (mark_src_s - in_s) / speed_f
            t = (clip_end_s - dt) if reverse else (clip_start_s + dt)
            marks[name] = round(float(min(clip_end_s, max(clip_start_s, t))), 6)
    return [out_start, out_end], [used_first, used_end], marks


def _iter_linked(n: dict):
    for idx, c in enumerate(n.get("video") or ()):
        if isinstance(c, dict) and c.get("link"):
            yield f"video clip {idx + 1}", "video", idx, c
    for idx, o in enumerate(n.get("overlays") or ()):
        if isinstance(o, dict) and o.get("link"):
            yield f"overlay {idx + 1}", "overlay", idx, o


def _prev_timeline(prev) -> dict | None:
    if not isinstance(prev, dict):
        return None
    if isinstance(prev.get("timeline"), dict):
        return prev["timeline"]
    if "video" in prev and "fps" in prev:
        return prev
    return None


def fmt_clock(seconds: float) -> str:
    """Format output seconds as m:ss.t (or m:ss.tt when not on a tenth), e.g. 9.0 -> '0:09.0'."""
    tenths = round(seconds * 10)
    if abs(seconds - tenths / 10) < 0.005:
        mins, decs = divmod(max(0, tenths), 600)
        return f"{mins}:{decs / 10:04.1f}"
    hundredths = round(seconds * 100)
    mins, cs = divmod(max(0, hundredths), 6000)
    return f"{mins}:{cs / 100:05.2f}"


def _check_inputs(inputs: dict) -> tuple[list[str], list[str]]:
    changed: list[str] = []
    missing: list[str] = []
    for path_str, (rec_size, rec_mtime_ns) in inputs.items():
        try:
            st = os.stat(path_str)
        except OSError:
            changed.append(path_str)
            missing.append(path_str)
            continue
        if st.st_size != rec_size or st.st_mtime_ns != rec_mtime_ns:
            changed.append(path_str)
    return changed, missing


def snapshot_shots(n: dict) -> list[dict]:
    """Lightweight linked-shot summaries kept in render history snapshots for timing and identity checks."""
    fps = Fraction(n["fps"])
    total = int(n["frames"])
    out: list[dict] = []
    for track, layer, _, item in _iter_linked(n):
        link = item["link"]
        _, _, marks = _item_timing(item, layer, fps, total)
        source = item["sequence"]["pattern"] if item.get("sequence") else (item.get("source") or item.get("path"))
        rec_id = item["sequence"]["identity"] if item.get("sequence") else link.get("media_stat")
        out.append({
            "track": track, "layer": layer, "id": link["id"], "take": link["take"],
            "stage": link["stage"], "source": source, "marks": marks, "identity": rec_id,
        })
    return out


def _prev_entries(prev) -> list[dict]:
    prev_n = _prev_timeline(prev)
    if prev_n is not None:
        return snapshot_shots(prev_n)
    if isinstance(prev, dict) and isinstance(prev.get("shots"), list):
        return [x for x in prev["shots"] if isinstance(x, dict) and "id" in x and "track" in x]
    return []


def _disk_identity(item: dict) -> tuple[bool, str | list[int] | None, str | None]:
    """Return (ok, current_identity_or_stat, error_message) using cheap stat calls only."""
    seq = item.get("sequence")
    if seq is not None:
        try:
            return True, sequence.inspect(seq, headers=False)["identity"], None
        except ValueError as exc:
            return False, None, str(exc)
    src_path = item.get("source") or item.get("path")
    if not src_path:
        return True, None, None
    try:
        st = os.stat(src_path)
        return True, [st.st_size, st.st_mtime_ns], None
    except OSError as exc:
        return False, None, str(exc)


def _pair_layer(cur_tracks: list[str], prev_list: list[dict]) -> dict[str, dict]:
    """Pair current tracks with previous entries 1-to-1 without double-matching or shift crossovers."""
    if not cur_tracks or not prev_list:
        return {}
    if len(cur_tracks) == len(prev_list):
        return dict(zip(cur_tracks, prev_list))
    prev_idx = {p["track"]: pi for pi, p in enumerate(prev_list)}
    exact = [(ci, prev_idx[t]) for ci, t in enumerate(cur_tracks) if t in prev_idx]
    if not all(b[1] > a[1] for a, b in zip(exact, exact[1:])):
        return dict(zip(cur_tracks, prev_list))
    paired: dict[str, dict] = {}
    anchors = [(-1, -1), *exact, (len(cur_tracks), len(prev_list))]
    for (ca, pa), (cb, pb) in zip(anchors, anchors[1:]):
        if ca >= 0:
            paired[cur_tracks[ca]] = prev_list[pa]
        for ci, pi in zip(range(ca + 1, cb), range(pa + 1, pb)):
            paired[cur_tracks[ci]] = prev_list[pi]
    if len(paired) < min(len(cur_tracks), len(prev_list)):
        return dict(zip(cur_tracks, prev_list))
    return paired


def _match_prev(cur_items: list[tuple[str, str, int, dict]], prev_entries: list[dict]) -> dict[str, dict]:
    """Match each current linked track to at most one previous entry of the same shot id."""
    if not prev_entries:
        return {}
    cur_by_id_layer: dict[str, dict[str, list[str]]] = {}
    for track, layer, _, item in cur_items:
        cur_by_id_layer.setdefault(item["link"]["id"], {}).setdefault(layer, []).append(track)
    prev_by_id_layer: dict[str, dict[str, list[dict]]] = {}
    for info in prev_entries:
        p_layer = info.get("layer") or ("overlay" if str(info.get("track", "")).startswith("overlay") else "video")
        prev_by_id_layer.setdefault(info["id"], {}).setdefault(p_layer, []).append(info)

    matched: dict[str, dict] = {}
    for shot_id, layers in cur_by_id_layer.items():
        prev_layers = prev_by_id_layer.get(shot_id) or {}
        for layer, cur_tracks in layers.items():
            same_layer_prev = prev_layers.get(layer) or []
            if same_layer_prev:
                matched.update(_pair_layer(cur_tracks, same_layer_prev))
            else:
                other = "overlay" if layer == "video" else "video"
                if not layers.get(other) and prev_layers.get(other):
                    matched.update(dict(zip(cur_tracks, prev_layers[other])))
    return matched


def status(n: dict, prev: dict | None = None, *, check_prev_identity: bool = True) -> dict[str, dict]:
    """Inspect every linked shot on normalized timeline `n` and return plain-JSON status entries
    keyed by track label ("video clip N" or "overlay N").

    `prev`, when given, may be a previous render record (containing `prev["timeline"]`), a
    previous normalized timeline, or a history snapshot (containing `prev["shots"]`). Checks run
    in cost order using stats and arithmetic only.
    """
    fps = Fraction(n["fps"])
    total_frames = int(n["frames"])

    cur_items = list(_iter_linked(n))
    prev_entries = _prev_entries(prev)
    prev_identity_by_take: dict[tuple, str | list[int] | None] = {}
    for info in prev_entries:
        prev_identity_by_take[(info.get("source"), info["id"], info["take"], info["stage"])] = info.get("identity")
    prev_matches = _match_prev(cur_items, prev_entries)

    out: dict[str, dict] = {}
    for track, layer, idx, item in cur_items:
        link = item["link"]
        seq = item.get("sequence")
        source = seq["pattern"] if seq is not None else (item.get("source") or item.get("path"))
        out_frames, used_frames, marks = _item_timing(item, layer, fps, total_frames)

        mw, mh = link.get("media_size") or ([seq["width"], seq["height"]] if seq is not None else link["size"])
        fw, fh = link["size"]
        reasons: list[dict] = []

        # 1. Preview stage.
        if link["stage"] == "preview":
            scale = round(max(fw / mw, fh / mh), 2)
            if (mw, mh) == (fw, fh):
                detail = f"preview frames ({mw}x{mh} for final {fw}x{fh})"
            else:
                detail = f"preview frames ({mw}x{mh} scaled {scale:g}x to {fw}x{fh})"
            reasons.append({
                "code": "preview",
                "detail": detail,
                "media_size": [mw, mh],
                "final_size": [fw, fh],
                "scale": scale,
            })

        # 2. Frames or movie changed on disk since normalized / rendered.
        recorded_id = seq["identity"] if seq is not None else link.get("media_stat")
        ok, cur_id, err = _disk_identity(item)
        if not ok:
            reasons.append({
                "code": "frames_changed",
                "detail": f"frames missing or unreadable on disk ({err})",
            })
        elif recorded_id is not None and cur_id != recorded_id:
            reasons.append({
                "code": "frames_changed",
                "detail": "frames changed on disk since this cut was prepared",
            })
        elif check_prev_identity:
            prev_rec_id = prev_identity_by_take.get((source, link["id"], link["take"], link["stage"]))
            if prev_rec_id is not None and cur_id != prev_rec_id:
                reasons.append({
                    "code": "frames_changed",
                    "detail": "frames changed on disk since the previous render",
                })

        # 3. Project inputs newer / changed / missing on disk.
        changed_inputs, missing_inputs = _check_inputs(link.get("inputs") or {})
        if changed_inputs:
            names = [Path(p).name for p in changed_inputs]
            if len(missing_inputs) == len(changed_inputs):
                detail = f"project inputs missing: {', '.join(names)}"
            elif missing_inputs:
                detail = f"project inputs changed or missing: {', '.join(names)}"
            else:
                detail = f"project inputs changed: {', '.join(names)}"
            reasons.append({
                "code": "source_changed",
                "detail": detail,
                "paths": changed_inputs,
                "missing": missing_inputs,
            })

        # 4. Used frame range outside take frames, or trimming protected ranges.
        f0, f1 = link["frames"]
        used_first, used_end = used_frames
        if used_first < f0 or used_end > f1:
            reasons.append({
                "code": "range_outside",
                "detail": f"clip uses frames {used_first}-{used_end}, outside take range {f0}-{f1}",
                "used": [used_first, used_end],
                "take_frames": [f0, f1],
            })

        trimmed = [[a, b] for a, b in (link.get("protect") or ()) if used_first > a or used_end < b]
        if trimmed:
            spans = ", ".join(f"{a}-{b}" for a, b in trimmed)
            reasons.append({
                "code": "protect_trimmed",
                "detail": f"clip uses frames {used_first}-{used_end}, trimming protected range {spans}",
                "ranges": trimmed,
                "used": [used_first, used_end],
            })

        # 5. Approved timing marks moved against previous render record.
        prev_match = prev_matches.get(track)
        if prev_match is not None and marks:
            prev_marks = prev_match["marks"]
            moved = []
            for name, now_t in marks.items():
                if name not in prev_marks:
                    continue
                was_t = prev_marks[name]
                if was_t is None and now_t is None:
                    continue
                if was_t is None or now_t is None or abs(now_t - was_t) > 1e-4:
                    moved.append({"mark": name, "was": was_t, "now": now_t})
            if moved:
                parts = []
                for m in moved:
                    if m["was"] is not None and m["now"] is not None:
                        parts.append(f"mark {m['mark']} moved {fmt_clock(m['was'])} -> {fmt_clock(m['now'])}")
                    elif m["now"] is None:
                        parts.append(f"mark {m['mark']} (was {fmt_clock(m['was'])}) is outside the clip")
                    else:
                        parts.append(f"mark {m['mark']} now plays at {fmt_clock(m['now'])}")
                reasons.append({
                    "code": "timing_moved",
                    "detail": "; ".join(parts),
                    "moved": moved,
                })

        codes = [r["code"] for r in reasons]
        if not codes:
            state = "ok"
        elif codes == ["preview"]:
            state = "preview"
        else:
            state = "needs_refresh"

        entry: dict = {
            "track": track,
            "layer": layer,
            "index": idx,
            "id": link["id"],
            "take": link["take"],
            "stage": link["stage"],
            "source": source,
            "record": link["record"],
            "size": [fw, fh],
            "media_size": [mw, mh],
            "frames": [f0, f1],
            "fps": link["fps"],
            "output_frames": out_frames,
            "used_frames": used_frames,
            "marks": marks,
            "status": state,
            "reasons": reasons,
        }
        for opt in ("project", "params", "base", "rebuild"):
            if opt in link:
                entry[opt] = link[opt]
        out[track] = entry

    return out


def shot_lines(shots: dict | None) -> list[str]:
    """Concise dry-run and render report lines for linked shots needing attention or carrying marks."""
    if not shots:
        return []
    lines: list[str] = []
    for track, entry in shots.items():
        reasons = entry.get("reasons") or []
        marks = entry.get("marks") or {}
        if not reasons and not marks:
            continue
        bits: list[str] = []
        for r in reasons:
            code = r["code"]
            detail = r["detail"]
            if code == "preview":
                fw, fh = r["final_size"]
                bits.append(f"{detail}; render final {fw}x{fh} frames and swap the take before handing over")
            elif code == "frames_changed":
                bits.append(f"{detail}; render again so the video matches the frames on disk")
            elif code == "source_changed":
                if entry.get("rebuild"):
                    bits.append(f"{detail}; re-render the take and render again (rebuild: {shlex.join(entry['rebuild'])})")
                else:
                    bits.append(f"{detail}; re-render the take and render again")
            elif code == "range_outside":
                bits.append(f"{detail}; trim the clip inside the take or extend the take")
            elif code == "protect_trimmed":
                bits.append(f"{detail}; restore the protected frames or adjust the take")
            elif code == "timing_moved":
                bits.append(f"{detail}; adjust the clip or shot timing if this shift is unintended")
            else:
                bits.append(detail)
        if marks:
            mark_parts = [
                f"{name} lands at {fmt_clock(t)}" if t is not None else f"{name} outside clip"
                for name, t in marks.items()
            ]
            bits.append(("marks: " if bits else "") + ", ".join(mark_parts))
        stage_tag = f", {entry['stage']}" if not reasons else ""
        lines.append(f"shot {entry['id']} ({track}, take {entry['take']}{stage_tag}): {'; '.join(bits)}")
    return lines


def media_shot_note(file, *, seq: dict | None = None, media: dict | None = None) -> tuple[str | None, str | None]:
    """Return (fps_duration_text, shot_status_text) for `server.media`, or (None, None) when no shot block exists."""
    rec = made(file)
    if not rec or rec.get("shot") is None:
        return None, None
    raw_shot = rec["shot"]
    what = Path(file).name
    try:
        seq_arg = seq
        if seq_arg is not None and not seq_arg.get("fps"):
            fps_frac = _parse_rational_fps(raw_shot.get("fps") if isinstance(raw_shot, dict) else None, f"{what}: shot fps")
            fps_str = f"{fps_frac.numerator}/{fps_frac.denominator}" if fps_frac.denominator != 1 else str(fps_frac.numerator)
            seq_arg = {**seq_arg, "fps": fps_str}
        link = validate_shot(raw_shot, made_path(file), what=what, seq=seq_arg, media=media)
    except ValueError as exc:
        return None, f"shot record invalid: {exc}"
    span_frames = link["frames"][1] - link["frames"][0]
    fps_text = (f"{link['fps']} fps ({span_frames / float(Fraction(link['fps'])):.2f} s)"
                if seq is not None else None)
    changed, missing = _check_inputs(link.get("inputs") or {})
    missing_frames = int(seq.get("missing") or 0) if seq is not None else 0
    status_parts: list[str] = []
    if missing_frames:
        status_parts.append(f"incomplete: {missing_frames} frame{'s' if missing_frames != 1 else ''} missing")
    if changed:
        names = ", ".join(Path(p).name for p in changed)
        if len(missing) == len(changed):
            status_parts.append(f"stale: {names} missing")
        elif missing:
            status_parts.append(f"stale: {names} changed or missing")
        else:
            status_parts.append(f"stale: {names} changed")
    fresh = "; ".join(status_parts) if status_parts else "fresh"
    stage_lbl = f"preview for {link['size'][0]}x{link['size'][1]}" if link["stage"] == "preview" else "final"
    return fps_text, f"shot {link['id']} (take {link['take']}, {stage_lbl}, {fresh})"
