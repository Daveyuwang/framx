"""Candidate ranges worth cutting, for search with ranges: up to three distinct source ranges for a query, each with
its decisive time, the footage left around it in its shot, its camera and speech, similar takes and a clip to paste
into a timeline, plus one contact sheet with a row per candidate (its opening, decisive and ending pictures).

Seeds are what ordinary search finds: the sentences that match (edit.rank), each a moment of its own; the shots whose
Vision labels or text on screen match, ranked across all the videos searched, with words compared by their stems
("raft" finds "rafting"); and, with the optional extra visual, the shots that look like the query (visual.rank). They
are ordered by their summed reciprocal ranks. In one video that nothing matches, the strongest action its index
measured stands in. Each seed is measured from a decode of its part of its shot, at most WINDOW seconds
(motion.range_motion), so search never measures a whole video and motion.json stays as it is. That decode also finds
the hard cuts the index missed, and a range stays between them. With the extra, the picture model also scores two
pictures a second within SCORED seconds of the match (visual.dense) for the seeds that no sentence found.
"""
import json
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import edit, motion, visual
from .edit import fmt
from .media import check_cancel, grid

K = 5               # a seed scores 1 / (K + its rank) in each list that finds it
SEEDS = 3           # seeds measured per range asked for
WINDOW = 60.0       # seconds of a shot measured at most for one seed
AROUND = 5.0        # seconds measured on each side of a matched sentence
EDGE = 0.1          # seconds left out at each end of a shot: a frame of the shot before or after can sit there
BRIEF = 1.0         # seconds: a seed whose shot is shorter, less its edges, is measured only when no other gives a range
NEAR = 1.0          # seconds around a matched sentence within which its action counts
BLIP = 0.5          # seconds: action shorter than this does not move a sentence's decisive time
PAD = 0.7           # seconds kept before the action or the words begin and after they end
SHORTEST, LONGEST = 2.0, 10.0  # a range's length, unless its shot is shorter
STILL = 3.0         # seconds of a range with no action and no words to go by
HOLD = (3.0, 6.0)   # a hold's length
CALM = 20           # percentile of the measured action taken as calm
RISE = 0.25         # share of an action peak's height above the calm where its action rises and settles
STRONG = 0.5        # share of the highest action peak's height that a peak needs to be weighed as the decisive one
GAP = 1.0           # seconds of a dip that do not end an action
SCORED = 10.0       # seconds on each side of a match within which the picture model scores pictures
CLOSE = 0.3         # share of the range of picture scores, below the best, still taken as matching
TIE = 0.005         # picture scores this close to the best count as just as good
WEAK = 0.1          # a best picture score under this, or under half of the best candidate's, is a weak match
READ = 300          # keyframes of a folder's videos that the picture model has not read that a search reads itself
SAME_PICTURE = 0.92  # cosine of the picture model's vectors of two pictures from which they show one kind of shot
SAME_WORDS = 0.8    # share of their words two sentences have in common to be the same line said again
HOP = motion.HOP


@dataclass
class Seed:
    """A match: its shot and where in it the match points."""
    idx: edit.Index
    shot: dict
    anchor: float
    score: float = 0.0
    words: dict | None = None  # the sentence that matched
    focus: tuple | None = None  # its words that matched, or the query's phrase in it: first and last, in idx.words
    said: float | None = None  # where the first of them starts
    labels: list = field(default_factory=list)  # the words of Vision's labels or the text on screen that matched
    picture: float | None = None  # the time of the keyframe the picture model matched
    looks: float | None = None  # its score
    stand_in: bool = False  # the strongest action of a video that nothing matched


@dataclass
class Candidate:
    seed: Seed
    a: float
    b: float
    d: float
    why: str  # what chose the decisive time
    shot: tuple  # the shot as measured: it starts or ends at a cut the index missed, or where the picture ends
    cut: bool  # whether one of its ends is a cut the index missed
    action: tuple | None  # where the action around the decisive time rises and settles
    peak: float | None  # the strongest action inside the range
    camera: dict | None
    speech: dict | None  # None for a video indexed with speech off
    looks: float | None = None  # the picture model's score of the decisive picture (of the keyframe, without dense)
    best: float | None = None  # the best score of the pictures it scored around the match
    dense: bool = False  # whether looks is the decisive picture's
    weak: bool = False  # found by the picture model alone, and a weak match
    vector: np.ndarray | None = None  # the picture model's vector of the decisive picture
    similar: list = field(default_factory=list)  # (candidate, why)


@dataclass
class Found:
    query: str
    hold: bool
    asked: int
    candidates: list
    notes: list
    sheet: bytes | None
    pictures: bool  # whether the picture model could take part
    named: bool  # whether the lines name the file (a folder's)
    matched: int = 0  # matches found, measured or not
    spoken: bool = True  # whether a video searched has its speech transcribed
    stand_in: bool = False  # nothing matched: the candidates are the strongest action of the video
    unread: list = field(default_factory=list)  # names of a folder's videos the picture model left out

    def text(self) -> str:
        return describe(self)

    def data(self) -> dict:
        return {"query": self.query, "hold": self.hold, "candidates": [_data(c) for c in self.candidates],
                "notes": [line for line in (_stand_in(self), _unread(self)) if line] + self.notes}


class Skip(Exception):
    """A seed that gives no range, and why."""


def find(indexes: list, query: str, n: int, hold=False, report=lambda frac, msg: None, cancel=None, folder=False,
         left="") -> Found:
    """Up to n distinct candidate ranges for the query in these indexed videos (a folder's when folder is true; left
    is then the line naming the files of the folder that are not indexed). With hold, each is the steadiest stretch of
    its shot."""
    pictured = [i for i in indexes if i.meta.get("width")]
    unseen = [Path(i.source).name for i in indexes if not i.meta.get("width")]
    if not pictured:
        raise ValueError(f"{', '.join(unseen)}: no picture, so no range to find: search without ranges finds what is said")
    notes = [f"no picture, so not searched for ranges: {', '.join(unseen)}"] if unseen else []
    wanted, unread = None, []
    if visual.available():
        try:
            wanted = visual.embed_text([query], report)[0]
        except (OSError, RuntimeError, ValueError) as e:
            notes.append(f"the picture model is not available ({str(e)[:200]})")
    if wanted is not None and folder:  # reading a folder's pictures takes a while: index_video does it
        waiting = [i for i in pictured if not visual.ready(i.dir)]
        if sum(len(visual.keyframes(i.shots)) for i in waiting) > READ:
            unread = waiting
    seeds = _seeds(pictured, query, SEEDS * n, wanted, [i for i in pictured if i not in unread], notes, report, cancel)
    matched, stand_in = len(seeds), not seeds and not folder
    if stand_in:
        seeds = _strongest(pictured[0], SEEDS * n, report, cancel)
    measured = []
    brief = [s for s in seeds if s.shot["e"] - s.shot["s"] - 2 * EDGE < BRIEF]
    for group in ([s for s in seeds if s not in brief], brief):  # a shot under BRIEF only when no other gives a range
        if measured or not group:
            continue
        for k, seed in enumerate(group):
            check_cancel(cancel)
            report(k / len(group), f"measuring the candidates: {k + 1} of {len(group)}")
            try:
                measured += _measure(seed, hold, wanted, 1 if seed.stand_in else n, notes, cancel)
            except Skip as e:
                notes += [str(e)] if str(e) else []
            except RuntimeError as e:
                notes.append(f"{Path(seed.idx.source).name} {fmt(seed.shot['s'])}-{fmt(seed.shot['e'])} s: not measured "
                             f"({str(e)[:200]})")
    if seeds:
        report(1.0, "done")
    top = max((c.best for c in measured if c.best is not None), default=None)
    for c in measured:
        alone = not (c.seed.words or c.seed.labels or c.seed.stand_in)
        c.weak = alone and c.best is not None and (c.best < WEAK or c.best < top / 2)
    if folder:  # a weak match only when too few others are found
        measured.sort(key=lambda c: c.weak)
    chosen = _distinct(measured, n)
    if left:
        notes.append(left)
    sheet = None
    if chosen:
        cells = []
        for k, c in enumerate(chosen, 1):
            last = max(c.a, c.b - 1 / (c.seed.idx.meta.get("fps") or 30))  # the last picture that plays
            src = c.seed.idx.source
            cells += [(src, c.a, f"{k} open {fmt(c.a)}"), (src, c.d, f"{k} decisive {fmt(c.d)}"),
                      (src, last, f"{k} end {fmt(c.b)}")]
        try:
            sheet = grid(cells, 3, cancel)
        except RuntimeError as e:
            notes.append(f"the contact sheet could not be drawn ({str(e)[:200]})")
    return Found(query, hold, n, chosen, notes, sheet, wanted is not None, folder, matched,
                 any(i.meta.get("speech") is not False for i in pictured), stand_in,
                 [Path(i.source).name for i in unread])


def _seeds(indexes, query, limit, wanted, seen, notes, report, cancel) -> list[Seed]:
    """The matches, best first: each scores 1 / (K + rank) in each list that finds it (the sentences of each video,
    the shots whose labels match across the videos, the picture model's shots across the videos it has read). Every
    sentence is a seed of its own, in the shot where its words that matched start; a shot's labels add to its first
    sentence, and the picture model's keyframe to a seed of its shot within half of WINDOW."""
    q, phrase = set(edit.tokens(query)), edit.compact(query)
    seeds: list[Seed] = []

    def add(idx, shot, anchor, rank, **found):
        seed = None
        if "words" not in found:
            long = shot["e"] - shot["s"] > WINDOW
            seed = next((x for x in seeds if x.idx is idx and x.shot["i"] == shot["i"]
                         and ("labels" in found or not long or abs(x.anchor - anchor) < WINDOW / 2)), None)
        if seed is None:
            seed = Seed(idx, shot, anchor)
            seeds.append(seed)
        seed.score += 1 / (K + rank)
        for key, value in found.items():
            if getattr(seed, key) in (None, []) and value is not None:
                setattr(seed, key, value)

    for idx in indexes:
        for rank, s in enumerate(edit.rank(idx, query), 1):
            first, last = _focus(idx.words, s, q, phrase)
            said = idx.words[first]["s"]
            if shot := _shot_at(idx, said):
                add(idx, shot, said, rank, words=s, focus=(first, last), said=said)
    for rank, idx, shot, labels in _labelled(indexes, query, limit):
        add(idx, shot, (shot["s"] + shot["e"]) / 2, rank, labels=labels)
    if wanted is not None and seen:
        try:
            for rank, (score, idx, shot, t) in enumerate(visual.rank(seen, query, limit, report, cancel, wanted), 1):
                add(idx, shot, t, rank, picture=t, looks=score)
        except (OSError, RuntimeError, ValueError) as e:
            notes.append(f"the picture model is not available ({str(e)[:200]})")
    place = {id(i): k for k, i in enumerate(indexes)}

    def order(seed):  # among equal scores: the sentence with the exact phrase or more of the query's words
        said = seed.words["text"] if seed.words else ""
        return (-seed.score, -(bool(phrase) and phrase in edit.compact(said)), -len(q & set(edit.tokens(said))),
                place[id(seed.idx)], seed.anchor)
    return sorted(seeds, key=order)[:limit]


def _focus(words, s, q, phrase) -> tuple[int, int]:
    """The words of sentence s that matched, as indices into words: the query's phrase where the sentence says it,
    else its words that have one of the query's words, from the first to the last that ends within LONGEST - 2 PAD
    seconds of its start (the whole sentence when none has, as when the query has only short words)."""
    first, last = s["w0"], s["w1"]
    if phrase:
        for k0 in range(first, last + 1):
            for k1 in range(k0, last + 1):
                said = edit.compact(edit.join(w["w"] for w in words[k0:k1 + 1]))
                if said == phrase:
                    return k0, k1
                if not phrase.startswith(said):
                    break
    hits = [k for k in range(first, last + 1) if q & set(edit.tokens(words[k]["w"]))]
    if not hits:
        return first, last
    room = LONGEST - 2 * PAD
    return hits[0], max(k for k in hits if k == hits[0] or words[k]["e"] - words[hits[0]]["s"] <= room)


def _stem(word: str) -> str:
    """A word without a plural, -ing or -ed ending or a final e, so that "rafting", "rafts" and "raft" compare equal:
    a light stemmer for Vision's labels, which are English. Other words come back as they are."""
    w = word
    if len(w) > 3 and w.endswith("ies"):
        w = w[:-3] + "y"
    elif len(w) > 3 and w.endswith(("sses", "ches", "shes", "xes", "zes")):
        w = w[:-2]
    elif len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        w = w[:-1]
    for end in ("ing", "ed"):
        root = w[:-len(end)]
        if w.endswith(end) and len(root) >= 3 and any(v in root for v in "aeiouy") and not w.endswith("eed"):
            w = root[:-1] if root[-1] == root[-2] and root[-1] not in "aeioulsz" else root
            break
    return w[:-1] if len(w) > 3 and w.endswith("e") else w


def _labelled(indexes, query, top) -> list[tuple]:
    """The shots whose Vision labels or text on screen have the query's words, compared by their stems, across these
    videos: (rank, index, shot, the words that matched), best first. A word that fewer shots have weighs more, and the
    query's phrase in the text on screen most; shots that match as well share a rank."""
    q, phrase = {_stem(t) for t in edit.tokens(query)}, edit.compact(query)
    tagged = [(idx, sh, {_stem(t): t for t in edit.tokens(" ".join(sh["tags"]["labels"]) + " " + sh["tags"]["text"])})
              for idx in indexes for sh in idx.shots if sh.get("tags")]
    df = {t: sum(t in have for *_, have in tagged) for t in q}
    scored = []
    for idx, sh, have in tagged:
        hit = sum(math.log(1 + len(tagged) / (1 + df[t])) for t in q & have.keys())
        if phrase and phrase in edit.compact(sh["tags"]["text"]):
            hit += 5
        if hit:
            scored.append((hit, idx, sh, sorted({have[t] for t in q & have.keys()}) or [query]))
    scored.sort(key=lambda x: -x[0])
    out = []
    for k, (hit, idx, sh, words) in enumerate(scored[:top]):
        out.append((out[-1][0] if out and hit >= scored[k - 1][0] - 1e-9 else k + 1, idx, sh, words))
    return out


def _strongest(idx, limit, report=None, cancel=None) -> list[Seed]:
    """Stand-ins for one video that nothing matched: the strongest action peaks of its measurements (motion.json), at
    least LONGEST apart. Like shots, this waits for the measurement index_video leaves running, or makes it."""
    try:
        m = motion.of(idx, cancel, report)
    except RuntimeError:
        m = None
    seeds: list[Seed] = []
    for p in sorted(m["peaks"] if m else [], key=lambda p: -p["a"]):
        if all(abs(p["t"] - s.anchor) >= LONGEST for s in seeds) and (shot := _shot_at(idx, p["t"])):
            seeds.append(Seed(idx, shot, p["t"], 1 / (K + len(seeds) + 1), stand_in=True))
            if len(seeds) == limit:
                break
    return seeds


def _shot_at(idx, t) -> dict | None:
    return next((sh for sh in idx.shots if sh["s"] <= t < sh["e"]),
                idx.shots[-1] if idx.shots and t >= idx.shots[-1]["s"] else None)


def _window(seed: Seed, hold: bool) -> tuple[float, float]:
    """The part of a seed's shot measured, and the most a range can take: AROUND seconds on each side of its sentence,
    or for a hold or a seed without one the whole shot, but EDGE from its ends, at most WINDOW seconds around the
    match."""
    s, e = seed.shot["s"], seed.shot["e"]
    if e - s > 4 * EDGE:
        s, e = s + EDGE, e - EDGE
    if seed.words and not hold:
        s, e = max(s, seed.words["s"] - AROUND), min(e, seed.words["e"] + AROUND)
    if e - s <= WINDOW:
        return s, e
    lo = min(max(s, seed.anchor - WINDOW / 2), e - WINDOW)
    return lo, lo + WINDOW


def _measure(seed: Seed, hold: bool, wanted, n: int, notes: list, cancel) -> list[Candidate]:
    """A seed's range, and in a long shot up to n - 1 other moments of it: from the motion of its part of its shot
    and, with the picture model and no sentence, the pictures around the match."""
    idx, info = seed.idx, seed.idx.meta
    fps, name = info.get("fps") or 30, Path(idx.source).name
    lo, hi = _window(seed, hold)
    shot, cut = [seed.shot["s"], seed.shot["e"]], False
    short = hi - lo < 2 / float(motion.analysis_rate(fps, motion.RANGE_RATE))  # under two pictures to compare
    m = None if short else motion.range_motion(idx.source, info, lo, hi, cancel)
    if m:
        r = m["rate"]
        last = lo + (m["frames"] - 1) / r  # the last picture decoded
        if hi - last > 2.5 / r:  # the picture ends before the shot: keep a picture at the range's end
            hi = shot[1] = last - 1 / r + 1 / fps
        cuts = [c for c in m["cuts"] if lo < c < hi]
        if cuts:
            parts = list(zip([lo, *cuts], [c - 1 / r for c in cuts] + [hi]))
            part = _part(seed, parts, m, hold)
            cut = part != (parts[0][0], parts[-1][1])
            shot = [part[0] if part[0] > lo else shot[0], part[1] if part[1] < hi else shot[1]]
            lo, hi = part
    if seed.words and seed.said > hi + EDGE:
        raise Skip(f"{name}: the words that matched at {fmt(seed.said)} s are said after the picture ends at {fmt(hi)} s, "
                   "so no range")
    times, x, u = _curve(m, lo, hi) if m else (None, None, None)
    pics = None
    if wanted is not None and not seed.words and not hold:
        at = min(max(seed.picture if seed.picture is not None else seed.anchor, lo), hi)
        try:
            pt, vectors = visual.dense(idx.source, info, max(lo, at - SCORED), min(hi, at + SCORED), cancel)
            pics = (pt, vectors.astype(np.float32) @ wanted, vectors)
        except RuntimeError as e:
            notes.append(f"{name} {fmt(lo)}-{fmt(hi)} s: the picture model scored no picture ({str(e)[:200]})")
    if hold:
        a, b = _steadiest(x, u, lo, hi)
        picks = [((a + b) / 2, "the middle of the steadiest stretch", None, (a, b))]
    else:
        picks = [(d, why, action, _extent(seed, d, action, looks, lo, hi))
                 for d, why, action, looks in _decisive(seed, times, x, pics, lo, hi, n)]
        if seed.stand_in and not picks[0][2]:  # its index's peak was a cut: no action left to stand in
            raise Skip("")
    out = []
    for d, why, action, (a, b) in picks:
        keep = _keep(seed, d)
        a, b = max(round(a, 2), _up(lo)), min(round(b, 2), _down(hi))
        a, b = _clean(idx.words, a, b, lo, hi, keep)  # rounded first: rounding must not move an edge into a word
        d = min(max(round(d, 2), a), b)
        peak = None
        if times is not None:
            inside = (times >= a) & (times <= b)
            top = [(times[inside][int(p)], h) for p, h in motion.peaks(x[inside])]
            peak = max(top, key=lambda p: p[1])[0] if top else None
        camera = motion.range_camera(m, a, b) if m else {"pan": None, "shake": None, "moves": None, "zoom": None} \
            if short else None
        c = Candidate(seed, a, b, d, why, tuple(shot), cut, action, peak, camera,
                      edit.speech_in(idx, a, b) if info.get("speech") is not False else None)
        if pics:
            j = int(np.argmin(np.abs(pics[0] - d)))
            c.looks, c.best, c.dense = round(float(pics[1][j]), 3), round(float(pics[1].max()), 3), True
            c.vector = pics[2][j].astype(np.float32)
        elif seed.looks is not None:
            c.looks = c.best = round(seed.looks, 3)
        out.append(c)
    return out


def _up(t: float) -> float:
    return math.ceil(t * 100 - 1e-6) / 100


def _down(t: float) -> float:
    return math.floor(t * 100 + 1e-6) / 100


def _part(seed: Seed, parts: list, m: dict, hold: bool) -> tuple[float, float]:
    """The part of a measured stretch, between the cuts found in it, that a seed's range comes from: the one where its
    words or its keyframe are; otherwise the longest for a hold, else the one with the most action."""
    at = seed.said if seed.words else seed.picture
    if at is not None:
        return min(parts, key=lambda p: max(p[0] - at, at - p[1], 0.0))
    if hold:
        return max(parts, key=lambda p: p[1] - p[0])

    def action(p):
        k0, k1 = (round((t - m["start"]) * m["rate"]) for t in p)
        return float(np.sum(m["action"][k0:k1])), p[1] - p[0]
    return max(parts, key=action)


def _keep(seed: Seed, d: float) -> tuple[float, float]:
    """What a range must hold: the decisive time and, for a sentence, its words that matched."""
    if not seed.words:
        return d, d
    words = seed.idx.words
    return min(d, words[seed.focus[0]]["s"]), max(d, words[seed.focus[1]]["e"])


def _curve(m, lo, hi) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The middle times of HOP bins from lo to hi, and in each the action and the camera's speed (both in frame widths
    per second, a zoom counted by how fast the frame's edges move), averaged over the frame intervals whose middle
    falls in it."""
    r, n = m["rate"], max(1, math.ceil((hi - lo) / HOP - 1e-9))
    mids = m["start"] + (np.arange(len(m["action"])) + 0.5) / r
    slot = np.floor((mids - lo) / HOP + 1e-9).astype(int)
    keep = (slot >= 0) & (slot < n)
    count = np.bincount(slot[keep], minlength=n)
    times = lo + (np.arange(n) + 0.5) * HOP
    out = []
    for values in (np.array(m["action"]), (np.hypot(m["vx"], m["vy"]) + 0.5 * np.abs(m["zoom"])) * r):
        sums = np.bincount(slot[keep], values[keep], minlength=n)
        with np.errstate(invalid="ignore", divide="ignore"):
            v = sums / count
        ok = np.isfinite(v)
        out.append(np.interp(times, times[ok], v[ok]) if ok.any() else np.zeros(n))
    return times, out[0], out[1]


def _decisive(seed: Seed, times, x, pics, lo, hi, n) -> list[tuple]:
    """The decisive time, what chose it, where the action around it rises and settles (None without action) and the
    run of pictures around it that look like the query (None without the picture model). For a sentence: the centre
    of the action while it is said (the part of it NEAR seconds either side, at least BLIP long, near enough to its
    words that matched for one range to hold both), else where those words start. Otherwise the strongest action: of the peaks
    at least STRONG of the highest, the one whose stretch holds the most action above the calm, so that a long
    movement outweighs a flicker. With the picture model only action where the picture looks like the query counts,
    and the decisive time is the picture inside it that looks most like it; without such action, the closest picture.
    Else the middle. In a part of a shot longer than 2 LONGEST, up to n - 1 other strong moments follow, each at least
    LONGEST from the others."""
    tops = motion.peaks(x) if x is not None else []
    if seed.words:
        words = seed.idx.words
        room = LONGEST - 2 * PAD
        s = max(lo, seed.words["s"] - NEAR, words[seed.focus[1]]["e"] - room)
        e = min(hi, seed.words["e"] + NEAR, words[seed.focus[0]]["s"] + room)
        found = []
        for p, _ in tops:  # an action counts by its part inside [s, e]
            first, last, calm = _stretch(x, int(p))
            inside = np.flatnonzero((times[first:last + 1] >= s) & (times[first:last + 1] <= e)) + first
            if len(inside) * HOP >= BLIP:
                found.append((float(np.sum(np.maximum(0.0, x[inside] - calm))), float(x[int(p)]), inside, calm))
        found = [f for f in found if f[1] >= STRONG * max(f[1] for f in found)]
        if not found:
            return [(seed.said, "the words that matched", None, None)]
        _, _, inside, calm = max(found, key=lambda f: f[:2])
        w = np.maximum(0.0, x[inside] - calm)
        d = float(np.sum(times[inside] * w) / w.sum()) if w.sum() > 0 else float(times[inside].mean())
        return [(d, "the centre of the action during the words",
                 (max(lo, float(times[inside[0]]) - HOP / 2), min(hi, float(times[inside[-1]]) + HOP / 2)), None)]
    close = None
    if pics is not None:
        pt, ps, _ = pics
        close = ps >= ps.max() - CLOSE * (ps.max() - ps.min())
        tops = [p for p in tops if np.min(np.abs(pt[close] - times[int(p[0])])) <= 1 / visual.DENSE]
        if not tops:
            d = _closest(pt, ps)
            return [(d, "the picture closest to the query", None, _run(pt, close, d))]
        why = "the closest picture in the strongest action"
    elif seed.stand_in:
        why = "the centre of the strongest action nearby"
    else:
        why = "the centre of the strongest action"
    if not tops:
        return [((lo + hi) / 2, "the middle of the shot: no action to go by", None, None)]
    tops = [p for p in tops if p[1] >= STRONG * max(h for _, h in tops)]
    out = []
    for p in sorted((int(p) for p, _ in tops), key=lambda p: _strength(x, p), reverse=True):
        first, last, calm = _stretch(x, p)
        w = np.maximum(0.0, x[first:last + 1] - calm)
        d = float(np.sum(times[first:last + 1] * w) / w.sum()) if w.sum() > 0 else float(times[p])
        action, looks, chose = (max(lo, float(times[first]) - HOP / 2), min(hi, float(times[last]) + HOP / 2)), None, why
        if pics is not None:
            within = np.flatnonzero((pt >= action[0]) & (pt <= action[1]))
            j = int(within[np.argmax(ps[within])]) if len(within) else None
            if j is not None and close[j]:
                d = float(pt[j])
            elif out:
                continue
            else:
                d, chose, action = _closest(pt, ps), "the picture closest to the query", None
            looks = _run(pt, close, d)
        if not out:
            out.append((d, chose, action, looks))
        elif all(abs(d - o[0]) >= LONGEST for o in out):
            out.append((d, f"{chose.replace('the strongest', 'a strong')}, another moment of the same shot", action, looks))
        if len(out) >= n or hi - lo <= 2 * LONGEST:
            break
    return out


def _strength(x, p) -> tuple[float, float]:
    """How much action the stretch around peak bin p holds above the calm, and the peak's height."""
    first, last, calm = _stretch(x, p)
    return float(np.sum(np.maximum(0.0, x[first:last + 1] - calm))), float(x[p])


def _closest(times, scores) -> float:
    """The middle of the run of pictures around the best one that score as well as it, give or take TIE: the middle of
    a still shot rather than its first picture."""
    best = int(np.argmax(scores))
    near, first, last = scores >= scores[best] - TIE, best, best
    while first > 0 and near[first - 1]:
        first -= 1
    while last + 1 < len(scores) and near[last + 1]:
        last += 1
    return float(times[first] + times[last]) / 2


def _run(times, close, d) -> tuple[float, float] | None:
    """From the first to the end of the last of the pictures that look like the query, without a break, around the
    one nearest d; None when that one does not."""
    j = int(np.argmin(np.abs(times - d)))
    if not close[j]:
        return None
    first, last = j, j
    while first > 0 and close[first - 1]:
        first -= 1
    while last + 1 < len(close) and close[last + 1]:
        last += 1
    return float(times[first]), float(times[last]) + 1 / visual.DENSE


def _stretch(x, p) -> tuple[int, int, float]:
    """The bins around peak bin p where the action stays above the calm by RISE of the peak's height above it, through
    dips of up to GAP seconds: (first bin, last bin, calm)."""
    calm = float(np.percentile(x, CALM))
    level, room = calm + RISE * (x[p] - calm), round(GAP / HOP)
    ends = []
    for step in (-1, 1):
        k, end, dip = p, p, 0
        while 0 <= k + step < len(x):
            k += step
            if x[k] > level:
                end, dip = k, 0
            else:
                dip += 1
                if dip > room:
                    break
        ends.append(end)
    return ends[0], ends[1], calm


def _extent(seed: Seed, d, action, looks, lo, hi) -> tuple[float, float]:
    """The range around the decisive time, PAD seconds wider on each side than: for a sentence that matched, the
    sentence when it fits in LONGEST, else its words that matched, with the action when both fit; otherwise the action
    and the run of pictures that look like the query; else STILL seconds. At most LONGEST seconds, holding the
    decisive time and the words that matched, and at least SHORTEST, inside [lo, hi]: shorter only in a shorter part
    of a shot or, for a sentence, between the pauses around the words it holds, which it never passes."""
    keep = _keep(seed, d)
    if seed.words:
        words, w0, w1 = seed.idx.words, seed.words["w0"], seed.words["w1"]
        whole = lo <= seed.words["s"] and seed.words["e"] <= hi and seed.words["e"] - seed.words["s"] <= LONGEST - 2 * PAD
        k0, k1 = (w0, w1) if whole else seed.focus
        core = [max(lo, words[k0]["s"]), min(hi, words[k1]["e"])]
        if action and max(core[1], action[1]) - min(core[0], action[0]) <= LONGEST - 2 * PAD:
            core = [min(core[0], action[0]), max(core[1], action[1])]
        a, b = core[0] - PAD, core[1] + PAD
        k0 = next((k for k in range(w0, w1 + 1) if words[k]["off"] > core[0]), w0)  # the words it holds of the sentence
        k1 = next((k for k in range(w1, w0 - 1, -1) if words[k]["on"] < core[1]), w1)
        while k0 > w0 and min(b, _after(words, k1, hi)) - max(a, _before(words, k0, lo)) < SHORTEST \
                and words[k0 - 1]["s"] - PAD >= lo:  # too short: the words before them in the sentence, not after
            k0 -= 1
            a = min(a, words[k0]["s"] - PAD)
        lo, hi = _before(words, k0, lo), _after(words, k1, hi)  # never into the words before or after those
    else:
        core = None
        for span in (action, looks):
            if span:
                core = list(span) if core is None else [min(core[0], span[0]), max(core[1], span[1])]
        if core is None:
            core = [d - STILL / 2 + PAD, d + STILL / 2 - PAD]
        a, b = core[0] - PAD, core[1] + PAD
    if b - a > LONGEST:
        a = max(a, min(keep[0], b - LONGEST, d - LONGEST / 2))
        b = min(b, a + LONGEST)
    a, b = max(a, lo), min(b, hi)
    if b - a < SHORTEST:
        grow = (SHORTEST - (b - a)) / 2
        a, b = max(lo, a - grow), min(hi, b + grow)
        a, b = max(lo, min(a, b - SHORTEST)), min(hi, max(b, a + SHORTEST))
    return a, b


def _before(words, k, lo) -> float:
    """The earliest a range can open before word k without taking any of the word before it: 0.1 s after that word's
    sound, or the quiet point after it when the pause is shorter."""
    if not k:
        return lo
    prev, first = words[k - 1], words[k]
    return max(lo, prev["off"] + 0.1 if prev["off"] + 0.1 <= first["on"] else prev["cut_after"])


def _after(words, k, hi) -> float:
    """The latest a range can end after word k without taking any of the word after it."""
    if k + 1 >= len(words):
        return hi
    last, nxt = words[k], words[k + 1]
    return min(hi, nxt["on"] - 0.1 if nxt["on"] - 0.1 >= last["off"] else last["cut_after"])


def _steadiest(x, u, lo, hi) -> tuple[float, float]:
    """The steadiest stretch of [lo, hi]: the HOLD[0] seconds whose action plus camera motion is lowest on average,
    less any of its ends where the action rises above the calm by half of FLOOR, as when a subject leaves, grown to
    at most HOLD[1] seconds over the bins beside it that stay within half of FLOOR of that average and of the calm.
    All of [lo, hi] when it is shorter; its middle HOLD[0] seconds when its motion was not measured."""
    if hi - lo <= HOLD[0]:
        return lo, hi
    if x is None:
        mid = (lo + hi) / 2
        return mid - HOLD[0] / 2, mid + HOLD[0] / 2
    cost, size = x + u, min(len(x), round(HOLD[0] / HOP))
    means = np.convolve(cost, np.ones(size) / size, "valid")
    first = int(np.argmin(means))
    last, level = first + size - 1, means[first] + motion.FLOOR / 2
    quiet = x <= float(np.percentile(x, CALM)) + motion.FLOOR / 2
    shortest = round(HOLD[0] / 2 / HOP)
    while last - first + 1 > shortest and not quiet[first]:
        first += 1
    while last - first + 1 > shortest and not quiet[last]:
        last -= 1
    calm = (cost <= level) & quiet
    while last - first + 1 < round(HOLD[1] / HOP):
        left, right = first > 0 and calm[first - 1], last + 1 < len(cost) and calm[last + 1]
        if right and (not left or cost[last + 1] <= cost[first - 1]):
            last += 1
        elif left:
            first -= 1
        else:
            break
    return lo + first * HOP, min(hi, lo + (last + 1) * HOP)


def _clean(words, a, b, lo, hi, keep) -> tuple[float, float]:
    """The range with each edge that falls inside a word's sound moved into the pause beside it: outward, keeping the
    word whole, when the edge cuts off less than half of it and that stays inside [lo, hi] and LONGEST; otherwise
    inward, leaving the word out, as long as what the range must keep stays inside and the edges do not cross. An
    edge moved inward that leaves the range under SHORTEST goes outward instead where it can."""
    def at(t):
        return next((k for k, w in enumerate(words) if edit.clips(w, t)), None)
    outward = [None, None]  # where an edge moved inward would keep its word whole
    if (k := at(a)) is not None:
        w, whole, leave = words[k], edit.span(words, k, k)[0], words[k]["cut_after"]
        if a <= (w["on"] + w["off"]) / 2 and whole >= lo and b - whole <= LONGEST:
            a = whole
        elif leave <= keep[0] and leave < b:
            a, outward[0] = leave, whole if whole >= lo else None
        elif whole >= lo:
            a = whole
    if (k := at(b)) is not None:
        w, (leave, whole) = words[k], edit.span(words, k, k)
        if b >= (w["on"] + w["off"]) / 2 and whole <= hi and whole - a <= LONGEST:
            b = whole
        elif leave >= keep[1] and leave > a:
            b, outward[1] = leave, whole if whole <= hi else None
        elif whole <= hi:
            b = whole
    if b - a < SHORTEST and outward[0] is not None and b - outward[0] <= LONGEST:
        a = outward[0]
    if b - a < SHORTEST and outward[1] is not None and outward[1] - a <= LONGEST:
        b = outward[1]
    return a, b


def _distinct(measured: list, n: int) -> list:
    """Up to n candidates in seed order that neither overlap one chosen before in the same file nor are another take
    of one (those become its similar takes, two at most)."""
    chosen = []
    for c in measured:
        taken = [x for y in chosen for x in (y, *(s for s, _ in y.similar))]
        if any(x.seed.idx.source == c.seed.idx.source and c.a < x.b and x.a < c.b for x in taken):
            continue
        twin = next(((x, why) for x in chosen if (why := _similar(c, x))), None)
        if twin:
            if len(twin[0].similar) < 2:
                twin[0].similar.append((c, twin[1]))
        elif len(chosen) < n:
            chosen.append(c)
    return chosen


def _similar(c: Candidate, x: Candidate) -> str | None:
    """Why c is another take of x: the same line said again, the same moment of one shot (decisive times under
    LONGEST apart), or the same kind of shot by the picture model's vectors of their decisive pictures. Two different
    lines are different candidates, however alike their pictures, and so are two moments of one long shot."""
    if c.seed.words and x.seed.words:
        p, q = set(edit.tokens(c.seed.words["text"])), set(edit.tokens(x.seed.words["text"]))
        return "the same words" if len(p | q) >= 3 and len(p & q) >= SAME_WORDS * len(p | q) else None
    if c.seed.idx.source == x.seed.idx.source and c.shot[0] < x.shot[1] and x.shot[0] < c.shot[1]:
        return "the same shot" if abs(c.d - x.d) < LONGEST else None
    if c.vector is not None and x.vector is not None and float(c.vector @ x.vector) >= SAME_PICTURE:
        return "same kind of shot"
    return None


# What an agent reads.

def describe(found: Found) -> str:
    q, unread = found.query, _unread(found)
    if not found.candidates:
        if found.matched:
            head = (f'No candidates for "{q}": {found.matched} match{"es" * (found.matched > 1)} found, but none could be '
                    "measured.")
        else:
            head = (f'No candidates for "{q}": {"nothing said, no" if found.spoken else "no"} Vision label and no text on '
                    f"screen matches it{_hint(found)}. Try other words, or look over the shots with shots.")
        return "\n".join([head + (f" {unread}" if unread else "")] + found.notes)

    def at(c):  # where a range is: its file's name in a folder
        return f"{Path(c.seed.idx.source).name} " * found.named + f"{fmt(c.a)}-{fmt(c.b)} s"
    if found.stand_in:
        head = (f'Nothing said, no Vision label and no text on screen matches "{q}"{_hint(found)}: the strongest action '
                "in the video instead (best first; times in source seconds):")
    elif found.hold:
        head = (f'Holds for "{q}" (the steadiest stretch of each shot that matches, best match first; times in source '
                "seconds):")
    else:
        head = f'Candidates for "{q}" (best first; times in source seconds):'
    lines = [f"{unread} {head}" if unread else head]
    for k, c in enumerate(found.candidates, 1):
        s, e = c.shot
        before, after = max(0.0, c.a - s), max(0.0, e - c.b)
        whole = before <= EDGE + 0.005 and after <= EDGE + 0.005
        lines.append(f"{k}. {at(c)}, {c.b - c.a:.1f} s{', all of its shot' if whole else ''}. Found by {_found_by(c)}.")
        if not whole:
            lines.append(f"   Inside the shot {fmt(s)}-{fmt(e)} s{' (a cut the index missed)' if c.cut else ''}: "
                         f"{before:.2f} s more before, {after:.2f} s after.")
        lines += [f"   Decisive {fmt(c.d)} s ({c.why}).", f"   Camera: {_camera(c.camera)}.{_action(c)}",
                  f"   Speech: {_speech(c)}"]
        lines += [f"   Similar: {at(t)}, decisive {fmt(t.d)} s ({why})." for t, why in c.similar]
        lines.append(f"   Clip: {json.dumps(_clip(c), ensure_ascii=False)}")
    if len(found.candidates) < found.asked:
        lines.append(f"Only {len(found.candidates)} distinct candidate{'s' * (len(found.candidates) > 1)} found.")
    if found.sheet:
        lines.append("Pictures: a row per candidate (opening, decisive, ending). The decisive time is a clue: check it.")
    return "\n".join(lines + found.notes)


def _hint(found: Found) -> str:
    return "" if found.pictures else " (finding shots by what they look like needs the optional extra visual)"


def _stand_in(found: Found) -> str:
    return "nothing matched by words or labels: these are the strongest action in the video" if found.stand_in else ""


def _unread(found: Found) -> str:
    if not found.unread:
        return ""
    names = ", ".join(found.unread[:5]) + (f" and {len(found.unread) - 5} more" if len(found.unread) > 5 else "")
    return (f"The picture model has not read {names} yet, so it left them out (index_video reads them; their words and "
            "labels were searched).")


def _clip(c: Candidate) -> dict:
    return {"source": c.seed.idx.source, "in": c.a, "out": c.b}


def _found_by(c: Candidate) -> str:
    seed, bits = c.seed, []
    if seed.stand_in:
        return "its action alone"
    if seed.words:
        bits.append(f'the words "{_quote(seed)}" {fmt(seed.words["s"])}-{fmt(seed.words["e"])} s')
    if seed.labels:
        bits.append(f"Vision labels or text on screen ({', '.join(seed.labels)})")
    if c.looks is not None:
        score = f"{c.looks:.3f} at the decisive picture" if c.dense else f"{c.looks:.3f} at its keyframe"
        if c.dense and seed.looks is not None:
            score += f", {seed.looks:.3f} at its keyframe"
        bits.append(f"the picture model ({score}{', a weak match' if c.weak else ''})")
    return " and ".join(bits)


def _quote(seed: Seed, room=48) -> str:
    """The sentence that matched, or as much of it around its words that matched as fits in about room characters."""
    words, (k0, k1), w0, w1 = seed.idx.words, seed.focus, seed.words["w0"], seed.words["w1"]

    def text(i, j):
        return edit.join(w["w"] for w in words[i:j + 1])
    if len(seed.words["text"]) <= room:
        return seed.words["text"]
    grown = True
    while grown:
        grown = False
        if k1 < w1 and len(text(k0, k1 + 1)) <= room:
            k1, grown = k1 + 1, True
        if k0 > w0 and len(text(k0 - 1, k1)) <= room:
            k0, grown = k0 - 1, True
    said = text(k0, k1)
    return ("..." if k0 > w0 else "") + (said if len(said) <= room else said[:room].rstrip()) + (
        "..." if k1 < w1 or len(said) > room else "")


def _short(text: str, room=24) -> str:
    return text if len(text) <= room else text[:room].rstrip() + "..."


def _camera(cam: dict | None) -> str:
    if cam is None:
        return "not measured (the picture is too small)"
    if cam["shake"] is None:
        return "too short to measure"
    shaky, moves = cam["shake"] >= motion.SHAKY, []
    if cam["moves"] is None:
        moves.append("moves without a steady direction")
    for direction, speed in cam["moves"] or []:
        across = direction in ("left", "right")
        pace = " slowly" if speed < 0.15 else " fast" if speed >= 0.5 else ""
        moves.append(f"{'pans' if across else 'tilts'} {direction}{pace} ({speed:.0%} of the "
                     f"{'width' if across else 'height'} per second)")
    if cam.get("zoom"):
        moves.append(f"zooms {'in' if cam['zoom'] > 1 else 'out'} to {cam['zoom']:.2f}x")
    if not moves:
        return "shaky, no pan" if shaky else "still"
    return f"{'shaky' if shaky else 'steady'}, " + " and ".join(moves)


def _action(c: Candidate) -> str:
    if c.action:
        return f" Action {fmt(c.action[0])}-{fmt(c.action[1])} s."
    if c.peak is not None:
        return f" Action peaks at {fmt(c.peak)} s."
    return " No action." if c.camera and c.camera["shake"] is not None else ""


def _speech(c: Candidate) -> str:
    sp = c.speech
    if sp is None:
        return "not transcribed (indexed with speech off)."
    said = sp["sentences"]
    if not said:
        return "none."
    words = c.seed.idx.words

    def one(x):  # the sentence that found the range is quoted above
        found = c.seed.words and x["i"] == c.seed.words["i"]
        text = "the one found" if found else f'"{_short(x["text"])}" {fmt(x["s"])}-{fmt(x["e"])} s'
        if not x["partial"]:
            return text
        s = c.seed.idx.sentences[x["i"]]
        held = [w["w"] for w in words[s["w0"]:s["w1"] + 1] if w["w"] and c.a <= w["on"] + 0.02 and w["off"] - 0.02 <= c.b]
        return text + (f", partial: from {held[0]!r} to {held[-1]!r}" if len(held) > 1 else
                       f", partial: only {held[0]!r}" if held else ", partial")
    out = f"{sp['seconds']:.1f} s in {len(said)} sentence{'s' * (len(said) > 1)}: "
    out += one(said[0]) if len(said) == 1 else f"first {one(said[0])}; last {one(said[-1])}"
    for x in sp["cut"]:
        k = next(k for k, w in enumerate(words) if w["on"] == x["on"] and w["off"] == x["off"])
        before, after = edit.span(words, k, k)
        opening = x["t"] == c.a
        out += (f"; the {'opening' if opening else 'ending'} at {fmt(x['t'])} s cuts into {x['w']!r} "
                f"({fmt(x['on'])}-{fmt(x['off'])} s): {'open' if opening else 'end'} at "
                f"{fmt(before if opening else after)} s to keep it, "
                f"{fmt(words[k]['cut_after'] if opening else before)} s to drop it")
    return out + "."


def _data(c: Candidate) -> dict:
    s, e = c.shot
    cam = c.camera
    return {"source": c.seed.idx.source, "in": c.a, "out": c.b, "length": round(c.b - c.a, 2),
            "shot": [round(s, 3), round(e, 3)], "before": round(max(0.0, c.a - s), 2), "after": round(max(0.0, e - c.b), 2),
            "opening": c.a, "decisive": c.d, "decisive_by": c.why, "ending": c.b,
            "action": [round(v, 2) for v in c.action] if c.action else None,
            "action_peak": None if c.peak is None else round(float(c.peak), 2),
            "camera": None if cam is None else {
                "steady": None if cam["shake"] is None else cam["shake"] < motion.SHAKY, "pan": cam["pan"],
                "shake": cam["shake"], "moves": None if cam["moves"] is None else [
                    {"direction": d, "speed": v} for d, v in cam["moves"]], "zoom": cam.get("zoom")},
            "speech": c.speech,
            "found_by": {"words": [c.seed.words["s"], c.seed.words["e"], c.seed.words["text"]] if c.seed.words else None,
                         "labels": c.seed.labels or None,
                         "picture": None if c.looks is None else {
                             "score": c.looks, "at": "decisive" if c.dense else "keyframe", "weak": c.weak},
                         "action": c.seed.stand_in or None},
            "similar": [{**_clip(t), "decisive": t.d, "why": why} for t, why in c.similar], "clip": _clip(c)}
