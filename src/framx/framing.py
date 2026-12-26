"""Per-destination shot and overlay framing. No layout can change timing, words, sources or the mix."""
from copy import deepcopy
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from . import auto_frame, captioning, delivery, film, headless, layers, media, render, timeline


def _fraction(x):
    return type(x) in (float, int) and 0 <= x <= 1


def _update(item, data, what, keys):
    if not isinstance(data, dict) or not data or set(data) - keys:
        raise ValueError(f"{what} only takes {', '.join(sorted(keys))}.")
    if "fit" in data:
        data = {**data, "fit": timeline.picture_fit(data["fit"])}
    if "region" in data:
        timeline.check_area(data["region"], f"{what} region")
    if "background" in data and (not isinstance(data["background"], str)
                                 or not re.fullmatch(r"#[\da-fA-F]{6}|blur", data["background"])):
        raise ValueError(f"{what} background needs #RRGGBB or blur.")
    if "box" in data:
        timeline.check_area(data["box"], f"{what} box")
        if isinstance(item.get("box"), dict):
            raise ValueError(f"{what} already has a moving box. Edit its path on the original timeline.")
    if "focus" in data:
        point = data["focus"]
        if not (isinstance(point, list) and len(point) == 2 and all(map(_fraction, point))):
            raise ValueError(f"{what} focus needs [x, y] inside the picture, from 0 to 1.")
        if data.get("fit", "crop") != "crop":
            raise ValueError(f"{what} uses a focus point. Choose crop or omit focus.")
        item["fit"] = "crop"
    if "fit" in data and data["fit"] not in timeline.FITS:
        raise ValueError(f"{what} fit needs auto, blur, pad or crop.")
    item.update(deepcopy(data))


def _anchor_captions(tl, original, size):
    """Keep a custom subtitle baseline and type size with the fitted picture."""
    style = tl.get("caption_style") or {}
    if (not tl.get("subtitles") or style.get("position") is None
            or any(clip.get("caption_safe") or clip.get("camera") or timeline.split(clip) for clip in tl["video"])):
        return
    dimensions = re.fullmatch(r"\s*(\d{2,5})\s*[xX]\s*(\d{2,5})\s*", str(size))
    if not dimensions:
        return
    w, h = (int(edge) // 2 * 2 for edge in dimensions.groups())
    ow, oh = original
    if min(w, h) < 16 or ow * h == w * oh:
        return
    look = timeline.caption_style(style, original)
    scale = min(w / ow, h / oh)
    height = oh * scale / h
    style["position"] = round(.5 + (look["position"] - .5) * height, 5)
    font = look.get("size", 1) * min(ow, oh) * scale / min(w, h)
    font *= (1.1 if captioning.feed(ow, oh) else 1) / (1.1 if captioning.feed(w, h) else 1)
    style["size"] = round(min(2, max(.5, font)), 3)


def adapt(request, size, fit, layout=None, *, saved=None, finished=False, cancel=None):
    """Materialize layout overrides into a normal editable timeline before preflight. fit=None keeps the timeline's own, or
    "auto" in another shape. "auto" decides for the shots without a fit of their own. `saved` is the record the request comes
    from, whose zooms, captions and small layers are laid out for that shape. With `finished`, the footage can be a film of many
    shots, and in a new shape "auto" and a crop without a focus frame each of them on its own."""
    tl = deepcopy(request)
    reshaped = bool(saved) and auto_frame.reshapes(size, saved)
    pushes = auto_frame.carry_framing(tl, saved, size, cancel) if reshaped else []
    if fit or reshaped:
        auto_frame.reopen(tl)
    tl["size"] = size
    if tl.get("auto_panels"):
        from . import panels
        panels.reflow(tl)
    if fit:
        tl["fit"] = fit = timeline.picture_fit(fit)
        if fit not in timeline.FITS:
            raise ValueError("Choose auto, blur, pad or crop.")
        for clip in tl["video"]:
            if (fit != "auto" or clip.get("fit") == "auto") and not clip.get("camera") and not timeline.split(clip):
                clip.pop("fit", None)
        if fit == "crop":
            auto_frame.surround(tl)
    elif reshaped:
        fit = tl["fit"] = tl.get("fit") or "auto"
    if layout is None:
        layout = {}
    if (fit in ("pad", "blur") and saved and isinstance(layout, dict) and not layout.get("caption_style")
            and tl.get("caption_style") == saved["request"].get("caption_style")):
        _anchor_captions(tl, saved["timeline"]["size"], size)
    if not isinstance(layout, dict) or set(layout) - {"video", "overlays", "caption_style"}:
        raise ValueError(f"{size} layout takes video and overlays maps keyed by zero-based index, and caption_style.")
    for kind, entries in layout.items():
        if kind == "caption_style":
            if not isinstance(entries, dict) or not entries or set(entries) - {"size", "position", "area"}:
                raise ValueError(f"{size} caption_style takes size, position and area.")
            combined = {**(tl.get(kind) or {}), **deepcopy(entries)}
            timeline.caption_style(combined)
            tl[kind] = timeline.caption_position(combined)
            continue
        items = tl.get(kind) or []
        if not isinstance(entries, dict):
            raise ValueError(f"{size} {kind} needs a map keyed by zero-based index.")
        for index, options in entries.items():
            what = f"{size} {kind}[{index}]"
            if not isinstance(index, str) or not re.fullmatch(r"0|[1-9][0-9]*", index) or int(index) >= len(items):
                raise ValueError(f"No such {what}. Use a zero-based index from prepare_edit.")
            item = items[int(index)]
            if kind == "overlays":
                keys = {"position", "size"} if "text" in item else {"box", "region"}
                if "waveform" in item:
                    keys = {"box"}
            else:
                if item.get("camera") or timeline.split(item) or not any(k in item for k in ("image", "source", "sequence")):
                    raise ValueError(f"{what} has a camera move, a split view or no source picture. Keep its original framing.")
                keys = {"fit", "focus", "background", "region"}
                # An explicit framing decision overrides automatic chart protection.
                item.pop("caption_safe", None)
            _update(item, options, what, keys)
    placed = layout.get("overlays") or ()
    graphics = layers.full_frame(tl, saved, placed) if reshaped else ()
    finished = finished and (reshaped or not saved)
    if fit == "auto":
        auto_frame.fill(tl, size, graphics, finished=finished, cancel=cancel)
    elif fit == "crop" and finished and not isinstance(tl.get("focus"), list):
        film.split(tl, cancel)
    if fit not in ("pad", "blur"):
        auto_frame.fill_overlays(tl, () if reshaped or not saved else saved["request"].get("overlays") or (), cancel=cancel)
    for clip, point, picture in pushes:
        if (clip.get("fit") or tl.get("fit") or "crop") != "crop":
            auto_frame.aim(clip, point, picture, size)
    if reshaped:
        layers.lay_out(tl, saved, placed, graphics, cancel=cancel)
    return tl


def in_size(rec, size, fit, layout=None, cancel=None):
    """The timeline of a saved edit, or of a file as its own footage, in one more size. In the shape it has, "auto" changes nothing."""
    if fit == "auto" and not auto_frame.reshapes(size, rec):
        fit = None
    return adapt(rec["request"], size, fit, layout, saved=rec, finished=True, cancel=cancel)


def check_times(times, clock, count):
    """Bound the entire sheet before spending time on a single render."""
    limit = min(6, 20 // count)
    if not isinstance(times, list) or not 1 <= len(times) <= limit:
        raise ValueError(f"For {count} sizes, supply 1 to {limit} preview times in seconds.")
    return [_preview_index(at, clock) for at in times]


def _preview_index(at, clock):
    fps = timeline.rate(clock)
    if type(at) not in (float, int) or not 0 <= at < clock["frames"] / fps:
        raise ValueError("Choose a preview time in seconds inside the clip.")
    return min(clock["frames"]-1, int(at * fps + 1e-7))


def frame(request, at, clock, target, cancel=None):
    k = _preview_index(at, clock)
    fps = timeline.rate(clock)
    media.check_cancel(cancel)
    render.render_preview(request, target, [], [k, k+1], cancel=cancel)
    return round(float(k / fps), 6)


def preview(video, size, fit, version, layout, at):
    """One draft frame for the local editor, and the {box, region} of each shot and overlay that this shape gives a new one,
    as {"video": {index: …}, "overlays": …}. Only offer the app's known destinations."""
    if size not in headless.SIZES or not version:
        raise ValueError("Reopen the clip and choose an output shape.")
    path = Path(video).resolve(strict=True)
    rec = headless._saved(path, delivery.version(path, version))
    verify = headless.revision_guard(path, rec)
    verify()
    request = in_size(rec, headless.SIZES[size], fit, layout)
    with TemporaryDirectory(prefix="framx-framing-") as directory:
        dest = Path(directory) / "frame.mp4"
        frame(request, at, rec["timeline"], dest)
        image = media.frames(dest, [0], width=540 if size in ("9:16", "4:5") else 800)[0][1]
    verify()
    moved = lambda now, was: {key: now[key] for key in ("box", "region") if isinstance(now.get(key), list) and now[key] != was.get(key)}
    starts = lambda tl: [c["start"] for c in timeline.normalize(tl)["video"]]
    first = dict(zip(starts(request), request["video"]))  # a clip can be several shots now
    rows = {"video": [first[start] for start in starts(rec["request"])], "overlays": request.get("overlays") or []}
    return image, {kind: {k: changed for k, (now, was) in enumerate(zip(laid, rec["request"].get(kind) or []))
                          if (changed := moved(now, was))} for kind, laid in rows.items()}


def sheet(renderings, times, clock, report, cancel):
    """A local proof from actual draft frames, before committing to all full-length encodes."""
    check_times(times, clock, len(renderings))
    with TemporaryDirectory(prefix="framx-versions-") as directory:
        cells = []
        for _, request in renderings:
            for at in times:
                report(.05 + .9 * len(cells) / (len(renderings)*len(times)), f"Previewing {request['size']}")
                dest = Path(directory) / f"{len(cells)}.mp4"
                actual = frame(request, at, clock, dest, cancel)
                cells.append((str(dest), 0, f"{request['size']}  {actual:.2f} s"))
        return media.grid(cells, cols=len(times), cancel=cancel, row_height=320)
