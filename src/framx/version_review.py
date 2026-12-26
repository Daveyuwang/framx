"""Choose a few common output frames without running another check or reading any media."""
from typing import NamedTuple

from . import captioning, framing, timeline


class _Event(NamedTuple):
    reason: str
    start: int
    stop: int
    target: dict
    length: int = 0


def _writing(request, n):
    # Studio indexes authored lines in request order, before normalization sorts them.
    rate = timeline.rate(n)
    for i, layer in enumerate(n["overlays"]):
        if layer["kind"] == "text":
            span = captioning.text_frames(layer["start"], layer["end"], rate)
            reason = "name_plate" if layer.get("style") == "lower-third" else "title"
            yield _Event(reason, *span, {"kind": "overlay", "index": i})
    for i, clip in enumerate(n["video"]):
        if clip["kind"] == "title":
            a = clip["start"]
            yield _Event("title", a, a + clip["frames"], {"kind": "video", "index": i})
    for i, line in enumerate(request.get("subtitles") or []):
        span = captioning.subtitle_frames(float(line["start"]), float(line["end"]), rate)
        yield _Event("subtitle", *span, {"kind": "subtitle", "index": i}, len(line["text"].strip()))


def _priority(event):
    # Use the same order when choosing a frame and selecting one of several overlapping layers.
    return -event.length, event.stop - event.start, event.start


def current_points(rows, points):
    """Only show findings for files that still match the export."""
    if not points or all(row["stale"] for row in rows):
        return []
    current = [p for p in points if p.get("row") is None or not rows[p["row"]]["stale"]]
    # The other sizes can still show this moment, without the revised file's finding.
    return current or [{**{k: points[0][k] for k in ("frame", "at", "targets")}, "reason": "sample"}]


def _target(n, events, frame, reason, issue):
    if issue:
        if track := issue.get("track"):
            return track
        if "caption" in issue.get("kind", "") or "subtitle" in issue.get("kind", ""):
            reason = "subtitle"
    active = (e for e in events if e.start <= frame < e.stop and reason in (e.reason, "requested"))
    if event := min(active, key=_priority, default=None):
        return event.target
    for i, clip in reversed(list(enumerate(n["video"]))):
        if clip["start"] <= frame < clip["start"] + clip["frames"]:
            return {"kind": "video", "index": i}


def moments(rows, plans, times=None):
    """Return the initial columns and a separate index of every timed finding, including repeats."""
    clock = plans[0][1]
    fps, count = timeline.rate(clock), clock["frames"]
    writing = [list(_writing(request, n)) for request, n in plans]

    def point(frame, reason, at=None, row=None, issue=None):
        targets = [_target(n, writing[i], frame, reason, issue if row == i else None)
                   for i, (_, n) in enumerate(plans)]
        # Seek inside the held frame even for fractional frame rates.
        return {"frame": frame, "at": at if at is not None else float((frame + .5) / fps),
                "reason": reason, "targets": targets}

    reports = []
    for i, row in enumerate(rows):
        for j, issue in enumerate(row.get("check", {}).get("findings") or []):
            at, end = issue.get("at"), issue.get("end")
            if at is not None:
                mid = (at + end) / 2 if end is not None and end > at else at
                frame = min(count - 1, max(0, int(mid * fps + 1e-7)))
                reports.append(dict(point(frame, "finding", row=i, issue=issue), row=i, finding=j))

    if times is not None:
        frames = framing.check_times(times, clock, len(rows))
        return [point(f, "requested", t) for f, t in zip(frames, times)], reports

    chosen = []
    for report in reports:
        if all(abs(p["frame"] - report["frame"]) >= fps / 4 for p in chosen):
            chosen.append(report)
            if len(chosen) == 3:
                return chosen, reports

    # Cover each kind first, then any remaining short titles or plates. Never count a label as a finding.
    def add_label(kinds):
        options = (e for events in writing for e in events if e.reason in kinds and e.start < min(count, e.stop)
                   and not any(e.start <= p["frame"] < e.stop for p in chosen))
        if best := min(options, key=_priority, default=None):
            chosen.append(point((best.start + min(count, best.stop)) // 2, best.reason))
            return True
        return False

    for reason in ("name_plate", "title", "subtitle"):
        if len(chosen) < 3:
            add_label((reason,))
    while len(chosen) < 3:
        if not add_label(("name_plate", "title")):
            break

    # Keep the usual overview when there are no events. Otherwise fill the largest gaps.
    samples = list(dict.fromkeys(int(count * fraction) for fraction in (.15, .5, .87)))
    if chosen:
        samples.sort(key=lambda f: -min(abs(f - p["frame"]) for p in chosen))
    for frame in samples:
        if len(chosen) < 3 and all(abs(frame - p["frame"]) >= min(count / 8, fps / 2) for p in chosen):
            chosen.append(point(frame, "sample"))
    return chosen, reports
