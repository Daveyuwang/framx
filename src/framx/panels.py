"""A split screen made of ordinary editable media layers and an independent sound track."""
from copy import deepcopy
import math
from pathlib import Path

from . import media

_LAYOUTS = ("columns", "rows", "grid")
_ROW_HEIGHT = .39
_COLUMN_HEIGHT = .74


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
    where = options.get("layout", {2: "auto", 3: "columns", 4: "grid"}[count])
    auto = where == "auto"
    if auto:
        if count != 2:
            raise ValueError("Use auto for two panels or choose rows, columns or grid.")
        where = "columns"
    boxes = _boxes(count, where)
    canvas = size or ("1920x1080" if any(isinstance(c, dict) and "image" in c for c in clips) else
                      {"columns": f"{count*960}x540", "rows": f"960x{count*540}", "grid": "1920x1080"}[where])
    layers, duration = [], None
    for i, (c, box) in enumerate(zip(clips, boxes, strict=True)):
        if isinstance(c, dict) and set(c) == {"image"} and isinstance(c["image"], str) and c["image"].strip():
            image = Path(c["image"]).expanduser().resolve(strict=True)
            if not image.name.lower().endswith(media.IMAGES) or media.probe(image, cancel=cancel)["duration"]:
                raise ValueError(f"Panel {i} needs a still image. Give source, in and out for video.")
            if sound == i:
                raise ValueError(f"Panel {i} is a still image. Choose another sound source or null.")
            layers.append({"image": str(image), "box": box, "fit": "contain"})
            continue
        if (not isinstance(c, dict) or set(c) != {"source", "in", "out"} or not isinstance(c["source"], str)
                or not c["source"] or not all(type(t) in (int, float) and math.isfinite(t) for t in (c["in"], c["out"]))):
            raise ValueError(f"Panel {i} needs image, or a source path, in and out in seconds.")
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
    if duration is None:
        raise ValueError("Give at least one video panel. Its duration sets the length of the slides.")
    track = [] if sound is None else [{"source": layers[sound]["source"], "in": layers[sound]["in"], "role": "effect"}]
    request = {"video": [{"color": "#000000", "duration": duration}], "overlays": layers, "audio": track,
               "size": canvas, "fps": 30 if fps is None else fps, "captions": False, "loudness": False}
    if auto:
        request["auto_panels"] = True
        reflow(request)
    return request


def _pair(layout, slide, captions):
    """Give a slide the larger column. In portrait keep an empty band for the words between the pictures."""
    if layout == "rows":
        height = _ROW_HEIGHT if captions else .5
        return [[0, 0, 1, height], [0, 1-height, 1, height]]
    width = (2/3, 1/3)[slide] if slide is not None else .5
    height = _COLUMN_HEIGHT if captions else 1
    return [[0, 0, width, height], [width, 0, 1-width, height]]


def caption_band(request):
    """The strip reserved for captions, only while both views still occupy their automatic cells."""
    if view := detect(request):
        first = request["overlays"][view["slots"][0]]["box"]
        if first[3] == _ROW_HEIGHT:
            return [_ROW_HEIGHT, 1 - _ROW_HEIGHT]
        if first[3] == _COLUMN_HEIGHT:
            return [_COLUMN_HEIGHT, 1]


def reflow(request, shape=None):
    """Only rearrange a pair we placed. A manually positioned layer or a fixed layout stays as given."""
    if not request.get("auto_panels") or not (view := detect(request)) or len(view["slots"]) != 2:
        return
    size = str(shape or request.get("size")).split("x")
    if len(size) != 2 or not all(d.isdigit() for d in size):
        raise ValueError("Give a panel size like 1920x1080 or 9:16.")
    layout = "rows" if int(size[1]) >= int(size[0]) else "columns"
    layers = request["overlays"]
    slide = next((j for j, i in enumerate(view["slots"]) if "image" in layers[i]), None)
    captions = any(request.get(k) for k in ("captions", "subtitles", "caption_file"))
    style = request.get("caption_style") or {}
    boxes = _pair(layout, slide, captions and not (isinstance(style, dict) and style.get("position")))
    if boxes != [layers[i]["box"] for i in view["slots"]]:
        # Drafts can share the original layers with the saved record.
        request["overlays"] = [dict(row) for row in layers]
        _place(request["overlays"], view["slots"], [0, 1], boxes)


def _same(box, other):
    return len(other) == 4 and all(isinstance(v, (int, float)) and abs(u-v) < .0001 for u, v in zip(box, other))


def detect(request):
    """Recognize ordinary front-to-back source layers. Return the first layer of each panel in screen order.
    A cut leaves several layers in one panel, one after the other."""
    background = request.get("video") or []
    # Splitting the solid background in Studio leaves the panels above it in place.
    if not background or any(not isinstance(c, dict) or "color" not in c or c["color"] != background[0]["color"]
                             for c in background):
        return None
    if any(not isinstance(o, dict) for o in request.get("overlays") or []):
        return None
    layers = [(i, o) for i, o in enumerate(request.get("overlays") or []) if "text" not in o]
    if any(not ("source" in o or "image" in o) or o.get("move") or not isinstance(o.get("box"), list) for _, o in layers):
        return None
    if len(layers) < 2:
        return None
    for layout in _LAYOUTS:
        options = [_boxes(count, layout) for count in ((4,) if layout == "grid" else (2, 3, 4))]
        if request.get("auto_panels") and layout != "grid":
            options += [_pair(layout, slide, captions) for slide in (None, 0, 1) for captions in (False, True)]
        for boxes in options:
            found = [[i for i, o in layers if _same(box, o["box"])] for box in boxes]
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
    request = deepcopy(request)
    if "layout" in options:
        if layout == "auto" and count == 2:
            request["auto_panels"] = True
            layout = view["layout"]
        else:
            request.pop("auto_panels", None)
    _place(request["overlays"], slots, order, _boxes(count, layout))
    reflow(request)
    return request


def _place(layers, slots, order, boxes):
    before = [layers[slot]["box"] for slot in slots]
    for layer in layers:
        if "text" not in layer:
            layer["box"] = boxes[order.index(next(k for k, box in enumerate(before) if _same(box, layer["box"])))]
        elif "panel" in layer:  # an explicitly linked label travels, a general heading stays on the canvas
            if type(layer["panel"]) is not int or layer["panel"] not in order:
                raise ValueError("Give a valid panel number starting at 0.")
            layer["panel"] = order.index(layer["panel"])
