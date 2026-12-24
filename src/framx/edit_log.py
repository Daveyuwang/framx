"""edits.jsonl in FRAMX_DATA: one saved review per line, with the settings before and after, the changes and their cost, and
the settings that an edit from chat changed on a finished movie."""
import json
import time
from pathlib import Path

from . import taste
from .storage import data_dir, locked


def edit_sources() -> dict[str, str | None]:
    """Map each logged edit id to its source video (falling back to output for source-less clips)."""
    return {e["id"]: (e.get("source") or e.get("output")) for e in edits(include_chat=True)}


def video_of(rec: dict) -> str:
    """What the log counts as one video, whatever its versions are called: the file it is cut from. One made of several
    files, or of photos, counts as the movie that its versions started from, since another shot may come first."""
    files = {c["source"] for c in rec["timeline"]["video"] if c.get("source")}
    return files.pop() if len(files) == 1 else rec.get("first_version") or rec["output"]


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


def follow(old: str, new: Path):
    """A renamed movie takes its reviews along. A copy leaves them with the original."""
    path = data_dir() / "edits.jsonl"
    with locked():
        if Path(old).exists() or not path.exists():
            return
        lines = path.read_text().splitlines()
        for i, line in enumerate(lines):
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("output") == old:
                lines[i] = json.dumps({"renamed": old, **row, "output": str(new)})  # after a second time, still the first name
        part = path.with_suffix(".part")
        part.write_text("\n".join(lines) + "\n")
        part.replace(path)


def log_proposal_rejection(output: str, source: str | None, purpose: str | None,
                           instruction: str, summary: str) -> dict:
    """Record a finished proposal the user chose not to use ('Keep my draft')."""
    return log({"kind": "proposal_rejected", "output": str(Path(output).expanduser().resolve()),
                "source": source, "purpose": purpose, "instruction": " ".join(str(instruction or "").split()),
                "summary": " ".join(str(summary or "").split()), "ops": [], "cost": None, "note": "", "proposals": []})


def log_chat_edit(output: str, source: str | None, purpose: str | None, before: dict, after: dict,
                  found: dict, instruction: str, props: list[dict]) -> dict:
    """Record a direct Assistant chat edit on a saved clip without polluting manual edit-cost history. `found` is what
    `changes` said of it."""
    return log({"kind": "chat_edit", "output": str(Path(output).expanduser().resolve()),
                "source": source, "purpose": purpose, "before": before, "after": after,
                **found, "cost": None, "chat_cost": found["cost"],
                "instruction": " ".join(str(instruction or "").split()), "outcome": "applied",
                "note": "", "proposals": props})


def log_revision(output, was: dict, now: dict) -> dict | None:
    """Note the settings an edit from chat changed on a finished movie, given both records: the same change in another
    video makes a suggestion. A new shape is another delivery, so how it frames the picture says nothing about taste."""
    from . import timeline_diff
    before, after = was["settings"], now["settings"]
    reshaped = before.get("size") != after.get("size")
    rows = timeline_diff.changes(was, now)
    ops = [o for o in taste.changes(None, before, after, [], rows)["ops"] if o["op"] == "set" and taste.chosen(o, before)
           and not (reshaped and o["field"] in ("size", "fit", "reframe"))]
    if not ops:
        return None
    return log({"kind": "revision", "output": output, "source": video_of(was), "purpose": after.get("purpose"), "ops": ops,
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
    if not Path(target).exists():  # a renamed movie still answers to its old name, until another movie takes that
        target = next((e["output"] for e in rows if e.get("renamed") == target), target)
    return [e for e in rows if e.get("output") and str(Path(e["output"]).expanduser().resolve()) == target]


def effective_ops(e: dict) -> list[dict]:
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
