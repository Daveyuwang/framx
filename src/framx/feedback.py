"""What the user changed in review, and what framx learned from it. Standard library only.

Everything stays on this Mac, in FRAMX_DATA (default ~/Library/Application Support/framx):
- edits.jsonl: one saved review per line, with the settings before and after, the changes and their cost, and the
  settings that an edit from chat changed on a finished movie;
- profile.json: what the user chose to keep: setting defaults, spellings and rules;
- exceptions.json: the problems check_video found that the user accepted, and the agent's asks to accept them, kept
  apart from profile.json because framx 0.4 and earlier rewrite profile.json without the keys they do not know.

Purposes group by platform (LinkedIn, TikTok, YouTube Shorts and so on), so "LinkedIn reel for managers" and
"LinkedIn post for team leads" share what was learned and "TikTok post" never borrows from "LinkedIn post".
A rule the agent infers from one review stays tentative until a review of another video supports it, or the
user asks outright to remember it; a planner sees at most five rules per platform.

The cost follows PRELUDE (Gao et al., NeurIPS 2024), which measures how much a user has to edit an
agent's output: here the word-level edit distance between the speech the two versions play, plus one
per changed setting, per corrected caption word, and per clip, sound or text put in, taken out or retimed.
"""
import colorsys
import fcntl
import hashlib
import json
import os
import re
import statistics
import threading
import time
import unicodedata
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from . import edit

_INITIAL_DATA = Path(os.environ.get("FRAMX_DATA") or Path.home() / "Library" / "Application Support" / "framx")
DATA = _INITIAL_DATA


def data_dir() -> Path:
    """Where preferences, reviews, runs and app settings live (reads FRAMX_DATA unless DATA was overridden)."""
    if DATA != _INITIAL_DATA:
        return Path(DATA)
    return Path(os.environ.get("FRAMX_DATA") or Path.home() / "Library" / "Application Support" / "framx")


def library_overrides() -> dict[str, str]:
    """Carry an explicitly chosen library into another process, even from a different working directory."""
    return {key: str(folder.absolute()) for key, folder in (("FRAMX_DATA", data_dir()), ("FRAMX_CACHE", edit.cache_dir()))
            if os.environ.get(key)}


FIELDS = ("size", "fit", "focus", "captions", "end_card", "length")
TASTE = ("caption_style", "reframe", "duck", "music_fade", "snap")  # recorded since these were learned
DEFAULTABLE = ("size", "fit", "captions", "caption_style")  # render takes these from the profile when the agent leaves them out
LOOKS = ("caption_style", "title_style")  # settings made of several keys, each a choice of its own
TYPED = (*DEFAULTABLE, "title_style", "card", "music", "reframe", "duck", "music_fade", "snap", "length")  # card, snap and length guide the agent; render caps the length and
#                                                     sets music that gives no level this far under the voices
LABEL = {"size": "size", "fit": "fit", "focus": "crop focus", "captions": "captions", "end_card": "end card",
         "length": "length", "card": "end card", "music": "music", "caption_style": "caption look", "title_style": "title look",
         "reframe": "crop", "duck": "music between the voices", "music_fade": "music fade out",
         "snap": "beat snapping"}
PLATFORMS = (("YouTube Shorts", r"\byoutube shorts?\b"), ("YouTube", r"\byoutube\b"), ("TikTok", r"\btik ?tok\b"),
             ("LinkedIn", r"\blinked ?in\b"), ("Instagram", r"\binstagram\b|\binsta\b"),
             ("X", r"\btwitter\b|\bx (?:post|thread|video)\b"), ("Facebook", r"\bfacebook\b"))
FILLER = {"for", "our", "my", "the", "a", "an", "about", "on", "to", "of", "and", "with"}
PREFIX = {"defaults": "d", "rules": "r", "glossary": "g", "examples": "x", "exceptions": "w"}
RULES_SHOWN = 5          # rules per platform a planner sees when no user brief is stated
INFERRED_WITH_BRIEF = 2  # max agent-inferred rules shown alongside a user-stated platform brief
REF_CUTS_SHOWN = 2       # approved reference cuts per platform a planner sees
REVISIONS_SHOWN = 2      # concrete before/after revision pairs per platform a planner sees
CUT_SCRIPT_WORDS = 110
EXCERPT_WORDS = 28
LENGTHS_KEPT = 7    # length observations kept per platform
# numbers this close count as the same choice
NEAR = {"music": 2, "caption_style.size": 0.1, "caption_style.position": 0.05, "title_style.size": 0.015}


_held = threading.local()


@contextmanager
def locked():
    """Hold the data folder's lock. A thread that already holds it goes on without waiting, so a reader that takes
    the lock can run inside a writer that holds it."""
    if getattr(_held, "lock", False):
        yield
        return
    d = data_dir()
    d.mkdir(parents=True, exist_ok=True)
    with open(d / ".lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        _held.lock = True
        try:
            yield
        finally:
            _held.lock = False


def _write(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, indent=1))
    tmp.replace(path)


def _read(name: str, empty):
    path = data_dir() / name
    return json.loads(path.read_text()) if path.exists() else empty


def show(field: str, v) -> str:
    if field in LOOKS and not v:
        return "standard"  # framx's own look
    if v is None or v == []:
        return "none"
    if field == "captions":
        return "on" if v else "off"
    if field == "fit":
        return {"pad": "bars", "blur": "blurred fill", "auto": "fit each shot"}.get(v, "crop")
    if field == "focus":
        return "follows the subject" if v == "follow" else f"x {v[0]:.2f}, y {v[1]:.2f}"
    if field == "end_card":
        return " / ".join(v)
    if field == "length":
        return f"about {v:g} s"
    if field == "card":
        return "on" if v else "off"
    if field == "music":
        return f"{v:g} dB under the voices"
    if field == "caption_style":
        return _look(v)
    if field == "title_style":
        return _title_look(v)
    if field == "reframe":
        return "follows the subject" if v == "follow" else "stays still"
    if field == "duck":
        return "comes up" if v else "stays down"
    if field == "music_fade":
        return f"over {v:g} s"
    if field == "snap":
        return f"on the {v}"
    return str(v)


def _colour_name(v: str) -> str:
    """The plain name of a "#RRGGBB" colour, such as "yellow" for #FFD60A."""
    r, g, b = (int(v[i:i + 2], 16) / 255 for i in (1, 3, 5))
    if max(r, g, b) - min(r, g, b) < 0.15:
        return "white" if max(r, g, b) > 0.85 else "black" if max(r, g, b) < 0.2 else "grey"
    hue = colorsys.rgb_to_hsv(r, g, b)[0] * 360
    return next(name for top, name in ((15, "red"), (42, "orange"), (70, "yellow"), (165, "green"), (200, "cyan"),
                                       (255, "blue"), (315, "purple"), (345, "pink"), (361, "red")) if hue < top)


def _look(v: dict) -> str:
    """A caption look in plain words, such as "large (1.4x), yellow highlight" or "no highlight, on a box".
    A size of 0.15 or less is the earlier fraction of the frame's height; a larger one is a scale of the default."""
    size, words = v.get("size"), v.get("keywords") or []
    bits = [v["font"]] if v.get("font") else []
    if size is not None and size <= 0.15:
        bits.append(f"{'small' if size < 0.045 else 'large' if size > 0.06 else 'medium'} ({size:g} of the height)")
    elif size is not None:
        bits.append(f"{'small' if size < 0.9 else 'large' if size > 1.1 else 'medium'} ({size:g}x)")
    if v.get("color"):
        bits.append(_colour_name(v["color"]))
    if v.get("highlight") is False:
        bits.append("no highlight")
    elif v.get("highlight"):
        bits.append(f"{_colour_name(v['highlight'])} highlight")
    if v.get("background"):
        bits.append("on a box")
    if v.get("position") is not None:
        bits.append(f"bottom at {v['position']:g}")
    if words:
        bits.append(f"key words {' / '.join(words[:3])}" + (f" and {len(words) - 3} more" if len(words) > 3 else ""))
    if v.get("area"):
        bits.append("beside the picture")
    return ", ".join(bits) or "standard"


def _title_look(v: dict) -> str:
    """A title look in plain words, such as "12% of the short edge, yellow, no box"."""
    bits = [f"{100 * v['size']:.3g}% of the short edge"] if "size" in v else []
    if "color" in v:
        bits.append(_colour_name(v["color"]))
    if "background" in v:
        bits.append("no box" if v["background"] == "none" else f"on a {_colour_name(v['background'])} box")
    if "bold" in v:
        bits.append("bold" if v["bold"] else "regular weight")
    return ", ".join(bits)


def kept_look(v, size: str | None = None, whole: bool = False):
    """The part of a caption look the profile can learn and keep: without keys left empty and without the keys
    that belong to one video (key words, the span of the width; kept when `whole`). None when nothing is left.
    With the frame's `size` ("1080x1920"), a size from before scales reads as the scale it is now, so an older
    record's look and the same look saved again compare equal."""
    if not isinstance(v, dict):
        return v
    from . import timeline
    frame = tuple(int(x) for x in size.split("x")) if isinstance(size, str) and re.fullmatch(r"\d+x\d+", size) else None
    try:
        v = timeline.caption_style(v, frame) or {} if frame else v
    except ValueError:
        pass  # kept as it was written
    return {k: x for k, x in v.items() if x is not None and (whole or k not in timeline.PER_VIDEO)} or None


# --- the profile ---

def profile() -> dict:
    """profile.json, with every key it has: one a later framx wrote stays when this one writes the file."""
    d = _read("profile.json", {})
    return {**d, "defaults": d.get("defaults", []), "rules": d.get("rules", []), "glossary": d.get("glossary", []),
            "examples": d.get("examples", []), "dismissed": d.get("dismissed", []), "next": d.get("next", 1)}


def exceptions() -> dict:
    """exceptions.json: {"exceptions": the problems the user accepted and the agent's asks, "next": the next id's
    number}. Any that a build of 0.5 before this one kept in profile.json move here on first read."""
    if "exceptions" in _read("profile.json", {}):
        with locked():
            prof, d = _read("profile.json", {}), _read("exceptions.json", {"exceptions": [], "next": 1})
            if "exceptions" in prof:
                have = {x["id"] for x in d["exceptions"]}
                d["exceptions"] += [x for x in prof.pop("exceptions") if x["id"] not in have]
                d["next"] = max(d["next"], prof.get("next", 1))
                _write(data_dir() / "exceptions.json", d)
                _write(data_dir() / "profile.json", prof)
    return _read("exceptions.json", {"exceptions": [], "next": 1})


def dismiss(key: str) -> list[str]:
    """Dismiss a deterministic repeated-override suggestion so it does not reappear."""
    key = " ".join(str(key).split())
    if not key:
        raise ValueError("give the suggestion key to dismiss")
    with locked():
        prof = profile()
        if key not in prof["dismissed"]:
            prof["dismissed"].append(key)
            _write(data_dir() / "profile.json", prof)
        return prof["dismissed"]


def group(purpose: str | None) -> tuple[str | None, set[str]]:
    """A purpose's platform, if it names one, and its other keywords with plurals folded ("reels" is "reel")."""
    text = (purpose or "").lower()
    name = next((n for n, pat in PLATFORMS if re.search(pat, text)), None)
    if name:
        text = re.sub(dict(PLATFORMS)[name], " ", text)
    words = {t[:-1] if len(t) > 3 and t.endswith("s") and not t.endswith("ss") else t for t in edit.tokens(text)}
    return name, words - FILLER


def where(purpose: str | None) -> str:
    """How a purpose's group reads in text: "LinkedIn clips", else the purpose itself."""
    name = group(purpose)[0]
    return f"{name} clips" if name else (purpose or "every clip")


def _group_key(purpose: str | None) -> tuple:
    name, words = group(purpose)
    if name:
        return ("p", name)
    raw = " ".join((purpose or "").lower().split())
    if not raw:
        return ("all",)
    return ("w", tuple(sorted(words))) if words else ("raw", raw)


def _same_group(a: str | None, b: str | None) -> bool:
    return _group_key(a) == _group_key(b)


def related(a: str | None, b: str | None) -> float:
    """How much two purposes share, from 0 to 1. Purposes on the same platform are related (more so when they
    also share the audience), on different platforms never; without a platform, by shared keywords."""
    if not a or not b:
        return 0.0
    (pa, wa), (pb, wb) = group(a), group(b)
    share = len(wa & wb) / len(wa | wb) if wa and wb else 0.0
    if pa and pb:
        return 0.6 + 0.4 * share if pa == pb else 0.0
    if pa or pb:
        return 0.0
    return share


def platforms(purpose: str | None) -> tuple[set[str], str]:
    """Every platform a purpose names, and the purpose's text without them."""
    text, names = (purpose or "").lower(), set()
    for name, pat in PLATFORMS:  # "youtube shorts" goes before "youtube" is looked for
        if re.search(pat, text):
            names.add(name)
            text = re.sub(pat, " ", text)
    return names, text


def _words(text: str) -> set[str]:
    """A purpose's words for like(): words in any script, with plurals folded, and pairs of Chinese or Japanese
    characters. Only the small words in FILLER are left out, so "not", "no", "under", "over" and "all" count."""
    runs = re.findall(f"[{edit.HAN}]+", text)
    # vowel signs in Hindi, Thai and similar scripts are marks, not letters, and belong to the word they sit in
    kept = (c if c.isalnum() or c == "'" or unicodedata.category(c)[0] == "M" else " "
            for c in re.sub(f"[{edit.HAN}]+", " ", text.lower()))
    words = [w for w in (w.strip("'") for w in "".join(kept).split()) if w]
    return ({w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in words}
            | {r[i:i + 2] for r in runs for i in range(max(1, len(r) - 1))}) - FILLER


def like(accepted_for: str | None, purpose: str | None) -> bool:
    """Whether a render's purpose is like the one a problem was accepted for: it names every platform that purpose
    names (and none only when that one names none), and has all of that purpose's other words. A purpose with no
    other words is like only a purpose with none either."""
    if not accepted_for or not purpose:
        return False
    (pa, ta), (pb, tb) = platforms(accepted_for), platforms(purpose)
    wa, wb = _words(ta), _words(tb)
    return pa <= pb and bool(pa) == bool(pb) and (wa <= wb if wa else not wb)


def _fits_default(purpose: str | None, d: dict) -> bool:
    if not d.get("purpose"):
        return True
    return bool(purpose) and related(purpose, d["purpose"]) > 0


def defaults(purpose: str | None = None, *, prof=None) -> dict:
    """Per typed setting, the kept default that fits this purpose: one kept for a related purpose, or for none;
    the most related first, then the newest. The length is the median the user kept for the closest group."""
    out, saved = {}, (profile() if prof is None else prof)["defaults"]
    for field in TYPED[:-1]:  # all but the length
        cands = [d for d in saved if d["field"] == field and _fits_default(purpose, d)]
        if cands:
            out[field] = max(cands, key=lambda d: (related(purpose, d.get("purpose")), int(d["id"][1:])))["value"]
    lengths = [d for d in saved if d["field"] == "length" and _fits_default(purpose, d)]
    said = [d for d in lengths if d.get("from") == "answer"]
    if said:  # the length the user asked for, over the lengths they happened to keep
        out["length"] = max(said, key=lambda d: (related(purpose, d.get("purpose")), int(d["id"][1:])))["value"]
    elif lengths:
        best = max(related(purpose, d.get("purpose")) for d in lengths)
        near = [d["value"] for d in lengths if related(purpose, d.get("purpose")) >= min(best, 0.6)]
        out["length"] = round(statistics.median(near), 1)
    return out


def length_note(purpose: str | None) -> tuple[float, int] | None:
    """The length for this purpose and how many reviews it comes from: 0 when the user said it."""
    got = defaults(purpose).get("length")
    if got is None:
        return None
    lengths = [d for d in profile()["defaults"] if d["field"] == "length" and _fits_default(purpose, d)]
    if any(d.get("from") == "answer" for d in lengths):
        return got, 0
    best = max(related(purpose, d.get("purpose")) for d in lengths)
    n = sum(1 for d in lengths if related(purpose, d.get("purpose")) >= min(best, 0.6))
    return got, n


def too_long(purpose: str | None, seconds: float) -> str | None:
    """Why cuts this long should not be rendered for this purpose, or None: over twice the learned length."""
    note = length_note(purpose)
    if note and seconds > 2 * note[0]:
        return (f"these cuts run {seconds:.0f} s, more than twice the {note[0]:g} s the user keeps for "
                f"{where(purpose)}: cut them down, or pass length if the user asked for a longer clip")
    return None


def glossary() -> list[str]:
    return [g["term"] for g in profile()["glossary"]]


def _add(prof: dict, kind: str, item: dict) -> dict:
    item = {"id": f"{PREFIX[kind]}{prof['next']}", **item, "time": time.strftime("%Y-%m-%d %H:%M")}
    prof["next"] += 1
    prof[kind].append(item)
    return item


def _clip_text(text: str, max_words: int = EXCERPT_WORDS) -> str:
    """Shorten a sentence or excerpt cleanly for prompt budgets, handling both Latin and CJK text."""
    s = " ".join(str(text or "").split())
    if not s:
        return ""
    if len(edit.TIGHT.findall(s)) > len(s) / 3:
        cap = max_words * 2
        return s if len(s) <= cap else s[:cap].rstrip() + "..."
    ws = s.split()
    return s if len(ws) <= max_words else " ".join(ws[:max_words]).rstrip(",;:") + "..."


def _script_excerpt(lines: list[str], max_words: int = CUT_SCRIPT_WORDS) -> str:
    """Compact excerpt of a spoken clip that keeps both the opening hook and the closing payoff."""
    clean = [" ".join(str(x).split()) for x in lines if str(x).strip()]
    if not clean:
        return ""
    full = edit.join(clean)
    if len(edit.TIGHT.findall(full)) > len(full) / 3:
        cap = max_words * 2
        if len(full) <= cap:
            return full
        head = round(cap * 0.55)
        tail = max(12, cap - head - 5)
        return f"{full[:head].rstrip()} [...] {full[-tail:].lstrip()}"
    ws = full.split()
    if len(ws) <= max_words:
        return full
    head = round(max_words * 0.55)
    tail = max(12, max_words - head - 2)
    return f"{' '.join(ws[:head])} [...] {' '.join(ws[-tail:])}"


def _played_lines(idx: edit.Index, cuts: list) -> list[str]:
    """The spoken lines played by `cuts`, preserving mid-sentence trims."""
    seq = spoken(idx, cuts)
    if not seq:
        return []
    sent_of = {k: s for s in idx.sentences for k in range(s["w0"], s["w1"] + 1)}
    lines, cur_i, cur_words = [], None, []
    for k in seq:
        s = sent_of.get(k)
        si = s["i"] if s else -1
        if si != cur_i and cur_words:
            lines.append(edit.join(cur_words))
            cur_words = []
        cur_i = si
        if idx.words[k]["w"]:
            cur_words.append(idx.words[k]["w"])
    if cur_words:
        lines.append(edit.join(cur_words))
    return lines


def _timeline_style_bits(n: dict | None, st: dict) -> dict:
    """Compact style metadata from a normalized timeline or settings dict."""
    bits = {}
    if n:
        trs = [c["transition"] for c in n.get("video") or [] if c.get("transition")]
        if trs:
            kinds = Counter(t["type"] for t in trs)
            bits["transitions"] = ", ".join(f"{cnt} {typ}" for typ, cnt in kinds.most_common(2))
        else:
            bits["transitions"] = "straight cuts"
        ov_text = [o for o in n.get("overlays") or [] if o.get("kind") == "text"]
        if ov_text:
            pos = Counter(str(o.get("position", "center")) for o in ov_text).most_common(1)[0][0]
            bits["overlays"] = f"{count(len(ov_text), 'text overlay')} ({pos})"
        music = next((a for a in n.get("audio") or [] if a.get("role", "music") == "music"), None)
        if music:
            parts = ([f"{music['under']:g} dB under"] if music.get("under") is not None else []) \
                + (["ducked"] if music.get("duck") else []) \
                + ([f"fade out {music['fade_out']:g} s"] if music.get("fade_out") else [])
            if parts:
                bits["music"] = ", ".join(parts)
        if n.get("snap"):
            bits["snap"] = n["snap"]["to"]
    else:
        if st.get("music") is not None:
            bits["music"] = f"{st['music']:g} dB under" + (", ducked" if st.get("duck") else "")
        if st.get("snap"):
            bits["snap"] = st["snap"]
    return bits


def cut_digest(idx: edit.Index | None, rec_or_state: dict) -> dict:
    """Compact structural summary of an approved clip, covering both spoken and non-speech timelines."""
    n = rec_or_state.get("timeline")
    st = rec_or_state.get("settings") or rec_or_state
    cuts = st.get("cuts")
    if not cuts and n:
        from . import timeline as tl_mod
        got = tl_mod.cuts_of(n)
        cuts = got[1] if got else None
    lines = []
    if idx and cuts:
        lines = _played_lines(idx, cuts)
    elif rec_or_state.get("cues"):
        lines = [c[2] for c in rec_or_state["cues"] if len(c) >= 3 and str(c[2]).strip()]
    elif idx and rec_or_state.get("imported") and idx.sentences:
        lines = [s["text"] for s in idx.sentences if s.get("text")]
    style = _timeline_style_bits(n, st)
    if lines:
        return {"mode": "speech",
                "opening": _clip_text(lines[0], EXCERPT_WORDS),
                "closing": _clip_text(lines[-1], EXCERPT_WORDS) if len(lines) > 1 else "",
                "script": _script_excerpt(lines, CUT_SCRIPT_WORDS),
                "passages": len(cuts) if cuts else (len([c for c in n["video"] if c["kind"] != "title"]) if n else 1),
                **style}
    # Non-speech / multi-track / shot-driven timeline digest
    durs = []
    if n:
        from . import timeline as tl_mod
        fps = float(tl_mod.rate(n))
        durs = [c["frames"] / fps for c in n["video"] if c["kind"] != "title"]
    elif rec_or_state.get("shots"):
        durs = [max(0.0, s["e"] - s["s"]) for s in rec_or_state["shots"] if s["e"] > s["s"]]
    med = round(statistics.median(durs), 2) if durs else None
    summary_bits = ([f"{count(len(durs), 'clip')} (median {med:g} s)"] if durs and med else []) \
        + ([f"snapped to {style['snap']}"] if style.get("snap") else []) \
        + ([style["transitions"]] if style.get("transitions") else []) \
        + ([style["overlays"]] if style.get("overlays") else []) \
        + ([f"music {style['music']}"] if style.get("music") else [])
    return {"mode": "timeline", "clips": len(durs), "median_clip_s": med, **style,
            "summary": ", ".join(summary_bits) or "visual edit"}


def revision_digest(ops: list[dict], seconds: dict | None = None, instruction: str = "") -> dict | None:
    """Compact high-signal summary of what the user changed in a draft, preserving hook and contrast."""
    instr = " ".join(str(instruction or "").split())
    drops, adds, other = [], [], []
    for o in ops:
        op = o.get("op")
        if op == "drop":
            drops.append(f'dropped "{_clip_text(o["text"], EXCERPT_WORDS)}"')
        elif op == "add":
            adds.append(f'added "{_clip_text(o["text"], EXCERPT_WORDS)}"')
        elif op == "trim":
            drops.append(f'trimmed "{_clip_text(o["words"], 14)}" from "{_clip_text(o["sentence"], 18)}"')
        elif op == "extend":
            adds.append(f'kept "{_clip_text(o["words"], 14)}" in "{_clip_text(o["sentence"], 18)}"')
        elif op == "out":
            drops.append(f'{"unmuted" if o["kind"] == "muted" else "removed " + o["kind"]} "{_clip_text(o["what"], 16)}"')
        elif op == "in":
            adds.append(f'{"muted" if o["kind"] == "muted" else "added " + o["kind"]} "{_clip_text(o["what"], 16)}"')
        elif op == "retime":
            other.append(f'retimed "{o["from"]}" -> "{o["to"]}"')
        elif op in ("reorder", "move"):
            other.append("reordered passages" if op == "reorder" else "reordered clips")
    highlights = drops[:2] + adds[:2]
    if other and len(highlights) < 4:
        highlights.append(other[0])
    highlights = highlights[:4]
    if not highlights:
        return None
    out = {"highlights": highlights}
    if instr:
        out["instruction"] = _clip_text(instr, EXCERPT_WORDS)
    if seconds and seconds.get("before") is not None and seconds.get("after") is not None:
        out["seconds"] = {"before": seconds["before"], "after": seconds["after"]}
    return out


def keep(items: list[dict]) -> list[dict]:
    """Add proposals the user accepted (or a rule/example the user confirmed) to the profile."""
    kept = []
    with locked():
        prof = profile()
        for it in items:
            base = {k: it[k] for k in ("purpose", "edit", "from") if it.get(k)}
            if it.get("from") == "suggestion" and it.get("support"):
                base["support"] = it["support"]
            if it["kind"] == "defaults" and it["field"] == "length":
                same = [d for d in prof["defaults"] if d["field"] == "length" and d.get("from") != "answer"
                        and _same_group(d.get("purpose"), it.get("purpose"))]
                drop = {d["id"] for d in same[:max(0, len(same) - LENGTHS_KEPT + 1)]}
                prof["defaults"] = [d for d in prof["defaults"] if d["id"] not in drop]
                kept.append(_add(prof, "defaults", {"field": "length", "value": it["value"], **base}))
            elif it["kind"] == "defaults":
                prof["defaults"] = [d for d in prof["defaults"]
                                    if not (d["field"] == it["field"] and _same_group(d.get("purpose"), it.get("purpose")))]
                kept.append(_add(prof, "defaults", {"field": it["field"], "value": it["value"], **base}))
            elif it["kind"] == "glossary" and all(g["term"] != it["term"] for g in prof["glossary"]):
                kept.append(_add(prof, "glossary", {"term": it["term"], "was": it.get("was"), **base}))
            elif it["kind"] == "rules":
                existing = next((r for r in prof["rules"]
                                 if r["text"] == it["text"] and _same_group(r.get("purpose"), it.get("purpose"))), None)
                if existing:
                    if existing.get("paused"):
                        raise ValueError("This rule is paused. Resume it in Memory first.")
                    existing["confirmed"] = True
                    if it.get("edit") and it["edit"] not in existing.setdefault("support", []):
                        existing["support"].append(it["edit"])
                    kept.append(existing)
                else:
                    kept.append(_add(prof, "rules", {"text": it["text"], "support": [it["edit"]] if it.get("edit") else [], **base,
                                                     "confirmed": True}))  # the user's own note
            elif it["kind"] == "examples":
                ekind = it.get("example_kind") or "cut"
                payload = {k: it[k] for k in ("source", "output", "name", "duration", "size", "captions", "caption_file", "end_card",
                                              "pinned", "imported", "note", "digest", "instruction", "seconds",
                                              "highlights") if k in it and it[k] is not None}
                if payload.get("output"):
                    payload["output"] = str(Path(payload["output"]).expanduser().resolve())
                payload["example_kind"] = ekind
                if ekind == "cut" and payload.get("output"):
                    existing = next((x for x in prof["examples"]
                                     if x.get("example_kind") == "cut" and x.get("output") == payload["output"]), None)
                    if existing:
                        if "caption_file" not in payload:  # pinned again from a render without the agent's own captions
                            existing.pop("caption_file", None)
                        existing.update({**base, **payload, "time": time.strftime("%Y-%m-%d %H:%M")})
                        kept.append(existing)
                        continue
                elif ekind == "revision":
                    dup = next((x for x in prof["examples"] if x.get("example_kind") == "revision" and (
                        (base.get("edit") and x.get("edit") == base["edit"]) or (
                            x.get("purpose") == base.get("purpose") and x.get("instruction") == payload.get("instruction")
                            and x.get("highlights") == payload.get("highlights")))), None)
                    if dup:
                        dup.update({**base, **payload, "time": time.strftime("%Y-%m-%d %H:%M")})
                        kept.append(dup)
                        continue
                kept.append(_add(prof, "examples", {**base, **payload}))
        _write(data_dir() / "profile.json", prof)
    return kept


def edit_sources() -> dict[str, str | None]:
    """Map each logged edit id to its source video (falling back to output for source-less clips)."""
    return {e["id"]: (e.get("source") or e.get("output")) for e in edits(include_chat=True)}


def remember(text: str, purpose: str | None = None, review: str | None = None, replaces=(),
             confirmed: bool = False, origin: str = "agent") -> dict:
    """Store a rule. With review, the review it comes from; it counts as a rule once reviews of two different
    videos support it, or at once when confirmed (the user asked outright). replaces merges rules that say
    the same, or settles a conflict the user decided: their support carries over."""
    text = " ".join(text.split())
    if not text:
        raise ValueError("give the rule as one short sentence")
    with locked():
        if review:
            evidence = next((e for e in edits(include_chat=True) if e.get("id") == review), None)
            if not evidence:
                raise LookupError(f"no review {review}: feedback names the reviews, such as e3")
            if not confirmed and evidence.get("purpose"):
                purpose = purpose or evidence["purpose"]
                if not _same_group(purpose, evidence["purpose"]):
                    raise ValueError("The review and inferred rule need the same purpose.")
        prof = profile()
        if not confirmed and inference_blocked(prof, text, purpose):
            raise ValueError("This rule was removed. Only the user can restore it.")
        old = [r for r in prof["rules"] if r["id"] in set(replaces)]
        missing = set(replaces) - {r["id"] for r in old}
        if missing:
            raise LookupError(f"no rule {', '.join(sorted(missing))}: profile lists the rule ids")
        same = next((r for r in prof["rules"] if r["text"] == text and r not in old
                     and _same_group(r.get("purpose"), purpose)), None)
        if same:
            old.append(same)
        purpose = purpose or next((r.get("purpose") for r in old if r.get("purpose")), None)
        if not confirmed and any(not _same_group(r.get("purpose"), purpose) for r in old):
            raise ValueError("Cannot merge inferred rules from different purposes.")
        if any(r.get("paused") for r in old):
            raise ValueError("This rule is paused. Resume or edit it in Memory first.")
        protected = [r["id"] for r in old if not confirmed and stated(r)]
        if protected:
            raise ValueError(f"cannot replace user-confirmed rule {', '.join(protected)} without confirmed=true: ask the user first")
        support = sorted({e for r in old for e in r.get("support", [])} | ({review} if review else set()))
        confirmed = confirmed or any(r.get("confirmed", "support" not in r) for r in old)
        if origin == "agent":
            origin = next((r["from"] for r in old if r.get("from") in ("answer", "note")), origin)
        prof["rules"] = [r for r in prof["rules"] if r not in old]
        item = _add(prof, "rules", {"text": text, "purpose": purpose, "from": origin, "support": support,
                                    "confirmed": confirmed})
        _write(data_dir() / "profile.json", prof)
    return item


def confirm(item_id: str) -> dict:
    """The user keeps a tentative rule: it applies from now on."""
    with locked():
        prof = profile()
        hit = next((r for r in prof["rules"] if r["id"] == item_id), None)
        if not hit:
            raise LookupError(f"no rule {item_id}: profile lists the rule ids")
        if hit.get("paused"):
            raise ValueError("This rule is paused. Resume it in Memory first.")
        hit["confirmed"] = True
        _write(data_dir() / "profile.json", prof)
    return hit


def memory_version(item: dict) -> str:
    """An optimistic edit token based on stored content, independent of timestamps and display labels."""
    return hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()[:24]


OPENING_RULE = "Cut opening setup and start directly on the main point"
OPENING_WORDS = re.compile(r"\b(open|opening|intro|greeting|start)\b|开场|开头|片头|问候", re.I)


def rule_key(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split()).rstrip(".!?。！？")


def _fingerprint(text, purpose):
    return memory_version({"rule": rule_key(text), "group": _group_key(purpose)})


def _dismissed_opening(dismissed, purpose):
    target = f"opening_drop:{where(purpose)}"
    return next((key for key in dismissed if key == target or
                 (key.startswith("opening_drop:") and _same_group(key.split(":", 1)[1], purpose))), None)


def _stop_relearning(prof, rule):
    """Don't let replaying the same history resurrect a removed choice. Keep no copy of its text."""
    purpose = rule.get("purpose")
    if rule_key(rule["text"]) == rule_key(OPENING_RULE):
        if not _dismissed_opening(prof["dismissed"], purpose):
            prof["dismissed"].append(f"opening_drop:{where(purpose)}")
    else:
        key = _fingerprint(rule["text"], purpose)
        if key not in prof.setdefault("ignored_rules", []):
            prof["ignored_rules"].append(key)


def inference_blocked(prof, text, purpose):
    if rule_key(text) == rule_key(OPENING_RULE):
        return bool(_dismissed_opening(prof["dismissed"], purpose))
    return _fingerprint(text, purpose) in prof.get("ignored_rules", [])


def change_rule(item_id: str, version: str, action: str, text=None, purpose=None):
    """Manage one rule in place. A changed instruction cannot inherit evidence for the previous claim."""
    with locked():
        prof = profile()
        rule = next((r for r in prof["rules"] if r["id"] == item_id), None)
        if not rule or memory_version(rule) != version:
            raise ValueError("This rule changed elsewhere. Refresh Memory before trying again.")
        if action == "forget":
            _stop_relearning(prof, rule)
            prof["rules"].remove(rule)
        elif action in ("pause", "resume"):
            rule["paused"] = action == "pause"
        elif action == "confirm":
            return confirm(item_id)
        elif action == "edit":
            if not isinstance(text, str) or (purpose is not None and not isinstance(purpose, str)):
                raise ValueError("Give a rule and an optional purpose as text.")
            text, purpose = " ".join(text.split()), " ".join((purpose or "").split()) or None
            if not text or len(text) > 500 or len(purpose or "") > 200:
                raise ValueError("Use 1–500 characters for the rule and up to 200 for the purpose.")
            if any(r is not rule and r["text"].casefold() == text.casefold() and _same_group(r.get("purpose"), purpose)
                   for r in prof["rules"]):
                raise ValueError("This purpose already has that rule.")
            if text != rule["text"] or not _same_group(purpose, rule.get("purpose")):
                _stop_relearning(prof, rule)
                rule["support"] = []
                rule.pop("learned", None)
                rule.pop("edit", None)
            rule.update(text=text, purpose=purpose, confirmed=True, time=time.strftime("%Y-%m-%d %H:%M"))
            rule["from"] = "note"
        else:
            raise ValueError("Choose edit, pause, resume, confirm or forget.")
        _write(data_dir() / "profile.json", prof)


def videos_behind(rule: dict, sources: dict) -> int:
    # Missing reviews provide no evidence. Two dangling ids must never promote a rule.
    return len({sources[e] for e in rule.get("support", []) if sources.get(e)})


def active(rule: dict, sources: dict) -> bool:
    """A rule applies once the user confirmed it (rules from before evidence counting count as confirmed) or
    reviews of two different videos support it."""
    return not rule.get("paused") and (stated(rule) or videos_behind(rule, sources) >= 2)


def brief_rules(purpose: str | None, *, prof=None) -> list[str]:
    """The brief preview and the actual agent prompt must use exactly the same choices."""
    rules = [r for r in (profile() if prof is None else prof)["rules"] if stated(r) and not r.get("paused")
             and (not r.get("purpose") or _same_group(purpose, r["purpose"]))]
    # Prefer specific choices over general ones within a bounded prompt.
    rules.sort(key=lambda r: bool(r.get("purpose")))
    return [r["text"] for r in rules[-12:]]


def confirmed_guidance(purpose: str | None, *, rules=None) -> str:
    if rules is None:
        rules = brief_rules(purpose)
    if not rules:
        return ""
    return ("Confirmed editing preferences. The current request takes priority. Apply only where relevant. "
            + json.dumps(rules, ensure_ascii=False) + "\n")


def rules_for(purpose: str | None, sources: dict | None = None) -> tuple[list[dict], list[dict]]:
    """The rules that apply to this purpose, most supported first, and the tentative ones, newest first."""
    sources = sources if sources is not None else edit_sources()
    mine = [r for r in profile()["rules"] if not r.get("paused") and
            (not purpose or not r.get("purpose") or
             (_same_group(purpose, r["purpose"]) if r.get("learned") and not stated(r)
              else related(purpose, r["purpose"]) > 0))]
    rank = lambda r: (not stated(r), -related(purpose, r.get("purpose")), -videos_behind(r, sources), -int(r["id"][1:]))
    return (sorted((r for r in mine if active(r, sources)), key=rank),
            sorted((r for r in mine if not active(r, sources)), key=lambda r: -int(r["id"][1:])))


def stated(rule: dict) -> bool:
    """The user said this rule: a note, an answer to the content question, or a rule they kept or confirmed."""
    return rule.get("confirmed", "support" not in rule)


def ask(purpose: str | None, ops: list[dict]) -> dict | None:
    """The question a review asks until the user has said what clips for this platform should keep and how
    long they should be: a few reviews' changes are too weak a signal to infer either from (people keep a clip
    once it is near enough, so kept lengths run long), and one answer from the user is not. Asked after a review
    that changed what is said; the agent's tentative rules come with it as guesses, the kept length as a start."""
    if not purpose or not any(o["op"] in ("drop", "add") for o in ops):
        return None
    prof = profile()
    has_rule = any(stated(r) and not r.get("paused") and r.get("purpose") and related(purpose, r["purpose"]) > 0
                   for r in prof["rules"])
    has_explained = any((x.get("instruction") or x.get("note")) and x.get("purpose")
                        and related(purpose, x["purpose"]) > 0 for x in prof["examples"])
    content = not (has_rule or has_explained)
    length = not any(d["field"] == "length" and d.get("from") == "answer" and related(purpose, d.get("purpose")) > 0
                     for d in prof["defaults"])
    if not (content or length):
        return None
    _, tentative = rules_for(purpose)
    at = where(purpose)
    label = (f"What should {at} keep, and what should they cut?" if content else f"About how long should {at} be?")
    return {"kind": "ask", "purpose": purpose, "group": at, "label": label, "content": content, "length": length,
            "guesses": [{"id": r["id"], "text": r["text"]} for r in tentative[:3]] if content else [],
            "kept": defaults(purpose).get("length") if length else None}


def _valid_caption_style(v) -> bool:
    if v is None:
        return True
    if not isinstance(v, dict):
        return False
    from . import timeline
    try:
        timeline.caption_style(v)
        return True
    except ValueError:
        return False


def _valid_title_style(v) -> bool:
    from . import timeline
    try:
        return v is None or bool(timeline.title_style(v))
    except ValueError:
        return False


def _valid_size(v) -> bool:
    if v == "source":
        return True
    m = re.fullmatch(r"(\d{2,5})x(\d{2,5})", str(v))
    return bool(m and int(m[1]) >= 16 and int(m[2]) >= 16)


CHECKS = {  # what each typed default takes, for an agent that sets one
    "size": _valid_size,
    "fit": lambda v: v in ("crop", "pad", "blur", "auto"), "captions": lambda v: isinstance(v, bool),
    "caption_style": _valid_caption_style, "title_style": _valid_title_style, "card": lambda v: isinstance(v, bool),
    "music": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 40,
    "reframe": lambda v: v in ("follow", "still"),
    "duck": lambda v: isinstance(v, bool),
    "music_fade": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 30,
    "snap": lambda v: v in ("beats", "bars")}


def check_settings(settings: dict):
    """Refuse a default framx cannot keep, before anything is written."""
    from . import timeline
    for field, keys, check in (("caption_style", timeline.CAPTION_KEYS, timeline.caption_style),
                               ("title_style", timeline.TITLE_KEYS, timeline.title_style)):
        if isinstance(settings.get(field), dict) and set(settings[field]) <= set(keys):
            check(settings[field])  # its own error says what is wrong with a value
    bad = [k for k in settings if k not in CHECKS or not CHECKS[k](settings[k])]
    if bad:
        keys = ", ".join(k for k in timeline.CAPTION_KEYS if k not in timeline.PER_VIDEO)
        raise ValueError(f"settings: {', '.join(bad)} not understood; give size (\"1080x1920\" or \"source\"), fit "
                         f"(crop, pad, blur), captions, card, duck (true or false), caption_style ({{{keys}}}), "
                         f"title_style ({{{', '.join(timeline.TITLE_KEYS)}}}), music (dB under the voices), reframe (follow, "
                         "still), music_fade (seconds), snap (beats or bars)")


def set_defaults(purpose: str | None, settings: dict, review: str | None = None) -> list[dict]:
    """Keep typed defaults the user asked for through the agent, as the app keeps the ones they tick. A caption
    look keeps what suits every video: key words and the span of the width belong to one render."""
    from . import timeline
    check_settings(settings)
    keys = ", ".join(k for k in timeline.CAPTION_KEYS if k not in timeline.PER_VIDEO)
    norm = dict(settings)
    if settings.get("caption_style") is not None:
        look = timeline.caption_style(settings["caption_style"])
        timeline.check_fonts({"caption_style": look})
        norm["caption_style"] = kept_look(look)
        if look and not norm["caption_style"]:
            raise ValueError(f"caption_style: {' and '.join(timeline.PER_VIDEO)} belong to one video, so they are not "
                             f"kept as a default: give them in the render's caption_style. A default look takes {keys}")
    if settings.get("title_style") is not None:
        norm["title_style"] = timeline.title_style(settings["title_style"])
    return keep([{"kind": "defaults", "field": k, "value": v, "purpose": purpose, "from": "agent",
                  **({"edit": review} if review else {})} for k, v in norm.items()])


def examples_for(purpose: str | None, *, rationale_only: bool = True) -> tuple[list[dict], list[dict]]:
    """Approved reference cuts and concrete revision pairs matching this purpose, best first.
    With rationale_only=True (the default for planning), raw unexplained diffs are excluded and
    reference cuts prefer explicitly pinned or annotated clips."""
    exs = [x for x in profile()["examples"] if not purpose or not x.get("purpose") or related(purpose, x["purpose"]) > 0]
    raw_cuts = [x for x in exs if x.get("example_kind") == "cut"]
    if rationale_only:
        curated_cuts = [x for x in raw_cuts if x.get("pinned", False) or x.get("note")]
        raw_cuts = curated_cuts
    cuts = sorted(raw_cuts, key=lambda x: (-related(purpose, x.get("purpose")), not x.get("pinned", False), -int(x["id"][1:])))
    raw_revs = [x for x in exs if x.get("example_kind") == "revision"]
    if rationale_only:
        raw_revs = [x for x in raw_revs if x.get("instruction") or x.get("pinned", False)]
    revs = sorted(raw_revs, key=lambda x: (-related(purpose, x.get("purpose")), not bool(x.get("instruction")), -int(x["id"][1:])))
    return cuts, revs


def _pick_distinct(items: list[dict], limit: int) -> list[dict]:
    """Select up to `limit` examples, preferring distinct source videos so one recording never dominates."""
    picked, seen_src = [], set()
    for x in items:
        src = x.get("source") or x.get("output") or x["id"]
        if src not in seen_src:
            picked.append(x)
            seen_src.add(src)
            if len(picked) >= limit:
                return picked
    for x in items:
        if x not in picked:
            picked.append(x)
            if len(picked) >= limit:
                break
    return picked


def reference_for(output) -> dict | None:
    """The pinned reference cut item for a rendered video path, if any."""
    out = str(Path(output).expanduser().resolve())
    return next((x for x in profile()["examples"]
                 if x.get("example_kind") == "cut" and x.get("output") == out), None)


def add_reference(video, purpose: str | None = None, note: str = "", pinned: bool = True,
                  report=None, speech: bool | None = None) -> dict:
    """Store a finished clip (rendered by framx or imported from disk) as a reference cut in profile.json."""
    from . import index as idx_mod, media, render as render_mod
    v = Path(video).expanduser().resolve()
    if not v.is_file():
        raise FileNotFoundError(f"{video}: no such file")
    rec_path = render_mod.record_path(v)
    rec = None
    if rec_path.exists():
        try:
            cand = json.loads(rec_path.read_text())
            if cand.get("mtime") == v.stat().st_mtime_ns and "timeline" in cand:
                rec = cand
        except (OSError, ValueError):
            rec = None
    clean_note = " ".join(str(note or "").split())
    if rec:
        st = rec["settings"]
        use_purpose = " ".join(str(purpose or st.get("purpose") or "").split()) or None
        idx = render_mod.index_of(rec["source"]) if rec.get("source") else None
        dig = cut_digest(idx, rec)
        item = {"kind": "examples", "example_kind": "cut", "purpose": use_purpose,
                "source": rec.get("source") or str(v), "output": str(v), "name": v.name,
                "duration": round(rec["timeline"]["duration"], 1), "size": st.get("size"),
                "captions": st.get("captions"), "caption_file": st.get("caption_file"), "end_card": st.get("end_card") or [],
                "pinned": pinned, "imported": False, "note": clean_note, "digest": dig}
    else:
        info = media.probe(v)
        if not info["width"] or not info["duration"]:
            raise ValueError(f"{v.name} is not a video")
        use_purpose = " ".join(str(purpose or "").split()) or None
        use_speech = False if not info["audio"] else speech
        idx_mod.build(v, report=report or (lambda frac, msg: None), speech=use_speech)
        idx = edit.Index(v)
        dig = cut_digest(idx, {"imported": True, "duration": info["duration"],
                               "size": f"{info['width']}x{info['height']}", "shots": idx.shots})
        item = {"kind": "examples", "example_kind": "cut", "purpose": use_purpose,
                "source": str(v), "output": str(v), "name": v.name,
                "duration": round(info["duration"], 1), "size": f"{info['width']}x{info['height']}",
                "captions": None, "end_card": [], "pinned": pinned, "imported": True,
                "note": clean_note, "digest": dig}
    return keep([item])[0]


def parse_seconds(seconds) -> float:
    if isinstance(seconds, bool):
        raise ValueError("give the length in seconds, such as 45")
    try:
        sec_val = float(seconds)
    except (TypeError, ValueError):
        raise ValueError("give the length in seconds, such as 45") from None
    if not 1 <= sec_val <= 3600:
        raise ValueError("give the length in seconds, such as 45")
    return sec_val


def answer(purpose: str | None, review: str | None, text: str = "", replaces=(), seconds: float | None = None,
           *, support=()) -> list[dict]:
    """Store the user's answer to a review's question: what clips for this purpose keep, and how long they run."""
    purpose = (purpose or "").strip() or None
    if seconds is not None:
        if not purpose:
            raise ValueError("give the purpose the length is for")
        sec_val = parse_seconds(seconds)
    else:
        sec_val = None
    out = []
    if text.strip():
        out.append(remember(text, purpose, review, replaces, confirmed=True, origin="answer"))
    if sec_val is not None:
        with locked():
            prof = profile()
            prof["defaults"] = [d for d in prof["defaults"] if not (d["field"] == "length" and d.get("from") == "answer"
                                                                   and _same_group(d.get("purpose"), purpose))]
            out.append(_add(prof, "defaults", {"field": "length", "value": round(sec_val, 1), "purpose": purpose,
                                               "from": "answer", **({"edit": review} if review else {}),
                                               **({"support": list(support)} if support else {})}))
            _write(data_dir() / "profile.json", prof)
    return out


RATIO = {"1920x1080": "16:9", "1080x1920": "9:16", "1080x1350": "4:5", "1080x1080": "1:1"}


def display_defaults(prof: dict | None = None) -> list[dict]:
    """Typed defaults grouped by (platform group, field), formatted once in plain English."""
    prof = prof if prof is not None else profile()
    groups: dict[tuple[tuple, str], list[dict]] = {}
    for d in prof["defaults"]:
        groups.setdefault((_group_key(d.get("purpose")), d["field"]), []).append(d)
    rows = []
    for (_, field), xs in groups.items():
        x = xs[-1]
        grp = where(x.get("purpose"))
        at = "for every clip" if grp == "every clip" else f"for {grp}"
        if field == "length":
            said = [y for y in xs if y.get("from") == "answer"]
            if said:
                pick = said[-1]
                rows.append({"id": pick["id"], "ids": [y["id"] for y in xs], "field": field, "group": grp,
                             "text": f"Length about {round(pick['value'])} s", "sub": f"{at}, as you asked"})
            else:
                mid = statistics.median(y["value"] for y in xs)
                sub = (f"{at}, from the one clip you kept" if len(xs) == 1
                       else f"{at}, the middle of the {len(xs)} clips you kept")
                rows.append({"id": x["id"], "ids": [y["id"] for y in xs], "field": field, "group": grp,
                             "text": f"Length about {round(mid)} s", "sub": sub})
            continue
        v = x["value"]
        if field == "captions":
            text = f"Captions {'on' if v else 'off'}"
        elif field == "fit":
            text = {"crop": "Crop to fill the frame", "pad": "Fit the full picture with bars",
                    "blur": "Fill the edges with a blurred background", "auto": "Fit each shot automatically"}.get(v, "Fit the picture to the frame")
        elif field == "size":
            text = f"Shape {RATIO[v]}, {v}" if v in RATIO else f"Shape {v}"
        elif field == "card":
            text = "Close on an end card" if v else "No end card"
        elif field == "music":
            text = f"Music {show('music', v)}"
        elif field in LOOKS:
            text = f"{LABEL[field].capitalize()}: {show(field, v)}"
        elif field == "reframe":
            text = f"Crops {show('reframe', v)}"
        elif field == "duck":
            text = "Music comes up between the voices" if v else "Music stays down between the voices"
        elif field == "music_fade":
            text = f"Fade music out {show('music_fade', v)}"
        elif field == "snap":
            text = f"Snap cuts to the {v} of the music"
        else:
            text = f"{LABEL.get(field, field)} {show(field, v)}"
        rows.append({"id": x["id"], "ids": [y["id"] for y in xs], "field": field, "group": grp, "text": text, "sub": at})
    return rows


def live(item: dict) -> bool:
    """Whether an accepted problem (or an ask) can still apply: one for clips like a purpose, or one for a render
    whose file still has the version it was for. A new render or adopt changes the version."""
    if item["scope"] == "purpose":
        return True
    try:
        return str(Path(item["output"]).stat().st_mtime_ns) == item["version"]
    except OSError:
        return False


def stale(item: dict) -> bool:
    """Whether an accepted problem (or an ask) for one render can never apply again: its file is another version
    now, or was removed from a folder that is still there. A file on a drive that is not mounted is not stale."""
    if item["scope"] == "purpose":
        return False
    path = Path(item["output"])
    try:
        return str(path.stat().st_mtime_ns) != item["version"]
    except FileNotFoundError:
        return path.parent.is_dir()
    except OSError:
        return False


def accepted(purpose: str | None = None) -> list[dict]:
    """The problems the user accepted that can still apply: with a purpose, those accepted for clips like it;
    without, every one."""
    return [x for x in exceptions()["exceptions"] if x["state"] == "accepted" and live(x)
            and (not purpose or x["scope"] == "purpose" and like(x["purpose"], purpose))]


def describe(item: dict) -> str:
    if "scope" in item:  # a problem check_video found, which the user accepted or the agent asked to leave
        from . import lessons
        what = lessons.READS.get(item["kind"], item["kind"])
        if item["scope"] == "purpose":
            return f'{what}: accepted for clips like "{item["purpose"]}"'
        track, at, end = item["key"][1:4]
        if at is not None:
            where = f" at {at:.1f}-{end:.1f} s" if end is not None else f" at {at:.2f} s"
        elif isinstance(track, dict) and track.get("kind") and track.get("index") is not None:
            label = "audio" if track["kind"] == "audio" else "video clip"
            where = f" on {label} {track['index'] + 1}"
        else:
            where = ""
        state = {"asked": "the agent asked to leave it", "accepted": "accepted for that render",
                 "declined": "the user declined to accept it"}[item["state"]]
        return f"{what}{where} in {Path(item['output']).name}: {state}"
    if "field" in item:
        text = f"{LABEL[item['field']]} {show(item['field'], item['value'])}" + ("" if item["field"] == "length" else " by default")
    elif "term" in item:
        text = f'spell "{item["term"]}"'
    elif "example_kind" in item:
        if item["example_kind"] == "cut":
            dur = f" ({item['duration']:g} s)" if item.get("duration") else ""
            text = f'reference cut "{item.get("name") or Path(item.get("output") or "clip").name}"{dur}'
        else:
            if item.get("instruction"):
                text = f'revision "{item["instruction"]}"'
            elif item.get("highlights"):
                text = f'revision ({"; ".join(item["highlights"][:2])})'
            else:
                text = "revision example"
    else:
        text = item["text"]
    purpose = item.get("purpose")
    return text if not purpose or text.endswith(purpose) else f"{text} (for {purpose})"


def forget_defaults(ids):
    """Remove one displayed setting, including grouped length observations, in one write."""
    with locked():
        prof = profile()
        if not any(row["ids"] == ids for row in display_defaults(prof)):
            raise ValueError("This setting changed. Refresh Memory before removing it.")
        prof["defaults"] = [d for d in prof["defaults"] if d["id"] not in ids]
        _write(data_dir() / "profile.json", prof)


def forget(item_id: str) -> str:
    """Remove a preference, or a problem the user accepted. An ask to accept a problem, or the user's answer to one,
    is no preference: it stays."""
    with locked():
        prof = profile()
        for kind in ("defaults", "rules", "glossary", "examples"):
            hit = [x for x in prof[kind] if x["id"] == item_id]
            if hit:
                if kind == "rules":
                    _stop_relearning(prof, hit[0])
                prof[kind] = [x for x in prof[kind] if x["id"] != item_id]
                _write(data_dir() / "profile.json", prof)
                return f"forgot [{item_id}] {describe(hit[0])}"
        exc = exceptions()
        hit = next((x for x in exc["exceptions"] if x["id"] == item_id), None)
        if hit and hit["state"] != "accepted":
            raise ValueError(f"[{item_id}] is no preference but an ask to accept a problem ({describe(hit)}): only the "
                             "user answers it, in the framx app")
        if hit:
            exc["exceptions"] = [x for x in exc["exceptions"] if x["id"] != item_id]
            _write(data_dir() / "exceptions.json", exc)
            return f"forgot [{item_id}] {describe(hit)}"
    raise LookupError(f"no preference {item_id}: the profile lists the ids")


def _format_example(x: dict) -> str:
    src = Path(x.get("source") or x.get("output") or "").name
    src_note = f"from {src}" if src else ""
    if x.get("example_kind") == "cut":
        bits = ([f"{x['duration']:g} s"] if x.get("duration") else []) \
            + ([x["size"]] if x.get("size") else []) \
            + ([f"captions from {x['caption_file']}"] if x.get("caption_file")
               else [f"captions {'on' if x['captions'] else 'off'}"] if x.get("captions") is not None else []) \
            + (["end card"] if x.get("end_card") else []) \
            + ([src_note] if src_note else [])
        dig = x.get("digest") or {}
        if dig.get("mode") == "speech":
            extra = ", ".join(v for k in ("music", "transitions", "overlays") if (v := dig.get(k)) and v != "straight cuts")
            body = f'"{dig.get("script") or dig.get("opening") or ""}"' + (f" [{extra}]" if extra else "")
        else:
            body = dig.get("summary") or "visual edit"
        note = f' [user note: "{x["note"]}"]' if x.get("note") else ""
        return f"- [{x['id']}] {', '.join(bits)}: {body}{note}"
    sec = x.get("seconds") or {}
    span = f"{sec['before']:g} s -> {sec['after']:g} s" if sec.get("before") is not None and sec.get("after") is not None else ""
    head = ", ".join(b for b in (span, src_note) if b)
    parts = ([f'user asked: "{x["instruction"]}"'] if x.get("instruction") else []) \
        + (["; ".join(x["highlights"])] if x.get("highlights") else [])
    return f"- [{x['id']}]" + (f" ({head})" if head else "") + f" {' -> '.join(parts)}"


def _extra_default_lines(active_now: dict, scope: str | None, note: tuple[float, int] | None) -> list[str]:
    out = []
    if "card" in active_now:
        out.append(f"end card: {'close on a title card' if active_now['card'] else 'no end card'} for {where(scope)}")
    if "music" in active_now:
        out.append(f"music: {active_now['music']:g} dB under the voices for {where(scope)}; render sets a music "
                   "track that gives no level there")
    if "reframe" in active_now:
        out.append(f"crops {show('reframe', active_now['reframe'])} for {where(scope)}; render applies it to clips "
                   "you give no focus")
    if "duck" in active_now or "music_fade" in active_now:
        bits = ([f"the music {show('duck', active_now['duck'])} between the voices"] if "duck" in active_now else []) \
            + ([f"fades out {show('music_fade', active_now['music_fade'])}"] if "music_fade" in active_now else [])
        out.append(f"music: {' and '.join(bits)} for {where(scope)}; render applies it to music tracks that do not say")
    if "title_style" in active_now:
        out.append(f"titles: {show('title_style', active_now['title_style'])} for {where(scope)}; framx gives this look to a "
                   "title that sets none of size, color, background and bold")
    if "snap" in active_now:
        out.append(f"beat snapping: snap cuts to the {active_now['snap']} of the music for {where(scope)} when cutting to a track")
    if note:
        said = "the length the user asked for" if note[1] == 0 else \
            f"the median of {note[1]} reviewed clip{'' if note[1] == 1 else 's'}"
        out.append(f"length: about {note[0]:g} s for {where(scope)}, {said}. Plan to it; render refuses cuts over twice as long unless you "
                   "pass length because the user asked for a longer clip")
    return out


def profile_text(purpose: str | None = None, *, include_examples: bool = True,
                 rationale_only: bool = True, legacy_rules: bool = False) -> str:
    prof = profile()
    waived, again = accepted(purpose), repeated(purpose, everywhere=not purpose)
    if not (prof["defaults"] or any(not r.get("paused") for r in prof["rules"]) or prof["glossary"]
            or (include_examples and prof["examples"]) or waived or again):
        from . import lessons
        warn = lessons.warning()
        return ("no preferences yet: they come from the user's reviews of rendered videos (review, then "
                "feedback) and from rules the user confirms (remember)") + (f"\n{warn}" if warn else "")
    lines, active_now = [], defaults(purpose)
    settings_kept = [d for d in prof["defaults"] if d["field"] in DEFAULTABLE]
    if purpose and not legacy_rules:
        settings_kept = [d for d in settings_kept if not d.get("purpose") or related(purpose, d["purpose"]) > 0]
    if settings_kept:
        lines.append("setting defaults (render uses them when you leave the setting out; passing it overrides):")
        for d in sorted(settings_kept, key=lambda d: -related(purpose, d.get("purpose"))):
            on = active_now.get(d["field"]) == d["value"]
            lines.append(f"- [{d['id']}] {describe(d)}" + ("" if on or not purpose else "  (not for this purpose)"))
    from . import lessons
    warn = lessons.warning()
    if purpose:
        lines += _extra_default_lines(active_now, purpose, length_note(purpose))
        if warn:
            lines.append(warn)
    else:
        lines += _extra_default_lines(active_now, None, length_note(None))
        seen_groups: dict[tuple, str] = {}
        for d in prof["defaults"]:
            if d["field"] not in DEFAULTABLE and d.get("purpose"):
                seen_groups.setdefault(_group_key(d["purpose"]), d["purpose"])
        for gkey, grp_purpose in seen_groups.items():
            mine = [d for d in prof["defaults"] if d.get("purpose") and _group_key(d["purpose"]) == gkey]
            grp_only = {}
            for field in TYPED[:-1]:
                if field in DEFAULTABLE:
                    continue
                cands = [d for d in mine if d["field"] == field]
                if cands:
                    grp_only[field] = max(cands, key=lambda d: int(d["id"][1:]))["value"]
            mine_lens = [d for d in mine if d["field"] == "length"]
            len_note = None
            if mine_lens:
                said = [d for d in mine_lens if d.get("from") == "answer"]
                if said:
                    len_note = (max(said, key=lambda d: int(d["id"][1:]))["value"], 0)
                else:
                    len_note = (round(statistics.median(d["value"] for d in mine_lens), 1), len(mine_lens))
            lines += _extra_default_lines(grp_only, grp_purpose, len_note)
        if warn:
            lines.append(warn)
    if again:
        lines.append(repeated_text(again, "Two or more videos were changed to this after their first version. It is not saved. Start "
                                   "from it unless the request says otherwise, and"))
    sources = edit_sources()
    rules, tentative = rules_for(purpose, sources)
    if rules:
        if purpose and not legacy_rules:
            user_rules = [r for r in rules if stated(r)]
            inferred_rules = [r for r in rules if not stated(r)]
            cap = INFERRED_WITH_BRIEF if user_rules else RULES_SHOWN
            shown_rules = (user_rules + inferred_rules[:cap])[:RULES_SHOWN]
        else:
            shown_rules = rules[:RULES_SHOWN if purpose else None]
        has_user_brief = any(stated(r) for r in shown_rules)
        head = "rules the user's reviews and confirmations support" + (f", for {where(purpose)}" if purpose else "")
        if has_user_brief and not legacy_rules:
            head += " (the user's own words and target length take precedence over agent-inferred notes)"
        lines.append(head + ":")
        lines += [f"- [{r['id']}] {describe(r)}" + ("  (the user's words: they come first)" if stated(r) else "")
                  for r in shown_rules]
        if purpose and len(rules) > RULES_SHOWN:
            lines.append(f"({len(rules) - RULES_SHOWN} more for {where(purpose)} are left out: merge them with remember "
                         "and replaces when you next read feedback)")
    if tentative:
        lines.append(f"{len(tentative)} tentative rule{'' if len(tentative) == 1 else 's'} seen in one video's review "
                     "so far: not used for planning; feedback lists them")
    if include_examples:
        cuts, revs = examples_for(purpose, rationale_only=rationale_only)
        shown_cuts = _pick_distinct(cuts, REF_CUTS_SHOWN if purpose else len(cuts))
        shown_revs = _pick_distinct(revs, REVISIONS_SHOWN if purpose else len(revs))
        if shown_cuts:
            lines.append("reference cuts the user approved" + (f" for {where(purpose)}" if purpose else "")
                         + " (match their hook style, pacing, structure and selection bar; never copy topics or wording from earlier videos):")
            lines += [_format_example(x) for x in shown_cuts]
        if shown_revs:
            lines.append("recent revisions the user made" + (f" for {where(purpose)}" if purpose else "")
                         + " (what they changed in earlier drafts and why):")
            lines += [_format_example(x) for x in shown_revs]
    if prof["glossary"]:
        lines.append("spellings index_video enforces in every video: "
                     + ", ".join(f"[{g['id']}] {g['term']}" for g in prof["glossary"]))
    if waived:
        lines.append("problems the user accepted in the framx app; check_video lists them as accepted, not fixed:")
        lines += [f"- [{x['id']}] {describe(x)}" for x in waived]
    if not lines:
        return (f"no preferences for {where(purpose)} yet: they come from the user's reviews of rendered videos (review, then "
                "feedback) and from rules the user confirms (remember)" if purpose else
                "no preferences yet: they come from the user's reviews of rendered videos (review, then "
                "feedback) and from rules the user confirms (remember)")
    lines.append("forget an item by its id when the user asks")
    return "\n".join(lines)


# --- reviews ---

def spoken(idx: edit.Index, cuts: list) -> list[int]:
    """The words a cut list plays, as word numbers in output order."""
    seq = []
    for s, e in cuts:
        k = edit.edges(idx.words, s, e)
        if k:
            seq += range(k[0], k[1] + 1)
    return seq


def distance(a: list, b: list) -> int:
    """Levenshtein distance between two sequences."""
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def _restyled(before: dict, after: dict) -> tuple[dict, dict] | None:
    """The look at least half of the titles in both versions changed to, as (was, now) with the keys that changed."""
    from .timeline import TITLE_KEYS
    was, now = (dict(zip(st.get("text") or [], st.get("text_looks") or [])) for st in (before, after))
    pairs, old, new = [(was[t], now[t]) for t in was if t in now], {}, {}
    for k in TITLE_KEYS:
        moved = [(b[k], a[k]) for a, b in pairs if a[k] != b[k] and None not in (a[k], b[k])]
        if moved:
            value = Counter(v for v, _ in moved).most_common(1)[0][0]
            if 2 * sum(v == value for v, _ in moved) >= len(pairs):
                new[k], old[k] = next(x for x in moved if x[0] == value)
    return (old, new) if new else None


def changes(idx: edit.Index | None, before: dict, after: dict, fixes: list[dict]) -> dict:
    """What one review changed, as typed operations, and its cost. Parts of one transcribed video are compared
    by their words; any other edit by its clips."""
    ops, words = [], 0
    if idx and before.get("cuts") is not None and after.get("cuts") is not None:
        a, b = spoken(idx, before["cuts"]), spoken(idx, after["cuts"])
        sent = {k: s for s in idx.sentences for k in range(s["w0"], s["w1"] + 1)}
        sa, sb = list(dict.fromkeys(sent[k]["i"] for k in a)), list(dict.fromkeys(sent[k]["i"] for k in b))
        S = idx.sentences
        ops += [{"op": "drop", "s": S[i]["s"], "text": S[i]["text"]} for i in sa if i not in sb]
        ops += [{"op": "add", "s": S[i]["s"], "text": S[i]["text"]} for i in sb if i not in sa]
        if [i for i in sa if i in sb] != [i for i in sb if i in sa]:
            ops.append({"op": "reorder"})
        wa, wb = set(a), set(b)
        for i in (i for i in sb if i in sa):
            rng = range(S[i]["w0"], S[i]["w1"] + 1)
            for op, ws in (("trim", [k for k in rng if k in wa and k not in wb]),
                           ("extend", [k for k in rng if k in wb and k not in wa])):
                if ws:
                    ops.append({"op": op, "s": S[i]["s"], "words": edit.join(idx.words[k]["w"] for k in ws),
                                "sentence": S[i]["text"]})
        words = distance(a, b)
        listed = ("sound", "muted", "text", "transitions")
    else:
        listed = ("clips", "sound", "muted", "text", "transitions")
    stem = lambda v: v.split(" [")[0]
    for kind in listed:  # what the timeline plays besides speech: taken out, put in, trimmed or moved
        x, y = list(before.get(kind) or []), list(after.get(kind) or [])
        outs, ins = list((Counter(x) - Counter(y)).elements()), list((Counter(y) - Counter(x)).elements())
        for v in [v for v in outs if " [" in v]:  # the same file with other times is a trim
            to = next((w for w in ins if stem(w) == stem(v)), None)
            if to:
                ops.append({"op": "retime", "from": v, "to": to})
                outs.remove(v)
                ins.remove(to)
        ops += [{"op": "out", "kind": kind, "what": v} for v in outs] + [{"op": "in", "kind": kind, "what": v} for v in ins]
        if kind == "clips":
            common_n = sum((Counter(x) & Counter(y)).values())
            prev_lcs = [0] * (len(y) + 1)
            for a_item in x:
                cur_lcs = [0]
                for j, b_item in enumerate(y, 1):
                    cur_lcs.append(prev_lcs[j - 1] + 1 if a_item == b_item else max(prev_lcs[j], cur_lcs[-1]))
                prev_lcs = cur_lcs
            if prev_lcs[-1] < common_n:
                ops.append({"op": "move"})
    # a caption look compares as the profile keeps it, so an older record's empty keys and a change to this
    # video's key words alone are no change to learn from
    look = lambda st: {**st, "caption_style": kept_look(st["caption_style"], st.get("size"))} if "caption_style" in st else st
    before, after = look(before), look(after)
    ops += [{"op": "set", "field": f, "from": before.get(f), "to": after.get(f)}
            for f in (*FIELDS, "music", *(t for t in TASTE if t in before)) if before.get(f) != after.get(f)
            and not (f == "focus" and "reframe" in before and before.get("reframe") != after.get("reframe"))  # one choice, counted once
            and not (f == "reframe" and before.get("fit") != after.get("fit") and after.get("reframe") is None)]
    if titles := _restyled(before, after):
        ops.append({"op": "set", "field": "title_style", "from": titles[0], "to": titles[1]})
    ops += [{"op": "spell", "s": x["t"], "from": x["was"], "to": x["w"]} for x in fixes]
    cost = {"words": words, "settings": sum(o["op"] == "set" for o in ops), "spellings": len(fixes),
            "clips": sum(o["op"] in ("in", "out", "retime", "move") for o in ops)}
    cost["total"] = sum(cost.values())
    secs = lambda st: round(sum(e - s for s, e in st["cuts"]), 1) if st.get("cuts") is not None else None
    return {"ops": ops, "cost": cost, "seconds": {"before": secs(before), "after": secs(after)}}


def say(op: dict) -> str:
    at = f" (at {edit.fmt(op['s'])} s)" if op.get("s") is not None else ""
    match op["op"]:
        case "drop":
            return f'dropped "{op["text"]}"{at}'
        case "add":
            return f'added "{op["text"]}"{at}'
        case "trim":
            return f'cut "{op["words"]}" from "{op["sentence"]}"{at}'
        case "extend":
            return f'brought back "{op["words"]}" in "{op["sentence"]}"{at}'
        case "reorder":
            return "changed the order of the passages"
        case "out" | "in" if op["kind"] == "muted":
            return f'{"muted" if op["op"] == "in" else "unmuted"} "{op["what"]}"'
        case "out" | "in":
            kind = {"clips": "the clip", "sound": "the sound", "text": "the text", "transitions": "the transition"}[op["kind"]]
            return f'{"took out" if op["op"] == "out" else "put in"} {kind} "{op["what"]}"'
        case "retime":
            return f'changed the clip "{op["from"]}" to "{op["to"]}"'
        case "move":
            return "changed the order of the clips"
        case "spell":
            return f'corrected the caption word "{op["from"]}" to "{op["to"]}"{at}'
        case _:
            f = op["field"]
            return f"{LABEL[f]}: {show(f, op['from'])} -> {show(f, op['to'])}"


def spelling(idx: edit.Index, k: int, word: str) -> str | None:
    """The name a caption fix spells, with the capitalized words next to it ("Lynne" after "Gillian"
    gives "Gillian Lynne"), or None for a fix that is not a name."""
    word = word.strip(".,!?;:\"'")
    if not any(c.isupper() or c.isdigit() for c in word):
        return None
    name = lambda j: (0 < j < len(idx.words) and idx.words[j]["w"][:1].isupper()
                      and edit.tokens(idx.words[j]["w"]) and not idx.words[j - 1]["w"].endswith((".", "?", "!")))
    parts = [word]
    if name(k - 1):
        parts.insert(0, idx.words[k - 1]["w"].strip(".,!?;:\"'"))
    if name(k + 1):
        parts.append(idx.words[k + 1]["w"].strip(".,!?;:\"'"))
    return " ".join(parts)


def proposals(idx: edit.Index | None, ops: list[dict], purpose: str | None, fixes: list[dict], note: str,
              kept: float | None = None, *, after: dict | None = None, seconds: dict | None = None,
              output: str | None = None, source: str | None = None, instruction: str = "") -> list[dict]:
    """What the user may want remembered from one review: settings they changed, the length of their version,
    names they spelled, their note, and concrete revision or reference-cut examples."""
    out, at = [], where(purpose)
    for op in (o for o in ops if o["op"] == "set"):
        f, v = op["field"], op["to"]
        if f == "caption_style":
            v = kept_look(v)
            if v == kept_look(op["from"]):
                continue
        if f == "title_style":
            v = {**(defaults(purpose).get(f) or {}), **v}
        if f in (*DEFAULTABLE, "title_style"):
            out.append({"kind": "defaults", "field": f, "value": v, "purpose": purpose,
                        "label": f"Use {LABEL[f]} {show(f, v)} by default for {at}"})
        elif f == "music" and v is not None:
            out.append({"kind": "defaults", "field": f, "value": v, "purpose": purpose,
                        "label": f"Keep music {v:g} dB under the voices by default for {at}"})
        elif f == "reframe" and v:
            out.append({"kind": "defaults", "field": f, "value": v, "purpose": purpose,
                        "label": f"{'Let crops follow the subject' if v == 'follow' else 'Keep crops still'} by default for {at}"})
        elif f == "duck" and v is not None:
            out.append({"kind": "defaults", "field": f, "value": bool(v), "purpose": purpose,
                        "label": f"{'Let the music come up between the voices' if v else 'Keep the music down between the voices'} by default for {at}"})
        elif f == "music_fade" and v:
            out.append({"kind": "defaults", "field": f, "value": v, "purpose": purpose,
                        "label": f"Fade the music out over {v:g} s by default for {at}"})
        elif f == "snap" and v:
            out.append({"kind": "defaults", "field": f, "value": v, "purpose": purpose,
                        "label": f"Snap cuts to the {v} of the music by default for {at}"})
        elif f == "end_card" and bool(v) != bool(op["from"]):
            out.append({"kind": "defaults", "field": "card", "value": bool(v), "purpose": purpose,
                        "label": f"{'Close on an end card' if v else 'Leave out the end card'} by default for {at}"})
    if kept:
        out.append({"kind": "defaults", "field": "length", "value": round(kept, 1), "purpose": purpose,
                    "label": f"Aim for about {kept:.0f} s for {at}"})
    for x in fixes:
        term = x["term"] if "term" in x else (spelling(idx, x["k"], x["w"]) if idx else None)
        if term:
            out.append({"kind": "glossary", "term": term, "was": x["was"], "label": f'Spell "{term}" this way in every video'})
    rev = revision_digest(ops, seconds, instruction or note)
    if note and (not rev or instruction):
        out.append({"kind": "rules", "text": note, "purpose": purpose, "from": "note", "label": f'Remember your note: "{note}"'})
    if rev:
        has_why = bool(rev.get("instruction"))
        lbl = (f'Remember this revision for {at}: "{rev["instruction"]}"' if has_why
               else f"Remember what you changed here as an example for {at}")
        # Explicit "Note for next time" is intended to transfer across videos; one-off chat requests stay opt-in.
        out.append({"kind": "examples", "example_kind": "revision", "purpose": purpose, "source": source,
                    "output": output, **rev, "default_checked": bool(note and not instruction), "label": lbl})
    if after:
        dig = cut_digest(idx, after)
        already = bool(output and reference_for(output))
        if not already and (dig.get("script") or dig.get("summary")):
            st = after.get("settings") or after
            dur = round(kept, 1) if kept else (round(after["timeline"]["duration"], 1) if after.get("timeline") else None)
            out.append({"kind": "examples", "example_kind": "cut", "purpose": purpose, "source": source,
                        "output": output, "name": Path(output).name if output else None, "duration": dur,
                        "size": st.get("size"), "captions": st.get("captions"), "caption_file": st.get("caption_file"),
                        "end_card": st.get("end_card") or [], "pinned": True, "note": note or "", "digest": dig, "default_checked": False,
                        "label": f"Use this clip as a reference cut for {at}"})
    q = None if (note or instruction) else ask(purpose, ops)
    return out + ([q] if q else [])


def log(entry: dict) -> dict:
    with locked():
        path = data_dir() / "edits.jsonl"
        last_id = 0
        if path.exists():
            for line in path.read_text().splitlines():
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                    eid = str(row.get("id") or "") if isinstance(row, dict) else ""
                    if eid.startswith("e") and eid[1:].isdigit():
                        last_id = max(last_id, int(eid[1:]))
                except ValueError:
                    continue
        out = str(Path(entry["output"]).expanduser().resolve()) if entry.get("output") else entry.get("output")
        entry = {"id": f"e{last_id + 1}", "time": time.strftime("%Y-%m-%d %H:%M:%S"), "t": round(time.time(), 3), **entry,
                 **({"output": out} if out is not None else {})}
        with path.open("a") as f:
            f.write(json.dumps(entry) + "\n")
    return entry


def log_proposal_rejection(output: str, source: str | None, purpose: str | None,
                           instruction: str, summary: str) -> dict:
    """Record a finished proposal the user chose not to use ('Keep my draft')."""
    return log({"kind": "proposal_rejected", "output": str(Path(output).expanduser().resolve()),
                "source": source, "purpose": purpose, "instruction": " ".join(str(instruction or "").split()),
                "summary": " ".join(str(summary or "").split()), "ops": [], "cost": None, "note": "", "proposals": []})


def log_chat_edit(output: str, source: str | None, purpose: str | None, before: dict, after: dict,
                  ops: list[dict], chat_cost: dict, seconds: dict, instruction: str, props: list[dict]) -> dict:
    """Record a direct Assistant chat edit on a saved clip without polluting manual edit-cost history."""
    return log({"kind": "chat_edit", "output": str(Path(output).expanduser().resolve()),
                "source": source, "purpose": purpose, "before": before, "after": after,
                "ops": ops, "cost": None, "chat_cost": chat_cost, "seconds": seconds,
                "instruction": " ".join(str(instruction or "").split()), "outcome": "applied",
                "note": "", "proposals": props})


def log_revision(output, source: str | None, before: dict, after: dict) -> dict | None:
    """Note the settings an edit from chat changed on a finished movie: the same change in another video makes a
    suggestion. A new shape is another delivery, so how it frames the picture says nothing about taste."""
    reshaped = before.get("size") != after.get("size")
    ops = [o for o in changes(None, before, after, [])["ops"] if o["op"] == "set" and _choices(o, before)
           and not (reshaped and o["field"] in ("size", "fit", "reframe"))]
    if not ops:
        return None
    return log({"kind": "revision", "output": output, "source": source, "purpose": after.get("purpose"), "ops": ops,
                "before": {k: before.get(k) for k in ("size", *(o["field"] for o in ops))}})


def edits(output=None, *, include_rejected: bool = False, include_chat: bool = False, include_revisions: bool = False) -> list[dict]:
    path = data_dir() / "edits.jsonl"
    if not path.exists():
        return []
    with locked():
        rows = []
        if path.exists():
            for line in path.read_text().splitlines():
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                    if isinstance(row, dict):
                        rows.append(row)
                except ValueError:
                    continue
    skip = set()
    if not include_rejected:
        skip.add("proposal_rejected")
    if not include_chat:
        skip.add("chat_edit")
    if not include_revisions:
        skip.add("revision")
    if skip:
        rows = [e for e in rows if e.get("kind", "review") not in skip]
    if output is None:
        return rows
    target = str(Path(output).expanduser().resolve())
    return [e for e in rows if e.get("output") and str(Path(e["output"]).expanduser().resolve()) == target]


def proposal_stats(purpose: str | None = None) -> dict:
    """Count accepted and discarded proposals (optionally filtered to a purpose group)."""
    rows = [e for e in edits(include_rejected=True)
            if not purpose or (e.get("purpose") and related(purpose, e["purpose"]) > 0)]
    accepted = sum(1 for e in rows if e.get("outcome") == "accepted")
    rejected = sum(1 for e in rows if e.get("kind") == "proposal_rejected")
    return {"accepted": accepted, "rejected": rejected, "total": accepted + rejected}


def _effective_ops(e: dict) -> list[dict]:
    base = list(e.get("ops") or [])
    prop = list(e.get("proposal_ops") or [])
    if not prop:
        return base
    out = list(base)
    for p in prop:
        inv = "add" if p.get("op") == "drop" else "drop" if p.get("op") == "add" else None
        if inv:
            hit = next((i for i, o in enumerate(out)
                        if o.get("op") == inv and o.get("s") == p.get("s") and o.get("text") == p.get("text")), None)
            if hit is not None:
                out.pop(hit)
                continue
        out.append(p)
    return out


def opening_reviews(rows):
    """One latest decision per source. Restoring an opening withdraws that video's support."""
    openings = {}
    for e in rows:
        src = e.get("source") or e.get("output")
        cuts = (e.get("before") or {}).get("cuts") or []
        if not src or not cuts or e.get("kind") == "proposal_rejected":
            continue
        start = cuts[0][0]
        for op in _effective_ops(e):
            if op.get("s") is None:
                continue
            if op["op"] == "drop" and abs(op["s"] - start) <= 1.5:
                # A direct chat render has no reviewer decision. Its request still informs semantic review.
                if e.get("kind") != "chat_edit":
                    openings[src] = e["id"]
            elif op["op"] == "add" and op["s"] <= start + 1.5:
                openings.pop(src, None)
    return list(openings.values())


def _choices(op: dict, before: dict) -> list[tuple]:
    """What a changed setting chose, as (name, value, value before the review). Each key of a caption look is a choice
    of its own, since two videos rarely share a whole look."""
    field, value = op["field"], op["to"]
    if field == "caption_style":
        was, now, first = (kept_look(v, before.get("size")) or {} for v in (op.get("from"), value, before.get(field)))
        return [(f"{field}.{k}", now.get(k), first.get(k)) for k in {**was, **now} if now.get(k) != was.get(k)]
    if field == "title_style":
        return [(f"{field}.{k}", v, (op.get("from") or {}).get(k)) for k, v in value.items()]
    if field == "end_card":
        return [("card", bool(value), bool(before["end_card"]) if "end_card" in before else None)]
    if field not in (*DEFAULTABLE, "music", "reframe", "duck", "snap") or (
            field == "music" and op.get("from") is None):  # music the user just added plays at framx's own level
        return []
    return [(field, value, None if value is None else before.get(field))]


def _close(a, b, near=0) -> bool:
    if isinstance(a, str) and isinstance(b, str):
        return a.lower() == b.lower()  # a colour may be written either way
    return a == b or type(a) in (int, float) and type(b) in (int, float) and abs(a - b) <= near + 1e-9


def suggestions(*, include_dismissed=False, rows=None) -> list[dict]:
    """Use the last explicit decision per source and setting, never one vote per save. Reviews of videos with no
    purpose add up to a suggestion for every clip."""
    prof = profile()
    dismissed = set(prof["dismissed"])
    if rows is None:
        rows = edits(include_rejected=True, include_chat=True, include_revisions=True)
    from_chat = {e["id"] for e in rows if e.get("kind") == "revision"}
    sources = {e["id"]: e.get("source") or e.get("output") for e in rows if e.get("kind") != "proposal_rejected"}
    groups: dict[tuple, list[dict]] = {}
    for e in rows:
        groups.setdefault(_group_key(e.get("purpose")), []).append(e)
    out = []
    for group_rows in groups.values():
        purpose = group_rows[-1].get("purpose")
        group_name = where(purpose)
        current = defaults(purpose)
        rules = [r for r in rules_for(purpose, sources)[0] if purpose or not r.get("purpose")]

        def offer(key, kind, label, reason, evidence, **extra):
            if key in dismissed and not include_dismissed:
                return
            item = dict(key=key, group=group_name, purpose=purpose, kind=kind, label=label,
                        evidence=reason, reviews=evidence, dismissed=key in dismissed, **extra)
            item["version"] = memory_version(item)
            out.append(item)

        settings, lengths, discarded = {}, {}, {}
        for e in group_rows:
            eid = e["id"]
            if e.get("kind") == "proposal_rejected":
                if e.get("output"):
                    discarded[e["output"]] = eid
                continue
            src = sources.get(eid)
            if not src:
                continue
            before = e.get("before") or {}
            ops = _effective_ops(e)
            for name, value, first in (c for op in ops if op.get("op") == "set" for c in _choices(op, before)):
                votes = settings.setdefault(name, {})
                votes.pop(src, None)
                if value != first:
                    votes[src] = (value, eid)

            sec = e.get("final_seconds") or e.get("seconds") or {}
            prior, final = sec.get("before"), sec.get("after")
            if prior and final and prior > 0 and final > 0:
                if final <= 0.8 * prior:
                    lengths[src] = (final, eid)
                elif final > prior:
                    lengths.pop(src, None)

        for name, votes in settings.items():
            field, _, key = name.partition(".")
            near, picks, look = NEAR.get(name, 0), list(votes.values()), kept_look(current.get(field)) if key else None
            if len(picks) < 2 or field == "size" and not purpose:  # the shape, like the length, depends on where a clip goes
                continue
            value = max((v for v, _ in reversed(picks)), key=lambda v: sum(_close(v, w, near) for w, _ in picks))
            ids = [eid for v, eid in picks if _close(v, value, near)]
            existing = look if key else current.get(field)
            if len(ids) < 2 or 2 * len(ids) <= len(picks) or _close(value, (look or {}).get(key) if key else existing, near):
                continue
            keep_as = kept_look({**(look or {}), key: value}) if key else value
            label = display_defaults({"defaults": [{"id": "", "field": field, "value": keep_as}]})[0]["text"]
            share = f"{len(ids)} of {count(len(picks), 'video')}"
            reason = (f"Chosen after the first version in {share} where this setting changed" if from_chat & set(ids)
                      else f"Chosen in {share} where you changed this setting")
            if existing is not None:
                reason += f". Replaces {show(field, existing)}"
            prefix = f"setting:{group_name}:{name}:"
            hidden = next((k for k in dismissed if k.startswith(prefix) and _close(json.loads(k[len(prefix):]), value, near)), None)
            offer(hidden or prefix + json.dumps(value), "default", label, reason, ids, choice=[name, value, share],
                  item=dict(kind="defaults", field=field, value=keep_as, purpose=purpose))

        openings = opening_reviews(group_rows)
        paused = any(r.get("paused") and rule_key(r["text"]) == rule_key(OPENING_RULE)
                     and _same_group(r.get("purpose"), purpose) for r in prof["rules"])
        if len(openings) >= 2 and not paused and not any(OPENING_WORDS.search(r["text"]) for r in rules):
            key = _dismissed_opening(dismissed, purpose) or f"opening_drop:{group_name}"
            offer(key, "rule", OPENING_RULE,
                  f"You removed the first line in {count(len(openings), 'video')}", openings,
                  item=dict(kind="rules", text=OPENING_RULE, purpose=purpose))

        said = any(d["field"] == "length" and d.get("from") == "answer" and
                   (not d.get("purpose") or _same_group(purpose, d["purpose"])) for d in prof["defaults"])
        if purpose and len(lengths) >= 2 and not said:
            med = max(1, round(statistics.median(v for v, _ in lengths.values())))
            offer(f"length_short:{group_name}", "length", f"Aim for about {med} s",
                  f"You shortened {count(len(lengths), 'video')} by 20% or more",
                  [eid for _, eid in lengths.values()], seconds=med)

        if purpose and len(discarded) >= 2:
            offer(f"proposal_reject:{group_name}", "notice", f"Revisit the brief for {group_name}",
                  f"You discarded proposals on {count(len(discarded), 'clip')}", list(discarded.values()))
    return out


def repeated(purpose: str | None = None, *, everywhere=False, reviews=None) -> list[dict]:
    """What two or more videos were changed to and the user has not kept, as `remember` takes it: for clips like this
    purpose or everywhere, or only what one of these reviews supports. learn_rules covers the openings of a purpose."""
    out, seen, own, wide = {}, set(), defaults(purpose), defaults()
    for s in sorted(suggestions(), key=lambda s: -related(purpose, s["purpose"])):
        if s["kind"] not in ("default", "rule") or s["kind"] == "rule" and s["purpose"] or not (
                everywhere or _fits_default(purpose, s)) or reviews is not None and not set(reviews) & set(s["reviews"]):
            continue
        name, value, share = s.get("choice") or ("rule", s["item"]["text"], count(len(s["reviews"]), "video"))
        field, _, key = name.partition(".")
        # for one purpose, the closest choice or kept default speaks alone
        if not everywhere and (name in seen or not s["purpose"] and own.get(field) != wide.get(field)):
            continue
        seen.add(name)
        found = out.setdefault(s["group"], {**({"purpose": s["purpose"]} if s["purpose"] else {}), "chosen_in": {}})
        found["chosen_in"][name] = share
        if name == "rule":
            found["rule"] = value
            continue
        kept = found.setdefault("settings", {})
        if key:  # together the chosen keys change the look that applies now
            look = kept[field] if field in kept else defaults(s["purpose"]).get(field)
            value = kept_look({**(look or {}), key: value})
        kept[field] = value
    return list(out.values())


def repeated_text(found: list[dict], start: str) -> str:
    return "\n".join([start + " ask once, in one short question, whether to keep it. Yes: call remember with the same purpose, "
                      "settings and rule, and confirmed=true. No: dismiss it with app on the page memory/suggestions.",
                      *("- " + json.dumps(x, ensure_ascii=False) for x in found)])


def decide_suggestion(key: str, version: str, action: str):
    """Recompute under the profile lock. Never trust a proposed preference sent by a browser."""
    with locked():
        item = next((s for s in suggestions(include_dismissed=True) if s["key"] == key), None)
        if not item or item["version"] != version:
            raise ValueError("This suggestion changed. Refresh Memory to see the latest reviews.")
        if action == "restore" and item["dismissed"]:
            prof = profile()
            prof["dismissed"].remove(key)
            _write(data_dir() / "profile.json", prof)
        elif action == "dismiss" and not item["dismissed"]:
            dismiss(key)
        elif action == "keep" and not item["dismissed"] and item["kind"] != "notice":
            if item["kind"] == "length":
                answer(item["purpose"], None, seconds=item["seconds"], support=item["reviews"])
            else:
                keep([{**item["item"], "from": "suggestion", "support": item["reviews"]}])
        else:
            raise ValueError("Choose an available suggestion action.")


def count(n: int, what: str) -> str:
    return f"{n} {what}{'' if n == 1 else 's'}"


def pending_feedback(video=None, purpose: str | None = None) -> tuple[str, dict | None, list[str]]:
    """Read the summary, pending platform question and IDs to mark seen after delivery."""
    output = video
    seen = set(_read("seen.json", []))
    if output is not None:
        out = str(Path(output).expanduser().resolve())
        all_for = edits(out, include_rejected=True, include_chat=True)
        new = [e for e in all_for if e["id"] not in seen]
        if not new:
            n = len(all_for)
            return (f"no new review of {Path(out).name}" + (f" ({n} seen before)" if n else "")
                    + ": the user saves changes in the framx app, which review opens"), None, []
    else:
        all_for = [e for e in edits(include_rejected=True, include_chat=True)
                   if not purpose or (e.get("purpose") and related(purpose, e["purpose"]) > 0)]
        new = [e for e in all_for if e["id"] not in seen]
        if not new:
            return "no new reviews" + (f" for {where(purpose)}" if purpose else ""), None, []
    kept = {}
    for kind in ("defaults", "rules", "glossary", "examples"):
        for item in profile()[kind]:
            kept.setdefault(item.get("edit"), []).append(f"[{item['id']}] {describe(item)}")
    lines = []
    for e in new:
        name = Path(e["output"]).name
        if e.get("kind") == "proposal_rejected":
            lines.append(f"discarded proposal {e['id']} on {name}, {e['time']}"
                         + (f" (purpose: {e['purpose']})" if e.get("purpose") else "") + ":")
            if e.get("instruction"):
                lines.append(f'- user asked: "{e["instruction"]}"')
            if e.get("summary"):
                lines.append(f'- agent proposed: "{e["summary"]}" (user kept their own draft)')
            continue
        label_kind = "assistant edit" if e.get("kind") == "chat_edit" else "review"
        lines.append(f"{label_kind} {e['id']} of {name}, saved {e['time']}"
                     + (f" (purpose: {e['purpose']})" if e.get("purpose") else "") + ":")
        if e.get("instruction"):
            lines.append(f'- user asked the assistant: "{e["instruction"]}"'
                         + (f" ({e['outcome']})" if e.get("outcome") else ""))
        if e.get("proposal_summary"):
            lines.append(f'- accepted proposal: "{e["proposal_summary"]}"')
        if e.get("outside"):
            lines.append(f"- this save replaced the changes made outside framx ({'; '.join(e['outside'])}), which are not in "
                         "the new render: make them again and adopt it, or put them in the timeline")
        sec = e.get("final_seconds") or e.get("seconds")
        if sec and sec.get("before") is not None and sec.get("after") is not None:
            lines.append(f"- the clip played {sec['before']:g} s of speech; the user's version plays "
                         f"{sec['after']:g} s")
        lines += [f"- {say(op)}" for op in e["ops"]] or ([] if e.get("proposal_ops") else ["- no changes"])
        if e.get("proposal_ops"):
            lines += [f"- (from accepted proposal) {say(op)}" for op in e["proposal_ops"]]
        c = e.get("cost") or {}
        if c:
            lines.append(f"edit cost {c['total']}: {count(c['words'], 'word')} of speech, "
                         f"{count(c['settings'], 'setting')}, {count(c['spellings'], 'caption word')}"
                         + (f", {count(c['clips'], 'clip, sound or text change')}" if c.get("clips") else ""))
        if e.get("note"):
            lines.append(f'the user\'s note: "{e["note"]}"')
        if kept.get(e["id"]):
            lines.append("kept as preferences: " + "; ".join(kept[e["id"]]))
    reviews_only = [e for e in new if e.get("kind", "review") != "proposal_rejected"]
    last_entry = reviews_only[-1] if reviews_only else new[-1]
    last, eff_purpose = last_entry["id"], last_entry.get("purpose") or purpose
    sources = edit_sources()
    rules, tentative = rules_for(eff_purpose, sources)
    pending_ask = None
    if reviews_only:
        q = ask(eff_purpose, [o for e in reviews_only for o in _effective_ops(e)])
        if q and not any(p.get("kind") == "ask" for e in reviews_only for p in e.get("proposals", [])):  # the app asked already
            pending_ask = {"ask": q, "review": last, "purpose": eff_purpose}
            if q["content"]:
                lines.append(f"The user has not said yet what {where(eff_purpose)} should keep. Ask them in one short question, offering "
                             "your clearest reading of these changes as a suggestion, and remember their answer with confirmed=true "
                             f"and review={last} (replaces=[the tentative rule's id] if they take one). One sentence from the user "
                             "teaches more than many reviews.")
            if q["length"]:
                lines.append(f"Ask too how long {where(eff_purpose)} should be" + (f" (the clips they kept run about {q['kept']:g} s)"
                             if q["kept"] else "") + " and pass the answer to remember as seconds with the same purpose.")
        if again := repeated(everywhere=True, reviews=[e["id"] for e in reviews_only]):
            lines.append(repeated_text(again, "Two or more videos have now been changed to this. Please"))
        target_name = Path(last_entry["output"]).name
        lines.append(f"{target_name} is now the user's version."
                     + (" Use learn_rules with each reviewed purpose and "
                        "save=true to detect repeatable edits. For other reusable content, tone or pacing choices, "
                        "pass rule and the supporting reviews to learn_rules. Reuse tentative wording where it fits. "
                        "Two different source videos activate an inference. Skip one-offs and conflicts."
                        if any(e.get("purpose") for e in reviews_only) else "")
                     + " Use remember with confirmed=true only for explicit user decisions.")
    else:
        lines.append("Only discarded proposals were logged since the last feedback check; the user kept their previous draft. "
                     "Review what they rejected above before proposing similar edits.")
    if tentative:
        lines.append(f"tentative rules for {where(eff_purpose)}:")
        lines += [f"- [{r['id']}] {r['text']} (seen in {Path(sources.get(r['support'][0]) or '?').name})" if r.get("support")
                  else f"- [{r['id']}] {r['text']}" for r in tentative[:10]]
    if rules:
        lines.append(f"rules for {where(eff_purpose)}: " + "; ".join(f"[{r['id']}] {r['text']}" for r in rules[:RULES_SHOWN * 2]))
        if eff_purpose and len(rules) > RULES_SHOWN:
            lines.append(f"there are {len(rules)} rules for {where(eff_purpose)}, more than {RULES_SHOWN}: merge those that "
                         "overlap with remember and replaces, keeping what they say")
    return "\n".join(lines), pending_ask, [e["id"] for e in new]


def mark_seen(ids):
    if ids:
        with locked():
            cur_seen = set(_read("seen.json", []))
            _write(data_dir() / "seen.json", sorted(cur_seen.union(ids)))


def feedback_with_ask(output=None, purpose: str | None = None) -> tuple[str, dict | None]:
    text, pending, ids = pending_feedback(output, purpose)
    mark_seen(ids)
    return text, pending


def feedback_text(output=None, purpose: str | None = None) -> str:
    """Unseen reviews (for one rendered video, or across recent videos for a purpose); marks them seen."""
    return feedback_with_ask(output, purpose)[0]
