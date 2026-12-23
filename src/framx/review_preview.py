"""Preview a bounded visual edit directly from the export graph, without mixing or encoding."""
import hashlib
import io
import secrets
import threading
import time
from collections import OrderedDict
import tempfile
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import captioning, media, render, review_frames, review_intent, self_review, smooth, timeline


@dataclass
class Take:
    pictures: dict[int, Image.Image]
    option: review_intent.Option | None = None
    evidence: tuple[int, ...] = ()


def sample_frames(n, option):
    """Sample both sides of the choice, plus context. Keep all labels on the export clock."""
    rate, total = timeline.rate(n), n["frames"]
    points = set()

    def add(x):
        points.add(min(total - 1, max(0, round(x))))

    if option.move == "camera":
        return [round((total - 1) * i / 4) for i in range(5)]
    if option.move == "balance":
        return sorted({round((total - 1) * f) for f in (.05, .26, .5, .74, .95)})
    if option.move == "title":
        start, end = option.values[:2]
        a, b = timeline.overlay_frames(dict(start=start, end=end), rate)
        for f in (.2, .8):
            add(a + (b - a - 1) * f)
        for f in (.1, .9, .4, .6, .25, .75):
            if len(points) < 4 and all(abs(k - f * total) > .085 * total for k in points):
                add(f * total)
        return sorted(points)
    if option.move in ("place", "time"):
        a, b = timeline.overlay_frames(n["overlays"][0], rate)
        edge = (b - a - 1) * .15
        if option.move == "time":
            edge = min(edge, (option.values[1] - option.values[0]) * rate / 2)
        for point in (a + edge, (a + b - 1) / 2, b - 1 - edge):
            add(point)
    elif option.move == "pace":
        cut = n["video"][1]["start"]
        new = round(rate * option.values[0])
        for k in (new - rate / 5, (new + cut) / 2, cut + rate / 5):
            add(k)
    else:
        shot = n["video"][int(option.target[1:]) - 1]
        for fraction in (.13, .52, .9):
            add(shot["start"] + (shot["frames"] - 1) * fraction)
    for fraction in (.08, .92, .33, .67):
        if len(points) < 5 and all(abs(f - fraction * total) > .055 * total for f in points):
            add(fraction * total)
    return sorted(points)


def render_samples(n, frames, size, cancel):
    """No movie or stream is written. FFmpeg emits only the chosen downscaled RGB frames."""
    media.check_cancel(cancel)
    if (not review_intent.eligible(n) or not frames or len(frames) > 5 or frames != sorted(set(frames))
            or not 0 <= frames[0] <= frames[-1] < n["frames"]):
        raise ValueError("The selected preview is outside the edit.")
    bounds, n = (frames[0], frames[-1] + 1), smooth.sketch(n)
    pic, origin = render.picture_window(n, *bounds)
    with tempfile.TemporaryDirectory() as tmp:
        inputs, graph = render.picture_graph(n, pic, origin, ([], None), bounds, tmp, cancel=cancel)
        samples = review_frames.samples(inputs, [f - bounds[0] for f in frames], size, cancel, graph=graph, cwd=tmp)
    return dict(zip(frames, samples, strict=True))


def _visible(old, new):
    """Small compression residuals alone are insufficient evidence of a changed picture."""
    delta = np.abs(np.asarray(new, dtype=np.int16) - np.asarray(old, dtype=np.int16))
    return np.count_nonzero(delta.max(axis=2) > 32) >= max(12, delta.shape[0] * delta.shape[1] * .0008)


def _room(pictures):
    """For an unrequested push, require detail concentrated away from the edges."""
    center, surround = [], []
    for picture in pictures:
        gray = np.asarray(picture.convert("L").resize((60, 48)), dtype=np.float32)
        gradient = np.hypot(*np.gradient(gray))
        inner = gradient[9:-9, 12:-12]
        center.append(inner.mean())
        surround.append((gradient.sum() - inner.sum()) / (gradient.size - inner.size))
    return np.median(center) > max(3, np.median(surround) * 1.6)


def _edge_detail(pictures):
    """A push can cut a moving subject even when most detail is near the center."""
    for picture in pictures:
        gray = np.asarray(picture.convert("L").resize((80, 60)), dtype=np.float32)
        gradient = np.hypot(*np.gradient(gray))
        # Inspect the outer tenth, roughly the new crop plus a small safety margin.
        threshold = max(20, 1.25 * np.quantile(gradient, .99))
        gradient[6:-6, 8:-8] = 0
        if gradient.max() > threshold:
            return True
    return False


def _negative_space(n, frames, size, options, bounds, cancel):
    """Move an off-center title only when the clean footage shows a consistently quieter area."""
    title = n["overlays"][0]
    a, b = timeline.overlay_frames(title, timeline.rate(n))
    visible = [f for f in frames if a <= f < b]
    background = render_samples(dict(n, overlays=[]), visible, size, cancel)
    gradients = [np.hypot(*np.gradient(np.asarray(im.convert("L"), dtype=np.float32)))
                 for im in background.values()]
    w, h = n["size"]
    left, top, right, bottom = bounds

    def texture(x, y):
        # Include a little breathing room around the actual glyph and backing box.
        x1, x2 = [round((x + dx / w) * size[0]) for dx in (left, right)]
        y1, y2 = [round((y + dy / h) * size[1]) for dy in (top, bottom)]
        if x1 < 3 or y1 < 3 or x2 > size[0] - 3 or y2 > size[1] - 3:
            return None
        return np.array([g[y1-2:y2+2, x1-2:x2+2].mean() for g in gradients])

    current = texture(captioning.text_anchor(title)[0], captioning.text_y(title, n, None))
    if current is None or np.median(current) < 8:
        return []
    choices = []
    for option in options:
        area = texture(*option.values)
        if area is not None and np.all(area < current) and np.median(area) < .5 * np.median(current):
            choices.append((area.mean(), option))
    return [min(choices, key=lambda item: item[0])[1]] if choices else []


def _compose_title(n, frames, size, option, cancel):
    """Read the clean picture under a larger title before using any new space."""
    start, end, scale, fade, x, y = option.values
    title = dict(n["overlays"][0], size=scale, start=start, end=end, fade=fade, background=None)
    bounds = review_frames.title_bounds(n, title, cancel)
    if not bounds or min(size) < 32:
        return []
    w, h = n["size"]
    left, top, right, bottom = bounds
    if right - left > .7 * w or bottom - top > .17 * min(w, h):
        return []
    a, b = timeline.overlay_frames(title, timeline.rate(n))
    visible = [f for f in frames if a <= f < b]
    if len(visible) < 2:
        return []
    # Off-center placement may have been part of a deliberate composition.
    positions = [(x, y)]
    if .38 < y < .62 and abs(.5 - x) < .12:
        positions.extend([(.5, .19), (.5, .8)])
    areas = []
    for px, py in positions:
        box = (px + left / w, py + top / h, px + right / w, py + bottom / h)
        if min(box[0], box[1], 1 - box[2], 1 - box[3]) >= .055:
            areas.append(((px, py), box))
    if not areas:
        return []
    clean = render_samples(dict(n, overlays=[]), visible, size, cancel)
    light = np.stack([np.asarray(p.convert("L"), dtype=np.float32) for p in clean.values()])
    detail = np.hypot(*np.gradient(light, axis=(1, 2)))

    def cost(item):
        (px, py), box = item
        x0, y0, x1, y1 = [round(z * side) for z, side in zip(box, size * 2)]
        region = np.s_[:, y0-2:y1+2, x0-2:x1+2]
        # White type needs contrast throughout. Avoid covering the subject's central action.
        texture = detail[region].mean(axis=(1, 2))
        glare = (light[region] > 186).mean(axis=(1, 2))
        return float((texture + 14 * glare).max()) + (5 if .35 < py < .65 else 0)

    (px, py), _ = min(areas, key=cost)
    return [review_intent.Option("title", "t1", (start, end, scale, fade, px, py))]


def _recenter(n, pictures):
    """Keep the authored move. Shift a narrow crop only for sustained motion at the same edge."""
    gray = np.stack([np.asarray(p.convert("L").resize((90, 120)), dtype=np.float32) for p in pictures])
    motion = np.maximum(0, np.abs(np.diff(gray, axis=0)) - 12).mean(axis=1)
    if motion.mean() < 4 or motion.mean(axis=1).min() < 1:
        return []
    centers = np.average(np.broadcast_to(np.arange(90) + .5, motion.shape), axis=1, weights=motion) / 90
    direction = np.sign(np.mean(centers) - .5)
    near, far = motion[:, :15].mean(), motion[:, -15:].mean()
    if (np.min(direction * (centers - .5)) < .065 or max(near, far) < 2 * min(near, far)
            or direction * (far - near) <= 0):
        return []
    shot = n["video"][0]
    info = media.probe(shot["source"])
    fraction = n["size"][0] / n["size"][1] * info["height"] / info["width"]
    x, y = shot["focus"]
    shift = float(np.clip(np.mean(centers) - .5, -.15, .15)) * fraction / max(shot["zoom"])
    if fraction > .8 or not fraction / 2 <= x + shift <= 1 - fraction / 2:
        return []
    return [review_intent.Option("frame", "v1", (round(x + shift, 4), y, *shot["zoom"]))]


def _moving(pictures, axis, sign, cancel):
    """Require a sustained camera move across the frame, not just a moving subject."""
    import cv2
    size = np.array(pictures[0].size)
    if min(size) < 48:
        return False
    old = np.asarray(pictures[0].convert("L"))
    steps = []
    crossings = 0
    for image in pictures[1:]:
        media.check_cancel(cancel)
        new = np.asarray(image.convert("L"))
        points = cv2.goodFeaturesToTrack(old, 100, .015, 7)
        if points is not None and len(points) >= 12:
            end, found, error = cv2.calcOpticalFlowPyrLK(old, new, points, None)
            good = (found[:, 0] > 0) & (error[:, 0] < 20)
            if good.sum() >= max(10, len(points) * .5):
                # The landscape travels opposite the camera. Require support across both axes.
                start = points[good, 0]
                motion = (start - end[good, 0]) / size
                step = np.median(motion, axis=0)
                residual = np.linalg.norm(motion - step, axis=1)
                edge = ((start / size < .15) | (start / size > .85)).any(axis=1)
                if (edge & (residual > .04)).sum() >= 4:
                    crossings += 1
                    if crossings >= 2:
                        return False
                agree = residual < .018
                if agree.mean() >= .6 and np.all(np.ptp(start[agree], axis=0) > .45 * size):
                    steps.append(step)
        old = new
    if len(steps) < 10:
        return False
    along = np.array(steps)[:, axis] * sign
    across = np.array(steps)[:, 1 - axis]
    return (along.sum() >= .065 and (along > .001).sum() >= 8 and along.min() > -.006
            and along.sum() > 1.5 * np.abs(across).sum())


def _opening(n, axis, sign):
    """Start farther back along the measured path. Keep the last crop exactly in place."""
    shot = n["video"][0]
    info = media.probe(shot["source"])
    size = info["width"], info["height"]
    start, end = shot["zoom"] or (1., 1.)
    zoom = min(1.30, max(1.16, round(start + .12, 3)))
    if zoom <= start:
        return []

    def window(clip, frame):
        return np.array(render.crop_window(clip, n["size"], size, frame, float(timeline.rate(n))))

    first, last = window(shot, 0), window(shot, shot["frames"] - 1)
    anchor = list(shot["focus"])
    anchor[axis] = 0. if sign == 1 else 1.
    for focus in (anchor, shot["focus"]):
        candidate = dict(shot, focus=focus, zoom=[zoom, end])
        if not np.allclose(last, window(candidate, shot["frames"] - 1), atol=1e-9, rtol=0):
            continue
        shift = (first - window(candidate, 0)).reshape(2, 2).mean(axis=0) / (first[2:] - first[:2])
        if sign * shift[axis] >= .025 and abs(shift[1 - axis]) < abs(shift[axis]):
            return [review_intent.Option("frame", "v1", (*focus, zoom, end))]
    return []


def previews(n, tl, original, options, intent, cancel):
    """Return the original and up to two meaningful alternatives for a single decision."""
    first = options[0]
    frames = sample_frames(n, first)
    w, h = n["size"]
    scale = min(256 / max(w, h), (40000 / (w * h)) ** .5)
    size = max(1, round(w * scale)), max(1, round(h * scale))
    camera = first.move == "camera"
    if camera:
        # Measure locally at four times the cadence of the five matched moments sent to the voter.
        dense = [round((n["frames"] - 1) * i / 16) for i in range(17)]
        pictures = review_frames._sample(original, dense, size, cancel)
        baseline = pictures[::4]
    else:
        baseline = review_frames._sample(original, frames, size, cancel)
    base = dict(zip(frames, baseline, strict=True))
    takes = [Take(base)]
    controls = self_review.choices(n, frames)
    if first.target not in controls:
        return takes
    if camera:
        options = _opening(n, *first.values)
        if not options or not _moving(pictures, *first.values, cancel):
            return takes
        first = options[0]
    elif first.move == "balance":
        options = _recenter(n, baseline)
        if not options:
            return takes
        first = options[0]
    elif (first.move == "frame" and first.values[2:] == (1, 1) and not intent.wide
          and "place" not in intent.locked and len(n["video"]) == 1 and w <= h):
        # When the action stays on one side, also compare keeping the zoom and shifting the crop.
        options = options + _recenter(n, baseline)
    if first.move == "title":
        options = _compose_title(n, frames, size, first, cancel)
    if first.move == "place":
        bounds = review_frames.title_bounds(n, n["overlays"][0], cancel)
        if not bounds or min(size) < 16:
            return takes
        options = [o for o in options if review_frames.fits_at(n, bounds, o.values)]
        if options and first.values[0] != .5:
            options = _negative_space(n, frames, size, options, bounds, cancel)
    for option in options[:2]:
        media.check_cancel(cancel)
        if (option.move, option.target) != (first.move, first.target):
            continue
        witness = frames[len(frames) // 2]
        if option.move == "title":
            start, end = option.values[:2]
            witness = min(frames, key=lambda k: abs(k - timeline.rate(n) * (start + end) / 2))
        # Removing a zoom at its existing anchor restores the edges. Only screen tighter crops.
        # During a pan the landscape naturally crosses the frame. _moving screens independent edge motion.
        if option.move == "frame" and not camera and not intent.wide and option.values[2:] != (1, 1):
            shot = n["video"][int(option.target[1:]) - 1]
            content = [base[f] for f in frames if shot["start"] <= f < shot["start"] + shot["frames"]]
            if (tuple(shot["zoom"] or (1, 1)) != option.values[2:]
                    and (_edge_detail(content) or not (intent.close or intent.payoff or _room(content)))):
                continue
        delta, window = review_intent.apply(option, witness, controls, frames, tl, n)
        candidate = timeline.normalize({**tl, **delta})
        if (candidate["fps"], candidate["frames"], candidate["size"]) != (n["fps"], n["frames"], n["size"]):
            continue
        changed = [f for f in frames if window[0] <= f < window[1]]
        pictures = render_samples(candidate, changed, size, cancel)
        evidence = tuple(f for f in changed if _visible(base[f], pictures[f]))
        if camera:
            # An ending cannot justify changing the opening. Screen the rendered endpoint as well.
            if np.abs(np.asarray(base[frames[-1]], dtype=np.int16) - np.asarray(pictures[frames[-1]])).mean() > 4:
                continue
            evidence = tuple(f for f in evidence if f <= frames[2])
        if evidence and not any(all(not _visible(t.pictures[f], pictures[f]) for f in changed) for t in takes[1:]):
            takes.append(Take(base | pictures, option, evidence))
    return takes


def sheet(n, ordered):
    """One time per row. Anonymous versions share scale, compression and chronology."""
    frames = list(ordered[0].pictures)
    w, h = ordered[0].pictures[frames[0]].size
    cell = max(w, 116)
    board = Image.new("RGB", (len(ordered) * cell, len(frames) * (h + 20)), "#191919")
    draw, font = ImageDraw.Draw(board), ImageFont.load_default(size=14)
    for i, f in enumerate(frames):
        y = i * (h + 20)
        for j, take in enumerate(ordered):
            x = j * cell
            draw.text((x + 4, y + 2), f"{'ABC'[j]}   F{f}   {float(f / timeline.rate(n)):.2f}s", font=font)
            board.paste(take.pictures[f], (x + (cell - w) // 2, y + 20))
    image = io.BytesIO()
    board.save(image, "JPEG", quality=89)
    return image.getvalue()


def matches(take, path, cancel):
    """The offered export must reproduce the preview that earned the vote."""
    frames = list(take.pictures)
    size = take.pictures[frames[0]].size
    final = review_frames._sample(path, frames, size, cancel)
    for f, image in zip(frames, final, strict=True):
        delta = np.abs(np.asarray(image, dtype=np.int16) - np.asarray(take.pictures[f], dtype=np.int16))
        if delta.mean() > 4 or (delta.max(axis=2) > 32).mean() > .005:
            return False
    return True


# Cache the decision only within this process. Do not retain pictures, paths or a copy of the brief.
_votes = OrderedDict()
_lock = threading.Lock()


def _key(proposal, takes):
    meta = proposal.run.meta
    h = hashlib.sha256()
    for part in (proposal.request_text, proposal.rules, proposal.body, proposal.saved,
                 sorted(proposal.base_versions.items()),
                 meta["agent"], meta["model"], meta["effort"]):
        h.update(repr(part).encode())
        h.update(b"\0")
    for take in takes:
        h.update(repr((take.option, take.evidence, list(take.pictures))).encode())
        for image in take.pictures.values():
            h.update(image.tobytes())
    return h.digest()


def order(count):
    return secrets.SystemRandom().sample(range(count), count)


def vote(proposal, n, takes, ask):
    """A single, blinded choice. Resolve a letter to an edit only after validating the response."""
    key = _key(proposal, takes)
    frames = list(takes[0].pictures)
    with _lock:
        while _votes and next(iter(_votes.values()))[0] < time.monotonic() - 600:
            _votes.popitem(last=False)
        saved = _votes.get(key)
    media.check_cancel(proposal.run.cancel_event)
    if saved:
        proposal.stats["cached"] = True
        _, index, frame, reason = saved
    else:
        indices = order(len(takes))
        labels = "ABC"[:len(takes)]
        choices = [*labels, "tie", "unsure"]
        prompt = (
            f"Same short film, anonymous columns {'/'.join(labels)}. Each row is one instant, top to bottom. "
            "Which cut serves the brief best? Require visibly better storytelling, subject, title readability "
            "or timing. Protect reading time and the intended mood. Tie for taste alone. Unsure if evidence is thin. "
            "Risk is true for any regression or broken constraint. Ignore sound. "
            'Return JSON {"choice":one column letter or "tie" or "unsure","risk":boolean,'
            '"frame":F number showing the difference,"reason":one short visible reason in the brief language}. '
            f"Length {n['duration']}s. Original brief\n{proposal.request_text}"
        )
        schema = self_review._schema(choice={"type": "string", "enum": choices}, risk={"type": "boolean"},
                                     frame=self_review.FRAME, reason=self_review.TEXT)
        answer = ask(prompt, schema, sheet(n, [takes[i] for i in indices]))
        self_review._cited(answer, frames, schema)
        choice, frame, reason = answer["choice"], answer["frame"], answer["reason"]
        if choice not in choices or type(answer["risk"]) is not bool:
            raise ValueError("Invalid preview vote. Your edit is unchanged.")
        index = indices[labels.index(choice)] if choice in labels and not answer["risk"] else 0
        with _lock:
            _votes.pop(key, None)
            _votes[key] = (time.monotonic(), index, frame, reason)
            if len(_votes) > 32:
                _votes.popitem(last=False)
    if not index or frame not in takes[index].evidence:
        return None, None
    take = takes[index]
    return take, take.option.answer(frame, reason)
