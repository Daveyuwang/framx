"""The edit a render follows: one timeline, written by the agent or the user. framx makes no editorial
choice here. It checks the timeline, works every time out to the frame, and says exactly what will play.

    {"size": "1080x1920", "fps": 30, "purpose": "...",
     "video": [clips, played in order],
     "overlays": [pictures, videos, text and waveforms of the sound drawn over the video],
     "audio": [music, voice-over and effects],
     "captions": true, "loudness": -14, "fade_in": 0, "fade_out": 0, "filters": "ffmpeg video filters",
     "caption_file": "the agent's own .ass script, burned in over the picture"}

A video clip is one of
    {"source": video, "in": s, "out": s}        part of a video; also speed, smooth, reverse, gain, mute, mute_at
    {"source": video, "at": s, "duration": s}   one frame of it, held
    {"image": file, "duration": s}              a still
    {"color": "#101014", "duration": s}         a plain colour
    {"title": [lines], "duration": s}           a title card; background "blur" (the frame before it) or a colour
and may carry fit ("crop", "pad", "blur", "auto"), focus [x, y] (or two points [[x, y], [x, y]]: two crops of the
picture, stacked in a tall or square frame and side by side in a wide one), background ("#RRGGBB", "blur" or
a picture file: what fills the frame around a picture that does not fill it), zoom [from, to], look
{brightness, contrast, saturation, gamma}, filters (ffmpeg video filters for this clip) and transition
{"type", "duration"} from the clip before it. fit, focus and background also take a timeline-level default.
A picture clip may instead carry camera {"from": [x, y, zoom], "to": [x, y, zoom], "start": s, "land": s,
"ease": ...}: a window that fills the frame and moves inside the picture (camera_at), in seconds of the clip.
Times in clips are seconds of the source; overlays and audio use seconds of the output.
"""
import copy
import math
import re
import shlex
from fractions import Fraction
from pathlib import Path
from typing import NamedTuple

from . import caption_presets, grade, hide, kinetic, records, sequence, smooth, subtitle_tracks
from .edit import union
from .media import IMAGES, filtered_size, font as measured_font, on_stored, opaque, probe

TRANSITIONS = ("fade", "fadeblack", "fadewhite", "dissolve", "wipeleft", "wiperight", "wipeup", "wipedown",
               "slideleft", "slideright", "slideup", "slidedown", "smoothleft", "smoothright", "circleopen",
               "circleclose", "radial", "zoomin", "pixelize", "grain")
FITS = ("crop", "pad", "blur", "auto")
DUCK = {"by": 12.0, "attack": 0.15, "release": 0.6}
LOUDNESS = -14.0  # LUFS, what YouTube, TikTok and Spotify play back at
UNDER = 18.0      # dB a music track sits under the voices when the timeline does not say
EASES = ("linear", "ease_out", "ease_in_out")  # how a moving overlay box gets from one place to the other (cubic)
CAMERA_EASES = ("linear", "ease_in", "ease_out", "ease_in_out")  # how a clip's camera moves (cubic)
CAMERA_KEYS = ("from", "to", "start", "land", "ease", "part")
PIN_KEYS = ("source", "at", "sync", "until")
SPLIT_MAX = 5.0  # seconds a j_cut or l_cut may overhang its neighbour
STORY_MAX = 80
STORY_BEATS_MAX = 12
SLOT_KEYS = ("transition", "mute", "gain", "j_cut", "l_cut")
SOUND = ("mute", "mute_at", "gain", "j_cut", "l_cut")  # what leaves the picture of a clip or overlay as it is
BLIP = .02  # seconds: less than this between two silent parts would only be a click
SPEED = 0.1, 100  # a minute of screen recording can pass in under a second
CAPTION_EDGE = 0.1, 1
ALT_COMMON = ("fit", "caption_safe", "focus", "zoom", "camera", "look", "stabilize", "filters", "region", "background", "story", "hide", "smooth")
ALT_ALL_KEYS = frozenset((*ALT_COMMON, "source", "in", "out", "speed", "reverse", "mute_at", "at", "duration",
                          "image", "sequence", "title", "color", "colour", "motion"))
SEQUENCE_KEYS = frozenset(("pattern", "start_number", "count", "fps"))


def picture_fit(value):
    """Accept overlay sizing names on shots. Save the canonical shot geometry."""
    return "crop" if value == "cover" else "pad" if value == "contain" else value


class DurationConflict(ValueError):
    """Raised when a clip's alternative is shorter than the slot it would fill."""

    def __init__(self, message: str, *, clip: int, slot_s: float, alternative_s: float,
                 short_by_s: float, handles_s: list[float]):
        super().__init__(message)
        self.clip = clip
        self.slot_s = slot_s
        self.alternative_s = alternative_s
        self.short_by_s = short_by_s
        self.handles_s = handles_s


def _story_text(v, what: str) -> str:
    if not isinstance(v, str):
        raise ValueError(f'{what}: give a non-empty string up to {STORY_MAX} characters '
                         f'(such as "arrival" or "the problem"), not {v!r}')
    text = v.strip()
    if not text:
        raise ValueError(f'{what}: give a non-empty string up to {STORY_MAX} characters '
                         '(such as "arrival" or "the problem")')
    if len(text) > STORY_MAX:
        raise ValueError(f"{what}: {len(text)} characters exceeds the {STORY_MAX}-character limit: "
                         "keep it to a short beat label")
    return text


def _validate_timeline_story(v) -> list[str]:
    if not isinstance(v, list):
        raise ValueError(f"story: give a list of 1 to {STORY_BEATS_MAX} non-empty beat strings "
                         f"(each up to {STORY_MAX} characters), not {v!r}")
    if not 1 <= len(v) <= STORY_BEATS_MAX:
        raise ValueError(f"story: give 1 to {STORY_BEATS_MAX} beats (got {len(v)}), each a non-empty string "
                         f"up to {STORY_MAX} characters")
    return [_story_text(beat, f"story beat {k}") for k, beat in enumerate(v, 1)]


def _validate_alternative(alt, what: str, clip_index: int, fps: Fraction):
    """Validate a clip's alternative structurally (keys, types, ranges, absolute paths) without probing media."""
    if not isinstance(alt, dict):
        raise ValueError(f'{what}: give one picture clip object (such as {{"source": ..., "in": 0, "out": 5}} or '
                         '{{"image": ..., "duration": 3}})')
    if "alternative" in alt:
        raise ValueError(f'{what}: nested "alternative" is not allowed; a clip holds one alternative')
    slot_bad = [k for k in SLOT_KEYS if k in alt]
    if slot_bad:
        names = ", ".join(slot_bad)
        raise ValueError(f"{what}: {names} belong to the slot, not the alternative "
                         f'(the slot keeps its transition, mute and split cuts when swapped); remove {names} from "alternative"')
    unknown = sorted(set(alt) - ALT_ALL_KEYS)
    if unknown:
        names = ", ".join(map(str, unknown))
        raise ValueError(f"{what}: unknown key{'' if len(unknown) == 1 else 's'} {names}; "
                         "an alternative takes one picture form (source/in/out, source/at/duration, image/duration, "
                         "sequence, title/duration or color/duration) plus optional fit, focus, zoom, camera, look, "
                         "filters, region, background and story")

    has_source, has_image, has_seq, has_title = "source" in alt, "image" in alt, "sequence" in alt, "title" in alt
    has_color = "color" in alt or "colour" in alt
    forms = sum((has_source, has_image, has_seq, has_title, has_color))
    if forms == 0:
        raise ValueError(f'{what}: give one picture form: "source" (with "in"/"out" or "at"/"duration"), '
                         '"image", "sequence", "title" or "color"')
    if forms > 1:
        raise ValueError(f"{what}: give only one picture form (source, image, sequence, title or color)")

    def abs_path(v, label: str):
        if not isinstance(v, str) or not v.strip() or not Path(v).expanduser().is_absolute():
            raise ValueError(f"{label}: give an absolute path, not {v!r}")

    if has_source and "at" in alt:
        kind = "freeze"
        bad = [k for k in ("in", "out", "speed", "reverse") if k in alt]
        if bad:
            raise ValueError(f'{what}: a held frame uses "source", "at" and "duration", not {", ".join(bad)}')
        abs_path(alt["source"], f"{what} source")
        num(alt["at"], f"{what} at", 0)
        if "duration" in alt:
            num(alt["duration"], f"{what} duration", 0.04, 600)
    elif has_source:
        kind = "clip"
        if "duration" in alt:
            raise ValueError(f'{what}: a video clip uses "in" and "out", not "duration"; '
                             'for a held frame give "at" with "duration"')
        abs_path(alt["source"], f"{what} source")
        a = num(alt["in"], f"{what} in", 0) if "in" in alt else 0.0
        if "out" in alt:
            b = num(alt["out"], f"{what} out", 0)
            if b <= a or b - a < 0.02:
                raise ValueError(f"{what}: out {b:g} must come after in {a:g}")
        if "speed" in alt:
            num(alt["speed"], f"{what} speed", *SPEED)
        if "reverse" in alt and not isinstance(alt["reverse"], bool):
            raise ValueError(f"{what}: reverse: give true or false, not {alt['reverse']!r}")
        _mute_at(alt, what)
    elif has_image:
        kind = "image"
        bad = [k for k in ("in", "out", "speed", "reverse", "at") if k in alt]
        if bad:
            raise ValueError(f'{what}: an image clip uses "image" and "duration", not {", ".join(bad)}')
        abs_path(alt["image"], f"{what} image")
        if "duration" in alt:
            num(alt["duration"], f"{what} duration", 0.04, 600)
    elif has_seq:
        kind = "sequence"
        bad = [k for k in ("at", "duration") if k in alt]
        if bad:
            raise ValueError(f'{what}: a sequence clip uses "sequence" with optional "in", "out", "speed" and "reverse", '
                             f"not {', '.join(bad)}")
        spec = alt["sequence"]
        if not isinstance(spec, dict):
            raise ValueError(f"{what}: sequence needs pattern, count and fps")
        bad_seq = sorted(set(spec) - SEQUENCE_KEYS)
        if bad_seq:
            raise ValueError(f"{what}: sequence takes pattern, start_number, count and fps, not {', '.join(map(str, bad_seq))}")
        pat = spec.get("pattern")
        raw = Path(pat).expanduser() if isinstance(pat, str) and pat else None
        if not raw or not raw.is_absolute() or not re.fullmatch(r"[^%]*%(?:0[1-9][0-9]?)?d[^%]*\.(?:png|webp)", raw.name, re.I) \
                or "%" in str(raw.parent):
            raise ValueError(f"{what}: sequence pattern needs an absolute numbered PNG or WebP path such as /tmp/frame-%04d.png")
        start, count = spec.get("start_number", 0), spec.get("count")
        if type(start) is not int or start < 0 or type(count) is not int or count < 1 or start + count > 2**31 - 1:
            raise ValueError(f"{what}: sequence needs a nonnegative integer start_number and a positive integer count in image2's range")
        raw_fps = spec.get("fps")
        try:
            if isinstance(raw_fps, bool):
                raise ValueError
            seq_fps = Fraction(str(raw_fps))
        except (ValueError, ZeroDivisionError):
            raise ValueError(f"{what}: sequence fps needs a frame rate such as 30 or 30000/1001") from None
        if not 1 <= seq_fps <= 120:
            raise ValueError(f"{what}: sequence fps must be between 1 and 120")
        seq_dur = float(Fraction(count, 1) / seq_fps)
        a = num(alt["in"], f"{what} in", 0) if "in" in alt else 0.0
        if "out" in alt:
            b = num(alt["out"], f"{what} out", 0)
            if b > seq_dur + 1e-9:
                raise ValueError(f"{what}: out {b:g} is past the end of the sequence ({seq_dur:g} s)")
            if b <= a:
                raise ValueError(f"{what}: out {b:g} must come after in {a:g}")
        elif a >= seq_dur:
            raise ValueError(f"{what}: in {a:g} is at or past the end of the sequence ({seq_dur:g} s)")
        if "speed" in alt:
            num(alt["speed"], f"{what} speed", *SPEED)
        if "reverse" in alt and not isinstance(alt["reverse"], bool):
            raise ValueError(f"{what}: reverse: give true or false, not {alt['reverse']!r}")
    elif has_title:
        kind = "title"
        bad = [k for k in ("in", "out", "speed", "reverse", "at") if k in alt]
        if bad:
            raise ValueError(f'{what}: a title card uses "title", "duration" and "background", not {", ".join(bad)}')
        raw_title = alt["title"]
        if not isinstance(raw_title, (str, list)) or (isinstance(raw_title, list) and not all(isinstance(x, str) for x in raw_title)):
            raise ValueError(f"{what}: title: give 1 to 4 lines")
        lines = [" ".join(x.split()) for x in ([raw_title] if isinstance(raw_title, str) else raw_title)]
        lines = [x for x in lines if x]
        if not 1 <= len(lines) <= 4:
            raise ValueError(f"{what}: title: give 1 to 4 lines")
        if "duration" in alt:
            num(alt["duration"], f"{what} duration", 0.5, 60)
    else:
        kind = "color"
        if "color" in alt and "colour" in alt:
            raise ValueError(f'{what}: give "color", not both "color" and "colour"')
        bad = [k for k in ("in", "out", "speed", "reverse", "at") if k in alt]
        if bad:
            raise ValueError(f'{what}: a colour clip uses "color" and "duration", not {", ".join(bad)}')
        colour(alt["color"] if "color" in alt else alt["colour"], f"{what} color")
        if "duration" in alt:
            num(alt["duration"], f"{what} duration", 0.04, 600)

    if "motion" in alt:
        if kind != "title":
            raise ValueError(f"{what}: motion belongs to a title card.")
        kinetic.design(alt["motion"], alt.get("background", kinetic.BACKGROUND), what)
    if alt.get("story") is not None:
        _story_text(alt["story"], f"{what}: story")
    if alt.get("fit") is not None and picture_fit(alt["fit"]) not in FITS:
        raise ValueError(f"{what}: fit {alt['fit']!r}: give one of {', '.join(FITS)}")
    if alt.get("focus") is not None:
        foc = alt["focus"]
        if kind == "sequence" and foc == "follow":
            raise ValueError(f"{what}: use a focus point for a frame sequence")
        if foc not in ("follow", "auto"):
            def point(p) -> bool:
                try:
                    return isinstance(p, (list, tuple)) and len(p) == 2 and all(0 <= num(f, f"{what} focus") <= 1 for f in p)
                except ValueError:
                    return False
            two = split(alt)
            if not (all(point(p) for p in foc) if two else point(foc)):
                raise ValueError(f"{what}: focus: give [x, y], each from 0 to 1, where [0, 0] is the top left of the picture; "
                                 'two points [[x, y], [x, y]] to show two crops of the picture; or "follow" to keep the '
                                 "subject in the crop")
    if alt.get("zoom") is not None:
        z = alt["zoom"]
        if not isinstance(z, (list, tuple)) or len(z) != 2 or not all(1 <= num(v, f"{what} zoom") <= 4 for v in z):
            raise ValueError(f"{what}: zoom: give [from, to], each from 1 to 4, such as [1, 1.15] for a slow push in")
    if alt.get("camera") is not None:
        if kind in ("title", "color"):
            raise ValueError(f"{what}: camera moves the frame inside a picture: give it to a video, held frame, image or "
                             f"sequence clip, not a {'title card' if kind == 'title' else 'colour'}")
        if alt.get("zoom") is not None:
            raise ValueError(f'{what}: camera sets the zoom itself: give it in from and to as [x, y, zoom] and leave out "zoom"')
        if alt.get("focus") is not None:
            raise ValueError(f"{what}: camera places the window itself: give its centre in from and to as [x, y, zoom] "
                             'and leave out "focus"')
        if picture_fit(alt.get("fit")) not in (None, "crop"):
            raise ValueError(f'{what}: camera fills the frame with its window: leave out "fit" or give "crop"')
        camera_of(alt["camera"], what, fps)
    if alt.get("look") is not None:
        grade.look(alt["look"], what)
    picture_filters(alt, what)
    if alt.get("background") is not None:
        bg = alt["background"]
        if kind == "title":
            if bg == "blur":
                if clip_index == 1:
                    raise ValueError(f'{what}: background "blur" holds the frame before the card, and this is the first clip')
            else:
                colour(bg, f"{what} background")
        elif isinstance(bg, str) and bg.startswith("#"):
            colour(bg, f"{what} background")
        elif bg != "blur":
            if not (isinstance(bg, str) and bg.strip() and Path(bg).expanduser().is_absolute() and bg.lower().endswith(IMAGES)):
                raise ValueError(f'{what} background: give a colour as "#RRGGBB", "blur", or the absolute path of a '
                                 f"picture, not {bg!r}")


def _validate_audition(v, video: list) -> int:
    if type(v) is not int:
        raise ValueError(f"audition: give a 1-based video clip number (1 to {len(video)}), not {v!r}")
    if not 1 <= v <= len(video):
        raise ValueError(f"audition: clip {v} is out of range (the timeline has {len(video)} video "
                         f"clip{'s' if len(video) != 1 else ''}, 1 to {len(video)})")
    clip = video[v - 1]
    if not isinstance(clip, dict) or clip.get("alternative") is None:
        raise ValueError(f'audition: video clip {v} has no "alternative" to audition; '
                         f'add an "alternative" clip to video clip {v} or remove "audition"')
    return v


def eased(p: float, ease: str, part=None) -> float:
    """How far a move is at p, its share of the time from 0 to 1: linear, or cubic starting slowly (ease_in),
    ending slowly (ease_out) or both (ease_in_out). A piece of such a move goes through only `part` of its time."""
    if ease == "linear":
        return p
    if part:
        first, last = (eased(q, ease) for q in part)
        return (eased(part[0] + (part[1] - part[0]) * p, ease) - first) / (last - first)
    if ease == "ease_in":
        return p ** 3
    if ease == "ease_out":
        return 1 - (1 - p) ** 3
    return 4 * p ** 3 if p < 0.5 else 1 - (2 - 2 * p) ** 3 / 2


def camera_window(picture, frame, point) -> list[float]:
    """The window a camera point [x, y, zoom] shows, as [left, top, right, bottom] shares of the picture: the largest
    window with the frame's shape that fits the picture (zoom 1, what fit crop shows), zoom times smaller, centred
    on (x, y) and moved inside the picture where it would leave it."""
    (pw, ph), (w, h) = picture, frame
    fw, fh = ((w / h) / (pw / ph), 1.0) if pw / ph > w / h else (1.0, (pw / ph) / (w / h))
    ww, wh = fw / point[2], fh / point[2]
    left, top = min(max(point[0] - ww / 2, 0.0), 1 - ww), min(max(point[1] - wh / 2, 0.0), 1 - wh)
    return [left, top, left + ww, top + wh]


def camera_of(v, what: str, fps: Fraction, length: Fraction | None = None) -> dict:
    """A clip's camera as asked, checked: from and to as [x, y, zoom], start and land in seconds from the clip's first
    frame (0 and its length when left out), the ease, and the `part` of it that a piece of a longer move has. `length` is
    the clip's playing time in seconds, None where that is not known yet."""
    if not isinstance(v, dict) or "from" not in v or "to" not in v:
        raise ValueError(f'{what}: camera: give {{"from": [x, y, zoom], "to": [x, y, zoom]}}, with "start" and "land" '
                         "(seconds from the clip's first frame) and \"ease\" if you want them")
    bad = set(v) - set(CAMERA_KEYS)
    if bad:
        raise ValueError(f"{what}: camera takes {', '.join(CAMERA_KEYS)}, not {', '.join(sorted(map(str, bad)))}")

    def numbers(p, tops):
        try:
            return isinstance(p, (list, tuple)) and len(p) == len(tops) and all(lo <= num(x, what) <= hi for x, (lo, hi) in zip(p, tops))
        except ValueError:
            return False
    out = {}
    for key in ("from", "to"):
        if not numbers(v[key], [(0, 1), (0, 1), (1, 4)]):
            raise ValueError(f"{what}: camera {key}: give [x, y, zoom]: the window's centre as shares of the clip's "
                             "picture from 0 to 1 ([0, 0] is its top left), and a zoom from 1 (the widest window with "
                             f"the frame's shape) to 4, not {v[key]!r}")
        out[key] = [float(x) for x in v[key]]
    ease = v.get("ease", "ease_in_out")
    if ease not in CAMERA_EASES:
        raise ValueError(f'{what}: camera ease: give "linear", "ease_in", "ease_out" or "ease_in_out" (the default), '
                         f"not {ease!r}")
    if (part := v.get("part")) is not None:
        if not numbers(part, [(0, 1), (0, 1)]) or part[1] - part[0] < 1e-4:
            raise ValueError(f"{what}: camera part: give where the piece starts and ends in the time of the whole move, such as "
                             f"[0.4, 1], or leave it out, not {part!r}")
        out["part"] = [float(x) for x in part]
    seconds = None if length is None else float(length)
    start = num(v["start"], f"{what} camera start", 0) if v.get("start") is not None else 0.0
    land = num(v["land"], f"{what} camera land", 0) if v.get("land") is not None else seconds
    clock = "start and land count seconds from the clip's first frame, after its speed, not seconds of the source"
    if seconds is not None and start >= seconds:
        raise ValueError(f"{what}: camera start {start:g} s is not inside the clip, which plays {seconds:.2f} s: {clock}")
    if seconds is not None and land > seconds + 1 / float(fps):
        raise ValueError(f"{what}: camera land {land:g} s is after the clip ends at {seconds:.2f} s: {clock}")
    if land is not None:
        if land <= start:
            raise ValueError(f"{what}: camera land {land:g} must come after start {start:g}")
        a, b = overlay_frames({"start": start, "end": land}, fps)
        if b - a < 2:
            raise ValueError(f"{what}: camera: a move from {start:g} to {land:g} s must last at least two frames "
                             f"({2 / float(fps):.3f} s at {float(fps):g} fps)")
    return {**out, "start": start, "land": land if v.get("land") is not None else None, "ease": ease}


def camera_at(c: dict, k: int) -> tuple[float, float, float, float]:
    """The part of the picture a clip's camera shows at the clip's k-th frame (left, top, right, bottom, as shares of
    the picture after the clip's own filters): the from window up to the move's first frame, the to window from its
    last frame on, and in between each edge eased from the one to the other."""
    cam = c["camera"]
    (a, b), (first, last) = cam["frames"], cam["windows"]
    p = 1.0 if b - 1 <= a else min(1.0, max(0.0, (k - a) / (b - 1 - a)))
    e = eased(p, cam["ease"], cam.get("part"))
    return tuple((1 - e) * f + e * t for f, t in zip(first, last))


def camera_point(c: dict, k: float, frame) -> list[float]:
    """The point [x, y, zoom] whose window is the one a clip's camera shows at its k-th frame (camera_at), in a frame
    of size `frame`: a camera from and to this point holds that window."""
    left, top, right, bottom = camera_at(c, k)
    (pw, ph), (w, h) = c["camera"]["picture"], frame
    widest = (w / h) / (pw / ph) if pw / ph > w / h else 1.0  # the zoom 1 window's width, as camera_window has it
    return [round((left + right) / 2, 6), round((top + bottom) / 2, 6), round(min(4.0, max(1.0, widest / (right - left))), 6)]


def camera_piece(c: dict, t0: float, length: float, speed: float, fps: float, frame) -> dict:
    """The part of clip c's camera move a piece of the clip shows: the piece starts t0 seconds into c, lasts `length`
    of c's seconds and plays at `speed` against c's. Its windows where the move starts and lands in it, their times and
    its pace are c's."""
    cam, (a, b) = c["camera"], c["camera"]["frames"]
    last = t0 + max(0.0, length - 1 / fps)  # the piece's last frame
    u0, u1 = (min(max(f / fps, t0), last) for f in (a, b - 1))  # where its move starts and lands, in c's seconds
    point = lambda u: camera_point(c, u * fps, frame)
    if (u1 - u0) * fps < 1:  # under two frames of the move: the window it shows most
        held = point(u1 if u1 >= (b - 1) / fps - 1e-9 else u0)
        return {"from": held, "to": held}
    # A time a little past its frame would start or land the move one frame late (overlay_frames), so round down.
    ms = lambda seconds: math.floor(seconds * 1000 + 1e-6) / 1000
    out = {"from": point(u0), "to": point(u1), "ease": cam["ease"]}
    p0, p1 = cam.get("part") or (0, 1)
    part = [round(p0 + (p1 - p0) * (u * fps - a) / (b - 1 - a), 6) for u in (u0, u1)]
    if cam["ease"] != "linear" and part != [0, 1]:
        out["part"] = part
    if (u0 - t0) * fps >= 0.5:
        out["start"] = ms((u0 - t0) * speed)
    if (last - u1) * fps >= 0.5:
        out["land"] = ms((u1 - t0) * speed + 1 / fps)
    return out


def move_piece(c: dict, t0: float, length: float, speed: float, fps: float, frame) -> dict:
    """The zoom or camera of a piece of clip c, with which it shows what c shows there (see camera_piece)."""
    if c.get("camera"):
        return {"camera": camera_piece(c, t0, length, speed, fps, frame)}
    if not c.get("zoom"):
        return {}
    z0, z1 = c["zoom"]
    share = lambda t: min(1.0, max(0.0, t * fps / max(1, c["frames"] - 1)))
    return {"zoom": [round(z0 + (z1 - z0) * share(t), 9) for t in (t0, t0 + max(0.0, length - 1 / fps))]}


def keeps_audio_timing(filters: str | None) -> bool:
    """Whether source word and beat times can be reused after this simple FFmpeg filter chain."""
    if filters is None or filters == "":
        return True
    if not isinstance(filters, str) or any(c in filters for c in ";[]"):
        return False
    # FFmpeg separates filters on commas outside single quotes (volume expressions often contain commas).
    chain = shlex.shlex(filters, posix=True)
    chain.whitespace, chain.whitespace_split, chain.quotes, chain.commenters = ",", True, "'", ""
    try:
        parts = list(chain)
    except ValueError:
        return False
    for part in parts:
        name, _, args = part.strip().partition("=")
        if name in ("acompressor", "afade", "anull", "pan", "volume"):
            continue
        if name not in ("bass", "equalizer", "highpass", "lowpass", "treble"):
            return False
        # Biquads can introduce a block delay. Accept a positional frequency or named tone controls.
        for i, opt in enumerate(args.split(":") if args else []):
            key, _, value = opt.strip().partition("=")
            if key in ("b", "blocksize") and value == "0":
                continue
            if i == 0 and re.fullmatch(r"[0-9.]+[kK]?", key):
                continue
            if key not in ("f", "frequency", "t", "width_type", "w", "width", "p", "poles", "g", "gain",
                           "m", "mix", "c", "channels", "n", "normalize", "a", "transform", "r", "precision", "enable"):
                return False
    return True


def num(v, what: str, lo: float | None = None, hi: float | None = None) -> float:
    if isinstance(v, bool):
        raise ValueError(f"{what}: give a number, not {v!r}")
    try:
        v = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{what}: give a number, not {v!r}") from None
    if not math.isfinite(v):
        raise ValueError(f"{what}: give a finite number, not {v!r}")
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        raise ValueError(f"{what}: {v:g} is outside {lo:g} to {hi:g}" if lo is not None and hi is not None
                         else f"{what}: {v:g} must be at least {lo:g}")
    return v


def colour(v, what: str) -> str:
    v = str(v or "").strip()
    if not re.fullmatch(r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", v):
        raise ValueError(f'{what}: give a colour as "#RRGGBB", not {v!r}')
    return v


# Caption fonts checked on framx's ffmpeg (libass through CoreText): the name libass asks for, and how wide a Latin
# character and a Chinese one draw, as shares of the font size. Another font is measured on this Mac (media.font).
CAPTION_FONTS = {"Arial Black": ("Arial Black", 0.43, 0.71), "Arial": ("Arial", 0.475, 0.71),
                 "Helvetica Neue": ("Helvetica Neue", 0.445, 0.71), "Avenir Next": ("Avenir Next Bold", 0.39, 0.71),
                 "Futura": ("Futura", 0.46, 0.71), "Georgia": ("Georgia", 0.5, 1.0),
                 "PingFang SC": ("PingFang SC", 0.38, 0.71), "Hiragino Sans GB": ("Hiragino Sans GB", 0.49, 0.8)}
CAPTION_KEYS = ("preset", "size", "position", "background", "color", "highlight", "keywords", "font", "area")
PER_VIDEO = ("keywords", "area")  # chosen for one video's words and picture: never kept as the user's default look
HIGHLIGHT = "#FFD60A"  # the colour that marks the spoken word or a key word unless caption_style gives another


def caption_position(v):
    """Convert [horizontal centre, bottom] into the native baseline and centred reading area."""
    if not isinstance(v, dict) or not isinstance(v.get("position"), (list, tuple)):
        return v
    if len(v["position"]) != 2 or v.get("area") is not None:
        raise ValueError('Use position as a single bottom edge with area, or [x, bottom] alone.')
    x, bottom = v["position"]
    x = num(x, "caption_style horizontal centre", .15, .85)
    result = {**v, "position": num(bottom, "caption_style position", *CAPTION_EDGE)}
    if x != .5:
        half = min(x, 1 - x)
        result["area"] = [round(x - half, 6), round(x + half, 6)]
    return result


def caption_style(v, frame: tuple[int, int] | None = None) -> dict | None:
    """How captions look, where the timeline says: their size against framx's default for the frame, where their
    bottom edge sits, a box behind, the text colour, the colour that marks the spoken word or the key words (false
    for none), the key words, the font, and the span of the width they are centred in. Keys left out keep framx's
    default and do not appear in the result. A size of 0.15 or less is the earlier fraction of the frame's height:
    with the frame's size known it becomes the same size against the earlier default."""
    if not v:
        return None
    if not isinstance(v, dict):
        raise ValueError(f"caption_style: give an object with {', '.join(CAPTION_KEYS)}")
    bad = set(v) - set(CAPTION_KEYS)
    if bad:
        raise ValueError(f"caption_style takes {', '.join(CAPTION_KEYS)}, not {', '.join(sorted(bad))}")
    out = {}
    if v.get("preset") is not None:
        if not isinstance(v["preset"], str) or v["preset"] not in caption_presets.PRESETS:
            raise ValueError("Use caption_style.preset " + ", ".join(caption_presets.PRESETS) + ".")
        out["preset"] = v["preset"]
    if v.get("size") is not None:
        size = num(v["size"], "caption_style size")
        if not 0.02 <= size <= 2:
            raise ValueError(f"caption_style size: {size:g} is outside 0.5 to 2 (1 is framx's default size)")
        if size <= 0.15 and frame:
            w, h = frame
            size = size / (12 / 288 if h > w else 16 / 288)
        elif 0.15 < size < 0.5:
            raise ValueError(f"caption_style size: {size:g} is outside 0.5 to 2 (1 is framx's default size)")
        out["size"] = round(min(2.0, max(0.5, size)), 3) if size > 0.15 or frame else size
    if v.get("position") is not None:
        v = caption_position(v)
        out["position"] = num(v["position"], "caption_style position", *CAPTION_EDGE)
    for key in ("background", "color"):
        if v.get(key):
            out[key] = colour(v[key], f"caption_style {key}")
    if v.get("highlight") is False:
        out["highlight"] = False
    elif v.get("highlight") is not None:
        out["highlight"] = colour(v["highlight"], "caption_style highlight")
    if v.get("keywords") is not None:
        words = [v["keywords"]] if isinstance(v["keywords"], str) else v["keywords"]
        if not isinstance(words, list) or not all(isinstance(x, str) for x in words):
            raise ValueError('caption_style keywords: give a list of words or short phrases, such as ["mass extinction"]')
        words = list(dict.fromkeys(" ".join(x.split()) for x in words if x.strip()))
        if not 1 <= len(words) <= 30 or any(len(x) > 60 for x in words):
            raise ValueError("caption_style keywords: give 1 to 30 words or phrases of at most 60 characters")
        out["keywords"] = words
    if v.get("font") is not None:
        name = " ".join(str(v["font"]).split())
        if not 0 < len(name) <= 60 or re.search(r"[,{}\\]", name):
            raise ValueError(f"caption_style font: give the family name of a font installed on this Mac, such as \"Impact\", "
                             f"not {v['font']!r}")
        out["font"] = next((f for f in CAPTION_FONTS if f.lower() == name.lower()), name)
    if v.get("area") is not None:
        a = v["area"]
        if not isinstance(a, (list, tuple)) or len(a) != 2:
            raise ValueError("caption_style area: give [left, right] as fractions of the width, such as [0.35, 0.85]")
        left, right = num(a[0], "caption_style area left", 0, 1), num(a[1], "caption_style area right", 0, 1)
        if right - left < 0.3 - 1e-9:
            raise ValueError(f"caption_style area: [{left:g}, {right:g}] is narrower than 0.3 of the width")
        out["area"] = [left, right]
    return out or None


def subtitles(v, duration: float) -> list:
    """Subtitle lines the timeline writes itself, for speech framx does not transcribe (another language, a song)."""
    out = []
    for k, x in enumerate(v or [], 1):
        what = f"subtitle {k}"
        if not isinstance(x, dict) or not str(x.get("text", "")).strip():
            raise ValueError(f'{what}: give {{"start": s, "end": s, "text": "..."}}')
        a, b = num(x.get("start"), f"{what} start", 0), num(x.get("end"), f"{what} end", 0)
        if not a < b:
            raise ValueError(f"{what}: end {b:g} must come after start {a:g}")
        if a < duration:
            # A line break sets the reading order, a blank line would end a cue in SRT.
            text = "\n".join(" ".join(line.split()) for line in str(x["text"]).splitlines() if line.strip())
            out.append([round(a, 3), round(min(b, duration), 3), text])
    return sorted(out)


STYLE_FIELDS = ["name", "fontname", "fontsize", "primarycolour", "secondarycolour", "outlinecolour", "backcolour", "bold",
                "italic", "underline", "strikeout", "scalex", "scaley", "spacing", "angle", "borderstyle", "outline", "shadow",
                "alignment", "marginl", "marginr", "marginv", "encoding"]
EVENT_FIELDS = ["layer", "start", "end", "style", "name", "marginl", "marginr", "marginv", "effect", "text"]


def read_ass(path: str) -> tuple[dict, dict, list]:
    """An .ass script's [Script Info] keys and the fields of each style (both named in lower case), and its Dialogue lines as (line
    number, start, end, style, text with its override blocks), read by the Format lines. Comment lines are left out."""
    info, styles, lines, section, formats = {}, {}, [], "", {}
    for k, raw in enumerate(subtitle_tracks.written(path).splitlines(), 1):
        line = raw.strip()
        if line.startswith("[") and line.endswith("]"):
            section = line.lower()
            continue
        key, sep, value = line.partition(":")
        key = key.strip().lower()
        if not sep:
            continue
        if section == "[script info]":
            info[key] = value.strip()
        elif key == "format":
            formats[section] = [x.strip().lower() for x in value.split(",")]
        elif key == "style" and section in ("[v4+ styles]", "[v4 styles]"):
            style = dict(zip(formats.get(section, STYLE_FIELDS), (x.strip() for x in value.split(","))))
            styles[style.get("name", "")] = style
        elif key == "dialogue" and section == "[events]":
            fields = formats.get(section, EVENT_FIELDS)
            event = dict(zip(fields, value.split(",", len(fields) - 1)))
            s, e = ass_seconds(event.get("start")), ass_seconds(event.get("end"))
            if fields[-1] != "text" or s is None or e is None or "style" not in event:
                raise ValueError(f"caption_file line {k}: give Dialogue: Layer, Start, End, Style, Name, MarginL, MarginR, "
                                 "MarginV, Effect, Text, with times as H:MM:SS.cc")
            lines.append((k, s, e, event["style"].strip(), event.get("text", "")))
    return info, styles, lines


def ass_seconds(v) -> float | None:
    m = re.fullmatch(r"\s*(\d+):(\d{1,2}):(\d{1,2}(?:\.\d+)?)\s*", v or "")
    return round(int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]), 3) if m else None


def ass_shown(text: str) -> tuple[str, list[str], list[str]]:
    """A Dialogue line's text as it reads on screen, without override blocks and drawings, its rows on lines of their
    own; with the fonts its \\fn tags ask for and the styles its \\r tags switch to."""
    out, fonts, styles, drawing = "", [], [], False
    for part in re.split(r"(\{[^}]*\})", text):
        if part.startswith("{") and part.endswith("}"):
            for tag, value in re.findall(r"\\(fn|r|p)([^\\}]*)", part):
                value = value.strip()
                if tag == "fn" and value:
                    fonts.append(value)
                elif tag == "r" and value:
                    styles.append(value)
                elif tag == "p" and value.isdigit():
                    drawing = int(value) > 0
        elif not drawing:
            out += part
    rows = out.replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ").split("\n")
    return "\n".join(" ".join(r.split()) for r in rows if r.strip()), fonts, styles


def caption_file(v, frame: tuple[int, int], duration: float) -> dict | None:
    """The agent's own subtitle script, burned in over the picture, as {"path", "captions", "other"}: its lines as
    [start, end, text] in output seconds, ends clipped to the video. Lines in the style Caption caption the speech:
    they are checked against it, and lines of the same text that touch or overlap are one caption (a karaoke line
    drawn word by word). Lines in other styles are drawn and not checked; one that repeats a Caption line shown
    with it (a glow or shadow layer) is left out of them."""
    if v in (None, ""):
        return None
    raw = Path(v).expanduser() if isinstance(v, str) else None
    if not raw or not raw.is_absolute():
        raise ValueError(f"caption_file: give an absolute path to an .ass subtitle script, not {v!r}")
    p = str(raw.resolve())
    if raw.suffix.lower() != ".ass":
        raise ValueError(f'caption_file: {p}: give an .ass script (Advanced SubStation Alpha); for plain lines in output '
                         'seconds use "subtitles"')
    if not Path(p).is_file():
        raise ValueError(f"caption_file: {p}: no such file")
    info, _, lines = read_ass(p)
    w, h = frame
    x, y = info.get("playresx") or "(not set)", info.get("playresy") or "(not set)"
    if (x, y) != (str(w), str(h)):
        raise ValueError(f"caption_file: PlayResX x PlayResY is {x}x{y}, the output is {w}x{h}: set [Script Info] "
                         f"PlayResX: {w} and PlayResY: {h}, so positions and sizes are in the frame's pixels")
    if not lines:
        raise ValueError("caption_file: no Dialogue lines in [Events]")
    captions, other = [], []
    for _, s, e, style, text in sorted(lines, key=lambda x: (x[1], x[2])):
        text = ass_shown(text)[0]
        if text and s < duration and e > s:
            (captions if style == "Caption" else other).append([s, round(min(e, duration), 3), text])
    merged = []
    for s, e, text in captions:
        prev = next((m for m in reversed(merged) if m[2] == text and s <= m[1] + 0.01), None)
        if prev:
            prev[1] = max(prev[1], e)
        else:
            merged.append([s, e, text])
    flat = lambda t: " ".join(t.split())
    other = [o for o in other if not any(c[0] < o[1] and c[1] > o[0] and flat(o[2]) in flat(c[2]) for c in merged)]
    return {"path": p, "captions": merged, "other": other}


def caption_file_fonts(path: str) -> list[tuple[str, str]]:
    """The fonts an .ass script asks for, each with where it does: the styles its lines use and its \\fn tags."""
    _, looks, lines = read_ass(path)
    used, out = {}, []
    for k, _, _, style, text in lines:
        _, asked, styles = ass_shown(text)
        used.update(dict.fromkeys([style, *styles]))
        out += [(f"line {k} (\\fn)", f) for f in asked]
    return [(f'style "{s}"', looks[s]["fontname"]) for s in used if looks.get(s, {}).get("fontname")] + out


def check_fonts(n: dict):
    """Refuse fonts libass would replace with Helvetica on this Mac (media.font): caption_style's, unless it is one
    framx has checked (CAPTION_FONTS), and every font the caption_file asks for."""
    font = (n.get("caption_style") or {}).get("font")
    if font and font not in CAPTION_FONTS and not measured_font(font):
        raise ValueError(f"caption_style font {font!r} is not a font libass finds on this Mac, so it would draw another "
                         f"face (such as Helvetica or Monaco) in its place: give a font installed here (framx has checked {', '.join(CAPTION_FONTS)}; others such as "
                         "Impact, DIN Condensed or Menlo work too), install the font file first (copy it into "
                         "~/Library/Fonts), or give \"font\": null for framx's default")
    for where, name in caption_file_fonts(n["caption_file"]["path"]) if n.get("caption_file") else []:
        if not measured_font(name):
            raise ValueError(f'caption_file: {where} asks for the font "{name}", which libass does not find on this Mac, so '
                             "it would draw another face (such as Helvetica or Monaco) in its place: use a font installed here, or install the font "
                             "file first (copy it into ~/Library/Fonts)")


def card_room(cuts: list, fps: float, length: float, card: bool) -> float:
    """What a total `length` leaves for the end card after these cuts, or ValueError when it does not fit."""
    content = sum(e - s for s, e in cuts)
    content = max(len(cuts), round(content * fps)) / fps  # clips end on the frame nearest their exact running time
    left = length - content
    if card and not 1.0 <= left <= 3.0:
        raise ValueError(f"the cuts run {content:.2f} s, which leaves {left:.2f} s of the {length:g} s for the end card, "
                         f"and a card needs 1 to 3 s: {'drop' if left < 1 else 'add'} about {abs(left - 2):.1f} s of "
                         f"speech (plan_cuts with target {length - 2:g}), or leave out length")
    if not card and abs(left) > 0.1:
        raise ValueError(f"the cuts run {content:.2f} s, not {length:g} s: fit them with plan_cuts (target {length:g}), "
                         "or add an end card to take up 1 to 3 s")
    return left


def from_cuts(source: str, cuts: list, fps: float, captions=None, size=None, fit=None, focus=None, end_card=None,
              card_seconds=2.0, length=None, purpose=None) -> dict:
    """The timeline of the simple case: parts of one video back to back, with an optional closing title card.
    With `length`, the card lasts whatever the cuts leave of that total."""
    video = [{"source": source, "in": s, "out": e} for s, e in cuts]
    card = [line.strip() for line in end_card or [] if line.strip()]
    if length is not None:
        card_seconds = card_room(cuts, fps, length, bool(card))
    if card:
        video.append({"title": card, "duration": card_seconds, "background": "blur"})
    tl = {"video": video, "captions": captions, "size": size, "purpose": purpose}
    if fit:
        tl["fit"] = fit
    if focus:
        tl["focus"] = focus
    return tl


KEPT = "crop_paths", "framed", "auto_panels"  # what framx notes in an edit for itself
EDIT_FIELDS = {"video", "overlays", "audio", "audition", "size", "fps", "fit", "focus", "background", "snap",
               "filters", "loudness", "voice_clean", "fade_in", "fade_out", "purpose", "story", "length", "captions",
               "caption_file", "caption_words", "caption_style", "subtitles", "subtitle_tracks", "codec", "hide", *KEPT}


def check_edit_fields(request):
    """Check new instructions before encoding. Old saved records may carry legacy metadata."""
    from .contract import suggestion

    def check(item, allowed, where):
        if not isinstance(item, dict):
            raise ValueError(f"{where} needs an object.")
        for key in item:
            if key not in allowed:
                hint = suggestion(key, allowed) or f"Use fields from {', '.join(sorted(set(allowed) - set(KEPT)))}."
                raise ValueError(f"Unknown field {key!r} at {where}. {hint}")

    check(request, EDIT_FIELDS, "timeline")
    for i, track in enumerate(request.get("subtitle_tracks") or []):
        check(track, subtitle_tracks.FIELDS, f"subtitle_tracks[{i}]")
    for track in ("video", "overlays", "audio"):
        items = request.get(track)
        if items is None:
            continue
        if not isinstance(items, list):
            raise ValueError(f"timeline.{track} needs an array of objects.")
        for i, item in enumerate(items):
            where = f"{track}[{i}]"
            if not isinstance(item, dict):
                raise ValueError(f"{where} needs an object.")
            if track == "video":
                check(item, ALT_ALL_KEYS.union(SLOT_KEYS, {"alternative"}), where)
                if isinstance(item.get("transition"), dict):
                    check(item["transition"], {"type", "duration"}, where + ".transition")
            elif track == "audio":
                check(item, {"source", "role", "start", "end", "in", "speed", "loop", "gain", "mute_at", "duck", "under",
                             "fade_in", "fade_out", "filters", "pin"}, where)
            else:
                common = {"start", "end", "fade", "opacity"}
                if "text" in item:
                    keys = {"text", "style", "position", "size", "font_size", "color", "background", "bold", "last", "panel"}
                elif "waveform" in item:
                    keys = {"waveform", "color", "box"}
                else:
                    keys = {"source", "image", "sequence", "in", "gain", "mute", "mute_at", "loop", "speed", "box",
                            "region", "fit", "focus", "blend", "above_captions", "filters", "margin_credit", "hide", "smooth"}
                check(item, common | keys, where)


def check_area(box, name):
    """Framing controls use fractions of the picture, with at least one percent per edge."""
    if (not isinstance(box, list) or len(box) != 4 or not all(type(v) in (float, int) and 0 <= v <= 1 for v in box)
            or min(box[2:]) < .01 or box[0]+box[2] > 1.000001 or box[1]+box[3] > 1.000001):
        raise ValueError(f"{name} needs [left, top, width, height] inside the frame, in fractions from 0 to 1.")


def _kept_whole(c, tl, size) -> dict | None:
    """How a shot with fit="auto" stands in its edit as it was saved, so a part of it stays as it was."""
    from . import follow
    if c["kind"] not in ("clip", "freeze") or any(map(c.get, ("camera", "zoom", "link", "stabilize"))):
        return None
    try:
        path = follow.known([path for path in tl.get("crop_paths") or () if "whole" in path
                             and (c["kind"] == "freeze" or path["whole"].get("caption_safe") == c.get("caption_safe"))], c, size, "whole")
    except (AttributeError, KeyError, TypeError):
        raise ValueError(OWN_PATHS) from None
    return path and path["whole"]


def _whole(c, info, size):
    """What fit="auto" comes down to for a whole picture: a plain background that goes on beside it, or a blur of the picture.
    A slide that leaves room for captions fills a tall frame without its empty sides."""
    from . import auto_frame
    if c.get("caption_safe") is True:
        if not (slide := auto_frame.slide_window(c, info)):
            return {}
        x, y, cw, ch = slide
        panels = size[1] > 1.4 * size[0] and auto_frame.slide_panels(c, slide)
        return {"slide_window": slide, "filters": f"crop={cw}:{ch}:{x}:{y}", **({"slide_panels": panels} if panels else {})}
    window = auto_frame.window(c, info, size)
    if isinstance(window, str):
        return {"fit": "pad", "background": window}
    if window:
        x, y, cw, ch = window
        return {"fit": "pad", "auto_window": window, "filters": f"crop={cw}:{ch}:{x}:{y}"}
    return {"fit": "blur", **({"auto_surround": True} if c["kind"] in ("clip", "freeze") else {})}


def _mute_at(item, what):
    """The stretches of a sound to silence, in seconds of its file."""
    if isinstance(item.get("mute"), (list, dict)):
        raise ValueError(f'{what}: mute silences all of it. For a part use "mute_at": [[start, end]] in seconds of the file.')
    rows = item.get("mute_at") or []
    if not isinstance(rows, list) or not all(isinstance(row, (list, tuple)) and len(row) == 2 for row in rows):
        raise ValueError(f"{what}: mute_at needs [[start, end], ...] in seconds of the file.")
    spans = [[num(t, f"{what} mute_at", 0) for t in row] for row in rows]
    if any(b - a < BLIP for a, b in spans):
        raise ValueError(f"{what}: each part in mute_at must end at least {BLIP} s after it starts.")
    return union(spans, BLIP)


def picture_filters(item, what):
    """Validate a shot or picture layer and build its playback filter, including any editable region."""
    filters = item.get("filters")
    if filters is not None and not isinstance(filters, str):
        raise ValueError(f"{what}: filters must be an ffmpeg video filter string")
    if "stabilize" in item:
        if type(item["stabilize"]) is not bool:
            raise ValueError(f"{what}: use stabilize=true on a moving clip.")
        if item["stabilize"] and ("at" in item or not (item.get("source") or item.get("sequence"))):
            raise ValueError(f"{what}: stabilize needs a moving source or sequence.")
    if "region" not in item:
        return filters
    if not any(k in item for k in ("source", "image", "sequence")) or "text" in item or "waveform" in item:
        raise ValueError(f"{what}: region needs a source picture, video or sequence.")
    check_area(item["region"], f"{what} region")
    x, y, w, h = item["region"]
    # Keep the crop editable in the request. Lower to a filter just once, after
    # any user-supplied filters and before fit, camera windows or overlay placement.
    crop = f"crop=iw*{w:.8f}:ih*{h:.8f}:iw*{x:.8f}:ih*{y:.8f}"
    return f"{filters},{crop}" if filters else crop


OWN_PATHS = "Leave crop_paths out. framx keeps them with a saved edit."
HELD = 1.0  # s. A frame of the source this close to what a clip plays shows the same scene


def taken_from(video, k) -> int | None:
    """The shot that a held frame is taken from: the nearest of those in the cut that show its moment, or the one that comes closest."""
    source, at = video[k]["source"], video[k]["at"]
    away = [(max(0, c["in"] - at, at - c["out"] + 1e-6), abs(j - k), j) for j, c in enumerate(video)
            if c["kind"] == "clip" and c["source"] == source]
    return min(away)[-1] if away and min(away)[0] <= HELD else None


def framed_with(tl, video, k) -> int | None:
    """The shot that a held frame is framed with: the one it is taken from, where framx frames that and the held frame asks for nothing else."""
    from . import follow, footage
    if video[k]["kind"] != "freeze" or (j := taken_from(video, k)) is None:
        return None
    (held, shot), (c, s) = ((rows[k], rows[j]) for rows in (tl["video"], video))
    if s.get("auto_window") or s.get("slide_window"):  # framx cut to it
        s = {**s, "filters": None}
    open_ = lambda row, key: row.get(key) in (None, "auto", "follow")
    fit = lambda row: row.get("fit") or tl.get("fit")
    alike = ((fit(shot) == "auto" or s.get("caption_safe") or follow.moves(s)) and not (held.get("camera") or shot.get("camera"))
             and (open_(held, "fit") or fit(held) in (fit(shot), s["fit"]))
             and (open_(held, "focus") and open_(shot, "focus") or held.get("focus") == shot.get("focus"))
             and (c["filters"] == s["filters"] or None is not footage.kept(c) == footage.kept(s)))
    return j if alike else None


def plays_on(a, b, fps) -> bool:
    """Whether clip b goes on in its source where clip a, shown before it, stopped."""
    return (all(a.get(key) == b.get(key) for key in ("source", "sequence", "reverse"))
            and abs(a["in"] - b["out"] if b["reverse"] else b["in"] - a["out"]) <= 1.5 * a["speed"] / fps)


def steadied(video, fps):
    """Give each stabilized clip the stretch of its source to plan the camera's path over, as [in, out, speed]. Clips that
    play on from one another share one stretch, so a split shows neither a jump nor a change of size. The last pictures
    of smooth slow motion are on their way to the frame after the clip, so its stretch takes that in. A frame held from such
    a clip belongs to its stretch as well, or the picture would change size where it stops."""
    last = {}
    for c in video:
        if c["kind"] == "freeze":
            continue
        if c.get("stabilize"):
            end = c["out"] + (1 / (probe(c["source"])["fps"] or 30) if c.get("smooth") else 0)
            if last.get("stabilize") and plays_on(last, c, fps):
                c["stabilize"] = shared = last["stabilize"]
                shared[:] = min(shared[0], c["in"]), max(shared[1], end), max(shared[2], c["speed"])
            else:
                c["stabilize"] = [c["in"], end, max(1.0, c["speed"])]
        last = c
    for k, c in enumerate(video):
        if c["kind"] == "freeze" and (j := taken_from(video, k)) is not None and (shared := video[j].get("stabilize")):
            c["stabilize"] = shared
            shared[:2] = min(shared[0], c["at"]), max(shared[1], c["at"] + .001)


def followed(video, paths, size, fps):
    """Give each shot whose crop follows its subject the path that its edit keeps in `paths`. Parts that play on from one another,
    also around a held frame, are planned as one shot without such paths, so the picture neither jumps nor changes size between
    them. A held frame stays where it was saved, and goes by its shot when it is new or that shot is planned again."""
    from . import film, follow, recut
    shots, held = [], None
    for c in video:
        if c["kind"] == "freeze":
            held = c["source"]
            continue
        if follow.moves(c) and (path := follow.known(paths, c, size)):
            c["crop_path"] = path
        last = shots[-1][-1] if shots and held in (None, c.get("source")) else {}
        if (all(x.get("kind") == "clip" and follow.moves(x) for x in (last, c)) and plays_on(last, c, fps)
                and all(last.get(key) == c.get(key) for key in ("filters", "stabilize")) and recut.steady(c["filters"])):
            shots[-1].append(c)
        else:
            shots.append([c])
        held = None
    unplanned = lambda parts: len(parts) > 1 and not all("crop_path" in c for c in parts)
    for parts in (scene for shot in filter(unplanned, shots) for scene in filter(unplanned, film.scenes(shot))):
        for c in parts:
            c.pop("crop_path", None)
        whole = {**parts[0], "in": min(c["in"] for c in parts), "out": max(c["out"] for c in parts)}
        for c in parts:
            c["crop_shot"] = whole
    for k, c in enumerate(video):
        if not follow.moves(c):
            continue
        shot = c.get("crop_shot")
        if c["kind"] == "clip":
            if "crop_path" not in c and (text := follow.text_in(paths, shot or c)) is not None:
                (shot or c)["crop_text"] = text
        elif not shot or "crop_path" in shot:
            alone = not shot and taken_from(video, k) is None  # its shot has left the cut
            if path := follow.known([path for path in paths if alone or path["in"] == path["out"] == c["at"]], c, size):
                c["crop_path"] = path
                c.pop("crop_shot", None)
            elif not shot:
                c["focus"] = [.5, .5]


def loop_pass(info, start):
    """Whole pictures per loop and the rate that fits exactly between the in point and the end."""
    seconds = Fraction(str(info["duration"])) - Fraction(str(start))
    count = max(1, round(seconds * (info["fps"] or 30)))
    return count, (count / seconds).limit_denominator(1_000_000)


TEXT_POSITIONS = ("top", "center", "bottom", "top-left", "top-right", "bottom-left", "bottom-right")


def _text_colour(value, name):
    if isinstance(value, str) and value.strip().isalpha():
        from PIL import ImageColor
        key = value.strip().lower()
        if key in ImageColor.colormap:
            return "#%02X%02X%02X" % ImageColor.getrgb(key)
    return colour(value, name)


def _text_size(o, what, edge):
    if "font_size" in o and "size" in o:
        raise ValueError(f"{what}: use size or font_size, not both.")
    default = .08 if o.get("style") == "lower-third" else .06
    size = num(o.get("font_size", o.get("size", default)), f"{what} size")
    # Pixel requests become relative once so variants keep the same visual hierarchy.
    if size >= 4:
        size /= edge
    if not .01 <= size <= .4:
        raise ValueError(f"{what}: use 0.01 to 0.4 of the short edge, or pixels from "
                         f"{max(4, edge * .01):g} to {edge * .4:g}.")
    return size


TITLE_KEYS = ("size", "color", "background", "bold")


def title_style(v) -> dict | None:
    """The look other titles start from: size as a fraction of the short edge, color, a box behind ("none" for no box)
    and bold."""
    if not v:
        return None
    if not isinstance(v, dict) or set(v) - set(TITLE_KEYS):
        raise ValueError(f"title_style: give an object with {', '.join(TITLE_KEYS)}")
    out = {}
    if v.get("size") is not None:
        out["size"] = num(v["size"], "title_style size", .01, .4)
    if v.get("color"):
        out["color"] = _text_colour(v["color"], "title_style color")
    if "background" in v:
        box = str(v["background"] or "none")
        out["background"] = "none" if box.lower() in ("none", "transparent") else _text_colour(box, "title_style background")
    if v.get("bold") is not None:
        out["bold"] = bool(v["bold"])
    return out or None


def is_label(title) -> bool:
    """Whether a text overlay is a label at a side or in a corner, which has a size of its own."""
    pos = title.get("position")
    if isinstance(pos, str):
        return "left" in pos.lower() or "right" in pos.lower()
    return isinstance(pos, (list, tuple)) and type(pos[0]) in (int, float) and not .3 <= pos[0] <= .7 if pos else False


def styled(title: dict, look: dict | None) -> dict:
    """A text overlay that says nothing about its look takes the user's."""
    if not look or {*TITLE_KEYS, "font_size", "panel", "style"} & title.keys():
        return title
    return {**title, **{k: v for k, v in look.items() if k != "size" or not is_label(title)}}


def text_fields(request):
    """Authored words with the saved position, before normalization or subtitle sorting."""
    if isinstance(request.get("caption_words"), list):
        for i, row in enumerate(request["caption_words"]):
            if isinstance(row, dict) and isinstance(row.get("w"), str):
                yield "caption_words", i, f"/caption_words/{i}/w", row["w"]
    for track in ("subtitles", "overlays"):
        for i, row in enumerate(request.get(track) or []):
            if isinstance(row.get("text"), str):
                yield track, i, f"/{track}/{i}/text", row["text"]
    for i, row in enumerate(request.get("video") or []):
        title = row.get("title")
        if isinstance(title, str):
            yield "video", i, f"/video/{i}/title", title
        elif isinstance(title, list):
            for j, line in enumerate(title):
                if isinstance(line, str):
                    yield "video", i, f"/video/{i}/title/{j}", line
        motion = row.get("motion")
        if isinstance(motion, dict) and isinstance(motion.get("label"), str):
            yield "video", i, f"/video/{i}/motion/label", motion["label"]


def saved_text(request, n):
    """Keep short forms editable in the app and in subsequent revisions."""
    if any(c.get("lut") for c in n["video"]):
        # Reopening in another client can change the current directory.
        items = [({**item, "look": {**item["look"], "lut": clip["look"]["lut"]}} if clip.get("lut") else item)
                 for item, clip in zip(request["video"], n["video"], strict=True)]
        request = {**request, "video": items}
    items = request.get("overlays") or []
    changed = {}
    for i, (raw, o) in enumerate(zip(items, n["overlays"])):
        if o["kind"] != "text":
            continue
        if "last" in raw or "font_size" in raw or float(raw.get("size", .06)) >= 4:
            item = changed[i] = dict(raw)
            if "last" in item:
                item.pop("last")
                item.update(start=o["start"], end=o["end"])
            if "font_size" in item or "size" in item:
                item.pop("font_size", None)
                if panel := o.get("panel_box"):
                    w, h = n["size"]
                    item["size"] = _text_size(raw, f"overlay {i+1}", min(w*panel[2], h*panel[3]))
                else:
                    item["size"] = o["size"]
    if not changed:
        return request
    return {**request, "overlays": [changed.get(i, item) for i, item in enumerate(items)]}


def normalize(tl: dict) -> dict:
    """The timeline with every default filled in and every time on a frame: each video clip gets its length
    in frames and the frame it starts at. Raises ValueError naming what is wrong and where."""
    if not isinstance(tl, dict) or not tl.get("video"):
        raise ValueError('the timeline needs "video": a list with at least one clip')
    tl = subtitle_tracks.imported(caption_presets.import_words(tl))
    if "region" in tl:
        raise ValueError("Give region on each affected video clip or picture overlay.")
    if tl.get("story") is not None:
        _validate_timeline_story(tl["story"])
    seen = {}

    def info(path, what) -> dict:
        raw = Path(str(path)).expanduser()
        if not raw.is_absolute():
            raise ValueError(f"{what}: give an absolute path, not {path!r}")
        p = str(raw.resolve())
        if p not in seen:
            if not Path(p).is_file():
                raise ValueError(f"{what}: {p}: no such file")
            seen[p] = src = {**probe(p), "path": p, "still": p.lower().endswith(IMAGES)}
            if src["still"] and src["alpha"]:
                src["alpha"] = not opaque(p)
        return seen[p]

    sequences = {}
    movie_links = {}

    def picture(c, what):
        if "sequence" not in c:
            src = info(c.get("source") or c.get("image"), what)
            if c.get("source") and not src["still"] and src["width"]:
                p = src["path"]
                if p not in movie_links:
                    movie_links[p] = records.read_shot(p, what=what, media=src)
                if movie_links[p] is not None:
                    return {**src, "link": copy.deepcopy(movie_links[p])}
            return src
        if any(key in c for key in ("source", "image", "title", "color", "text", "waveform", "at")):
            raise ValueError(f"{what}: give one picture source for a sequence")
        spec = c["sequence"]
        key = tuple(repr(spec.get(k)) for k in ("pattern", "start_number", "count", "fps")) if isinstance(spec, dict) else ()
        if key not in sequences:
            seq = sequence.inspect(spec)
            link = records.read_shot(seq["pattern"], what=what, seq=seq)
            entry = {**seq, "sequence": seq, "path": seq["pattern"], "hdr": None, "still": False, "audio": False,
                     "duration": float(seq["count"] / Fraction(seq["fps"]))}
            if link is not None:
                entry["link"] = link
            sequences[key] = entry
        return sequences[key]

    first = next((picture(c, f"video clip {i}") for i, c in enumerate(tl["video"], 1)
                  if isinstance(c, dict) and ("sequence" in c or c.get("source"))), None)
    size = tl.get("size")
    if size in (None, "", "source"):
        if not first or not first["width"]:
            raise ValueError('size: give the output size, such as "1080x1920"; there is no video clip to take it from')
        if first.get("link") and first["link"]["stage"] == "preview":
            w, h = first["link"]["size"]
        else:
            w, h = first["width"], first["height"]
    else:
        m = re.fullmatch(r"\s*(\d{2,5})\s*[xX]\s*(\d{2,5})\s*", str(size))
        if not m:
            raise ValueError(f'size {size!r}: give width x height, such as "1080x1920"')
        w, h = int(m[1]), int(m[2])
    w, h = w // 2 * 2, h // 2 * 2  # the encoder needs even sizes
    if w < 16 or h < 16:
        raise ValueError(f"size {w}x{h}: width and height must be at least 16")
    def _fps(v) -> Fraction:
        if isinstance(v, str) and "/" in v:
            try:
                f = Fraction(v)
            except (ValueError, ZeroDivisionError):
                raise ValueError(f"fps {v!r}: give a number from 1 to 120") from None
            if not 1 <= f <= 120:
                raise ValueError(f"fps {float(f):g}: give 1 to 120")
            return f.limit_denominator(1001)
        val = num(v, "fps", 1, 120)
        for base in (24, 30, 60, 120):
            if abs(val - base * 1000 / 1001) < 0.01:
                return Fraction(base * 1000, 1001)
        return Fraction(val).limit_denominator(1001)

    own = first and first["fps"] or 30
    if not 1 <= Fraction(own) <= 120:  # phones film slow motion at 240, and a recording of slides can average less than one
        own = 60 if Fraction(own) > 120 else 30
    fps = _fps(tl["fps"] if tl.get("fps") is not None else own)
    frames = lambda seconds: max(1, round(Fraction(str(seconds)) * fps))
    exact = lambda seconds: Fraction(str(seconds))

    if split(tl):
        raise ValueError("focus: two points split one clip into two crops; give them on that clip")
    everywhere = hide.read(tl.get("hide"), "timeline")
    if everywhere and everywhere["areas"]:
        raise ValueError('hide: the whole timeline takes "faces". Give an area on the clip or the overlay that shows it.')

    def hidden(item, what) -> dict:
        """What to hide in this picture, as the field of a clip or an overlay, or nothing."""
        found = hide.of(item, everywhere, what)
        return {"hide": found} if found else {}

    def shaped(item, out, src):
        """Footage with wide or narrow pixels. Filters of the edit's own still get its picture as the file stores it."""
        if "stored" in src:
            out["stored"] = src["stored"]
            if item.get("filters"):
                out["filters"] = on_stored(out["filters"], src)

    video = []
    for n, c in enumerate(tl["video"], 1):
        what = f"video clip {n}"
        if not isinstance(c, dict):
            raise ValueError(f"{what}: give an object, such as {{\"source\": ..., \"in\": 3, \"out\": 8}}")
        if "motion" in c and (not c.get("title") or any(k in c for k in ("source", "image", "sequence", "color", "colour"))):
            raise ValueError(f"{what}: motion belongs to a title card.")
        cam = c.get("camera")  # a camera's window fills the frame: the timeline's fit and focus are not for it
        out = {"fit": picture_fit(c.get("fit") or (None if cam is not None else tl.get("fit")) or "crop"),
               "focus": c.get("focus") or (None if cam is not None else tl.get("focus")) or "auto",
               "zoom": c.get("zoom"), "look": c.get("look"), "filters": picture_filters(c, what),
               "gain": 0.0, "mute": True}
        if "caption_safe" in c and type(c["caption_safe"]) is not bool and c["caption_safe"] != "lower_third":
            raise ValueError(f'{what}: caption_safe must be true, false or "lower_third".')
        if out["fit"] not in FITS:
            raise ValueError(f"{what}: fit {out['fit']!r}: give one of {', '.join(FITS)}")
        if c.get("caption_safe"):
            if (not c.get("source") or cam is not None or c.get("focus") or c.get("zoom") or c.get("at") is not None):
                raise ValueError(f"{what}: use caption_safe on a moving source without a camera, focus or zoom.")
            out.update(caption_safe=True, fit="pad", focus=[.5, .5])
        if cam is not None:
            if out["zoom"] is not None:
                raise ValueError(f'{what}: camera sets the zoom itself: give it in from and to as [x, y, zoom] and leave '
                                 'out "zoom"')
            if c.get("focus"):
                raise ValueError(f"{what}: camera places the window itself: give its centre in from and to as [x, y, zoom] "
                                 'and leave out "focus"; for a crop that follows the subject, or two crops, use "focus" '
                                 "without camera")
            if out["fit"] != "crop":
                raise ValueError(f'{what}: camera fills the frame with its window: leave out "fit" or give "crop"; to '
                                 "show the whole picture, leave out camera")
            out["focus"] = [0.5, 0.5]
        if out["focus"] not in ("follow", "auto"):
            def point(p) -> bool:
                try:
                    return isinstance(p, (list, tuple)) and len(p) == 2 and all(0 <= num(f, f"{what} focus") <= 1 for f in p)
                except ValueError:
                    return False
            two = split(out)
            if not (all(point(p) for p in out["focus"]) if two else point(out["focus"])):
                raise ValueError(f"{what}: focus: give [x, y], each from 0 to 1, where [0, 0] is the top left of the picture; "
                                 'two points [[x, y], [x, y]] to show two crops of the picture; or "follow" to keep the '
                                 "subject in the crop")
            out["focus"] = [[num(x, what), num(y, what)] for x, y in out["focus"]] if two else [num(f, what) for f in out["focus"]]
        if out["zoom"] is not None:
            if not isinstance(out["zoom"], (list, tuple)) or len(out["zoom"]) != 2 \
                    or not all(1 <= num(z, f"{what} zoom") <= 4 for z in out["zoom"]):
                raise ValueError(f"{what}: zoom: give [from, to], each from 1 to 4, such as [1, 1.15] for a slow push in")
            out["zoom"] = [float(out["zoom"][0]), float(out["zoom"][1])]
        if out["look"] is not None:
            out["look"] = grade.look(out["look"], what)
            if table := out["look"].get("lut"):
                out["lut"] = grade.inspect(table)
        if c.get("source") or "sequence" in c:
            src = picture(c, what)
            if not src["width"]:
                raise ValueError(f"{what}: {src['path']} has no picture; put sound under \"audio\"")
            out["source"], out["hdr"] = src["path"], src["hdr"]
            if src["alpha"]:
                out["alpha"] = True
            shaped(c, out, src)
            if "alpha_decoder" in src:
                out["alpha_decoder"] = src["alpha_decoder"]
            if "link" in src:
                out["link"] = copy.deepcopy(src["link"])
            if "at" in c:
                out.update(kind="freeze", at=num(c["at"], f"{what} at", 0, src["duration"]),
                           exact=exact(num(c.get("duration", 2), f"{what} duration", 0.04, 600)))
            else:
                a, b = num(c.get("in", 0), f"{what} in", 0), num(c.get("out", src["duration"]), f"{what} out", 0)
                if b > src["duration"] + (1e-9 if "sequence" in src else 0.25):
                    raise ValueError(f"{what}: out {b:g} is past the end of {Path(src['path']).name}, which runs {src['duration']:g} s")
                if b <= a or ("sequence" not in src and b - a < min(0.02, .5 / fps)):  # half a frame still shows one
                    raise ValueError(f"{what}: out {b:g} must come after in {a:g}")
                speed = num(c.get("speed", 1), f"{what} speed", *SPEED)
                out.update(kind="clip", speed=speed, reverse=bool(c.get("reverse")), exact=exact((b - a) / speed),
                           gain=num(c.get("gain", 0), f"{what} gain", -60, 24), mute=bool(c.get("mute")) or not src["audio"],
                           have=src["duration"])
                if c.get("stabilize"):
                    out["stabilize"] = True  # steadied sets its stretch once the cuts are final
                # At 48 kHz, rounding a frame-aligned cut to milliseconds moves up
                # to 24 samples. Keep the same precision as a pinned sound cue.
                out["in"], out["out"] = round(a, 6), round(b, 6)
                if "sequence" in src:
                    if c.get("focus") == "follow":
                        raise ValueError(f"{what}: use a focus point for a frame sequence")
                    if out["focus"] == "follow":
                        out["focus"] = [0.5, 0.5]
                    native = Fraction(src["fps"])
                    begin = sequence.boundary(src["sequence"], a)
                    stop = sequence.boundary(src["sequence"], b)
                    if begin >= stop:
                        raise ValueError(f"{what}: no sequence frames between in and out")
                    out.update(kind="sequence", sequence=src["sequence"], exact=(stop - begin) / native / exact(speed))
                    out["in"], out["out"] = float(begin / native), float(stop / native)
        elif c.get("image"):
            src = info(c["image"], what)
            if not src["width"]:
                raise ValueError(f"{what}: {src['path']} has no picture")
            out.update(kind="image", image=src["path"], hdr=src["hdr"], exact=exact(num(c.get("duration", 3), f"{what} duration", 0.04, 600)))
            if src["alpha"]:
                out["alpha"] = True
        elif c.get("title"):
            raw = [c["title"]] if isinstance(c["title"], str) else c["title"]
            if "motion" in c:
                lines = ["\n".join(" ".join(t.split()) for t in str(x).splitlines() if t.strip()) for x in raw]
            else:
                lines = [" ".join(str(x).split()) for x in raw]
            lines = [x for x in lines if x]
            if not 1 <= len(lines) <= 4:
                raise ValueError(f"{what}: title: give 1 to 4 lines")
            bg = c.get("background") or ("blur" if video else "#101014")
            if "motion" in c:
                bg = c.get("background", kinetic.BACKGROUND)
                out["motion"] = kinetic.design(c["motion"], bg, what)
                out["motion_rows"] = kinetic.check_layout((w, h), lines, out["motion"])
            if bg == "blur" and not video:
                raise ValueError(f"{what}: background \"blur\" holds the frame before the card, and this is the first clip")
            out.update(kind="title", title=lines, background=bg if bg == "blur" else colour(bg, f"{what} background"),
                       exact=exact(num(c.get("duration", 2.5), f"{what} duration", 0.5, 60)))
        elif "color" in c or "colour" in c:
            out.update(kind="color", color=colour(c.get("color") or c.get("colour"), f"{what} color"),
                       exact=exact(num(c.get("duration", 1), f"{what} duration", 0.04, 600)))
        else:
            raise ValueError(f"{what}: give \"source\" with \"in\" and \"out\", or \"image\", \"title\" or \"color\" with \"duration\"")
        if cam is not None:
            if out["kind"] in ("title", "color"):
                raise ValueError(f"{what}: camera moves the frame inside a picture: give it to a video, held frame, image or "
                                 f"sequence clip, not a {'title card' if out['kind'] == 'title' else 'colour'}")
            out["camera"] = camera_of(cam, what, fps, out["exact"])
            pic = (src["width"], src["height"])
            if out["filters"]:  # the picture the clip's own filters make, which the window moves in
                path, at = (str(sequence.frame_path(out["sequence"], sequence.source_range(out)[0])), 0) \
                    if out["kind"] == "sequence" else (src["path"], out.get("at", out.get("in", 0)))
                try:
                    pic = filtered_size(path, out["filters"], at)
                except ValueError as e:
                    raise ValueError(f"{what}: {e}") from None
            out["camera"].update(picture=list(pic), windows=[camera_window(pic, (w, h), out["camera"][k]) for k in ("from", "to")])
        if out["kind"] != "title":  # a title card has its own background
            bg = c.get("background") or tl.get("background") or "#000000"
            if isinstance(bg, str) and bg.startswith("#"):
                bg = colour(bg, f"{what} background")
            elif bg != "blur":
                pic = info(bg, f"{what} background") if isinstance(bg, str) and Path(bg).expanduser().is_absolute() else None
                if not pic or not pic["still"]:
                    raise ValueError(f'{what} background: give a colour as "#RRGGBB", "blur", or the absolute path of a '
                                     f"picture, not {bg!r}")
                bg = pic["path"]
            out["background"] = bg
        tr = c.get("transition")
        out["transition"] = None
        if tr:
            if n == 1:
                raise ValueError(f"{what}: a transition comes from the clip before, and this is the first; use fade_in")
            if not isinstance(tr, (str, dict)):
                raise ValueError(f"{what}: transition: give a transition name or {{\"type\": ..., \"duration\": ...}}")
            tr = {"type": tr} if isinstance(tr, str) else dict(tr)
            if tr.get("type", "fade") not in TRANSITIONS:
                raise ValueError(f"{what}: transition {tr.get('type')!r}: give one of {', '.join(TRANSITIONS)}")
            out["transition"] = {"type": tr.get("type", "fade"),
                                 "frames": frames(num(tr.get("duration", 0.5), f"{what} transition duration", 0.04, 5))}
        for key in ("j_cut", "l_cut"):
            if c.get(key) is not None:
                v = num(c[key], f"{what} {key}")
                if not (0 < v <= SPLIT_MAX):
                    raise ValueError(f"{what}: {key}: give seconds above 0 and at most {SPLIT_MAX:g}, not {v:g}")
                if out["kind"] != "clip":
                    kind_name = {"freeze": "a held frame", "image": "an image", "title": "a title card",
                                 "color": "a colour clip", "sequence": "a frame sequence"}.get(out["kind"], out["kind"])
                    raise ValueError(f'{what}: {key} needs a video clip with sound of its own, not {kind_name}; '
                                     f'remove "{key}"')
                if c.get("mute"):
                    raise ValueError(f'{what}: {key} needs an unmuted video clip with sound of its own; '
                                     f'remove "mute" or remove "{key}"')
                if out["mute"]:
                    raise ValueError(f'{what}: {key} needs a video clip with sound of its own, and '
                                     f'{Path(out["source"]).name} has no audio stream; remove "{key}"')
                if out["speed"] != 1 or out["reverse"]:
                    raise ValueError(f'{what}: {key} needs speed 1 and forward playback; '
                                     f'leave out "speed" and "reverse", or remove "{key}"')
                out[key] = v
        if (parts := _mute_at(c, what)) and out["kind"] == "clip":
            out["mute_at"] = parts
        if out["kind"] not in ("title", "color"):
            out.update(hidden(c, what))
        elif c.get("hide"):
            raise ValueError(f"{what}: hide needs a video or a picture.")
        if smooth.wanted(c, out, fps, what):
            out["smooth"] = True
        if c.get("story") is not None:
            _story_text(c["story"], f"{what}: story")
        if c.get("alternative") is not None:
            _validate_alternative(c["alternative"], f"{what}: alternative", n, fps)
        video.append(out)
    if tl.get("audition") is not None:
        _validate_audition(tl["audition"], tl["video"])
    for k, a in enumerate(tl.get("audio") or [], 1):
        if isinstance(a, dict) and a.get("pin") is not None and a.get("role") == "music":
            raise ValueError(f'audio {k}: pin cannot be used with role "music" (music stays on the output clock): '
                             'use "role": "effect" or leave out "role"')

    def beat_marks() -> tuple[list[Fraction], Fraction]:
        """With "snap", where the music track's beats or bars fall in the output, and half a beat: the most a
        cut moves, so snapping fixes where a cut lands without re-cutting the edit."""
        to = tl.get("snap")
        if not to:
            return [], Fraction(0)
        if to not in ("beats", "bars"):
            raise ValueError(f'snap {to!r}: give "beats" or "bars"')
        a = next((a for a in tl.get("audio") or [] if isinstance(a, dict) and a.get("source")
                  and a.get("pin") is None and a.get("role", "music") == "music"), None)
        if not a:
            raise ValueError('snap: it moves the cuts onto the beats of a music track, and "audio" has none')
        if not keeps_audio_timing(a.get("filters")):
            raise ValueError("snap: the first music track's filters cannot reuse the source beat times. "
                             "Use start, in or speed to place beats, or apply the filters to a new audio file first.")
        from .sound import music
        f = lambda v: Fraction(str(v))
        start = f(num(a.get("start", 0), "the music start", 0))
        cut = f(num(a.get("in", 0), "the music in", 0))
        speed = f(num(a.get("speed", 1), "the music speed", 0.25, 4))
        src_info = info(a["source"], "the music")
        if not src_info["audio"]:
            raise ValueError(f"snap: {Path(src_info['path']).name} has no sound")
        m = music(src_info["path"])
        if not m.get("tempo"):
            raise ValueError(f"snap: could not find a beat tempo in {Path(a['source']).name}")
        got = [start + (f(b) - cut) / speed for b in m[to] if f(b) >= cut]
        if len(got) < 2:
            raise ValueError(f"snap: the music has no {to} to snap to after its {float(cut):g} s")
        return got, f(round(60 / m["tempo"], 4)) / speed / 2

    def roll(c, d, end) -> bool:
        """Move the end (or the start) of a clip d seconds later in the output, if its source has the frames."""
        if c["kind"] in ("clip", "sequence"):
            key, sign = {(True, False): ("out", 1), (False, False): ("in", 1),
                         (True, True): ("in", -1), (False, True): ("out", -1)}[(end, c["reverse"])]
            v = c[key] + sign * float(d * Fraction(str(c["speed"])))
            a, b = (v, c["out"]) if key == "in" else (c["in"], v)
            if not (0 <= v <= c["have"] + 0.02 and b - a >= 0.02):
                return False
            v = round(v, 3)
            if c["kind"] == "sequence":
                first, stop = sequence.source_range({**c, key: v})
                if first >= stop:
                    return False
            c[key] = v
        c["exact"] += d if end else -d
        return True

    # The clear band was measured in source coordinates. A resize
    # or reframing can invalidate it. The usual reservation below the picture still works.
    def same_frame(c):
        info = seen.get(c.get("source"))
        return info and not (c.get("filters") or c.get("stabilize")) and info["width"] * h == info["height"] * w

    above_text = (w > h and not tl.get("filters") and
                  all(item.get("caption_safe") == "lower_third" for item in tl["video"]) and
                  all(map(same_frame, video)))
    from . import follow
    for k, c in sorted(enumerate(video, 1), key=lambda shot: shot[1]["kind"] == "freeze"):  # held frames last, as they go by their shots
        if (j := framed_with(tl, video, k - 1)) is not None:
            shot = video[j]
            c.update({key: shot[key] for key in ("fit", "focus", "background", "auto_window", "auto_surround", "caption_safe", "slide_window", "slide_panels")
                      if key in shot and not (key == "background" and tl["video"][k-1].get(key))})
            if c.get("auto_window") or c.get("slide_window"):
                c["filters"] = ",".join(filter(None, (c["filters"], shot["filters"])))
            if follow.moves(c):
                c["crop_shot"] = shot
            continue
        # with no focus given, a video cropped to a much narrower frame follows its subject
        if above_text:
            c["caption_safe"] = "lower_third"
        if c["fit"] == "auto" or c.get("caption_safe") is True and h > w and (tl["video"][k-1].get("fit") or tl.get("fit")) == "auto":
            # Persist the request, then lower its per-shot choice to the same geometry in previews and exports.
            src = seen.get(c.get("source")) if c["kind"] == "clip" and not split(c) else None
            c.update(_kept_whole(c, tl, (w, h)) or _whole(c, src, (w, h)))
        elif c["fit"] == "blur" and c["kind"] in ("clip", "freeze") and not c.get("filters"):
            # The defocused border should borrow colour from the edges it extends.
            geometry = seen[c["source"]]
            delta = geometry["width"]*h - geometry["height"]*w
            if delta:
                c["blur_edges"] = "vertical" if delta > 0 else "horizontal"
        if c["focus"] == "auto":
            src = seen.get(c.get("source")) if c.get("source") else None
            pic = (src["width"], src["height"]) if src and src["width"] else None
            if pic and c["kind"] == "clip" and c["fit"] == "crop" and c["filters"]:  # the picture the clip's own filters
                try:  # make: after a crop of the agent's to the frame's shape, there is nothing left to follow
                    pic = filtered_size(c["source"], c["filters"], c["in"])
                except ValueError as e:
                    raise ValueError(f"video clip {k}: {e}") from None
            narrow = bool(pic) and (w / h) < 0.8 * (pic[0] / pic[1])
            c["focus"] = "follow" if c["fit"] == "crop" and (c["kind"] == "freeze" or narrow and c["kind"] == "clip") else [0.5, 0.5]
    def _split_room_ok(clip: dict, clip_frames: int, prev_l, next_j, left_tr: int, right_tr: int) -> bool:
        c_len = Fraction(clip_frames, 1) / fps
        c_sound = clip["kind"] == "clip" and not clip["mute"]
        base = min(c_len, Fraction(str(clip["out"])) - Fraction(str(clip["in"]))) if c_sound else c_len
        if prev_l and Fraction(str(prev_l)) >= base - Fraction(right_tr, 1) / fps:
            return False
        if next_j and Fraction(str(next_j)) >= base - Fraction(left_tr, 1) / fps:
            return False
        if prev_l and next_j:
            both = Fraction(str(prev_l)) + Fraction(str(next_j))
            if (both >= base) if c_sound else (both > c_len):
                return False
        return True

    def _snap_splits_ok(idx: int, c_frames: int, nxt_frames: int, t: int, t_next: int, t_next2: int) -> bool:
        c_cur, nxt_cur = video[idx], video[idx + 1]
        prev_l = video[idx - 1].get("l_cut") if idx > 0 else None
        next2_j = video[idx + 2].get("j_cut") if idx + 2 < len(video) else None
        if not (c_cur.get("l_cut") or nxt_cur.get("j_cut") or nxt_cur.get("l_cut") or prev_l or next2_j):
            return True
        tol = Fraction(1, 10**9)
        if l := c_cur.get("l_cut"):
            c_len = Fraction(c_frames, 1) / fps
            if max(Fraction(str(c_cur["out"])), Fraction(str(c_cur["in"])) + c_len) + Fraction(str(l)) > Fraction(str(c_cur["have"])) + tol:
                return False
        if j := nxt_cur.get("j_cut"):
            if Fraction(str(j)) > Fraction(str(nxt_cur["in"])) + tol:
                return False
        if l := nxt_cur.get("l_cut"):
            nxt_len = Fraction(nxt_frames, 1) / fps
            if max(Fraction(str(nxt_cur["out"])), Fraction(str(nxt_cur["in"])) + nxt_len) + Fraction(str(l)) > Fraction(str(nxt_cur["have"])) + tol:
                return False
        return (_split_room_ok(c_cur, c_frames, prev_l, nxt_cur.get("j_cut"), t, t_next)
                and _split_room_ok(nxt_cur, nxt_frames, c_cur.get("l_cut"), next2_j, t_next, t_next2))

    (marks, reach), moved, far = beat_marks(), [], 0
    at = Fraction(0)  # where the clip before ends, exactly: each clip ends on the frame nearest its running time, so
    for n, c in enumerate(video):  # cuts placed on a beat grid stay on it however many clips there are
        t = c["transition"]["frames"] if c["transition"] else 0
        s = at - Fraction(t) / fps
        start = round(at * fps) - t  # a transition takes exactly its t frames from the frame the clip before ends on,
        # as the picture's crossfade does, also when `at` falls on a half frame and rounding would give one more or less
        if marks and n + 1 < len(video):  # a roll edit: the cut moves to the nearest mark, the total stays
            nxt = video[n + 1]
            t_next = nxt["transition"]["frames"] if nxt["transition"] else 0
            t_next2 = video[n + 2]["transition"]["frames"] if n + 2 < len(video) and video[n + 2]["transition"] else 0
            half = Fraction(t_next, 2) / fps
            cut = s + c["exact"] - half  # a transition's middle is where the cut is seen
            m = min(marks, key=lambda x: abs(x - cut))
            d = m - cut
            c_frames_after = max(1, round((s + c["exact"] + d) * fps) - start)
            nxt_start_after = round((s + c["exact"] + d) * fps) - t_next
            nxt_frames_after = max(1, round((s + c["exact"] + nxt["exact"] - Fraction(t_next) / fps) * fps) - nxt_start_after)
            ok = (abs(d) <= reach
                  and c["exact"] + d >= Fraction(t + t_next + 1) / fps
                  and nxt["exact"] - d >= Fraction(t_next + t_next2 + 1) / fps
                  and c_frames_after >= t + t_next + 1
                  and nxt_frames_after >= t_next + t_next2 + 1)
            if ok:
                snap_c = {k: c[k] for k in ("in", "out", "exact") if k in c}
                snap_nxt = {k: nxt[k] for k in ("in", "out", "exact") if k in nxt}
                if roll(c, d, True):
                    if roll(nxt, d, False) and _snap_splits_ok(n, c_frames_after, nxt_frames_after, t, t_next, t_next2):
                        moved.append(d)
                    else:
                        c.update(snap_c)
                        nxt.update(snap_nxt)
                        far += 1
                else:
                    far += 1
            else:
                far += 1
        c.pop("have", None)
        c["start"] = start
        raw_frames = round((s + c["exact"]) * fps) - start
        c["frames"] = max(1, raw_frames)
        if c.get("camera"):  # the clip's frames [a, b) the move takes, as an overlay's box takes its during
            cam = c["camera"]
            a, b = overlay_frames({"start": cam["start"], "end": cam["land"] or cam["start"]}, fps)
            if cam["land"] is None:  # left out: the window lands on the clip's last frame
                b, cam["land"] = c["frames"], round(float(c["frames"] / fps), 3)
            b = min(b, c["frames"])  # a land at the clip's end lands on its last frame, also after a snap moved the end
            cam["frames"] = [min(a, max(0, b - 2)), b]
        end_exact = s + c.pop("exact")
        at = Fraction(c["start"] + 1, 1) / fps if raw_frames < 1 else end_exact
        room = min(video[n - 1]["frames"] - (video[n - 1]["transition"]["frames"] if video[n - 1]["transition"] else 0), c["frames"]) if n else 0
        if t and t >= room:
            raise ValueError(f"video clip {n + 1}: its {t / fps:.2f} s transition needs both clips to be longer than that")
    steadied(video, fps)
    total, secs = video[-1]["start"] + video[-1]["frames"], lambda f: float(f / fps)
    duration = secs(total)

    clip_len = lambda x: Fraction(x["frames"], 1) / fps
    src_len = lambda x: Fraction(str(x["out"])) - Fraction(str(x["in"]))
    sounding = lambda x: x["kind"] == "clip" and not x["mute"]
    for k, c in enumerate(video):
        what = f"video clip {k + 1}"
        if j := c.get("j_cut"):
            if k == 0:
                raise ValueError(f'{what}: j_cut starts sound before the clip, and there is no clip before clip 1; '
                                 'remove "j_cut" or add a clip before it')
            if c["transition"]:
                raise ValueError(f'{what}: j_cut needs a straight cut from video clip {k}, not a '
                                 f'{c["transition"]["type"]} transition; remove "transition" or remove "j_cut"')
            prev = video[k - 1]
            if prev.get("l_cut"):
                raise ValueError(f'{what}: cannot use both "l_cut" on video clip {k} and "j_cut" on {what} at the same cut; '
                                 "keep one")
            if j > c["in"] + 1e-9:
                raise ValueError(f'{what}: j_cut of {j:g} s needs {j:g} s before in {c["in"]:g} s '
                                 f'(only {c["in"]:g} s available); shorten "j_cut" or move "in" later')
            if sounding(prev) and (prev["speed"] != 1 or prev["reverse"]):
                raise ValueError(f'{what}: j_cut trims the end of video clip {k}\'s sound, which needs speed 1 and forward '
                                 f'playback on clip {k} (mute clip {k}, set speed to 1 and reverse to false, or remove "j_cut")')
            prev_base = min(clip_len(prev), src_len(prev)) if sounding(prev) else clip_len(prev)
            prev_tr = Fraction(prev["transition"]["frames"], 1) / fps if prev["transition"] else Fraction(0)
            prev_limit = prev_base - prev_tr
            if Fraction(str(j)) >= prev_limit:
                if prev_tr and Fraction(str(j)) < prev_base:
                    raise ValueError(f'{what}: j_cut of {j:g} s crosses into video clip {k}\'s '
                                     f'{float(prev_tr):.2f} s transition (only {max(0.0, float(prev_limit)):.2f} s free '
                                     f'on clip {k}); shorten "j_cut", shorten the transition, or lengthen clip {k}')
                raise ValueError(f'{what}: j_cut of {j:g} s is not shorter than video clip {k} ({float(prev_base):.2f} s); '
                                 f'shorten "j_cut" or lengthen clip {k}')
        if l := c.get("l_cut"):
            if k + 1 >= len(video):
                raise ValueError(f'{what}: l_cut carries sound into the next clip, and {what} is the last clip; '
                                 'remove "l_cut" or add a clip after it')
            nxt = video[k + 1]
            if nxt["transition"]:
                raise ValueError(f'{what}: l_cut needs a straight cut into video clip {k + 2}, not a '
                                 f'{nxt["transition"]["type"]} transition; remove "transition" or remove "l_cut"')
            if nxt.get("j_cut"):
                raise ValueError(f'{what}: cannot use both "l_cut" on {what} and "j_cut" on video clip {k + 2} at the same cut; '
                                 "keep one")
            have = seen[c["source"]]["duration"]
            played_out = max(Fraction(str(c["out"])), Fraction(str(c["in"])) + clip_len(c))
            if played_out + Fraction(str(l)) > Fraction(str(have)) + Fraction(1, 10**9):
                reach_out = float(played_out + Fraction(str(l)))
                avail_after = max(0.0, float(Fraction(str(have)) - played_out))
                raise ValueError(f'{what}: l_cut of {l:g} s reaches {reach_out:g} s, past the end of '
                                 f'{Path(c["source"]).name} ({have:g} s; {avail_after:.2f} s available after out); '
                                 'shorten "l_cut" or move "out" earlier')
            if sounding(nxt) and (nxt["speed"] != 1 or nxt["reverse"]):
                raise ValueError(f'{what}: l_cut trims the start of video clip {k + 2}\'s sound, which needs speed 1 and forward '
                                 f'playback on clip {k + 2} (mute clip {k + 2}, set speed to 1 and reverse to false, or remove "l_cut")')
            nxt_base = min(clip_len(nxt), src_len(nxt)) if sounding(nxt) else clip_len(nxt)
            nxt2 = video[k + 2] if k + 2 < len(video) else None
            nxt_tr = Fraction(nxt2["transition"]["frames"], 1) / fps if nxt2 and nxt2["transition"] else Fraction(0)
            nxt_limit = nxt_base - nxt_tr
            if Fraction(str(l)) >= nxt_limit:
                if nxt_tr and Fraction(str(l)) < nxt_base:
                    raise ValueError(f'{what}: l_cut of {l:g} s crosses into video clip {k + 3}\'s '
                                     f'{float(nxt_tr):.2f} s transition (only {max(0.0, float(nxt_limit)):.2f} s free '
                                     f'on clip {k + 2}); shorten "l_cut", shorten the transition, or lengthen clip {k + 2}')
                raise ValueError(f'{what}: l_cut of {l:g} s is not shorter than video clip {k + 2} ({float(nxt_base):.2f} s); '
                                 f'shorten "l_cut" or lengthen clip {k + 2}')
        if 0 < k < len(video) - 1 and (prev_l := video[k - 1].get("l_cut")) and (next_j := video[k + 1].get("j_cut")):
            both = Fraction(str(prev_l)) + Fraction(str(next_j))
            if sounding(c):
                limit = min(clip_len(c), src_len(c))
                if both >= limit:
                    raise ValueError(f'{what}: video clip {k}\'s l_cut ({prev_l:g} s) and video clip {k + 2}\'s j_cut '
                                     f'({next_j:g} s) leave no sound on {what} ({float(limit):.2f} s); '
                                     f'shorten one or both, or lengthen clip {k + 1}')
            elif both > clip_len(c):
                raise ValueError(f'{what}: video clip {k}\'s l_cut ({prev_l:g} s) and video clip {k + 2}\'s j_cut '
                                 f'({next_j:g} s) overlap over {what} ({float(clip_len(c)):.2f} s); '
                                 f'shorten one or both, or lengthen clip {k + 1}')

    def span(o, what) -> tuple[float, float]:
        s = num(o.get("start", 0), f"{what} start", 0)
        e = num(o["end"], f"{what} end", 0) if o.get("end") is not None else duration
        if s >= duration:
            raise ValueError(f"{what}: starts at {s:g} s, after the video ends at {duration:.2f} s")
        if e <= s:
            raise ValueError(f"{what}: end {e:g} must come after start {s:g}")
        return s, min(e, duration)

    def box_of(o, what, default) -> list[float]:
        raw = o.get("box", default)
        units = f"{what}: give box [x, y, width, height] as fractions of output width (x, width) and height (y, height)"
        if not isinstance(raw, (list, tuple)) or len(raw) != 4:
            raise ValueError(units)
        box = [num(v, f"{what} box") for v in raw]
        x, y, bw, bh = box
        if not (0 <= x <= 1 and 0 <= y <= 1 and 0 < bw <= 1 and 0 < bh <= 1):
            if 0 <= x < w and 0 <= y < h and 2 <= bw <= w and 2 <= bh <= h:
                converted = [round(value / axis, 6) for value, axis in zip(box, (w, h, w, h))]
                raise ValueError(f'{units}. For pixels on {w}x{h}, use "box": {converted}')
            raise ValueError(units)
        if round(bw * w) < 2 or round(bh * h) < 2:
            raise ValueError(f"{what}: box is too small to draw at {w}x{h}")
        return box

    overlays = []
    for n, o in enumerate(tl.get("overlays") or [], 1):
        what = f"overlay {n}"
        if not isinstance(o, dict):
            raise ValueError(f'{what}: give an object with "text", "waveform", or "source" or "image" with a "box"')
        if "camera" in o:
            raise ValueError(f'{what}: camera is for video clips; an overlay moves with "box": {{"from": [x, y, width, '
                             'height], "to": [x, y, width, height], "during": [start, end]}')
        if "region" in o and ("text" in o or "waveform" in o):
            raise ValueError(f"{what}: region needs a source picture, video or sequence.")
        if "last" in o:
            if "text" not in o or "start" in o or "end" in o:
                raise ValueError(f"{what}: last is for a text overlay without start or end.")
            s, e = max(0, duration - num(o["last"], f"{what} last", 1e-6)), duration
        else:
            s, e = span(o, what)
        out = {"start": s, "end": e, "fade": _fade(o, what),
               "opacity": num(o.get("opacity", 1), f"{what} opacity", 0, 1)}
        if "blend" in o and (o.get("text") or o.get("waveform")):
            raise ValueError(f"{what}: blend applies to image, video and sequence overlays")
        if (o.get("text") or o.get("waveform")) and any(key in o for key in ("above_captions", "loop", "speed")):
            raise ValueError(f"{what}: above_captions, loop and speed apply to image, video and sequence overlays")
        if o.get("style") == "lower-third" and (not isinstance(o.get("text"), str) or not o["text"].strip()):
            raise ValueError(f"{what}: a lower-third needs a name in text.")
        if o.get("text"):
            if "last" in o:
                # The public request exposes absolute times for patching. Keep
                # the authored end anchor on the render record for ripple edits.
                out["end_offset"] = float(o["last"])
            if "style" in o:
                if o["style"] != "lower-third":
                    raise ValueError(f'{what}: text style must be "lower-third".')
                out["style"] = o["style"]
            pos = o.get("position", "bottom-left" if "style" in out else "center")
            if isinstance(pos, str):
                pos = pos.lower().replace("_", "-").replace(" ", "-")
                if pos in ("top-center", "bottom-center", "center-center"):
                    pos = pos.split("-")[0]
            if pos not in TEXT_POSITIONS:
                if not isinstance(pos, (list, tuple)) or len(pos) != 2 \
                        or not all(0 <= num(p, f"{what} position") <= 1 for p in pos):
                    raise ValueError(f"{what}: position needs {', '.join(TEXT_POSITIONS)} or [x, y] from 0 to 1")
                pos = [float(pos[0]), float(pos[1])]
            edge = min(w, h)
            background = o.get("background", "#101926ED" if "style" in out else None)
            out.update(kind="text", text=str(o["text"]).strip(), position=pos,
                       color=_text_colour(o.get("color", "#FFFFFF"), f"{what} color"), bold=bool(o.get("bold", True)),
                       background=_text_colour(background, f"{what} background") if background and
                       str(background).lower() not in ("none", "transparent") else None)
            if "panel" in o:
                from .panels import detect
                view, panel = detect(tl), o["panel"]
                if not view or type(panel) is not int or not 0 <= panel < len(view["slots"]):
                    raise ValueError(f"{what}: panel needs a split screen and a valid panel number from 0.")
                out["panel"] = panel
                out["panel_box"] = tl["overlays"][view["slots"][panel]]["box"]
                edge = min(w * out["panel_box"][2], h * out["panel_box"][3])
            # A fractional label keeps its size relative to its own panel, even
            # when the canvas changes from side by side to top and bottom.
            out["size"] = _text_size(o, what, edge) * (edge / min(w, h))
            # Transparent RGBA is the same as no box. Keep the outline even
            # when an agent spells out the transparent background.
            if out["background"] and len(out["background"]) == 9 and out["background"].endswith("00"):
                out["background"] = None
        elif o.get("waveform"):
            which = "voices" if o["waveform"] is True else o["waveform"]
            if which not in ("voices", "mix"):
                raise ValueError(f'{what}: waveform: give "voices" (the speech alone) or "mix" (all the sound)')
            out.update(kind="waveform", waveform=which, box=box_of(o, what, [0.1, 0.4, 0.8, 0.2]),
                       color=colour(o.get("color", "#FFFFFF"), f"{what} color"))
        elif o.get("source") or o.get("image") or "sequence" in o:
            src = picture(o, what)
            if not src["width"]:
                raise ValueError(f"{what}: {src['path']} has no picture")
            fit = o.get("fit", "contain")
            if fit not in ("contain", "cover", "auto"):
                raise ValueError(f'{what}: fit: give "contain", "cover" or "auto"')
            focus = o.get("focus")
            if focus is not None and not (isinstance(focus, (list, tuple)) and len(focus) == 2
                                          and all(0 <= num(v, f"{what} focus") <= 1 for v in focus)):
                raise ValueError(f"{what}: focus: give the point to crop around as [x, y], each from 0 to 1")
            blend = o.get("blend", "normal")
            if blend not in ("normal", "multiply", "screen", "add"):
                raise ValueError(f'{what}: blend: give "normal", "multiply", "screen" or "add"')
            if o.get("stabilize"):
                raise ValueError(f"{what}: stabilize works on clips of the video track.")
            filters = picture_filters(o, what)
            path = o["box"] if isinstance(o.get("box"), dict) else None
            if path is not None and (set(path) - {"from", "to", "ease", "during"} or "from" not in path or "to" not in path):
                raise ValueError(f'{what}: a moving box is {{"from": [x, y, width, height], "to": [x, y, width, height]}}, '
                                 'with "ease" and "during" if you want them')
            out.update(kind="media", path=src["path"], hdr=src["hdr"], still=src["still"],
                       box=box_of({"box": path["from"]} if path else o, what, [0.6, 0.6, 0.35, 0.35]),
                       fit=fit, filters=filters, blend=blend, alpha=src["alpha"],
                       gain=num(o.get("gain", 0), f"{what} gain", -60, 24), mute=o.get("mute", True) or not src["audio"])
            shaped(o, out, src)
            if fit == "cover" and focus:
                out["focus"] = [float(v) for v in focus]
            if "alpha_decoder" in src:
                out["alpha_decoder"] = src["alpha_decoder"]
            if "link" in src:
                out["link"] = copy.deepcopy(src["link"])
            speed, loop = num(o.get("speed", 1), f"{what} speed", 0.25, 4), bool(o.get("loop"))
            if (loop or speed != 1) and src["still"]:
                raise ValueError(f"{what}: loop and speed apply to video and sequence overlays")
            if (loop or speed != 1) and not out["mute"]:
                raise ValueError(f'{what}: an overlay that loops or changes speed shows its picture only: set "mute": true '
                                 "and put its sound on an audio track, which takes speed and loop too")
            out["in"] = num(o.get("in", 0), f"{what} in", 0, None if src["still"] else src["duration"])
            have = (src["duration"] - out["in"]) / speed  # output seconds the source lasts from its in point
            if "sequence" in src:
                out["sequence"] = src["sequence"]
                begin = sequence.boundary(src["sequence"], out["in"])
                if begin >= src["count"]:
                    raise ValueError(f"{what}: in is past the last sequence frame")
                native = Fraction(src["fps"])
                out["in"] = float(begin / native)
                have = float((src["count"] - begin) / sequence.playback_rate(src["sequence"], speed))
                if not loop:
                    out["end"] = min(out["end"], out["start"] + have)
            if speed != 1:
                out["speed"] = speed
            if loop and have < 1 / fps:
                raise ValueError(f"{what}: in leaves less than a frame of the source to loop")
            if loop and out["end"] - out["start"] > have:
                out["loop"] = True
                if out["in"] and "sequence" not in src:  # ffmpeg's loop filter holds one pass of decoded frames in memory
                    count, _ = loop_pass(src, out["in"])
                    if count > 32767:
                        raise ValueError(f"{what}: a loop from an in point can keep at most 32767 frames. "
                                         "Cut the part to loop into its own file and loop it from its start.")
                    held = count * src["width"] * src["height"] * (2 if src["hdr"] else 1) * (4 if src["alpha"] else 1.5)
                    if held > 2**31:
                        raise ValueError(f"{what}: a loop from in {out['in']:g} s keeps one pass of the video in memory, about "
                                         f"{held / 2**30:.1f} GB here. Cut the part to loop into its own file and loop that "
                                         "from its start")
            if o.get("above_captions"):
                out["above_captions"] = True
            if path:
                to = box_of({"box": path["to"]}, f"{what} box to", None)
                ease = path.get("ease", "linear")
                if ease not in EASES:
                    raise ValueError(f'{what}: box ease: give "linear", "ease_out" or "ease_in_out"')
                during = path.get("during", [out["start"], out["end"]])
                if not isinstance(during, (list, tuple)) or len(during) != 2:
                    raise ValueError(f"{what}: box during: give [start, end] in seconds of the output")
                t0, t1 = (num(t, f"{what} box during", 0) for t in during)
                a, b = overlay_frames({"start": t0, "end": t1}, fps)
                if b - a < 2:
                    raise ValueError(f"{what}: box during [{t0:g}, {t1:g}] must last at least two frames")
                if fit == "cover" and to[2:] != out["box"][2:]:
                    raise ValueError(f"{what}: fit cover keeps one box size: give from and to the same width and height, "
                                     "or use fit contain")
                if to != out["box"]:
                    out["move"] = {"to": to, "ease": ease, "during": [t0, t1]}
            if fit == "auto":
                out["fit"] = "contain"
                if out["box"] == [0, 0, 1, 1] and not (path or src["alpha"] or blend != "normal"):  # it hides the shots
                    kind = "sequence" if "sequence" in src else "clip"  # a still is one frame of a clip
                    end = min(src["duration"], out["in"] + (out["end"] - out["start"]) * speed)
                    out.update(_whole({**out, "kind": kind, "source": src["path"], "out": end}, src, (w, h)))
        else:
            raise ValueError(f"{what}: give \"text\", \"waveform\", or \"source\" or \"image\" with a \"box\"")
        if parts := _mute_at(o, what):
            out["mute_at"] = parts
        if out["kind"] == "media":
            out.update(hidden(o, what))
        elif o.get("hide"):
            raise ValueError(f"{what}: hide needs a video or a picture.")
        if smooth.wanted(o, out, fps, what):
            out["smooth"] = True
        overlays.append(out)

    def resolve_pin(pin, what, cut, speed, src, loop) -> tuple[float, float, float, bool, dict]:
        if not isinstance(pin, dict) or "source" not in pin or "at" not in pin:
            raise ValueError(f'{what}: pin: give {{"source": absolute_path, "at": source_seconds}}, with optional '
                             '"sync" (seconds in this audio file) and "until" (later source seconds)')
        bad = set(pin) - set(PIN_KEYS)
        if bad:
            raise ValueError(f"{what}: pin takes {', '.join(PIN_KEYS)}, not {', '.join(sorted(map(str, bad)))}")
        raw_src = pin["source"]
        if not isinstance(raw_src, str) or not raw_src.strip() or not Path(raw_src).expanduser().is_absolute():
            raise ValueError(f"{what}: pin source: give an absolute path to the pinned video file, not {raw_src!r}")
        pin_source = str(Path(raw_src).expanduser().resolve())
        pin_at = num(pin["at"], f"{what} pin at", 0)
        if pin.get("sync") is not None:
            pin_sync = num(pin["sync"], f"{what} pin sync", 0)
            if pin_sync < cut:
                raise ValueError(f"{what}: pin sync {pin_sync:g} s must be at or after the track's in {cut:g} s "
                                 "(sync counts seconds into this audio file)")
            if pin_sync > src["duration"]:
                raise ValueError(f"{what}: pin sync {pin_sync:g} s is past the end of {Path(src['path']).name} "
                                 f"({src['duration']:g} s)")
        else:
            pin_sync = cut
        if pin.get("until") is not None:
            pin_until = num(pin["until"], f"{what} pin until", 0)
            if pin_until <= pin_at:
                raise ValueError(f"{what}: pin until {pin_until:g} s must come after at {pin_at:g} s "
                                 "(both count seconds in the pinned source)")
        else:
            pin_until = None
        strict = [i for i, c in enumerate(video) if c["kind"] == "clip" and c["source"] == pin_source
                  and ((c["in"] + 1e-6 < pin_at <= c["out"] + 1e-6) if c["reverse"]
                       else (c["in"] - 1e-6 <= pin_at < c["out"] - 1e-6))]
        loose = [i for i, c in enumerate(video) if c["kind"] == "clip" and c["source"] == pin_source
                 and c["in"] - 1e-6 <= pin_at <= c["out"] + 1e-6]
        matches = strict or loose
        raw_in = round(cut, 3)
        src_dur_f = round(float(src["duration"]), 6)
        if not matches:
            anchor = {"clip": None, "source": pin_source, "at": pin_at, "sync": pin_sync, "until": pin_until,
                      "in": raw_in, "duration": src_dur_f, "resolved_at": None, "lost": True,
                      "reason": f"{Path(pin_source).name} at {pin_at:g} s does not play in any clip", "note": None}
            return 0.0, 0.0, raw_in, True, anchor
        clip_i = matches[0]
        c = video[clip_i]
        notes = []
        if len(matches) > 1:
            notes.append(f"source moment {pin_at:g} s plays in {len(matches)} clips "
                         f"(video clips {', '.join(str(i + 1) for i in matches)}); pinned to video clip {clip_i + 1}")
        f = lambda v: Fraction(str(v))
        duration_exact = Fraction(total, 1) / fps
        clip_start = Fraction(c["start"], 1) / fps
        clip_end = Fraction(c["start"] + c["frames"], 1) / fps
        if c["reverse"]:
            # render.graph and sound.mix play [in, in + clip_len * speed] backwards, so `in` lands at clip_end.
            played_end = f(c["in"]) + (clip_end - clip_start) * f(c["speed"])
            at_exact = min(max(f(pin_at), f(c["in"])), played_end)
            t_at = clip_end - (at_exact - f(c["in"])) / f(c["speed"])
        else:
            at_exact = min(max(f(pin_at), f(c["in"])), f(c["out"]))
            t_at = clip_start + (at_exact - f(c["in"])) / f(c["speed"])
        speed_exact, cut_exact, sync_exact, src_dur = f(speed), f(cut), f(pin_sync), f(src["duration"])
        start_exact = t_at - (sync_exact - cut_exact) / speed_exact
        initial_eof = cut_exact >= src_dur
        if start_exact < 0:
            cut_exact = cut_exact + (-start_exact) * speed_exact
            start_exact = Fraction(0)
        if cut_exact >= src_dur:
            reason = (f'track "in" {cut:g} s is at the end of {Path(src["path"]).name} ({src["duration"]:g} s)'
                      if initial_eof else "cue finishes before 0.00 s of the timeline")
            anchor = {"clip": clip_i, "source": pin_source, "at": pin_at, "sync": pin_sync, "until": pin_until,
                      "in": raw_in, "duration": src_dur_f, "resolved_at": round(float(t_at), 6), "lost": True,
                      "reason": reason, "note": "; ".join(notes) or None}
            return 0.0, 0.0, raw_in, True, anchor
        avail_exact = (src_dur - cut_exact) / speed_exact
        if pin_until is not None:
            if c["reverse"] and pin_until <= c["out"] + 1e-6:
                end_exact = min(duration_exact, clip_end)
                notes.append(f"until {pin_until:g} s plays before at {pin_at:g} s on reversed video clip {clip_i + 1}, "
                             f"clamped to clip end {float(clip_end):.2f} s")
            elif not c["reverse"] and pin_until <= c["out"] + 1e-6:
                t_until = clip_start + (f(min(pin_until, c["out"])) - f(c["in"])) / f(c["speed"])
                end_exact = min(duration_exact, t_until)
            else:
                end_exact = min(duration_exact, clip_end)
                notes.append(f"until {pin_until:g} s is outside video clip {clip_i + 1} ({c['in']:g}-{c['out']:g} s), "
                             f"clamped to clip end {float(clip_end):.2f} s")
            if not loop and end_exact > start_exact + avail_exact:
                end_exact = start_exact + avail_exact
                notes.append(f"{Path(src['path']).name} ends at {float(end_exact):.2f} s before until {pin_until:g} s")
        else:
            end_exact = duration_exact if loop else min(duration_exact, start_exact + avail_exact)
        if start_exact >= duration_exact or end_exact <= start_exact:
            reason = (f"resolved start {float(start_exact):.2f} s is at or after the video end {float(duration_exact):.2f} s"
                      if start_exact >= duration_exact
                      else f"resolved span ({float(start_exact):.2f}-{float(end_exact):.2f} s) has no length")
            anchor = {"clip": clip_i, "source": pin_source, "at": pin_at, "sync": pin_sync, "until": pin_until,
                      "in": raw_in, "duration": src_dur_f, "resolved_at": round(float(t_at), 6), "lost": True,
                      "reason": reason, "note": "; ".join(notes) or None}
            return 0.0, 0.0, raw_in, True, anchor
        anchor = {"clip": clip_i, "source": pin_source, "at": pin_at, "sync": pin_sync, "until": pin_until,
                  "in": raw_in, "duration": src_dur_f, "resolved_at": round(float(t_at), 6), "lost": False,
                  "reason": None, "note": "; ".join(notes) if notes else None}
        return round(float(start_exact), 6), round(float(end_exact), 6), round(float(cut_exact), 6), False, anchor

    audio = []
    for n, a in enumerate(tl.get("audio") or [], 1):
        what = f"audio {n}"
        if not isinstance(a, dict) or not a.get("source"):
            raise ValueError(f"{what}: give \"source\", a sound or video file")
        if "region" in a:
            raise ValueError(f"{what}: region is for video clips or picture overlays.")
        src = info(a["source"], what)
        if not src["audio"]:
            raise ValueError(f"{what}: {src['path']} has no sound")
        pin = a.get("pin")
        cut = num(a.get("in", 0), f"{what} in", 0, src["duration"])
        speed = num(a.get("speed", 1), f"{what} speed", 0.25, 4)
        filters = a.get("filters")
        if filters is not None and not isinstance(filters, str):
            raise ValueError(f"{what}: filters must be an ffmpeg audio filter string")
        loop = bool(a.get("loop"))
        duck = a.get("duck")
        if duck:
            duck = {**DUCK, **(duck if isinstance(duck, dict) else {})}
            duck = {k: num(duck[k], f"{what} duck {k}", 0, 40 if k == "by" else 5) for k in DUCK}
        role = a.get("role", "effect" if pin is not None else "music")
        if role not in ("music", "voice", "effect"):
            raise ValueError(f"{what}: role {role!r}: give music, voice or effect")
        if pin is not None:
            if a.get("start") is not None or a.get("end") is not None:
                raise ValueError(f'{what}: do not give "start" or "end" with "pin" (pin places the track from its '
                                 'source moment; use "until" inside "pin" to end it at a later source moment)')
            if role == "music":
                raise ValueError(f'{what}: pin cannot be used with role "music" (music stays on the output clock): '
                                 'use "role": "effect" or leave out "role"')
            s_out, e_out, in_out, lost, anchor = resolve_pin(pin, what, cut, speed, src, loop)
        else:
            s = num(a.get("start", 0), f"{what} start", 0)
            if s >= duration:
                raise ValueError(f"{what}: starts at {s:g} s, after the video ends at {duration:.2f} s")
            have = (src["duration"] - cut) / speed
            e = num(a["end"], f"{what} end", 0) if a.get("end") is not None else (duration if loop else min(duration, s + have))
            if e <= s:
                raise ValueError(f"{what}: end {e:g} must come after start {s:g}")
            e = min(e, duration)
            if not loop and e - s > have + 0.05:
                raise ValueError(f"{what}: {Path(src['path']).name} has {have:.2f} s from its {cut:g} s on, not the {e - s:.2f} s "
                                 "asked for: shorten it, start earlier in the file, or set loop")
            s_out, e_out, in_out = round(s, 3), round(e, 3), round(cut, 3)
        # A detached audio track can be the matching location sound of a
        # muted picture insert. Don't cut it to a beat or duck it as a song.
        if "role" not in a and pin is None and on_screen(
                overlays, {"source": src["path"], "in": in_out, "start": s_out, "end": e_out, "speed": speed, "loop": loop}):
            role = "effect"
        under = num(a["under"], f"{what} under", 0, 60) if a.get("under") is not None else None
        entry = {"source": src["path"], "start": s_out, "end": e_out, "in": in_out, "speed": speed,
                 "gain": num(a.get("gain", 0), f"{what} gain", -60, 24), "under": under, "loop": loop, "role": role,
                 "duck": duck or None, "filters": filters,
                 "fade_in": num(a.get("fade_in", 0), f"{what} fade_in", 0, 30),
                 "fade_out": num(a.get("fade_out", 0), f"{what} fade_out", 0, 30)}
        if parts := _mute_at(a, what):
            entry["mute_at"] = parts
        if pin is not None:
            entry["lost"] = lost
            entry["anchor"] = anchor
        audio.append(entry)
    try:
        followed(video, tl.get("crop_paths") or (), (w, h), fps)
    except (AttributeError, KeyError, TypeError):
        raise ValueError(OWN_PATHS) from None
    hide.share(tl, {"video": video, "overlays": overlays})
    heard = {"video": video, "overlays": overlays, "audio": audio, "duration": duration}
    if has_voice(heard):  # without one, music keeps its own level
        for a, entry in zip(tl.get("audio") or [], audio):
            if entry["role"] == "music" and "gain" not in a and entry["under"] is None:
                entry["under"] = UNDER
    elif k := next((k for k, o in enumerate(overlays, 1) if o.get("waveform") == "voices"), None):
        raise ValueError(f'overlay {k}: waveform "voices": no clip plays its own sound and no audio track has the role '
                         'voice, so there is no voice to draw; give "mix" to draw all the sound')
    if (any(kinetic.reactive(c) for c in video)
            and not any(not a.get("lost") for a in audio)
            and not any(c["kind"] == "clip" and not c["mute"] for c in video)
            and not any(o["kind"] == "media" and not o["mute"] and not o["still"] for o in overlays)):
        raise ValueError('A motion title with "sync":"mix" needs sound. Add an audio source or omit sync.')
    clean = tl.get("voice_clean", False)
    if type(clean) is not bool:
        raise ValueError("Use voice_clean=true for high-pass, denoise, de-ess and compression.")
    if clean and not (any(c["kind"] == "clip" and not c["mute"] for c in video) or talk_on_screen(heard) or
                      any(a["role"] == "voice" and not a.get("lost") for a in audio)):
        raise ValueError("voice_clean needs clip sound or a voice track. Remove mute or add narration.")
    loud = tl.get("loudness", -16. if clean else LOUDNESS)
    if tl.get("codec", "h264") not in ("h264", "h265", "hevc", "copy"):
        raise ValueError("Use codec h264, hevc or copy.")
    text = {"captions": tl.get("captions"), "caption_style": caption_style(tl.get("caption_style"), (w, h)),
            "subtitles": subtitles(tl.get("subtitles"), duration)}
    if tl.get("auto_panels"):
        from .panels import caption_band
        if band := caption_band(tl):
            text["caption_band"] = band
    if text["captions"] is None and "caption_words" not in tl and by_word({**text, "captions": False}):
        text["captions"] = False  # the effect is for the lines the edit gives
    if by_word(text):
        for (a, _, first), (b, _, second) in zip(text["subtitles"], text["subtitles"][1:]):
            if a == b:
                raise ValueError(f"A word effect shows one line at a time. “{first[:30]}” and “{second[:30]}” both start at "
                                 f"{a:g} s. Join them with a line break or give them different times.")
    return {**({"codec": "hevc"} if tl.get("codec") in ("hevc", "h265") else {}), "size": [w, h], "fps": f"{fps.numerator}/{fps.denominator}" if fps.denominator != 1 else str(fps.numerator),
            "frames": total, "duration": round(duration, 4), "video": video, "overlays": overlays, "audio": audio,
            **text,
            **({"caption_words": caption_presets.validate(tl["caption_words"], duration)} if "caption_words" in tl else {}),
            "caption_file": caption_file(tl.get("caption_file"), (w, h), duration), "purpose": tl.get("purpose"),
            **({"voice_clean": True} if clean else {}),
            **({"subtitle_tracks": subtitle_tracks.placed(tl["subtitle_tracks"], {
                "video": video, "overlays": overlays, "audio": audio, "fps": str(fps), "duration": duration})}
               if tl.get("subtitle_tracks") else {}),
            "loudness": None if loud in (None, False) else num(loud, "loudness", -40, -5),
            "fade_in": num(tl.get("fade_in", 0), "fade_in", 0, 10), "fade_out": num(tl.get("fade_out", 0), "fade_out", 0, 10),
            "filters": tl.get("filters"), "snap": {"to": tl["snap"], "moved": [round(float(d), 3) for d in moved], "far": far} if marks else None}


def on_screen(overlays: list, a: dict) -> bool:
    """Whether a track plays the sound of a picture that is on screen, muted, at the same time."""
    return not a["loop"] and any(
        o["kind"] == "media" and not o["still"] and o["mute"] and not o.get("loop") and o["path"] == a["source"]
        and abs(o.get("speed", 1) - a["speed"]) < 1e-6 and all(abs(o[key] - a[key]) < .001 for key in ("in", "start", "end"))
        for o in overlays)


def talk_on_screen(n: dict) -> list:
    """The pictures and tracks that speak when no clip plays its own sound and there is no narration, as in a split
    screen. Their sound fills at least half of the video. A cutaway's moment of location sound is no voice."""
    if any(c["kind"] == "clip" and not c["mute"] for c in n["video"]) or \
            any(a["role"] == "voice" and not a.get("lost") for a in n["audio"]):
        return []
    found = [o for o in n["overlays"] if o["kind"] == "media" and not o["still"] and not o["mute"]] \
        + [a for a in n["audio"] if a["role"] == "effect" and not a.get("lost") and on_screen(n["overlays"], a)]
    return found if sum(x["end"] - x["start"] for x in found) >= n["duration"] / 2 else []


def has_voice(n: dict) -> bool:
    """Whether a voice plays, for music to sit under: a clip's own sound, narration or a talk on screen."""
    return any(c["kind"] == "clip" and not c["mute"] for c in n["video"]) \
        or any(a["role"] == "voice" for a in n["audio"]) or bool(talk_on_screen(n))


def by_word(n: dict) -> bool:
    """Whether a word effect plays on the written lines, which are then drawn word by word (captioning.caption_cues)."""
    return bool(n.get("subtitles") and n.get("captions") is False
                and (n.get("caption_style") or {}).get("preset") in caption_presets.BY_WORD)


def rate(n: dict) -> Fraction:
    return Fraction(n["fps"])


def overlay_fades(o):
    """The two handles of a layer, in output seconds. Older saves have one symmetric fade."""
    fade = o.get("fade", 0)
    return tuple(fade) if isinstance(fade, (list, tuple)) else (fade, fade)


def _fade(o, what):
    pair = overlay_fades(o)
    if len(pair) != 2:
        raise ValueError(f"{what} fade needs seconds or [in, out] in seconds.")
    a, b = (num(sec, f"{what} fade", 0, 5) for sec in pair)
    return a if a == b else [a, b]


def overlay_frames(o: dict, fps: Fraction) -> tuple[int, int]:
    """The output frames whose timestamps fall in the overlay's half-open interval. A frame's time rounded to milliseconds,
    as Studio and framx's answers give it, still names that frame."""
    def boundary(seconds):
        ticks = Fraction(str(seconds)) * fps
        nearest = round(ticks)
        return nearest if abs(ticks - nearest) < fps * Fraction(6, 10000) else math.ceil(ticks)
    return boundary(o["start"]), boundary(o["end"])


def box_at(o: dict, frame: int, fps: Fraction) -> list[float]:
    """An overlay's box at an output frame. A moving box is its box up to the move's first frame and its `to` from
    the move's last frame on, eased in between."""
    move = o.get("move")
    if not move:
        return o["box"]
    a, b = overlay_frames({"start": move["during"][0], "end": move["during"][1]}, fps)
    e = eased(min(1.0, max(0.0, (frame - a) / (b - 1 - a))), move["ease"])
    return [(1 - e) * f + e * t for f, t in zip(o["box"], move["to"])]


def times(n: dict) -> list[tuple[float, float]]:
    """Where each video clip plays in the output, in seconds."""
    f = rate(n)
    return [(float(c["start"] / f), float((c["start"] + c["frames"]) / f)) for c in n["video"]]


def continuous_track(n, *, allow_fades=False):
    """A single unbroken soundtrack with no camera sound or other audible layers."""
    if (len(n["audio"]) != 1 or n.get("fade_in") or n.get("fade_out")
            or any(c["kind"] == "clip" and not c["mute"] for c in n["video"])
            or any(o["kind"] == "media" and not o["still"] and not o["mute"] for o in n["overlays"])):
        return None
    track = n["audio"][0]
    if (track["speed"] == 1 and abs(track["end"] - n["duration"]) < .001
            and (allow_fades or not (track.get("fade_in") or track.get("fade_out")))
            and not any(track.get(k) for k in ("start", "lost", "anchor", "loop", "filters", "duck", "under"))):
        return track
    return None


def sound_runs(n: dict) -> list[list[int]]:
    """The video clips as runs whose sound plays straight on: a clip joins the run before it when it picks up the
    same file where that one stopped, at the same speed and gain, with its sound on, not reversed and with no
    transition, as when one passage is split to frame each part. A run's sound is mixed as one stretch, so the
    seams inside it are no cuts, whatever the picture does. Each run is a list of clip indexes, in order."""
    runs: list[list[int]] = []
    video = n["video"]
    for k, c in enumerate(video):
        p = video[k - 1] if k else None
        if p is not None and p["kind"] == c["kind"] == "clip" and not c["transition"] and c["source"] == p["source"] \
                and c["speed"] == p["speed"] and c["gain"] == p["gain"] and not (c["mute"] or p["mute"]) \
                and not (c["reverse"] or p["reverse"]) and abs(c["in"] - p["out"]) < 0.002 \
                and not (p.get("l_cut") or c.get("j_cut")):
            runs[-1].append(k)
        else:
            runs.append([k])
    return runs


def muted(n: dict, run: list[int]) -> list[list[float]]:
    """The silenced stretches of a run of clips in seconds of its file. Each clip's own count only while it plays."""
    rows = []
    for k in run:
        c = n["video"][k]
        first, last = -math.inf if k == run[0] else c["in"], math.inf if k == run[-1] else c["out"]
        rows += [[max(a, first), min(b, last)] for a, b in c.get("mute_at", ()) if a < last and b > first]
    return union(rows, BLIP)


class Heard(NamedTuple):
    """A recording as the movie plays it: from `first` to `last` in its file, from `start` to `end` in the movie."""
    track: str
    i: int
    start: float
    end: float
    first: float
    last: float
    speed: float = 1
    reverse: bool = False

    # A shot lasts whole frames, so `last` is only near its `end`. Reversed, it runs back to `first`, which is at its `end`.
    def source(self, t: float) -> float:
        """The moment of the file heard at an output time."""
        if t <= self.start or t >= self.end:
            return self.last if (t >= self.end) != self.reverse else self.first
        return min(self.last, self.first + (self.end - t if self.reverse else t - self.start) * self.speed)

    def output(self, t: float) -> float:
        """When a moment of the file is heard."""
        if t <= self.first + .002 or t >= self.last - .002:
            return self.end if (t >= self.last - .002) != self.reverse else self.start
        far = min(self.end - self.start, (t - self.first) / self.speed)
        return self.end - far if self.reverse else self.start + far


def heard(n: dict) -> list[Heard]:
    """Every clip, layer and sound that is heard, apart from loops."""
    rows, video, shown = [], n["video"], times(n)
    for run in sound_runs(n):
        c = video[run[0]]
        if c["kind"] != "clip" or c["mute"]:
            continue
        # Across a J or L cut one sound gives way to the other. Inside a run the sound plays straight on.
        before, after = video[run[0] - 1] if run[0] else {}, video[run[-1] + 1] if run[-1] + 1 < len(video) else {}
        lead, tail = c.get("j_cut") or -before.get("l_cut", 0), video[run[-1]].get("l_cut") or -after.get("j_cut", 0)
        start, zero = shown[run[0]][0], c["in"]
        edges = [(start - lead, zero - lead), *((start + (video[k]["in"] - zero) / c["speed"], video[k]["in"]) for k in run[1:]),
                 (shown[run[-1]][1] + tail, video[run[-1]]["out"] + tail)]
        rows += [Heard("video", k, at, until, first, last, c["speed"], c["reverse"])
                 for k, (at, first), (until, last) in zip(run, edges, edges[1:])]
    for track in ("overlays", "audio"):
        for i, item in enumerate(n[track]):
            if not (item.get("lost") or item["loop"]) if track == "audio" else item["kind"] == "media" and not (item["mute"] or item["still"]):
                speed = item.get("speed", 1)
                rows.append(Heard(track, i, item["start"], item["end"], item["in"],
                                  item["in"] + (item["end"] - item["start"]) * speed, speed))
    return rows


def silenced(n: dict) -> list[list[float]]:
    """Where mute_at silences part of a recording, in output seconds."""
    spans = [sorted(min(n["duration"], h.output(t)) for t in part) for h in heard(n) for part in n[h.track][h.i].get("mute_at", ())]
    return union(span for span in spans if span[0] < span[1])


def split(c: dict) -> bool:
    """Whether a clip gives two focus points, [[x, y], [x, y]]: two crops of its picture."""
    f = c.get("focus")
    return isinstance(f, (list, tuple)) and len(f) == 2 and all(isinstance(p, (list, tuple)) for p in f)


def halves(size) -> tuple[str, str]:
    """Where a split's two crops go, the first point's first: stacked in a tall or square frame, side by side in a
    wide one."""
    return ("top", "bottom") if size[1] >= size[0] else ("left", "right")


def layout(c: dict, size) -> str:
    """How a picture clip fills the frame when it is not one crop that fills it: two crops, or the whole picture on
    its background."""
    if c["kind"] not in ("clip", "freeze", "image", "sequence"):
        return ""
    if split(c):
        return ", split: " + ", ".join(f"{part} around [{x:.2f}, {y:.2f}]" for part, (x, y) in zip(halves(size), c["focus"]))
    bg = c.get("background") or "#000000"
    if c.get("slide_window"):
        return ", slide margins trimmed above captions"
    if c.get("auto_window"):
        return ", plain edges extended to fit"
    on = "a blurred copy of itself" if c["fit"] == "blur" or bg == "blur" else bg if bg.startswith("#") else Path(bg).name
    return f", the whole picture on {on}" if c["fit"] in ("pad", "blur") else ""


def seamless(n: dict) -> set[int]:
    """The clips that play on from the clip before without a visible change: the same file, picked up where
    it stopped, at the same speed and framing, with no transition. The cut before such a clip is not seen. Two clips
    with a camera frame alike when the window the first ends on is the one the second starts on, and two with a zoom
    when the second goes on from there."""
    f, out = float(rate(n)), set()
    same = ("source", "speed", "reverse", "fit", "focus", "background", "look", "stabilize", "filters")
    for k in range(1, len(n["video"])):
        a, b = n["video"][k - 1], n["video"][k]
        framed = not (a.get("camera") or b.get("camera")) or (bool(a.get("camera") and b.get("camera")) and all(
            abs(x - y) < 1e-6 for x, y in zip(camera_at(a, a["frames"] - 1), camera_at(b, 0))))
        (z0, z1), (z2, _) = (c.get("zoom") or (1, 1) for c in (a, b))
        framed = framed and a.get("hide") == b.get("hide") and abs(z2 - z1) <= 1.5 * abs(z1 - z0) / max(1, a["frames"] - 1) + 1e-6
        if a["kind"] == b["kind"] == "clip" and not b["transition"] and all(a.get(x) == b.get(x) for x in same) and framed \
                and plays_on(a, b, f):
            out.add(k)
    return out


def cuts_of(n: dict) -> tuple[str, list] | None:
    """The source and cut list when the timeline is parts of one video at normal speed, else None."""
    clips = [c for c in n["video"] if c["kind"] != "title"]
    if not clips or any(c["kind"] != "clip" or c["speed"] != 1 or c["reverse"] for c in clips) \
            or len({c["source"] for c in clips}) != 1:
        return None
    return clips[0]["source"], [[c["in"], c["out"]] for c in clips]


def name_of(c: dict) -> str:
    """A video clip in a few words."""
    name = lambda p: Path(p).name
    if c["kind"] in ("clip", "sequence"):
        return f"{name(c['source'])} [{round(c['in'], 3):g}-{round(c['out'], 3):g}]" + (f" at {c['speed']:g}x" if c["speed"] != 1 else "") \
            + (" reversed" if c["reverse"] else "")
    if c["kind"] == "freeze":
        return f"{name(c['source'])} held at {c['at']:g}"
    if c["kind"] == "image":
        return name(c["image"])
    if c["kind"] == "title":
        return "title: " + " / ".join(c["title"])
    return f"colour {c['color']}"


def _muted_text(item):
    return f", silent at {', '.join(f'{a:g}-{b:g}' for a, b in item['mute_at'])} s of its file" if item.get("mute_at") else ""


def describe(n: dict) -> str:
    """What the timeline plays, clip by clip, with output times."""
    name = lambda p: Path(p).name
    lines = [f"{n['duration']:.2f} s, {n['size'][0]}x{n['size'][1]} at {float(rate(n)):g} fps: {len(n['video'])} video clips, "
             f"{len(n['overlays'])} overlays, {len(n['audio'])} audio tracks"]
    for k, (c, (s, e)) in enumerate(zip(n["video"], times(n)), 1):
        what = name_of(c) + ((", muted" if c["mute"] else f", {c['gain']:+g} dB" if c["gain"] else "") if c["kind"] == "clip" else "") \
            + _muted_text(c) + layout(c, n["size"]) + hide.as_text(c) + (", smooth motion" if c.get("smooth") else "")
        tr = f", {c['transition']['type']} {c['transition']['frames'] / float(rate(n)):.2f} s from clip {k - 1}" if c["transition"] else ""
        split_cut = "".join(f", {label} {c[key]:.2f} s" for key, label in (("j_cut", "J-cut"), ("l_cut", "L-cut")) if c.get(key))
        lines.append(f"  {k}. {s:.2f}-{e:.2f} {what}{tr}{split_cut}")
    for k, o in enumerate(n["overlays"], 1):
        what = f'text "{o["text"]}"' if o["kind"] == "text" else f"waveform of the {o['waveform']} in box {o['box']}" \
            if o["kind"] == "waveform" else f"{name(o['path'])} in box {o['box']}"
        if o.get("move"):
            m = o["move"]
            what += f", moving to box {m['to']} {m['during'][0]:.2f}-{m['during'][1]:.2f} ({m['ease'].replace('_', ' ')})"
        if o.get("blend", "normal") != "normal":
            what += f", {o['blend']} blend"
        what += "".join(x for x in (f", {o['speed']:g}x speed" if o.get("speed") else "", ", looped" if o.get("loop") else "",
                                    ", above the captions" if o.get("above_captions") else "", hide.as_text(o),
                                    ", smooth motion" if o.get("smooth") else ""))
        lines.append(f"  overlay {k}. {o['start']:.2f}-{o['end']:.2f} {what}")
    if n.get("subtitle_tracks"):
        lines.append("  " + subtitle_tracks.as_text(subtitle_tracks.summary(n["subtitle_tracks"])))
    own = n.get("caption_file")
    if own:
        lines.append(f"  {name(own['path'])}: Caption lines {len(own['captions'])}, compared with the speech; lines in "
                     f"other styles {len(own['other'])}, drawn only")
    for k, a in enumerate(n["audio"], 1):
        anchor = a.get("anchor")
        if anchor and a.get("lost"):
            why = (f"moment {anchor['at']:.2f} s of {name(anchor['source'])} is not in the cut"
                   if anchor.get("clip") is None
                   else f"moment {anchor['at']:.2f} s of {name(anchor['source'])}: {anchor['reason']}")
            if anchor.get("note"):
                why += f"; {anchor['note']}"
            lines.append(f"  audio {k}. {name(a['source'])} ({a['role']}), lost ({why})")
            continue
        extra = ([f"{a['under']:g} dB under the voices"] if a["under"] is not None else []) \
            + ([f"{a['gain']:+g} dB"] if a["gain"] or a["under"] is None else []) + ([f"fade in {a['fade_in']:g} s"] if a["fade_in"] else []) \
            + ([f"fade out {a['fade_out']:g} s"] if a["fade_out"] else []) + (["looped"] if a["loop"] else []) \
            + ([f"{a['duck']['by']:g} dB louder between them" if a["under"] is not None else f"ducks {a['duck']['by']:g} dB under voices"]
               if a["duck"] else [])
        if anchor:
            pin_info = f"pinned to video clip {anchor['clip'] + 1} at {anchor['at']:.2f} s of {name(anchor['source'])}"
            if anchor.get("resolved_at") is not None and abs(anchor["resolved_at"] - a["start"]) > 1e-4:
                pin_info += f" (sync at {anchor['resolved_at']:.2f} s)"
            if anchor.get("note"):
                pin_info += f"; {anchor['note']}"
            extra.append(pin_info)
        lines.append(f"  audio {k}. {a['start']:.2f}-{a['end']:.2f} {name(a['source'])} from its {a['in']:g} s ({a['role']}), "
                     + ", ".join(extra) + _muted_text(a))
    runs, k = [], 1
    hidden = seamless(n)
    while k < len(n["video"]):
        if k in hidden:
            j = k
            while j + 1 in hidden:
                j += 1
            runs.append((k, j))
            k = j + 1
        else:
            k += 1
    for a, b in runs:
        lines.append(f"  clips {a}-{b + 1} play on in {name(n['video'][a]['source'])} without a break, so the "
                     f"{'cut' if a == b else f'{b - a + 1} cuts'} between them {'is' if a == b else 'are'} not seen")
    if n.get("snap"):
        moved = n["snap"]["moved"]
        lines.append(f"  {len(moved)} cuts snapped to the {n['snap']['to']} of the music"
                     + (f", moved {min(moved):+.3f} to {max(moved):+.3f} s" if moved else "")
                     + (f"; {n['snap']['far']} stayed where they were (more than half a beat from one, or no frames to spare)"
                        if n["snap"]["far"] else ""))
    return "\n".join(lines)


def change_window(n: dict, k: int) -> list[int]:
    """Output frame range [start, end) affected when video clip k (0-based) changes, extended forward across
    any immediately following run of blurred title cards (which draw clip k's last frame)."""
    video = n["video"]
    if type(k) is not int or not 0 <= k < len(video):
        raise ValueError(f"clip index {k!r} is out of range (0 to {len(video) - 1})")
    end_i = k
    while end_i + 1 < len(video) and video[end_i + 1]["kind"] == "title" and video[end_i + 1]["background"] == "blur":
        end_i += 1
    return [max(0, video[k]["start"]), min(n["frames"], video[end_i]["start"] + video[end_i]["frames"])]


def neighbour_window(n: dict, k: int) -> list[int]:
    """Output frame range [prev_start, next_end) for previewing video clip k (0-based) between its neighbours,
    clamped to the film and extended forward across any run of blurred title cards immediately following clip k."""
    video = n["video"]
    if type(k) is not int or not 0 <= k < len(video):
        raise ValueError(f"clip index {k!r} is out of range (0 to {len(video) - 1})")
    end_i = k
    while end_i + 1 < len(video) and video[end_i + 1]["kind"] == "title" and video[end_i + 1]["background"] == "blur":
        end_i += 1
    left_i = max(0, k - 1)
    right_i = min(len(video) - 1, end_i + 1)
    return [max(0, video[left_i]["start"]), min(n["frames"], video[right_i]["start"] + video[right_i]["frames"])]


def _slot_exact(raw_clip: dict) -> Fraction:
    """Exact pre-snap duration of a raw video clip, matching normalize's exact Fraction arithmetic."""
    if "sequence" in raw_clip:
        seq = sequence.inspect(raw_clip["sequence"])
        native = Fraction(seq["fps"])
        a = float(raw_clip.get("in", 0))
        b = float(raw_clip["out"]) if "out" in raw_clip else float(Fraction(seq["count"], 1) / native)
        speed = float(raw_clip.get("speed", 1))
        return (sequence.boundary(seq, b) - sequence.boundary(seq, a)) / native / Fraction(str(speed))
    if raw_clip.get("source"):
        if "at" in raw_clip:
            return Fraction(str(float(raw_clip.get("duration", 2))))
        a = float(raw_clip.get("in", 0))
        if "out" in raw_clip:
            b = float(raw_clip["out"])
        else:
            b = float(probe(str(Path(raw_clip["source"]).expanduser().resolve()))["duration"])
        speed = float(raw_clip.get("speed", 1))
        return Fraction(str((b - a) / speed))
    if raw_clip.get("image"):
        return Fraction(str(float(raw_clip.get("duration", 3))))
    if raw_clip.get("title"):
        return Fraction(str(float(raw_clip.get("duration", 2.5))))
    return Fraction(str(float(raw_clip.get("duration", 1))))


def _clamp_camera(cam: dict, slot_exact: Fraction, fps: Fraction, what: str) -> dict:
    """Clamp an alternative clip's camera start and land to fit inside `slot_exact` seconds."""
    slot_s = float(slot_exact)
    a0, b0 = overlay_frames({"start": 0.0, "end": slot_s}, fps)
    if b0 - a0 < 2:
        raise ValueError(
            f"{what}: camera move needs a slot of at least two frames ({2 / float(fps):.3f} s at "
            f"{float(fps):g} fps), and this slot plays {slot_s:.3f} s"
        )
    orig_land = float(cam["land"]) if cam.get("land") is not None else None
    orig_start = float(cam["start"]) if cam.get("start") is not None else 0.0
    land = min(orig_land, slot_s) if orig_land is not None else None
    eff_land = land if land is not None else slot_s
    start = orig_start
    a, b = overlay_frames({"start": start, "end": eff_land}, fps)
    if start >= slot_s or start >= eff_land or b - a < 2:
        b_end = overlay_frames({"start": 0.0, "end": eff_land}, fps)[1]
        if b_end < 2:
            land = slot_s
            eff_land = slot_s
            b_end = b0
        max_start_f = Fraction(max(0, b_end - 2), 1) / fps
        cand = math.floor(float(max_start_f) * 1000) / 1000
        ca, cb = overlay_frames({"start": cand, "end": eff_land}, fps)
        start = cand if cand < eff_land and cb - ca >= 2 else max(0.0, float(max_start_f))
    out_cam = dict(cam)
    if land is not None and land != orig_land:
        r3 = round(land, 3)
        ra, rb = overlay_frames({"start": start, "end": r3}, fps) if r3 > start else (0, 0)
        out_cam["land"] = r3 if r3 <= slot_s + 1e-9 and r3 > start and rb - ra >= 2 else round(land, 6)
    if start != orig_start:
        out_cam["start"] = start
    return out_cam


def _seq_out_for_stop(seq: dict, stop: int, native: Fraction, alt_in: float) -> float:
    """Emit a sequence out timestamp whose sequence.boundary equals `stop` without rounding up."""
    exact_f = Fraction(stop, 1) / native
    src_dur_f = Fraction(seq["count"], 1) / native
    r6 = round(float(exact_f), 6)
    if r6 > alt_in and Fraction(str(r6)) <= src_dur_f + Fraction(1, 10**9) and sequence.boundary(seq, r6) == stop:
        return r6
    floored = float(Fraction(math.floor(exact_f * 10**6), 10**6))
    if floored > alt_in and sequence.boundary(seq, floored) == stop:
        return floored
    raw = float(exact_f)
    if raw > alt_in and sequence.boundary(seq, raw) == stop:
        return raw
    return math.nextafter(raw, -math.inf)


def _sequence_stops(seq: dict, begin: int, max_stop: int, alt_speed_f: Fraction, slot_exact: Fraction,
                    fps: Fraction, slot_frames: int | None, *, exact_start: bool) -> list[int]:
    """Integer sequence stop frames in (begin, max_stop] that can match the slot's frame count."""
    native = Fraction(seq["fps"])
    need_src = slot_exact * alt_speed_f
    exact_stop = begin + need_src * native
    raw_cands = [s for s in dict.fromkeys((math.floor(exact_stop), math.ceil(exact_stop))) if begin < s <= max_stop]
    standalone = max(1, round(slot_exact * fps))
    allowed = {slot_frames} if (exact_start and slot_frames is not None) else (
        {standalone, slot_frames} if slot_frames is not None else {standalone}
    )
    matching = [
        s for s in raw_cands
        if max(1, round((Fraction(s - begin, 1) / native / alt_speed_f) * fps)) in allowed
    ]
    matching.sort(key=lambda s: abs(Fraction(s - begin, 1) / native / alt_speed_f - slot_exact))
    return matching


def _shortfall_conflict(k: int, name: str, slot_exact: Fraction, alt_s: float, alt_speed: float,
                        h_before: float, h_after: float) -> DurationConflict:
    slot_s = float(slot_exact)
    short_by = max(0.0, slot_s - alt_s)
    handles = [round(h_before, 3), round(h_after, 3)]
    need_part = f"needs {short_by * alt_speed:.2f} s more source at {alt_speed:g}x; " if alt_speed != 1.0 else ""
    return DurationConflict(
        f"video clip {k + 1}: alternative runs {alt_s:.2f} s, shorter than the {slot_s:.2f} s slot by "
        f"{short_by:.2f} s ({need_part}source handles in {name}: {h_before:.2f} s before in, "
        f"{h_after:.2f} s after out): extend the alternative's in/out or pick a longer shot",
        clip=k + 1, slot_s=round(slot_s, 4), alternative_s=round(alt_s, 4),
        short_by_s=round(short_by, 4), handles_s=handles,
    )


def _fit_alternative(alt_raw: dict, slot_exact: Fraction, k: int, fps: Fraction, *,
                     slot_frames: int | None = None, exact_start: bool = False) -> tuple[dict, bool, float | None, list[dict]]:
    """Fit an alternative clip to `slot_exact` seconds.
    Returns (fitted_clip, has_audio, source_duration, fallback_patches)."""
    fitted = copy.deepcopy(alt_raw)
    what = f"video clip {k + 1}: alternative"
    slot_s = float(slot_exact)

    if "at" in fitted or "image" in fitted or "title" in fitted or "color" in fitted or "colour" in fitted:
        dur = round(slot_s, 6)
        if "title" in fitted:
            lo, hi, kind_name = 0.5, 60.0, "a title card"
        elif "at" in fitted:
            lo, hi, kind_name = 0.04, 600.0, "a held frame"
        elif "image" in fitted:
            lo, hi, kind_name = 0.04, 600.0, "an image"
        else:
            lo, hi, kind_name = 0.04, 600.0, "a colour clip"
        if not (lo <= dur <= hi and lo <= slot_s <= hi):
            raise ValueError(
                f"{what}: {kind_name} lasts {lo:g} to {hi:g} s, so it cannot fill this {slot_s:.2f} s slot"
            )
        if "at" in fitted:
            src_path = str(Path(fitted["source"]).expanduser().resolve())
            if not Path(src_path).is_file():
                raise ValueError(f"{what}: {src_path}: no such file")
            src_info = probe(src_path)
            if not src_info["width"]:
                raise ValueError(f'{what}: {src_path} has no picture; put sound under "audio"')
            at_val = float(fitted["at"])
            src_dur = float(src_info["duration"])
            if at_val > src_dur:
                raise ValueError(f"{what} at: {at_val:g} is outside 0 to {src_dur:g}")
        elif "image" in fitted:
            img_path = str(Path(fitted["image"]).expanduser().resolve())
            if not Path(img_path).is_file():
                raise ValueError(f"{what}: {img_path}: no such file")
            img_info = probe(img_path)
            if not img_info["width"]:
                raise ValueError(f"{what}: {img_path} has no picture")
        fitted["duration"] = dur
        if fitted.get("camera") is not None:
            fitted["camera"] = _clamp_camera(fitted["camera"], slot_exact, fps, what)
        fallbacks = [{"duration": slot_s}] if slot_s != dur else []
        return fitted, False, None, fallbacks

    if "sequence" in fitted:
        seq = sequence.inspect(fitted["sequence"])
        native = Fraction(seq["fps"])
        src_dur_f = Fraction(seq["count"], 1) / native
        alt_in = float(fitted.get("in", 0))
        alt_out = float(fitted["out"]) if "out" in fitted else float(src_dur_f)
        alt_speed = float(fitted.get("speed", 1))
        if Fraction(str(alt_in)) >= src_dur_f:
            raise ValueError(f"{what}: in {alt_in:g} is at or past the end of {Path(seq['pattern']).name}, "
                             f"which runs {float(src_dur_f):g} s")
        if Fraction(str(alt_out)) > src_dur_f + Fraction(1, 10**9):
            raise ValueError(f"{what}: out {alt_out:g} is past the end of {Path(seq['pattern']).name}, "
                             f"which runs {float(src_dur_f):g} s")
        begin = sequence.boundary(seq, alt_in)
        max_stop = sequence.boundary(seq, alt_out)
        if begin >= max_stop:
            raise ValueError(f"{what}: no sequence frames between in {alt_in:g} and out {alt_out:g}")
        alt_speed_f = Fraction(str(alt_speed))
        need_src = slot_exact * alt_speed_f
        have_src = Fraction(max_stop - begin, 1) / native
        target_frames = slot_frames if slot_frames is not None else max(1, round(slot_exact * fps))
        max_frames = max(1, round((have_src / alt_speed_f) * fps))
        if have_src + Fraction(1, 10**6) < need_src and max_frames < target_frames:
            alt_s = float(have_src / alt_speed_f)
            h_before = max(0.0, float(Fraction(begin, 1) / native))
            h_after = max(0.0, float(Fraction(seq["count"] - max_stop, 1) / native))
            raise _shortfall_conflict(k, Path(seq["pattern"]).name, slot_exact, alt_s, alt_speed, h_before, h_after)
        matching = _sequence_stops(seq, begin, max_stop, alt_speed_f, slot_exact, fps, slot_frames,
                                   exact_start=exact_start)
        if not matching:
            exact_stop = begin + need_src * native
            lo_s = max(begin + 1, min(max_stop, math.floor(exact_stop)))
            hi_s = max(begin + 1, min(max_stop, math.ceil(exact_stop)))
            lo_f = max(1, round((Fraction(lo_s - begin, 1) / native / alt_speed_f) * fps))
            hi_f = max(1, round((Fraction(hi_s - begin, 1) / native / alt_speed_f) * fps))
            raise ValueError(
                f"{what}: sequence at {seq['fps']} fps cannot match the {slot_s:.2f} s ({target_frames}-frame) slot "
                f"at {alt_speed:g}x ({lo_s - begin} frames give {lo_f} output frames, "
                f"{hi_s - begin} frames give {hi_f}); change speed or use a matching frame rate"
            )
        chosen = matching[0]
        if "in" in alt_raw or alt_in != 0:
            fitted["in"] = alt_raw.get("in", alt_in)
        fitted["out"] = _seq_out_for_stop(seq, chosen, native, alt_in)
        actual_exact = Fraction(chosen - begin, 1) / native / alt_speed_f
        if fitted.get("camera") is not None:
            fitted["camera"] = _clamp_camera(fitted["camera"], actual_exact, fps, what)
        fallbacks = []
        for s in matching[1:]:
            patch: dict = {"out": _seq_out_for_stop(seq, s, native, alt_in)}
            if alt_raw.get("camera") is not None:
                patch["camera"] = _clamp_camera(alt_raw["camera"], Fraction(s - begin, 1) / native / alt_speed_f, fps, what)
            fallbacks.append(patch)
        return fitted, False, float(src_dur_f), fallbacks

    # Source video clip
    src_path = str(Path(fitted["source"]).expanduser().resolve())
    if not Path(src_path).is_file():
        raise ValueError(f"{what}: {src_path}: no such file")
    src_info = probe(src_path)
    if not src_info["width"]:
        raise ValueError(f'{what}: {src_path} has no picture; put sound under "audio"')
    src_dur = float(src_info["duration"])
    alt_in = float(fitted.get("in", 0))
    alt_out = float(fitted["out"]) if "out" in fitted else src_dur
    alt_speed = float(fitted.get("speed", 1))
    if alt_in >= src_dur:
        raise ValueError(f"{what}: in {alt_in:g} is at or past the end of {Path(src_path).name}, which runs {src_dur:g} s")
    if alt_out > src_dur + 0.25:
        raise ValueError(f"{what}: out {alt_out:g} is past the end of {Path(src_path).name}, which runs {src_dur:g} s")
    alt_in_f, alt_out_f, alt_speed_f = Fraction(str(alt_in)), Fraction(str(alt_out)), Fraction(str(alt_speed))
    need_src = slot_exact * alt_speed_f
    have_src = alt_out_f - alt_in_f
    if have_src + Fraction(1, 10**6) < need_src:
        alt_s = float(have_src / alt_speed_f)
        h_before, h_after = max(0.0, alt_in), max(0.0, src_dur - alt_out)
        raise _shortfall_conflict(k, Path(src_path).name, slot_exact, alt_s, alt_speed, h_before, h_after)
    if need_src < Fraction(2, 100):
        raise ValueError(
            f"{what}: at {alt_speed:g}x speed, this {slot_s:.2f} s slot needs {float(need_src):.3f} s of source, "
            "below the 0.02 s minimum; use a faster speed or another clip kind"
        )
    target_out = min(alt_in_f + need_src, alt_out_f)
    new_out = alt_out if abs(target_out - alt_out_f) <= Fraction(1, 10**5) else round(float(target_out), 6)
    if "in" in alt_raw or alt_in != 0:
        fitted["in"] = alt_raw.get("in", alt_in)
    fitted["out"] = new_out
    if fitted.get("camera") is not None:
        fitted["camera"] = _clamp_camera(fitted["camera"], slot_exact, fps, what)

    # Build precision fallback candidates in case IEEE-754 (out - in) / speed straddles a half-frame boundary.
    fallbacks: list[dict] = []
    if Fraction(str((new_out - alt_in) / alt_speed)) != slot_exact:
        t = float(target_out)
        out_cands = [t]
        up, dn = t, t
        for _ in range(2):
            up = math.nextafter(up, math.inf)
            dn = math.nextafter(dn, -math.inf)
            out_cands.extend([up, dn])
        valid_out = []
        exact_out = []
        for cand in out_cands:
            if cand == new_out or cand <= alt_in or cand - alt_in < 0.02 or cand > src_dur + 0.25:
                continue
            if cand in valid_out or cand in exact_out:
                continue
            if Fraction(str((cand - alt_in) / alt_speed)) == slot_exact:
                exact_out.append(cand)
            else:
                valid_out.append(cand)
        for cand in exact_out + valid_out:
            fallbacks.append({"out": cand})
        if not exact_out:
            # Rare opposite-parity double half-frame case: 1-2 ULP pair on (in, out) matching slot_exact identically.
            found_pair = None
            for di in (1, -1, 2, -2):
                ai = alt_in
                for _ in range(abs(di)):
                    ai = math.nextafter(ai, math.inf if di > 0 else -math.inf)
                if ai < 0 or ai >= src_dur:
                    continue
                t2 = float(Fraction(str(ai)) + need_src)
                for do in (0, 1, -1, 2, -2):
                    ao = t2
                    for _ in range(abs(do)):
                        ao = math.nextafter(ao, math.inf if do > 0 else -math.inf)
                    if ao - ai >= 0.02 and ao <= src_dur + 0.25 and Fraction(str((ao - ai) / alt_speed)) == slot_exact:
                        found_pair = {"in": ai, "out": ao}
                        break
                if found_pair:
                    break
            if found_pair:
                fallbacks.append(found_pair)
    return fitted, bool(src_info["audio"]), src_dur, fallbacks


def _clip_sound_spans(n: dict, plays_map: dict, rate_hz: int, fps: Fraction) -> dict[int, tuple[int, int]]:
    """Output sample span [start, end) of every sounding video clip in normalized timeline `n`."""
    from . import sound
    at = lambda f: round(f / fps * rate_hz)
    video = n["video"]
    spans: dict[int, tuple[int, int]] = {}
    for run in sound_runs(n):
        c = video[run[0]]
        if c["kind"] != "clip" or c["mute"]:
            continue
        s, _, _, _, _, _, _ = sound._run_bounds(n, run)
        play = plays_map[run[0]]
        for idx in run:
            j_start = s if idx == run[0] else at(video[idx]["start"])
            j_end = s + play if idx == run[-1] else at(video[idx]["start"] + video[idx]["frames"])
            spans[idx] = (j_start, j_end)
    return spans


def audition_plan(request: dict, k: int, *, strict_snap: bool = True,
                  allow_slot_sound_change: bool = False) -> dict:
    """Build and verify swapping video clip k (0-based) with its alternative.

    Fits the alternative to slot k's exact duration, preserves slot properties (transition, mute, gain, compatible
    j_cut/l_cut, and story), stores the displaced take as the new alternative, drops top-level "audition", and
    renormalizes before and after to verify timing and audio invariants.
    """
    if not isinstance(request, dict) or not request.get("video"):
        raise ValueError('the timeline needs "video": a list with at least one clip')
    video_raw = request["video"]
    if type(k) is not int or not 0 <= k < len(video_raw):
        raise ValueError(f"swap: clip index {k!r} is out of range (0 to {len(video_raw) - 1})")
    if not isinstance(video_raw[k], dict) or video_raw[k].get("alternative") is None:
        raise ValueError(f'video clip {k + 1} has no "alternative" to swap in')

    n_before = normalize(request)
    fps = rate(n_before)
    orig_raw = video_raw[k]
    orig_norm = n_before["video"][k]
    slot_exact = _slot_exact(orig_raw)

    fitted, alt_has_audio, alt_src_dur, fallbacks = _fit_alternative(
        orig_raw["alternative"], slot_exact, k, fps,
        slot_frames=orig_norm["frames"], exact_start=(k == 0 and not request.get("snap")),
    )
    new_clip = dict(fitted)
    is_source_clip = "source" in new_clip and "at" not in new_clip

    if orig_raw.get("transition") is not None:
        new_clip["transition"] = copy.deepcopy(orig_raw["transition"])
    orig_is_clip = orig_norm["kind"] == "clip"
    orig_muted = (orig_raw.get("mute") is not False and orig_norm["mute"]) if orig_is_clip else bool(orig_raw.get("mute"))
    if is_source_clip:
        if orig_muted:
            new_clip["mute"] = True
        else:
            if "mute" in orig_raw:
                new_clip["mute"] = orig_raw["mute"]
            elif orig_is_clip and not alt_has_audio:
                new_clip["mute"] = False
            if "gain" in orig_raw:
                new_clip["gain"] = orig_raw["gain"]
    if orig_raw.get("hide") and "hide" not in new_clip and {"source", "image", "sequence"} & new_clip.keys():
        if new_clip.get("source") == orig_raw.get("source"):
            new_clip["hide"] = copy.deepcopy(orig_raw["hide"])
        elif hide.read(orig_raw["hide"], f"video clip {k + 1}")["faces"]:
            new_clip["hide"] = "faces"  # another take can show the same people, but not in the same place

    dropped_splits: list[str] = []
    dropped_sides: set[int] = set()  # clip indices adjacent to a dropped split
    sounding_new = is_source_clip and not new_clip.get("mute") and alt_has_audio
    plain_new = sounding_new and float(new_clip.get("speed", 1)) == 1.0 and not bool(new_clip.get("reverse"))
    clip_len_k = Fraction(orig_norm["frames"], 1) / fps
    new_in_r = Fraction(str(round(float(new_clip.get("in", 0)), 3))) if is_source_clip else Fraction(0)
    new_out_r = Fraction(str(round(float(new_clip["out"]), 3))) if is_source_clip else Fraction(0)
    new_src_len = new_out_r - new_in_r if is_source_clip else clip_len_k
    tol = Fraction(1, 10**9)

    for key in ("j_cut", "l_cut"):
        if orig_raw.get(key) is None:
            continue
        val = float(orig_raw[key])
        val_f = Fraction(str(val))
        if not sounding_new:
            reason = "the alternative has no unmuted clip sound"
        elif not plain_new:
            reason = "the alternative changes speed or reverses playback"
        elif key == "j_cut" and val_f > new_in_r + tol:
            avail = float(new_in_r)
            reason = f"the alternative has only {avail:.2f} s before in (need {val:g} s)"
        elif key == "l_cut" and alt_src_dur is not None:
            played_out = max(new_out_r, new_in_r + clip_len_k)
            if played_out + val_f > Fraction(str(alt_src_dur)) + tol:
                avail = max(0.0, float(Fraction(str(alt_src_dur)) - played_out))
                reason = f"the alternative has only {avail:.2f} s after out (need {val:g} s)"
            else:
                reason = None
        else:
            reason = None
        if reason is None:
            new_clip[key] = orig_raw[key]
        else:
            dropped_splits.append(f'video clip {k + 1}: dropped "{key}" ({val:g} s) because {reason}')
            dropped_sides.add(k - 1 if key == "j_cut" else k + 1)

    if orig_raw.get("story") is not None:
        new_clip["story"] = orig_raw["story"]

    old_take = {key: copy.deepcopy(val) for key, val in orig_raw.items() if key in ALT_ALL_KEYS}
    new_clip["alternative"] = old_take

    swapped = copy.deepcopy(request)
    swapped.pop("audition", None)
    swapped["video"][k] = new_clip

    # Check neighbour l_cut (on k - 1) and j_cut (on k + 1) against the fitted alternative in slot k.
    new_base = min(clip_len_k, new_src_len) if sounding_new else clip_len_k
    if k > 0 and swapped["video"][k - 1].get("l_cut") is not None:
        l_prev = float(swapped["video"][k - 1]["l_cut"])
        l_prev_f = Fraction(str(l_prev))
        nxt_tr = Fraction(n_before["video"][k + 1]["transition"]["frames"], 1) / fps \
            if k + 1 < len(n_before["video"]) and n_before["video"][k + 1]["transition"] else Fraction(0)
        reason = None
        if sounding_new and not plain_new:
            reason = f"video clip {k + 1}'s alternative changes speed or reverses playback"
        elif l_prev_f >= new_base - nxt_tr:
            reason = f"video clip {k + 1}'s alternative leaves only {max(0.0, float(new_base - nxt_tr)):.2f} s"
        if reason is not None:
            swapped["video"][k - 1].pop("l_cut", None)
            dropped_splits.append(f'video clip {k}: dropped "l_cut" ({l_prev:g} s) because {reason}')
            dropped_sides.add(k - 1)

    if k + 1 < len(swapped["video"]) and swapped["video"][k + 1].get("j_cut") is not None:
        j_nxt = float(swapped["video"][k + 1]["j_cut"])
        j_nxt_f = Fraction(str(j_nxt))
        prev_tr = Fraction(orig_norm["transition"]["frames"], 1) / fps if orig_norm["transition"] else Fraction(0)
        l_prev_kept = Fraction(str(swapped["video"][k - 1]["l_cut"])) \
            if k > 0 and swapped["video"][k - 1].get("l_cut") is not None else Fraction(0)
        reason = None
        if sounding_new and not plain_new:
            reason = f"video clip {k + 1}'s alternative changes speed or reverses playback"
        elif j_nxt_f >= new_base - prev_tr:
            reason = f"video clip {k + 1}'s alternative leaves only {max(0.0, float(new_base - prev_tr)):.2f} s"
        elif l_prev_kept and ((sounding_new and l_prev_kept + j_nxt_f >= new_base)
                              or (not sounding_new and l_prev_kept + j_nxt_f > clip_len_k)):
            reason = f"it overlaps video clip {k}'s l_cut over video clip {k + 1}'s alternative"
        if reason is not None:
            swapped["video"][k + 1].pop("j_cut", None)
            dropped_splits.append(f'video clip {k + 2}: dropped "j_cut" ({j_nxt:g} s) because {reason}')
            dropped_sides.add(k + 1)

    # Keep inferred size and fps stable when swapping the clip that supplied them.
    first_idx = next((i for i, c in enumerate(video_raw) if isinstance(c, dict) and ("sequence" in c or c.get("source"))), None)
    affects_first = k == first_idx or ((first_idx is None or k < first_idx) and ("source" in new_clip or "sequence" in new_clip))
    pinned_top: dict = {}
    if affects_first:
        if swapped.get("size") in (None, "", "source"):
            swapped["size"] = f"{n_before['size'][0]}x{n_before['size'][1]}"
            pinned_top["size"] = swapped["size"]
        if swapped.get("fps") is None:
            swapped["fps"] = fps.numerator if fps.denominator == 1 else n_before["fps"]
            pinned_top["fps"] = swapped["fps"]

    n_after = normalize(swapped)

    # If rounding or IEEE-754 float subtraction straddled a half-frame boundary, try precision fallbacks.
    before_spans = [(c["start"], c["frames"]) for c in n_before["video"]]
    after_spans = [(c["start"], c["frames"]) for c in n_after["video"]]
    has_snap = bool(request.get("snap"))
    if fallbacks and after_spans != before_spans:
        best_snap: tuple[int, dict, dict] | None = None
        init_cut_moves = sum(
            n_before["video"][j]["start"] != n_after["video"][j]["start"]
            for j in range(1, len(n_before["video"]))
        )
        for patch in fallbacks:
            retry = copy.deepcopy(swapped)
            retry["video"][k].update(patch)
            try:
                n_retry = normalize(retry)
            except ValueError:
                continue
            retry_spans = [(c["start"], c["frames"]) for c in n_retry["video"]]
            if retry_spans == before_spans:
                swapped, n_after, after_spans = retry, n_retry, retry_spans
                best_snap = None
                break
            if has_snap and n_after["frames"] != n_before["frames"] and n_retry["frames"] == n_before["frames"]:
                cut_moves = sum(
                    n_before["video"][j]["start"] != n_retry["video"][j]["start"]
                    for j in range(1, len(n_before["video"]))
                )
                if cut_moves <= init_cut_moves and (best_snap is None or cut_moves < best_snap[0]):
                    best_snap = (cut_moves, retry, n_retry)
        if best_snap is not None:
            _, swapped, n_after = best_snap
            after_spans = [(c["start"], c["frames"]) for c in n_after["video"]]

    moved_cuts = []
    for j in range(1, len(n_before["video"])):
        b_s, a_s = n_before["video"][j]["start"], n_after["video"][j]["start"]
        if b_s != a_s:
            df = a_s - b_s
            moved_cuts.append(
                f"cut {j} (between video clips {j} and {j + 1}) moved from {float(b_s / fps):.2f} s "
                f"(frame {b_s}) to {float(a_s / fps):.2f} s (frame {a_s}, {df:+d} frames / {float(df / fps):+.3f} s)"
            )
    if n_before["frames"] != n_after["frames"]:
        df = n_after["frames"] - n_before["frames"]
        moved_cuts.append(
            f"total length moved from {n_before['frames']} frames ({float(n_before['frames'] / fps):.2f} s) "
            f"to {n_after['frames']} frames ({float(n_after['frames'] / fps):.2f} s, {df:+d} frames)"
        )
    if before_spans != after_spans and not moved_cuts:
        changed_clips = [str(i + 1) for i, (sb, sa) in enumerate(zip(before_spans, after_spans)) if sb != sa]
        moved_cuts.append(f"video clip(s) {', '.join(changed_clips)} changed frame span")

    lost_audio: list[str] = []
    audio_changes: list[str] = []
    for i, (ab, aa) in enumerate(zip(n_before["audio"], n_after["audio"]), 1):
        kb = (ab["start"], ab["end"], ab["in"], bool(ab.get("lost")))
        ka = (aa["start"], aa["end"], aa["in"], bool(aa.get("lost")))
        if kb != ka:
            name = Path(ab["source"]).name
            if not kb[3] and ka[3]:
                lost_audio.append(f"audio {i} ({name}) lost its pinned moment")
            elif kb[3] and not ka[3]:
                audio_changes.append(f"audio {i} ({name}) recovered its pinned moment at {aa['start']:.2f}-{aa['end']:.2f} s")
            else:
                audio_changes.append(
                    f"audio {i} ({name}) moved from {ab['start']:.2f}-{ab['end']:.2f} s (in {ab['in']:g} s) "
                    f"to {aa['start']:.2f}-{aa['end']:.2f} s (in {aa['in']:g} s)"
                )

    if moved_cuts and (strict_snap or not has_snap):
        raise ValueError(f"video clip {k + 1}: swapping its alternative moved timing: {'; '.join(moved_cuts)}")
    if lost_audio:
        raise ValueError(f"video clip {k + 1}: swapping its alternative changed audio placement: {'; '.join(lost_audio)}")
    if audio_changes and not (has_snap and not strict_snap and moved_cuts):
        raise ValueError(f"video clip {k + 1}: swapping its alternative changed audio placement: {'; '.join(audio_changes)}")
    if dropped_splits and not allow_slot_sound_change:
        prefix = f"video clip {k + 1}: "
        reasons = [s[len(prefix):] if s.startswith(prefix) else s for s in dropped_splits]
        raise ValueError(
            f'video clip {k + 1}: cannot swap alternative without changing split cuts: {"; ".join(reasons)}. '
            'Extend the alternative\'s handles, keep speed 1 and forward playback, or remove the "j_cut"/"l_cut".'
        )

    from . import sound
    if not (has_snap and not strict_snap and moved_cuts):
        plays_before, plays_after = sound.plays(n_before), sound.plays(n_after)
        spans_before = _clip_sound_spans(n_before, plays_before, sound.RATE, fps)
        spans_after = _clip_sound_spans(n_after, plays_after, sound.RATE, fps)
        run_b = next((set(r) for r in sound_runs(n_before) if k in r), {k})
        run_a = next((set(r) for r in sound_runs(n_after) if k in r), {k})
        one_frame = math.ceil(sound.RATE / float(fps)) + 2
        outside: list[str] = []
        for idx in sorted((set(spans_before) | set(spans_after)) - {k}):
            sb, sa = spans_before.get(idx), spans_after.get(idx)
            if sb == sa:
                continue
            if allow_slot_sound_change and idx in dropped_sides:
                continue
            # Splitting/merging a contiguous run touching k or changing k's sounding state after k-1's l_cut can add or
            # remove a <=1-frame word-boundary tail trim on a neighbour while keeping its start unchanged.
            if (sb is not None and sa is not None and sb[0] == sa[0]
                    and abs(sa[1] - sb[1]) <= one_frame
                    and (idx in run_b or idx in run_a or (idx == k - 1 and n_before["video"][idx].get("l_cut")))):
                continue
            fmt = lambda sp: "none" if sp is None else f"{sp[0] / sound.RATE:.3f}-{sp[1] / sound.RATE:.3f} s"
            outside.append(f"video clip {idx + 1} sound span changed from {fmt(sb)} to {fmt(sa)}")
        if outside:
            raise ValueError(f"video clip {k + 1}: swapping its alternative changed clip sound timing: {'; '.join(outside)}")

    cw_b, cw_a = change_window(n_before, k), change_window(n_after, k)
    cw = [min(cw_b[0], cw_a[0]), min(n_after["frames"], max(cw_b[1], cw_a[1]))]
    nw_b, nw_a = neighbour_window(n_before, k), neighbour_window(n_after, k)
    nw = [min(nw_b[0], nw_a[0]), min(n_after["frames"], max(nw_b[1], nw_a[1]))]

    return {
        "clip": k + 1,
        "request": swapped,
        "before": n_before,
        "after": n_after,
        "moved_cuts": moved_cuts,
        "audio_changes": audio_changes,
        "dropped_splits": dropped_splits,
        "pinned_top": pinned_top,
        "change_window": cw,
        "neighbour_window": nw,
    }


def swap(request: dict, k: int, *, strict_snap: bool = True) -> dict:
    """Return a deep copy of `request` with video clip k (0-based) replaced by its fitted alternative and the old
    take stored as the new alternative (with any top-level "audition" removed). Proves by renormalizing that every
    clip's (start, frames), total frames, normalized audio placement and unaffected clip sound spans are unchanged."""
    return audition_plan(request, k, strict_snap=strict_snap, allow_slot_sound_change=False)["request"]


def uses_story(tl: dict | None) -> bool:
    """Whether a raw timeline uses any story outline, clip story label, alternative shot or audition."""
    if not isinstance(tl, dict):
        return False
    if tl.get("story") is not None or tl.get("audition") is not None:
        return True
    return any(isinstance(c, dict) and (c.get("story") is not None or c.get("alternative") is not None)
               for c in (tl.get("video") or []))


def alternative_info(raw_clip: dict, n: dict, k: int, *, probed: dict | None = None) -> dict:
    """Structured summary of video clip k's alternative against slot k's length and neighbour preview window."""
    alt = raw_clip["alternative"]
    fps = rate(n)
    nw = neighbour_window(n, k)
    nw_s = [round(float(nw[0] / fps), 3), round(float(nw[1] / fps), 3)]
    blur_after = k + 1 < len(n["video"]) and n["video"][k + 1]["kind"] == "title" and n["video"][k + 1]["background"] == "blur"
    try:
        slot_exact = _slot_exact(raw_clip)
    except (OSError, RuntimeError, ValueError):
        slot_exact = Fraction(n["video"][k]["frames"], 1) / fps
    slot_s = float(slot_exact)
    orig_frames = n["video"][k]["frames"]
    alt_story = alt["story"].strip() if isinstance(alt.get("story"), str) and alt["story"].strip() else None
    cache = probed if probed is not None else {}

    def probe_cached(path: str) -> dict | None:
        if path not in cache:
            try:
                cache[path] = probe(path) if Path(path).is_file() else None
            except (OSError, RuntimeError, ValueError):
                cache[path] = None
        return cache[path]

    handles: list[float] | None = None
    missing = False
    no_picture = False
    shortfall: float | None = 0.0
    duration: float | None = None
    source_duration: float | None = None
    reason: str | None = None
    speed = 1.0
    fitted_range: tuple[float, float] | None = None

    if "sequence" in alt:
        kind = "sequence"
        spec = alt["sequence"]
        source = spec["pattern"]
        a = float(alt.get("in", 0))
        speed = float(alt.get("speed", 1))
        rev = bool(alt.get("reverse"))
        seq = None
        try:
            seq = sequence.inspect(spec)
            native = Fraction(seq["fps"])
            src_dur_f = Fraction(seq["count"], 1) / native
        except (OSError, RuntimeError, ValueError):
            missing = True
            native = Fraction(str(spec["fps"]))
            src_dur_f = Fraction(spec["count"], 1) / native
        source_duration = round(float(src_dur_f), 3)
        b = float(alt["out"]) if "out" in alt else float(src_dur_f)
        label = (f"{Path(source).name} [{a:g}-{b:g}]" + (f" at {speed:g}x" if speed != 1 else "")
                 + (" reversed" if rev else ""))
        if missing:
            fits = False
            shortfall = None
        elif Fraction(str(a)) >= src_dur_f:
            fits = False
            shortfall = None
            reason = f"in {a:g} s is at or past source end ({float(src_dur_f):.2f} s)"
        elif Fraction(str(b)) > src_dur_f + Fraction(1, 10**9):
            fits = False
            shortfall = None
            reason = f"out {b:g} s is past source end ({float(src_dur_f):.2f} s)"
        else:
            begin = sequence.boundary(seq, a)
            max_stop = sequence.boundary(seq, b)
            if begin >= max_stop:
                fits = False
                shortfall = None
                reason = f"no sequence frames between {a:g} and {b:g} s"
            else:
                speed_f = Fraction(str(speed))
                have_src = Fraction(max_stop - begin, 1) / native
                need_src = slot_exact * speed_f
                alt_s = float(have_src / speed_f)
                duration = round(alt_s, 3)
                handles = [round(max(0.0, float(Fraction(begin, 1) / native)), 3),
                           round(max(0.0, float(Fraction(seq["count"] - max_stop, 1) / native)), 3)]
                max_frames = max(1, round((have_src / speed_f) * fps))
                if have_src + Fraction(1, 10**6) < need_src and max_frames < orig_frames:
                    fits = False
                    shortfall = round(max(0.0, slot_s - alt_s), 4)
                else:
                    matching = _sequence_stops(seq, begin, max_stop, speed_f, slot_exact, fps, orig_frames,
                                               exact_start=(k == 0 and not n.get("snap")))
                    if not matching:
                        fits = False
                        shortfall = None
                        reason = (f"sequence at {seq['fps']} fps cannot match {orig_frames} frames "
                                  f"at {float(fps):g} fps ({speed:g}x)")
                    else:
                        fits = True
                        shortfall = 0.0
    elif "source" in alt and "at" in alt:
        kind = "freeze"
        source = str(Path(alt["source"]).expanduser().resolve())
        at_val = float(alt["at"])
        label = f"{Path(source).name} held at {at_val:g}"
        duration = round(float(alt.get("duration", slot_s)), 3)
        if not Path(source).is_file():
            missing = True
            fits = False
            shortfall = None
        else:
            src_info = probe_cached(source)
            if not src_info or not src_info.get("width"):
                no_picture = True
                fits = False
                shortfall = None
                reason = "source file has no picture"
            else:
                src_dur = float(src_info["duration"])
                source_duration = round(src_dur, 3)
                if at_val > src_dur:
                    fits = False
                    shortfall = None
                    reason = f"at {at_val:g} s is past source end ({src_dur:.2f} s)"
                elif not (0.04 <= slot_s <= 600.0):
                    fits = False
                    shortfall = None
                    reason = f"slot {slot_s:.2f} s is outside held-frame duration range (0.04 to 600 s)"
                else:
                    fits = True
    elif "source" in alt:
        kind = "clip"
        source = str(Path(alt["source"]).expanduser().resolve())
        a = float(alt.get("in", 0))
        speed = float(alt.get("speed", 1))
        rev = bool(alt.get("reverse"))
        if not Path(source).is_file():
            missing = True
            src_info = None
        else:
            src_info = probe_cached(source)
            if not src_info or not src_info.get("width"):
                no_picture = True
        src_dur = float(src_info["duration"]) if src_info and src_info.get("width") else None
        if src_dur is not None:
            source_duration = round(src_dur, 3)
        b = float(alt["out"]) if "out" in alt else src_dur
        if b is not None:
            label = (f"{Path(source).name} [{a:g}-{b:g}]" + (f" at {speed:g}x" if speed != 1 else "")
                     + (" reversed" if rev else ""))
        else:
            label = Path(source).name + (f" from {a:g} s" if a else "")
        if missing:
            fits = False
            shortfall = None
        elif no_picture:
            fits = False
            shortfall = None
            reason = "source file has no picture"
        elif src_dur is not None and a >= src_dur:
            fits = False
            shortfall = None
            reason = f"in {a:g} s is at or past source end ({src_dur:.2f} s)"
        elif src_dur is not None and b is not None and b > src_dur + 0.25:
            fits = False
            shortfall = None
            reason = f"out {b:g} s is past source end ({src_dur:.2f} s)"
        elif b is not None and src_dur is not None:
            speed_f = Fraction(str(speed))
            have_src = Fraction(str(b)) - Fraction(str(a))
            need_src = slot_exact * speed_f
            alt_s = float(have_src / speed_f)
            duration = round(alt_s, 3)
            handles = [round(max(0.0, a), 3), round(max(0.0, src_dur - b), 3)]
            if have_src + Fraction(1, 10**6) < need_src:
                fits = False
                shortfall = round(max(0.0, slot_s - alt_s), 4)
            elif need_src < Fraction(2, 100):
                fits = False
                shortfall = None
                reason = f"needs {float(need_src):.3f} s of source at {speed:g}x, below the 0.02 s minimum"
            else:
                fits = True
                shortfall = 0.0
                fitted_range = (a, min(b, a + float(need_src)))
        else:
            fits = False
            shortfall = None
    elif "image" in alt:
        kind = "image"
        source = str(Path(alt["image"]).expanduser().resolve())
        label = Path(source).name
        duration = round(float(alt.get("duration", slot_s)), 3)
        if not Path(source).is_file():
            missing = True
            fits = False
            shortfall = None
        else:
            img_info = probe_cached(source)
            if not img_info or not img_info.get("width"):
                no_picture = True
                fits = False
                shortfall = None
                reason = "source file has no picture"
            elif not (0.04 <= slot_s <= 600.0):
                fits = False
                shortfall = None
                reason = f"slot {slot_s:.2f} s is outside image duration range (0.04 to 600 s)"
            else:
                fits = True
    elif "title" in alt:
        kind = "title"
        source = None
        raw_title = alt["title"]
        lines = [raw_title] if isinstance(raw_title, str) else list(raw_title)
        label = "title: " + " / ".join(" ".join(x.split()) for x in lines if x.strip())
        duration = round(float(alt.get("duration", slot_s)), 3)
        if not (0.5 <= slot_s <= 60.0):
            fits = False
            shortfall = None
            reason = f"slot {slot_s:.2f} s is outside title duration range (0.5 to 60 s)"
        else:
            fits = True
    else:
        kind = "color"
        source = None
        col = alt["color"] if "color" in alt else alt["colour"]
        label = f"colour {col}"
        duration = round(float(alt.get("duration", slot_s)), 3)
        if not (0.04 <= slot_s <= 600.0):
            fits = False
            shortfall = None
            reason = f"slot {slot_s:.2f} s is outside colour duration range (0.04 to 600 s)"
        else:
            fits = True

    if fits and alt.get("camera") is not None:
        ca, cb = overlay_frames({"start": 0.0, "end": slot_s}, fps)
        if cb - ca < 2:
            fits = False
            shortfall = None
            reason = f"camera move needs at least 2 frames ({2 / float(fps):.3f} s)"

    if fits:
        orig_c = n["video"][k]
        for ai, a_tr in enumerate(n.get("audio") or [], 1):
            anc = a_tr.get("anchor")
            if not anc or a_tr.get("lost") or anc.get("clip") != k:
                continue
            pin_src, pin_at = anc["source"], float(anc["at"])
            kept_by_alt = False
            if (kind == "clip" and source == pin_src and fitted_range is not None
                    and fitted_range[0] - 1e-6 <= pin_at <= fitted_range[1] + 1e-6):
                orig_off = ((orig_c["out"] - pin_at) if orig_c["reverse"] else (pin_at - orig_c["in"])) / orig_c["speed"]
                alt_rev = bool(alt.get("reverse"))
                alt_off = ((fitted_range[1] - pin_at) if alt_rev else (pin_at - fitted_range[0])) / speed
                kept_by_alt = abs(alt_off - orig_off) <= 1e-3
            if not kept_by_alt:
                fits = False
                shortfall = None
                reason = f"audio {ai} ({Path(a_tr['source']).name}) is pinned to this clip at {pin_at:.2f} s"
                break

    return {
        "label": label,
        "kind": kind,
        "source": source,
        "duration": duration,
        "source_duration": source_duration,
        "speed": speed,
        "slot_duration": round(slot_s, 3),
        "fits": fits,
        "shortfall": shortfall,
        "handles": handles,
        "neighbour_frames": nw,
        "neighbour_s": nw_s,
        "blur_after": blur_after,
        "story": alt_story,
        "missing": missing,
        "no_picture": no_picture,
        "reason": reason,
    }
