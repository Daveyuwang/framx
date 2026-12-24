"""Browse footage immediately. A shot boundary and a candidate picture are different evidence."""
import re

import numpy as np

from . import edit, media, shot_changes


def shots(path, meta, cancel):
    """Use cached labels when available. A first contact sheet needs no speech or vision models."""
    try:
        return edit.Index(path).shots
    except LookupError:
        return shot_changes.shots(path, meta, cancel)


def moments(cuts, limit=20):
    """Give long takes extra samples. Dissolves and pans need more than a midpoint."""
    if len(cuts) > limit:
        return [round(sum(cuts[i])/2, 3) for i in np.linspace(0, len(cuts)-1, limit).round().astype(int)]
    counts = [1] * len(cuts)
    while cuts and sum(counts) < limit:
        gaps = [(b-a)/n for (a,b), n in zip(cuts, counts)]
        i = int(np.argmax(gaps))
        if gaps[i] < 10:
            break
        counts[i] += 1
    return [round(a + (b-a)*(i+.5)/n, 3) for (a,b), n in zip(cuts, counts) for i in range(n)]


def active_area(images):
    """Suggest an inset only for black margins observed repeatedly at opposite edges."""
    bounds = []
    for y in images:
        h, w = y.shape
        # A credit card or a fade to black is insufficient evidence for a crop.
        lit = y > 26
        if lit.mean() < .12:
            continue
        ys = np.flatnonzero(lit.sum(axis=1) > w * .10)
        xs = np.flatnonzero(lit.sum(axis=0) > h * .10)
        if len(xs) and len(ys):
            bounds.append([xs[0], w-xs[-1]-1, ys[0], h-ys[-1]-1])
    if len(bounds) < 3:
        return None

    def inset(a, b, length):
        # Keep a small allowance for codec noise. Asymmetric or unstable edges are not bars.
        left, right = np.asarray(bounds)[:, [a,b]].T
        pad = int(round(np.median(np.minimum(left,right))))
        if pad < 2 or pad > .27*length:
            return 0
        good = (abs(left-pad) <= max(3, .12*pad)) & (abs(right-pad) <= max(3, .12*pad))
        if good.mean() < .75:
            return 0
        return min((pad + 3)//2*2, length//4)

    x, y = inset(0,1,w), inset(2,3,h)
    if x or y:
        return [round(v, 7) for v in (x/w, y/h, 1-2*x/w, 1-2*y/h)]


def _margin_detail(images, region):
    """Separate stable small corner material from picture or subtitles in the bars."""
    h, w = images[0].shape
    left, top, width, height = region
    # Exclude the few pixels at the inner edge that bar detection trims to
    # remove codec noise. Evidence is from the same sampled frames as the crop.
    lit = np.stack(images) > 42
    x, y = max(0, round(w*left)-4), max(0, round(h*top)-4)
    lit[:, y:h-y, x:w-x] = False
    minimum = max(10, round(w*h*.00012))
    if lit.sum((1, 2)).max() < minimum:
        return {}
    # Conservative about moving or multiple marks. Don't invent a single badge
    # from e.g. a subtitle, timestamp, credits or a change of aspect ratio.
    stable = lit.mean(0) >= .8
    varying = ((lit != stable).sum((1, 2)) > stable.sum() * .3).any()
    yy, xx = np.nonzero(stable)
    if not varying and len(xx) >= minimum:
        l, r = max(0, int(xx.min())-3), min(w, int(xx.max())+4)
        t, b = max(0, int(yy.min())-3), min(h, int(yy.max())+4)
        if ((r <= .33*w or l >= .67*w) and (b <= .3*h or t >= .7*h)
                and 8 <= r-l <= .22*w and 7 <= b-t <= .14*h and (r <= x or l >= w-x or b <= y or t >= h-y)):
            return {"margin_mark": [round(v, 7) for v in (l/w, t/h, (r-l)/w, (b-t)/h)]}
    return {"margin_warning": "Content in the black margins may be cut off. Check the source before cropping."}


def margins(path, meta, times, cancel):
    """Measure a bounded sample at up to 640 pixels wide. Never crop without a request."""
    if not times or min(meta["width"], meta["height"]) < 64 or meta.get("hdr"):
        return None
    from PIL import Image
    import io
    samples = times if len(times) <= 7 else [times[i] for i in np.linspace(0, len(times)-1, 7).round().astype(int)]
    if len(samples) < 3:
        samples = [meta["duration"] * t for t in (.15, .5, .85)]
    try:
        width = min(meta["width"], 640)
        frames = media.frames(path, samples, width=width, cancel=cancel)
        images = [np.asarray(Image.open(io.BytesIO(data)).convert("L")) for _, data in frames]
        if region := active_area(images):
            return {"active_region": region, **_margin_detail(images, region)}
    except (OSError, ValueError, RuntimeError):
        media.check_cancel(cancel)
        return None


def place_credit(request):
    """Keep a rescued credit clear of an added corner title. Respect manual placement."""
    overlays = request.get("overlays", [])
    corners = {"upper right": [.8, .035, .17, .085], "upper left": [.03, .035, .17, .085]}
    marks = [o for o in overlays if o.get("margin_credit") and o.get("box") in corners.values()]
    if not marks:
        return {}
    taken = {str(o.get("position", "")).lower().replace(" ", "-").replace("_", "-")
             for o in overlays if "text" in o}
    if {"top-left", "top-right"} <= taken:
        return {"margin_warning": "Both top corners have text. Check the retained credit and move its box if needed."}
    if "top-right" in taken or "top-left" in taken:
        side = "upper left" if "top-right" in taken else "upper right"
        box = corners[side]
        if any(o["box"] != box for o in marks):
            for o in marks:
                o["box"] = box.copy()
            return {"margin_corner": side}
    return {}


def unbox(request, info, cancel, manual=None):
    """Remove a stable matte on request. A corner mark remains a source-backed layer."""
    from . import timeline

    clips = request["video"]
    # Inspect the actual selection, which may differ from the contact sheet.
    spans = np.asarray([[c["in"], c["out"]] for c in clips])
    lengths = spans[:, 1] - spans[:, 0]
    ends = np.cumsum(lengths)
    offsets = np.linspace(.07, .93, min(7, max(3, len(clips)*2+1))) * ends[-1]
    indices = np.searchsorted(ends, offsets)
    samples = (spans[indices, 1] - (ends[indices]-offsets)).tolist()
    finding = margins(clips[0]["source"], info, samples, cancel)
    if manual is not None:
        if not finding:
            return {}
        # A crop found in source pixels and a crop measured on the contact
        # sheet differ by a few pixels at the matte edge. Require all four
        # edges to coincide. A deliberate close-up keeps its own framing.
        x, y, w, h = manual
        l, t, cw, ch = finding["active_region"]
        tol = 4 / min(info["width"], 640)
        if (max(abs(x-l), abs(x+w-l-cw)) > tol
                or max(abs(y-t), abs(y+h-t-ch)) > tol * info["width"] / info["height"]):
            return {}
        if not (mark := finding.get("margin_mark")):
            return finding if finding.get("margin_warning") else {}
        a, b, mw, mh = mark
        if not (a+mw <= x or b+mh <= y or x+w <= a or y+h <= b):
            return {}
        if any(not .25 <= c.get("speed", 1) <= 4 for c in clips):
            return {"margin_warning": "Check a possible credit outside the crop. Its speed cannot be matched."}
    if not finding:
        raise ValueError('region="active" needs consistent black bars. Inspect the footage and specify a region or omit it.')
    if warning := finding.get("margin_warning"):
        raise ValueError(warning + " Give an explicit region and place affected elements by hand.")
    region = manual if manual is not None else finding["active_region"]
    for c in clips:
        c["region"] = region
    if manual is None:
        w, h = (2*round(d*r/2) for d, r in zip((info["width"], info["height"]), region[2:]))
        if not request.get("size"):
            request["size"] = f"{w}x{h}"
        elif request.get("fit") == "auto":
            # Removing a matte often leaves a few source pixels of aspect mismatch.
            # For a near match fill the canvas without reintroducing two blurred strips.
            dims = re.fullmatch(r"\s*(\d{2,5})\s*[xX]\s*(\d{2,5})\s*", str(request["size"]))
            if dims:
                tw, th = (int(x)//2*2 for x in dims.groups())
                a, b = tw*h, th*w
                if 0 < min(a, b) and min(a, b) >= .98*max(a, b):
                    request["fit"] = "crop"
                    finding["matte_fill"] = True
    if mark := finding.get("margin_mark"):
        # Read the same source as the shot at its actual in-point so no
        # pixels, external image files or new audio are invented.
        base = timeline.normalize({k: request[k] for k in ("video", "fps", "size") if k in request})
        marks = []
        for c, (a, b) in zip(clips, timeline.times(base), strict=True):
            if not .25 <= c.get("speed", 1) <= 4:
                raise ValueError("A retained margin mark needs a playback speed from 0.25 to 4.")
            marks.append({"source": c["source"], "mute": True, "margin_credit": True, "region": mark, "in": c["in"],
                          "start": a, "end": b, "speed": c.get("speed", 1), "box": [.8, .035, .17, .085]})
        request["overlays"] = [*marks, *(request.get("overlays") or [])]
    return finding
