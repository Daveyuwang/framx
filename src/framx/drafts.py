"""Changes made in Studio and not saved yet. The page stores them as the user works, so closing it, or the agent
session that serves it, loses none. A draft belongs to the timeline it started from and opens with that version. When an
agent has made a newer version meanwhile, the page can put the changes on that one (carry-draft.js)."""
import hashlib
import json
from pathlib import Path
import time

from . import render, storage, timeline, timeline_diff


def timeline_id(rec: dict) -> str:
    """A version is named by its timeline, so going back to it later finds its draft again."""
    return hashlib.sha1(json.dumps(rec.get("request"), sort_keys=True).encode()).hexdigest()[:16]


def _folder(rec: dict) -> Path:
    return storage.cache_dir() / "drafts" / render.record_path(rec["output"]).stem


def keep(rec: dict, start: str, changes: dict | None, save: dict | None = None):
    """Store the changes made to the version `start`, or drop them (None). `save` is what the page would send to save
    them, for an agent that builds on them (review.with_draft). Drafts of versions framx no longer has go too."""
    saves = {timeline_id(save) for save in (*(rec.get("history") or []), rec)}
    if start not in saves:
        raise LookupError("framx no longer has the version these changes started from.")
    folder = _folder(rec)
    with storage.locked():
        if changes is None:
            (folder / f"{start}.json").unlink(missing_ok=True)
        else:
            storage.write_json(folder / f"{start}.json", {"time": time.time(), "changes": changes, "save": save})
        for old in folder.glob("[!.]*.json"):
            if old.stem not in saves:
                old.unlink()


def _stored(rec: dict) -> dict:
    with storage.locked():
        return {f.stem: json.loads(f.read_text()) for f in _folder(rec).glob("[!.]*.json")}


def _continued(rec: dict):
    """The versions that agents continued from to make this one, newest first, each with the record of its movie. Ends at
    the last one the user saved or went back to."""
    seen, maker = set(), rec.get("by")
    while rec["output"] not in seen:
        seen.add(rec["output"])
        for save in reversed(rec.get("history") or []):
            if maker in ("user", "revert"):
                return
            yield rec, save
            maker = save["by"]
        base = (rec.get("revision") or {}).get("base")
        if maker in ("user", "revert") or not base:
            return
        try:
            rec = json.loads(render.record_path(base["output"]).read_text())
        except (OSError, ValueError):
            return
        if (str(rec["mtime"]) != base["version"] or
                base.get("digest") and rec.get("movie_hash") and base["digest"] != rec["movie_hash"]):
            return
        yield rec, rec
        maker = rec.get("by")


def last_studio_save(rec):
    """Find a Studio edit behind an agent's later exports. Don't follow a path reused for a different movie."""
    for project, version in _continued(rec):
        if version is project and version.get("by") in ("user", "revert"):
            return project


def waiting(rec: dict, start: str | None = None) -> tuple[dict, dict, dict] | None:
    """Changes to an earlier version that no later one has: the record of its movie, the version and the draft. A page that
    still had the version `start` open asks for its own, also when the user saved another since, in another tab."""
    if start:
        return next(((rec, save, kept) for save in rec.get("history") or [] if timeline_id(save) == start and (kept := _stored(rec).get(start))), None)
    here = {rec["output"]}
    for origin, save in _continued(rec):
        here.add(origin["output"])
        if (kept := _stored(origin).get(timeline_id(save))) and here.isdisjoint(kept.get("settled", ())):
            return origin, save, kept


def count_words(src) -> bool:
    """Whether changes that are not saved yet name words of this recording, by its file name, by their number in its transcript."""
    named = json.dumps("/" + Path(src).name)[1:]  # as the end of a path
    for file in (storage.cache_dir() / "drafts").glob("*/[!.]*.json"):
        save = (storage.read_json(file) or {}).get("save") or {}
        if save.get("fixes") or any(row.get("first") is not None for row in save.get("clips") or ()):
            movie = storage.cache_dir() / "renders" / f"{file.parent.name}.json"
            if named in file.read_text() + (movie.read_text() if movie.exists() else ""):
                return True
    return False


def settle(rec: dict):
    """The user put the waiting changes on this version, or left them where they are. Do not offer them here again."""
    if found := waiting(rec):
        origin, save, kept = found
        with storage.locked():
            storage.write_json(_folder(origin) / f"{timeline_id(save)}.json",
                            {**kept, "settled": [*kept.get("settled", ()), rec["output"]]})


def attach(state: dict, rec: dict, start: str | None = None) -> dict:
    """Give the page the draft of the version it opens, mark the earlier versions that have one, and hand over changes
    that an agent's newer version lacks."""
    stored = _stored(rec)
    state["timeline_id"] = timeline_id(rec)
    state["draft"] = stored.pop(state["timeline_id"], None)
    if state["draft"]:
        state["draft"].pop("save", None)
    for row, save in zip(state["history"], reversed(rec.get("history") or [])):
        if stored and (kept := stored.pop(timeline_id(save), None)):
            row["draft"] = kept["time"]
    if not state["draft"] and (found := waiting(rec, start)):
        origin, save, kept = found
        try:
            before = {"request": save["request"], "timeline": save.get("timeline") or timeline.normalize(save["request"])}
        except (OSError, ValueError):
            return state  # its footage moved
        movie = Path(origin["output"]).name if origin["output"] != rec["output"] else ""
        state["waiting"] = {"on": f"{movie} {save.get('id', '')}".strip(), "time": kept["time"],
                            "changes": kept["changes"], **timeline_diff.places(before, rec)}
    return state


def of(rec: dict) -> dict:
    """The changes to this version that are not saved: when the user made the last one, and what a save would send."""
    return _stored(rec).get(timeline_id(rec)) or {} if _folder(rec).is_dir() else {}


def pending_movie(rec: dict) -> str | None:
    """Name the movie with changes Studio would offer on opening this version."""
    if of(rec):
        return rec["output"]
    if pending := waiting(rec):
        return pending[0]["output"]
    if (old := rec.get("renamed")) and not Path(old).exists() and of({**rec, "output": old}):
        return old


def follow(old: str, rec: dict):
    """A renamed movie takes its drafts along, also to the name of an earlier one. A copy leaves them with the original."""
    if not Path(old).exists():
        for draft in _folder({"output": old}).glob("[!.]*.json"):
            to = _folder(rec) / draft.name
            to.parent.mkdir(parents=True, exist_ok=True)
            draft.replace(to)
