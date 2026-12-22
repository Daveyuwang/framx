"""Translate a trim, reorder or speed change on a delivery back to its original sources."""
from copy import deepcopy
import math

from . import edit, timeline


class ComplexEdit(ValueError):
    """An output-clock edit can't preserve the independent tracks of this timeline."""


def playback(request, direction, mute):
    """Build reversible source shots. Text added afterward uses final output seconds."""
    if (request.get("audio") or request.get("captions") or
            any(layer.get("waveform") or (layer.get("source") and not layer.get("mute", True))
                for layer in request.get("overlays") or [])):
        raise ValueError("Use a complete timeline for separate audio, waveforms or speech captions. "
                         "To work on the exported file instead, pass flatten=true with video.")
    clips = request["video"]
    if direction:
        if any(request.get(key) for key in ("overlays", "subtitles", "caption_file", "filters", "fade_in", "fade_out",
                                            "snap", "length", "audition")) or any(
                not c.get("source") or "at" in c or any(c.get(k) for k in (
                    "camera", "transition", "filters", "zoom", "j_cut", "l_cut", "link")) for c in clips):
            raise ValueError("Direction applies to plain source shots. Use flatten=true for the finished movie "
                             "or reverse individual clips in a timeline.")
        backward = [{**c, "reverse": not c.get("reverse")} for c in reversed(clips)]
        clips = clips + backward if direction == "pingpong" else backward
    if mute:
        clips = [{**c, "mute": True} if c.get("source") and "at" not in c else c for c in clips]
    return {**request, "video": clips}


def trim_range(trim, duration):
    """Keep the middle on the supplied movie's clock, before retiming."""
    if (not isinstance(trim, list) or len(trim) != 2 or
            any(type(v) not in (float, int) or not math.isfinite(v) or v < 0 for v in trim)):
        raise ValueError("trim needs [seconds off the start, seconds off the end], both nonnegative.")
    start, tail = trim
    end = round(duration - tail, 9)
    if start >= end:
        raise ValueError(f"trim would remove the whole movie ({duration:g} seconds).")
    return [[start, end]]


def tighten(words, cuts, max_pause):
    """Split only internal pauses between heard words. Keep handles on both sides of every join."""
    if type(max_pause) not in (int, float) or not math.isfinite(max_pause) or max_pause < 0.1:
        raise ValueError("max_pause is a gap in seconds, at least 0.1.")
    if not words:
        raise ValueError("No timed speech. Leave out max_pause or index the source with speech.")
    result = []
    for start, end in cuts:
        if edges := edit.edges(words, start, end):
            first, last = edges
            for i in range(first, last):
                left, right = words[i], words[i+1]
                if left.get("section") != right.get("section"):
                    continue  # Never erase a silent cutaway between two lines of speech.
                a, b = left["off"], right["on"]
                if b - a > max_pause and start < a < b < end:
                    result.append([start, round(a + max_pause/2, 3)])
                    start = round(b - max_pause/2, 3)
        result.append([start, end])
    return result


def _ranges(n, cuts, remove, order, trim):
    duration = float(n["frames"] / timeline.rate(n))
    if sum(x is not None for x in (cuts, remove, order, trim)) > 1:
        raise ValueError("Choose one of cuts, remove, order or trim.")
    if trim is not None:
        cuts = trim_range(trim, duration)
    if order is not None:
        if (not isinstance(order, list) or any(type(i) is not int for i in order)
                or sorted(order) != list(range(len(n["video"])))):
            raise ValueError("order needs every video slot once, numbered from zero.")
        spans = timeline.times(n)
        return [spans[i] for i in order], []
    if cuts is None and remove is None:
        return [(0., duration)], []
    picked = cuts if cuts is not None else remove
    edit.validate_ranges(picked, duration + .005000001)
    picked = [[a, min(b, duration)] for a, b in picked]
    edit.validate_ranges(picked, duration)
    if remove is not None:
        return edit.without_ranges(picked, duration)
    return picked, []


def one_range(n, *, cuts=None, remove=None, order=None, trim=None, speed=None, retime_to=None, max_pause=None, **_):
    """The first frame of a plain trim, when a single range of the delivered movie is all that is left of it."""
    if any(x is not None for x in (order, speed, retime_to, max_pause)):
        return None
    ranges, _ = _ranges(n, cuts, remove, order, trim)
    return round(ranges[0][0] * timeline.rate(n)) if len(ranges) == 1 else None


def can_recut(n, req, *, trim_track=False):
    # A fixed, muted insert has its own picture clock, but can't change the mix.
    # A path, dissolve or loop would need new handles at each cut.
    def portable(o, raw):
        return (o["kind"] == "text" or
                # A source region turns into a crop filter during normalization.
                # Only carry that crop, never an arbitrary temporal filter.
                (o["kind"] == "media" and o["mute"] and not raw.get("filters")
                 and not any(o.get(k) for k in ("loop", "sequence", "move", "link"))))
    return not (any(req.get(k) for k in ("caption_file", "audition", "snap", "length", "fade_in", "fade_out", "filters"))
            or (req.get("audio") and not (trim_track and len(req["audio"]) == 1 and timeline.continuous_track(n)))
            or len(n["video"]) != len(req["video"])
            or any(c["kind"] != "clip" or any(c.get(k) for k in (
                "transition", "j_cut", "l_cut", "camera", "zoom", "link"))
                   for c in n["video"])
            or len(n["overlays"]) != len(req.get("overlays") or [])
            or not all(portable(o, raw) for o, raw in zip(n["overlays"], req.get("overlays") or [], strict=True)))


def apply(record, *, cuts=None, remove=None, order=None, trim=None, speed=None, retime_to=None,
          words=None, max_pause=None):
    """Keep overlay positions, wording and shot sound attached to the selected intervals."""
    n, req = record["timeline"], record["request"]
    if not can_recut(n, req, trim_track=True):
        raise ComplexEdit("This timeline needs a manual change to its tracks. Use a complete timeline, "
                          "or video with flatten=true to cut the delivered picture and sound.")
    ranges, omitted = _ranges(n, cuts, remove, order, trim)
    if max_pause is not None:
        ranges = tighten(words, ranges, max_pause)
    factor = math.fsum(b-a for a, b in ranges) / retime_to if retime_to is not None else (speed if speed is not None else 1.)
    low, high = timeline.SPEED
    if not math.isfinite(factor) or not low <= factor <= high:
        raise ValueError(f"Choose speed from {low} to {high}.")
    fps = timeline.rate(n)
    frame = float(1 / fps)
    spans = timeline.times(n)
    video, overlays, subtitles, joins = [], [], [], []
    words = []
    posted = 0.
    for a, b in ranges:
        joins.append((a, b, posted))
        for raw, clip, (left, right) in zip(req["video"], n["video"], spans, strict=True):
            lo, hi = max(a, left), min(b, right)
            if hi-lo < frame/2:
                continue
            item = deepcopy(raw)
            rate = clip["speed"]
            # A head trim on a reversed shot shortens the end of the source.
            if clip["reverse"]:
                if lo-left >= frame/2:
                    item["out"] = round(clip["out"] - (lo-left)*rate, 6)
                if right-hi >= frame/2:
                    item["in"] = round(clip["out"] - (hi-left)*rate, 6)
            else:
                if lo-left >= frame/2:
                    item["in"] = round(clip["in"] + (lo-left)*rate, 6)
                if right-hi >= frame/2:
                    item["out"] = round(clip["in"] + (hi-left)*rate, 6)
            if factor != 1:
                item["speed"] = rate * factor
            video.append(item)

        def carried(start, end):
            t0, t1 = max(start, a), min(end, b)
            if t1-t0 >= frame/2:
                return {"start":round(posted + (t0-a)/factor, 6), "end":round(posted + (t1-a)/factor, 6)}

        for raw, layer in zip(req.get("overlays") or [], n["overlays"], strict=True):
            if window := carried(layer["start"], layer["end"]):
                item = {**deepcopy(raw), **window}
                item.pop("last", None)
                if layer["kind"] == "media" and not layer["still"]:
                    rate = layer.get("speed", 1)
                    if not .25 <= rate * factor <= 4:
                        raise ComplexEdit("The new insert speed is outside 0.25 to 4. Use a complete timeline.")
                    item["in"] = round(layer["in"] + max(0, a-layer["start"])*rate, 9)
                    if factor != 1:
                        item["speed"] = rate * factor
                if item.get("fade"):
                    intro, outro = timeline.overlay_fades(layer)
                    # A newly exposed edge inside a held layer has no new fade.
                    head = max(0, intro - max(0, a - layer["start"])) / factor
                    tail = max(0, outro - max(0, layer["end"] - b)) / factor
                    length = window["end"] - window["start"]
                    scale = min(1, length / (head + tail)) if head + tail else 1
                    fades = [round(sec * scale, 6) for sec in (head, tail)]
                    if max(fades) > 5:
                        raise ComplexEdit("Retiming would extend an overlay fade past five seconds.")
                    item["fade"] = fades[0] if fades[0] == fades[1] else fades
                overlays.append(item)
        for word in n.get("caption_words", []):
            if window := carried(word["s"], word["e"]):
                words.append({"w": word["w"], "s": window["start"], "e": window["end"]})
        for start, end, text in n["subtitles"]:
            if window := carried(start, end):
                subtitles.append({**window, "text":text})
        posted += (b-a) / factor
    if not video:
        raise ValueError("Keep at least one frame.")
    # A new first source can have a different frame rate and size.
    result = {**deepcopy(req), "fps":n["fps"], "size":"%dx%d" % tuple(n["size"]), "video":video}
    if "caption_words" in req:
        if words:
            result["caption_words"] = words
        else:
            del result["caption_words"]
            result["captions"] = False
    if req.get("audio"):
        if order is not None and factor == 1 and n["audio"][0]["role"] == "music":
            # A permutation of all muted shots keeps the complete bed in place.
            # A rounding change would move its end by one frame. Refuse it.
            if timeline.normalize(result)["frames"] != n["frames"]:
                raise ComplexEdit("The new order changes the duration. Set the music timing explicitly.")
        elif len(ranges) == 1 and order is None and factor == 1:
            track = result["audio"][0]
            track["in"] = round(n["audio"][0]["in"] + ranges[0][0], 6)
            track.pop("end", None)  # The track runs to the new last picture.
        else:
            raise ComplexEdit("Trim one range or reorder all muted shots over the same music. "
                              "For other changes set the soundtrack timing explicitly.")
    if "overlays" in req:
        result["overlays"] = overlays
    if "subtitles" in req:
        result["subtitles"] = subtitles
    removed = [{"source": span, "at":round(next((t for a,b,t in joins if a >= span[1]), posted), 6)}
               for span in omitted]
    return result, removed, factor
