"""What the user chose to keep. Everything stays on this Mac, in FRAMX_DATA (default ~/Library/Application Support/framx):
- profile.json: setting defaults, spellings, rules and reference cuts;
- exceptions.json: the problems check_video found that the user accepted, and the agent's asks to accept them, kept
  apart from profile.json because framx 0.4 and earlier rewrite profile.json without the keys they do not know.

Purposes group by platform (LinkedIn, TikTok, YouTube Shorts and so on), so "LinkedIn reel for managers" and
"LinkedIn post for team leads" share what was learned and "TikTok post" never borrows from "LinkedIn post".
A rule the agent infers from one review stays tentative until a review of another video supports it, or the
user asks outright to remember it.
"""
import hashlib
import json
import re
import statistics
import time
import unicodedata
from pathlib import Path

from . import edit, edit_log, taste
from .storage import data_dir, locked, read_json, write_json

PLATFORMS = (("YouTube Shorts", r"\byoutube shorts?\b"), ("YouTube", r"\byoutube\b"), ("TikTok", r"\btik ?tok\b"),
             ("LinkedIn", r"\blinked ?in\b"), ("Instagram", r"\binstagram\b|\binsta\b"),
             ("X", r"\btwitter\b|\bx (?:post|thread|video)\b"), ("Facebook", r"\bfacebook\b"))
FILLER = {"for", "our", "my", "the", "a", "an", "about", "on", "to", "of", "and", "with"}
PREFIX = {"defaults": "d", "rules": "r", "glossary": "g", "examples": "x", "exceptions": "w"}
LENGTHS_KEPT = 7    # length observations kept per platform


def profile() -> dict:
    """profile.json, with every key it has: one a later framx wrote stays when this one writes the file."""
    d = read_json(data_dir() / "profile.json", {})
    return {**d, "defaults": d.get("defaults", []), "rules": d.get("rules", []), "glossary": d.get("glossary", []),
            "examples": d.get("examples", []), "dismissed": d.get("dismissed", []), "next": d.get("next", 1)}


def exceptions() -> dict:
    """exceptions.json: {"exceptions": the problems the user accepted and the agent's asks, "next": the next id's
    number}. Any that a build of 0.5 before this one kept in profile.json move here on first read."""
    if "exceptions" in read_json(data_dir() / "profile.json", {}):
        with locked():
            prof = read_json(data_dir() / "profile.json", {})
            d = read_json(data_dir() / "exceptions.json", {"exceptions": [], "next": 1})
            if "exceptions" in prof:
                have = {x["id"] for x in d["exceptions"]}
                d["exceptions"] += [x for x in prof.pop("exceptions") if x["id"] not in have]
                d["next"] = max(d["next"], prof.get("next", 1))
                write_json(data_dir() / "exceptions.json", d)
                write_json(data_dir() / "profile.json", prof)
    return read_json(data_dir() / "exceptions.json", {"exceptions": [], "next": 1})


def dismiss(key: str) -> list[str]:
    """Dismiss a deterministic repeated-override suggestion so it does not reappear."""
    key = " ".join(str(key).split())
    if not key:
        raise ValueError("give the suggestion key to dismiss")
    with locked():
        prof = profile()
        if key not in prof["dismissed"]:
            prof["dismissed"].append(key)
            write_json(data_dir() / "profile.json", prof)
        return prof["dismissed"]


def group(purpose: str | None) -> tuple[str | None, set[str]]:
    """A purpose's platform, if it names one, and its other keywords with plurals folded ("reels" is "reel")."""
    text = (purpose or "").lower()
    name = next((n for n, pat in PLATFORMS if re.search(pat, text)), None)
    if name:
        text = re.sub(dict(PLATFORMS)[name], " ", text)
    words = {t[:-1] if len(t) > 3 and t.endswith("s") and not t.endswith("ss") else t for t in edit.tokens(text)}
    return name, words - FILLER


def place(purpose: str | None) -> str | None:
    """What a purpose's group is called: its platform, else the purpose itself. None is every clip."""
    return group(purpose)[0] or purpose or None


def where(purpose: str | None) -> str:
    """How a purpose's group reads in text: "LinkedIn clips", else the purpose itself."""
    name = group(purpose)[0]
    return f"{name} clips" if name else (purpose or "every clip")


def group_key(purpose: str | None) -> tuple:
    name, words = group(purpose)
    if name:
        return ("p", name)
    raw = " ".join((purpose or "").lower().split())
    if not raw:
        return ("all",)
    return ("w", tuple(sorted(words))) if words else ("raw", raw)


def same_group(a: str | None, b: str | None) -> bool:
    return group_key(a) == group_key(b)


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


def fits(purpose: str | None, d: dict) -> bool:
    if not d.get("purpose"):
        return True
    return bool(purpose) and related(purpose, d["purpose"]) > 0


def defaults(purpose: str | None = None, *, prof=None) -> dict:
    """Per typed setting, the kept default that fits this purpose: one kept for a related purpose, or for none;
    the most related first, then the newest. The length is the median the user kept for the closest group."""
    out, saved = {}, (profile() if prof is None else prof)["defaults"]
    for field in taste.TYPED[:-1]:  # all but the length
        cands = [d for d in saved if d["field"] == field and fits(purpose, d)]
        if cands:
            out[field] = max(cands, key=lambda d: (related(purpose, d.get("purpose")), int(d["id"][1:])))["value"]
    lengths = [d for d in saved if d["field"] == "length" and fits(purpose, d)]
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
    lengths = [d for d in profile()["defaults"] if d["field"] == "length" and fits(purpose, d)]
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


def add(prof: dict, kind: str, item: dict) -> dict:
    item = {"id": f"{PREFIX[kind]}{prof['next']}", **item, "time": time.strftime("%Y-%m-%d %H:%M")}
    prof["next"] += 1
    prof[kind].append(item)
    return item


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
                        and same_group(d.get("purpose"), it.get("purpose"))]
                drop = {d["id"] for d in same[:max(0, len(same) - LENGTHS_KEPT + 1)]}
                prof["defaults"] = [d for d in prof["defaults"] if d["id"] not in drop]
                kept.append(add(prof, "defaults", {"field": "length", "value": it["value"], **base}))
            elif it["kind"] == "defaults":
                prof["defaults"] = [d for d in prof["defaults"]
                                    if not (d["field"] == it["field"] and same_group(d.get("purpose"), it.get("purpose")))]
                kept.append(add(prof, "defaults", {"field": it["field"], "value": it["value"], **base}))
            elif it["kind"] == "glossary" and all(g["term"] != it["term"] for g in prof["glossary"]):
                kept.append(add(prof, "glossary", {"term": it["term"], "was": it.get("was"), **base}))
            elif it["kind"] == "rules":
                existing = next((r for r in prof["rules"]
                                 if r["text"] == it["text"] and same_group(r.get("purpose"), it.get("purpose"))), None)
                if existing:
                    if existing.get("paused"):
                        raise ValueError("This rule is paused. Resume it in Memory first.")
                    existing["confirmed"] = True
                    if it.get("edit") and it["edit"] not in existing.setdefault("support", []):
                        existing["support"].append(it["edit"])
                    kept.append(existing)
                else:
                    kept.append(add(prof, "rules", {"text": it["text"], "support": [it["edit"]] if it.get("edit") else [], **base,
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
                kept.append(add(prof, "examples", {**base, **payload}))
        write_json(data_dir() / "profile.json", prof)
    return kept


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
            evidence = next((e for e in edit_log.edits(include_chat=True) if e.get("id") == review), None)
            if not evidence:
                raise LookupError(f"no review {review}: feedback names the reviews, such as e3")
            if not confirmed and evidence.get("purpose"):
                purpose = purpose or evidence["purpose"]
                if not same_group(purpose, evidence["purpose"]):
                    raise ValueError("The review and inferred rule need the same purpose.")
        prof = profile()
        if not confirmed and inference_blocked(prof, text, purpose):
            raise ValueError("This rule was removed. Only the user can restore it.")
        old = [r for r in prof["rules"] if r["id"] in set(replaces)]
        missing = set(replaces) - {r["id"] for r in old}
        if missing:
            raise LookupError(f"no rule {', '.join(sorted(missing))}: profile lists the rule ids")
        same = next((r for r in prof["rules"] if r["text"] == text and r not in old
                     and same_group(r.get("purpose"), purpose)), None)
        if same:
            old.append(same)
        purpose = purpose or next((r.get("purpose") for r in old if r.get("purpose")), None)
        if not confirmed and any(not same_group(r.get("purpose"), purpose) for r in old):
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
        item = add(prof, "rules", {"text": text, "purpose": purpose, "from": origin, "support": support,
                                   "confirmed": confirmed})
        write_json(data_dir() / "profile.json", prof)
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
        write_json(data_dir() / "profile.json", prof)
    return hit


def memory_version(item: dict) -> str:
    """An optimistic edit token based on stored content, independent of timestamps and display labels."""
    return hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()[:24]


OPENING_RULE = "Cut opening setup and start directly on the main point"
OPENING_WORDS = re.compile(r"\b(open|opening|intro|greeting|start)\b|开场|开头|片头|问候", re.I)


def rule_key(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split()).rstrip(".!?。！？")


def _fingerprint(text, purpose):
    return memory_version({"rule": rule_key(text), "group": group_key(purpose)})


def dismissed_opening(dismissed, purpose):
    target = f"opening_drop:{where(purpose)}"
    return next((key for key in dismissed if key == target or
                 (key.startswith("opening_drop:") and same_group(key.split(":", 1)[1], purpose))), None)


def _stop_relearning(prof, rule):
    """Don't let replaying the same history resurrect a removed choice. Keep no copy of its text."""
    purpose = rule.get("purpose")
    if rule_key(rule["text"]) == rule_key(OPENING_RULE):
        if not dismissed_opening(prof["dismissed"], purpose):
            prof["dismissed"].append(f"opening_drop:{where(purpose)}")
    else:
        key = _fingerprint(rule["text"], purpose)
        if key not in prof.setdefault("ignored_rules", []):
            prof["ignored_rules"].append(key)


def inference_blocked(prof, text, purpose):
    if rule_key(text) == rule_key(OPENING_RULE):
        return bool(dismissed_opening(prof["dismissed"], purpose))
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
            if any(r is not rule and r["text"].casefold() == text.casefold() and same_group(r.get("purpose"), purpose)
                   for r in prof["rules"]):
                raise ValueError("This purpose already has that rule.")
            if text != rule["text"] or not same_group(purpose, rule.get("purpose")):
                _stop_relearning(prof, rule)
                rule["support"] = []
                rule.pop("learned", None)
                rule.pop("edit", None)
            rule.update(text=text, purpose=purpose, confirmed=True, time=time.strftime("%Y-%m-%d %H:%M"))
            rule["from"] = "note"
        else:
            raise ValueError("Choose edit, pause, resume, confirm or forget.")
        write_json(data_dir() / "profile.json", prof)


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
             and (not r.get("purpose") or same_group(purpose, r["purpose"]))]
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
    sources = sources if sources is not None else edit_log.edit_sources()
    mine = [r for r in profile()["rules"] if not r.get("paused") and
            (not purpose or not r.get("purpose") or
             (same_group(purpose, r["purpose"]) if r.get("learned") and not stated(r)
              else related(purpose, r["purpose"]) > 0))]
    rank = lambda r: (not stated(r), -related(purpose, r.get("purpose")), -videos_behind(r, sources), -int(r["id"][1:]))
    return (sorted((r for r in mine if active(r, sources)), key=rank),
            sorted((r for r in mine if not active(r, sources)), key=lambda r: -int(r["id"][1:])))


def stated(rule: dict) -> bool:
    """The user said this rule: a note, an answer to the content question, or a rule they kept or confirmed."""
    return rule.get("confirmed", "support" not in rule)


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


def _between(low, high):
    return lambda v: type(v) in (int, float) and low <= v <= high


CHECKS = {  # what each typed default takes, for an agent that sets one
    "size": _valid_size,
    "fit": lambda v: v in ("crop", "pad", "blur", "auto"), "captions": lambda v: isinstance(v, bool),
    "caption_style": _valid_caption_style, "title_style": _valid_title_style, "card": lambda v: isinstance(v, bool),
    "music": _between(0, 40), "loudness": lambda v: v is False or _between(-40, -5)(v),
    "reframe": lambda v: v in ("follow", "still"),
    "duck": lambda v: isinstance(v, bool), "voice_clean": lambda v: isinstance(v, bool),
    "music_fade": _between(0, 30), "fade_in": _between(0, 10), "fade_out": _between(0, 10),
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
                         f"(crop, pad, blur), captions, card, duck, voice_clean (true or false), caption_style ({{{keys}}}), "
                         f"title_style ({{{', '.join(timeline.TITLE_KEYS)}}}), music (dB under the voices), reframe (follow, "
                         "still), music_fade, fade_in, fade_out (seconds), loudness (LUFS, or false as recorded), "
                         "snap (beats or bars)")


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
        norm["caption_style"] = taste.kept_look(look)
        if look and not norm["caption_style"]:
            raise ValueError(f"caption_style: {' and '.join(timeline.PER_VIDEO)} belong to one video, so they are not "
                             f"kept as a default: give them in the render's caption_style. A default look takes {keys}")
    if settings.get("title_style") is not None:
        norm["title_style"] = timeline.title_style(settings["title_style"])
    return keep([{"kind": "defaults", "field": k, "value": v, "purpose": purpose, "from": "agent",
                  **({"edit": review} if review else {})} for k, v in norm.items()])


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
                                                                   and same_group(d.get("purpose"), purpose))]
            out.append(add(prof, "defaults", {"field": "length", "value": round(sec_val, 1), "purpose": purpose,
                                              "from": "answer", **({"edit": review} if review else {}),
                                              **({"support": list(support)} if support else {})}))
            write_json(data_dir() / "profile.json", prof)
    return out


def display_defaults(prof: dict | None = None) -> list[dict]:
    """The kept defaults, one per purpose group and field. A length is the one the user gave, else the middle of the
    clips they kept."""
    prof = prof if prof is not None else profile()
    groups: dict[tuple[tuple, str], list[dict]] = {}
    for d in prof["defaults"]:
        groups.setdefault((group_key(d.get("purpose")), d["field"]), []).append(d)
    rows = []
    for (_, field), xs in groups.items():
        x, behind = xs[-1], {}
        if field == "length":
            said = [y for y in xs if y.get("from") == "answer"]
            x = said[-1] if said else {**x, "value": statistics.median(y["value"] for y in xs)}
            behind = {} if said else {"clips": len(xs)}
        rows.append({"id": x["id"], "ids": [y["id"] for y in xs], "field": field, "value": x["value"],
                     "group": place(x.get("purpose")), "text": taste.in_words({field: x["value"]}), **behind})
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
        text = f"{taste.LABEL[item['field']]} {taste.show(item['field'], item['value'])}" + ("" if item["field"] == "length" else " by default")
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


def _drop_defaults(prof, ids):
    """Forget settings, and take that as the answer No to the edits that suggested them. They are still in the log, and
    would suggest the same again."""
    from . import habits
    offered = {s["key"] for s in habits.suggestions()}
    prof["defaults"] = [d for d in prof["defaults"] if d["id"] not in ids]
    write_json(data_dir() / "profile.json", prof)
    for s in habits.suggestions():
        if s["key"] not in offered:
            dismiss(s["key"])


def forget_defaults(ids):
    """Remove one displayed setting, including grouped length observations, in one write."""
    with locked():
        prof = profile()
        if not any(row["ids"] == ids for row in display_defaults(prof)):
            raise ValueError("This setting changed. Refresh Memory before removing it.")
        _drop_defaults(prof, ids)


def forget(item_id: str) -> str:
    """Remove a preference, or a problem the user accepted. An ask to accept a problem, or the user's answer to one,
    is no preference: it stays."""
    with locked():
        prof = profile()
        for kind in ("defaults", "rules", "glossary", "examples"):
            hit = [x for x in prof[kind] if x["id"] == item_id]
            if hit:
                if kind == "defaults":
                    _drop_defaults(prof, [item_id])
                    return f"forgot [{item_id}] {describe(hit[0])}"
                if kind == "rules":
                    _stop_relearning(prof, hit[0])
                prof[kind] = [x for x in prof[kind] if x["id"] != item_id]
                write_json(data_dir() / "profile.json", prof)
                return f"forgot [{item_id}] {describe(hit[0])}"
        exc = exceptions()
        hit = next((x for x in exc["exceptions"] if x["id"] == item_id), None)
        if hit and hit["state"] != "accepted":
            raise ValueError(f"[{item_id}] is no preference but an ask to accept a problem ({describe(hit)}): only the "
                             "user answers it, in the framx app")
        if hit:
            exc["exceptions"] = [x for x in exc["exceptions"] if x["id"] != item_id]
            write_json(data_dir() / "exceptions.json", exc)
            return f"forgot [{item_id}] {describe(hit)}"
    raise LookupError(f"no preference {item_id}: the profile lists the ids")
