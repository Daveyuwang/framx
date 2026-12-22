"""Changes made in Studio and not saved yet. The page stores them as the user works, so closing it, or the agent
session that serves it, loses none. A draft belongs to the timeline it started from and opens with that version."""
import hashlib
import json
from pathlib import Path
import time

from . import edit, feedback, render


def timeline_id(rec: dict) -> str:
    """A version is named by its timeline, so going back to it later finds its draft again."""
    return hashlib.sha1(json.dumps(rec.get("request"), sort_keys=True).encode()).hexdigest()[:16]


def _folder(rec: dict) -> Path:
    return edit.cache_dir() / "drafts" / render.record_path(rec["output"]).stem


def keep(rec: dict, start: str, changes: dict | None):
    """Store the changes made to the version `start`, or drop them (None). Drafts of versions framx no longer has go too."""
    saves = {timeline_id(save) for save in (*(rec.get("history") or []), rec)}
    if start not in saves:
        raise LookupError("framx no longer has the version these changes started from.")
    folder = _folder(rec)
    with feedback.locked():
        if changes is None:
            (folder / f"{start}.json").unlink(missing_ok=True)
        else:
            feedback._write(folder / f"{start}.json", {"time": time.time(), "changes": changes})
        for old in folder.glob("*.json"):
            if old.stem not in saves:
                old.unlink()


def _stored(rec: dict) -> dict:
    with feedback.locked():
        return {f.stem: json.loads(f.read_text()) for f in _folder(rec).glob("*.json")}


def attach(state: dict, rec: dict) -> dict:
    """Give the page the draft of the version it opens, and mark the earlier versions that have one."""
    stored = _stored(rec)
    state["timeline_id"] = timeline_id(rec)
    state["draft"] = stored.pop(state["timeline_id"], None)
    for row, save in zip(state["history"], reversed(rec.get("history") or [])):
        if stored and (kept := stored.pop(timeline_id(save), None)):
            row["draft"] = kept["time"]
    return state


def edited(rec: dict) -> float | None:
    """When the user last changed this version without saving it."""
    if not _folder(rec).is_dir():
        return None
    return (_stored(rec).get(timeline_id(rec)) or {}).get("time")


def follow(old: str, rec: dict):
    """A renamed movie takes its drafts along. A copy leaves them with the original."""
    folder = _folder({"output": old})
    if folder.is_dir() and not Path(old).exists() and not _folder(rec).exists():
        folder.rename(_folder(rec))


def note(rec: dict) -> str | None:
    """What an agent needs to know before it builds on this version."""
    if at := edited(rec):
        return (f"The user has unsaved changes to {Path(rec['output']).name} in Studio, last edited "
                f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(at))}. They are not in the saved movie. To build on them, ask the "
                "user to choose Save and render first.")
