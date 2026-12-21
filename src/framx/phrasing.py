"""Recover navigable phrases when the recognizer misses punctuation in a long answer."""
from bisect import bisect_right

import numpy as np

LONG = 12  # seconds without a sentence boundary
MIN = 2  # avoid stranding short fragments at either end of a new passage


def needed(meta, sentences):
    return "pause_breaks" not in meta and any(row["e"] - row["s"] >= LONG for row in sentences)


def _pauses(words, db, hop):
    """A reliable cut has room inside a quiet stretch and separates the adjacent word midpoints.
    A recognizer can include the entire pause in the timestamps of the next word."""
    centers = [(w["s"] + w["e"]) / 2 for w in words]
    if not len(db) or any(a > b for a, b in zip(centers, centers[1:])):
        return
    first = max(0, int(words[0]["s"] / hop))
    levels = db[first:int(words[-1]["e"] / hop)]
    if not len(levels):
        return
    quiet = levels < min(-40, np.percentile(levels, 80) - 23)
    runs = np.flatnonzero(np.diff(np.r_[False, quiet, False])).reshape(-1, 2)
    for lo, hi in runs:
        if (hi - lo) * hop < .21:
            continue
        a, b = (first + int(lo)) * hop + .01, (first + int(hi)) * hop
        right = bisect_right(centers, a + .04)
        if not 0 < right < len(words):
            continue
        left, following = words[right-1:right+1]
        if (left["e"] > b or following["s"] < a - .24 or following["s"] > b + .12
                or left["e"] <= left["s"] or following["e"] <= following["s"]
                or left.get("pause_after") or left["off"] < a - .3 or following["on"] > b + .3):
            continue
        start = max(a + .05, centers[right-1] + .03, left["on"] + .01)
        end = min(b - .05, centers[right] - .03, following["off"] - .01)
        if start <= end:
            yield round(max(start, min(end, (a+b)/2)), 2), right, a, b


def _breaks(start, end, pauses):
    """Prefer a full pause, or the first clause after four seconds of speech."""
    for p in pauses:
        t, _, a, b = p
        if t-start < MIN or end-t < MIN:
            continue
        if b-a >= .5 or (end-start > 8 and t-start >= 4):
            yield p
            start = t


def refine(words, sentences, db, hop):
    """Leave text, language, word keys and recognition timestamps intact. Only tighten sound edges
    at the chosen pauses so cuts, captions and clipped-word checks agree on what was spoken."""
    count = 0
    for row in sentences:
        if row["e"] - row["s"] < LONG:
            continue
        group = words[row["w0"]:row["w1"]+1]
        pauses = _pauses(group, db, hop)
        for t, k, a, b in _breaks(row["s"], row["e"], pauses):
            left, right = group[k-1:k+1]
            off = min(t, max(a, left["on"], (left["s"] + left["e"])/2))
            on = max(t, min(b, right["off"], (right["s"] + right["e"])/2))
            left.update(pause_after=True, cut_after=t, cut_db=round(float(db[round((t-.01)/hop)]), 1), off=round(off, 3))
            right["on"] = round(on, 3)
            count += 1
    return count
