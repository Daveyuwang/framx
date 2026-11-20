"""The edit a render follows: one timeline, written by the agent or the user. vidx makes no editorial
choice here. It checks the timeline, works every time out to the frame, and says exactly what will play.

    {"size": "1080x1920", "fps": 30, "purpose": "...",
     "video": [clips, played in order],
     "overlays": [pictures, videos and text drawn over the video],
     "audio": [music, voice-over and effects],
     "captions": true, "loudness": -14, "fade_in": 0, "fade_out": 0, "filters": "ffmpeg video filters"}

A video clip is one of
    {"source": video, "in": s, "out": s}        part of a video; also speed, reverse, gain, mute
    {"source": video, "at": s, "duration": s}   one frame of it, held
    {"image": file, "duration": s}              a still
    {"color": "#101014", "duration": s}         a plain colour
    {"title": [lines], "duration": s}           a title card; background "blur" (the frame before it) or a colour
and may carry fit ("crop", "pad", "blur"), focus [x, y], zoom [from, to], look {brightness, contrast,
saturation, gamma}, filters (ffmpeg video filters for this clip) and transition {"type", "duration"} from the
clip before it. Times in clips are seconds of the source; overlays and audio use seconds of the output.
"""
import re
from fractions import Fraction
from pathlib import Path

from .media import probe

TRANSITIONS = ("fade", "fadeblack", "fadewhite", "dissolve", "wipeleft", "wiperight", "wipeup", "wipedown",
               "slideleft", "slideright", "slideup", "slidedown", "smoothleft", "smoothright", "circleopen",
               "circleclose", "radial", "zoomin", "pixelize")
FITS = ("crop", "pad", "blur")
IMAGES = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".gif")
DUCK = {"by": 12.0, "attack": 0.15, "release": 0.6}
LOUDNESS = -14.0  # LUFS, what YouTube, TikTok and Spotify play back at
UNDER = 18.0      # dB a music track sits under the voices when the timeline does not say


def num(v, what: str, lo: float | None = None, hi: float | None = None) -> float:
    try:
        v = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{what}: give a number, not {v!r}") from None
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        raise ValueError(f"{what}: {v:g} is outside {lo:g} to {hi:g}" if lo is not None and hi is not None
                         else f"{what}: {v:g} must be at least {lo:g}")
    return v


def colour(v, what: str) -> str:
    v = str(v or "").strip()
    if not re.fullmatch(r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", v):
        raise ValueError(f'{what}: give a colour as "#RRGGBB", not {v!r}')
    return v


def card_room(cuts: list, fps: float, length: float, card: bool) -> float:
    """What a total `length` leaves for the end card after these cuts, or ValueError when it does not fit."""
    content = sum(max(1, round((e - s) * fps)) for s, e in cuts) / fps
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
    tl = {"video": video, "captions": captions, "size": size, "purpose": purpose, "loudness": None}
    if fit:
        tl["fit"] = fit
    if focus:
        tl["focus"] = focus
    return tl


def normalize(tl: dict) -> dict:
    """The timeline with every default filled in and every time on a frame: each video clip gets its length
    in frames and the frame it starts at. Raises ValueError naming what is wrong and where."""
    if not isinstance(tl, dict) or not tl.get("video"):
        raise ValueError('the timeline needs "video": a list with at least one clip')
    seen = {}

    def info(path, what) -> dict:
        p = str(Path(str(path)).expanduser())
        if not Path(p).is_absolute():
            raise ValueError(f"{what}: give an absolute path, not {path!r}")
        if p not in seen:
            if not Path(p).is_file():
                raise ValueError(f"{what}: {p}: no such file")
            seen[p] = {**probe(p), "path": p, "still": p.lower().endswith(IMAGES)}
        return seen[p]

    first = next((info(c["source"], "video clip") for c in tl["video"] if isinstance(c, dict) and c.get("source")), None)
    size = tl.get("size")
    if size in (None, "", "source"):
        if not first or not first["width"]:
            raise ValueError('size: give the output size, such as "1080x1920"; there is no video clip to take it from')
        w, h = first["width"], first["height"]
    else:
        m = re.fullmatch(r"\s*(\d{2,5})\s*[xX]\s*(\d{2,5})\s*", str(size))
        if not m:
            raise ValueError(f'size {size!r}: give width x height, such as "1080x1920"')
        w, h = int(m[1]), int(m[2])
    w, h = w // 2 * 2, h // 2 * 2  # the encoder needs even sizes
    fps = Fraction(tl["fps"]).limit_denominator(1001) if tl.get("fps") else \
        Fraction(first["fps"]).limit_denominator(1001) if first and first.get("fps") else Fraction(30)
    if not 1 <= fps <= 120:
        raise ValueError(f"fps {float(fps):g}: give 1 to 120")
    frames = lambda seconds: max(1, round(Fraction(str(seconds)) * fps))

    video = []
    for n, c in enumerate(tl["video"], 1):
        what = f"video clip {n}"
        if not isinstance(c, dict):
            raise ValueError(f"{what}: give an object, such as {{\"source\": ..., \"in\": 3, \"out\": 8}}")
        out = {"fit": c.get("fit") or tl.get("fit") or "crop", "focus": c.get("focus") or tl.get("focus") or [0.5, 0.5],
               "zoom": c.get("zoom"), "look": c.get("look"), "filters": c.get("filters"), "gain": 0.0, "mute": True}
        if out["fit"] not in FITS:
            raise ValueError(f"{what}: fit {out['fit']!r}: give one of {', '.join(FITS)}")
        if len(out["focus"]) != 2 or not all(0 <= num(f, f"{what} focus") <= 1 for f in out["focus"]):
            raise ValueError(f"{what}: focus: give [x, y], each from 0 to 1, where [0, 0] is the top left of the picture")
        if out["zoom"] is not None:
            if len(out["zoom"]) != 2 or not all(1 <= num(z, f"{what} zoom") <= 4 for z in out["zoom"]):
                raise ValueError(f"{what}: zoom: give [from, to], each from 1 to 4, such as [1, 1.15] for a slow push in")
        if out["look"] is not None:
            bad = set(out["look"]) - {"brightness", "contrast", "saturation", "gamma"}
            if bad:
                raise ValueError(f"{what}: look takes brightness, contrast, saturation and gamma, not {', '.join(sorted(bad))}")
        if c.get("source"):
            src = info(c["source"], what)
            if not src["width"]:
                raise ValueError(f"{what}: {src['path']} has no picture; put sound under \"audio\"")
            out["source"] = src["path"]
            if "at" in c:
                out.update(kind="freeze", at=num(c["at"], f"{what} at", 0, src["duration"]),
                           frames=frames(num(c.get("duration", 2), f"{what} duration", 0.04, 600)))
            else:
                a, b = num(c.get("in", 0), f"{what} in", 0), num(c.get("out", src["duration"]), f"{what} out", 0)
                if b > src["duration"] + 0.25:
                    raise ValueError(f"{what}: out {b:g} is past the end of {Path(src['path']).name}, which runs {src['duration']:g} s")
                if b - a < 0.02:
                    raise ValueError(f"{what}: out {b:g} must come after in {a:g}")
                speed = num(c.get("speed", 1), f"{what} speed", 0.1, 10)
                out.update(kind="clip", speed=speed, reverse=bool(c.get("reverse")), frames=frames((b - a) / speed),
                           gain=num(c.get("gain", 0), f"{what} gain", -60, 24), mute=bool(c.get("mute")) or not src["audio"])
                out["in"], out["out"] = round(a, 3), round(b, 3)
        elif c.get("image"):
            src = info(c["image"], what)
            out.update(kind="image", image=src["path"], frames=frames(num(c.get("duration", 3), f"{what} duration", 0.04, 600)))
        elif c.get("title"):
            lines = [" ".join(str(x).split()) for x in ([c["title"]] if isinstance(c["title"], str) else c["title"])]
            lines = [x for x in lines if x]
            if not 1 <= len(lines) <= 4:
                raise ValueError(f"{what}: title: give 1 to 4 lines")
            bg = c.get("background") or ("blur" if video else "#101014")
            if bg == "blur" and not video:
                raise ValueError(f"{what}: background \"blur\" holds the frame before the card, and this is the first clip")
            out.update(kind="title", title=lines, background=bg if bg == "blur" else colour(bg, f"{what} background"),
                       frames=frames(num(c.get("duration", 2.5), f"{what} duration", 0.5, 60)))
        elif "color" in c or "colour" in c:
            out.update(kind="color", color=colour(c.get("color") or c.get("colour"), f"{what} color"),
                       frames=frames(num(c.get("duration", 1), f"{what} duration", 0.04, 600)))
        else:
            raise ValueError(f"{what}: give \"source\" with \"in\" and \"out\", or \"image\", \"title\" or \"color\" with \"duration\"")
        tr = c.get("transition")
        out["transition"] = None
        if tr:
            if n == 1:
                raise ValueError(f"{what}: a transition comes from the clip before, and this is the first; use fade_in")
            tr = {"type": tr} if isinstance(tr, str) else dict(tr)
            if tr.get("type", "fade") not in TRANSITIONS:
                raise ValueError(f"{what}: transition {tr.get('type')!r}: give one of {', '.join(TRANSITIONS)}")
            out["transition"] = {"type": tr.get("type", "fade"),
                                 "frames": frames(num(tr.get("duration", 0.5), f"{what} transition duration", 0.04, 5))}
        video.append(out)
    at = 0
    for n, c in enumerate(video):
        t = c["transition"]["frames"] if c["transition"] else 0
        room = min(video[n - 1]["frames"] - (video[n - 1]["transition"]["frames"] if video[n - 1]["transition"] else 0), c["frames"]) if n else 0
        if t and t >= room:
            raise ValueError(f"video clip {n + 1}: its {t / fps:.2f} s transition needs both clips to be longer than that")
        c["start"] = at - t
        at = c["start"] + c["frames"]
    total, secs = at, lambda f: float(f / fps)
    duration = secs(total)

    def span(o, what) -> tuple[float, float]:
        s = num(o.get("start", 0), f"{what} start", 0)
        e = num(o["end"], f"{what} end", 0) if o.get("end") is not None else duration
        if s >= duration:
            raise ValueError(f"{what}: starts at {s:g} s, after the video ends at {duration:.2f} s")
        if e <= s:
            raise ValueError(f"{what}: end {e:g} must come after start {s:g}")
        return round(s, 3), round(min(e, duration), 3)

    overlays = []
    for n, o in enumerate(tl.get("overlays") or [], 1):
        what = f"overlay {n}"
        s, e = span(o, what)
        out = {"start": s, "end": e, "fade": num(o.get("fade", 0), f"{what} fade", 0, 5),
               "opacity": num(o.get("opacity", 1), f"{what} opacity", 0, 1)}
        if o.get("text"):
            pos = o.get("position", "center")
            if not (pos in ("top", "center", "bottom") or (isinstance(pos, list) and len(pos) == 2)):
                raise ValueError(f"{what}: position: give \"top\", \"center\", \"bottom\" or [x, y] from 0 to 1")
            out.update(kind="text", text=str(o["text"]).strip(), position=pos, size=num(o.get("size", 0.06), f"{what} size", 0.01, 0.4),
                       color=colour(o.get("color", "#FFFFFF"), f"{what} color"), bold=bool(o.get("bold", True)),
                       background=colour(o["background"], f"{what} background") if o.get("background") else None)
        elif o.get("source") or o.get("image"):
            src = info(o.get("source") or o.get("image"), what)
            box = o.get("box", [0.6, 0.6, 0.35, 0.35])
            if len(box) != 4 or not all(0 <= num(b, f"{what} box") <= 1 for b in box) or box[2] <= 0 or box[3] <= 0:
                raise ValueError(f"{what}: box: give [x, y, width, height] as fractions of the picture")
            out.update(kind="media", path=src["path"], still=src["still"], box=[float(b) for b in box],
                       gain=num(o.get("gain", 0), f"{what} gain", -60, 24), mute=o.get("mute", True) or not src["audio"])
            out["in"] = num(o.get("in", 0), f"{what} in", 0, None if src["still"] else src["duration"])
        else:
            raise ValueError(f"{what}: give \"text\", or \"source\" or \"image\" with a \"box\"")
        overlays.append(out)

    audio = []
    voices = any(c["kind"] == "clip" and not c["mute"] for c in video) or \
        any(isinstance(a, dict) and a.get("role") == "voice" for a in tl.get("audio") or [])
    for n, a in enumerate(tl.get("audio") or [], 1):
        what = f"audio {n}"
        if not a.get("source"):
            raise ValueError(f"{what}: give \"source\", a sound or video file")
        src = info(a["source"], what)
        if not src["audio"]:
            raise ValueError(f"{what}: {src['path']} has no sound")
        s = num(a.get("start", 0), f"{what} start", 0)
        if s >= duration:
            raise ValueError(f"{what}: starts at {s:g} s, after the video ends at {duration:.2f} s")
        cut = num(a.get("in", 0), f"{what} in", 0, src["duration"])
        speed = num(a.get("speed", 1), f"{what} speed", 0.5, 2)
        have = (src["duration"] - cut) / speed
        loop = bool(a.get("loop"))
        e = num(a["end"], f"{what} end", 0) if a.get("end") is not None else (duration if loop else min(duration, s + have))
        if e <= s:
            raise ValueError(f"{what}: end {e:g} must come after start {s:g}")
        e = min(e, duration)
        if not loop and e - s > have + 0.05:
            raise ValueError(f"{what}: {Path(src['path']).name} has {have:.2f} s from its {cut:g} s on, not the {e - s:.2f} s "
                             "asked for: shorten it, start earlier in the file, or set loop")
        duck = a.get("duck")
        if duck:
            duck = {**DUCK, **(duck if isinstance(duck, dict) else {})}
            duck = {k: num(duck[k], f"{what} duck {k}", 0, 40 if k == "by" else 5) for k in DUCK}
        role = a.get("role", "music")
        if role not in ("music", "voice", "effect"):
            raise ValueError(f"{what}: role {role!r}: give music, voice or effect")
        under = num(a["under"], f"{what} under", 0, 60) if a.get("under") is not None else \
            UNDER if role == "music" and "gain" not in a and voices else None  # with no voices it keeps its own level
        audio.append({"source": src["path"], "start": round(s, 3), "end": round(e, 3), "in": round(cut, 3), "speed": speed,
                      "gain": num(a.get("gain", 0), f"{what} gain", -60, 24), "under": under, "loop": loop, "role": role,
                      "duck": duck or None,
                      "fade_in": num(a.get("fade_in", 0), f"{what} fade_in", 0, 30),
                      "fade_out": num(a.get("fade_out", 0), f"{what} fade_out", 0, 30)})
    loud = tl.get("loudness", LOUDNESS)
    return {"size": [w, h], "fps": f"{fps.numerator}/{fps.denominator}" if fps.denominator != 1 else str(fps.numerator),
            "frames": total, "duration": round(duration, 4), "video": video, "overlays": overlays, "audio": audio,
            "captions": tl.get("captions"), "purpose": tl.get("purpose"),
            "loudness": None if loud in (None, False) else num(loud, "loudness", -40, -5),
            "fade_in": num(tl.get("fade_in", 0), "fade_in", 0, 10), "fade_out": num(tl.get("fade_out", 0), "fade_out", 0, 10),
            "filters": tl.get("filters")}


def rate(n: dict) -> Fraction:
    return Fraction(n["fps"])


def times(n: dict) -> list[tuple[float, float]]:
    """Where each video clip plays in the output, in seconds."""
    f = rate(n)
    return [(float(c["start"] / f), float((c["start"] + c["frames"]) / f)) for c in n["video"]]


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
    if c["kind"] == "clip":
        return f"{name(c['source'])} [{c['in']:g}-{c['out']:g}]" + (f" at {c['speed']:g}x" if c["speed"] != 1 else "") \
            + (" reversed" if c["reverse"] else "")
    if c["kind"] == "freeze":
        return f"{name(c['source'])} held at {c['at']:g}"
    if c["kind"] == "image":
        return name(c["image"])
    if c["kind"] == "title":
        return "title: " + " / ".join(c["title"])
    return f"colour {c['color']}"


def describe(n: dict) -> str:
    """What the timeline plays, clip by clip, with output times."""
    name = lambda p: Path(p).name
    lines = [f"{n['duration']:.2f} s, {n['size'][0]}x{n['size'][1]} at {float(rate(n)):g} fps: {len(n['video'])} video clips, "
             f"{len(n['overlays'])} overlays, {len(n['audio'])} audio tracks"]
    for k, (c, (s, e)) in enumerate(zip(n["video"], times(n)), 1):
        what = name_of(c) + ((", muted" if c["mute"] else f", {c['gain']:+g} dB" if c["gain"] else "") if c["kind"] == "clip" else "")
        tr = f", {c['transition']['type']} {c['transition']['frames'] / float(rate(n)):.2f} s from clip {k - 1}" if c["transition"] else ""
        lines.append(f"  {k}. {s:.2f}-{e:.2f} {what}{tr}")
    for k, o in enumerate(n["overlays"], 1):
        what = f'text "{o["text"]}"' if o["kind"] == "text" else f"{name(o['path'])} in box {o['box']}"
        lines.append(f"  overlay {k}. {o['start']:.2f}-{o['end']:.2f} {what}")
    for k, a in enumerate(n["audio"], 1):
        extra = ([f"{a['under']:g} dB under the voices"] if a["under"] is not None else []) \
            + ([f"{a['gain']:+g} dB"] if a["gain"] or a["under"] is None else []) + ([f"fade in {a['fade_in']:g} s"] if a["fade_in"] else []) \
            + ([f"fade out {a['fade_out']:g} s"] if a["fade_out"] else []) + (["looped"] if a["loop"] else []) \
            + ([f"{a['duck']['by']:g} dB louder between them" if a["under"] is not None else f"ducks {a['duck']['by']:g} dB under voices"]
               if a["duck"] else [])
        lines.append(f"  audio {k}. {a['start']:.2f}-{a['end']:.2f} {name(a['source'])} from its {a['in']:g} s ({a['role']}), "
                     + ", ".join(extra))
    return "\n".join(lines)
