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

from . import media, render, review_frames, review_intent, self_review, timeline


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
    bounds = frames[0], frames[-1] + 1
    pic, origin = render.picture_window(n, *bounds)
    with tempfile.TemporaryDirectory() as tmp:
        inputs, graph = render.picture_graph(n, pic, origin, ([], None), bounds, tmp)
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

    position = title["position"]
    current = texture(.5 if isinstance(position, str) else position[0], render.text_y(title, n, None))
    if current is None or np.median(current) < 8:
        return []
    choices = []
    for option in options:
        area = texture(*option.values)
        if area is not None and np.all(area < current) and np.median(area) < .5 * np.median(current):
            choices.append((area.mean(), option))
    return [min(choices, key=lambda item: item[0])[1]] if choices else []


def previews(n, tl, original, options, intent, cancel):
    """Return the original and up to two meaningful alternatives for a single decision."""
    first = options[0]
    frames = sample_frames(n, first)
    w, h = n["size"]
    scale = min(288 / max(w, h), (48000 / (w * h)) ** .5)
    size = max(1, round(w * scale)), max(1, round(h * scale))
    baseline = review_frames._sample(original, frames, size, cancel)
    base = dict(zip(frames, baseline, strict=True))
    takes = [Take(base)]
    controls = self_review.choices(n, frames)
    if first.target not in controls:
        return takes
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
        # At least three samples are in the target span. The other two provide context.
        witness = frames[len(frames) // 2]
        if option.move == "frame" and not intent.wide:
            shot = n["video"][int(option.target[1:]) - 1]
            content = [base[f] for f in frames if shot["start"] <= f < shot["start"] + shot["frames"]]
            if _edge_detail(content) or not (intent.close or intent.payoff or _room(content)):
                continue
        delta, window = self_review.edit(option.answer(witness, "Preview"), controls, frames, tl, n)
        candidate = timeline.normalize({**tl, **delta})
        if (candidate["fps"], candidate["frames"], candidate["size"]) != (n["fps"], n["frames"], n["size"]):
            continue
        changed = [f for f in frames if window[0] <= f < window[1]]
        pictures = render_samples(candidate, changed, size, cancel)
        evidence = tuple(f for f in changed if _visible(base[f], pictures[f]))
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
            "Which cut would you deliver for the brief? Require a clear visible gain in focus, story, timing "
            "or payoff. Respect restraint. Tie for style alone. Use unsure for insufficient evidence. "
            "Risk is true if a strength, legibility, continuity or constraint could be lost. Ignore sound. "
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
