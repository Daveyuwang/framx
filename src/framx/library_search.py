"""Find moments in a saved movie without opening or indexing the source footage."""
from itertools import islice
import re
import unicodedata

from .edit import HAN
from .captioning import text_frames
from .timeline import overlay_fades, rate


def _normal(text):
    folded = unicodedata.normalize("NFKC", text).casefold().replace("’", "'")
    words = " ".join(re.findall(r"[^\W_]+(?:'[^\W_]+)*", folded))
    return re.sub(fr"(?<=[{HAN}]) (?=[{HAN}])", "", words)


def query_term(query):
    if not isinstance(query, str) or len(query) > 160 or not (term := _normal(query)):
        raise ValueError("Search for a word, a line or a clip name of up to 160 characters.")
    return term


def _matches(rows, term, kind):
    # A spoken sentence often wraps across captions. Stop at a long gap, and
    # report a match only once even if several windows contain the same text.
    window = []
    for start, end, raw in rows:
        text = " ".join(raw.split())
        if window and start - window[-1][1] > 1:
            window.clear()
        if not _normal(text):
            continue
        window.append((start, end, text))
        joined = " ".join(x[2] for x in window)
        clean = _normal(joined)
        while len(window) > 1:
            tail = " ".join(x[2] for x in window[1:])
            short = _normal(tail)
            if len(short) < len(term) or (term in clean and term not in short):
                break
            window.pop(0)
            joined, clean = tail, short
        if term in clean:
            yield _hit(kind, window[0][0], end, joined, clean.index(term))
            window.clear()


def _hit(kind, start, end, text, index):
    lo = max(0, min(index - 40, len(text) - 220))
    snippet = ("…" if lo else "") + text[lo:lo+220] + ("…" if lo+220 < len(text) else "")
    return {"kind": kind, "at": start, "end": end, "text": snippet}


def moments(rec, term):
    """Return a few distinct places to open. Use the saved output clock, including retimes."""
    timeline = rec["timeline"]
    found = []

    fps = rate(timeline) if timeline.get("fps") else None

    def collect(rows, kind, fade=0):
        for hit in islice(_matches(rows, term, kind), 3):
            # The transcript clock can fall between frames. Preserve it for sound edits and
            # supply a separate display frame for the player and prepare_edit(marks=…).
            if fps and kind != "speech":
                a, b = hit["at"], hit["end"]
                if kind == "title":
                    first, end = round(a * fps), round(b * fps)
                else:
                    first, end = text_frames(a, b, fps)
                end = min(end, timeline.get("frames", end))
                if first < end:
                    hit["frame"] = first + min(round(fade * fps), (end-first)//2)
            hit.update(at=round(hit["at"], 4), end=round(hit["end"], 4))
            found.append(hit)

    collect(rec.get("cues", ()), "caption", fade=float(1 / fps) if fps else 0)  # drawn up to a frame off its speech
    collect(rec.get("dialogue", ()), "speech")
    collect(timeline.get("subtitles") or (), "subtitle")
    for shot in timeline["video"]:
        if shot.get("kind") != "title":
            continue
        label = (shot.get("motion") or {}).get("label") or ""
        text = " ".join([label, *shot["title"]]).strip()
        start = float(shot["start"] / fps)
        collect([(start, start + float(shot["frames"] / fps), text)], "title", 0 if shot.get("motion") else .25)
    for overlay in timeline.get("overlays", ()):
        if overlay.get("kind") == "text":
            collect([(overlay["start"], overlay["end"], overlay["text"])], "text", overlay_fades(overlay)[0])
    unique = {}
    for hit in sorted(found, key=lambda x: x["at"]):
        unique.setdefault((hit["at"], hit["text"]), hit)
    return list(unique.values())[:3]


def select(row, rec, stat, term):
    """Only associate saved words with a current render. The editor rechecks its version on open."""
    current = stat.st_mtime_ns == rec.get("mtime") and not rec.get("outside")
    hits = moments(rec, term) if current else []
    if not hits and not any(term in _normal(row.get(k) or "") for k in ("name", "purpose", "source_name")):
        return False
    row.update(matches=hits, version=str(rec["mtime"]) if current else None, current=current)
    return True
