"""Keep what the user changed in Studio when an agent writes an edit out again.

An agent exports to a new file, often from its memory of the timeline it wrote before. The user may have saved changes to
that movie since. Its record holds the earlier versions, so nothing more is stored. A new edit of the same footage that
still has an old value has lost the change.
"""
import json
from pathlib import Path

from . import edit, timeline, timeline_diff

SAME_MOVIE = .5  # of the picture. A separate cut of the same recording shares less


def made(rec: dict) -> dict | None:
    """What was changed in Studio after this movie was delivered."""
    first = next(_versions(rec), None) if _edited(rec) else None
    rows = timeline_diff.changes(first, rec) if first else []
    return _report(rec, rows) if rows else None


def lost(request: dict, n: dict) -> dict | None:
    """The changes saved in Studio to an earlier cut of this movie that a new edit undoes. `n` is `request` with every
    default filled in."""
    new = {"request": request, "timeline": n}
    cuts = [rec for rec in _cuts_from(n) if any(
        timeline_diff.shared(v["timeline"], n) >= SAME_MOVIE for v in (rec, *_versions(rec)))]
    for rec in filter(_edited, cuts):
        rows = _undone(rec, new)
        # A cut first made after that save has already left something out, on purpose or with this warning.
        if later := next((cut for cut in cuts if _begun(cut) > rec["rendered_at"]), None):
            settled = _undone(rec, later)
            rows = [row for row in rows if row not in settled]
        if rows:
            return _report(rec, rows)


def _edited(rec):
    """Saved in Studio over the delivered movie, by hand, by going back a version or by accepting a proposal."""
    past = rec.get("history") or []
    return bool(past) and ("comparison" in rec or any(v.get("by") in ("user", "revert") for v in (*past, rec)))


def _begun(rec):
    return rec["history"][0]["time"] if rec.get("history") else rec["rendered_at"]


def _versions(rec):
    """Earlier saves of a movie, oldest first."""
    for old in rec.get("history") or []:
        try:
            yield {"request": old["request"], "timeline": timeline.normalize(old["request"])}
        except (OSError, ValueError):
            continue  # its footage moved


def _undone(rec, new):
    rows = []
    for old in _versions(rec):
        rows += [row for row in timeline_diff.undone(old, rec, new) if row not in rows]
    return rows


def _cuts_from(n):
    """Saved movies with any of the same footage, or the same words where a shot is only words. Newest first."""
    shown = {name for x in n["video"] for name in x.get("title") or [x.get("source") or x.get("image")]} - {None}
    found = []
    for path in (edit.cache_dir() / "renders").glob("*.json"):
        try:
            text = path.read_bytes()
            if not any(json.dumps(x).encode() in text for x in shown):
                continue
            rec = json.loads(text)
            if all(rec[k] for k in ("request", "timeline", "rendered_at")) and rec["mtime"] == Path(rec["output"]).stat().st_mtime_ns:
                found.append(rec)
        except (OSError, ValueError, KeyError):
            continue  # the movie moved, or a much older framx made it
    return sorted(found, key=lambda rec: -rec["rendered_at"])


def _report(rec, rows):
    return {"video": rec["output"], "version": str(rec["mtime"]), "edits": rows[:timeline_diff.SHOWN], "total_edits": len(rows)}
