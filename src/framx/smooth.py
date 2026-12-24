"""Slow motion that moves on in every frame.

Footage that plays slower than it was recorded has fewer pictures than the movie has frames, so each would show for two frames
or more. framx draws the missing ones between two recorded pictures: with Apple's frame rate conversion on macOS 15.4 and later,
with FFmpeg elsewhere. What it draws for a shot is kept as a movie with one picture for each of the shot's frames."""
import hashlib
import json
from pathlib import Path
import re
import tempfile

import numpy as np

from . import footage
from .media import capture, compile_swift, ffmpeg, picture_input, piped, probe
from .storage import cache_dir, made, read_json, write_json

ENOUGH = .95       # new pictures for a frame. With this many, hardly one shows twice
STEPS = 20         # new pictures in a second. With fewer, a movement looks like steps
NEAR = .05         # of the way to the next picture. This close to a recorded one, that one shows itself
HELD = 3           # pictures long. One that stays this long was meant to stay
ROOM = 4e9         # bytes of drawn pictures kept
VERSION = 4        # of the drawing


def _lacking(info, speed, fps) -> bool:
    """Whether a file has too few pictures for a new one in each frame at this speed."""
    return (info["fps"] or 0) * speed < ENOUGH * fps


def wanted(raw, item, fps, what: str) -> bool:
    """Whether a shot or an overlay asks for smooth motion and its file has too few pictures for it."""
    asked = raw.get("smooth", False)
    if type(asked) is not bool:
        raise ValueError(f"{what}: smooth takes true or false.")
    if not asked:
        return False
    if item["kind"] not in ("clip", "media") or any(item.get(key) for key in ("still", "sequence", "loop")):
        raise ValueError(f"{what}: smooth needs a video that plays once. It does not draw between still pictures, the frames of a "
                         "sequence or the passes of a loop.")
    info = probe(footage.file_of(item))
    if info["alpha"]:
        raise ValueError(f"{what}: smooth cannot draw transparent pictures. Leave it out for this video.")
    return _lacking(info, item.get("speed", 1), fps)


def asked(request: dict, value: bool) -> dict:
    """An edit with smooth motion in all that plays slower than it was recorded, or in every shot when nothing does, or without it."""
    request = {**request, **{track: [dict(item) for item in request[track]] for track in ("video", "overlays") if request.get(track)}}
    items = [*request["video"], *(request.get("overlays") or [])]
    for item in items:
        if not value:
            item.pop("smooth", None)
    if value:
        plays = [item for item in items if item.get("source") and not any(item.get(key) is not None for key in ("at", "loop"))]
        slow = [item for item in plays if (item.get("speed") or 1) < 1]
        if not (chosen := slow or [item for item in plays if any(item is clip for clip in request["video"])]):
            raise ValueError("smooth needs a moving clip.")
        for item in chosen:
            item["smooth"] = True
    return request


def _slowed(n) -> list[tuple]:
    """The shots and overlays that play slower than recorded: a name, the file, the speed and whether they have smooth motion."""
    return [(f"{name} {k}", footage.file_of(c), c["speed"], bool(c.get("smooth"))) for name, track in (("Shot", "video"), ("Overlay", "overlays"))
            for k, c in enumerate(n.get(track) or [], 1)
            if c["kind"] in ("clip", "media") and c.get("speed", 1) < 1 and not c.get("sequence") and not c.get("loop")]


def advice(tl, n, before=None) -> list[str]:
    """What to say about slow motion that moves in steps, and about a wish that changes nothing. `before` is the record of the edit
    this one goes on from. What played as slowly there is not named again."""
    from .timeline import rate
    before = before or {}
    known = {(path, speed) for _, path, speed, _ in _slowed(before.get("timeline") or {})}
    wishes = lambda edit: sum(bool(item.get("smooth")) for track in ("video", "overlays") for item in edit.get(track) or [])
    names = [name for name, path, speed, drawn in _slowed(n) if not drawn and (path, speed) not in known and not (info := probe(path))["alpha"]
             and _lacking(info, speed, rate(n)) and (info["fps"] or 0) * speed < STEPS]
    if names:
        return [f"{', '.join(names)}: fewer than {STEPS} new pictures a second, so movements look like steps. smooth=true, or "
                '"smooth": true on one clip, draws the ones between.']
    if wishes(tl) > wishes(before.get("request") or {}) and not wishes(n):
        return ["smooth changes nothing here. The footage has a new picture for every frame."]
    return []


def _recorded(path, start, length, cancel) -> tuple[np.ndarray, list[int]]:
    """The pictures of a part of a file: when each is due, in seconds from its start, and the numbers of those that open another
    shot. The first ones are due before the part."""
    args, clock = picture_input(path, start, probe(path), early=True)
    listing = capture([ffmpeg(), "-v", "error", "-nostdin", *args, "-map", "0:v:0", "-vf",
                       f"{clock},trim=end={length:.6f},scale=320:-2,select='gte(scene,0)',metadata=print:file=-", "-f", "null", "-"],
                      cancel=cancel, text=True, check=True).stdout
    rows = re.findall(r"pts_time:(\S+)\s+lavfi\.scene_score=(\S+)", listing)
    return np.array([float(due) for due, _ in rows]), [k for k, (_, score) in enumerate(rows) if float(score) > .3]


def plan(times, cuts, usual, step, count) -> tuple[np.ndarray, np.ndarray, float]:
    """For each frame the number of the recorded picture to start from and how far to go on to the next one, from 0 to 1. Then the
    second of the first frame. It opens with the same picture as any clip, and at that picture's own time, so that as many frames
    as possible show a recorded one. `usual` seconds lie between two pictures, `step` between two frames."""
    first = max(0, int(np.searchsorted(times, step / 2, side="right")) - 1)
    begin = float(times[first]) if times[first] > -1.05 * usual else 0.
    at = begin + step * np.arange(count)
    shown = np.maximum(first, np.searchsorted(times, at + NEAR * usual, side="right") - 1)
    after = np.minimum(shown + 1, len(times) - 1)
    gap = times[after] - times[shown]
    share = np.divide(at - times[shown], gap, out=np.zeros(count), where=gap > 0)
    share[(share < NEAR) | (gap > HELD * usual) | np.isin(after, cuts)] = 0
    return shown, share, begin


def _draw(path, start, length, speed, count, fps, target, cancel) -> list[list[float]]:
    """Write a movie with one picture for each of `count` frames of a part of a file. Returns when the recorded pictures that each
    one starts from are due in the file, those that it goes on to, and the moment between them that it stands for."""
    info = probe(path)
    usual = 1 / (info["fps"] or 30)
    times, cuts = _recorded(path, start, length + HELD * usual, cancel)  # the last frames are on their way to the picture after them
    shown, share, begin = plan(times, cuts, usual, speed / float(fps), count)
    after = shown + (share > 0)
    first, last = shown[0], after.max()
    w, h = (side + side % 2 for side in (info["width"], info["height"]))
    args, clock = picture_input(path, start, info, early=True)
    even = "format=yuv420p10le" if (w, h) == (info["width"], info["height"]) else \
        f"format=yuv444p10le,pad={w}:{h},fillborders=right={w-info['width']}:bottom={h-info['height']}:mode=smear"

    def read(pixels, then=""):
        """Ten bits at video levels hold all that is recorded. The matrix stays the file's own, which the render goes by. FFmpeg
        keeps the levels of a full-range file only when it changes the depth first."""
        return [ffmpeg(), "-v", "error", "-nostdin", *args, "-map", "0:v:0", "-vf",
                f"{clock},trim=start={times[first]-.001:.6f}:end={times[last]+.001:.6f},{even},"
                f"format={pixels}:color_spaces={info.get('matrix') or 'bt709'}:color_ranges=tv{then}"]
    keep = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "4", "-pix_fmt", "yuv420p10le", "-color_range", "tv", "-y", str(target)]
    with tempfile.TemporaryDirectory() as tmp:
        rows = Path(tmp) / "plan.json"
        rows.write_text(json.dumps([[int(k - first), round(float(part), 4)] for k, part in zip(shown, share)]))
        try:
            helper = compile_swift("between.swift", "between", "smooth", cancel=cancel)
            done, (_, drawn), said = piped(
                [*read("p010le"), "-fps_mode", "passthrough", "-f", "rawvideo", "-"], [helper, str(w), str(h), str(rows)],
                [ffmpeg(), "-v", "error", "-f", "rawvideo", "-pix_fmt", "p010le", "-s", f"{w}x{h}", "-framerate", str(fps), "-i", "-", *keep],
                cancel=cancel)
        except RuntimeError:  # no compiler, or one older than the frame processor
            drawn = 3
    if drawn:  # this Mac does not have it for such pictures, or fails at it, as virtual ones do
        slowed = lambda early=0: f"setpts='max(0,PTS-({begin + early:.6f})/TB)/{speed:.9g}',"
        between = f"{slowed()}minterpolate=fps={fps}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1"
        # It shows the next picture early at a cut and halfway through a pause. The recorded one covers it there.
        late = begin + speed / float(fps) * np.arange(count) - times[shown] >= NEAR * usual
        if len(stays := np.flatnonzero((share == 0) & late & (shown < last))):
            runs = np.split(stays, np.flatnonzero(np.diff(stays) > 1) + 1)
            between = (f"split[a][b];[a]{between}[new];[b]{slowed(NEAR * usual)}fps={fps}:round=up[own];"
                       f"[new][own]overlay=enable='{'+'.join(f'between(n,{run[0]},{run[-1]})' for run in runs)}'")
        done, drawn = capture([*read("yuv420p", f",tpad=stop_mode=clone:stop=2,{between},"
                                     f"tpad=stop_mode=clone:stop=-1,trim=end_frame={count}"), *keep], cancel=cancel), 0
        said = done.stderr.decode(errors="replace")
    if drawn or done.returncode:
        raise RuntimeError(f"framx could not draw the slow motion of {Path(path).name}. {said[-300:]}")
    return [(start + due).round(6).tolist() for due in (times[shown], times[after], times[shown] + share * (times[after] - times[shown]))]


def _part(c, fps) -> tuple:
    """What a shot or an overlay plays of its file: the file, its first second, the seconds it plays, its speed and its frames."""
    from .timeline import overlay_frames
    speed = c.get("speed", 1)
    if c["kind"] == "clip":
        return c["source"], c["in"], c["out"] - c["in"], speed, c["frames"]
    first, end = overlay_frames(c, fps)
    return c["path"], c["in"], (c["end"] - c["start"]) * speed, speed, end - first


def _kept(c, fps) -> Path:
    path, *part = _part(c, fps)
    st = Path(path).stat()
    key = json.dumps([path, st.st_size, st.st_mtime_ns, str(fps), *part, VERSION, *probe(path).get("stored", ())])
    return cache_dir() / "smooth" / f"{hashlib.sha1(key.encode()).hexdigest()[:20]}.mp4"


def movie(c, fps, cancel=None) -> Path:
    """The pictures drawn for a shot or an overlay, one for each of its frames. They stay for the next render."""
    target = _kept(c, fps)
    return made(target, lambda path: write_json(target.with_suffix(".json"), _draw(*_part(c, fps), fps, path, cancel), compact=True), ROOM)


def _rows(c, fps, cancel) -> np.ndarray:
    return np.array(read_json(movie(c, fps, cancel).with_suffix(".json")))


def moments(c, fps, count, cancel=None) -> np.ndarray:
    """The seconds of its file from which and up to which a shot or an overlay shows something on its first frames."""
    rows = _rows(c, fps, cancel)[:2]
    return (rows[:, ::-1] if c.get("reverse") else rows)[:, :count]


def drawn(c, fps, cancel=None) -> np.ndarray:
    """The second of its file that each picture drawn for a shot stands for, in the order of the file."""
    return _rows(c, fps, cancel)[2]


def reading(c, fps, cancel=None) -> tuple[list[str], str]:
    """FFmpeg's input arguments for the pictures of a shot or an overlay, and the filters that make them those of its file."""
    info = probe(footage.file_of(c))
    w, h, matrix = info["width"], info["height"], info.get("matrix") or "bt709"
    # FFmpeg brings BT.601 to BT.709 1.5 levels darker from 10 bits than from the 8 of an ordinary shot.
    return ["-i", str(movie(c, fps, cancel))], f"setparams=colorspace={matrix}" + (",format=yuv420p" if matrix in ("smpte170m", "bt470bg") else "") \
        + (f",crop={w}:{h}:0:0:exact=1" if w % 2 or h % 2 else "")


def prepare(n, report=lambda share: None, cancel=None) -> bool:
    """Draw what a render needs before it starts. `report` takes the share done. Whether it needs any."""
    from .timeline import rate
    items = [c for c in (*n["video"], *n["overlays"]) if c.get("smooth")]
    for k, c in enumerate(items):
        report(k / len(items))
        movie(c, rate(n), cancel)
    return bool(items)


def sketch(n) -> dict:
    """The edit for looks at single frames, which show the recorded pictures as long as the others are not drawn."""
    from .timeline import rate
    plain = lambda items: [{**c, "smooth": False} if c.get("smooth") and not _kept(c, rate(n)).exists() else c for c in items]
    return {**n, "video": plain(n["video"]), "overlays": plain(n["overlays"])}
