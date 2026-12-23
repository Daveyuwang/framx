"""What framx learns from its own checks: which kinds of problems agents leave unfixed.

Every check_video run is logged with the problems it found, by kind, and apart from them the kinds the user
accepted. The log's "kinds" names only kinds framx 0.4 knows, since it reads the same log; "found" names them all.
The last check of a video, read with what the user accepted or forgot in the app since, is what was handed over,
so a kind that a check found and the last check still found was left. A kind left in two videos or more, and in at
least half the videos where it came up, is a pattern: check_video says so when it finds that kind again, profile
warns the agent before it plans, and `framx lessons` lists them for whoever improves framx, since a hint agents keep
ignoring is a hint framx should turn into support, and so is a kind users keep accepting."""
import json
import re
import time
from pathlib import Path

from . import feedback, storage

KINDS = (  # (kind, how it reads, what a problem's text says)
    ("caption_words", "wrong caption words", r"wrong caption words|could not settle"),
    ("caption_carryover", "captions staying past a cut", r"stays on screen past a cut"),
    ("clipped_word", "cut edges that clip a word", r"cuts into ['\"]|while it is still loud"),
    ("caption_timing", "captions out of time with the speech", r"out of time with the speech"),
    ("caption_unread", "captions the check could not read", r"could not read the captions"),
    ("clipped_sound", "distorted, clipped sound", r"the sound is clipped"),
    ("dead_air", "dead air inside the video", r"dead air"),
    ("missing_subtitle", "lines in another language without subtitles", r"has no subtitle"),
    ("music_off_bar", "music joined between bar lines", r"between bar lines"),
    ("music_mid_phrase", "music joined inside a sung phrase", r"middle of a sung phrase"),
    ("subject_cut", "a subject cut by the frame's edge", r"cut by the frame's"),
    ("still_picture", "a picture that stands still under the voice", r"the picture stands still for"),
    ("frames_missing", "frames missing from the delivered file", r"frames are missing"),
    ("transparency_lost", "an overlay's transparent parts drawn opaque", r"drawn opaque"),
)
READS = {k: r for k, r, _ in KINDS} | {  # kinds only a finding carries, which no regex reads from its text
    "caption_listen": "caption words nobody has listened to again", "changed_after": "a render changed without adopt",
    "flash": "a few frames of another shot at a cut", "caption_under_buttons": "captions under a phone app's buttons",
    "covers_captions": "captions and other text or a waveform over each other",
    "face_shows": "a face that should be hidden",
    "cue_lost": "a pinned sound cue whose moment was cut out",
    "shot_preview": "preview-stage shot frames in a delivery",
    "shot_stale": "shot frames that changed on disk after the render",
    "shot_source_changed": "shot project files changed after the take was rendered",
    "shot_timing": "a linked shot whose approved timing moved or protected range was trimmed"}


OLD = {k for k, _, _ in KINDS} | {"other"}  # the kinds framx 0.4 knows
AS_OLD = {"caption_listen": "caption_words"}  # how framx 0.4 reads a kind it does not know, from the problem's text


def kind(problem: str | dict) -> str:
    """A problem's kind: the one a finding carries, else read from its text (for logs and reports from before)."""
    if isinstance(problem, dict):
        return problem.get("kind") or kind(problem["detail"])
    return next((k for k, _, pat in KINDS if re.search(pat, problem)), "other")


def log(video, problems: list, purpose: str | None, accepted: list = ()):
    """Record one check of a rendered video: the problems it found (findings or their text) and, apart from them,
    the ones the user accepted."""
    kinds = sorted({kind(p) for p in problems})
    old = sorted({k if k in OLD else AS_OLD.get(k, "other") for k in kinds})
    with storage.locked():
        with (storage.data_dir() / "checks.jsonl").open("a") as f:
            f.write(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "video": str(Path(video).expanduser().resolve()),
                                "purpose": purpose, "kinds": old, "found": kinds, "n": len(problems),
                                "accepted": sorted({kind(p) for p in accepted})}) + "\n")


def found(row: dict) -> list[str]:
    """The kinds a logged check found and left open: "found", or "kinds" in a row from before it."""
    return row.get("found", row["kinds"])


def checks() -> list[dict]:
    path = storage.data_dir() / "checks.jsonl"
    with storage.locked():
        if not path.exists():
            return []
        out = []
        for line in path.read_text().splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                if isinstance(row, dict) and "video" in row and "kinds" in row:
                    out.append(row)
            except ValueError:
                continue
        return out


def _now(row: dict, accepted: list[dict]) -> tuple[set, set]:
    """The kinds a logged check left and the ones the user accepted, as the video's saved report reads now: the user
    may have accepted a problem in the app since, or forgotten one."""
    left, done = set(found(row)), set(row.get("accepted", []))
    if done or any(x["kind"] in left and (x["output"] == row["video"] if x["scope"] == "clip"
                                          else feedback.like(x["purpose"], row.get("purpose"))) for x in accepted):
        from .checks import latest
        from .render import record_path
        try:
            report = latest(record_path(row["video"]), str(Path(row["video"]).stat().st_mtime_ns))
        except OSError:
            report = None
        if report:  # None when the file changed since its last check
            return {kind(x) for x in report["findings"]}, {kind(x) for x in report["accepted"]}
    return left, done


def summary(exclude=None) -> dict:
    """Per kind: the videos where a check found it, the ones whose last check no longer did, the ones left, and the
    ones the user accepted, in the last check or in the app since."""
    skip = str(Path(exclude).expanduser().resolve()) if exclude else None
    first, last = {}, {}
    for c in checks():
        if skip and c["video"] == skip:
            continue
        first.setdefault(c["video"], set()).update(found(c), c.get("accepted", []))
        last[c["video"]] = c
    out, waived = {}, feedback.accepted()
    for video, seen in first.items():
        left, accepted = _now(last[video], waived)
        for k in seen:
            row = out.setdefault(k, {"found": 0, "fixed": 0, "left": 0, "accepted": 0, "videos": []})
            row["found"] += 1
            row["left" if k in left else "accepted" if k in accepted else "fixed"] += 1
            row["videos"].append(Path(video).name)
    return out


def patterns(exclude=None) -> dict:
    return {k: r for k, r in summary(exclude=exclude).items() if k != "other" and r["left"] >= 2 and r["left"] >= r["found"] / 2}


def left_before(problems: list, exclude=None) -> dict[str, str]:
    """Per kind of these problems that is a pattern, how often it was left in earlier videos, as note() says it."""
    p = patterns(exclude=exclude)
    return {k: f"{READS[k]} were left in {p[k]['left']} of {p[k]['found']} earlier videos"
            for k in sorted({kind(x) for x in problems} & set(p))}


def note(problems: list, exclude=None, left: dict[str, str] | None = None) -> str | None:
    """What check_video adds when problems still open are of kinds that were left before: `left` is left_before()'s
    answer, saved with a report when it was checked; without it, the patterns as they are now."""
    left = left_before(problems, exclude) if left is None else left
    said = "; ".join(left[k] for k in sorted({kind(x) for x in problems}) if k in left)
    if not said:
        return None
    return f"These kinds of problems have been handed over unfixed before ({said}). Fix them this time, or tell the user plainly."


def warning() -> str | None:
    """What profile tells the agent before it plans."""
    p = patterns()
    if not p:
        return None
    return ("problems earlier videos were handed over with, so plan to avoid them: "
            + "; ".join(f"{READS[k]} (left in {r['left']} of {r['found']} videos)" for k, r in sorted(p.items(), key=lambda x: -x[1]["left"])))


def report() -> str:
    """For whoever improves framx: how agents dealt with each kind of problem."""
    s = summary()
    if not s:
        return "no checks logged yet"
    lines = [f"{len({c['video'] for c in checks()})} videos checked, {len(checks())} checks. Per kind of problem: videos where a "
             "check found it, fixed by the last check, left, accepted by the user:"]
    for k, r in sorted(s.items(), key=lambda x: (-x[1]["left"], -x[1]["found"])):
        flag = "  <- left often: make framx handle this, not only report it" if k in patterns() else ""
        lines.append(f"- {READS.get(k, k)}: found {r['found']}, fixed {r['fixed']}, left {r['left']}, "
                     f"accepted {r['accepted']}{flag}")
    return "\n".join(lines)
