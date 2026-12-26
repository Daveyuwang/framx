"""Read a video's index and plan cuts on it. Standard library only.

Times are seconds in the source video. A cut list is a list of [start, end] pairs in output order;
the rendered video plays them back to back.
"""
import fcntl
import functools
import hashlib
import json
import math
import re
import subprocess
import unicodedata
from itertools import pairwise
from pathlib import Path

from .storage import cache_dir, write_json

VERSION = 3  # of the index format; an index made by another version is built again
STOP =set("a an and are as at be but by for from has have i if in is it its of on or so that the this to was we "
           "were what when with you your".split())


HAN = "\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"  # Chinese characters and Japanese kana
TIGHT = re.compile(f"[{HAN}\u3000-\u303f\uff00-\uffef]")  # written without spaces, with full-width punctuation
# Emoji have pictures but no outlines, which is what titles and captions are drawn from. A heart or a sun has both.
EMOJI = re.compile("(?:[\u231a\u231b\u23e9-\u23ec\u23f0\u23f3\u25fd\u25fe\u2614\u2615\u2648-\u2653\u267f\u2693\u26a1\u26aa\u26ab\u26bd\u26be\u26c4"
                   "\u26c5\u26ce\u26d4\u26ea\u26f2\u26f3\u26f5\u26fa\u26fd\u2705\u270a\u270b\u2728\u274c\u274e\u2753-\u2755\u2757\u2795-\u2797"
                   "\u27b0\u27bf\u2b1b\u2b1c\u2b50\u2b55\U0001f000-\U0001faff][\ufe0f\u200d\U000e0020-\U000e007f]*)+ ?")
UNSPACED = re.compile("[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff]")  # Thai, Lao, Burmese and Khmer: a space parts phrases there


def join(parts) -> str:
    """Words as text: spaced, except next to Chinese or Japanese characters, which are written without spaces."""
    out = ""
    for p in parts:
        if p:
            out += ("" if not out or TIGHT.match(p[0]) or TIGHT.match(out[-1]) else " ") + p
    return out


HANGUL = re.compile("[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]")  # Korean: spaced like English, wide like Chinese


def width(text: str) -> int:
    """Width on screen in Latin characters: a Chinese, Japanese or Korean character is about two wide."""
    return len(text) + len(TIGHT.findall(text)) + len(HANGUL.findall(text))


def index_dir(video) -> Path:
    """Where the index of a file lives, keyed by its path, size and modification time."""
    p = Path(video).expanduser().resolve()
    st = p.stat()
    return index_at(p, st.st_size, st.st_mtime_ns)


def index_at(p: Path, size: int, mtime: int) -> Path:
    """Find the index even after the recording has moved, using its saved identity."""
    key = hashlib.sha1(f"{p}|{size}|{mtime}".encode()).hexdigest()[:10]
    return cache_dir() / "index" / f"{re.sub(r'[^A-Za-z0-9._-]+', '-', p.stem)[:40]}-{key}"


def current(meta: dict | None, video) -> bool:
    """Whether an index can be used as it is. framx 0.9.3 and earlier, which wrote no "starts", took sound that starts after the
    picture as starting with it. Whether a file has such sound is looked up once."""
    if not meta or meta.get("version") != VERSION:
        return False
    known = index_dir(video) / "on_time"
    if "starts" not in meta and not known.exists():
        from .media import probe
        if probe(video)["starts"]["a"] >= .04:
            return False
        known.touch()
    return True


def _word_keys(words: list[dict]) -> list[str]:
    """Stable key per word: start time to 0.01 s, with #n suffix only when two words share that timestamp."""
    seen, keys = {}, []
    for w in words:
        base = f"{w['s']:.2f}"
        n = seen.get(base, 0)
        seen[base] = n + 1
        keys.append(base if n == 0 else f"{base}#{n}")
    return keys


class Index:
    """The built index of one video: meta, words, sentences and shots."""

    def __init__(self, video):
        p = Path(video).expanduser()
        if not p.is_file():
            raise FileNotFoundError(f"{video}: no such file")
        self.dir = index_dir(p)
        if not (self.dir / "meta.json").exists():
            raise LookupError(f"{video} is not indexed yet: index it first (index_video, or framx index)")
        load = lambda name: json.loads((self.dir / f"{name}.json").read_text())
        self.meta = load("meta")
        if not current(self.meta, p):
            raise LookupError(f"{video} was indexed by another version of framx: index it again (index_video, or framx index)")
        if self.meta.get("speech", True) and "sounds" not in self.meta:
            from . import index
            index.restore_words(p)
            self.meta = load("meta")
        self.words, self.sentences, self.shots = load("words"), load("sentences"), load("shots")
        # Older indexes can put the last frame beyond the file on a variable-rate recording.
        if self.shots and (duration := self.meta.get("duration")) and self.shots[-1]["e"] > duration:
            self.shots = [dict(sh, e=min(sh["e"], duration)) for sh in self.shots if sh["s"] < duration]
        self.source = self.meta["source"]
        self._keys = _word_keys(self.words)
        if (self.dir / "fillers.json").exists():
            from . import fillers
            fillers.tighten(self.words, fillers.kept(self.dir) or [])
        fixes = self.fixes()
        if fixes:
            at = {key: k for k, key in enumerate(self._keys)}
            for t, fix in fixes.items():
                if t in at:
                    self.words[at[t]] = dict(self.words[at[t]], w=fix["w"], src="user")
            for s in self.sentences:
                s["text"] = join(w["w"] for w in self.words[s["w0"]:s["w1"] + 1] if w["w"])

    def fixes(self) -> dict:
        """Caption words the user corrected in review, keyed by the word's start time; they apply on top of
        every rebuild of this index."""
        path = self.dir / "fixes.json"
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def fix(self, k: int, text: str) -> dict:
        w = self.words[k]
        key = self._keys[k]
        prev = w["w"]
        path = self.dir / "fixes.json"
        lock_path = self.dir / ".fixes.lock"
        with open(lock_path, "a") as lf:
            fcntl.flock(lf, fcntl.LOCK_EX)
            fixes = self.fixes()
            was = fixes.get(key, {}).get("was", prev)
            fixes[key] = {"w": text, "was": was}
            write_json(path, fixes)
        self.words[k] = dict(w, w=text, src="user")
        for s in self.sentences:
            if s["w0"] <= k <= s["w1"]:
                s["text"] = join(x["w"] for x in self.words[s["w0"]:s["w1"] + 1] if x["w"])
                break
        return {"k": k, "t": w["s"], "was": prev, "w": text}


def index_of(path: str):
    """The index of a source, or None when it has none: captions and word checks then skip it."""
    try:
        return Index(path)
    except (OSError, LookupError):
        return None


def secs(t) -> float:
    """Seconds from 83.2, '83.2', '1:23.2' or '0:01:23.2'."""
    return sum(float(p) * 60 ** i for i, p in enumerate(reversed(str(t).split(":"))))


def fmt(t: float) -> str:
    return f"{t:.2f}"


def unsure(w: dict) -> bool:
    """A word Whisper was unsure of that no cloud check or name fix settled. On two TED talks, words
    below p 0.5 were still right about 80% of the time, so only p < 0.3 is flagged."""
    return w.get("p", 1.0) < 0.3 and not w.get("src")


def shown(w: dict) -> str:
    return w["w"] + ("(?)" if unsure(w) else "")


def seen(shot: dict, room: int = 120) -> str:
    """What Vision saw in a shot, in a line: its scene labels, people, and the text on screen."""
    t = shot.get("tags")
    if not t:
        return ""
    bits = [", ".join(t["labels"][:4])] if t["labels"] else []
    if t["people"]:
        bits.append(f"{t['people']} {'person' if t['people'] == 1 else 'people'}")
    if t["text"]:
        bits.append(f'text "{t["text"][:room]}"')
    return "; ".join(bits)


def word_line(w: dict) -> str:
    """A word with Whisper's times, and its sound's own span where that runs 0.1 s or more past them."""
    line = f"{fmt(w['s'])}-{fmt(w['e'])} {shown(w)}"
    if w["s"] - w["on"] >= 0.1 or w["off"] - w["e"] >= 0.1:
        line += f"  (sound {fmt(w['on'])}-{fmt(w['off'])})"
    return line


def transcript(idx: Index, start=None, end=None, words=False, limit=24000) -> str:
    """Sentences with their times, shot changes and long pauses (or one word per line) from start to
    end, up to about `limit` characters; the last line then says where to continue."""
    lo, hi = secs(start) if start is not None else 0.0, secs(end) if end is not None else math.inf
    if words:
        items = [(w["s"], word_line(w)) for w in idx.words if w["e"] >= lo and w["s"] <= hi]
    else:
        items, shots = [], [sh for sh in idx.shots if sh["i"] > 0 and lo <= sh["s"] <= hi]
        k = 0
        for s in idx.sentences:
            if s["e"] < lo or s["s"] > hi:
                continue
            while k < len(shots) and shots[k]["s"] <= s["s"]:
                tags = seen(shots[k], 60)
                items.append((shots[k]["s"], f"  -- shot {shots[k]['i']} starts at {fmt(shots[k]['s'])}"
                               + (f": {tags}" if tags else "") + " --"))
                k += 1
            text = join(shown(w) for w in idx.words[s["w0"]:s["w1"] + 1] if w["w"])
            lang = f"({language(s['lang'])}) " if s.get("lang") else ""
            items.append((s["s"], f"[{fmt(s['s'])}-{fmt(s['e'])}] {lang}{text}"))
            if s["gap_after"] >= 1.5:
                items.append((s["e"], f"  (pause {s['gap_after']:.1f} s)"))
    lines, size = [], 0
    for t, line in items:
        if size + len(line) > limit:
            lines.append(f"... more: call again with start={t:.2f}")
            break
        lines.append(line)
        size += len(line) + 1
    return "\n".join(lines) or "no speech in this range"


def language(code: str) -> str:
    from mlx_whisper.tokenizer import LANGUAGES
    return LANGUAGES.get(code, code).title()


def tokens(text: str) -> list[str]:
    """Search terms: words, and pairs of characters in Chinese or Japanese, which have no spaces to split on."""
    runs = re.findall(f"[{HAN}]+", text)
    return ([t for t in re.findall(r"[a-z0-9']+", text.lower()) if t not in STOP]
            + [r[i:i + 2] for r in runs for i in range(max(1, len(r) - 1))])


def compact(text: str) -> str:
    return " ".join(re.findall(f"[a-z0-9']+|[{HAN}]+", text.lower()))


def rank(idx: Index, query: str, top=8) -> list[dict]:
    """Sentences ranked by the query's keywords (rarer words weigh more); an exact phrase ranks first."""
    sents = idx.sentences
    docs = [set(tokens(s["text"])) for s in sents]
    q = set(tokens(query))
    df = {t: sum(t in d for d in docs) for t in q}
    phrase = compact(query)
    scored = []
    for s, d in zip(sents, docs):
        score = sum(math.log(1 + len(docs) / (1 + df[t])) for t in q if t in d)
        if phrase and phrase in compact(s["text"]):
            score += 10
        if score > 0:
            scored.append((score, s))
    return [s for _, s in sorted(scored, key=lambda x: -x[0])[:top]]


def rank_shots(idx: Index, query: str, top=5) -> list[dict]:
    """Shots whose Vision tags or on-screen text match the query's keywords."""
    q = set(tokens(query))
    tagged = [(sh, set(tokens(" ".join(sh["tags"]["labels"]) + " " + sh["tags"]["text"]))) for sh in idx.shots if sh.get("tags")]
    df = {t: sum(t in have for _, have in tagged) for t in q}
    scored = []
    for sh, have in tagged:  # a rare label or word weighs more than one every shot has, such as "people"
        hit = sum(math.log(1 + len(tagged) / (1 + df[t])) for t in q & have)
        if compact(query) and compact(query) in compact(sh["tags"]["text"]):
            hit += 5
        if hit:
            scored.append((hit, sh))
    return [sh for _, sh in sorted(scored, key=lambda x: (-x[0], x[1]["s"]))[:top]]


def matches(idx: Index, query: str, top=8, context=0) -> list[str]:
    """The sentences that match the query's keywords, and the shots whose Vision tags or on-screen text do."""
    sents, out = idx.sentences, []
    for s in rank(idx, query, top):
        out.append(f"[{fmt(s['s'])}-{fmt(s['e'])}] {s['text']}")
        for j in range(1, context + 1):
            if s["i"] + j < len(sents):
                c = sents[s["i"] + j]
                out.append(f"    +{j} [{fmt(c['s'])}-{fmt(c['e'])}] {c['text']}")
    shots = rank_shots(idx, query)
    if shots:
        out += ([""] if out else []) + ["shots whose picture matches (Vision's tags and text on screen):"]
        out += [f"shot {sh['i']} [{fmt(sh['s'])}-{fmt(sh['e'])}]: {seen(sh)}" for sh in shots]
    return out


def looks(idxs: list[Index], query: str, top: int, named: bool, report, cancel) -> list[str]:
    """With the optional extra visual, the shots whose picture looks like the query, each at its closest frame."""
    from . import visual  # numpy and MLX, loaded only here
    if not visual.available():
        return []
    try:
        found = visual.rank(idxs, query, top, report, cancel)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as e:
        return [f"shots that look like the query: not available ({str(e)[:200]})"]
    if not found:
        return []
    return ["shots that look like the query (an image-text model, best first):"] + [
        f"{Path(i.source).name + ' ' if named else ''}shot {sh['i']} [{fmt(sh['s'])}-{fmt(sh['e'])}], "
        f"closest frame at {fmt(t)} (score {score:.3f})" for score, i, sh, t in found]


def indexed(folder) -> list[Index]:
    """The indexed files of a folder (not of its subfolders), by name."""
    out = []
    for f in sorted(Path(folder).expanduser().iterdir()):
        if f.is_file() and not f.name.startswith("."):
            try:
                out.append(Index(f))
            except LookupError:
                pass
    if not out:
        raise LookupError(f"{folder}: nothing in it is indexed yet: index its videos first (index_video, or framx index)")
    return out


def search(idx: Index | list[Index], query: str, top=8, context=0, report=lambda frac, msg: None, cancel=None) -> str:
    """The `top` sentences that match the query's keywords, each with `context` sentences after it; the shots whose
    Vision tags or on-screen text match them; and, with the optional extra visual, the `top` shots whose picture
    looks like the query. For the videos of a folder (a list of indexes), the first two parts come per video and
    the last ranks the shots of all of them in one list. Its scores only order the shots."""
    named, out = isinstance(idx, list), []
    for one in idx if named else [idx]:
        if part := matches(one, query, top, context):
            out += ([""] if out else []) + ([f"{Path(one.source).name}:"] if named else []) + part
    if part := looks(idx if named else [idx], query, top, named, report, cancel):
        out += ([""] if out else []) + part
    return "\n".join(out) or "no matching sentence or shot"


def snap(idx: Index, start: float, end: float, sentences=True) -> dict | None:
    """Move a cut's edges into the pauses around its words: 0.15 s outside the words' sound, never past the
    quiet point between two words. With `sentences`, widen it to whole sentences first. None when the cut
    holds no words."""
    words, sents = idx.words, idx.sentences
    first = next((k for k, w in enumerate(words) if w["e"] > start), None)
    if first is None:
        return None
    w = words[first]
    if w["s"] < start and start > (w["s"] + w["e"]) / 2:
        first += 1
    last = max((k for k, w in enumerate(words) if w["s"] < end), default=None)
    if last is None:
        return None
    w = words[last]
    if w["e"] > end and end < (w["s"] + w["e"]) / 2:
        last -= 1
    if first >= len(words) or last < first:
        return None
    if sentences:
        first = next(s["w0"] for s in sents if s["w0"] <= first <= s["w1"])
        last = next(s["w1"] for s in sents if s["w0"] <= last <= s["w1"])
    s, e = span(words, first, last)
    return {"s": s, "e": e}


def span(words: list[dict], first: int, last: int, air: float = 0.15) -> list[float]:
    """The cut that plays words first to last: `air` seconds outside their sound, never past the quiet
    point between two words."""
    before = words[first].get("clear_from", words[first - 1]["cut_after"] if first > 0 else 0.0)  # an um is over by then
    after = words[last].get("clear_to", words[last]["cut_after"])
    return [round(max(before, words[first]["on"] - air), 2), round(min(after, words[last]["off"] + air), 2)]


def validate_ranges(ranges: list, duration: float):
    if not isinstance(ranges, list) or not ranges:
        raise ValueError("Choose a range to keep.")
    for i, span in enumerate(ranges, 1):
        if (not isinstance(span, list) or len(span) != 2
                or not all(type(t) in (int, float) and math.isfinite(t) for t in span)
                or not 0 <= span[0] < span[1] <= duration or span[1] - span[0] < 0.02):
            raise ValueError(f"Range {i} needs at least 0.02 seconds within the video. "
                             f"Use a start and end between 0 and {duration:g} seconds.")


def union(ranges, gap=0.0):
    """These [start, end] pairs in order, joined where they overlap or lie no more than `gap` apart."""
    spans = []
    for start, end in sorted(ranges):
        if spans and start <= spans[-1][1] + gap:
            spans[-1][1] = max(spans[-1][1], end)
        else:
            spans.append([start, end])
    return spans


def without_ranges(removed, duration):
    """Union overlapping source intervals and retain their complement, in source order."""
    validate_ranges(removed, duration)
    spans = union(removed)
    cuts = []
    first = 0
    for start, end in spans:
        if first < start:
            cuts.append([first, start])
        first = end
    if first < duration:
        cuts.append([first, duration])
    if not cuts:
        raise ValueError("Removing those ranges leaves no video.")
    if any(b - a < .02 for a, b in cuts):
        raise ValueError("Removal leaves less than 0.02 seconds in one piece. Adjust or join the ranges.")
    return cuts, spans


def edges(words: list[dict], s: float, e: float) -> tuple[int, int] | None:
    """Indices of the first and last word inside a cut, by word midpoint (Whisper's word edges are
    only good to about 0.1 s), or None."""
    inside = [k for k, w in enumerate(words) if s <= (w["s"] + w["e"]) / 2 <= e]
    return (inside[0], inside[-1]) if inside else None


def fit(idx: Index, cuts: list, target: float) -> list:
    """Move cut edges inside the pauses around them so the cuts add up to `target` seconds, as far as
    the pauses allow. Edges stay clear of the words' sound, which often runs 0.1 to 0.3 s past
    Whisper's word end."""
    words = idx.words
    delta = target - sum(e - s for s, e in cuts)
    room = []  # how far each edge may move: ((start toward longer, toward shorter), (end ...))
    for i, (s, e) in enumerate(cuts):
        if e <= s:
            room.append(((0.0, 0.0), (0.0, 0.0)))
            continue
        k = edges(words, s, e)
        if not k:
            room.append(((0.0, 0.0), (0.0, 0.0)))
            continue
        f, l = k
        # Two cuts that meet in one pause share it: each edge grows at most to the middle.
        before = max((e2 for j, (_, e2) in enumerate(cuts) if j != i and e2 <= s), default=-math.inf)
        after = min((s2 for j, (s2, _) in enumerate(cuts) if j != i and s2 >= e), default=math.inf)
        lo_s = max(words[f - 1]["off"] + 0.05 if f > 0 else 0.0, s - 1.0, (before + s) / 2)
        hi_s = words[f]["on"] - 0.03
        lo_e = words[l]["off"] + 0.03
        end_limit = words[l + 1]["on"] - 0.05 if l + 1 < len(words) else idx.meta.get("duration", e + 1.0)
        hi_e = min(end_limit, e + 1.0, (e + after) / 2)
        room.append(((max(0.0, s - lo_s), max(0.0, hi_s - s)), (max(0.0, hi_e - e), max(0.0, e - lo_e))))
    side = 0 if delta > 0 else 1
    capacity = sum(r[0][side] + r[1][side] for r in room)
    use = min(1.0, abs(delta) / capacity) if capacity else 0.0
    sign = 1 if delta > 0 else -1
    return [[round(s - sign * use * r[0][side], 3), round(e + sign * use * r[1][side], 3)] for (s, e), r in zip(cuts, room)]


def clips(w: dict, t: float) -> bool:
    """Whether an edge at t falls inside the word's sound, and so clips it."""
    return w["on"] + 0.02 < t < w["off"] - 0.02


def clipped_edges(idx: Index, s: float, e: float) -> list[tuple[float, dict, str]]:
    """The edges of one cut that fall inside a word's sound by its estimated times, which would clip the word."""
    if e <= s:
        return []
    k = edges(idx.words, s, e)
    near = idx.words[max(0, k[0] - 2):k[1] + 3] if k else [w for w in idx.words if w["on"] < e and w["off"] > s]
    out = []
    for t in (s, e):
        w = next((w for w in near if clips(w, t)), None)
        if w:
            detail = (f"the edge at {fmt(t)} cuts into {w['w']!r} by the estimated word times "
                      f"({fmt(w['on'])} to {fmt(w['off'])}). Listen to the join before moving it.")
            out.append((t, w, detail))
    return out


def cuts_into(idx: Index, s: float, e: float) -> list[str]:
    return [detail for _, _, detail in clipped_edges(idx, s, e)]


def clipped(idx: Index, cuts: list) -> list[str]:
    return [f"cut {n}: {m}" for n, (s, e) in enumerate(cuts, 1) for m in cuts_into(idx, s, e)]


def speech_in(idx: Index, s: float, e: float) -> dict:
    """The speech inside [s, e] of a source: the seconds its words sound there, the sentences whose sound it holds
    (partial where some of it is outside), and the edges that cut into a word's sound, each with the word and where
    it sounds."""
    seconds = sum(max(0.0, min(e, w["off"]) - max(s, w["on"])) for w in idx.words if w["w"])
    sound = [(x, idx.words[x["w0"]]["on"], idx.words[x["w1"]]["off"]) for x in idx.sentences]
    touched = [{"i": x["i"], "s": x["s"], "e": x["e"], "text": x["text"], "partial": on < s or off > e}
               for x, on, off in sound if on < e and off > s]
    cut = []
    for t in (s, e) if e > s else ():
        if (w := next((w for w in idx.words if clips(w, t)), None)) is not None:
            cut.append({"t": t, "w": w["w"], "on": w["on"], "off": w["off"]})
    return {"seconds": round(seconds, 2), "sentences": touched, "cut": cut}


# Words that lean on what was said before them. A clip that opens on one leaves its viewer to guess what it means.
LEAN_BACK = frozenset("and but or nor because which whereas also plus however therefore hence thus instead otherwise "
                      "that's that'll that'd".split())  # as the first word
POINT_BACK = frozenset("these those they them their theirs he him his she her hers".split())  # among the first four
POINT_NOWHERE = {("these", "days"), ("those", "who"), ("those", "whom"), ("those", "whose"), ("those", "of")}
LEAN_BACK_ZH = ("所以", "但是", "可是", "而", "因此", "于是", "并且", "此外", "另外", "与此同时")  # as the first characters
POINT_BACK_ZH = ("这些", "那些", "这种", "那种", "他们", "她们", "它们")  # among the first six characters


def points_back(words: list[dict], lang: str | None) -> str | None:
    """The word with which an opening sentence points back to something said before it, or None. In English: a
    first word such as "And", "But" or "That's", or "these", "they", "he" or "she" among the first four words. In
    Chinese: 所以, 但是 and the like first, 他, 她 or 它 first, or 这些, 他们 and the like among the first six
    characters. Other languages are not judged."""
    said = [x for x in (bare(w["w"]).replace(chr(0x2019), "'") for w in words) if x]  # they’re as they're
    if not said:
        return None
    if (lang or "").startswith("zh"):
        text = "".join(said)
        return next((x for x in LEAN_BACK_ZH if text.startswith(x)), None) \
            or next((x for x in POINT_BACK_ZH if x in text[:6]), None) or (text[0] if text[0] in "他她它" else None)
    if lang != "en":
        return None
    first = said[0]
    question = words[-1]["w"].rstrip().endswith("?")  # "Which of you ...?" asks; "Which is why ..." leans
    if (first in LEAN_BACK and not (first == "which" and question)) or \
            (first == "that" and len(said) > 1 and said[1] in ("is", "was", "will", "would")):
        return first
    return next((x for k, x in enumerate(said[:4]) if x.split("'")[0] in POINT_BACK
                 and (x, said[k + 1] if k + 1 < len(said) else "") not in POINT_NOWHERE), None)


def check(idx: Index, cuts: list, target=None) -> list[str]:
    """Problems to fix before rendering: an edge inside a word's sound, a cut that starts or ends
    mid-sentence, an opening that points back to something said before the clip, overlapping cuts,
    words Whisper was unsure of, and the wrong length."""
    words, problems, dur = idx.words, [], idx.meta.get("duration")
    sent_of = {k: s for s in idx.sentences for k in range(s["w0"], s["w1"] + 1)}
    opened = False  # the first cut with speech opens the clip
    for n, (s, e) in enumerate(cuts, 1):
        if e <= s:
            problems.append(f"cut {n} ({fmt(s)}-{fmt(e)}): end must come after start")
            continue
        if s < 0 or (dur is not None and e > dur + 0.25):
            span = f"outside the video's 0-{fmt(dur)} s range" if dur is not None else "starts before 0"
            problems.append(f"cut {n} ({fmt(s)}-{fmt(e)}): {span}")
        for m, (s2, e2) in enumerate(cuts[:n - 1], 1):
            if s2 < e2 and s < e2 and s2 < e:
                problems.append(f"cut {n} ({fmt(s)}-{fmt(e)}) overlaps cut {m} ({fmt(s2)}-{fmt(e2)}): the same speech would play twice")
        problems += [f"cut {n}: {m}" for m in cuts_into(idx, s, e)]
        k = edges(words, s, e)
        if not k:
            continue
        f, l = k
        if not opened:
            opened, last = True, min(l, sent_of[f]["w1"])
            if lean := points_back(words[f:last + 1], words[f].get("lang") or idx.meta.get("language")):
                problems.append(f"cut {n}: opens on {join(w['w'] for w in words[f:min(last, f + 5) + 1])!r}, and {lean!r} "
                                "points back to something said before the clip; open on a sentence that makes sense "
                                "without what came before it, or start early enough to include what it points to")
        if sent_of[f]["w0"] != f:
            problems.append(f"cut {n}: starts mid-sentence at {words[f]['w']!r}; the sentence begins at {fmt(sent_of[f]['s'])}")
        if sent_of[l]["w1"] != l:
            problems.append(f"cut {n}: ends mid-sentence after {words[l]['w']!r}; the sentence ends at {fmt(sent_of[l]['e'])}")
        problems += [f"cut {n}: Whisper was unsure of {w['w']!r} at {fmt(w['s'])} (p {w['p']:.2f}); listen to it or leave it out"
                     for w in words[f:l + 1] if unsure(w)]
    length = sum(e - s for s, e in cuts)
    if target and abs(length - target) > 0.05:
        problems.append(f"length {length:.2f} s, target {target:g} s: add or drop a sentence; the pauses around the cuts "
                        "cannot absorb the difference")
    return problems


HOLD = 1.5  # a caption stays up through a pause this short, until the next one replaces it
CUE_SECONDS = 6.0  # a caption of two rows stays up at most this long while it is spoken (the check skips text up 8 s)
STOP = frozenset("a an the of to in on at by for from with and or but nor so as than that which who whom whose is are "
                 "was were be been am it its our your their my his her we i you they he she this these those not no "
                 "if then when while because into onto over under about every each some any all very too more most "
                 "such much many few own".split())  # a row reads badly ending on these


def outer(word: str) -> tuple[str, str, str]:
    """A word as the punctuation before it, itself, and the punctuation after it ('"life', 'calendar",'). Marks
    that belong to a letter, such as Hindi and Thai vowel signs, stay with the word."""
    a, b = 0, len(word)
    while a < b and unicodedata.category(word[a]).startswith("P"):
        a += 1
    while b > a and unicodedata.category(word[b - 1]).startswith("P"):
        b -= 1
    return word[:a], word[a:b], word[b:]


def bare(text: str) -> str:
    """A word as key words are matched: lower case, without the punctuation around it ("we'll" stays "we'll")."""
    return outer(text.strip())[1].lower()


def break_cost(phrase: list, j: int, glued: list) -> float:
    """What breaking a phrase before its j-th word costs: the halves' difference in width, less for a pause or a
    comma before the break, more where the first half ends on a function word or the break parts two capitalised
    words (a name such as "React Foundation"), and glued[j] on top. The comma and the function word weigh more in a
    longer phrase, where the halves have more room to even out elsewhere."""
    left, right = width(join(w[2] for w in phrase[:j])), width(join(w[2] for w in phrase[j:]))
    last, first = phrase[j - 1][2], phrase[j][2]
    name = last[:1].isupper() and first[:1].isupper() and last[-1:].isalnum() and "I" not in (last, first)
    counted = re.fullmatch(r"\d[\d.,:%]*", last) and first[:1].islower() and bare(first) not in STOP  # "11 | hours"
    return (abs(left - right) - 40 * (phrase[j][0] - phrase[j - 1][1]) + glued[j] + (10 if name else 0)
            - (max(8, 0.25 * (left + right)) if last[-1:] in ",;:，；：、" else 0)
            + (max(12, 0.4 * (left + right)) if last[-1:].isalnum() and (bare(last) in STOP or counted) else 0))


def rows_of(phrase: list, max_chars: int, glued: list, rows: int) -> list[list] | None:
    """A phrase as one row, or as two rows broken where it costs least, when that fits max_chars; else None. A
    break inside a word or a key phrase is no place for a row break: the caption splits instead."""
    if width(join(w[2] for w in phrase)) <= max_chars:
        return [phrase]
    fits = [j for j in range(1, len(phrase)) if glued[j] < INSIDE
            and width(join(w[2] for w in phrase[:j])) <= max_chars and width(join(w[2] for w in phrase[j:])) <= max_chars]
    if rows < 2 or not fits:
        return None
    j = min(fits, key=lambda j: break_cost(phrase, j, glued))
    return [phrase[:j], phrase[j:]]


def cues_of(phrase: list, max_chars: int, glued: list | None = None, rows: int = 2, pauses=()) -> list[list[list]]:
    """A phrase (words spoken without a real pause) as captions of up to `rows` rows of at most max_chars: one that
    does not fit or runs over 4 s (CUE_SECONDS with two rows) is halved where breaking costs least (break_cost),
    and each caption is a list of rows. glued[j] is what breaking before the j-th token costs (see glue): a break
    inside a Chinese or Japanese word or a key phrase only when nothing else will do, before a Japanese particle
    only reluctantly. Prefer a measured breath at a word boundary over wrapping to a second row."""
    glued = glued or [0] * len(phrase)
    if len(phrase) < 2:
        return [[phrase]]
    if phrase[-1][1] - phrase[0][0] <= (CUE_SECONDS if rows > 1 else 4.0):
        split = rows_of(phrase, max_chars, glued, rows)
        if split and (len(split) == 1 or not pauses):
            return [split]
    j = min(pauses or range(1, len(phrase)), key=lambda j: break_cost(phrase, j, glued))
    left = cues_of(phrase[:j], max_chars, glued[:j], rows, [i for i in pauses if i < j])
    right = cues_of(phrase[j:], max_chars, [0] + glued[j + 1:], rows, [i - j for i in pauses if i > j])
    return left + right


def written_lines(text: str, limit: int, keywords=()) -> list[str]:
    """The rows of a written text: its own lines, with a long one in Chinese, Japanese, Thai, Lao, Burmese or Khmer broken between words
    into rows of even width. libass takes a sentence without spaces for one word. As in speech captions, wide characters count twice."""
    return [row for line in text.splitlines() for row in _rows(line, limit, tuple(keywords or ()))]


@functools.lru_cache(maxsize=4096)
def _rows(line: str, limit: int, keywords: tuple) -> tuple[str, ...]:
    total = width(line)
    if total <= limit or not (TIGHT.search(line) or UNSPACED.search(line)):
        return (line,)
    found = [m.span() for m in re.finditer(rf"{TIGHT.pattern}|(?:(?!{TIGHT.pattern})\S)+", line)]
    if UNSPACED.search(line):
        edges = [k for k in sorted(word_bounds([line])[0] or ()) if k < len(line) and UNSPACED.match(line[k])]
        found = [part for a, b in found for part in pairwise([a, *(k for k in edges if a < k < b), b])]
    words, count = [(0, 0, line[a:b]) for a, b in found], len(found)
    bounds = word_bounds([join(w for *_, w in words)])[0]
    inside = keyed([w for *_, w in words], [key for key in keywords if width(key) <= limit], bounds)[1]
    closes = lambda c: unicodedata.category(c) in ("Pe", "Pf", "Po") and c not in "#@&*"
    costs = glue(words, bounds)
    for k in range(1, count):
        before, after, gap = line[found[k - 1][1] - 1], line[found[k][0]], found[k - 1][1] < found[k][0]
        if k in inside or not gap and (closes(after) or unicodedata.category(before) in ("Ps", "Pi")):
            costs[k] = INSIDE
        elif before in ",;:.!?，；：、。！？" or gap and all(TIGHT.match(c) or UNSPACED.match(c) for c in before + after):  # it parts phrases
            costs[k] = -max(8, .25 * total)  # as in break_cost
        elif gap:
            costs[k] = 0
    # The width up to each word, and to its end. A closing mark may stand in the margin.
    until = [width(line[:a]) for a, _ in found]
    ends = [width(line[:b]) - 2 * bool(TIGHT.match(line[b - 1]) and closes(line[b - 1])) for _, b in found]

    def part(rows):
        """The cheapest way to part the words into so many rows, as (cost, the first word of each row)."""
        best = {0: (0, ())}
        for row in range(rows):
            last = [count] if row == rows - 1 else range(row + 1, count)
            best = {j: min((cost + costs[i] + abs(wide - total / rows) + INSIDE * max(0, wide - limit), (*first, i))
                           for i, (cost, first) in best.items() if i < j for wide in [ends[j - 1] - until[i]]) for j in last}
        return best[count]
    fewest = min(count, max(1, math.ceil((total - 2) / limit)))
    # One row more costs less than a break inside a word.
    options = [(cost + rows * INSIDE / 2, first) for rows in range(fewest, min(fewest + 2, count) + 1) for cost, first in [part(rows)]]
    first = min(options)[1]
    return tuple(line[found[i][0]:found[j - 1][1]] for i, j in zip(first, (*first[1:], count)))


def keyed(texts: list[str], keywords, bounds: set[int] | None = None) -> tuple[set[int], set[int]]:

    """Which of a phrase's words make up one of the key words or phrases, matched whole and without case or the
    punctuation around them, and the breaks (before word j) that would split one. In Chinese or Japanese, where a
    word is one character at a time, a match must also start and end where a word does (`bounds`, the character
    offsets word_bounds gives for the joined text)."""
    targets = {t for t in (join(bare(x) for x in k.split()) for k in keywords or ()) if t}
    longest = max(map(len, targets), default=0)
    norm = [bare(t) for t in texts]
    starts, text = [], ""
    for t in texts:
        gap = "" if not text or TIGHT.match(t[:1]) or TIGHT.match(text[-1:]) else " "
        starts.append(len(text) + len(gap))
        text += gap + t
    ends = bounds | {0, len(text)} if bounds is not None else None
    whole = lambda i, j: ends is None or (starts[i] + len(outer(texts[i])[0]) in ends
                                          and starts[j] + len(texts[j]) - len(outer(texts[j])[2]) in ends)
    marks, inside = set(), set()
    for i in range(len(texts) if targets else 0):
        acc = ""
        for j in range(i, len(texts)):
            acc = join([acc, norm[j]])
            if len(acc) > longest:
                break
            if acc in targets and norm[i] and norm[j] and whole(i, j):
                marks.update(range(i, j + 1))
                inside.update(range(i + 1, j + 1))
    return marks, inside


def word_bounds(texts: list[str]) -> list[set[int] | None]:
    """For each text, the character offsets where a word starts or ends, from Apple's tokenizer; None for all
    when the helper cannot be built (no Swift compiler), so lines break as before."""
    if not texts:
        return []
    from .media import ask, compile_swift
    try:
        tool = compile_swift("words.swift", "words", "breaking Chinese and Japanese captions between words")
        return [set(json.loads(line)["bounds"]) for line in ask([tool], [t.replace("\n", " ") or " " for t in texts])]
    except (RuntimeError, OSError, ValueError):
        return [None] * len(texts)


# Words that lean on the word before them, which Apple's tokenizer gives as words of their own: Japanese particles
# and verb endings (行か|なかっ|た), Chinese particles, complements of direction and result (撕|下来, 给|出) and the
# place words after a noun (地图|上). A line breaks before one only reluctantly.
LEANS = {"ja": {"は", "が", "を", "に", "で", "と", "の", "も", "へ", "や", "か", "から", "まで", "より", "って", "ね", "よ",
                "た", "だ", "て", "い", "ます", "まし", "ませ", "ん", "です", "でし", "でしょう", "ない", "なかっ", "たい",
                "られる", "れる"},
         "zh": {"的", "地", "得", "了", "着", "过", "们", "吗", "呢", "吧", "啊", "呀", "嘛", "上", "下", "里", "中", "前",
                "后", "时", "出", "起", "住", "完", "上来", "上去", "下来", "下去", "进来", "进去", "出来", "出去", "回来",
                "回去", "过来", "过去", "起来", "开来"}}
# Chinese words of one character that belong to what follows: 最|右边, 和|鸡蛋, 再|出发
LEADS = "并给把被最很更太不没也都就才再还又只已和与或但而从对用跟比每这那越第"
# What a line break costs inside a word, before a word that leans on the one before, and between two words of one
# character, where the tokenizer is least sure (a compound it does not know, 怪|谈, or a number and its measure, 一|个)
INSIDE, LEAN, LONE = 1000, 300, 6


def glue(phrase: list, bounds: set[int] | None) -> list[int]:
    """What a line break before each token of a phrase costs: INSIDE where the token continues the word before it
    (both sides written without spaces and no word boundary between them) or the break would start a line with a
    closing mark (》，) or end one with an opening mark (《), LEAN where it starts a word that leans
    on the one before (LEANS) or parts a number from what it counts, 12 after a word that belongs to what follows (LEADS),
    LONE where it and the word before are one character each, else 0."""
    if not bounds:
        return [0] * len(phrase)
    starts, text = [], ""
    for _, _, w in phrase:
        gap = "" if not text or TIGHT.match(w[0]) or TIGHT.match(text[-1]) else " "
        starts.append(len(text) + len(gap))
        text += gap + w
    kana = bool(re.search(r"[\u3040-\u30ff]", text))
    leans = LEANS["ja" if kana else "zh"]
    marks = sorted(bounds | {len(text)})
    out = []
    for k, (_, _, w) in enumerate(phrase):
        at = starts[k]
        tight = k > 0 and at == starts[k - 1] + len(phrase[k - 1][2]) and bool(TIGHT.match(w[0])) and bool(TIGHT.match(text[at - 1]))
        if tight and (at not in bounds or unicodedata.category(w[0]) in ("Pe", "Pf", "Po")
                      or unicodedata.category(text[at - 1]) in ("Ps", "Pi")):
            out.append(INSIDE)
        elif tight and text[at:next((m for m in marks if m > at), len(text))] in leans:
            out.append(LEAN)
        elif k and at == starts[k - 1] + len(phrase[k - 1][2]) and (text[at - 1].isdigit() and TIGHT.match(w[0])
                                                                    or text[at - 1] in "第月" and w[0].isdigit()):
            out.append(LEAN)  # 12|月, 第|3
        elif tight and not kana and at - 1 in bounds and text[at - 1] in LEADS:
            out.append(12)
        elif (tight and at - 1 in bounds and (at + 1 in bounds or at + 1 == len(text))
              and re.fullmatch(f"[{HAN}]+", text[at - 1:at + 1]) and text[at - 1] not in leans):
            out.append(LONE)
        else:
            out.append(0)
    return out


def placed(segments: list) -> list[tuple[int, float, float, dict]]:
    """The words that play, as (segment number, start, end, word) in output time. A segment is (words, start, end,
    at, speed): a source's words between start and end, playing from `at` in the output at that speed. A word is in
    the segment when its sound is: Whisper's own times can start a little before a cut that leaves the whole word
    audible ("这" at 25.50 when its sound starts at the cut, 25.57). Its times are clamped to the segment."""
    out = []
    for k, (words, s, e, at, speed) in enumerate(segments):
        stop = at + (e - s) / speed
        for i, w in enumerate(words):
            if not w["w"] or w.get("on", w["s"]) < s - 0.05 or w.get("off", w["e"]) > e + 0.05:
                continue
            # A recovered pause can occupy the first half of the following word's ASR span.
            begin = w["on"] if i and words[i-1].get("pause_after") else w["s"]
            end = w["off"] if w.get("pause_after") else w["e"]
            ws = min(stop, at + max(0.0, begin - s) / speed)
            if ws < stop:
                out.append((k, ws, min(stop, max(ws, at + (end - s) / speed)), w))
    return out


def caption_rows(segments: list, max_chars=42, rows=1, keywords=(), written=False, phrased=False) -> list[tuple[float, float, list]]:
    """Caption cues in output time, each as (start, end, rows): a row is its words as (start, end, text, key) in
    output time, key when the word is one of `keywords`. A segment is (words, start, end, at, speed), as placed()
    takes; words in another language are left out. Cues break at sentence ends and pauses over 0.6 s; what lies
    between is split into captions of up to `rows` even rows of at most max_chars (cues_of). A cue stays up through
    a short pause until the next cue of its segment, so a slow speaker's lines do not blink off between phrases,
    and it never runs past its segment. A `written` segment is a line of the user's (caption_presets.time_lines): it
    keeps its times, its punctuation and, where they fit, its own rows, and is split only when it does not fit. `phrased`
    breaks English between phrases (phrases.py)."""
    from . import phrases as phrasing
    phrases, by = [], {}  # (words, end of their segment in output time, segment number)
    pauses, ends, breaks_at = set(), set(), set()
    for k, ws, we, w in placed(segments):
        if not w.get("lang"):
            by.setdefault(k, []).append((ws, we, w["w"]))
            if w.get("caption_pause"):
                pauses.add((k, ws))
            if w.get("pause_after"):
                ends.add((k, ws))
            if w.get("new_row"):
                breaks_at.add((k, ws))
    for k, (_, s, e, at, speed) in enumerate(segments):
        stop, cur = at + (e - s) / speed, []
        close = lambda: phrases.append((cur, stop, k))
        for ws, we, text in by.get(k, []):
            if cur and ws - cur[-1][1] > 0.6:
                close()
                cur = []
            cur.append((ws, we, text))
            if not written and re.search(r"[.?!。？！][\"')\]」”]*$", text):
                close()
                cur = []
        if cur:
            close()
    tight = [n for n, (cur, _, _) in enumerate(phrases) if TIGHT.search(join(w[2] for w in cur))]
    bounds = dict(zip(tight, word_bounds([join(w[2] for w in phrases[n][0]) for n in tight])))
    spaced = [n for n in range(len(phrases)) if n not in set(tight)] if phrased else []
    kinds = dict(zip(spaced, phrasing.classes(tuple(join(w[2] for w in phrases[n][0]) for n in spaced)) or ()))
    cues = []
    for n, (cur, stop, k) in enumerate(phrases):
        marks, inside = keyed([w[2] for w in cur], keywords, bounds.get(n))
        glued = [g + (INSIDE if j in inside else 0) for j, g in enumerate(glue(cur, bounds.get(n)))]
        marked = [(*w, i in marks) for i, w in enumerate(cur)]
        if written:
            own = [i for i in range(1, len(cur)) if (k, cur[i][0]) in breaks_at]
            split = [marked[a:b] for a, b in zip([0, *own], [*own, len(cur)])]
            if len(split) > rows or any(width(join(w[2] for w in row)) > max_chars for row in split):
                split = rows_of(marked, max_chars, glued, rows)
            if split:
                cues.append((split, stop, k))
                continue
        breaks = [i for i in range(1, len(cur)) if (k, cur[i][0]) in pauses and bounds.get(n) and glued[i] < INSIDE]
        # Match the transcript's phrase boundaries unless one would split a word or keyword.
        cuts = [i for i in range(1, len(cur)) if (k, cur[i-1][0]) in ends and glued[i] < INSIDE]
        for a, b in zip([0, *cuts], [*cuts, len(cur)]):
            short = [i-a for i in breaks if a < i < b]
            whole = {i - a for i in range(a + 1, b) if glued[i] >= INSIDE}
            parted = kinds.get(n) and phrasing.captions(marked[a:b], max_chars, [0, *phrasing.costs(cur, kinds[n])[a + 1:b]], whole, rows)
            cues.extend((cue, stop, k) for cue in parted or cues_of(marked[a:b], max_chars, glued[a:b], rows, short))
    cues.sort(key=lambda item: (item[0][0][0][0], item[2]))
    out = []
    for n, (cue, stop, k) in enumerate(cues):
        start, said = cue[0][0][0], cue[-1][-1][1]
        end = max(said + 0.15, start + 0.3)
        if n + 1 < len(cues):
            nxt = cues[n + 1][0][0][0][0]
            if cues[n + 1][2] == k and nxt - said <= HOLD:
                end = max(end, nxt)
            end = min(end, nxt)  # they meet: a gap of a few milliseconds can leave one frame without a caption
        end = min(end, stop)
        if end <= start:
            end = min(stop, start + 0.01)
        s_r, e_r = round(start, 3), round(end, 3)
        if e_r <= s_r:
            continue
        out.append((s_r, e_r, cue if written else [trim(row) for row in cue]))
    return out


def trim(row: list) -> list:
    """A row without the closing comma or full stop that Chinese and Japanese captions leave out."""
    if not TIGHT.search(join(w[2] for w in row)[-1:]):
        return row
    kept = list(row)
    while kept:
        text = kept[-1][2].rstrip("，。、；：")
        if text:
            kept[-1] = (*kept[-1][:2], text, *kept[-1][3:])
            return kept
        kept.pop()
    return row


def captions(segments: list, max_chars=42, rows=1, keywords=()) -> list[tuple[float, float, str]]:
    """Caption cues in output time as (start, end, text), the rows of a cue on lines of their own (caption_rows)."""
    return [(s, e, "\n".join(join(w[2] for w in row) for row in cue)) for s, e, cue in
            caption_rows(segments, max_chars, rows, keywords)]


def srt(cues: list) -> str:
    def ts(t):
        ms = int(round(t * 1000))
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
    return "".join(f"{i + 1}\n{ts(s)} --> {ts(e)}\n{t}\n\n" for i, (s, e, t) in enumerate(cues))


def plan(idx: Index, cuts: list, target=None, sentences=True) -> dict:
    """Snap every cut to the quiet points between words (widened to whole sentences unless
    sentences=False), fit the total to `target` seconds inside the pauses, then check the result."""
    out, notes = [], []
    for n, (s, e) in enumerate(cuts, 1):
        s, e = secs(s), secs(e)
        r = snap(idx, s, e, sentences) if e > s else None
        if r:
            out.append([r["s"], r["e"]])
        else:
            out.append([round(s, 2), round(e, 2)])
            notes.append(f"cut {n} ({fmt(s)}-{fmt(e)}) {'has end before start' if e <= s else 'has no speech'}; kept as given")
    if target:
        out = fit(idx, out, target)
    texts = []
    for s, e in out:
        k = edges(idx.words, s, e)
        texts.append(join(shown(w) for w in idx.words[k[0]:k[1] + 1] if w["w"]) if k else "(no speech)")
    return {"cuts": out, "length": round(sum(e - s for s, e in out), 3), "texts": texts, "notes": notes,
            "problems": check(idx, out, target)}


def plan_report(p: dict) -> str:
    lines = [f"cuts: {json.dumps(p['cuts'])}", f"length: {p['length']:.2f} s"]
    lines += [f"{n}. [{fmt(s)}-{fmt(e)}] {t}" for n, ((s, e), t) in enumerate(zip(p["cuts"], p["texts"]), 1)]
    lines += p["notes"]
    lines.append("problems:\n" + "\n".join(f"- {x}" for x in p["problems"]) if p["problems"] else "problems: none")
    return "\n".join(lines)
