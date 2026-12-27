"""The words a timeline plays, and when. Captions, checks and transcripts of an edit all count on these."""
from pathlib import Path

from . import caption_presets, edit, timeline


def speech_of(n: dict, *, require_word_times: bool = False, any_track: bool = False) -> list:
    """The speech a timeline plays, in output order: clips with their sound on and voice tracks, each as
    (name, index, in, out, output start, speed). Both are captioned and checked. When neither says a word, it is the
    talk of a picture on screen, as in a split screen. With `any_track`, all of these count, and songs too."""
    spans, indexes = timeline.times(n), {}
    video = n["video"]

    def index(src):
        if src not in indexes:
            indexes[src] = edit.index_of(src)
        return indexes[src]
    speech = []
    for i, (c, (s, _)) in enumerate(zip(video, spans)):
        if c["kind"] != "clip" or c["mute"] or c["reverse"] or not (idx := index(c["source"])):
            continue
        prev = video[i - 1] if i > 0 else None
        nxt = video[i + 1] if i + 1 < len(video) else None
        a, b, at = c["in"], c["out"], s
        if j := c.get("j_cut"):
            a, at = round(max(0.0, a - j), 6), s - j
        elif prev and (lp := prev.get("l_cut")):
            a, at = round(a + lp, 6), s + lp
        if l := c.get("l_cut"):
            b = round(b + l, 6)
        elif nxt and (jn := nxt.get("j_cut")):
            b = round(b - jn, 6)
        speech.append((f"video clip {i + 1}", idx, a, b, at, c["speed"]))
    shown = []
    for k, a in enumerate(n["audio"], 1):
        voice = any_track or a["role"] == "voice"
        if a.get("lost") or a["loop"] or not (voice or a["role"] == "effect" and timeline.on_screen(n["overlays"], a)) \
                or not (idx := index(a["source"])):
            continue
        if idx.words and not timeline.keeps_audio_timing(a.get("filters")):
            if require_word_times and voice:
                raise ValueError(f"audio {k}: the voice filters cannot reuse indexed word times. Use start, in or speed "
                                 "to place speech, or apply the filters to a new audio file and index it.")
            continue  # inspecting an earlier render, possibly indexed only after encoding
        end = a["in"] + (a["end"] - a["start"]) * a["speed"]
        (speech if voice else shown).append(
            (f"audio {k}", idx, a["in"], round(end, 6) if a.get("anchor") else round(end, 3), a["start"], a["speed"]))
    for k, o in enumerate(n["overlays"], 1):
        if o["kind"] == "media" and not o["still"] and not o["mute"] and (idx := index(o["path"])):
            shown.append((f"overlay {k}", idx, o["in"], round(o["in"] + o["end"] - o["start"], 3), o["start"], 1))
    if any_track or not any(a <= w["s"] < b for _, idx, a, b, *_ in speech for w in idx.words):
        speech += shown
    return sorted(speech, key=lambda x: x[4])


def respell(speech: list, fixes: list):
    """Put word fixes that are not saved yet into the indexes that this speech was read from. Nothing is written."""
    indexes = {idx.source: idx for _, idx, *_ in speech}
    for fix in fixes:
        idx = indexes.get(str(Path(fix["source"]).expanduser().resolve()))
        k, text = int(fix["k"]), " ".join(str(fix["text"]).split())
        if idx and text and 0 <= k < len(idx.words):
            idx.words[k] = {**idx.words[k], "w": text, "src": "user"}


def played_words(n: dict, speech: list) -> list[tuple]:
    """Every word that plays, in output order, as (start, end, word, index of its file) in output seconds: placed as
    the captions place them (edit.placed)."""
    runs = played_through(speech, n)
    return sorted(((ws, we, w, runs[k][2]) for k, ws, we, w in edit.placed([(i.words, a, b, at, sp) for _, _, i, a, b, at, sp in runs])),
                  key=lambda x: x[0])


def played_by(name: str) -> tuple[str, int]:
    """The track and index of what plays a row of speech_of."""
    kind, k = name.rsplit(" ", 1)
    return {"video clip": "video", "overlay": "overlays"}.get(kind, kind), int(k) - 1


def track_speech(n: dict) -> list[dict]:
    """The words of narration and of pictures that talk on screen, in output seconds, each with the item it moves with."""
    rows = []
    for run in speech_of(n):
        kind, i = played_by(run[0])
        if kind != "video" and (words := played_words(n, [run])):
            rows.append({"kind": kind, "i": i,
                         "words": [{"w": w["w"], "s": round(s, 3), "e": round(e, 3)} for s, e, w, _ in words]})
    return rows


def silenced_words(n: dict) -> list[dict]:
    """The words mute_at silences, in output seconds. Captions still show them."""
    rows, plays = [], {(h.track, h.i): h for h in timeline.heard(n)}
    for name, idx, a, b, *_ in speech_of(n):
        h = plays[played_by(name)]
        for x, y in n[h.track][h.i].get("mute_at", ()):
            rows += [{"w": w["w"], "s": round(h.output(w["on"]), 3), "e": round(h.output(w["off"]), 3), "p": 1.0}
                     for w in idx.words if a <= w["s"] < b and x <= (w["on"] + w["off"]) / 2 <= y]
    return sorted(rows, key=lambda w: w["s"])


def silences(tl: dict) -> list[dict]:
    """When the movie of a timeline is silent on purpose, with the words said there."""
    n = timeline.normalize(tl)
    words = silenced_words(n)
    return [{"start": round(a, 2), "end": round(b, 2), "text": _said(words, a, b)} for a, b in timeline.silenced(n)]


def _said(words, a, b):
    return edit.join(w["w"] for w in words if a <= (w["s"] + w["e"]) / 2 <= b).strip(" ,.;:!?，。；：！？、")


def muted(n):
    """What the user muted, by its words or else by its place in the file, so that a later cut leaves the names as they are."""
    words, names = silenced_words(n), []
    for h in timeline.heard(n):
        item = n[h.track][h.i]
        for a, b in item.get("mute_at", ()):
            start, end = sorted((h.output(a), h.output(b)))
            if start < end:
                names.append(_said(words, start, end) or f"{Path(item.get('source') or item['path']).name} [{a:g}-{b:g}]")
    return names


def heard_elsewhere(tl: dict, n: dict, before: dict | None = None) -> list[str]:
    """Where an edit plays what it mutes in another place, such as in a teaser. What the record `before` had is not named again."""
    def found(tl, n):
        rows, asked = [], {track: tl.get(track) or [] for track in ("video", "overlays", "audio")}
        for h in timeline.heard(n) if any(item.get("mute_at") for items in asked.values() for item in items) else ():
            item, name = n[h.track][h.i], {"video": "video clip", "overlays": "overlay", "audio": "audio track"}[h.track]
            rows.append((f"{name} {h.i + 1}", item.get("source") or item["path"], sorted((h.source(h.start), h.source(h.end))),
                         item.get("mute_at") or (), asked[h.track][h.i].get("mute_at") if h.i < len(asked[h.track]) else ()))
        return {(path, a, b, round(start, 1), round(end, 1)): (name, other) for name, path, (start, end), _, own in rows if own is None
                for other, file, _, silent, _ in rows if file == path for a, b in silent if min(b, end) - max(a, start) > timeline.BLIP}
    known, told = found(*((before or {}).get(key) or {"video": []} for key in ("request", "timeline"))), {}
    for part, names in found(tl, n).items():
        if part not in known:
            told.setdefault((part[0], *names), {})[f"{part[1]:g}-{part[2]:g}"] = True
    return [f'{name} plays {", ".join(parts)} s of {Path(path).name}, which {other} mutes. Mute it there too with "mute_at", or give [] to '
            "keep the sound." for (path, name, other), parts in told.items()]


def corrected(n: dict, speech: list) -> list[list]:
    """The words of the captions that framx had wrong in an earlier transcript (index.restore_words), each with its file: the change
    of an edit that was made with that transcript."""
    if n["captions"] is False or n.get("caption_words"):
        return []
    return [[idx.source, *row] for _, idx, a, b, *_ in speech for row in idx.meta.get("sounds") or () if a <= row[0] < b]


def written_words(n: dict, lines: list) -> list[list[dict]]:
    """The words of lines the user wrote, timed by what plays under them (caption_presets.time_lines)."""
    return caption_presets.time_lines(lines, played_words(n, speech_of(n, any_track=True)) if lines else [])


def _matched_words(n, lines):
    """Match before cutting. Studio follows each word in its shot, a recut follows it on the old movie's clock."""
    heard = []
    for name, idx, a, b, at, speed in speech_of(n) if lines else ():
        track, i = played_by(name)
        if track != "video":
            continue
        shot = n["video"][i]
        lo, hi = max(shot["in"], a), min(shot["out"], b)
        for w in idx.words:
            if lo <= (middle := (w["s"] + w["e"]) / 2) < hi:
                heard.append((at + (w["s"] - a) / speed, at + (w["e"] - a) / speed, w["w"], [i, round(middle, 3)]))
    heard.sort(key=lambda w: w[0])
    for start, end, text in lines:
        yield caption_presets.said_in(text, start, end, heard)


def said_by_shots(n: dict, lines: list) -> list[list]:
    """For each word of a written line, [shot, source seconds] or None for a translation, narration or unmatched word."""
    return [[w and w[3] for w in row] for row in _matched_words(n, lines)]


def timed_lines(n, lines):
    """Each cue and the midpoints of its spoken words on the old movie."""
    for line, row in zip(lines, _matched_words(n, lines)):
        times = [w and (w[0] + w[1]) / 2 for w in row] if any(row) else []
        yield line, times


def after_cut(text, times, ranges):
    """Remove only words indexed in the missing parts of the old movie."""
    return caption_presets.after_cut(text, [None if t is None else not any(a <= t < b for a, b in ranges) for t in times])


def played_through(speech: list, n: dict) -> list:
    """Speech spans joined where clips play their sound straight on (timeline.sound_runs), or where a voice track
    carries a clip's speech across a cutaway: the mix plays them as one stretch, so the seam is no cut and no caption
    break. Each span as (first clip, last clip, index, in, out, output start, speed)."""
    run_of = {k: r[0] for r in timeline.sound_runs(n) for k in r}
    tol = 1 / float(timeline.rate(n)) + 0.001
    out, open_run = [], {}
    for what, idx, a, b, at, speed in speech:
        k = int(what.rsplit(" ", 1)[1]) - 1 if what.startswith("video clip ") else None
        r = run_of.get(k)
        if r is not None and r in open_run:
            j = open_run[r]
            first, _, pidx, pa, _, pat, psp = out[j]
            out[j] = (first, what, pidx, pa, b, pat, psp)
            continue
        if k is None:  # an L-cut continuation voice track joins the clip span it picks up from
            match = next((j for j in range(len(out) - 1, -1, -1)
                          if out[j][1].startswith("video clip ") and out[j][2].source == idx.source
                          and abs(out[j][6] - speed) < 1e-6 and abs(a - out[j][4]) <= 0.002 + 1e-9
                          and abs(at - (out[j][5] + (out[j][4] - out[j][3]) / out[j][6])) <= tol), None)
            if match is not None:
                first, _, pidx, pa, _, pat, psp = out[match]
                out[match] = (first, what, pidx, pa, b, pat, psp)
                continue
        if r is not None:
            open_run[r] = len(out)
        out.append((what, what, idx, a, b, at, speed))
    return out
