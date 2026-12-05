"""What framx learns from its own checks: which kinds of problems agents leave unfixed.

Every check_video run is logged with the problems it found, by kind. The last check of a video is what was
handed over, so a kind that a check found and the last check still found was left. A kind left in two videos
or more, and in at least half the videos where it came up, is a pattern: check_video says so when it finds
that kind again, profile warns the agent before it plans, and `framx lessons` lists them for whoever improves
framx, since a hint agents keep ignoring is a hint framx should turn into support."""
import json
import re
import time
from pathlib import Path

from . import feedback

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
READS = {k: r for k, r, _ in KINDS}


def kind(problem: str) -> str:
    return next((k for k, _, pat in KINDS if re.search(pat, problem)), "other")


def log(video, problems: list[str], purpose: str | None):
    """Record one check of a rendered video."""
    with feedback.locked():
        with (feedback.data_dir() / "checks.jsonl").open("a") as f:
            f.write(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "video": str(Path(video).expanduser().resolve()),
                                "purpose": purpose, "kinds": sorted({kind(p) for p in problems}), "n": len(problems)}) + "\n")


def checks() -> list[dict]:
    path = feedback.data_dir() / "checks.jsonl"
    with feedback.locked():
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


def summary(exclude=None) -> dict:
    """Per kind: the videos where a check found it, the ones whose last check no longer did, and the ones left."""
    skip = str(Path(exclude).expanduser().resolve()) if exclude else None
    first, last = {}, {}
    for c in checks():
        if skip and c["video"] == skip:
            continue
        first.setdefault(c["video"], set()).update(c["kinds"])
        last[c["video"]] = set(c["kinds"])
    out = {}
    for video, seen in first.items():
        for k in seen:
            row = out.setdefault(k, {"found": 0, "fixed": 0, "left": 0, "videos": []})
            row["found"] += 1
            row["left" if k in last[video] else "fixed"] += 1
            row["videos"].append(Path(video).name)
    return out


def patterns(exclude=None) -> dict:
    return {k: r for k, r in summary(exclude=exclude).items() if k != "other" and r["left"] >= 2 and r["left"] >= r["found"] / 2}


def note(problems: list[str], exclude=None) -> str | None:
    """What check_video adds when this check finds kinds of problems that were left before."""
    p = patterns(exclude=exclude)
    hit = sorted({kind(x) for x in problems} & set(p))
    if not hit:
        return None
    said = "; ".join(f"{READS[k]} were left in {p[k]['left']} of {p[k]['found']} earlier videos" for k in hit)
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
             "check found it, fixed by the last check, left:"]
    for k, r in sorted(s.items(), key=lambda x: (-x[1]["left"], -x[1]["found"])):
        flag = "  <- left often: make framx handle this, not only report it" if k in patterns() else ""
        lines.append(f"- {READS.get(k, k)}: found {r['found']}, fixed {r['fixed']}, left {r['left']}{flag}")
    return "\n".join(lines)
