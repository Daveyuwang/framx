"""Review: the user changes a rendered video by its words and settings in the app, vidx renders it again,
logs what changed and offers what to remember."""
import json
import threading
from pathlib import Path

from . import edit, feedback
from .render import record_path, render

CONTEXT = 12  # words shown around each cut, so its edges can move out by a few words


def record(output) -> dict:
    out = Path(output).expanduser().resolve()
    path = record_path(out)
    if not out.exists() or not path.exists():
        raise LookupError(f"{output} was not rendered by vidx: render it first")
    rec = json.loads(path.read_text())
    if "settings" not in rec:
        raise LookupError(f"{output} was rendered by an older vidx: render it again to review it")
    return rec


def state(out: str) -> dict:
    """Everything the page shows: the cuts with their words and a few around them, the settings, the profile."""
    rec = record(out)
    st, idx = rec["settings"], edit.Index(rec["source"])
    words, cuts, t = idx.words, [], 0.0
    for s, e in st["cuts"]:
        k = edit.edges(words, s, e)
        cut = {"s": s, "e": e, "t": round(t, 3), "first": None, "last": None, "words": []}
        if k:
            cut.update(first=k[0], last=k[1], words=[
                {"k": j, "w": words[j]["w"], "s": words[j]["on"], "e": words[j]["off"],
                 "fixed": words[j].get("src") == "user", "unsure": edit.unsure(words[j])}
                for j in range(max(0, k[0] - CONTEXT), min(len(words), k[1] + CONTEXT + 1))])
        cuts.append(cut)
        t += e - s
    m = idx.meta
    return {"output": out, "name": Path(out).name, "source_name": Path(rec["source"]).name, "version": rec["mtime"],
            "source_size": f"{m['width']}x{m['height']}", "duration": rec["card"][1] if rec.get("card") else round(t, 3),
            "settings": {k: v for k, v in st.items() if k != "cuts"}, "cuts": cuts,
            "reviews": len(feedback.edits(out)), "profile": feedback.profile()}


def save(out: str, body: dict, lock: threading.Lock) -> dict:
    """Apply the page's changes, render again to the same file, log the review and propose what to keep."""
    rec = record(out)
    before, idx = rec["settings"], edit.Index(rec["source"])
    fixes = []
    for k, text in (body.get("fixes") or {}).items():
        k, text = int(k), " ".join(str(text).split())
        if text and 0 <= k < len(idx.words) and text != idx.words[k]["w"]:
            fixes.append(idx.fix(k, text))
    if fixes:
        idx = edit.Index(rec["source"])
    cuts = []
    for c in body["cuts"]:
        if c.get("first") is None:
            cuts.append([float(c["s"]), float(c["e"])])
        elif 0 <= int(c["first"]) <= int(c["last"]) < len(idx.words):
            cuts.append(edit.span(idx.words, int(c["first"]), int(c["last"])))
        else:
            raise ValueError("each cut needs a first word before its last word")
    st = body["settings"]
    card = [x.strip() for x in st.get("end_card") or [] if x.strip()]
    length = float(st["length"]) if st.get("length") not in (None, "") else None
    if length:  # the pauses absorb small differences; a card takes 1 to 3 s of the total
        cuts = edit.fit(idx, cuts, length - 2.0 if card else length)
    with lock:
        r = render(idx, cuts, out, captions=bool(st.get("captions")), size=st.get("size") or "source",
                   fit=st.get("fit") or "crop", focus=st.get("focus"), end_card=card, length=length,
                   purpose=before.get("purpose"), limit=False)
    after = record(out)["settings"]
    ch = feedback.changes(idx, before, after, fixes)
    note = " ".join(str(body.get("note") or "").split())
    props = feedback.proposals(idx, ch["ops"], before.get("purpose"), fixes, note, kept=r["duration"])
    entry = feedback.log({"output": out, "source": rec["source"], "purpose": before.get("purpose"), "before": before,
                          "after": after, "ops": ch["ops"], "cost": ch["cost"], "seconds": ch["seconds"], "note": note,
                          "proposals": props})
    for p in props:
        p["edit"] = entry["id"]
    problems = [p for p in edit.check(idx, r["cuts"]) if "overlaps" in p or "cuts into" in p]
    return {"state": state(out), "edit": entry["id"], "changes": [feedback.say(o) for o in ch["ops"]],
            "cost": ch["cost"], "proposals": props, "problems": problems}
