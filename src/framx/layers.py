"""Where the titles, logos, name plates and small pictures over an edit go when its frame takes another shape."""
import functools
import math
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from . import auto_frame, follow, render, review_frames, sequence, timeline
from .edit import TIGHT, width, written_lines
from .media import filtered_size, probe

SMALL = .25  # pictures that cover more of the frame than this at one time are a split screen
GAP = .02  # of the frame's height, between a layer and the captions, a padded picture's edge or another layer
GIVEN = ("box", "region", "position", "image", "source", "sequence", "waveform", "fit", "filters")


@dataclass
class _Layer:
    raw: dict  # the overlay in the new request
    now: dict  # as the new frame draws it
    was: list  # where the saved movie has it, in pixels: a rectangle, or two for one that moves
    rects: list  # the same, but a text with the lines it gets in the new frame
    region: list | None = None  # the part of its file that shows, when the rest is transparent
    anchor: tuple | None = None  # the point of the saved movie a text is drawn from
    pixels: float = 0  # its size there
    ratio: float = 1  # and here, against there
    named: bool = False  # framx places it, as with "top-left"

    @property
    def picture(self):
        return self.anchor is None


def lay_out(request, saved, keep=(), *, cancel=None):
    """Place the small layers of a `saved` edit for the new size in `request`. Their boxes are shares of the frame, so a
    narrower one would draw a name plate at half its size. A layer keeps its size against the short side and its margin to
    the edge it is near, and layers drawn on one another move together. They stay clear of captions, of the edge of a
    padded picture, of a product on a plain background that they stood beside, of a phone app's buttons and of the layers
    in `keep`, or placed anew by the caller, which stay."""
    given = list(enumerate(saved["request"].get("overlays") or []))
    if not given:
        return
    now, before = timeline.normalize(request), timeline.normalize(saved["request"])  # an old record may lack a key
    (w, h), (ow, oh) = now["size"], before["size"]
    if abs(w * oh - h * ow) < .02 * w * oh:
        return
    own, others = [], []
    for i, raw in enumerate(request.get("overlays") or []):
        same = next((row for row in given if all(raw.get(key) == row[1].get(key) for key in GIVEN)), None)
        if same and str(i) not in keep:
            given.remove(same)
            own.append((raw, now["overlays"][i], before["overlays"][same[0]]))
            _break_title(*own[-1], now, before)
        else:
            others.append(now["overlays"][i])
    block = saved.get("caption_box") if saved.get("caption_box") != [0, 1] else None  # captions not placed yet
    layers = _layers(own, now, before, block, cancel)
    if not (groups := _groups(layers, ow, oh)):
        return
    room = _Room(now, before, saved.get("cues"), block, layers, others, cancel)
    for group in groups:
        for factor, others in ((1, False), (.85, False), (1, True), (.7, True)):
            moves = _place(group, room, factor, others)
            if not room.taken(group, moves):
                break
        for layer, steps in zip(group, moves):
            if not layer.named:
                room.blocks += [(layer.now, _moved(rect, step)) for rect, step in zip(layer.rects, steps)]
                _write(layer, steps, w, h)


def _break_title(raw, o, was, now, before):
    """Give a corner title two lines when the narrower frame would shrink it on one."""
    if o["kind"] != "text" or "panel_box" in o or "\n" in o["text"]:
        return
    text, size = o["text"], render._text_pixels(o, now)
    if size > .95 * render._text_pixels(was, before) * min(now["size"]) / min(before["size"]):
        return
    if TIGHT.search(text):
        lines = written_lines(text, math.ceil(width(text) / 2) + 1)
    else:
        words = text.split(" ")
        lines = min(((" ".join(words[:k]), " ".join(words[k:])) for k in range(1, len(words))),
                    key=lambda pair: max(map(width, pair)), default=(text,))
    broken = "\n".join(lines)
    if render._text_pixels({**o, "text": broken}, now) > 1.1 * size:
        raw["text"] = o["text"] = broken


def _layers(own, now, before, block, cancel):
    (w, h), phone = before["size"], render.feed(*now["size"])
    layers = []
    for raw, o, was in own:
        if was["kind"] != "text":
            boxes = [was["box"], *([was["move"]["to"]] if was.get("move") else [])]
            region, inner = _visible(was, raw) or (None, tuple)
            rects = [inner((x * w, y * h, (x + bw) * w, (y + bh) * h)) for x, y, bw, bh in boxes]
            layers.append(_Layer(raw, o, rects, rects, region))
    texts = [(raw, o, was) for raw, o, was in own if was["kind"] == "text" and "panel_box" not in was]
    if not texts:
        return layers
    here = review_frames.titles_bounds(now, [o for _, o, _ in texts], cancel)
    there = review_frames.titles_bounds(before, [was for *_, was in texts], cancel)
    for (raw, o, was), new, old in zip(texts, here, there):
        if not old:
            continue
        pixels = render._text_pixels(was, before)
        ratio = render._text_pixels(o, now) / pixels
        x, y = render.text_anchor(was)[0] * w, render.text_y(was, before, block) * h
        old, new = _balanced(was, old), _balanced(o, new or [edge * ratio for edge in old])
        covered, drawn = [(x + b[0] / k, y + b[1] / k, x + b[2] / k, y + b[3] / k) for b, k in ((old, 1), (new, ratio))]
        named = isinstance(was["position"], str)
        if named and phone and was["position"].startswith("bottom"):
            named, x = False, (drawn[0] + drawn[2]) / 2  # an app covers that part, so it gets a place of its own
        layers.append(_Layer(raw, o, [covered], [drawn], None, (x, y), pixels, ratio, named))
    return layers


def _balanced(text, bounds):
    """The bounds of a text around its point, equal on both sides of it where the text is centred."""
    left, top, right, bottom = bounds
    if render.text_anchor(text)[1] == 5:
        right = max(right, -left)
        left = -right
    return left, top, right, bottom


@functools.lru_cache(maxsize=256)
def _opaque(path, mtime):
    """A picture's size and the box around what is not transparent in it. None for one without transparency."""
    with Image.open(path) as image:
        if "A" not in image.getbands() and "transparency" not in image.info:
            return None
        return image.size, image.convert("RGBA").getchannel("A").point(lambda level: 255 * (level > 8)).getbbox()


def _visible(o, raw):
    """For a still or a frame sequence drawn on a larger transparent canvas: the region that shows, and a function that
    gives its rectangle inside the layer's box."""
    if o["kind"] != "media" or not o.get("alpha") or o["fit"] != "contain" or raw.get("filters"):
        return None
    if seq := o.get("sequence"):
        files = [sequence.frame_path(seq, k) for k in sorted({round(part * (seq["count"] - 1) / 11) for part in range(12)})]
    else:
        files = [Path(o["path"])] if o["still"] else []
    try:
        seen = [_opaque(str(file), file.stat().st_mtime) for file in files]
    except (OSError, ValueError):
        return None
    if not seen or None in seen or not (found := [box for _, box in seen if box]):
        return None
    (iw, ih), (x, y, rw, rh) = seen[0][0], raw.get("region") or (0, 0, 1, 1)
    x, y, rw, rh = x * iw, y * ih, rw * iw, rh * ih
    left, top, right, bottom = _around(found)
    left, top, right, bottom = max(x, left - 2), max(y, top - 2), min(x + rw, right + 2), min(y + rh, bottom + 2)
    if min(right - left, bottom - top) < 4 or (right - left) * (bottom - top) > .9 * rw * rh:
        return None

    def inner(rect):
        a, b, c, d = rect
        zoom = min((c - a) / rw, (d - b) / rh)
        dx, dy = (a + c - rw * zoom) / 2 - x * zoom, (b + d - rh * zoom) / 2 - y * zoom
        return left * zoom + dx, top * zoom + dy, right * zoom + dx, bottom * zoom + dy
    return [round(v, 6) for v in (left / iw, top / ih, (right - left) / iw, (bottom - top) / ih)], inner


def _together(one, other):
    return one["start"] < other["end"] and other["start"] < one["end"]


def _hit(one, other, gap=0):
    return (one[0] < other[2] + gap and other[0] < one[2] + gap
            and one[1] < other[3] + gap and other[1] < one[3] + gap)


def _moved(rect, step):
    k, dx, dy = step
    return rect[0] * k + dx, rect[1] * k + dy, rect[2] * k + dx, rect[3] * k + dy


def _around(rects):
    return min(r[0] for r in rects), min(r[1] for r in rects), max(r[2] for r in rects), max(r[3] for r in rects)


def _groups(layers, w, h):
    """The layers to move, those drawn on one another as one group and those nearest to the top or bottom first. A split
    screen, a cutaway and a band from side to side keep their share of the frame, and so does what is drawn on them."""
    share = lambda layer: max((r[2] - r[0]) * (r[3] - r[1]) for r in layer.was) / (w * h)
    layers = [layer for layer in layers if not layer.picture or share(layer) < .9]
    small = lambda layer: not layer.picture or (
        sum(share(other) for other in layers if other.picture and _together(layer.now, other.now)) <= SMALL
        and all(r[2] - r[0] <= .8 * w and r[3] - r[1] <= .5 * h for r in layer.was))
    groups = []
    for layer in layers:
        meets = lambda other: _together(layer.now, other.now) and any(_hit(a, b) for a in layer.was for b in other.was)
        near = [group for group in groups if any(map(meets, group))]
        groups = [group for group in groups if group not in near] + [[*(other for group in near for other in group), layer]]
    groups = [group for group in groups if all(map(small, group)) and not all(layer.named for layer in group)]
    return sorted(groups, key=lambda group: min(min(top, h - bottom) for layer in group for _, top, _, bottom in layer.was))


def _place(group, room, factor, others):
    """How each layer of a group moves: [(scale, x, y)] for each of its rectangles."""
    if title := next((layer for layer in group if layer.named), None):  # framx places it, and the rest goes along
        k, dx, dy = room.title_step(title)
        inside = lambda a, b, shift, side: shift - min(0, a * k + shift) - max(0, b * k + shift - side)
        return [[(k, inside(r[0], r[2], dx, room.w), inside(r[1], r[3], dy, room.h)) for r in layer.rects] for layer in group]
    if len(group) == 1:
        return [[room.spot(group, rect, factor, others) for rect in group[0].rects]]
    step = room.spot(group, _around([rect for layer in group for rect in layer.rects]), factor, others)
    return [[step] * len(layer.rects) for layer in group]


def _shown(clip, n, block, cancel):
    """The part of a shot's picture that its frame shows, as shares, and where, in pixels: (left, top, right, bottom)."""
    path, (w, h) = clip.get("source") or clip.get("image"), n["size"]
    if not path:
        return None
    pw, ph = (probe(path)[side] for side in ("width", "height"))
    part, size = (0, 0, 1, 1), None
    if window := clip.get("auto_window"):
        x, y, *size = window
        part = x / pw, y / ph, (x + size[0]) / pw, (y + size[1]) / ph
    else:
        if clip["filters"]:
            pw, ph = filtered_size(path, clip["filters"], clip.get("in", 0), cancel=cancel)
        if clip["fit"] in ("pad", "blur"):
            size = pw, ph
        else:
            part = render.crop_window(clip, (w, h), (pw, ph), clip["frames"] // 2, float(timeline.rate(n)))
            if follow.moves(clip):
                _, native, window = render.follow_plan(clip, (w, h))
                size = (w, h * native / window) if window > native + .01 else None
    x, y, across, down = render.placed_region(tuple(size), (w, h), block) if size else (0, 0, 1, 1)
    return part, (x * w, y * h, (x + across) * w, (y + down) * h)


def _on_frame(part, shown):
    """Where a frame draws a part of a picture that _shown describes."""
    (left, top, right, bottom), (x0, y0, x1, y1) = shown
    across, down = (x1 - x0) / (right - left), (y1 - y0) / (bottom - top)
    return x0 + (part[0] - left) * across, y0 + (part[1] - top) * down, x0 + (part[2] - left) * across, y0 + (part[3] - top) * down


class _Room:
    """The new frame, with everything a layer has to stay clear of."""

    def __init__(self, now, before, cues, saved_block, layers, others, cancel):
        self.old = before["size"]
        self.w, self.h = w, h = now["size"]
        self.phone = render.feed(w, h)
        look = render.caption_look(now)
        lowest = lambda n, look: look["bottom"] * n["size"][1] - .55 * look["size"] - look["outline"]
        top, bottom = block = render.caption_box(now, look, look["rows"])
        speech = now["captions"] is not False and (cues or now["captions"])
        shown = [{"start": 0, "end": math.inf}] if speech else [{"start": a, "end": b} for a, b, _ in now["subtitles"]]
        if shown:  # the block keeps room for rows that a line may not need
            top = review_frames.captions_top(now, speech, cancel) or top
        self.captions = [(span, (look["left"], top * h, w - look["right"], bottom * h)) for span in shown]
        self.caption_block = block if shown else None
        # the middle of the lowest row, in the saved movie and here
        self.rows = (lowest(before, render.caption_look(before)), lowest(now, look)) if shown else None
        self.edges = []  # of pictures that leave bars
        self.products = []  # on a plain background that goes on over the bars, with their place in the saved movie
        for clip, (start, end) in zip(now["video"], timeline.times(now)):
            if not (shown := _shown(clip, now, self.caption_block, cancel)):
                continue
            span = {"start": start, "end": end}
            if not clip.get("auto_window"):
                self.edges.append((span, shown[1]))
            elif was := next((was for was in before["video"] if was.get("source") == clip["source"]
                              and was.get("in", 0) < clip["out"] and clip["in"] < was.get("out", 0)), None):
                part = auto_frame.product(clip, probe(clip["source"]), (w, h))
                self.products.append((span, _on_frame(part, shown), _on_frame(part, _shown(was, before, saved_block, cancel))))
        self.blocks = [(layer.now, _moved(layer.rects[0], self.title_step(layer))) for layer in layers if layer.named]
        for o in others:
            if o["kind"] != "text":
                x, y, across, down = o["box"]
                if across * down <= SMALL:
                    self.blocks.append((o, (x * w, y * h, (x + across) * w, (y + down) * h)))
            elif "panel_box" not in o and (bounds := review_frames.title_bounds(now, o, cancel)):
                x, y = render.text_anchor(o)[0] * w, render.text_y(o, now, self.caption_block) * h
                self.blocks.append((o, (x + bounds[0], y + bounds[1], x + bounds[2], y + bounds[3])))

    def title_step(self, title):
        x, y = render.text_anchor(title.now)[0], render.text_y(title.now, {"size": [self.w, self.h]}, self.caption_block)
        return title.ratio, x * self.w - title.anchor[0] * title.ratio, y * self.h - title.anchor[1] * title.ratio

    def taken(self, group, moves):
        """Whether a group comes too close to a product or to another layer. Those it covered in the saved movie are in it."""
        own = [layer.now for layer in group]
        blocks = [(other, block) for other, block in self.blocks if not any(other is one for one in own)]
        blocks += [(span, place) for span, place, was in self.products
                   if not any(_hit(rect, was) for layer in group for rect in layer.rects)]
        return any(_together(layer.now, other) and _hit(_moved(rect, step), block, GAP / 2 * self.h)
                   for layer, steps in zip(group, moves) for rect, step in zip(layer.rects, steps) for other, block in blocks)

    def spot(self, group, rect, factor, others):
        """The scale and shift that bring a rectangle of the saved movie to its place in this frame."""
        (ow, oh), w, h, (a, b, c, d) = self.old, self.w, self.h, rect
        if any(layer.picture for layer in group):
            k = min(factor * min(w, h) / min(ow, oh), .88 * w / (c - a), .5 * h / (d - b))
        else:
            k = factor * group[0].ratio
        across, down = (c - a) * k, (d - b) * k
        # What touches an edge of the frame stays on it. A phone app draws its own text along the top, over the bottom
        # quarter and down the right side.
        roof = 0 if b < .005 * oh else max(.08 * h, .12 * h - down / 2) if self.phone else min(b / oh, .03) * h
        floor = h if d > .995 * oh else .74 * h if self.phone else h - min(1 - d / oh, .03) * h
        x = _along(a, c, ow, w, k, min(a / ow, .03) * w, w - min(1 - c / ow, .03) * w)
        y = _along(b, d, oh, h, k, roof, floor)
        meets = lambda span: any(_together(span, layer.now) for layer in group)
        captions = [block for span, block in self.captions if meets(span)]
        if captions and b < self.rows[0] < d:  # a backing for the captions goes with them
            y = self.rows[1] + (b - self.rows[0]) * k
        else:
            blocks = captions + [place for span, place, was in self.products if meets(span) and not _hit(rect, was)]
            blocks += [block for other, block in self.blocks if others and meets(other)]
            edges = [place for span, place in self.edges if meets(span)]
            y = _free(y, down, roof, floor, {edge for picture in edges for edge in picture[1::2]},
                      [block[1::2] for block in blocks if block[0] < x + across and x < block[2]], GAP * h)
            x = _free(x, across, 0, w, {edge for picture in edges for edge in picture[::2]}, [], GAP * h)
        if self.phone and y + down > .45 * h and c < .995 * ow:
            x = max(min(x, .88 * w - across), min(x, .04 * w))
        return k, x - a * k, y - b * k


def _along(a, b, old, new, k, low, high):
    """Where a stretch from a to b on a side of `old` pixels starts on one of `new`: the same share from the edge it is
    near, or from the middle, and between low and high."""
    size, middle = (b - a) * k, (a + b) / 2 / old
    start = a / old * new if middle < .4 else b / old * new - size if middle > .6 else middle * new - size / 2
    return max(low, min(start, high - size))


def _free(at, size, low, high, walls, blocks, gap):
    """The start nearest to `at` where a stretch crosses no wall and covers no block. `at` when there is none."""
    def fits(start):
        end = start + size
        return (low - 1 <= start and end <= high + 1 and not any(start + 2 < wall < end - 2 for wall in walls)
                and not any(start < b + gap / 2 and end > a - gap / 2 for a, b in blocks))
    beside = [start for a, b in [*((wall, wall) for wall in walls), *blocks] for start in (a - gap - size, b + gap)]
    return min(filter(fits, [at, *beside]), key=lambda start: abs(start - at), default=at)


def _write(layer, steps, w, h):
    raw = layer.raw
    if not layer.picture:
        k, dx, dy = steps[0]
        raw["position"] = [round((layer.anchor[0] * k + dx) / w, 4), round((layer.anchor[1] * k + dy) / h, 4)]
        size = layer.pixels * k / min(w, h)
        if abs(size - layer.now["size"]) > .01 * size:
            raw.pop("font_size", None)
            raw["size"] = round(size, 4)
        return
    boxes = []
    for rect, step in zip(layer.rects, steps):
        a, b, c, d = _moved(rect, step)
        x, y = max(0, a / w), max(0, b / h)
        boxes.append([round(v, 5) for v in (x, y, min((c - a) / w, 1 - x), min((d - b) / h, 1 - y))])
    raw["box"] = {**raw["box"], "from": boxes[0], "to": boxes[1]} if len(boxes) > 1 else boxes[0]
    if layer.region:
        raw["region"] = layer.region
