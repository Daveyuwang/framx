"""Keep decoded comparisons with the exact pair of local movies that produced them."""
import hashlib
from pathlib import Path

from . import render, revision, timeline_diff


def summary(diff):
    keys = ("verification", "rules", "first_review", "coverage", "tolerances")
    return {**{k: diff[k] for k in keys}, "changes": diff["changes"][:12], "total_changes": len(diff["changes"])}


def save(previous, saved, movie, diff, edits):
    """Keep the playback windows in the local record. Never include temporary render paths."""
    path, rec = previous
    report = {k: diff[k] for k in ("verification", "first_review", "alignment", "tolerances", "coverage")}
    # An edit with many transients can have thousands of changes. Bound what travels with the project.
    count = len(diff["changes"])
    report.update(total_changes=count, changes=diff["changes"][:128], highlights=diff.get("highlights", []),
                  rules=[{**r, "changes": r["changes"][:128]} for r in diff["rules"]])
    base, candidate = ({"duration_s": diff[k]["duration_s"]} for k in ("base", "candidate"))
    if count <= 128:
        report["queue"] = revision.review_queue(diff)
    else:
        report["queue"] = [{**diff["first_review"]}]
    return {"base": {**base, "output": str(path), "version": str(rec["mtime"]),
                     "digest": rec.get("movie_hash") or render._movie_hash(path)},
            "candidate": {**candidate, "version": str(saved["mtime"]),
                          "digest": saved.get("movie_hash") or render._movie_hash(movie)},
            "edits": edits[:timeline_diff.SHOWN], "total_edits": len(edits), "report": report}


def lined_up(before, after):
    """Where two movies show the same moments, by the edits framx made them from. None for files it did not make, or that
    changed since."""
    from . import review
    sides = []
    for path in (before, after):
        path = Path(path).expanduser().resolve()
        try:
            rec = review.record(path)
        except (LookupError, OSError, ValueError):
            return None
        if rec.get("outside") or str(rec["mtime"]) != str(path.stat().st_mtime_ns):
            return None
        sides.append(rec["timeline"])
    return timeline_diff.aligned(*sides)


def stamp(stat):
    """Pin range requests to the files verified when the user opened the comparison."""
    values = stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns
    return hashlib.sha256(str(values).encode()).hexdigest()[:24]


def _verified(path, side):
    stat = path.stat()
    tag = stamp(stat)
    if (path.resolve() != path or not path.is_file() or str(stat.st_mtime_ns) != side["version"]
            or render._movie_hash(path) != side["digest"] or stamp(path.stat()) != tag):
        raise ValueError(f"{path.name} changed since the comparison. Compare the current files again.")
    return {"stamp": tag, "duration_s": side["duration_s"], "name": path.name}


def read(rec, *, playback=False):
    """Report a verdict only when the original two exports are still available byte-for-byte."""
    data = rec.get("revision")
    if not data:
        return None
    path = Path(rec["output"])
    base = data["base"]
    parent = Path(base["output"])
    info = {"base": str(parent), "version": base["version"], "available": False}
    try:
        if rec.get("outside") or str(rec["mtime"]) != data["candidate"]["version"]:
            raise ValueError("This edit has new changes. Compare the current files again.")
        first = _verified(parent, base)
        second = _verified(path, data["candidate"])
        if stamp(parent.stat()) != first["stamp"]:
            raise ValueError("The previous movie changed during verification.")
    except (ValueError, OSError) as exc:
        if isinstance(exc, OSError):
            return {**info, "reason": "One of the compared files moved or is no longer readable."}
        return {**info, "reason": str(exc)}
    report = data["report"]
    edits = {"edits": data["edits"], "total_edits": data["total_edits"]}
    if playback:
        return {**report, **edits, "base": first, "candidate": second, "available": True}
    return {**info, **edits, **summary(report), "total_changes": report["total_changes"], "available": True}
