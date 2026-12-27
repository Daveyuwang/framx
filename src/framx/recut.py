"""Translate a trim, reorder or speed change on a delivery back to its original sources.

Every frame that stays looks as it did. Cards and stills get shorter, moving shots split at the cut with their zoom or
camera where it was. Titles, pictures and written lines stay on the frames they were on. Music and loops play straight on,
and all other sound loses the part that was cut."""
from copy import deepcopy
import math
import re

from . import captioning, edit, media, spoken_words, timeline

STATIC = ("title", "color", "image", "freeze")  # shots with a duration instead of a source range
# ffmpeg filters that treat every moment alike, as long as no option counts time or frames.
STEADY = set("""acompressor bass boxblur colorbalance colorchannelmixer colorkey colorlevels colortemperature chromakey crop curves
    drawbox eq equalizer format gblur hflip highpass hue lowpass lut3d negate pad pan scale setsar transpose treble unsharp
    vflip vibrance vignette volume""".split())


class ComplexEdit(ValueError):
    """An output-clock edit can't preserve the independent tracks of this timeline."""


def _layer_frames(start, end, fps):
    return timeline.overlay_frames({"start": start, "end": end}, fps)


def _word_frames(start, end, fps):
    return tuple(math.ceil((t - .0005) * fps) for t in (start, end))  # as captioning.on_frames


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
                a = left["off"]
                for b, after in [*(um for um in right.get("ums", ()) if a < um[0]), (right["on"], None)]:
                    if b - a > max_pause and start < a < b < end:
                        result.append([start, round(a + max_pause/2, 3)])
                        start = round(b - max_pause/2, 3)
                    a = after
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


def copyable(n, req):
    """Whether a trim of the delivered streams is the same as a trim of this edit: nothing in it fades or moves by
    itself, so the new first and last frames are the old ones."""
    return not (any(req.get(k) for k in ("snap", "fade_in", "fade_out", "filters"))
                or req.get("audio") and not timeline.continuous_track(n)
                or any(c["kind"] != "clip" or any(c.get(k) for k in ("transition", "j_cut", "l_cut", "camera", "zoom"))
                       for c in n["video"])
                or any(o["kind"] == "waveform" or o["kind"] == "media" and (not o["mute"] or raw.get("filters")
                       or any(o.get(k) for k in ("loop", "sequence", "move")))
                       for o, raw in zip(n["overlays"], req.get("overlays") or [])))


def steady(filters):
    """Whether an ffmpeg chain does the same at every moment. Without certainty the answer is no."""
    chain = filters or ""
    return (set(re.findall(r"(?:^|[,;\]])\s*(\w+)", chain)) <= STEADY
            and not re.search(r"enable|(?<![\w.])[tTnN](?![\w=])", chain))


# More filters that draw from their picture alone. Left out are those that read a file (lut3d, subtitles) or a clock (drawtext).
ALONE = (STEADY - {"lut3d"}) | set("""avgblur bilateral bwdif colorspace delogo deshake despill erosion dilation exposure fade fps framestep
    hqdn3d lut lutrgb lutyuv nlmeans noise null rotate setdar setfield setparams setpts sharpness smartblur sobel tblend tmix tonemap
    unsharp yadif zoompan zscale""".split())


def alone(filters):
    """Whether an ffmpeg chain draws from its picture alone, so that the same picture always comes out the same."""
    chain = filters or ""
    return set(re.findall(r"(?:^|[,;\]])\s*(\w+)", chain)) <= ALONE and not re.search("file|random", chain)


def obstacle(n, req):
    """Why the tracks of this edit cannot follow a cut, or None when they can."""
    tracks = [(n[name], req.get(name) or []) for name in ("video", "overlays", "audio")]
    if any(len(made) != len(asked) for made, asked in tracks):
        return "The saved record does not list the same shots, layers and sounds as its timeline."
    if req.get("caption_file"):
        return "Its caption file has fixed times. Use subtitles instead."
    if req.get("audition"):
        return "It holds takes to choose from. Settle on one first."
    if any(item.get("link") for item in (*n["video"], *n["overlays"])):
        return "It has a shot linked to another project."
    if not all(steady(item.get("filters")) for item in (req, *tracks[1][1], *tracks[2][1])):
        return "Its filters count time from the start of the movie, a layer or a sound."


def _bed(n, track):
    """Music or a loop under the whole movie, which stays in place whatever happens to the shots."""
    return ((track["role"] == "music" or track["loop"]) and not track["start"]
            and abs(track["end"] - n["duration"]) < .001)


def _stuck(n, req):
    """Why the shots of this edit cannot change places, or None when they can."""
    if any(c.get(k) for c in n["video"] for k in ("transition", "j_cut", "l_cut")):
        return "Its transitions and split edits tie neighbouring shots together."
    if not all(a.get("anchor") or _bed(n, a) for a in n["audio"]):
        return "Its narration, sound effects or partial music would lose their place."


def can_recut(n, req):
    """Whether cuts, removals and trims keep every track of this edit."""
    return obstacle(n, req) is None


def can_order(n, req):
    return len(n["video"]) > 1 and can_recut(n, req) and _stuck(n, req) is None


def _clean_cuts(n, ranges):
    """Move a cut that misses the edge of a shot by a frame onto it. One frame of another shot would flash."""
    edges, close = sorted({t for span in timeline.times(n) for t in span}), 1.5 / float(timeline.rate(n))
    clean = []
    for a, b in ranges:
        start = next((t for t in edges if a < t < a + close), a)
        end = next((t for t in reversed(edges) if b - close < t < b), b)
        clean.append((start, end) if end - start > close else (a, b))
    return clean


class _Kept:
    """The parts of the old movie that stay and where they play in the new one."""

    def __init__(self, ranges, factor, fps):
        self.factor, self.fps, self.slack = factor, fps, float(1 / fps) / 2  # less than half a frame is nothing
        self.parts, self.total = [], 0.
        for a, b in ranges:
            self.parts.append((a, b, self.total))
            self.total += (b - a) / factor
        self.frames = []

    def settle(self, places, video):
        """Learn from the new video on which frames the pictures of every part are. A cut between two frames moves them by
        whole frames all the same."""
        rows, end = [[] for _ in self.parts], video[-1]["start"] + video[-1]["frames"]
        for i, clip, left, k, since in places:
            now, was = video[k], round(left * self.fps)
            if clip["kind"] == "clip" and clip["speed"] == 1 and not clip.get("reverse"):
                was = clip["start"] + media.frames_later(clip["source"], clip["in"], now["in"], self.fps)
            rows[i].append((was, now["start"] + round(since * self.fps)))
        for moved in reversed(rows):
            self.frames.insert(0, (moved, end))
            end = moved[0][1] if moved else end

    def _drawn(self, i, span, moved, frames):
        """An interval that moved with part i, on the frames that show its pictures now. `frames` says which ones an interval
        is drawn on. Its times stay exact unless they miss those by one."""
        rows, stop = self.frames[i] if self.frames else ([], 0)
        if not rows:
            return moved
        times = []
        for t, frame, old in zip(moved, frames(*moved, self.fps), frames(*span, self.fps)):
            was, now = next((row for row in reversed(rows) if row[0] <= old), rows[0])
            new = min(max(now + old - was, rows[0][1]), stop)
            times.append(t if frame == new else float(new / self.fps))
        return times

    def clock(self, seconds):
        """Name a frame exactly. Rounding up by a microsecond would start a layer one frame late."""
        exact = float(round(seconds * self.fps) / self.fps)
        return exact if abs(seconds - exact) < 1e-5 else round(seconds, 6)

    def at(self, t):
        """Where a moment plays now. One that was cut out is at the join."""
        return self.clock(next((start + max(0, t - a) / self.factor for a, b, start in self.parts if t <= b), self.total))

    def has(self, t):
        return any(a - self.slack <= t < b for a, b, _ in self.parts)

    def pieces(self, start, end, joined=False, frames=None):
        """What is left of an interval, as old start, old end, new start and new end. `joined` returns one piece
        where nothing comes between two. Something drawn stays on the pictures it was on, see _drawn."""
        found = []
        for i, (a, b, at) in enumerate(self.parts):
            t0, t1 = max(start, a), min(end, b)
            if t1 - t0 < self.slack:
                continue
            left, right = (self.clock(at + (t - a) / self.factor) for t in (t0, t1))
            if frames:
                left, right = self._drawn(i, (start, end), (left, right), frames)
            if joined and found and abs(found[-1][3] - left) < 1e-5:
                found[-1] = (*found[-1][:1], t1, found[-1][2], right)
            else:
                found.append((t0, t1, left, right))
        return found


def align_subtitles(record, request, origins, followed):
    """For a straight cut in Studio, put auto-moved lines on the very same pictures as a cut in chat.
    The page knows source seconds. Only here can we tell which output frame shows a particular source picture."""
    lines = request["subtitles"]
    saved = record["request"].get("subtitles") or []
    if (not isinstance(followed, list) or len(followed) != len(lines)
            or any(i is not None and (type(i) is not int or not 0 <= i < len(saved)) for i in followed)):
        raise ValueError("Choose an original subtitle for each line that follows a shot.")
    n = record["timeline"]
    if (not any(i is not None for i in followed) or request.get("snap") or request.get("length")
            or any(c.get("i") is None for c in origins) or any(c["transition"] for c in n["video"])):
        return
    # Other tracks are still being edited and may not yet fit the new length.
    now = timeline.normalize({key: request[key] for key in ("fps", "size", "video")})
    spans, ranges, places = timeline.times(n), [], []
    for k, (origin, new) in enumerate(zip(origins, now["video"], strict=True)):
        i = int(origin["i"])
        old = n["video"][i]
        if (old["kind"] != "clip" or new["kind"] != "clip" or old["source"] != new["source"]
                or old["reverse"] or new["reverse"] or old["speed"] != new["speed"] or new["transition"]
                or new["in"] < old["in"] or new["out"] > old["out"]):
            return
        start, end = spans[i]
        a = start + (new["in"] - old["in"]) / old["speed"]
        b = end if new["out"] == old["out"] else start + (new["out"] - old["in"]) / old["speed"]
        if ranges and a < ranges[-1][1] - 1e-6:  # a reorder or a repeated passage
            return
        if ranges and abs(a - ranges[-1][1]) < 1e-6:
            ranges[-1] = (ranges[-1][0], b)
        else:
            ranges.append((a, b))
        places.append((len(ranges) - 1, old, a, k, 0))
    kept = _Kept(ranges, 1, timeline.rate(n))
    kept.settle(places, now["video"])
    for j, i in enumerate(followed):
        if i is not None and (cue := timeline.subtitles([saved[i]], n["duration"])):
            pieces = kept.pieces(*cue[0][:2], joined=True, frames=captioning.subtitle_frames)
            if len(pieces) == 1:
                _, _, start, end = pieces[0]
                if start < end:
                    lines[j] = {**lines[j], "start": start, "end": end}


def _fades(pair, item, piece, factor):
    """What is left of a fade at each end. A newly exposed edge has none."""
    t0, t1, start, end = piece
    head = max(0, pair[0] - max(0, t0 - item["start"])) / factor
    tail = max(0, pair[1] - max(0, item["end"] - t1)) / factor
    scale = min(1, (end - start) / (head + tail)) if head + tail else 1
    return [round(sec * scale, 6) for sec in (head, tail)]


def _part(raw, clip, span, lo, hi, kept, size, frozen):
    """The part of a shot between two moments of the old movie."""
    item, (left, right), factor = deepcopy(raw), span, kept.factor
    head, tail = lo - left >= kept.slack, right - hi >= kept.slack
    if clip["kind"] in STATIC:
        if head or tail or frozen or factor != 1:
            item["duration"] = round((hi - lo) / factor, 6)
    else:
        rate = clip["speed"]
        if frozen:  # snapping moved the cuts of this edit; keep them where they were delivered
            item["in"], item["out"] = clip["in"], clip["out"]
        # A head trim on a reversed shot shortens the end of the source.
        near, far = ("out", "in") if clip["reverse"] else ("in", "out")
        since = lambda t: round(clip[near] + (t - left) * (-rate if clip["reverse"] else rate), 6)
        if head:
            item[near] = since(lo)
            if not steady(raw.get("filters")):
                raise ComplexEdit("A filter on one of its shots counts time from the start of that shot.")
        if tail:
            item[far] = since(hi)
        if factor != 1:
            item["speed"] = rate * factor
    first = round((lo - left) * kept.fps)
    count = round((hi - left) * kept.fps) - first
    if first or count != clip["frames"] or factor != 1:
        fps = float(kept.fps)
        item.update(timeline.move_piece(clip, first / fps, count / fps, 1 / factor, fps, size))
    return item


def _shots(n, req, kept):
    """The new shots, and where each comes from: its part, the old shot, the old moment it starts with, its number and how far
    into it that is."""
    spans, frozen = timeline.times(n), bool(req.get("snap"))
    slack, last, video, places = kept.slack, len(spans) - 1, [], []
    cut = None  # the slot a range ended in, when it goes on in the next one
    for i, (a, b, _) in enumerate(kept.parts):
        resumed, cut = cut, None
        for k, (raw, clip, (left, right)) in enumerate(zip(req["video"], n["video"], spans, strict=True)):
            lo, hi, whole = max(a, left), min(b, right), False
            if k < last and n["video"][k+1]["transition"] and a > spans[k+1][0] - slack:
                hi = min(hi, spans[k+1][0])  # a part that starts in a dissolve starts with the new shot
            if clip["transition"]:
                over = left + float(clip["transition"]["frames"] / kept.fps)
                whole = a < left - slack and b > over + slack
                if a < left - slack and not whole:
                    lo = max(lo, over)  # and one that ends in it ends with the old shot
            here = hi - lo >= slack
            for near, far in ((left - clip.get("j_cut", 0), left), (right, right + clip.get("l_cut", 0))):
                heard = far > near and near < b - slack and far > a + slack
                if heard and not (here and a < near + slack and b > far - slack):
                    raise ComplexEdit("The cut falls where the sound of one shot plays over another.")
            if not here:
                continue
            part = _part(raw, clip, (left, right), lo, hi, kept, n["size"], frozen)
            for key, keep in (("transition", whole), ("j_cut", a < left - slack), ("l_cut", b > right + slack)):
                if not keep:
                    part.pop(key, None)
            since = 0
            if resumed == k and clip["kind"] in STATIC and not (clip.get("zoom") or clip.get("camera")):
                since = video[-1]["duration"]
                video[-1]["duration"] = round(since + part["duration"], 6)
            else:
                video.append(part)
            places.append((i, clip, lo, len(video) - 1, since))
            if right - hi >= slack:
                cut = k
            resumed = None
    return video, places


def _layers(n, req, kept):
    layers = []
    for raw, layer in zip(req.get("overlays") or [], n["overlays"], strict=True):
        moving = layer["kind"] == "media" and not layer["still"]
        plays = moving and not raw.get("loop")
        rate = layer.get("speed", 1) * kept.factor
        if moving and not .25 <= rate <= 4:
            raise ComplexEdit("The new insert speed is outside 0.25 to 4. Use a complete timeline.")
        frames = captioning.text_frames if layer["kind"] == "text" else _layer_frames
        for piece in kept.pieces(layer["start"], layer["end"], joined=not plays, frames=frames):
            t0, _, start, end = piece
            item = {**deepcopy(raw), "start": start, "end": end}
            item.pop("last", None)
            if plays:
                item["in"] = round(layer["in"] + (t0 - layer["start"]) * layer.get("speed", 1), 9)
            if moving and kept.factor != 1:
                item["speed"] = rate
            if layer.get("move"):
                during = kept.pieces(*layer["move"]["during"], joined=True, frames=frames)
                item["box"]["during"] = [during[0][2], during[-1][3]] if during else [kept.at(t) for t in layer["move"]["during"]]
            if item.get("fade"):
                fades = _fades(timeline.overlay_fades(layer), layer, piece, kept.factor)
                if max(fades) > 5:
                    raise ComplexEdit("Retiming would extend an overlay fade past five seconds.")
                item["fade"] = fades[0] if fades[0] == fades[1] else fades
            layers.append(item)
    return layers


def _sounds(n, req, kept, forward):
    sounds = []
    for raw, track in zip(req.get("audio") or [], n["audio"], strict=True):
        item = deepcopy(raw)
        if track.get("anchor"):  # finds its moment again, unless that was cut out
            if track["lost"] or kept.has(track["anchor"]["resolved_at"]):
                sounds.append(item)
        elif not forward:
            item.pop("end", None)  # a bed under everything
            sounds.append(item)
        elif track["role"] == "music" or track["loop"]:
            start, end = kept.at(track["start"]), kept.at(track["end"])
            if end - start < kept.slack:
                continue
            if start or "start" in item:
                item["start"] = start
            if item.get("end") is not None:
                item["end"] = end
            # A trim at the head takes the same seconds off the song, so shots stay on their beats.
            skipped = kept.parts[0][0] - track["start"]
            if skipped > 0 and not track["loop"]:
                item["in"] = round(track["in"] + skipped * track["speed"], 6)
            sounds.append(item)
        else:
            for piece in kept.pieces(track["start"], track["end"]):
                t0, _, start, end = piece
                part = {"role": track["role"], **deepcopy(item), "start": start, "end": end,
                        "in": round(track["in"] + (t0 - track["start"]) * track["speed"], 6)}
                for key, sec in zip(("fade_in", "fade_out"),
                                    _fades((track["fade_in"], track["fade_out"]), track, piece, kept.factor)):
                    if key in part:
                        part[key] = sec
                sounds.append(part)
    return sounds


def apply(record, *, cuts=None, remove=None, order=None, trim=None, speed=None, retime_to=None,
          words=None, max_pause=None, copy_picture=False, typed_out=None):
    """Keep every track of a saved edit through a cut, a new order or a new speed."""
    n, req = record["timeline"], record["request"]
    advice = "Use a complete timeline, or video with flatten=true to cut the delivered picture and sound."
    if why := obstacle(n, req):
        raise ComplexEdit(f"This edit cannot follow the change. {why} {advice}")
    ranges, omitted = _ranges(n, cuts, remove, order, trim)
    if max_pause is not None:
        ranges = tighten(words, ranges, max_pause)
    factor = math.fsum(b-a for a, b in ranges) / retime_to if retime_to is not None else (speed if speed is not None else 1.)
    low, high = timeline.SPEED
    if not math.isfinite(factor) or not low <= factor <= high:
        raise ValueError(f"Choose speed from {low} to {high}.")
    if factor != 1 and req.get("audio"):
        raise ComplexEdit(f"Its separate music or narration needs a new timing at another speed. {advice}")
    ranges = _clean_cuts(n, ranges)
    forward = order is None and all(a[1] <= b[0] + 1e-6 for a, b in zip(ranges, ranges[1:]))
    if not forward and (why := _stuck(n, req)):
        raise ComplexEdit(f"This edit cannot change its order. {why} {advice}")

    def playable(result):
        try:
            return timeline.normalize(result)
        except ValueError as exc:
            raise ComplexEdit(f"The cut leaves something that cannot play. {exc} {advice}") from exc

    kept = _Kept(ranges, factor, timeline.rate(n))
    video, places = _shots(n, req, kept)
    if not video:
        raise ValueError("Keep at least one frame.")
    # A new first source can have a different frame rate and size.
    result = {**deepcopy(req), "fps": n["fps"], "size": "%dx%d" % tuple(n["size"]), "video": video}
    for name in ("snap", "length"):  # the cuts were placed for the old running time
        result.pop(name, None)
    if factor == 1 and any(req.get(name) for name in ("overlays", "subtitles", "caption_words")):
        kept.settle(places, playable({name: result[name] for name in ("fps", "size", "video")})["video"])
    if "overlays" in req:
        result["overlays"] = _layers(n, req, kept)
    if "audio" in req:
        result["audio"] = _sounds(n, req, kept, forward)
    if "subtitles" in req:
        written = []
        rewrites = [req["subtitles"][i] for i in record.get("typed_subtitles", ())]
        typed = {tuple(line) for line in timeline.subtitles(rewrites, n["duration"])}
        for line, times in spoken_words.timed_lines(n, n["subtitles"]):
            s, e, old = line
            keep = tuple(line) in typed
            if keep:
                times = []
            # A reordered phrase has to say its own words, even when the next phrase touches it.
            join = forward or not times
            for a, b, start, end in kept.pieces(s, e, joined=join, frames=captioning.subtitle_frames):
                text = spoken_words.after_cut(old, times, ranges if join else [(a, b)])
                if copy_picture and text != old:
                    raise ValueError("codec copy would leave cut words in a subtitle. Omit codec to redraw the line.")
                if text:
                    written.append(({"start": start, "end": end, "text": text}, keep))
        written.sort(key=lambda pair: pair[0]["start"])
        result["subtitles"] = [row for row, _ in written]
        # Two occurrences can have the same words. Preserve the one the user rewrote through the cut.
        if typed_out is not None:
            typed_out.extend(i for i, (_, keep) in enumerate(written) if keep)
    if "caption_words" in req:
        result["caption_words"] = sorted(({"w": word["w"], "s": start, "e": end} for word in n["caption_words"]
                                          for _, _, start, end in kept.pieces(word["s"], word["e"], joined=True, frames=_word_frames)),
                                         key=lambda word: word["s"])
        if not result["caption_words"]:
            del result["caption_words"]
            result["captions"] = False
    playable(result)
    removed = [{"source": span, "at": round(next((t for a, b, t in kept.parts if a >= span[1]), kept.total), 6)}
               for span in omitted]
    return result, removed, factor
