"""What the user changed in review, and what vidx learned from it. Standard library only.

Everything stays on this Mac, in VIDX_DATA (default ~/Library/Application Support/vidx):
- edits.jsonl: one saved review per line, with the settings before and after, the changes and their cost;
- profile.json: what the user chose to keep: setting defaults, spellings and rules.

Purposes group by platform (LinkedIn, TikTok, YouTube Shorts and so on), so "LinkedIn reel for managers" and
"LinkedIn post for team leads" share what was learned and "TikTok post" never borrows from "LinkedIn post".
A rule the agent infers from one review stays tentative until a review of another video supports it, or the
user asks outright to remember it; a planner sees at most five rules per platform.

The cost follows PRELUDE (Gao et al., NeurIPS 2024), which measures how much a user has to edit an
agent's output: here the word-level edit distance between the speech the two versions play, plus one
per changed setting, per corrected caption word, and per clip, sound or text put in, taken out or retimed.
"""
import fcntl
import json
import os
import re
import statistics
import time
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from . import edit

_INITIAL_DATA = Path(os.environ.get("VIDX_DATA") or Path.home() / "Library" / "Application Support" / "vidx")
DATA = _INITIAL_DATA


def data_dir() -> Path:
    """Where preferences, reviews, runs and app settings live (reads VIDX_DATA unless DATA was overridden)."""
    if DATA != _INITIAL_DATA:
        return Path(DATA)
    return Path(os.environ.get("VIDX_DATA") or Path.home() / "Library" / "Application Support" / "vidx")
FIELDS = ("size", "fit", "focus", "captions", "end_card", "length")
TASTE = ("caption_style", "reframe", "duck", "music_fade")  # recorded since these were learned
DEFAULTABLE = ("size", "fit", "captions", "caption_style")  # render takes these from the profile when the agent leaves them out
TYPED = (*DEFAULTABLE, "card", "music", "reframe", "duck", "music_fade", "length")  # card and length guide the agent; render caps the length and
#                                                     sets music that gives no level this far under the voices
LABEL = {"size": "size", "fit": "fit", "focus": "crop focus", "captions": "captions", "end_card": "end card",
         "length": "length", "card": "end card", "music": "music", "caption_style": "caption look",
         "reframe": "crop", "duck": "music between the voices", "music_fade": "music fade out"}
PLATFORMS = (("YouTube Shorts", r"\byoutube shorts?\b"), ("YouTube", r"\byoutube\b"), ("TikTok", r"\btik ?tok\b"),
             ("LinkedIn", r"\blinked ?in\b"), ("Instagram", r"\binstagram\b|\binsta\b"),
             ("X", r"\btwitter\b|\bx (?:post|thread|video)\b"), ("Facebook", r"\bfacebook\b"))
FILLER = {"for", "our", "my", "the", "a", "an", "about", "on", "to", "of", "and", "with"}
RULES_SHOWN = 5   # rules per platform a planner sees
LENGTHS_KEPT = 7  # length observations kept per platform


@contextmanager
def locked():
    d = data_dir()
    d.mkdir(parents=True, exist_ok=True)
    with open(d / ".lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def _write(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, indent=1))
    tmp.replace(path)


def _read(name: str, empty):
    path = data_dir() / name
    return json.loads(path.read_text()) if path.exists() else empty


def show(field: str, v) -> str:
    if v is None or v == []:
        return "none"
    if field == "captions":
        return "on" if v else "off"
    if field == "fit":
        return {"pad": "bars", "blur": "blurred fill"}.get(v, "crop")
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
        size = v.get("size")
        return ", ".join(([f"{'small' if size < 0.045 else 'large' if size > 0.06 else 'medium'} ({size:g} of the height)"] if size else [])
                         + ([f"bottom at {v['position']:g}"] if v.get("position") else []) + (["on a box"] if v.get("background") else [])) or "standard"
    if field == "reframe":
        return "follows the subject" if v == "follow" else "stays still"
    if field == "duck":
        return "comes up" if v else "stays down"
    if field == "music_fade":
        return f"over {v:g} s"
    return str(v)


# --- the profile ---

def profile() -> dict:
    d = _read("profile.json", {})
    return {"defaults": d.get("defaults", []), "rules": d.get("rules", []), "glossary": d.get("glossary", []),
            "next": d.get("next", 1)}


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


def related(a: str | None, b: str | None) -> float:
    """How much two purposes share, from 0 to 1. Purposes on the same platform are related (more so when they
    also share the audience), on different platforms never; without a platform, by shared keywords."""
    if not a or not b:
        return 0.0
    (pa, wa), (pb, wb) = group(a), group(b)
    share = len(wa & wb) / len(wa | wb) if wa and wb else 0.0
    if pa and pb:
        return 0.6 + 0.4 * share if pa == pb else 0.0
    return share if not (pa or pb) else 0.25 * share


def defaults(purpose: str | None = None) -> dict:
    """Per typed setting, the kept default that fits this purpose: one kept for a related purpose, or for none;
    the most related first, then the newest. The length is the median the user kept for the closest group."""
    out, prof = {}, profile()["defaults"]
    fits = lambda d: not purpose or not d.get("purpose") or related(purpose, d["purpose"]) > 0
    for field in TYPED[:-1]:  # all but the length
        cands = [d for d in prof if d["field"] == field and fits(d)]
        if cands:
            out[field] = max(cands, key=lambda d: (related(purpose, d.get("purpose")), int(d["id"][1:])))["value"]
    lengths = [d for d in prof if d["field"] == "length" and fits(d)]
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
    prof = profile()["defaults"]
    if any(d["field"] == "length" and d.get("from") == "answer" and related(purpose, d.get("purpose")) > 0 for d in prof):
        return got, 0
    best = max(related(purpose, d.get("purpose")) for d in prof if d["field"] == "length")
    n = sum(1 for d in prof if d["field"] == "length" and related(purpose, d.get("purpose")) >= min(best, 0.6))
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
    item = {"id": f"{kind[0]}{prof['next']}", **item, "time": time.strftime("%Y-%m-%d %H:%M")}
    prof["next"] += 1
    prof[kind].append(item)
    return item


def keep(items: list[dict]) -> list[dict]:
    """Add proposals the user accepted (or a rule the agent confirmed with the user) to the profile."""
    kept = []
    with locked():
        prof = profile()
        for it in items:
            base = {k: it[k] for k in ("purpose", "edit", "from") if it.get(k)}
            if it["kind"] == "defaults" and it["field"] == "length":
                same = [d for d in prof["defaults"] if d["field"] == "length" and d.get("from") != "answer"
                        and group(d.get("purpose"))[0] == group(it.get("purpose"))[0]]
                drop = {d["id"] for d in same[:max(0, len(same) - LENGTHS_KEPT + 1)]}
                prof["defaults"] = [d for d in prof["defaults"] if d["id"] not in drop]
                kept.append(_add(prof, "defaults", {"field": "length", "value": it["value"], **base}))
            elif it["kind"] == "defaults":
                prof["defaults"] = [d for d in prof["defaults"]
                                    if not (d["field"] == it["field"] and d.get("purpose") == it.get("purpose"))]
                kept.append(_add(prof, "defaults", {"field": it["field"], "value": it["value"], **base}))
            elif it["kind"] == "glossary" and all(g["term"] != it["term"] for g in prof["glossary"]):
                kept.append(_add(prof, "glossary", {"term": it["term"], "was": it.get("was"), **base}))
            elif it["kind"] == "rules" and all(r["text"] != it["text"] for r in prof["rules"]):
                kept.append(_add(prof, "rules", {"text": it["text"], **base, "support": [it["edit"]] if it.get("edit") else [],
                                                 "confirmed": True}))  # the user's own note
        _write(data_dir() / "profile.json", prof)
    return kept


def remember(text: str, purpose: str | None = None, review: str | None = None, replaces=(),
             confirmed: bool = False, origin: str = "agent") -> dict:
    """Store a rule. With review, the review it comes from; it counts as a rule once reviews of two different
    videos support it, or at once when confirmed (the user asked outright). replaces merges rules that say
    the same, or settles a conflict the user decided: their support carries over."""
    text = " ".join(text.split())
    if not text:
        raise ValueError("give the rule as one short sentence")
    sources = {e["id"]: e["source"] for e in edits()}
    if review and review not in sources:
        raise LookupError(f"no review {review}: feedback names the reviews, such as e3")
    with locked():
        prof = profile()
        old = [r for r in prof["rules"] if r["id"] in set(replaces)]
        missing = set(replaces) - {r["id"] for r in old}
        if missing:
            raise LookupError(f"no rule {', '.join(sorted(missing))}: profile lists the rule ids")
        same = next((r for r in prof["rules"] if r["text"] == text and r not in old), None)
        if same:
            old.append(same)
        support = sorted({e for r in old for e in r.get("support", [])} | ({review} if review else set()))
        confirmed = confirmed or any(r.get("confirmed", "support" not in r) for r in old)
        purpose = purpose or next((r.get("purpose") for r in old if r.get("purpose")), None)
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
        hit["confirmed"] = True
        _write(data_dir() / "profile.json", prof)
    return hit


def videos_behind(rule: dict, sources: dict) -> int:
    return len({sources.get(e, e) for e in rule.get("support", [])})


def active(rule: dict, sources: dict) -> bool:
    """A rule applies once the user confirmed it (rules from before evidence counting count as confirmed) or
    reviews of two different videos support it."""
    return rule.get("confirmed", "support" not in rule) or videos_behind(rule, sources) >= 2


def rules_for(purpose: str | None, sources: dict | None = None) -> tuple[list[dict], list[dict]]:
    """The rules that apply to this purpose, most supported first, and the tentative ones, newest first."""
    sources = sources if sources is not None else {e["id"]: e["source"] for e in edits()}
    mine = [r for r in profile()["rules"] if not purpose or not r.get("purpose") or related(purpose, r["purpose"]) > 0]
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
    content = not any(stated(r) and r.get("purpose") and related(purpose, r["purpose"]) > 0 for r in prof["rules"])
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


CHECKS = {  # what each typed default takes, for an agent that sets one
    "size": lambda v: v == "source" or bool(re.fullmatch(r"\d{2,5}x\d{2,5}", str(v))),
    "fit": lambda v: v in ("crop", "pad", "blur"), "captions": lambda v: isinstance(v, bool),
    "caption_style": lambda v: v is None or isinstance(v, dict), "card": lambda v: isinstance(v, bool),
    "music": lambda v: isinstance(v, (int, float)) and 0 <= v <= 40, "reframe": lambda v: v in ("follow", "still"),
    "duck": lambda v: isinstance(v, bool), "music_fade": lambda v: isinstance(v, (int, float)) and 0 <= v <= 30}


def set_defaults(purpose: str | None, settings: dict, review: str | None = None) -> list[dict]:
    """Keep typed defaults the user asked for through the agent, as the app keeps the ones they tick."""
    bad = [k for k in settings if k not in CHECKS or not CHECKS[k](settings[k])]
    if bad:
        raise ValueError(f"settings: {', '.join(bad)} not understood; give size (\"1080x1920\" or \"source\"), fit "
                         "(crop, pad, blur), captions, card, duck (true or false), caption_style ({size, position, "
                         "background}), music (dB under the voices), reframe (follow, still), music_fade (seconds)")
    return keep([{"kind": "defaults", "field": k, "value": v, "purpose": purpose, "from": "agent",
                  **({"edit": review} if review else {})} for k, v in settings.items()])


def answer(purpose: str, review: str | None, text: str = "", replaces=(), seconds: float | None = None) -> list[dict]:
    """Store the user's answer to a review's question: what clips for this purpose keep, and how long they run."""
    out = []
    if text.strip():
        out.append(remember(text, purpose, review, replaces, confirmed=True, origin="answer"))
    if seconds:
        if not 1 <= float(seconds) <= 3600:
            raise ValueError("give the length in seconds, such as 45")
        with locked():
            prof = profile()
            prof["defaults"] = [d for d in prof["defaults"] if not (d["field"] == "length" and d.get("from") == "answer"
                                                                   and group(d.get("purpose"))[0] == group(purpose)[0])]
            out.append(_add(prof, "defaults", {"field": "length", "value": round(float(seconds), 1), "purpose": purpose,
                                               "from": "answer", **({"edit": review} if review else {})}))
            _write(data_dir() / "profile.json", prof)
    return out


RATIO = {"1920x1080": "16:9", "1080x1920": "9:16", "1080x1350": "4:5", "1080x1080": "1:1"}


def display_defaults(prof: dict | None = None) -> list[dict]:
    """Typed defaults grouped by (platform group, field), formatted once in plain English."""
    prof = prof if prof is not None else profile()
    groups: dict[tuple[str, str], list[dict]] = {}
    for d in prof["defaults"]:
        groups.setdefault((where(d.get("purpose")), d["field"]), []).append(d)
    rows = []
    for (grp, field), xs in groups.items():
        x = xs[-1]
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
            text = "Fill the shape by cropping" if v == "crop" else f"Fill the shape with {show('fit', v)}"
        elif field == "size":
            text = f"Shape {RATIO[v]}, {v}" if v in RATIO else f"Shape {v}"
        elif field == "card":
            text = "Close on an end card" if v else "No end card"
        elif field == "music":
            text = f"Music {show('music', v)}"
        elif field == "caption_style":
            text = f"Caption look: {show('caption_style', v)}"
        elif field == "reframe":
            text = f"Crops {show('reframe', v)}"
        elif field == "duck":
            text = "Music comes up between the voices" if v else "Music stays down between the voices"
        elif field == "music_fade":
            text = f"Fade music out {show('music_fade', v)}"
        else:
            text = f"{LABEL.get(field, field)} {show(field, v)}"
        rows.append({"id": x["id"], "ids": [x["id"]], "field": field, "group": grp, "text": text, "sub": at})
    return rows


def describe(item: dict) -> str:
    if "field" in item:
        text = f"{LABEL[item['field']]} {show(item['field'], item['value'])}" + ("" if item["field"] == "length" else " by default")
    elif "term" in item:
        text = f'spell "{item["term"]}"'
    else:
        text = item["text"]
    purpose = item.get("purpose")
    return text if not purpose or text.endswith(purpose) else f"{text} (for {purpose})"


def forget(item_id: str) -> str:
    with locked():
        prof = profile()
        for kind in ("defaults", "rules", "glossary"):
            hit = [x for x in prof[kind] if x["id"] == item_id]
            if hit:
                prof[kind] = [x for x in prof[kind] if x["id"] != item_id]
                _write(data_dir() / "profile.json", prof)
                return f"forgot [{item_id}] {describe(hit[0])}"
    raise LookupError(f"no preference {item_id}: the profile lists the ids")


def profile_text(purpose: str | None = None) -> str:
    prof = profile()
    if not (prof["defaults"] or prof["rules"] or prof["glossary"]):
        from . import lessons
        warn = lessons.warning()
        return ("no preferences yet: they come from the user's reviews of rendered videos (review, then "
                "feedback) and from rules the user confirms (remember)") + (f"\n{warn}" if warn else "")
    lines, active_now = [], defaults(purpose)
    settings_kept = [d for d in prof["defaults"] if d["field"] in DEFAULTABLE]
    if settings_kept:
        lines.append("setting defaults (render uses them when you leave the setting out; passing it overrides):")
        for d in sorted(settings_kept, key=lambda d: -related(purpose, d.get("purpose"))):
            on = active_now.get(d["field"]) == d["value"]
            lines.append(f"- [{d['id']}] {describe(d)}" + ("" if on or not purpose else "  (not for this purpose)"))
    if "card" in active_now:
        lines.append(f"end card: {'close on a title card' if active_now['card'] else 'no end card'} for {where(purpose)}")
    if "music" in active_now:
        lines.append(f"music: {active_now['music']:g} dB under the voices for {where(purpose)}; render sets a music "
                     "track that gives no level there")
    if "reframe" in active_now:
        lines.append(f"crops {show('reframe', active_now['reframe'])} for {where(purpose)}; render applies it to clips "
                     "you give no focus")
    if "duck" in active_now or "music_fade" in active_now:
        bits = ([f"the music {show('duck', active_now['duck'])} between the voices"] if "duck" in active_now else []) \
            + ([f"fades out {show('music_fade', active_now['music_fade'])}"] if "music_fade" in active_now else [])
        lines.append(f"music: {' and '.join(bits)} for {where(purpose)}; render applies it to music tracks that do not say")
    from . import lessons
    warn = lessons.warning()
    if warn:
        lines.append(warn)
    note = length_note(purpose)
    if note:
        said = "the length the user asked for" if note[1] == 0 else \
            f"the median of {note[1]} reviewed clip{'' if note[1] == 1 else 's'}"
        lines.append(f"length: about {note[0]:g} s for {where(purpose)}, {said}. Plan to it; render refuses cuts over twice as long unless you "
                     "pass length because the user asked for a longer clip")
    sources = {e["id"]: e["source"] for e in edits()}
    rules, tentative = rules_for(purpose, sources)
    if rules:
        lines.append("rules the user's reviews and confirmations support" + (f", for {where(purpose)}" if purpose else "") + ":")
        lines += [f"- [{r['id']}] {describe(r)}" + ("  (the user's words: they come first)" if r.get("from") in ("answer", "note") else "")
                  for r in rules[:RULES_SHOWN if purpose else None]]
        if purpose and len(rules) > RULES_SHOWN:
            lines.append(f"({len(rules) - RULES_SHOWN} more for {where(purpose)} are left out: merge them with remember "
                         "and replaces when you next read feedback)")
    if tentative:
        lines.append(f"{len(tentative)} tentative rule{'' if len(tentative) == 1 else 's'} seen in one video's review "
                     "so far: not used for planning; feedback lists them")
    if prof["glossary"]:
        lines.append("spellings index_video enforces in every video: "
                     + ", ".join(f"[{g['id']}] {g['term']}" for g in prof["glossary"]))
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


def changes(idx: edit.Index | None, before: dict, after: dict, fixes: list[dict]) -> dict:
    """What one review changed, as typed operations, and its cost. Parts of one transcribed video are compared
    by their words; any other edit by its clips."""
    ops, words = [], 0
    if idx and before.get("cuts") and after.get("cuts"):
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
        listed = ("sound", "text", "transitions")
    else:
        listed = ("clips", "sound", "text", "transitions")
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
        if kind == "clips" and [v for v in x if v in y] != [v for v in y if v in x]:
            ops.append({"op": "move"})
    ops += [{"op": "set", "field": f, "from": before.get(f), "to": after.get(f)}
            for f in (*FIELDS, "music", *(t for t in TASTE if t in before)) if before.get(f) != after.get(f)
            and not (f == "focus" and "reframe" in before and before.get("reframe") != after.get("reframe"))]  # one choice, counted once
    ops += [{"op": "spell", "s": x["t"], "from": x["was"], "to": x["w"]} for x in fixes]
    cost = {"words": words, "settings": sum(o["op"] == "set" for o in ops), "spellings": len(fixes),
            "clips": sum(o["op"] in ("in", "out", "retime", "move") for o in ops)}
    cost["total"] = sum(cost.values())
    secs = lambda st: round(sum(e - s for s, e in st["cuts"]), 1) if st.get("cuts") else None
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


def proposals(idx: edit.Index, ops: list[dict], purpose: str | None, fixes: list[dict], note: str,
              kept: float | None = None) -> list[dict]:
    """What the user may want remembered from one review: settings they changed, the length of their version,
    names they spelled and their note. Content choices are left to the agent, which reads them through the
    feedback tool and words them as rules."""
    out, at = [], where(purpose)
    for op in (o for o in ops if o["op"] == "set"):
        f, v = op["field"], op["to"]
        if f in DEFAULTABLE:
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
        elif f == "end_card" and bool(v) != bool(op["from"]):
            out.append({"kind": "defaults", "field": "card", "value": bool(v), "purpose": purpose,
                        "label": f"{'Close on an end card' if v else 'Leave out the end card'} by default for {at}"})
    if kept:
        out.append({"kind": "defaults", "field": "length", "value": round(kept, 1), "purpose": purpose,
                    "label": f"Aim for about {kept:.0f} s for {at}"})
    for x in fixes:
        term = x["term"] if "term" in x else spelling(idx, x["k"], x["w"])
        if term:
            out.append({"kind": "glossary", "term": term, "was": x["was"], "label": f'Spell "{term}" this way in every video'})
    if note:
        out.append({"kind": "rules", "text": note, "purpose": purpose, "from": "note", "label": f'Remember your note: "{note}"'})
    q = None if note else ask(purpose, ops)
    return out + ([q] if q else [])


def log(entry: dict) -> dict:
    with locked():
        path = data_dir() / "edits.jsonl"
        n = sum(1 for _ in path.read_text().splitlines()) if path.exists() else 0
        entry = {"id": f"e{n + 1}", "time": time.strftime("%Y-%m-%d %H:%M:%S"), **entry}
        with path.open("a") as f:
            f.write(json.dumps(entry) + "\n")
    return entry


def edits(output=None) -> list[dict]:
    path = data_dir() / "edits.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []
    return [e for e in rows if output is None or e["output"] == str(output)]


def count(n: int, what: str) -> str:
    return f"{n} {what}{'' if n == 1 else 's'}"


def feedback_text(output) -> str:
    """The reviews of a rendered video the agent has not seen yet; marks them seen."""
    out = str(Path(output).expanduser().resolve())
    seen = set(_read("seen.json", []))
    new = [e for e in edits(out) if e["id"] not in seen]
    if not new:
        n = len(edits(out))
        return (f"no new review of {Path(out).name}" + (f" ({n} seen before)" if n else "")
                + ": the user saves changes in the vidx app, which review opens")
    kept = {}
    for kind in ("defaults", "rules", "glossary"):
        for item in profile()[kind]:
            kept.setdefault(item.get("edit"), []).append(f"[{item['id']}] {describe(item)}")
    lines = []
    for e in new:
        lines.append(f"review {e['id']} of {Path(out).name}, saved {e['time']}"
                     + (f" (purpose: {e['purpose']})" if e.get("purpose") else "") + ":")
        if e.get("seconds") and e["seconds"].get("before") is not None and e["seconds"].get("after") is not None:
            lines.append(f"- the clip played {e['seconds']['before']:g} s of speech; the user's version plays "
                         f"{e['seconds']['after']:g} s")
        lines += [f"- {say(op)}" for op in e["ops"]] or ["- no changes"]
        c = e["cost"]
        lines.append(f"edit cost {c['total']}: {count(c['words'], 'word')} of speech, "
                     f"{count(c['settings'], 'setting')}, {count(c['spellings'], 'caption word')}"
                     + (f", {count(c['clips'], 'clip, sound or text change')}" if c.get("clips") else ""))
        if e.get("note"):
            lines.append(f'the user\'s note: "{e["note"]}"')
        if kept.get(e["id"]):
            lines.append("kept as preferences: " + "; ".join(kept[e["id"]]))
    last, purpose = new[-1]["id"], new[-1].get("purpose")
    sources = {e["id"]: e["source"] for e in edits()}
    rules, tentative = rules_for(purpose, sources)
    q = ask(purpose, [o for e in new for o in e["ops"]])
    if q and not any(p.get("kind") == "ask" for e in new for p in e.get("proposals", [])):  # the app asked already
        if q["content"]:
            lines.append(f"The user has not said yet what {where(purpose)} should keep. Ask them in one short question, offering "
                         "your clearest reading of these changes as a suggestion, and remember their answer with confirmed=true "
                         f"and review={last} (replaces=[the tentative rule's id] if they take one). One sentence from the user "
                         "teaches more than many reviews.")
        if q["length"]:
            lines.append(f"Ask too how long {where(purpose)} should be" + (f" (the clips they kept run about {q['kept']:g} s)"
                         if q["kept"] else "") + " and pass the answer to remember as seconds with the same purpose.")
    lines.append(f"{Path(out).name} is now the user's version. vidx learns picture settings, the end card, the music level and the "
                 "length itself. For what these changes show about content, tone or pacing that would hold for other "
                 f"{where(purpose)}, not for this video alone: if a tentative rule below says the same, call remember with "
                 f"review={last} and replaces=[its id]; otherwise remember it with review={last} as a new tentative rule. "
                 "A rule applies once reviews of two different videos support it. If it contradicts a rule, ask the user "
                 "which to keep and remember that one with replaces=[the other id]. Pass confirmed=true only when the "
                 "user asks you outright to remember something.")
    if tentative:
        lines.append(f"tentative rules for {where(purpose)}:")
        lines += [f"- [{r['id']}] {r['text']} (seen in {Path(sources.get(r['support'][0], '?')).name})" if r.get("support")
                  else f"- [{r['id']}] {r['text']}" for r in tentative[:10]]
    if rules:
        lines.append(f"rules for {where(purpose)}: " + "; ".join(f"[{r['id']}] {r['text']}" for r in rules[:RULES_SHOWN * 2]))
        if purpose and len(rules) > RULES_SHOWN:
            lines.append(f"there are {len(rules)} rules for {where(purpose)}, more than {RULES_SHOWN}: merge those that "
                         "overlap with remember and replaces, keeping what they say")
    with locked():
        _write(data_dir() / "seen.json", sorted(seen | {e["id"] for e in new}))
    return "\n".join(lines)
