"""Where the titles, logos, name plates and small pictures over an edit go when its frame takes another shape."""
import functools
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from . import auto_frame, captioning, follow, media, render, review_frames, sequence, timeline
from .edit import TIGHT, width, written_lines
from .media import capture, ffmpeg, photo, probe, sampled_pictures

SMALL = .25  # pictures that cover more of the frame than this at one time are a split screen
GAP = .02  # of the frame's height, between a layer and the captions, a padded picture's edge or another layer
GIVEN = ("box", "region", "position", "image", "source", "sequence", "waveform", "fit", "focus", "filters")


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


def _unchanged(request, saved, keep):
    """The overlays of a request that its `saved` edit has as well, as (index, index there), without those in `keep`."""
    given, pairs = list(enumerate(saved["request"].get("overlays") or [])), []
    for i, raw in enumerate(request.get("overlays") or []):
        same = min((row for row in given if all(raw.get(key) == row[1].get(key) for key in GIVEN)),
                   key=lambda row: raw.get("text") != row[1].get("text"), default=None)  # of two titles in one place, the same words
        if same and str(i) not in keep:
            given.remove(same)
            pairs.append((i, same[0]))
    return pairs


def full_frame(request, saved, keep=()):
    """Fit the pictures over the whole frame of a `saved` edit to the new size in `request`. A cutaway is framed as a shot is,
    around the point that it was given.
    A flash, a texture or a gradient covers the frame. A graphic drawn across the picture, such as a ring around a tree,
    stays with whole shots: returns those, as (overlay, start, end) in seconds."""
    if not (pairs := _unchanged(request, saved, keep)):
        return []
    before, graphics, fit = timeline.normalize(saved["request"]), [], request.get("fit") or "crop"
    (w, h), (ow, oh) = map(int, request["size"].split("x")), before["size"]
    for i, k in pairs:
        raw, was = request["overlays"][i], before["overlays"][k]
        if was["kind"] != "media" or was.get("move") or min(was["box"][2:]) < .98:
            continue
        canvas = _canvas(was)
        solid, even = canvas[2:] if canvas else (not was["alpha"], False)
        if even or was["blend"] != "normal" or solid and was["opacity"] < 1:
            raw["fit"] = "cover"
        elif solid:
            raw.update(box=[0, 0, 1, 1], fit="contain" if fit == "pad" else "auto")
            across, down = auto_frame.picture_size(was)
            if abs(was.get("focus", (.5,))[0] - .5) < .05 or across * oh > 1.02 * down * ow and w * oh <= ow * h:
                raw.pop("focus", None)  # it names no side to keep, or framx chose it for the crop to a wider frame
        elif fit != "crop" and canvas and not _is_small(*(_visible(was, raw, before["size"]) or [[0, 0, 1, 1]])[0][2:]):
            raw["fit"] = "contain"
            graphics.append((raw, was["start"], was["end"]))
    return graphics


def _is_small(across, down):
    return across * down <= SMALL and across <= .8 and down <= .5


def lay_out(request, saved, keep=(), graphics=(), *, cancel=None):
    """Place the small layers of a `saved` edit for the new size in `request`. Their boxes are shares of the frame, so a
    narrower one would draw a name plate at half its size. A layer keeps its size against the short side and its margin to
    the edge it is near. Layers drawn on one another move together, and so do pictures side by side. They stay clear of captions, of the edge of a
    padded picture, of a product on a plain background that they stood beside, of a phone app's buttons and of the layers
    in `keep`, or placed anew by the caller, which stay. `graphics` from full_frame go exactly over the shot they are on."""
    if not saved["request"].get("overlays"):
        return
    now, before = timeline.normalize(request), timeline.normalize(saved["request"])  # an old record may lack a key
    (w, h), (ow, oh) = now["size"], before["size"]
    pairs = _unchanged(request, saved, keep)
    own = [(request["overlays"][i], now["overlays"][i], before["overlays"][k]) for i, k in pairs]
    for raw, o, was in own:
        _break_title(raw, o, was, now, before)
    others = [o for i, o in enumerate(now["overlays"]) if i not in dict(pairs)]
    block = saved.get("caption_box") if saved.get("caption_box") != [0, 1] else None  # captions not placed yet
    layers = _layers(own, now, before, block, cancel)
    if not (groups := _groups(layers, ow, oh)) and not graphics:
        return
    room = _Room(now, before, saved.get("cues"), block, layers, others, cancel)
    for raw, start, end in graphics:
        left, top, right, bottom = next((place for span, place in room.edges if _together(span, {"start": start, "end": end})), (0, 0, w, h))
        raw["box"] = [round(v, 5) for v in (left / w, top / h, (right - left) / w, (bottom - top) / h)]
    for group in groups:
        for factor, others in ((1, False), (.85, False), (1, True), (.7, True)):
            moves = _place(group, room, factor, others)
            if not room.taken(group, moves):
                break
        for layer, steps in zip(group, moves):
            if not layer.named:
                room.blocks += [(layer.now, _moved(rect, step)) for rect, step in zip(layer.rects, steps)]
                _write(layer, steps, w, h)


def on_two_lines(text):
    if TIGHT.search(text):
        lines = written_lines(text, .7 * width(text))
    else:
        words = text.split(" ")
        lines = min(((" ".join(words[:k]), " ".join(words[k:])) for k in range(1, len(words))),
                    key=lambda pair: max(map(width, pair)), default=(text,))
    return "\n".join(lines)


def _break_title(raw, o, was, now, before):
    """Give a corner title two lines when the narrower frame would shrink it on one."""
    if o["kind"] != "text" or "panel_box" in o or "\n" in o["text"] or o.get("style") == "lower-third":
        return
    text, size = o["text"], captioning.text_pixels(o, now)
    if size > .95 * captioning.text_pixels(was, before) * min(now["size"]) / min(before["size"]):
        return
    broken = on_two_lines(text)
    if captioning.text_pixels({**o, "text": broken}, now) > 1.1 * size:
        raw["text"] = o["text"] = broken


def _layers(own, now, before, block, cancel):
    (w, h), phone = before["size"], captioning.feed(*now["size"])
    layers = []
    for raw, o, was in own:
        if was["kind"] != "text":
            boxes = [was["box"], *([was["move"]["to"]] if was.get("move") else [])]
            region, inner = _visible(was, raw, (w, h)) or (None, tuple)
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
        pixels = captioning.text_pixels(was, before)
        ratio = captioning.text_pixels(o, now) / pixels
        x, y = captioning.text_anchor(was)[0] * w, captioning.text_y(was, before, block) * h
        old, new = _balanced(was, old), _balanced(o, new or [edge * ratio for edge in old])
        covered, drawn = [(x + b[0] / k, y + b[1] / k, x + b[2] / k, y + b[3] / k) for b, k in ((old, 1), (new, ratio))]
        named = isinstance(was["position"], str)
        if named and phone and was["position"].startswith("bottom") and was.get("style") != "lower-third":
            named, x = False, (drawn[0] + drawn[2]) / 2  # an app covers that part, so it gets a place of its own
        layers.append(_Layer(raw, o, [covered], [drawn], None, (x, y), pixels, ratio, named))
    return layers


def _balanced(text, bounds):
    """The bounds of a text around its point, equal on both sides of it where the text is centred."""
    left, top, right, bottom = bounds
    if captioning.text_anchor(text)[1] == 5:
        right = max(right, -left)
        left = -right
    return left, top, right, bottom


def _look(image):
    """The box around what is not transparent in a picture, whether nothing is, and whether it is the same from side to side."""
    alpha = image.getchannel("A")
    rows = np.asarray(image.convert("RGBa").resize((16, 64), Image.Resampling.BOX)).astype(int)
    return (alpha.point(lambda level: 255 * (level > 8)).getbbox(), alpha.getextrema()[0] > 250, bool(np.ptp(rows, axis=1).max() <= 8))


@functools.lru_cache(maxsize=256)
def _still(path, mtime):
    with Image.open(photo(path)) as image:
        image = ImageOps.exif_transpose(image).convert("RGBA")
    return image.size, [_look(image)]


@functools.lru_cache(maxsize=64)
def _moving(path, mtime, start, length):
    """The same for twelve pictures of a transparent video."""
    info = probe(path)
    w, h = info["width"], info["height"]
    small = 320, max(2, round(320 * h / w))
    args, clock = sampled_pictures(path, start, length, f"{12 / length:.6f}", info)
    raw = capture([ffmpeg(), "-v", "error", "-nostdin", *args, "-vf", f"{clock},scale={small[0]}:{small[1]}:flags=area,format=rgba",
                   "-f", "rawvideo", "-"]).stdout
    step = small[0] * small[1] * 4
    looks = [_look(Image.frombytes("RGBA", small, raw[at:at + step])) for at in range(0, len(raw) - step + 1, step)]
    k = w / small[0]
    return (w, h), [(box and tuple(edge * k for edge in box), *rest) for box, *rest in looks]


def _canvas(o):
    """The size of a layer's pictures, the box around what is not transparent in them, whether nothing is, and whether they
    are the same from side to side. None for an opaque video, and for a file that cannot be read."""
    try:
        if seq := o.get("sequence"):
            files = [sequence.frame_path(seq, k) for k in sorted({round(part * (seq["count"] - 1) / 11) for part in range(12)})]
            seen = [_still(str(file), file.stat().st_mtime) for file in files]
            size, looks = seen[0][0], [look for _, [look] in seen]
        elif o["still"]:
            size, looks = _still(o["path"], Path(o["path"]).stat().st_mtime)
        elif o["alpha"]:
            length = min(o["end"] - o["start"], (probe(o["path"])["duration"] - o["in"]) / o.get("speed", 1)) * o.get("speed", 1)
            size, looks = _moving(o["path"], Path(o["path"]).stat().st_mtime, o["in"], round(max(.1, length), 3))
        else:
            return None
    except (OSError, ValueError):
        return None
    boxes = [box for box, *_ in looks if box]
    return size, _around(boxes) if boxes else None, all(solid for _, solid, _ in looks), all(even for *_, even in looks)


def _visible(o, raw, frame):
    """For a layer drawn on a larger transparent canvas: the region that shows, and a function that gives its rectangle
    inside the layer's box."""
    if o["kind"] != "media" or not o["alpha"] or raw.get("filters") or not (canvas := _canvas(o)) or not canvas[1] or canvas[2]:
        return None
    (iw, ih), (left, top, right, bottom), *_ = canvas
    x, y, rw, rh = raw.get("region") or (0, 0, 1, 1)
    x, y, rw, rh = x * iw, y * ih, rw * iw, rh * ih
    across, down = o["box"][2] * frame[0], o["box"][3] * frame[1]
    if o["fit"] == "cover" and abs(across * rh - down * rw) > .01 * across * rh:
        return None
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


def _paired(one, other):
    """Whether two pictures stand side by side or one above the other, as before and after do: in line, with less than one of them between."""
    return any(abs(one[i] - other[i]) + abs(one[i + 2] - other[i + 2]) < .1 * (one[i + 2] - one[i])
               and max(one[j], other[j]) - min(one[j + 2], other[j + 2]) < min(one[j + 2] - one[j], other[j + 2] - other[j])
               for i, j in ((0, 1), (1, 0)))


def _moved(rect, step):
    k, dx, dy = step
    return rect[0] * k + dx, rect[1] * k + dy, rect[2] * k + dx, rect[3] * k + dy


def _around(rects):
    return min(r[0] for r in rects), min(r[1] for r in rects), max(r[2] for r in rects), max(r[3] for r in rects)


def _groups(layers, w, h):
    """The layers to move, those drawn on one another or paired as one group and those nearest to the top or bottom first. A split
    screen, a cutaway and a band from side to side keep their share of the frame, and so does what is drawn on them."""
    share = lambda layer: max((r[2] - r[0]) * (r[3] - r[1]) for r in layer.was) / (w * h)
    layers = [layer for layer in layers if not layer.picture or share(layer) < .9]
    small = lambda layer: not layer.picture or (
        sum(share(other) for other in layers if other.picture and _together(layer.now, other.now)) <= SMALL
        and all(_is_small((r[2] - r[0]) / w, (r[3] - r[1]) / h) for r in layer.was))
    groups = []
    for layer in layers:
        meets = lambda other: _together(layer.now, other.now) and any(
            _hit(a, b) or layer.picture and other.picture and _paired(a, b) for a in layer.was for b in other.was)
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
        return [[room.spot(group, rect, was, factor, others) for rect, was in zip(group[0].rects, group[0].was)]]
    rect, was = (_around([rect for rects in ends for rect in rects]) for ends in zip(*((layer.rects, layer.was) for layer in group)))
    step = room.spot(group, rect, was, factor, others)
    return [[step] * len(layer.rects) for layer in group]


def showing(clip, n, block, cancel=None, k=None):
    """The part of a shot's picture that the frame shows at the shot's k-th frame, or in its middle, as shares, and where, in pixels:
    (left, top, right, bottom)."""
    path, (w, h) = clip.get("source") or clip.get("image"), n["size"]
    if not path:
        return None
    part, size, k = (0, 0, 1, 1), None, clip["frames"] // 2 if k is None else k
    if window := clip.get("auto_window"):
        pw, ph = (probe(path)[side] for side in ("width", "height"))
        x, y, *size = window
        part = x / pw, y / ph, (x + size[0]) / pw, (y + size[1]) / ph
    else:
        pw, ph = auto_frame.picture_size(clip, cancel)
        if (safe := clip.get("caption_safe")) and block:
            if safe == "lower_third" and .45 <= block[0] < block[1] <= .70:
                return part, (0, 0, w, h)
            if block[0] > .32:  # above the first line
                room = int((block[0] - .025) * h) // 2 * 2
                wide, high = media.fitted_size((pw, ph), (w, room), div=2)
                x, y = (w - wide) / 2, min(room - high, (h - high) / 2) if h >= w else (room - high) / 2
                return part, (x, y, x + wide, y + high)
        if clip["fit"] in ("pad", "blur"):
            size = pw, ph
        else:
            part = render.crop_window(clip, (w, h), (pw, ph), k, float(timeline.rate(n)))
            if follow.moves(clip):
                _, native, window = render.follow_plan(clip, (w, h))
                size = (w, round(round(w / window / 2) * ph / pw) * 2) if window > native + .01 else None
    x, y, across, down = render.placed_region(tuple(size), (w, h), block) if size else (0, 0, 1, 1)
    return part, (x * w, y * h, (x + across) * w, (y + down) * h)


def _on_frame(part, shown):
    """Where a frame draws a part of a picture that `showing` describes."""
    (left, top, right, bottom), (x0, y0, x1, y1) = shown
    across, down = (x1 - x0) / (right - left), (y1 - y0) / (bottom - top)
    return x0 + (part[0] - left) * across, y0 + (part[1] - top) * down, x0 + (part[2] - left) * across, y0 + (part[3] - top) * down


class _Room:
    """The new frame, with everything a layer has to stay clear of."""

    def __init__(self, now, before, cues, saved_block, layers, others, cancel):
        self.old = before["size"]
        self.w, self.h = w, h = now["size"]
        self.phone = captioning.feed(w, h)
        look = captioning.caption_look(now)
        lowest = lambda n, look: look["bottom"] * n["size"][1] - .55 * look["size"] - look["outline"]
        top, bottom = block = captioning.caption_box(now, look, look["rows"])
        speech = now["captions"] is not False and (cues or now["captions"])
        shown = [{"start": 0, "end": math.inf}] if speech else [{"start": a, "end": b} for a, b, _ in now["subtitles"]]
        if shown:  # the block keeps room for rows that a line may not need
            top = review_frames.captions_top(now, speech, cancel) or top
        self.captions = [(span, (look["left"], top * h, w - look["right"], bottom * h)) for span in shown]
        self.caption_block = block if shown else None
        # the middle of the lowest row: across and down in the saved movie, and down here
        was = captioning.caption_look(before)
        self.row = ((was["left"] + self.old[0] - was["right"]) / 2, lowest(before, was), lowest(now, look)) if shown else None
        self.edges = []  # of pictures that leave bars
        self.products = []  # on a plain background that goes on over the bars, with their place in the saved movie
        for clip, (start, end) in zip(now["video"], timeline.times(now)):
            if not (place := showing(clip, now, self.caption_block, cancel)):
                continue
            span = {"start": start, "end": end}
            if not clip.get("auto_window"):
                self.edges.append((span, place[1]))
            elif was := next((was for was in before["video"] if was.get("source") == clip["source"]
                              and was.get("in", 0) < clip["out"] and clip["in"] < was.get("out", 0)), None):
                part = auto_frame.product(clip, probe(clip["source"]), (w, h))
                self.products.append((span, _on_frame(part, place), _on_frame(part, showing(was, before, saved_block, cancel))))
        self.blocks = [(layer.now, _moved(layer.rects[0], self.title_step(layer))) for layer in layers if layer.named]
        for o in others:
            if o["kind"] != "text":
                x, y, across, down = o["box"]
                if across * down <= SMALL:
                    self.blocks.append((o, (x * w, y * h, (x + across) * w, (y + down) * h)))
            elif "panel_box" not in o and (bounds := review_frames.title_bounds(now, o, cancel)):
                x, y = captioning.text_anchor(o)[0] * w, captioning.text_y(o, now, self.caption_block) * h
                self.blocks.append((o, (x + bounds[0], y + bounds[1], x + bounds[2], y + bounds[3])))

    def title_step(self, title):
        x, y = captioning.text_anchor(title.now)[0], captioning.text_y(title.now, {"size": [self.w, self.h]}, self.caption_block)
        return title.ratio, x * self.w - title.anchor[0] * title.ratio, y * self.h - title.anchor[1] * title.ratio

    def taken(self, group, moves):
        """Whether a group comes too close to a product or to another layer. Those it covered in the saved movie are in it."""
        own = [layer.now for layer in group]
        blocks = [(other, block) for other, block in self.blocks if not any(other is one for one in own)]
        blocks += [(span, place) for span, place, was in self.products
                   if not any(_hit(rect, was) for layer in group for rect in layer.rects)]
        return any(_together(layer.now, other) and _hit(_moved(rect, step), block, GAP / 2 * self.h)
                   for layer, steps in zip(group, moves) for rect, step in zip(layer.rects, steps) for other, block in blocks)

    def spot(self, group, rect, was, factor, others):
        """The scale and shift that bring a rectangle of the saved movie to its place in this frame. It `was` smaller there if a
        title takes another line here."""
        (ow, oh), w, h, (a, b, c, d) = self.old, self.w, self.h, rect
        if any(layer.picture for layer in group):
            k = min(factor * min(w, h) / min(ow, oh), .88 * w / (c - a), .5 * h / (d - b))
        else:
            k = factor * group[0].ratio
        across, down = (c - a) * k, (d - b) * k
        # What touches an edge of the frame stays on it. A phone app draws its own text along the top, over the bottom
        # quarter and down the right side.
        left, top, right, bottom = was
        roof = 0 if top < .005 * oh else max(.08 * h, .12 * h - down / 2) if self.phone else min(top / oh, .03) * h
        floor = h if bottom > .995 * oh else .74 * h if self.phone else h - min(1 - bottom / oh, .03) * h
        x = _along(a, c, ow, w, k, min(left / ow, .03) * w, w - min(1 - right / ow, .03) * w)
        y = _along(b, d, oh, h, k, roof, floor)
        meets = lambda span: any(_together(span, layer.now) for layer in group)
        captions = [block for span, block in self.captions if meets(span)]
        if captions and a < self.row[0] < c and b < self.row[1] < d:  # a backing for the captions goes with them
            y = self.row[2] + (b - self.row[1]) * k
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
