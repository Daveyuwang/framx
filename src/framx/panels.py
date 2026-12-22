"""A split screen made of ordinary editable media layers and an independent sound track."""
from copy import deepcopy
import math
from pathlib import Path

from . import media

_LAYOUTS = ("columns", "rows", "grid")


def _boxes(count, layout):
    if layout not in _LAYOUTS or (layout == "grid" and count != 4):
        raise ValueError("Use columns or rows for 2–4 panels, or grid for four.")
    nx, ny = (2, 2) if layout == "grid" else (count, 1) if layout == "columns" else (1, count)
    return [[(i % nx)/nx, (i//nx)/ny, 1/nx, 1/ny] for i in range(count)]


def compose(options, size, fps, cancel):
    if not isinstance(options, dict) or set(options) - {"clips", "sound", "layout"}:
        raise ValueError("New panels take clips, sound and layout. To move existing panels supply video and order.")
    clips = options.get("clips")
    if not isinstance(clips, list) or not 2 <= len(clips) <= 4:
        raise ValueError("Give panels.clips as two to four source, in and out objects.")
    count = len(clips)
    sound = options.get("sound")
    if "sound" not in options or not (sound is None or type(sound) is int and 0 <= sound < count):
        raise ValueError("Choose one source for panels.sound by index from 0, or null to mute all.")
    where = options.get("layout", "grid" if count == 4 else "columns")
    boxes = _boxes(count, where)
    canvas = size or {"columns": f"{count*960}x540", "rows": f"960x{count*540}", "grid": "1920x1080"}[where]
    layers, duration = [], None
    for i, (c, box) in enumerate(zip(clips, boxes, strict=True)):
        if (not isinstance(c, dict) or set(c) != {"source", "in", "out"} or not isinstance(c["source"], str)
                or not c["source"] or not all(type(t) in (int, float) and math.isfinite(t) for t in (c["in"], c["out"]))):
            raise ValueError(f"Panel {i} needs a source path, in and out in seconds.")
        source = Path(c["source"]).expanduser().resolve(strict=True)
        info = media.probe(source, cancel=cancel)
        if not info["width"] or not 0 <= c["in"] < c["out"] <= info["duration"]+.005001:
            raise ValueError(f"Check the picture and source range for panel {i}.")
        length = c["out"] - c["in"]
        if duration is None:
            duration = length
        if abs(length - duration) > .0001:
            raise ValueError("Give all panels the same length. Choose the exact source ranges first.")
        if sound == i and not info["audio"]:
            raise ValueError(f"Panel {i} has no audio. Choose a different source or sound=null.")
        layers.append({"source": str(source), "in": c["in"], "start": 0, "end": duration,
                       "box": box, "mute": True, "fit": "contain"})
    track = [] if sound is None else [{"source": layers[sound]["source"], "in": layers[sound]["in"], "role": "effect"}]
    return {"video": [{"color": "#000000", "duration": duration}], "overlays": layers, "audio": track,
            "size": canvas, "fps": 30 if fps is None else fps, "captions": False, "loudness": False}


def _same(box, other):
    return len(other) == 4 and all(isinstance(v, (int, float)) and abs(u-v) < .0001 for u, v in zip(box, other))


def detect(request):
    """Recognize ordinary front-to-back source layers. Return the first layer of each panel in screen order.
    A cut leaves several layers in one panel, one after the other."""
    background = request.get("video") or []
    if len(background) != 1 or not isinstance(background[0], dict) or "color" not in background[0]:
        return None
    if any(not isinstance(o, dict) for o in request.get("overlays") or []):
        return None
    layers = [(i, o) for i, o in enumerate(request.get("overlays") or []) if "text" not in o]
    if any("source" not in o or o.get("move") or not isinstance(o.get("box"), list) for _, o in layers):
        return None
    for layout in _LAYOUTS:
        for count in (4,) if layout == "grid" else (2, 3, 4):
            found = [[i for i, o in layers if _same(box, o["box"])] for box in _boxes(count, layout)]
            if all(found) and sum(map(len, found)) == len(layers):
                return {"layout": layout, "slots": [here[0] for here in found]}
    return None


def arrange(request, options):
    if not isinstance(options, dict) or not options or set(options)-{"order","layout"}:
        raise ValueError("Use panels with order and/or layout on a saved movie.")
    if not (view := detect(request)):
        raise ValueError("This movie has no saved panel layout. Supply the original sources to make a split screen.")
    slots = view["slots"]
    count = len(slots)
    order = options.get("order", list(range(count)))
    if not isinstance(order, list) or any(type(i) is not int for i in order) or sorted(order) != list(range(count)):
        raise ValueError("Panel order needs every current screen position once, starting at 0.")
    layout = options.get("layout", view["layout"])
    boxes = _boxes(count, layout)
    request = deepcopy(request)
    layers = request["overlays"]
    before = [layers[slot]["box"] for slot in slots]
    for layer in layers:
        if "text" not in layer:
            layer["box"] = boxes[order.index(next(k for k, box in enumerate(before) if _same(box, layer["box"])))]
        elif "panel" in layer:  # an explicitly linked label travels, a general heading stays on the canvas
            layer["panel"] = order.index(layer["panel"])
    return request
