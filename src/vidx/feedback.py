"""What the user changed in review, and what vidx learned from it. Standard library only.

Everything stays on this Mac, in VIDX_DATA (default ~/Library/Application Support/vidx):
- edits.jsonl: one saved review per line, with the settings before and after, the changes and their cost;
- profile.json: what the user chose to keep: setting defaults, spellings and rules.

The cost follows PRELUDE (Gao et al., NeurIPS 2024), which measures how much a user has to edit an
agent's output: here the word-level edit distance between the speech the two versions play, plus one
per changed setting and one per corrected caption word.
"""
import fcntl
import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

from . import edit

DATA = Path(os.environ.get("VIDX_DATA") or Path.home() / "Library" / "Application Support" / "vidx")
FIELDS = ("size", "fit", "focus", "captions", "end_card", "length")
DEFAULTABLE = ("size", "fit", "captions")  # render takes these from the profile when the agent leaves them out
LABEL = {"size": "size", "fit": "fit", "focus": "crop focus", "captions": "captions", "end_card": "end card",
         "length": "total length"}


@contextmanager
def locked():
    DATA.mkdir(parents=True, exist_ok=True)
    with open(DATA / ".lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def _write(path: Path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, indent=1))
    tmp.replace(path)


def _read(name: str, empty):
    path = DATA / name
    return json.loads(path.read_text()) if path.exists() else empty


def show(field: str, v) -> str:
    if v is None or v == []:
        return "none"
    if field == "captions":
        return "on" if v else "off"
    if field == "fit":
        return "bars" if v == "pad" else "crop"
    if field == "focus":
        return f"x {v[0]:.2f}, y {v[1]:.2f}"
    if field == "end_card":
        return " / ".join(v)
    if field == "length":
        return f"{v:g} s"
    return str(v)


# --- the profile ---

def profile() -> dict:
    d = _read("profile.json", {})
    return {"defaults": d.get("defaults", []), "rules": d.get("rules", []), "glossary": d.get("glossary", []),
            "next": d.get("next", 1)}


def related(a: str | None, b: str | None) -> float:
    """How much two purposes share, by their keywords with plurals folded ("reels" is "reel"), from 0 to 1."""
    words = lambda text: {t[:-1] if len(t) > 3 and t.endswith("s") and not t.endswith("ss") else t
                          for t in edit.tokens(text or "")}
    ta, tb = words(a), words(b)
    return len(ta & tb) / len(ta | tb) if ta and tb else 0.0


def defaults(purpose: str | None = None) -> dict:
    """Per setting, the kept default that fits this purpose: one kept for a related purpose, or for none;
    the most related first, then the newest."""
    out = {}
    for field in DEFAULTABLE:
        cands = [d for d in profile()["defaults"] if d["field"] == field
                 and (not purpose or not d.get("purpose") or related(purpose, d["purpose"]) > 0)]
        if cands:
            out[field] = max(cands, key=lambda d: (related(purpose, d.get("purpose")), int(d["id"][1:])))["value"]
    return out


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
            if it["kind"] == "defaults":
                prof["defaults"] = [d for d in prof["defaults"]
                                    if not (d["field"] == it["field"] and d.get("purpose") == it.get("purpose"))]
                kept.append(_add(prof, "defaults", {"field": it["field"], "value": it["value"], **base}))
            elif it["kind"] == "glossary" and all(g["term"] != it["term"] for g in prof["glossary"]):
                kept.append(_add(prof, "glossary", {"term": it["term"], "was": it.get("was"), **base}))
            elif it["kind"] == "rules" and all(r["text"] != it["text"] for r in prof["rules"]):
                kept.append(_add(prof, "rules", {"text": it["text"], **base}))
        _write(DATA / "profile.json", prof)
    return kept


def remember(text: str, purpose: str | None = None) -> dict:
    text = " ".join(text.split())
    if not text:
        raise ValueError("give the rule as one short sentence")
    kept = keep([{"kind": "rules", "text": text, "purpose": purpose, "from": "agent"}])
    if not kept:
        raise ValueError(f"the profile already has this rule: {text}")
    return kept[0]


def describe(item: dict) -> str:
    if "field" in item:
        text = f"{LABEL[item['field']]} {show(item['field'], item['value'])} by default"
    elif "term" in item:
        text = f'spell "{item["term"]}"'
    else:
        text = item["text"]
    return text + (f" (for {item['purpose']})" if item.get("purpose") else "")


def forget(item_id: str) -> str:
    with locked():
        prof = profile()
        for kind in ("defaults", "rules", "glossary"):
            hit = [x for x in prof[kind] if x["id"] == item_id]
            if hit:
                prof[kind] = [x for x in prof[kind] if x["id"] != item_id]
                _write(DATA / "profile.json", prof)
                return f"forgot [{item_id}] {describe(hit[0])}"
    raise LookupError(f"no preference {item_id}: the profile lists the ids")


def profile_text(purpose: str | None = None) -> str:
    prof = profile()
    if not (prof["defaults"] or prof["rules"] or prof["glossary"]):
        return ("no preferences yet: they come from the user's reviews of rendered videos (review, then "
                "feedback) and from rules the user confirms (remember)")
    lines = []
    active = defaults(purpose)
    if prof["defaults"]:
        lines.append("setting defaults (render uses them when you leave the setting out; passing it overrides):")
        for d in sorted(prof["defaults"], key=lambda d: -related(purpose, d.get("purpose"))):
            on = active.get(d["field"]) == d["value"]
            lines.append(f"- [{d['id']}] {describe(d)}" + ("" if on or not purpose else "  (not for this purpose)"))
    if prof["rules"]:
        lines.append("rules the user kept" + (f', most related to "{purpose}" first' if purpose else "") + ":")
        rules = sorted(prof["rules"], key=lambda r: (-related(purpose, r.get("purpose")), -int(r["id"][1:])))
        lines += [f"- [{r['id']}] {describe(r)}" for r in rules]
    if prof["glossary"]:
        lines.append("spellings index_video enforces in every video: "
                     + ", ".join(f"[{g['id']}] {g['term']}" for g in prof["glossary"]))
    lines.append("forget an item by its id when the user asks; store new rules the user confirms with remember")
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


def changes(idx: edit.Index, before: dict, after: dict, fixes: list[dict]) -> dict:
    """What one review changed, as typed operations, and its cost."""
    a, b = spoken(idx, before["cuts"]), spoken(idx, after["cuts"])
    sent = {k: s for s in idx.sentences for k in range(s["w0"], s["w1"] + 1)}
    sa, sb = list(dict.fromkeys(sent[k]["i"] for k in a)), list(dict.fromkeys(sent[k]["i"] for k in b))
    S, ops = idx.sentences, []
    ops += [{"op": "drop", "s": S[i]["s"], "text": S[i]["text"]} for i in sa if i not in sb]
    ops += [{"op": "add", "s": S[i]["s"], "text": S[i]["text"]} for i in sb if i not in sa]
    if [i for i in sa if i in sb] != [i for i in sb if i in sa]:
        ops.append({"op": "reorder"})
    wa, wb = set(a), set(b)
    for i in (i for i in sb if i in sa):
        rng = range(S[i]["w0"], S[i]["w1"] + 1)
        for op, words in (("trim", [k for k in rng if k in wa and k not in wb]),
                          ("extend", [k for k in rng if k in wb and k not in wa])):
            if words:
                ops.append({"op": op, "s": S[i]["s"], "words": " ".join(idx.words[k]["w"] for k in words),
                            "sentence": S[i]["text"]})
    ops += [{"op": "set", "field": f, "from": before.get(f), "to": after.get(f)}
            for f in FIELDS if before.get(f) != after.get(f)]
    ops += [{"op": "spell", "s": x["t"], "from": x["was"], "to": x["w"]} for x in fixes]
    cost = {"words": distance(a, b), "settings": sum(o["op"] == "set" for o in ops), "spellings": len(fixes)}
    cost["total"] = cost["words"] + cost["settings"] + cost["spellings"]
    return {"ops": ops, "cost": cost}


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


def proposals(idx: edit.Index, ops: list[dict], purpose: str | None, fixes: list[dict], note: str) -> list[dict]:
    """What the user may want remembered from one review: settings they changed, names they spelled and
    their note. Content choices are left to the agent, which reads them through the feedback tool and
    words them as rules for the user to confirm."""
    out, where = [], f" for {purpose}" if purpose else ""
    for op in (o for o in ops if o["op"] == "set"):
        f, v = op["field"], op["to"]
        if f in DEFAULTABLE:
            out.append({"kind": "defaults", "field": f, "value": v, "purpose": purpose,
                        "label": f"Use {LABEL[f]} {show(f, v)} by default{where}"})
        elif f == "end_card":
            text = ("Close on a title card" if v else "Leave out the end card") + where
            out.append({"kind": "rules", "text": text, "purpose": purpose, "label": text})
        elif f == "length" and v:
            text = f"Make it {v:g} s long{where}"
            out.append({"kind": "rules", "text": text, "purpose": purpose, "label": text})
    for x in fixes:
        term = spelling(idx, x["k"], x["w"])
        if term:
            out.append({"kind": "glossary", "term": term, "was": x["was"], "label": f'Spell "{term}" this way in every video'})
    if note:
        out.append({"kind": "rules", "text": note, "purpose": purpose, "from": "note", "label": f'Remember your note: "{note}"'})
    return out


def log(entry: dict) -> dict:
    with locked():
        path = DATA / "edits.jsonl"
        n = sum(1 for _ in path.open()) if path.exists() else 0
        entry = {"id": f"e{n + 1}", "time": time.strftime("%Y-%m-%d %H:%M:%S"), **entry}
        with path.open("a") as f:
            f.write(json.dumps(entry) + "\n")
    return entry


def edits(output=None) -> list[dict]:
    path = DATA / "edits.jsonl"
    rows = [json.loads(line) for line in path.open() if line.strip()] if path.exists() else []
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
                + ": the user saves changes on the review page, which review opens")
    kept = {}
    for kind in ("defaults", "rules", "glossary"):
        for item in profile()[kind]:
            kept.setdefault(item.get("edit"), []).append(f"[{item['id']}] {describe(item)}")
    lines = []
    for e in new:
        lines.append(f"review {e['id']} of {Path(out).name}, saved {e['time']}"
                     + (f" (purpose: {e['purpose']})" if e.get("purpose") else "") + ":")
        lines += [f"- {say(op)}" for op in e["ops"]] or ["- no changes"]
        c = e["cost"]
        lines.append(f"edit cost {c['total']}: {count(c['words'], 'word')} of speech, "
                     f"{count(c['settings'], 'setting')}, {count(c['spellings'], 'caption word')}")
        if e.get("note"):
            lines.append(f'the user\'s note: "{e["note"]}"')
        if kept.get(e["id"]):
            lines.append("kept as preferences: " + "; ".join(kept[e["id"]]))
    lines.append(f"{Path(out).name} is now the user's version. For lasting preferences these changes show "
                 "(what to keep or cut, pacing, tone), word each as one short rule, check it with the user, "
                 "and store the ones they confirm with remember.")
    with locked():
        _write(DATA / "seen.json", sorted(seen | {e["id"] for e in new}))
    return "\n".join(lines)
