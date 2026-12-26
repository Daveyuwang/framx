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


def _target(n, events, frame, reason, issue):
    if issue:
        if track := issue.get("track"):
            return track
        if "caption" in issue.get("kind", "") or "subtitle" in issue.get("kind", ""):
            reason = "subtitle"
    for event in events:
        if event.start <= frame < event.stop and reason in (event.reason, "requested"):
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
    # One representative per kind. A label or a long line is a reason to look, never a finding.
    for reason in ("name_plate", "title", "subtitle"):
        options = [event for events in writing for event in events
                   if event.reason == reason and event.start < min(count, event.stop)
                   and not any(event.start <= p["frame"] < event.stop for p in chosen)]
        if options and len(chosen) < 3:
            best = min(options, key=lambda e: (-e.length, e.stop - e.start, e.start))
            chosen.append(point((best.start + min(count, best.stop)) // 2, reason))

    # Keep the usual overview when there are no events. Otherwise fill the largest gaps.
    samples = list(dict.fromkeys(int(count * fraction) for fraction in (.15, .5, .87)))
    if chosen:
        samples.sort(key=lambda f: -min(abs(f - p["frame"]) for p in chosen))
    for frame in samples:
        if len(chosen) < 3 and all(abs(frame - p["frame"]) >= min(count / 8, fps / 2) for p in chosen):
            chosen.append(point(frame, "sample"))
    return chosen, reports
