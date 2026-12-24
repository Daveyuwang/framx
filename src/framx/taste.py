"""The settings of an edit that are a matter of taste: what a save changed in them, and how to say it.

The cost of a save follows PRELUDE (Gao et al., NeurIPS 2024), which measures how much a user has to edit an
agent's output: here the word-level edit distance between the speech the two versions play, plus one
per changed setting, per corrected caption word, and per clip, picture, title or sound that changed.
"""
import colorsys
import re
from collections import Counter

from . import edit

FIELDS = ("size", "fit", "focus", "captions", "end_card", "length")
TASTE = ("caption_style", "reframe", "duck", "music_fade", "snap", "loudness", "voice_clean", "fade_in",
         "fade_out")  # recorded since these were learned
ADDED = ("size", "captions", "loudness", "voice_clean", "fade_in", "fade_out")  # these change a clip by themselves
DEFAULTABLE = (*ADDED, "fit", "caption_style")  # render takes these from the profile when the agent leaves them out
LOOKS = ("caption_style", "title_style")  # settings made of several keys, each a choice of its own
WORDED = ("drop", "add", "trim", "extend", "reorder", "spell")  # changes to what is said, which their words tell best
# card, snap and length guide the agent. Render caps the length and sets music without a level this far under the voices
TYPED = (*DEFAULTABLE, "title_style", "card", "music", "reframe", "duck", "music_fade", "snap", "length")
LABEL = {"size": "size", "fit": "fit", "focus": "crop focus", "captions": "captions", "end_card": "end card",
         "length": "length", "card": "end card", "music": "music", "caption_style": "caption look", "title_style": "title look",
         "reframe": "crop", "duck": "music between the voices", "music_fade": "music fade out",
         "snap": "beat snapping", "loudness": "loudness", "voice_clean": "speech cleanup", "fade_in": "fade in", "fade_out": "fade out"}
# numbers this close count as the same choice
NEAR = {"music": 2, "caption_style.size": 0.1, "caption_style.position": 0.05, "title_style.size": 0.015,
        "loudness": 1, "fade_in": 0.25, "fade_out": 0.25}


def show(field: str, v) -> str:
    if field in LOOKS and not v:
        return "standard"  # framx's own look
    if v is None or v == []:
        return "none"
    if field in ("captions", "card", "voice_clean"):
        return "on" if v else "off"
    if field == "loudness":
        return f"{v:g} LUFS" if v else "as recorded"
    if field == "fit":
        return {"pad": "bars", "blur": "blurred fill", "auto": "fit each shot"}.get(v, "crop")
    if field == "focus":
        return "follows the subject" if v == "follow" else f"x {v[0]:.2f}, y {v[1]:.2f}"
    if field == "end_card":
        return " / ".join(v)
    if field == "length":
        return f"about {v:g} s"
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
    if field in ("music_fade", "fade_in", "fade_out"):
        return f"over {v:g} s" if v else "none"
    if field == "snap":
        return f"on the {v}"
    return str(v)


def in_words(settings: dict) -> str:
    return ", ".join(f"{LABEL[field]} {show(field, value)}" for field, value in settings.items())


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
    same = before.get("size") == after.get("size")
    for k in (k for k in TITLE_KEYS if same or k != "size"):  # another shape brings sizes of its own
        moved = [(b[k], a[k]) for a, b in pairs if a[k] != b[k] and None not in (a[k], b[k])]
        if moved:
            value = Counter(v for v, _ in moved).most_common(1)[0][0]
            if 2 * sum(v == value for v, _ in moved) >= len(pairs):
                new[k], old[k] = next(x for x in moved if x[0] == value)
    return (old, new) if new else None


def changes(idx: edit.Index | None, before: dict, after: dict, fixes: list[dict], rows: list[dict] | None = None) -> dict:
    """What one review changed, as typed operations, and its cost. Parts of one transcribed video are compared
    by their words; any other edit by its clips. `rows` is what changed on the timeline (timeline_diff.changes), which
    also has what the operations leave out: where a picture sits, how loud a sound is."""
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
            and not (f == "reframe" and (before.get("fit") != after.get("fit") and after.get("reframe") is None
                                         or before.get("size") != after.get("size")))  # framx follows in a narrower shape
            and not (f == "loudness" and before.get("voice_clean") != after.get("voice_clean"))  # the cleanup sets a level
            and not (f == "fit" and rows is not None and not any(x["path"].endswith("/fit") for x in rows))  # another shot is first
            and not (f == "captions" and any(x["path"].endswith("/mute") for x in rows or []))]  # nothing is said any more
    if titles := _restyled(before, after):
        ops.append({"op": "set", "field": "title_style", "from": titles[0], "to": titles[1]})
    ops += [{"op": "spell", "s": x["t"], "from": x["was"], "to": x["w"]} for x in fixes]
    cost = {"words": words, "settings": sum(o["op"] == "set" for o in ops), "spellings": len(fixes),
            "clips": sum(o["op"] in ("in", "out", "retime", "move") for o in ops)}
    exact = {}
    if rows is not None:
        from . import timeline_diff
        if words:  # the words tell these cuts, so everything else comes first
            rows = sorted(rows, key=timeline_diff.is_cut)
        exact = timeline_diff.listed(rows)
        cost["settings"], cost["clips"] = timeline_diff.counted([r for r in rows if not (words and timeline_diff.is_cut(r))])
    cost["total"] = sum(cost.values())
    secs = lambda st: round(sum(e - s for s, e in st["cuts"]), 1) if st.get("cuts") is not None else None
    return {"ops": ops, "cost": cost, "seconds": {"before": secs(before), "after": secs(after)}, **exact}


def said(ops: list[dict]) -> list[dict]:
    """What an edit changed in what is said, muted words included."""
    return [op for op in ops if op["op"] in WORDED or op.get("kind") == "muted"]


def told(ops: list[dict], exact: dict) -> list[str]:
    """What an edit changed, a line each: the words, then what `exact` lists of the timeline. Edits logged before framx
    compared timelines have only their operations."""
    if "edits" not in exact:
        return [say(op) for op in ops]
    from .timeline_diff import as_text
    more = exact["total_edits"] - len(exact["edits"])
    return [*map(say, said(ops)), *as_text(exact["edits"]), *([f"{more} more on the timeline"] if more else [])]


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


def chosen(op: dict, before: dict) -> list[tuple]:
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


def close(a, b, near=0) -> bool:
    if isinstance(a, str) and isinstance(b, str):
        return a.lower() == b.lower()  # a colour may be written either way
    return a == b or type(a) in (int, float) and type(b) in (int, float) and abs(a - b) <= near + 1e-9


def count(n: int, what: str) -> str:
    return f"{n} {what}{'' if n == 1 else 's'}"
