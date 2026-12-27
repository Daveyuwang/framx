"""Editing from a conversation. Keep the same timeline, render record and checks as the editor."""
from bisect import bisect_left
from collections import defaultdict
from copy import deepcopy
from fractions import Fraction
import io
from itertools import groupby
import json
import math
from operator import itemgetter
from pathlib import Path
import re
import unicodedata
import wave

from . import (checks, delivery, drafts, edit, edit_log, fillers, film, frame_notes, habits, hand_edits, index, media, memory,
               origin, passages, phrasing, render, review, saved_comparison, spoken_words, taste, timeline, timeline_diff)
from . import hide as hiding, smooth as slow_motion, subtitle_tracks as subs  # edit_video takes arguments of these names

SIZES = {"9:16": "1080x1920", "16:9": "1920x1080", "1:1": "1080x1080", "4:5": "1080x1350"}


def exact_size(size):
    """A size as an edit keeps it: 1080x1920 for 9:16, 1080 x 1920 and 1080X1920."""
    size = re.sub(r"\s*[xX×]\s*", "x", size.strip())
    return SIZES.get(size, size)


def _saved(path, version, *, allow_adopted=False):
    # A finished file can have replaced a draft at the same name, or be a copy.
    # Only the matching export's edit applies. Never migrate its history here.
    record = review.record(path)
    current = str(record.get("mtime")) == version and delivery.movie_path(record.get("output") or "") == path
    if current and allow_adopted and record.get("outside"):
        return None  # Only the adopted movie can be used. Its old tracks no longer describe it.
    if not current or record.get("outside") or not record.get("request"):
        raise ValueError(f"{path.name} changed or has no reproducible timeline. Use mode speech or shots to edit "
                         "the delivered file as new footage. Replaying the old timeline could lose changes.")
    return record


def revision_guard(path, rec):
    """The saved plan depends on the original assets, not just the flat export."""
    from .picture_checks import changed_input, changed_since
    verified = None
    when = rec.get("rendered_at", rec["mtime"] / 1e9)

    def check():
        nonlocal verified
        stat = path.stat()
        identity = (stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size)
        delivery.version(path, rec["mtime"])
        # A single export set can recheck the same large master many times.
        if identity != verified and rec.get("movie_hash"):
            if rec["movie_hash"] != render._movie_hash(path):
                raise ValueError(f"{path.name} changed. Read the movie as a new source.")
            verified = identity
        changed = changed_since(rec["timeline"], when, rec.get("source_files"))
        for row in rec["timeline"].get("audio", []):
            src = Path(row["source"])
            if changed_input(src, when, rec.get("source_files")):
                changed = src.name
                break
        if changed:
            raise ValueError(f"{changed} changed or moved after this render. Restore the asset or run "
                             "framx relink MOVIE FOLDER to find unchanged originals.")
    return check


def _indexed(path, speech, report, cancel):
    try:
        idx = edit.Index(path)
        if speech and phrasing.needed(idx.meta, idx.sentences):
            index.cached_phrases(path, report, cancel)
            idx = edit.Index(path)
        if not speech or idx.meta.get("speech", True):
            return idx
    except LookupError:
        pass
    index.build(path, use_cloud=False, speech=speech, report=report, cancel=cancel, wait=False)
    return edit.Index(path)


def _tokens(text):
    """Leave apostrophes inside words and split Han/kana so adjacent characters need no spaces."""
    text = unicodedata.normalize("NFKC", text).casefold().replace("’", "'")
    return re.findall(fr"[{edit.HAN}]|(?:[^\W_{edit.HAN}]|(?<=\w)'(?=\w))+", text)


def _validate_quotes(quotes):
    if isinstance(quotes, dict) and quotes and set(quotes) <= {"from", "through"}:
        values = quotes.values()
    elif isinstance(quotes, list) and quotes:
        values = quotes
    else:
        raise ValueError('quotes needs a list of passages or {"from":"first words","through":"last words"}.')
    if any(not isinstance(v, str) or not _tokens(v) for v in values):
        raise ValueError("quotes needs nonempty passages from the transcript.")


def _finder(words):
    """Look phrases up in these words. A match starts and ends on whole words."""
    tokens, positions = [], []
    for i, text in enumerate(words):
        for token in _tokens(text):
            tokens.append(token)
            positions.append(i)

    def matches(phrase):
        wanted = _tokens(phrase)
        hits = []
        for i, token in enumerate(tokens):
            if token != wanted[0] or tokens[i:i+len(wanted)] != wanted:
                continue
            j = i + len(wanted) - 1
            if ((i and positions[i-1] == positions[i])
                    or (j+1 < len(positions) and positions[j+1] == positions[j])):
                continue
            hits.append((positions[i], positions[j]))
        if not hits:
            raise ValueError(f"No exact, whole-word match for {phrase!r}. Check the transcript or give the times in seconds.")
        return hits
    return matches


def _quote_cuts(words, quotes, duration):
    """Resolve literal passages or one inclusive range. Word boundaries are indivisible."""
    matches = _finder([text for text, _, _ in words])

    def unique(phrase, cuts):
        if len(cuts) > 1:
            raise ValueError(f"{phrase!r} occurs more than once. Choose cuts from {cuts[:12]} "
                             "or include the surrounding words.")
        return cuts[0]

    if isinstance(quotes, list) and quotes:
        return [unique(q, [[words[a][1], words[b][2]] for a, b in matches(q)]) for q in quotes]
    # An earlier occurrence of the closing phrase cannot close this range.
    # Stop at twelve choices even for a common word in a long recording.
    starts = matches(quotes["from"]) if "from" in quotes else [(-1, -1)]
    ends = matches(quotes["through"]) if "through" in quotes else [(len(words), len(words))]
    candidates = []
    cursor = 0
    for first, last in starts:
        while cursor < len(ends) and (ends[cursor][0] < first or ends[cursor][1] < last):
            cursor += 1
        if cursor == len(ends):
            break
        for _, end in ends[cursor:cursor + 12 - len(candidates)]:
            candidates.append([words[first][1] if first >= 0 else 0,
                               words[end][2] if end < len(words) else duration])
        if len(candidates) == 12:
            break
    if not candidates:
        raise ValueError("The closing words precede the opening words. Check the transcript or give cuts in seconds.")
    return [unique(quotes, candidates)]


def quote_ranges(idx, quotes):
    _validate_quotes(quotes)
    return _quote_cuts([(w["w"], *passages.span(idx, k, k)) for k, w in enumerate(idx.words)],
                       quotes, idx.meta["duration"])


def _index_dialogue(request, report, cancel, any_track=False):
    """Caption the underlying sound once per active source, even after a fresh chat. When no clip or narration speaks,
    listen to the pictures on screen, as in a split screen, and with `any_track` to a song (spoken_words.speech_of)."""
    clips = [c for c in request["video"] if c.get("source") and not c.get("mute") and not c.get("reverse")
             and c.get("at") is None]
    tracks = [a for a in request.get("audio") or [] if a.get("source") and not a.get("loop")]
    voices = [a for a in tracks if a.get("role") == "voice"]
    layers = [o for o in request.get("overlays") or [] if o.get("source")]
    file = lambda item: Path(item["source"]).expanduser().resolve()

    def words(*items):
        return [_indexed(source, True, report, cancel).words for source in dict.fromkeys(map(file, items))
                if media.probe(source, cancel=cancel)["audio"]]
    if not any(words(*clips, *voices)):
        shown = set(map(file, layers))
        words(*(o for o in layers if o.get("mute") is False),
              *(a for a in tracks if a not in voices and not a.get("pin")
                and (any_track or a.get("role") != "music" and file(a) in shown)))


def _saved_speech(record, quotes, report, cancel):
    """Map word edges from each heard take and narration to the delivered clock, preserving slow shots and repeats."""
    n = record["timeline"]
    _index_dialogue(record["request"], report, cancel)
    spans, words = [], []
    section, heard = 0, 0.
    for _, idx, first, last, start, speed in spoken_words.speech_of(n):
        stop = start + (last - first) / speed
        limits = edit.edges(idx.words, first, last)
        if start > heard + float(1 / timeline.rate(n)) or not limits:
            section += 1  # a silent shot between two lines
        heard = max(heard, stop)
        if not limits:
            continue

        def at(t):
            return round(min(stop, n["duration"], max(start, start + (t - first) / speed)), 6)

        for k in range(limits[0], limits[1]+1):
            word = idx.words[k]
            if quotes:
                a, b = passages.span(idx, k, k)
                if at(b) > at(a):
                    spans.append((word["w"], at(a), at(b)))
            words.append({"section": section, **{field: at(word[field]) for field in ("s", "e", "on", "off")},
                          "ums": [[at(x), at(y)] for x, y in word.get("ums", ())]})
    return _quote_cuts(spans, quotes, n["duration"]) if quotes else None, words


def _speech_playback(playback, record, src, quotes, selection, max_pause, report, cancel):
    """Numbered requests refer to an inspected export. Free text refers to its sources in playback order."""
    if selection is not None or isinstance(playback["remove"], dict):
        idx = edit.Index(src)
        if selection is not None:
            playback["cuts"] = passages.resolve(idx, selection)
        else:
            _, playback["remove"] = passages.removals(idx, playback["remove"])
        words = idx.words
    else:
        selected, words = _saved_speech(record, quotes, report, cancel)
        if selected:
            playback["cuts"] = selected
    if max_pause is not None:
        playback.update(words=words, max_pause=max_pause)


def _fillers(path, version, flat, report, cancel, max_pause=None):
    """The um and uh sounds of a recording, or of the recordings a saved movie plays, at their times in the given video."""
    def told(row, at=lambda t: t):
        cut = {"cut": [at(t) for t in fillers.shortened(row, max_pause)]} if "cut" in row else {}
        return {**{key: row[key] for key in ("text", "before", "after")}, "start": at(row["start"]), "end": at(row["end"]), **cut}
    record = None
    if not flat and render.has_edit(path):
        try:
            record = _saved(path, version)
        except (OSError, LookupError, ValueError):
            pass  # it is cut as footage then
    if record is None:
        _indexed(path, True, report, cancel)
        return [told(row) for row in fillers.find(path, report, cancel)]
    _index_dialogue(record["request"], report, cancel)
    rows = []
    for _, idx, first, last, start, speed in spoken_words.speech_of(record["timeline"]):
        at = lambda t: round(start + (min(max(t, first), last) - first) / speed, 3)
        rows += [told(row, at) for row in fillers.find(idx.source, report, cancel)
                 if min(row["end"], last) - max(row["start"], first) > .04]
    return rows


def _fillers_lines(rows, status=None):
    """The fillers that were or can be taken out and those that stay, each with the words around it, in seconds of the given video."""
    def told(rows):
        said = [f"{r['text']} {r['start']:.2f} ({r['before'] or 'start'} | {r['after'] or 'end'})" for r in rows[:60]]
        return ", ".join(said) + (f" and {len(rows) - 60} more" if len(rows) > 60 else "")
    cut, left = [r for r in rows if "cut" in r], [r for r in rows if "cut" not in r]
    if not rows:
        return ["No um or uh found."]
    seconds = f"{math.fsum(r['cut'][1] - r['cut'][0] for r in cut):.1f} s"
    takes = {None: f'{len(cut)} um and uh sounds, most of them missing from the transcript. edit_video with remove="fillers" takes them out '
                   f"with the pauses beside them, {seconds} in all.",
             "planned": f"Takes out {len(cut)} um and uh sounds with the pauses beside them, {seconds} in all."}
    return ([f"{takes.get(status, takes['planned'].replace('Takes', 'Took'))} {told(cut)}."] if cut else []) + (
        [f"Not taken out {told(left)}. Every cut tried there changed a word beside it."] if left else [])


def _mute_parts(request, parts, report, cancel, n=None):
    """Silence words each time they are said, and [start, end] stretches of the movie. Each recording keeps its silent
    parts in seconds of its own file, so later cuts take them along. Music and effects play on."""
    phrases, spans = [p for p in parts if isinstance(p, str)], [p for p in parts if not isinstance(p, str)]
    request = deepcopy(request)
    if phrases:
        _index_dialogue(request, report, cancel)
    n = n or timeline.normalize(request)
    if any(len(n[track]) != len(request.get(track) or []) for track in ("video", "overlays", "audio")):
        raise ValueError("The saved record does not list the same shots, layers and sounds as its timeline.")
    found = defaultdict(list)
    if phrases:
        rows, said = spoken_words.speech_of(n), []
        for row, (_, idx, first, last, *_) in enumerate(rows):
            if limits := edit.edges(idx.words, first, last):
                said += [(row, k) for k in range(limits[0], limits[1] + 1)]
        matches = _finder([rows[row][1].words[k]["w"] for row, k in said])
        for first, last in (hit for phrase in phrases for hit in matches(phrase)):
            for row, run in groupby(said[first:last+1], key=itemgetter(0)):  # a phrase can go on after a cut
                ks = [k for _, k in run]
                found[spoken_words.played_by(rows[row][0])].append(edit.span(rows[row][1].words, ks[0], ks[-1], air=.05))
    if spans:
        edit.validate_ranges(spans, n["duration"] + .005000001)
        recorded, other = [], []
        for h in timeline.heard(n):
            item = n[h.track][h.i]
            talks = h.track != "audio" or item["role"] == "voice" or timeline.on_screen(n["overlays"], item)
            (recorded if talks else other).append(h)
        for first, last in edit.union(spans, timeline.BLIP):
            for rows in (recorded, other):
                hit = [((h.track, h.i), sorted((round(h.source(first), 3), round(h.source(last), 3))))
                       for h in rows if h.start < last and h.end > first]
                if hit := [(key, part) for key, part in hit if part[1] - part[0] >= timeline.BLIP]:
                    break
            else:
                raise ValueError(f"No clip, narration or other sound plays from {first:g} to {last:g} s.")
            for key, part in hit:
                found[key].append(part)
    for (track, i), silent in found.items():
        item = request[track][i]
        item["mute_at"] = edit.union([*(item.get("mute_at") or []), *silent], timeline.BLIP)
    return request


def _page(items, offset, limit):
    if offset < 0 or not 1 <= limit <= 80:
        raise ValueError("offset must be nonnegative and limit must be 1 to 80.")
    stop = offset + limit
    return items[offset:stop], {"total": len(items), "offset": offset, "next_offset": stop if stop < len(items) else None}


def _passages(idx, query, offset, limit, words=False):
    rows = list(enumerate(idx.sentences, 1))
    if query:
        # A common word in a long recording must not push a verbatim quote off the first page.
        phrase = " ".join(_tokens(query))
        exact = [s for _, s in rows if phrase and f" {phrase} " in f" {' '.join(_tokens(s['text']))} "]
        ranked = [s["i"] for s in exact or edit.rank(idx, query, top=len(rows))]
        hits = set(ranked)
        order = dict.fromkeys(i+d for i in ranked for d in (0, -1, 1, -2, 2) if 0 <= i+d < len(rows))
        rows = [rows[i] for i in order]
    rows, page = _page(rows, offset, limit)
    if query and rows:
        here = {s["i"] for _, s in rows}
        best = next((i+1 for i in ranked if i in here), None)
        if best:
            page.update(best_match=best, match_type="phrase" if exact else "keywords")
        rows.sort(key=lambda row: row[0])
    if not query and not offset and len(idx.sentences) > max(limit, 24):
        page["outline"] = passages.outline(idx)
    results = [{**passages.passage(idx, n), **({"match": s["i"] in hits} if query else {}),
                **({"words": passages.word_list(idx, s)} if words else {})} for n, s in rows]
    if not results and offset == 0:
        page["hint"] = ("No matching passages. Try another query or omit it to read the transcript."
                        if idx.words else f"No speech found. Try {'mode shots or ' if idx.shots else ''}index_video with the spoken language.")
    return {**page, "transcript": passages.identity(idx), "passages": results, "language": idx.meta.get("language")}


def sheet(result, cancel=None):
    if not result.get("frame_times"):
        raise ValueError("No pictures to show. Check the query and offset or use mode shots.")
    path = result.get("output") or result["video"]
    delivery.version(Path(path), result["version"])
    cells = [(path, t, f"{media.frame_time(t)} s") for t in result["frame_times"]]
    if "marks" in result:
        image = frame_notes.sheet(result, cancel)
    else:
        width, height = result.get("size") or [result["media"][k] for k in ("width", "height")]
        # Preserve all sampled times. Spend more pixels on type than on footage overviews.
        detail = result.get("captions") or result.get("titles") or result.get("motion_layout")
        if height > width:
            tile = 300 if detail else 260
        elif result.get("editable", {}).get("panels"):
            tile = 212
        elif detail:
            tile = 192 if len(cells) > 6 else 212
        else:
            tile = 144 if len(cells) > 6 else 168
        # grid caps a tile at 480 px wide. Don't send black strips around
        # wide panel views. Round up to keep the same visible width.
        tile = min(tile, max(2, 2 * math.ceil(240 * height / width)))
        columns = 4 if len(cells) > 9 else 2 if len(cells) in (2, 4) else min(3, len(cells))
        image = media.grid(cells, cols=columns, row_height=tile, cancel=cancel)
    delivery.version(Path(path), result["version"])
    return image


def listen(result, start=0.0, cancel=None):
    """A bounded excerpt for a host that can hear audio. Keep the full stereo mix in the movie."""
    path = Path(result.get("output") or result["video"])
    delivery.version(path, result["version"])
    if not result["media"]["audio"]:
        raise ValueError("The movie has no audio stream.")
    if start == "match":
        best = result.get("best_match")
        hit = next((s for s in result.get("passages", []) if s["number"] == best), None)
        if not hit:
            raise ValueError("No speech match on this page. Choose a start time or search for another phrase.")
        start = max(0, round(hit["cut"][0] - 1, 3))
    if not 0 <= start < result["media"]["duration"]:
        raise ValueError("The audio excerpt must start inside the movie.")
    # Seek on decoded audio near the start so the AAC priming packet is retained.
    seek = ["-ss", str(start)] if start else []
    source = ["-i", str(path)]
    sound = media.capture([media.ffmpeg(), "-nostdin", "-v", "error", *(source+seek if start < .25 else seek+source),
                           "-t", "20", "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                          cancel=cancel)
    if sound.returncode or not sound.stdout:
        raise RuntimeError(f"Could not extract audio from {path.name} at {start:g} s.")
    delivery.version(path, result["version"])
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", ""))
        wav.writeframes(sound.stdout)
    result["audio_excerpt"] = {"start": start, "duration": len(sound.stdout) / 32000, "channels": 1, "rate": 16000}
    return buf.getvalue()


def _timeline_page(rec, offset, limit):
    req = subs.brief(rec["request"])
    arrays = {k: v for k, v in req.items() if isinstance(v, list)}
    info = {} if offset else {"editable": delivery.editable(rec["timeline"], req, rec.get("title_edit_points", ()))}
    if not offset and len(json.dumps(req, ensure_ascii=False)) < 24000:
        return {**info, "timeline": req}
    _, page = _page(range(max(map(len, arrays.values()))), offset, limit)
    return {**info, "timeline_page": {**req, **{k: v[offset:offset+limit] for k, v in arrays.items()}},
            "array_lengths": {k: len(v) for k, v in arrays.items()}, **page,
            "hint": "Partial timeline. Add offset to array indices in replace paths. Do not render this page alone."}


def prepare_edit(video, *, mode="auto", query="", purpose=None, offset=0, limit=24, words=False, marks=None,
                 report=lambda frac, msg: None, cancel=None):
    """Return evidence for the next editorial decision, without launching an app or another agent."""
    path = Path(video).expanduser().resolve(strict=True)
    version = delivery.version(path)
    meta = {**media.probe(path, cancel=cancel), "bytes": path.stat().st_size}
    if mode == "auto" and render.has_edit(path) and not query.strip():
        mode = "timeline"
    if mode in ("auto", "shots") and meta["width"] and meta["audio"] and not words and meta["duration"] <= 480:
        from . import sound
        if sound.silent_track(path, cancel=cancel):
            meta["silent_track"] = True
    chosen = mode
    if mode == "auto":
        mode = "speech" if meta["audio"] and not meta.get("silent_track") else "shots"
    if mode not in ("speech", "shots", "timeline"):
        raise ValueError("Use auto, speech, shots or timeline.")
    if marks is not None and mode != "timeline":
        raise ValueError("Frame notes need the saved framx timeline.")
    if words and mode != "speech":
        raise ValueError("Word numbers need mode speech.")
    # A caller can request a large upper bound. Keep responses bounded and
    # return next_offset for the rest, even on the first call.
    limit = min(limit, 80)
    _page([], offset, limit)
    media.check_cancel(cancel)
    result = {"mode": mode, "video": str(path), "version": version, "media": meta}
    if mode == "timeline":
        if query:
            raise ValueError("To search the rendered movie, set mode to speech or shots.")
        try:
            rec = _saved(path, version)
        except LookupError as exc:
            raise ValueError(f"{path.name} has no saved timeline. Use mode shots or speech for raw footage.") from exc
        purpose = purpose or rec["request"].get("purpose")
        result.update(_timeline_page(rec, offset, limit))
        if not offset and (pair := saved_comparison.read(rec)):
            result["revision"] = pair
        if not offset and (changed := hand_edits.made(rec)):
            result["hand_edits"] = changed
        elif not offset and (earlier := drafts.last_studio_save(rec)) and (changed := hand_edits.made(earlier)):
            result["earlier_studio_edits"] = changed
        if not offset and (unsaved := review.unsaved(rec)):
            result["unsaved"] = unsaved
        if marks is not None:
            result["marks"] = frame_notes.resolve(marks, rec)
            result["frame_times"] = [row["time"] for row in result["marks"]["frames"]]
        else:
            result["frame_times"] = delivery.samples(timeline.times(rec["timeline"]), meta["duration"], True)
        if rec.get("renamed"):
            result["renamed"] = True
        if checked := checks.latest(render.record_path(path), version, rec=rec):
            result["last_check"] = {k: checked.get(k) for k in ("findings", "accepted", "notice")}
    else:
        from . import shot_sheet
        if mode == "speech":
            idx = _indexed(path, True, report, cancel)
            if chosen == "auto" and meta["width"] and not idx.words and not words:  # only music or noise
                mode = result["mode"] = "shots"
                result["hint"] = "No speech found, so these are the shots."
        if mode == "speech":
            result.update(_passages(idx, query.strip(), offset, limit, words))
            if fillers.named(query) and idx.words and fillers.hears(idx):
                result["fillers"] = _fillers(path, version, False, report, cancel)
                if result["fillers"]:
                    result.pop("hint", None)
            if meta["width"]:
                from . import auto_frame
                spans = [[a, b] for a, b in auto_frame.graphic_spans(idx.shots) if any(
                    row["cut"][0] < b and row["cut"][1] > a for row in result["passages"])]
                if spans:
                    result["graphics"] = spans[:8]
                changes = [shot["s"] for shot in idx.shots if shot["s"] > 0 and any(
                    s["cut"][0] - .25 <= shot["s"] <= s["cut"][1] + .25 for s in result["passages"])]
                if changes and len(changes) <= 32:
                    result["shot_changes"] = changes
                result["frame_times"] = delivery.samples([s["cut"] for s in result["passages"]], meta["duration"])
        else:
            if not meta["width"]:
                raise ValueError("Shots need a video with pictures.")
            if query.strip():
                idx = _indexed(path, False, report, cancel)
                rows = edit.rank_shots(idx, query, top=len(idx.shots))
            else:
                rows = shot_sheet.shots(path, meta, cancel)
                if not offset and meta["audio"] and not meta.get("silent_track") and meta["duration"] <= 480 and (
                        beats := film.rhythm(path, [s["s"] for s in rows[1:]], meta["duration"], cancel)):
                    result["rhythm"] = beats
            rows, page = _page(rows, offset, limit)
            shots = [{"cut": [s["s"], s["e"]], "seen": edit.seen(s),
                      **({"approximate":True} if s.get("approximate") else {})} for s in rows]
            times = shot_sheet.moments([s["cut"] for s in shots])
            result.update(page, shots=shots, frame_times=times)
            if not offset and render.has_edit(path):
                try:
                    rec = _saved(path, version)
                except (LookupError, ValueError):
                    result["hint"] = "The saved edit is stale. Treat this file as new footage."
                else:
                    result.update(_timeline_page(rec, offset, limit))
            if query and not shots:
                result["hint"] = "No tag or text match. Omit the query for the contact sheet or try search."
        # A talking head can have a matte too. Give the agent a usable crop on
        # the same page as the dialogue instead of requiring a second search.
        if finding := shot_sheet.margins(path, meta, result.get("frame_times"), cancel):
            result.update(finding)
        if not render.has_edit(path) and (edits := origin.notes([path], cancel=cancel)):
            result["origin"] = edits[0]
    again = habits.repeated(purpose)
    result["preferences"] = {"defaults": memory.defaults(purpose), "confirmed": memory.brief_rules(purpose),
                             **({"repeated": again} if again else {})}
    delivery.version(path, version)
    return result


def _patched(request, replace):
    """Set values by JSON Pointer. A known field of the timeline or of one of its items can be new, such as /fade_out or
    /audio/0/gain, and null takes an item out. A typo must never turn into a successful no-op."""
    result = deepcopy(request)
    if not isinstance(replace, dict):
        raise ValueError("replace needs a map of JSON Pointer paths to new values.")
    seen = set()
    for pointer, value in replace.items():
        if (not isinstance(pointer, str) or not pointer.startswith("/") or re.search(r"~(?![01])", pointer)
                or any(pointer.startswith(p + "/") for p in replace if isinstance(p, str))):
            raise ValueError(f"Use distinct, non-overlapping JSON Pointer paths, such as /overlays/0/text. Got {pointer!r}.")
        match = re.fullmatch(r"/video/(0|[1-9][0-9]*)/(start|end|file)", pointer)
        if match and int(match[1]) < len(request["video"]) and request["video"][int(match[1])].get("source"):
            key = {"start": "in", "end": "out", "file": "source"}[match[2]]
            pointer = f"/video/{match[1]}/{key}"
        if pointer in seen:
            raise ValueError(f"Replace {pointer} only once.")
        seen.add(pointer)
        node = result
        keys = pointer[1:].split("/")
        for i, part in enumerate(keys):
            key = part.replace("~1", "/").replace("~0", "~")
            if isinstance(node, list) and re.fullmatch(r"0|[1-9][0-9]*", key) and int(key) < len(node):
                key = int(key)
            elif isinstance(node, dict) and key not in node and i == len(keys)-1 and (
                    i == 0 or i == 2 and keys[0] in ("video", "overlays", "audio", "subtitle_tracks")):
                # What kind of item it is decides which fields it takes.
                kind = {k: node[k] for k in ("text", "waveform") if k in node}
                timeline.check_edit_fields({key: value} if i == 0 else
                                           _canonical_layers({keys[0]: [{}] * int(keys[1]) + [{**kind, key: value}]}))
                if key == "volume":  # it takes the place of the saved level
                    node.pop("gain", None)
                    node.pop("mute", None)
            elif not isinstance(node, dict) or key not in node:
                from .contract import suggestion
                hint = suggestion(key, node) if isinstance(node, dict) else ""
                raise ValueError(f"No such path {pointer!r} in the saved timeline. "
                                 + (hint or "Use prepare_edit, indices start at 0."))
            if i == len(keys)-1:
                node[key] = value
            else:
                node = node[key]
    shots = result["video"]
    if not isinstance(shots, list) or not shots or None in shots:
        raise ValueError("replace keeps every shot. To take one out, use remove=[[start, end]] with video, so that titles and "
                         "sound follow the cut.")
    for track in ("overlays", "audio", "subtitles", "subtitle_tracks"):  # last, since paths count in the saved timeline
        if isinstance(items := result.get(track), list):
            result[track] = [item for item in items if item is not None]
    return result


def _rewrite(request, change):
    if not isinstance(change, list) or len(change) != 2 or not all(isinstance(s, str) and s.strip() for s in change):
        raise ValueError('Use replace_text=["old wording", "new wording"] with two non-empty strings.')
    old, new = change
    if old.strip() == new.strip():
        raise ValueError("Use different wording for replace_text.")
    written = [(p, text) for _, _, p, text in timeline.text_fields(request)] + list(subs.words(request))
    # A title can wrap in one size only. Count wrapped and unwrapped occurrences together.
    words = re.compile("\n?".join(r"\s" if c.isspace() else re.escape(c) for c in old))
    matches = [(p, text) for p, text in written if words.search(text)]
    if not matches:
        raise ValueError("No exact match in editable titles, labels or written subtitles. "
                         "Inspect the saved text with prepare_edit. Words baked into footage cannot be replaced.")
    path, text = matches[0]
    start, end = words.search(text).span()
    if len(matches) != 1 or words.search(text, start + 1):
        raise ValueError(f"Multiple matches, at {', '.join(p for p, _ in matches[:4])}{', …' if len(matches) > 4 else ''}. "
                         "Specify more of the line or use prepare_edit and replace by path.")
    changed = text[:start] + new + text[end:]
    if "\n" in text[start:end] and "\n" not in changed and edit.width(changed) > max(map(edit.width, text.split("\n"))):
        from .layers import on_two_lines
        changed = on_two_lines(changed)
    return _patched(request, {path: changed}), path


def _kept(files, purpose, whole):
    """The settings the user keeps, for a first version made from these files. They are for new clips: with no purpose, a
    request that changes one thing in a `whole` recording leaves its shape, sound and picture as they are."""
    kept = memory.defaults(purpose)
    if whole and not purpose:
        kept = {k: v for k, v in kept.items() if k not in taste.ADDED}
    if (kept.get("captions") or kept.get("voice_clean")) and files and all(map(render.has_edit, files)):
        kept = {k: v for k, v in kept.items() if k not in ("captions", "voice_clean")}  # finished movies come with both
    return kept


def _continuous_music(request, info, edge):
    """Keep one uninterrupted section of the original soundtrack across picture cuts."""
    if not info["audio"]:
        raise ValueError("music_bed needs a source with audio.")
    duration = timeline.normalize(request)["duration"]
    spare = info["duration"] - duration
    if spare < -.05:
        raise ValueError("The edit outlasts the music. Use a timeline to choose how the track should end.")
    track = {"source": request["video"][0]["source"], "role": "music"}
    if spare > 0:
        fade = min(.32, duration / 2)
        if edge == "end":
            track.update({"in": round(spare, 4), "fade_in": fade})
        else:
            track["fade_out"] = fade
    for clip in request["video"]:
        clip["mute"] = True
    request["audio"] = [track]


def _source_edit(path, info, cuts, quotes, selection, remove, max_pause, captions, speed, retime_to, music_bed, report, cancel):
    if sum(value is not None for value in (quotes, cuts, selection, remove)) > 1:
        raise ValueError("Choose one of quotes, cuts, selection or remove.")
    if not info["width"] or not info["duration"]:
        raise ValueError("Give a video, or use a timeline with pictures and an audio track.")
    omitted = []
    # FFmpeg prints only centiseconds in the input header. A frame-accurate end
    # may be up to half a centisecond higher than that rounded value.
    limit = info["duration"] + .005000001
    if cuts is not None:
        edit.validate_ranges(cuts, limit)
    if selection is not None or isinstance(remove, dict):
        idx = edit.Index(path)
        if selection is not None:
            cuts = passages.resolve(idx, selection)
        else:
            cuts, omitted = passages.removals(idx, remove)
    else:
        if remove is not None:
            cuts, omitted = edit.without_ranges(remove, info["duration"])
        if quotes is not None or max_pause is not None or captions:
            idx = _indexed(path, True, report, cancel)
            if quotes is not None:
                cuts = quote_ranges(idx, quotes)
    if cuts is None:
        cuts = [[0, info["duration"]]]
    if max_pause is not None:
        from .recut import tighten
        cuts = tighten(idx.words, cuts, max_pause)
    edit.validate_ranges(cuts, limit)
    if retime_to is not None:
        speed = math.fsum(e - s for s, e in cuts) / retime_to
    low, high = timeline.SPEED
    if speed is not None and not low <= speed <= high:
        raise ValueError(f"These cuts would play at {speed:g}x. Choose a speed from {low} to {high} or change the selection.")
    request = {"video": [{"source": str(path), "in": s, "out": e, **({"speed": speed} if speed is not None else {})}
                         for s, e in cuts],
               "captions": (quotes is not None or selection is not None) if captions is None else captions}
    if music_bed:
        _continuous_music(request, info, music_bed)
    if info.get("subtitle_tracks"):  # it keeps the tracks it came with
        request = subs.added(request, subs.inside(path, cancel), _whole(path))
    return request, omitted


def _canonical_layers(request):
    """Translate common spellings once. The saved request and every revision use native keys."""
    from .timeline import caption_position, num

    def rename(item, old, new, where):
        if old not in item:
            return
        if new in item:
            raise ValueError(f"Use {new} alone at {where}. Remove {old}.")
        item[new] = item.pop(old)

    if not isinstance(request, dict):
        return request
    result = deepcopy(request)
    if isinstance(result.get("size"), str):
        result["size"] = exact_size(result["size"])
    if "caption_style" in result:
        result["caption_style"] = caption_position(result["caption_style"])
    for track in ("video", "audio", "overlays"):
        if not isinstance(result.get(track), list):
            continue
        for i, item in enumerate(result[track]):
            if not isinstance(item, dict):
                continue
            where = f"{track}[{i}]"
            if track == "overlays":
                if "video" in item and {"image", "sequence", "text", "waveform"} & item.keys():
                    raise ValueError(f"Use one source at {where}. Give video layers their own entry.")
                rename(item, "video", "source", where)
            if track == "video":
                rename(item, "file", "source", where)
                if "source" in item and "at" not in item:
                    rename(item, "start", "in", where)
                    rename(item, "end", "out", where)
                if type(item.get("transition")) in (int, float):  # how long it takes
                    item["transition"] = {"type": "fade", "duration": item["transition"]} if item["transition"] else None
            if track != "overlays" and "volume" in item:
                # Elsewhere volume is a ratio, as in FFmpeg. gain counts decibels.
                if "gain" in item:
                    raise ValueError(f"Use gain alone at {where}. Remove volume.")
                ratio = num(item.pop("volume"), where + " volume", 0, 4)
                item["gain"] = round(max(-60, 20 * math.log10(ratio)), 2) if ratio else -60
                if not ratio and track == "video":
                    del item["gain"]
                    item["mute"] = True
            if track == "audio" and "out" in item:
                if "end" in item or item.get("loop") or item.get("pin") is not None:
                    raise ValueError(f"Use end on the output clock at {where}, or pin.until on a pinned track. Remove out.")
                start = num(item.get("start", 0), where + " start", 0)
                cut = num(item.get("in", 0), where + " in", 0)
                speed = num(item.get("speed", 1), where + " speed", .25, 4)
                stop = num(item.pop("out"), where + " out", cut)
                item["end"] = start + (stop - cut) / speed
    return result


def _timeline_input(request):
    """Catch common agent guesses before they turn into a full, untrimmed movie."""
    hint = ('For one source use video="/path/talk.mp4", cuts=[[2,5]] without timeline. '
            'For a montage use timeline={"video":[{"source":"/path/talk.mp4","in":2,"out":5}]}.')
    if not isinstance(request, dict) or not isinstance(request.get("video"), list) or not request["video"]:
        raise ValueError(hint)
    for i, c in enumerate(request["video"]):
        if not isinstance(c, dict) or not any(k in c for k in ("source", "image", "title", "color", "colour", "sequence")):
            raise ValueError(f"Missing picture at video[{i}]. {hint}")
        if c.get("source") or c.get("sequence"):
            if bad := ({"start", "end", "start_time", "end_time", "cuts"} & c.keys()):
                raise ValueError(f"Use in and out at video[{i}] instead of {', '.join(sorted(bad))}. {hint}")
            if "at" not in c and "duration" in c:
                raise ValueError(f"Moving clip video[{i}] uses in and out in source seconds. Use speed to change "
                                 "playback or retime_to on a direct video edit for a specific playing time.")
    timeline.check_edit_fields(request)


def _loop_rate(request, fps):
    """Use the nominal rate only if each pass keeps its frame count and lands exactly on time."""
    native = Fraction(str(fps))
    nominal = round(native)
    if nominal not in (24, 30, 60, 120) or native != Fraction(nominal * 1000, 1001):
        return None
    elapsed = []
    for shot in request["video"]:
        if "in" not in shot or "out" not in shot:
            return None
        seconds = (shot["out"] - shot["in"]) / shot.get("speed", 1)
        count = seconds * nominal
        if not math.isclose(count, round(count), rel_tol=0, abs_tol=1e-6):
            return None
        elapsed.append(seconds)
    total = math.fsum(elapsed)
    if round(total * float(native)) == round(total * nominal):
        return str(nominal)
    return None


def _output_rate(fps, request, info, previous, speed, max_bytes, *, direction=None):
    """An unconstrained speed-up of one recording can retain more of its motion."""
    if fps not in (None, "source"):
        return fps  # timeline.normalize validates numeric and fractional frame rates
    source = previous[1]["timeline"]["fps"] if previous else media.rate(info["fps"]) if info and info.get("fps") else None
    if fps == "source":
        if source is None:
            raise ValueError('fps="source" needs a video with a known frame rate.')
        return source
    if direction == "pingpong" and source:
        return _loop_rate(request, source)
    if (not source or not speed or speed <= 1 or max_bytes is not None
            or len(request["video"]) != 1 or request["video"][0].get("speed") != speed
            or any(request.get(k) for k in ("audio", "overlays", "captions", "subtitles", "caption_file"))):
        return None
    rate = Fraction(str(source))
    if 1 <= rate < 60:
        return str(min(60, (rate * Fraction(str(speed))).limit_denominator(1001)))
    return None


def _seen_and_heard(request):
    """Split an edit into picture and sound, to tell which encoded stream of a trim still applies."""
    mix, level = ("audio", "loudness", "voice_clean"), timeline.SOUND
    aside = {"codec", "purpose", "subtitle_tracks"}
    return [[{k: v for k, v in request.items() if k != "video" and k not in aside and (k in mix) == sound},
             [{k: v for k, v in clip.items() if (k in level) == sound} for clip in request["video"]]]
            for sound in (False, True)]


def _whole(path):
    return timeline.normalize({"video": [{"source": str(path)}]})


def _follow_cut(lines, clock, request):
    """Written subtitles timed to the movie that was given, where the new cut plays those moments."""
    track = {"language": "en", "lines": lines, "shots": subs.shots(clock)}
    return [{"start": start, "end": end, "text": text}
            for start, end, text in subs.placed([track], timeline.normalize(request), written_on=clock)[0]["lines"]]


def _replace_mix(request):
    """Silence only the old audio sources. A new layer still has its own clock and controls."""
    if request.get("captions") or request.get("snap") or request.get("audition") or any(
            layer.get("waveform") for layer in request.get("overlays") or []):
        raise ValueError("The old soundtrack drives captions, beats or a waveform. "
                         "Use a full timeline to decide what should follow the new sound.")
    cleared = {**request, "audio": [], "video": [
        {**clip, "mute": True} if clip.get("source") and "at" not in clip else clip for clip in request["video"]
    ]}
    if request.get("overlays"):
        cleared["overlays"] = [{**layer, "mute": True} if layer.get("source") else layer
                               for layer in request["overlays"]]
    return cleared


def _new_sound(audio, mute):
    """Whether supplied sound joins the mix or replaces it. Muting the footage under new sound asks for the same."""
    rows = [dict(row) if isinstance(row, dict) else row for row in (audio if isinstance(audio, list) else [audio])]
    flags = [row.pop("replace") for row in rows if isinstance(row, dict) and "replace" in row]
    if any(type(flag) is not bool for flag in flags):
        raise ValueError("audio.replace must be true to replace the mix or false to add a layer.")
    return rows, mute or any(flags)


def _append_layers(request, overlays, audio):
    """Add to a saved edit without re-authoring its other tracks or moving existing indices."""
    supplied = {}
    for key, rows in (("overlays", overlays), ("audio", audio)):
        if rows is None:
            continue
        if isinstance(rows, dict):
            rows = [rows]
        if not isinstance(rows, list) or not rows or not all(isinstance(row, dict) and row for row in rows):
            raise ValueError(f"{key} needs an object or a nonempty list of layers.")
        supplied[key] = rows
    if not supplied:
        return request
    supplied = _canonical_layers(supplied)
    timeline.check_edit_fields(supplied)
    for row in supplied.get("overlays") or []:
        if row.get("source") and "box" not in row and not str(row["source"]).lower().endswith(timeline.IMAGES):
            row.update(box=[0, 0, 1, 1], fit=row.get("fit", "auto"))  # B-roll plays over the whole frame
    return {**request, **{key: [*(request.get(key) or []), *rows] for key, rows in supplied.items()}}


def _with_text(request, text, *, auto_style=True, look=None):
    items = text if isinstance(text, list) else [text]
    if not items or any(not isinstance(o, dict) or not isinstance(o.get("text"), str) or not o["text"].strip()
                        for o in items):
        raise ValueError('add_text needs a text object or list, e.g. {"text":"Opening","position":"top-left","end":3}.')
    if any("shot" in item for item in items):
        clock = timeline.normalize(request)
        spans = timeline.times(clock)
        items = deepcopy(items)
        for item in items:
            if "shot" not in item:
                continue
            shot = item.pop("shot")
            if shot == "last":
                shot = len(spans)-1
            if type(shot) is not int or not 0 <= shot < len(spans) or {"start","end","last"} & item.keys():
                raise ValueError(f"shot needs a video slot from 0 to {len(spans)-1} or 'last', without start, end or last.")
            item["start"], item["end"] = spans[shot]
    timeline.check_edit_fields({"overlays": items})
    # Preserve indices of all existing titles, images and cutaways, including on revisions.
    titles = [{"position": "bottom-left" if o.get("style") == "lower-third" else "center",
               **({} if "last" in o else {"start": 0, "end": None}), **o} for o in items]
    # Materialize defaults only at creation. Corner labels need contrast against
    # moving scenery. A pre-existing title or explicit styling always wins.
    for title in titles:
        if title.get("style") == "lower-third":
            continue
        pos, corner = title.get("position"), timeline.is_label(title)
        if "panel" in title and "color" not in title:
            title.setdefault("background", "#101620B8")
        elif auto_style and isinstance(pos, str) and not ({*timeline.TITLE_KEYS, "font_size", "panel"} & title.keys()):
            title.update({"size": .07, "background": "#101620C8"} if corner else {"size": .08}, **timeline.styled({"position": pos}, look))
    return {**request, "overlays": [*(request.get("overlays") or []), *titles]}


def edit_video(output, *, video=None, cuts=None, trim=None, region=None, order=None, quotes=None, selection=None,
               remove=None, remove_silence=None, voice_clean=None, timeline=None, panels=None, base=None, version=None,
               unsaved=False, replace=None, replace_text=None, add_text=None, overlays=None, audio=None, music_bed=None, layout=None, flatten=False, rules=None, max_pause=None, captions=None, subtitles=None, caption_style=None,
               subtitle_tracks=None,
               size=None, fit=None, purpose=None, direction=None, mute=False, loudness=None, codec=None,
               stabilize=None, look=None, hide=None, smooth=None,
               max_duration=None, max_bytes=None, speed=None, retime_to=None, fps=None, dry_run=False, check="auto", sidecars="all",
               preview_times=None, preview=None, report=lambda frac, msg: None, cancel=None):
    """One call for selection, render, verification and a durable editor handoff."""
    from . import verify
    from .timeline import picture_fit
    media.check_cancel(cancel)
    from .contract import valid_option
    fit = picture_fit(fit)
    valid_option("codec", codec)
    from . import audio_edit, caption_presets
    parts, mute = (mute, False) if isinstance(mute, list) else (None, mute)
    if type(mute) is not bool or parts is not None and not (parts and all(
            _tokens(p) if isinstance(p, str) else isinstance(p, (list, tuple)) and len(p) == 2 for p in parts)):
        raise ValueError('Use mute=true for a silent video, or list words and [start, end] seconds, e.g. ["big shot", [12.3, 12.8]].')
    if direction not in (None, "reverse", "pingpong"):
        raise ValueError("Direction is reverse or pingpong.")
    if parts and music_bed:
        raise ValueError("music_bed plays the whole original sound. Leave out mute, or cut first and mute in the next edit.")
    replacing_mix = False
    if audio is not None:
        (audio, replacing_mix), mute = _new_sound(audio, mute), False
    silence = (audio_edit.silence_settings(remove_silence)
               if remove_silence is not None and remove_silence is not False else None)
    without_fillers, remove = fillers.asked(remove)
    if stabilize is not None and type(stabilize) is not bool:
        raise ValueError("Use stabilize=true on a moving video.")
    if smooth is not None and type(smooth) is not bool:
        raise ValueError("Use smooth=true for slow motion without steps.")
    if any(x is not None for x in (look, stabilize, smooth)):
        if timeline is not None or panels is not None:
            raise ValueError("Set look, stabilize and smooth on each timeline clip or use video for all shots.")
        if look is not None and (not isinstance(look, dict) or not look):
            raise ValueError("Set look to an object with lut or colour adjustments.")
    if voice_clean is not None and type(voice_clean) is not bool:
        raise ValueError("Use voice_clean=true to clean clip audio and narration.")
    if voice_clean and mute:
        raise ValueError("Choose voice_clean or mute. A muted video has no voice to treat.")
    if silence and (not video or base or timeline or panels or mute or any(x is not None for x in (
            cuts, quotes, trim, selection, remove, order, max_pause, music_bed, direction))):
        raise ValueError('Use remove_silence with video as the only selection, or beside remove="fillers". '
                         "Use max_pause instead to trim indexed speech by word.")
    if without_fillers and (not (video or base) or timeline or panels or mute or any(x is not None for x in (
            cuts, quotes, trim, selection, order, music_bed, direction))):
        raise ValueError('Use remove="fillers" with video as the only selection. Ranges in the same list, remove_silence and max_pause go with it.')
    delivery.check_sidecars(sidecars)
    audio_only = (silence is not None or voice_clean or without_fillers) and Path(output).suffix.lower() in audio_edit.FORMATS
    out = delivery.movie_path(output) if audio_only else delivery.destination(output)
    if audio_only and (not video or mute or parts or flatten or captions or check == "full" or any(x is not None for x in (
            base, replace, replace_text, layout, timeline, panels, cuts, trim, region, order, quotes, selection, remove,
            add_text, overlays, audio, music_bed, rules, max_pause, subtitles, subtitle_tracks, caption_style, size, fit, purpose,
            direction, codec, max_duration, max_bytes, speed, retime_to, fps, preview_times, stabilize, look, hide, smooth))):
        raise ValueError('For an audio file give video, remove_silence, remove="fillers", voice_clean and optional loudness. '
                         "Use a movie output for other edits.")
    areas, hide = hiding.on_screen(hide)
    if areas and timeline is not None:
        raise ValueError('In a complete timeline, put the area on its clip as "hide", in fractions of the recording\'s own picture and its seconds.')
    external_words = isinstance(caption_style, dict) and "words_file" in caption_style
    preset = caption_style.get("preset") if isinstance(caption_style, dict) else None
    if external_words and captions is False:
        raise ValueError("Remove captions=false to show the words from .words.json.")
    if check not in ("auto", "media", "full"):
        raise ValueError("check must be auto, media or full.")
    if captions is not None and type(captions) is not bool:
        raise ValueError("captions must be true or false.")
    for name, val in (("max_duration", max_duration), ("retime_to", retime_to), ("speed", speed)):
        if val is not None and (type(val) not in (int, float) or not math.isfinite(val) or val <= 0):
            raise ValueError(f"{name} must be a positive number.")
    if loudness is not None:
        if loudness is not False and (type(loudness) not in (int, float) or not -40 <= loudness <= -5):
            raise ValueError("Use loudness=false to keep the level or a target between -40 and -5 LUFS.")
        if mute and loudness is not False:
            raise ValueError("Remove loudness or mute. Silent video has no mix to adjust.")
    if mute and any(isinstance(layer, dict) and (layer.get("mute") is False or layer.get("waveform"))
                    for layer in (overlays if isinstance(overlays, list) else [overlays])):
        raise ValueError("Use mute for silence. Omit it to hear or draw the sound of an overlay.")
    if mute and isinstance(timeline, dict) and timeline.get("audio"):
        raise ValueError("Remove mute or timeline.audio. To silence only the footage, set mute on its clips.")
    if direction or mute:
        if not (video or mute and not direction and timeline) or panels is not None or captions or music_bed or any(
                x is not None for x in (quotes, selection, max_pause)) or isinstance(remove, dict):
            raise ValueError("Use direction or mute with video and timed cuts, without speech selection, panels or music.")
        if direction and remove is not None:
            raise ValueError("For reverse or pingpong, use cuts to select the ranges to keep.")
    if music_bed is not None and (music_bed not in ("start", "end") or video is None or captions or
                                  quotes is not None or selection is not None or isinstance(remove, dict) or max_pause is not None):
        raise ValueError("Use music_bed start or end with a source video and timed cuts only. "
                         "It plays the original music continuously and cannot follow speech edits.")
    if speed is not None and retime_to is not None:
        raise ValueError("Choose speed or retime_to. Omit both for the original pace.")
    if size is not None:
        if not isinstance(size, str):
            raise ValueError('Use a size string, e.g. "1280x720" or "9:16".')
        size = exact_size(size)
    # A complete timeline describes its own layers. Only style a new shorthand title.
    style_title = add_text is not None
    arrange = panels is not None and (video is not None or base is not None)
    if panels is not None:
        from . import panels as split
        if (flatten or any(arg is not None for arg in (timeline, order, region, replace, layout, trim,
                cuts, speed, retime_to, selection, quotes, remove, max_pause, music_bed))):
            raise ValueError("Use panels alone or rearrange a saved split screen with video. Add text or captions or change "
                             "size together.")
        if not arrange:
            timeline = split.compose(panels, size, fps, cancel)
            fps = None
    if timeline is not None:
        if caption_style is not None and isinstance(timeline, dict):
            if timeline.get("caption_style", caption_style) != caption_style:
                raise ValueError("The timeline and the call set different caption styles. Give one.")
            timeline, caption_style = {**timeline, "caption_style": caption_style}, None
        if fps is not None and isinstance(timeline, dict):
            if timeline.get("fps", fps) != fps:
                raise ValueError(f"The timeline sets fps {timeline['fps']} and the call {fps}. Give one.")
            timeline, fps = (timeline if fps == "source" else {**timeline, "fps": fps}), None
        # A list of timed labels is an unambiguous add_text request. Save
        # canonical overlays so the next session can address and move them.
        if isinstance(timeline, dict) and "text" in timeline:
            if not timeline["text"] or "overlays" in timeline or add_text is not None:
                raise ValueError("Use one nonempty list of text layers in overlays, without timeline.text or add_text.")
            timeline = timeline.copy()
            add_text = timeline.pop("text")
        timeline = caption_presets.import_words(_canonical_layers(timeline), out)
        _timeline_input(timeline)
        if video and base is None and version is None and str(video) == timeline["video"][0].get("source"):
            # Some clients repeat the first source at the top level. No selectors may be lost.
            if flatten or direction or mute or any(x is not None for x in (
                    cuts, quotes, trim, selection, order, region, remove, max_pause, speed, retime_to, music_bed)):
                raise ValueError("With a complete timeline, put selections and speed inside timeline.video.")
            video = None
    from_file = isinstance(subtitles, str)
    if subtitles is not None:
        if not isinstance(subtitles, (list, str)) or not subtitles:
            raise ValueError("subtitles needs a list of start, end and text in output seconds, or the path of a subtitle file.")
        if from_file:
            subtitles = subs.imported({"subtitles": subtitles})["subtitles"]
        if video and captions is None:
            captions = False
    if subtitle_tracks is not None:
        subs.added({}, subtitle_tracks)  # a broken file or language stops here, before any work
    if video is not None and (timeline is not None or base is not None):
        raise ValueError("Use video for edits like order, trim, size and replace_text. "
                         "For a complete timeline omit video. To revise an existing timeline use base and version.")
    if quotes is not None:
        _validate_quotes(quotes)  # Reject malformed requests before building a speech index.
    if trim is not None and any(x is not None for x in (cuts, quotes, selection, remove, order)):
        raise ValueError("Use trim alone or with speed. Omit cuts, quotes, selection, remove and order.")
    recutting = any(x is not None for x in (cuts, trim, remove, order, speed, retime_to))
    source_only = any(x is not None for x in (quotes, selection, max_pause, music_bed, region)) or isinstance(remove, dict)
    if video is None and source_only:
        raise ValueError("quotes, selection, transcript removals, region and max_pause need video.")
    if video is None and recutting and (not base or timeline is not None or replace is not None):
        raise ValueError("Use cuts, trim, remove, order or speed with video or a saved base, without timeline or replace.")
    if order is not None and (source_only or flatten):
        raise ValueError("Use order with a saved edit only. For a raw video, list cuts in the desired order.")
    if replace_text is not None and (not (base or video) or flatten or timeline is not None or replace is not None
                                    or source_only):
        raise ValueError("Use replace_text on a saved movie, without flatten, a new timeline or path replacements.")
    if video and version and base is None and replace is not None and not (source_only or recutting or flatten):
        base, video = video, None
    if base is None and (rules is not None or replace is not None):
        raise ValueError("replace and rules require a base edit and its version. "
                         "Run prepare_edit(video), then pass base=video and version from the result.")
    if base is not None and not version:
        raise ValueError("Run prepare_edit on base and pass its version.")
    if region is not None:
        if not video:
            raise ValueError("Use region with video. A timeline takes region on each clip.")
        from .timeline import check_area
        if region != "active":
            check_area(region, "region")
    if video == "" or base == "":
        raise ValueError("Give a file path for video or base.")
    verify.parse(rules)
    src = Path(base or video).expanduser().resolve(strict=True) if base or video else None
    if src:
        version = delivery.version(src, version)
    elif version is not None:
        raise ValueError("version requires video or base.")
    if type(flatten) is not bool or (flatten and not video):
        raise ValueError("flatten is a boolean for video. A base revision always uses the original timeline.")
    from . import recut
    if replacing_mix and music_bed:
        raise ValueError("Choose audio.replace or music_bed. Use audio without replace to add a new layer.")
    previous, recovered, fallback, trimmed = None, False, None, None
    typed = []
    verified_guard = None
    removed, factor = [], None
    info = media.probe(src, cancel=cancel) if src else None
    gaps, ums, spoken = [], [], []
    if without_fillers:
        if remove is not None:
            edit.validate_ranges(remove, info["duration"])
        ums = _fillers(src, version, flatten, report, cancel, max_pause)
        spoken = [row["cut"] for row in ums if "cut" in row]
    if silence:
        report(.02, "measuring quiet passages")
        gaps = audio_edit.trim(src, info, silence, audio_only=audio_only, without=spoken, cancel=cancel)
    if gaps or spoken:
        gaps = remove = edit.union([*(remove or []), *gaps, *spoken], gap=.05 if spoken else 0)
        recutting = True
    if audio_only:
        target = -16. if voice_clean and loudness is None else loudness or None
        result = audio_edit.deliver(src, out, info, version, gaps, silence, voice_clean, target, dry_run, cancel)
        return {**result, "fillers": ums} if without_fillers else result
    if info and not info["width"] and (voice_clean or silence):
        raise ValueError("Use an audio output (.wav, .flac, .m4a or .mp3) with an audio-only source.")
    # retime_to always refers to the final movie, including the return trip.
    target = retime_to / 2 if direction == "pingpong" and retime_to else retime_to
    playback = dict(cuts=cuts, remove=remove, order=order, trim=trim, speed=speed, retime_to=target)
    # A range in spoken words can also trim an existing edit. Never
    # silently replace its saved captions or clips with a flat export.
    saved = video and not flatten and render.has_edit(src)
    saved_speech = saved and (quotes is not None or selection is not None or isinstance(remove, dict)
                               or max_pause is not None)
    if saved_speech:
        if region is not None or sum(x is not None for x in (quotes, selection, cuts, remove)) > 1:
            raise ValueError("Choose one of quotes, cuts, selection or remove. Set region separately on a saved movie.")
        recutting, source_only = True, False
    if unsaved and (timeline is not None or silence or selection is not None or isinstance(remove, dict)
                    or not base and (not saved or source_only)):
        raise ValueError("unsaved=true continues what the user changed in Studio. Give the saved movie as video, without a complete "
                         "timeline. Sentence numbers, remove_silence, region and flatten work on the exported file instead. "
                         "To choose speech, use quotes.")
    # A fresh chat often knows only the movie's filename. Prefer its original
    # sources whenever every independent track can be carried forward safely.
    if saved and not source_only:
        try:
            record = _saved(src, version)
            verified_guard = revision_guard(src, record)
            verified_guard()
            opened = review.with_draft(record) if unsaved else record
        except (OSError, LookupError, ValueError) as exc:
            if saved_speech or unsaved:
                raise
            fallback = f"Using the delivered file as footage because the saved edit cannot be replayed. {exc}"
        else:
            if saved_speech:
                _speech_playback(playback, opened, src, quotes, selection, max_pause, report, cancel)
            if parts:
                opened = {**opened, "request": _mute_parts(opened["request"], parts, report, cancel, opened["timeline"])}
            if areas:
                covered, covers = hiding.placed(opened, areas, cancel)
                opened = {**opened, "request": covered}
            try:
                if recutting:
                    if codec == "copy" and not recut.copyable(opened["timeline"], opened["request"]):
                        raise recut.ComplexEdit("Copying keeps the delivered streams, with their fades and moves as they are.")
                    request, removed, factor = recut.apply(opened, copy_picture=codec == "copy", typed_out=typed, **playback)
                    if codec == "copy" and not unsaved and not areas and (first := recut.one_range(record["timeline"], **playback)) is not None:
                        trimmed = first, deepcopy(request)
                else:
                    request = deepcopy(opened["request"])
            except recut.ComplexEdit as exc:
                if saved_speech or unsaved:
                    raise
                fallback = f"Using the delivered file as footage. {exc}"
            else:
                previous = (src, record)
                recovered = True
                # On a supplied movie, captions=False asks for no *new* speech
                # captions. Carry any visible ones through, just as a flat cut
                # would. Explicit track changes use base and version.
                if not captions or request.get("subtitles") or request.get("caption_file"):
                    captions = None
    raw = video is not None and not recovered  # a file without an edit, which can have many shots
    if raw and (replace_text is not None or arrange or order is not None):
        why = fallback or " ".join(origin.notes([src], cancel=cancel))
        if replace_text is not None:
            raise ValueError("replace_text needs the original editable timeline. " + (why or "The supplied movie has no saved edit."))
        raise ValueError(why or ("Pass a saved split screen with editable panels." if arrange else
                                 "order needs a saved timeline. Use cuts on raw footage."))
    kept = {}  # what the user has chosen for new videos and this request leaves open
    if base is None and not recovered and codec != "copy":
        written = timeline or {}
        kept = _kept([src] if video else [clip["source"] for clip in written.get("video", []) if clip.get("source")],
                     purpose or written.get("purpose"),
                     video and (render.has_edit(src) or not any(x is not None for x in (trim, cuts, quotes, selection, remove, max_pause))))
        if (captions is not None or preset or external_words or mute or direction or music_bed
                or any(written.get(key) is not None for key in ("captions", "caption_words"))
                or kept.get("captions") and (subtitles or written.get("subtitles") or written.get("caption_file"))):
            kept.pop("captions", None)
        captions = kept.get("captions", captions)
    if voice_clean and loudness is None:
        loudness = kept.get("loudness", -16.)
    if base is not None:
        if timeline is not None and replace is not None:
            raise ValueError("Choose a complete timeline or replace paths.")
        rec = _saved(src, version)
        previous = (src, rec)
        opened = review.with_draft(rec) if unsaved else rec
        if parts and timeline is None:
            opened = {**opened, "request": _mute_parts(opened["request"], parts, report, cancel, opened["timeline"])}
        if areas:
            covered, covers = hiding.placed(opened, areas, cancel)
            opened = {**opened, "request": covered}
        if recutting:
            request, removed, factor = recut.apply(opened, copy_picture=codec == "copy", typed_out=typed, **playback)
        else:
            request = (subs.carried(timeline, opened["request"]) if timeline is not None
                       else _patched(opened["request"], replace or {}))
        if replace:
            request = _canonical_layers(request)
            if any(isinstance(v, (list, dict)) for v in replace.values()):
                _timeline_input(request)
    elif raw:
        if trim is not None:
            cuts = recut.trim_range(trim, info["duration"])
        if preset and captions is None and not subtitles:
            captions = True
        request, omitted = _source_edit(src, info, cuts, quotes, selection, remove, max_pause,
                                        False if replacing_mix or external_words else captions, speed, target, music_bed, report, cancel)
        if region is not None and region != "active":
            for item in request["video"]:
                item["region"] = region
        if parts:
            silent = _mute_parts({"video": [{"source": str(src)}]}, parts, report, cancel)["video"][0]["mute_at"]
            for item in request["video"]:
                if inside := [part for part in silent if part[0] < item["out"] and part[1] > item["in"]]:
                    item["mute_at"] = inside
        if areas:
            whole, covers = hiding.placed({"request": {"video": [{"source": str(src)}]}, "timeline": _whole(src)}, areas, cancel)
            for item in request["video"]:
                if inside := [area for area in whole["video"][0]["hide"] if area.get("in", 0) < item["out"] and area.get("out", math.inf) > item["in"]]:
                    item["hide"] = deepcopy(inside)
    elif timeline is not None:
        request = timeline
    elif not recovered:
        raise ValueError("Give a source video, a complete timeline, or a base render with version.")
    if parts and timeline is not None:
        request = _mute_parts(request, parts, report, cancel)
    if direction or mute:
        request = recut.playback(request, direction, mute)
    if look is not None or stabilize is not None:
        request = {**request, "video": [dict(clip) for clip in request["video"]]}
        count = 0
        for clip in request["video"]:
            if not any(k in clip for k in ("source", "image", "sequence")):
                continue
            if look:
                merged = {**(clip.get("look") or {}), **look}
                if "lut" in merged and merged["lut"] is None:
                    del merged["lut"]
                clip["look"] = merged or None
            if "at" not in clip and "image" not in clip:
                if stabilize is not None:
                    clip["stabilize"] = stabilize
                count += 1
        if stabilize and not count:
            raise ValueError("stabilize needs a moving clip.")
        if look and not any(c.get("source") or c.get("image") or c.get("sequence") for c in request["video"]):
            raise ValueError("Set look on footage or an image.")
    if hide is not None:
        request = hiding.asked(request, hide)
    if smooth is not None:
        request = slow_motion.asked(request, smooth)
    if arrange:
        request = split.arrange(request, panels)
    if timeline is not None and base is None and "subtitle_tracks" not in request:
        request = subs.brought(request, cancel)
    if from_file or subtitle_tracks is not None:
        # The times in a file are those of the movie that was given. A complete timeline has a clock of its own.
        clock = None if timeline is not None or not src else opened["timeline"] if previous else _whole(src)
        if from_file and clock:
            subtitles = _follow_cut(subtitles, clock, request)
        if subtitle_tracks is not None:
            request = subs.added(request, subtitle_tracks, clock)
    if replace_text is not None:
        request, changed_path = _rewrite(request, replace_text)
    if external_words:
        captions = True
        request = {**request, "captions": True}
    if subtitles is not None:
        stacked = (preset or (request.get("caption_style") or {}).get("preset")) == "bilingual-stack"
        if request.get("subtitles") or request.get("caption_file") or (recovered and request.get("captions") and not stacked):
            raise ValueError("This edit already has subtitles. Change the existing track with replace or a complete timeline.")
        request = {**request, "subtitles": subtitles}
    bottom = None
    if caption_style is not None:
        from .timeline import caption_position, caption_style as validate_style
        if not isinstance(caption_style, dict) or not caption_style:
            raise ValueError('Give caption_style as an object, e.g. {"preset":"bold-box"}.')
        if isinstance(layout, dict) and "caption_style" in layout:
            raise ValueError("Set caption_style once, directly or in layout.")
        if not captions and not any(request.get(key) for key in ("captions", "subtitles", "caption_file")):
            raise ValueError("caption_style needs captions=true, written subtitles or a saved subtitle track.")
        style = caption_position({**(request.get("caption_style") or {}), **caption_style})
        request = caption_presets.import_words({**request, "caption_style": style}, out)
        bottom = (validate_style(request["caption_style"]) or {}).get("position")
    from . import auto_frame, framing
    if (raw and (request.get("captions") or subtitles) and not music_bed
            and (bottom is None or bottom >= .8)
            and not layout and (fit or kept.get("fit")) not in ("crop", "pad") and speed in (None, 1) and retime_to is None):
        try:
            indexed = edit.Index(src)
        except LookupError:
            pass
        else:
            request = auto_frame.protect_graphics(request, indexed.shots)
    request = _append_layers(_replace_mix(request) if replacing_mix else request, overlays, audio)
    by_word = (request.get("subtitles") and not request.get("captions")
               and (request.get("caption_style") or {}).get("preset") in caption_presets.BY_WORD)
    heard = any(track and track.get("source") == "speech" for track in request.get("subtitle_tracks") or [])
    if by_word or (captions or request.get("captions") or heard) and not request.get("caption_words"):
        _index_dialogue(request, report, cancel, any_track=by_word)
    title_look = add_text is not None and memory.defaults(purpose or request.get("purpose")).get("title_style")
    if add_text is not None:
        plain, request = (_with_text(request, add_text, auto_style=style_title, look=style) for style in (None, title_look))
    # The source for a revision is the movie the caller supplied. Its first
    # underlying camera clip can have an entirely different size or orientation.
    if previous and (size == "source" or fit and not size) and timeline is None:
        size = "%dx%d" % tuple(opened["timeline"]["size"])
    fps = _output_rate(fps, request, info, previous, speed if video else None, max_bytes, direction=direction)
    kept_level = None
    if (loudness is False and previous and timeline is None and not replacing_mix
            and not (voice_clean is False and request.get("voice_clean"))):
        # false leaves the level alone. A saved edit can hold a target, and without it the movie would drop back to
        # its recordings' own levels. Replacing the mix or undoing voice cleanup does start from those.
        kept_level = previous[1]["timeline"]["loudness"]
        loudness = kept_level if voice_clean else None
    overrides = {"captions": captions, "size": size, "fit": fit, "purpose": purpose, "fps": fps,
                 "voice_clean": voice_clean, "loudness": loudness, "codec": "hevc" if codec == "h265" else codec}
    request = {**request, **{k: v for k, v in overrides.items() if v is not None}}
    if "captions" in kept:
        del request["captions"]  # chosen early for the transcripts. Applied and named here with the others
    request, applied = render.with_defaults(request, kept)
    if request.get("auto_panels"):
        from .panels import reflow
        reflow(request)
    if title_look and request["overlays"] != plain["overlays"]:
        applied["title_style"] = title_look
    if video and not previous and not music_bed and not request.get("voice_clean"):
        request.setdefault("loudness", False)  # a cut of a single recording should not become a louder mix
    margins = {}
    if region is not None:
        from .shot_sheet import unbox
        margins = unbox(request, info, cancel, None if region == "active" else region)
    if add_text and not layout and (margins.get("margin_mark") or recovered):
        from .shot_sheet import place_credit
        margins.update(place_credit(request))
    reshaped, pieces = opened if previous and size and timeline is None else None, len(request["video"])
    if layout is not None or reshaped or raw and size and auto_frame.reshapes(size, {"timeline": _whole(src)}):
        if not size or not isinstance(size, str):
            raise ValueError("Give the destination size with layout, e.g. 9:16.")
        same = layout is None or reshaped and not auto_frame.reshapes(size, reshaped)  # the other shots stay as they are
        fit = request.get("fit") or "auto" if raw else fit or (None if same else "auto")
        framed = film.NOTES.get(fit or (None if "fit" in auto_frame.by_framx(request) else request.get("fit")) or "auto")
        request = framing.adapt(request, size, fit, layout, saved=reshaped, finished=raw or bool(reshaped), cancel=cancel)
    elif any(item.get("fit") == "auto" for item in (request, *(request.get("overlays") or []))):
        request = deepcopy(request)
        if not previous and request.get("fit") == "auto":
            auto_frame.fill(request, request.get("size"), cancel=cancel)
        auto_frame.fill_overlays(request, opened["request"].get("overlays") or () if previous else (), cancel=cancel)
    by_shot = len(request["video"]) > pieces and framed
    excerpt = None
    if trimmed:
        # Copy the delivered picture only if the trim is the whole change to it. The sound may still be remixed.
        picture, heard = (a == b for a, b in zip(_seen_and_heard(request), _seen_and_heard(trimmed[1])))
        excerpt = {"first": trimmed[0], "sound": heard and not parts} if picture else None
    if check == "auto":
        # Stay light. A full check hears and reads the whole movie, often for longer than the edit takes.
        # It runs on request.
        speech = request.get("captions") or quotes or selection or isinstance(remove, dict) or max_pause
        layered = (request.get("audio") or request.get("caption_file") or request.get("filters") or
                   any("text" not in o for o in request.get("overlays") or []) or
                   any(c.get("transition") or c.get("camera") or c.get("look") for c in request["video"]))
        check = "subtitles" if request.get("subtitles") else "source" if speech or layered else "media"

    if previous and verified_guard is None:
        verified_guard = revision_guard(*previous)

    def guard():
        if previous:
            # A failed recovery can leave a guard for the rejected timeline.
            # Only a revision drawn from those assets depends on it.
            verified_guard()
        elif src:
            delivery.version(src, version)
        picked = remove if isinstance(remove, dict) else selection
        if picked is not None:
            passages.check(edit.Index(src), picked["transcript"])

    source_mix = None
    if (not dry_run and video and not previous and not music_bed and not mute and not direction and info["audio"]
            and request["video"][0]["in"] == 0 and request["video"][-1]["out"] == info["duration"]):
        from . import sound
        from .timeline import normalize
        source_mix = sound.original_aac(normalize(request), cancel=cancel)
    frames, sheets = [], []

    def sample_plan(clock, captioned):
        frames.extend(framing.check_times(preview_times, clock, 1))
        if dry_run:
            sheets.append(render.draft_sheet(clock, captioned, frames, report, cancel))

    if unsaved and not dry_run:
        review.apply_fixes(opened)
    silent = spoken_words.silences(request) if parts else None
    if not recutting:
        typed = timeline_diff.typed_subtitles(opened, request) if unsaved else None
    result = delivery.render_edit(request, out, previous=previous, rules=rules, check=check, dry_run=dry_run,
                                  typed_subtitles=typed,
                                  on_plan=sample_plan if preview_times is not None else None,
                                  source_mix=source_mix, excerpt=excerpt, require_subtitles=subtitles is not None,
                                  guard=guard, sidecars=sidecars, report=report, cancel=cancel, max_duration=max_duration, max_bytes=max_bytes,
                                  written=timeline is not None or not previous, applied=applied)
    if previous and not dry_run:
        made = review.record(out)
        noted = edit_log.log_revision(str(out), previous[1], made)
        if noted and (again := habits.repeated(everywhere=True, reviews=[noted["id"]])):
            result["repeated"] = again
    if replace_text is not None:
        result["text_change"] = {"path": changed_path, "before": replace_text[0], "after": replace_text[1]}
    if areas:
        result["notes"] += covers
    if direction:
        result["direction"] = direction
    if mute:
        result["muted"] = True
    if parts:
        result["muted_parts"] = silent
        if not silent:
            result["notes"].append("None of what you muted is left in this cut.")
        elif any(p["text"] for p in silent) and any(request.get(key) for key in ("captions", "subtitles", "caption_file")):
            result["notes"].append("The captions were left as they are, so they can still show the muted words.")
    if info:
        result["input_media"] = {k: info[k] for k in ("duration", "width", "height", "fps", "format", "audio")}
    if silence:
        silent = round(math.fsum(b-a for a, b in gaps) - math.fsum(b-a for a, b in spoken), 6)
        result["remove_silence"] = {**silence, "removed_seconds": silent}
        if silent <= 0:
            result["notes"].append("No silence met the specified threshold, length and padding. All audio was kept.")
    if without_fillers:
        result["fillers"] = ums
    if request.get("voice_clean"):
        result["voice_clean"] = True
    mix = result.get("audio", {})
    if kept_level is not None and mix.get("loudness") is not None and mix.get("target") == kept_level:
        result["notes"].append(f"Kept the saved {kept_level:g} LUFS target. For the recorded level, "
                               'set "loudness":false in its timeline.')
    if trim is not None:
        result["trim"] = trim
    if max_duration is not None:
        result["max_duration"] = max_duration
    if removed:
        result["removed"] = removed
    if factor is not None:
        result["speed"] = factor
        if retime_to is not None:
            result["retime_to"] = retime_to
    if margins:
        result.update(margins)
        if margins.get("matte_fill"):
            result["notes"].append("Filled the frame after removing bars. Auto fit allows up to 1% per edge here.")
        if margins.get("margin_warning"):
            result["notes"].append(margins["margin_warning"])
        if margins.get("margin_mark") or margins.get("margin_corner"):
            side = margins.get("margin_corner", "upper right")
            result["notes"].append(f"Retained a possible margin credit as an editable {side} overlay. Inspect its placement.")
    if by_shot:
        result["notes"].append(by_shot)
    if fallback:
        result["notes"].append(fallback)
    elif not previous:
        result["notes"] += origin.notes([clip.get("source") for clip in request["video"]], flatten, cancel)
    if unsaved:
        result["unsaved"] = {**opened["unsaved"], "included": True}
        if not dry_run:
            drafts.settle(made)
    elif previous and (waiting := review.unsaved(previous[1])):
        result["unsaved"] = waiting
    if previous and previous[1].get("renamed"):
        result["renamed"] = True
        result["notes"].append(f"This file is an exact copy of {previous[1]['renamed']}. Continued its saved edit.")
    if recovered:
        result["resumed"] = {"base": str(src), "version": version}
        result["notes"].append("Rebuilt the saved edit from its original sources. Titles and captions remain editable.")
    if raw:
        if omitted:
            # Use the actual output clock, including frame rounding and any requested retiming.
            starts = [clip["in"] for clip in request["video"]]
            times = [start for start, _ in result["spans"][:len(starts)]] + [result["spans"][len(starts)-1][1]]
            result["removed"] = [{"source": span, "at": times[bisect_left(starts, span[1])]} for span in omitted]
        result["speed"] = request["video"][0].get("speed", 1.0)
        if retime_to is not None:
            result["retime_to"] = retime_to
    if preview_times is not None:
        result.update(preview_times=preview_times, preview_frames=frames)
        if not dry_run:
            result["frame_times"] = preview_times
        # The saved movie is already delivered. A sheet error cannot unpublish it.
        try:
            media.check_cancel(cancel)
            image = sheets[0] if dry_run else sheet(result, cancel)
            if preview is None:
                result["sheet"] = delivery.save_sample(image, ".jpg")
            else:
                preview(image)
        except (RuntimeError, ValueError, OSError) as ex:
            media.check_cancel(cancel)
            if dry_run:
                raise
            result.setdefault("preview_errors", []).append(str(ex))
    return result


def _reopen_text(editable):
    """Surface useful operations at the point where the next chat starts."""
    if panels := editable.get("panels"):
        return (f"Saved {len(panels['slots'])} panels ({panels['layout']}). Reopen the MP4 as video. "
                'Use panels={"order":[1,0]} for a two-panel swap. add_text accepts panel=0,1,… in screen order.')
    count = editable["video_slots"]
    choices = ["--size", "--max-bytes"]
    if editable["text_fields"]:
        choices.append("--replace-text OLD NEW")
    if editable["can_recut"]:
        choices += ["--trim HEAD TAIL", "--remove"]
    if editable["can_order"]:
        choices.append("--order")
    keep = " --add-text checks unchanged audio and can copy untouched frames." if editable.get("title_edit_points") else ""
    return (f"Saved {count} video slot{'s' if count != 1 else ''}. Reopen as --video for " +
            ", ".join(choices) + "." + keep)


def _next_edit(result):
    """Use tool arguments in MCP replies. Shell flags belong in the CLI."""
    edit = result["editable"]
    if edit.get("panels"):
        return _reopen_text(edit)
    options = []
    if edit["can_order"]:
        options.append(f'order (list all slots 0–{edit["video_slots"]-1})')
    if edit["can_recut"]:
        options.append("cuts, remove or trim in output seconds")
    if edit["text_fields"]:
        options.append('replace_text=["old","new"]')
    options.extend(['add_text={"text":"…"}', "size"])
    checks = " Check copied_frames, same_audio_packets, same_srt." if edit.get("title_edit_points") else ""
    return ("edit_video with MP4 as video, new output. Omit timeline. " + ", ".join(options) + "." + checks)


def _change_list(result, noun="change", whence=""):
    count, rows = result["total_edits"], result["edits"]
    more = f", {len(rows)} shown" if count > len(rows) else ""
    return "\n".join([f"{count or 'No'} {noun}{'' if count == 1 else 's'}{whence}{more}.", *timeline_diff.as_text(rows)])


def _unsaved_text(found, missing, mcp):
    """Changes the user made in Studio and has not saved, and how to build on them."""
    if found.get("included"):
        return f"Includes the changes the user has not saved in Studio, last edited {found['edited']}."
    words = found.get("corrected_words")
    listed = [_change_list(found)] if "edits" in found else []
    return "\n".join([f"The user has unsaved changes to {Path(found['video']).name} in Studio, last edited {found['edited']}. {missing}.",
                      *listed, *([f"{words} corrected word{'' if words == 1 else 's'} in the transcript."] if words else []),
                      f"If they belong in this edit, call edit_video on this movie with {'unsaved=true' if mcp else '--unsaved'}. "
                      "Times and shot numbers then count in the changed cut. If you are not sure, ask the user."])


def summary(result, *, mcp=False):
    """Readable in the shell and by clients that ignore structured MCP content."""
    if result.get("audio_only"):
        output = delivery.chat_link(result["output"]) if mcp and result.get("version") else result["output"]
        ums = result.get("fillers")
        silent = [r for r in result["removed"] if r not in [row.get("cut") for row in ums or []]]
        return "\n".join([f"{result['status']} {output} ({result['duration']:.3f} s)",
                          *(_fillers_lines(ums, result["status"]) if ums is not None else []),
                          (f"Removed {len(silent)} silent intervals. " if ums is None or silent else "")
                          + f"Voice cleanup {'on' if result['voice_clean'] else 'off'}."])
    if "mode" in result:
        # A transcript line can be used as a quote verbatim. Show surrounding lines with a distinct prefix.
        info = result["media"]
        dims = f", {media.size_text(info)} at {info['fps']:g} fps" if info.get("width") else ""
        audio = ", silent audio track" if info.get("silent_track") else ", audio" if info.get("audio") else ", silent"
        lines = [f"{result['video']} ({info['duration']:g} s{dims}{audio})\nversion {result['version']}"]
        if result.get("origin"):
            lines.append(result["origin"])
        if saved := result.get("hand_edits"):
            lines.append(f"The user changed this movie in Studio, {_change_list(saved)}")
        if earlier := result.get("earlier_studio_edits"):
            lines.append(f"Earlier Studio save of {Path(earlier['video']).name}, {_change_list(earlier)}\n"
                         "Those paths refer to the earlier edit. Use the current timeline below for new changes.")
        if waiting := result.get("unsaved"):
            lines.append(_unsaved_text(waiting, "The saved movie does not have them", mcp))
        if edit := result.get("editable"):
            lines.append(_next_edit(result) if mcp else _reopen_text(edit))
        if token := result.get("transcript"):
            lines.append(f"transcript {token} (sentence numbers stay the same across searches)")
            lines.append("Each [in, out] is a suggested speech cut. Keep exact decimals to avoid clipped words or flash frames.")
            if result.get("shot_changes"):
                lines.append("Picture changes at " + ", ".join(f"{t:.12g}" for t in result["shot_changes"]) + " s.")
            if result.get("graphics"):
                intervals = ", ".join(f"{a:g}–{b:g}" for a, b in result["graphics"])
                lines.append(f"Possible slides, charts or on-screen text at {intervals} s. For a straight cut use the original video "
                             "with cuts and captions or subtitles. Default framing leaves room for captions around the graphics.")
        if found := result.get("fillers"):
            lines += _fillers_lines(found)
        if result.get("best_match"):
            lines.append(f"Best match #{result['best_match']} ({result['match_type']}). * marks matching lines.")
        if result.get("outline"):
            lines.append("Samples across this recording. Use offset without a query to read each section.")
            for sample in result["outline"]:
                lines.append(f'  Offset {sample["offset"]} at {sample["start"]:g} s, #{sample["sample"]} {sample["text"]}')
        if beats := result.get("rhythm"):
            lines.append(film.rhythm_text(beats))
        if any(row.get("approximate") for row in result.get("shots", [])):
            lines.append("~ marks a shot that starts or ends in a dissolve or a fade. Leave a margin there or inspect nearby frames.")
        for row in result.get("passages", []) + result.get("shots", []):
            a, b = row["cut"]
            number = f"#{row['number']} " if "number" in row else "~" if row.get("approximate") else ""
            lines.append(f"{'*' if row.get('match') else ' '} {number}[{a:.12g}, {b:.12g}] {row.get('text', row.get('seen'))}")
            if row.get("uncertain"):
                lines.append("  Check spelling of " + ", ".join(row["uncertain"]))
            if row.get("words"):
                lines.append("  Words " + " ".join(f'#{w["number"]} {w["text"]} {w["start"]:.12g}-{w["end"]:.12g}' for w in row["words"]))
        for key in ("marks", "timeline", "timeline_page", "array_lengths", "revision", "last_check", "preferences"):
            if key not in result or (key == "preferences" and not any(result[key].values())):
                continue
            value = result[key]
            if mcp and key == "revision" and value.get("available"):
                # Keep measured changes, coverage, rules and verdicts in text.
                # Machine tolerances also travel in structured content.
                value = {k: v for k, v in value.items() if k != "tolerances"}
            lines.append(f"{key} " + json.dumps(value, ensure_ascii=False, separators=(",", ":")))
        if region := result.get("active_region"):
            if warning := result.get("margin_warning"):
                lines.append(f"Possible active area {region}. {warning}")
            else:
                credit = (' This preserves a possible credit in the bars as an upper right overlay. Inspect it after cropping.'
                          if result.get("margin_mark") else "")
                lines.append(f'Black margins around {region}. Use region="active" to remove them.{credit}')
        if result.get("next_offset") is not None:
            lines.append(f"Continue at offset {result['next_offset']} of {result['total']}.")
        if result.get("hint"):
            lines.append(result["hint"])
    else:
        w, h = result["size"]
        output = result["output"]
        if mcp and result.get("version"):
            output = delivery.chat_link(output)
        lines = [f"{result['status']} {output} ({result['duration']:.3f} s, {w}x{h})"]
        if lost := result.get("hand_edits"):
            lines.append(f"The user changed {Path(lost['video']).name} in Studio. This edit undoes {_change_list(lost)}\n"
                         f"To keep them, pass {lost['video']} as video and make only the new change.")
        if waiting := result.get("unsaved"):
            lines.append(_unsaved_text(waiting, "This edit leaves them out", mcp))
        if again := result.get("repeated"):
            lines.append(habits.repeated_text(again, "Another video was changed to this after its first version too. "
                                              "If the user asked for it here,"))
        if quiet := result.get("remove_silence"):
            lines.append(f"Removed {quiet['removed_seconds']:g} s below {quiet['threshold_db']:g} dB, "
                         f"leaving {quiet['padding']:g} s around audible passages.")
        if "fillers" in result:
            lines += _fillers_lines(result["fillers"], result["status"])
        if result.get("voice_clean"):
            lines.append("Cleaned clip sound and narration before adding music.")
        if editable := result.get("editable"):
            lines.append(_next_edit(result) if mcp else _reopen_text(editable))
        if times := result.get("preview_times"):
            kind = "Draft" if result["status"] == "planned" else "Export"
            lines.append(f"{kind} frames at " + ", ".join(f"{t:g}" for t in times) + " s.")
        for layout in result.get("motion_layout", [])[:8]:
            rows = [f"{r['text']} ({r['font_px']} px)" for r in layout["rows"]]
            lines.append(f"Title {layout['slot']} ({layout['style']}), top to bottom\n" + "\n".join(rows))
        if plan := result.get("caption_layout"):
            lines.append(f"Caption area estimate {plan['top']:.1%}–{plan['bottom']:.1%} from the top, "
                         f"{plan['font_px']} px type, {plan['rows']} rows reserved." +
                         (" Keep the bottom at or above the 73% line for phone controls." if plan["phone"] else ""))
        if source := result.get("input_media"):
            audio = "" if source["audio"] else ", no audio"
            rate = f" at {source['fps']:g} fps" if source["fps"] else ""
            lines.append(f"Input {source['duration']:g} s, {source['width']}x{source['height']}{rate}, {source['format']}{audio}.")
        if result.get("applied"):
            lines.append(f"From the user's saved preferences: {taste.in_words(result['applied'])}.")
        if "edits" in result:
            lines.append(_change_list(result, "timeline change", " from the base"))
        if trim := result.get("trim"):
            lines.append(f"Trimmed {trim[0]:g} s from the start and {trim[1]:g} s from the end before retiming.")
        if info := result.get("media"):
            sound = ", audio decoded" if info.get("audio") else ", no audio stream"
            lines.append(f"Decoded {info['frames']} frames at {result['fps']} fps, {info['format']}{sound}, {info['bytes']:,} bytes.")
        if result.get("direction"):
            lines.append("Playback " + ("forward then reverse" if result["direction"] == "pingpong" else "reverse") +
                         ". Keep source credits unless the user specifically requested their removal.")
        if result.get("muted"):
            lines.append("Muted output.")
        if result.get("subtitle_tracks"):
            lines.append(subs.as_text(result["subtitle_tracks"]))
        if silent := result.get("muted_parts"):
            lines.append("Muted " + ", ".join(f"{p['start']:g}–{p['end']:g} s" + (f" “{p['text']}”" if p["text"] else "")
                                              for p in silent[:12]) + (f" and {len(silent) - 12} more" if len(silent) > 12 else "") + ".")
        if result.get("cuts"):
            lines.append(f"cuts {result['cuts']}")
            if len(result["spans"]) > 1:
                lines.append(f"Output spans {result['spans']}.")
        for omission in [] if result.get("fillers") else result.get("removed", [])[:12]:
            lines.append(f'Removed {omission["source"]} in the source. Check {omission["at"]:g} s in the result.')
        if budget := result.get("file_limit"):
            measured = f"{result['media']['bytes']:,} bytes. " if result.get("media") else ""
            lines.append(f"{measured}File limit {budget['max_bytes']:,} bytes.")
        if "max_duration" in result:
            lines.append(f"Within the {result['max_duration']:g} s limit.")
        if result.get("speed", 1) != 1:
            lines.append(f"Playback speed {result['speed']:.5g}x.")
        if result.get("audio_tempo_filter") == "atempo":
            lines.append("Retimed clip audio uses FFmpeg atempo to preserve pitch.")
        for layer in result.get("inserts", [])[:4]:
            state = "muted" if layer["mute"] else "audio enabled"
            lines.append(f"{layer['path']} {Path(layer['source']).name} from {layer['in']:g} s, {state}, "
                         f"{layer['start']:g}–{layer['end']:g} s, frames [{layer['frames'][0]}, {layer['frames'][1]})")
        for title in result.get("titles", [])[:4]:
            lines.append(f"{title['path']}/text {json.dumps(title['text'][:100], ensure_ascii=False)} "
                         f"{title['position']} {title['start']:g}–{title['end']:g} s, "
                         f"frames [{title['frames'][0]}, {title['frames'][1]})")
        if result.get("version"):
            lines.append(f"version {result['version']}")
            if result.get("srt"):
                lines.append(delivery.chat_link(result["srt"]) if mcp else result["srt"])
            audio = result.get("audio") or {}
            if audio.get("loudness") is not None and audio.get("peak") is not None:
                if result.get("same_audio_packets"):
                    lines.append(f"Retained mix {audio['loudness']} LUFS, peak {audio['peak']} dBFS.")
                else:
                    lines.append(f"Mix before encoding {audio['loudness']} LUFS, peak {audio['peak']} dBFS.")
                    if source and source["audio"] and not result.get("resumed") and audio.get("target") is None:
                        change, limited = audio.get("change"), audio.get("limited")
                        gain = " and ".join([f"Loudest peaks limited by up to {limited:g} dB"] * bool(limited) + [f"Peak protection {change:g} dB"] * bool(change))
                        lines.append(f"Source audio re-encoded. {gain or 'No gain adjustment'}.")
            if runs := result.get("clip_audio"):
                weakest = min(row["min_correlation"] for row in runs)
                sources = ", ".join(f"{q['file']} at {q['source_in']:g}s" for q in runs[:6])
                count = sum(row["windows"] for row in runs)
                lines.append(f"Stereo matches {len(runs)} source runs at zero lag ({sources}{', …' if len(runs)>6 else ''}). "
                             f"Weakest correlation {weakest:g} in {count} audible windows, excluding 40 ms at each edge.")
            if evidence := delivery.continuity_text(result):
                lines.append(evidence)
            if result.get("words"):
                lines.append(result["words"]["path"])
            if sample := result.get("caption_sample"):
                lines.append(f"{result['captions']} cues. SRT sample")
                lines.extend(" ".join(row.splitlines()[1:]) for row in sample.split("\n\n")[:12])
            check = result["check"]
            if check["scope"] == "full":
                lines.append(checks.as_text(check))
            else:
                lines.append(check.get("notice") or f"{check['error']}\n{check['retry']}")
                lines.extend(x["detail"] for x in check.get("findings") or [] if x["detail"] not in result["notes"])
            if diff := result.get("comparison"):
                lines.append(f"Verification {diff['verification']}, {diff['total_changes']} changes.")
                lines.extend(f"{row['id']} {row['state']}  {row['reason']}" for row in diff["rules"])
        lines.extend(result["notes"])
    if "sheet" in result:
        lines.append(result["sheet"])
    if excerpt := result.get("audio_excerpt"):
        lines.append(f"Mono audio from {excerpt['start']:g} s for {excerpt['duration']:.3f} s")
        if "path" in excerpt:
            lines.append(excerpt["path"])
    lines.extend(result.get("preview_errors", []))
    return "\n".join(lines)
