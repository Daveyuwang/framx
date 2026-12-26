"""Findings shared by the editor and the text report. A position is in the finished video, in seconds.

Every finding has a kind, and the kind's tier says whether the user may accept the problem as it is: never (the file
is broken, or the captions say or show the wrong thing), for one render (clip), or also for later renders whose
purpose is like this one's (purpose; for now only a still picture). The agent may ask the user to accept one; only
the user accepts, in the app. Accepted problems are applied whenever a report is read, so the text report, the app
and the saved report agree without a new check, and forgetting an acceptance brings the problem back at once."""
import json
import re
import time
from pathlib import Path

from . import lessons, memory, storage

TIERS = {
    # never: the file is broken or its captions are wrong
    "frames_missing": "never", "transparency_lost": "never", "changed_after": "never", "clipped_sound": "never",
    "caption_unread": "never", "caption_words": "never", "caption_carryover": "never", "caption_timing": "never",
    "shot_stale": "never",
    # clip: the user may accept it for this render, after watching it
    "caption_listen": "clip", "clipped_word": "clip", "flash": "clip", "subject_cut": "clip", "dead_air": "clip",
    "covers_captions": "clip", "cue_lost": "clip", "face_shows": "clip",
    "shot_preview": "clip", "shot_source_changed": "clip", "shot_timing": "clip",
    # purpose: what clips for some purposes may want
    "still_picture": "purpose", "missing_subtitle": "purpose", "caption_under_buttons": "purpose",
    "music_off_bar": "purpose", "music_mid_phrase": "purpose",
}
LIKE_THIS = {"still_picture"}  # kinds the user may accept for later renders whose purpose is like this one's


def tier(kind: str | None) -> str:
    return TIERS.get(kind, "never")


def _track(label: str) -> dict | None:
    match = re.fullmatch(r"(audio|video clip|overlay) ([1-9]\d*)", label)
    if match:
        kind = "video" if match[1] == "video clip" else match[1]
        return {"kind": kind, "index": int(match[2]) - 1}
    return None


def finding(title: str, detail: str, at: float | None = None, end: float | None = None, *, kind: str,
            track: str | None = None, **facts) -> dict:
    """The title and detail are for the agent. The page words the problem itself (ui/problems.js), from its kind, its
    times and these facts, such as the word a cut clips."""
    issue = {"title": title, "detail": detail, "at": at, "end": end, "kind": kind}
    if track:
        issue.update(detail=f"{track}: {detail}", track=_track(track))
    if facts:
        issue["facts"] = facts
    return issue


def _span(issue: dict) -> str:
    if issue["at"] is None:
        return ""
    return f" at {issue['at']:.1f}-{issue['end']:.1f} s" if issue["end"] is not None else f" at {issue['at']:.2f} s"


def as_text(result: dict) -> str:
    issues, accepted = result["findings"], result.get("accepted") or []
    if issues:
        n = len(issues)
        # the problems the agent may still ask about: ones the user may accept for this render, not asked about yet
        can = [str(i) for i, x in enumerate(issues, 1) if "clip" in (x.get("scopes") or []) and not x.get("asked")]
        offer = "" if not can else (f"; you can ask the user to accept problem {', '.join(can[:-1])}"
                                    f"{' or ' if len(can) > 1 else ''}{can[-1]} with ask_to_accept if you leave it")
        lines = [f"NOT READY: {n} problem{'' if n == 1 else 's'} to fix before you hand the video over "
                 f"(fix each and render again, or tell the user which one you leave and why{offer}):"]
        lines.extend(f"{i}. {issue['detail']}{_asked(issue)}" for i, issue in enumerate(issues, 1))
        if result.get("note"):
            lines.append(result["note"])
    elif accepted:
        n = len(accepted)
        lines = [f"READY: nothing left to fix; {n} problem{'' if n == 1 else 's'} the user accepted "
                 f"{'is' if n == 1 else 'are'} listed below"]
    else:
        lines = ["READY: no problems found"]
    if accepted:
        lines.append("accepted by the user, not fixed (say so when you hand over):")
        for x in accepted:
            how = f'for clips like "{x["like"]}"' if x["scope"] == "purpose" else "for this clip"
            mine = f'; this render\'s purpose is "{result["purpose"]}"' if x["scope"] == "purpose" else ""
            lines.append(f"- [{x['exception']}] {x['title']}{_span(x)}: accepted {how} in the framx editor on "
                         f"{x['decided']['time']}{mine}")
    if result.get("notice"):
        lines += ["", result["notice"]]
    return "\n".join([*lines, "", "measurements:", *result["measurements"]])


def _asked(issue: dict) -> str:
    ask = issue.get("asked")
    if not ask:
        return ""
    if ask["state"] == "declined":
        return f" (the user declined to accept it [{ask['id']}])"
    return f" (you asked the user to accept it [{ask['id']}]; it stays until they do)"


def cache_path(record: Path) -> Path:
    return storage.cache_dir() / "checks" / record.name


def load_record(path: Path, version: int, *, video: Path | None = None) -> dict | None:
    """The render at this path and time, or the exact export now occupying the path.
    Checking a copy must not register it for overwriting or move any history or drafts."""
    try:
        rec = storage.read_json(path)
        if isinstance(rec, dict) and rec.get("mtime") == version:
            return rec
    except (OSError, ValueError, TypeError):
        pass
    if video is not None:
        from .render import moved_record
        if (rec := moved_record(video)) and rec["mtime"] == version:
            return rec
    return None


def latest(record: Path, version: str, *, rec: dict | None = None) -> dict | None:
    """The saved report of this version of a render, with the problems the user accepted applied."""
    try:
        result = json.loads(cache_path(record).read_text())
        if result["version"] != version:
            return None
        for issue in result["findings"]:
            # Earlier reports carry the numbered track only in the CLI detail.
            if "track" not in issue and (track := _track(issue["detail"].partition(":")[0])):
                issue["track"] = track
        # A copy may have no local edit record, and another export can keep its timestamp.
        if checked := result.pop("checked_output", None):
            rec = rec or load_record(record, int(version), video=Path(checked))
            if not rec or rec.get("movie_hash") != result.pop("checked_hash", None):
                return None
        else:  # reports saved before 0.11.1 only describe the original path
            rec = rec or json.loads(record.read_text())
            if rec.get("renamed"):
                return None
        output = rec["output"] if str(rec.get("mtime")) == version else None
        purpose = (rec.get("settings") or {}).get("purpose")
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return apply(result, output, purpose)


def save(video: Path, record: Path, result: dict):
    with storage.locked():
        if str(video.stat().st_mtime_ns) != result["version"]:
            raise ValueError("The video changed during the check. Check the new render.")
        storage.write_json(cache_path(record), result)


def numbers_path(record: Path) -> Path:
    return cache_path(record).with_suffix(".numbers.json")


def numbered(video, result: dict):
    """Keep which problem each number of the agent's report names, for ask(). Only the agent's check_video writes
    this, so a check run from the app or a decision there since does not move the numbers."""
    record = storage.record_path(Path(video).expanduser().resolve())
    with storage.locked():
        try:
            saved = json.loads(cache_path(record).read_text())["version"]
        except (OSError, ValueError, KeyError, TypeError):
            return  # not a render framx made: nothing in it can be asked about
        if saved == result["version"]:
            storage.write_json(numbers_path(record), {"version": result["version"],
                                                   "keys": [_key(x) for x in result["findings"]]})


# --- problems the user accepts ---

def _key(issue: dict) -> list:
    """What names one finding of a report: its kind, track, span, title and detail. Two problems of one kind may share
    a span, such as two words on one caption line or two text overlays shown together."""
    return [issue.get("kind"), issue.get("track"), issue.get("at"), issue.get("end"), issue["title"], issue["detail"]]


def _near(key: list, issue: dict) -> bool:
    """Whether a finding may be the one `key` names, placed a little differently by a new check of the same file: the
    same kind, track and title, and a span that overlaps (a time within 0.05 s)."""
    kind, track, at, end, title = key[:5]
    if [kind, track, title] != [issue.get("kind"), issue.get("track"), issue["title"]]:
        return False
    if at is None or issue["at"] is None:
        return at == issue["at"]
    if end is None or issue["end"] is None:
        return abs(at - issue["at"]) <= 0.05
    return at < issue["end"] and issue["at"] < end


def _pairs(items: list[dict], findings: list[dict], output: str | None, version: str) -> list[dict | None]:
    """The ask or decision about each finding of a render's report, or None. An item is about the finding its key
    names, or else about the one finding near it. Each item is about one finding at most and each finding has one item
    at most, so a decision never covers a problem the user did not choose."""
    pairs: list[dict | None] = [None] * len(findings)
    mine = [x for x in items if x["scope"] == "clip" and x["output"] == output and x["version"] == version]
    for exact in (True, False):
        for x in mine:
            hits = [i for i, f in enumerate(findings) if (_key(f) == x["key"] if exact else _near(x["key"], f))]
            free = [i for i in hits if pairs[i] is None]
            if free and (exact or len(hits) == 1) and not any(p is x for p in pairs):
                pairs[free[0]] = x
    return pairs


def refusal(issue: dict, scope: str, purpose: str | None) -> str | None:
    """Why the user may not accept this finding for `scope` ("clip": this render; "purpose": later renders whose
    purpose is like this one's), or None when they may."""
    kind = issue.get("kind")
    if tier(kind) == "never":
        return "cannot be accepted: a video is not handed over with this kind of problem, so fix it"
    if scope not in ("clip", "purpose"):
        return "scope: clip or purpose"
    if scope == "purpose" and kind not in LIKE_THIS:
        return "can be accepted for this clip only"
    if scope == "purpose" and not purpose:
        return "can be accepted for clips like this only when the render has a purpose"
    if kind == "caption_under_buttons" and (memory.platforms(purpose)[0] & {"TikTok", "Instagram", "YouTube Shorts"}
                                            or re.search(r"\breels?\b|\bshorts\b|\btik[ -]?toks?\b|\binstagrams?\b|\big\b",
                                                      purpose or "", re.I)):
        return "cannot be accepted for a video for TikTok, Instagram, Reels or Shorts, where the app's buttons cover the captions"
    return None


def apply(result: dict, output: str | None, purpose: str | None) -> dict:
    """A report with the user's decisions: a finding the user accepted moves to "accepted", with the exception that
    accepts it; any other stays, with the scopes the user may accept it for and the agent's ask about it, if any.
    "asked" lists the asks the user has not answered. Only a render framx made (`output`; None for any other file) can
    have accepted problems."""
    items = memory.exceptions()["exceptions"] if output else []
    findings, accepted, asked = [], [], []
    for issue, mine in zip(result["findings"], _pairs(items, result["findings"], output, result["version"])):
        hit = mine if mine and mine["state"] == "accepted" else next(
            (x for x in items if x["scope"] == "purpose" and x["state"] == "accepted" and x["kind"] == issue.get("kind")
             and memory.like(x["purpose"], purpose)), None)
        if hit:
            accepted.append({**issue, "exception": hit["id"], "scope": hit["scope"], "decided": hit["decided"],
                             "like": hit["purpose"] if hit["scope"] == "purpose" else None})
            continue
        issue = {**issue, "scopes": [s for s in ("clip", "purpose") if output and not refusal(issue, s, purpose)]}
        if mine and mine["asked"]:
            issue["asked"] = {"id": mine["id"], "state": mine["state"], **mine["asked"]}
            if mine["state"] == "asked":
                asked.append(mine["id"])
        findings.append(issue)
    # the note about kinds left in earlier videos names only the kinds still open; a report saved without "lessons" keeps its note
    note = lessons.note(findings, left=result["lessons"]) if "lessons" in result else result.get("note")
    return {**result, "findings": findings, "accepted": accepted, "asked": asked, "purpose": purpose, "note": note}


def rendered(video) -> tuple[str, str, str | None, dict]:
    """(output, version, purpose, latest report) of a video framx rendered and checked, as the file is now."""
    v = Path(video).expanduser().resolve()
    if not v.is_file():
        raise FileNotFoundError(f"{video}: no such file")
    mtime, record = v.stat().st_mtime_ns, storage.record_path(v)
    rec = load_record(record, mtime, video=v)
    if not rec:
        raise ValueError(f"{v.name} is not a render framx made, or it changed since without adopt: only problems in a "
                         "framx render can be accepted")
    version = str(mtime)
    report = latest(record, version, rec=rec)
    if report is None:
        raise ValueError(f"{v.name} has not been checked since this render: run check_video, whose report numbers "
                         "the problems")
    return rec["output"], version, (rec.get("settings") or {}).get("purpose"), report


def _decide(output: str, version: str, key: list, purpose: str | None, state: str, why: str | None = None,
            scope: str = "clip") -> dict:
    """Store the agent's ask (state "asked") or the user's decision ("accepted" or "declined") on the open finding
    `key` names in the latest check of one render; a decision answers the ask about it, if any. Exceptions for a
    render that is another version now, or was removed, are dropped; ones for a file that cannot be reached stay."""
    now = time.strftime("%Y-%m-%d %H:%M")
    with storage.locked():  # the report is read under the lock, so two asks or decisions never take one finding
        same = [x for x in (latest(storage.record_path(output), version) or {"findings": []})["findings"] if _key(x) == key]
        if not same:
            raise LookupError("That problem is not open in the latest check of this render.")
        # findings that are the same in every way are asked about one at a time; a decision takes the first
        issue = next((x for x in same if not x.get("asked")), same[0]) if state == "asked" else same[0]
        prof = memory.exceptions()
        prof["exceptions"] = [x for x in prof["exceptions"] if not memory.stale(x)]
        mine = next((x for x in prof["exceptions"] if x["id"] == (issue.get("asked") or {}).get("id")), None)
        if state == "asked":
            if mine:
                raise ValueError(f"the user declined to accept it [{mine['id']}]: fix it, or tell the user why you leave it"
                                 if mine["state"] == "declined" else
                                 f"you asked already [{mine['id']}]: it stays a problem until the user answers in the framx app")
            item = memory.add(prof, "exceptions", {
                "scope": "clip", "kind": issue["kind"], "output": output, "version": version, "key": key,
                "purpose": purpose, "asked": {"why": why, "time": now}, "state": "asked", "decided": None})
        elif not mine and state == "declined":
            raise ValueError("The agent has not asked to leave this problem, so there is nothing to decline.")
        else:
            item = mine or memory.add(prof, "exceptions", {
                "scope": scope, "kind": issue["kind"], "output": output, "version": version, "key": key,
                "purpose": purpose, "asked": None, "state": state, "decided": None})
            item.update(scope=scope, purpose=purpose, state=state, decided={"by": "editor", "time": now})
        storage.write_json(storage.data_dir() / "exceptions.json", prof)
    return item


def ask(video, number: int, why: str) -> str:
    """The agent asks the user to accept problem `number` of its latest check_video report on a render, for `why`. It
    only asks: the problem stays until the user accepts it in the app."""
    why = " ".join(str(why or "").split())
    if not why:
        raise ValueError("why: say in a sentence or two why you leave the problem")
    if len(why) > 300:
        raise ValueError(f"why: at most 300 characters, not {len(why)}")
    output, version, purpose, report = rendered(video)
    try:
        shown = json.loads(numbers_path(storage.record_path(output)).read_text())
    except (OSError, ValueError):
        shown = None
    if not shown or shown["version"] != version:
        raise ValueError(f"{Path(output).name} has not been checked since this render: run check_video, whose report "
                         "numbers the problems")
    keys = shown["keys"]
    if not 1 <= number <= len(keys):
        raise ValueError(f"problem: the number of a problem in your latest check_video report of {Path(output).name}, "
                         + (f"1 to {len(keys)}" if keys else "which had none"))
    issue = next((x for x in report["findings"] if _key(x) == keys[number - 1]), None)
    if issue is None:
        raise ValueError(f"problem {number} ({keys[number - 1][4]}) is no longer open: the user accepted it, or the "
                         "video was checked again, since your check_video. Run check_video again for the problems "
                         "open now")
    if why_not := refusal(issue, "clip", purpose):
        raise ValueError(f"problem {number} ({issue['title']}) {why_not}")
    item = _decide(output, version, _key(issue), purpose, "asked", why=why)
    return (f"asked the user to accept problem {number} ({issue['title']}{_span(issue)}) as [{item['id']}]. It stays a "
            "problem, and check_video says NOT READY, until the user accepts it in the framx app (Checks for that "
            "clip). Tell the user what you asked and why.")


def decide(video, version, key: list, accept: bool, scope: str = "clip") -> dict:
    """The user's decision in the app on a finding of the latest check of a render, given by its key (kind, track,
    at, end, title, detail): accept it for `scope`, or decline the agent's ask. Returns the report as it now reads."""
    output, now, purpose, report = rendered(video)
    if str(version) != now:
        raise ValueError("The video changed since this check. Reopen the clip to review the new render.")
    key = list(key or [])
    issue = next((x for x in report["findings"] if _key(x) == key), None)
    if issue is None:
        raise LookupError("That problem is not open in the latest check of this render.")
    if accept and (why_not := refusal(issue, scope, purpose)):
        raise ValueError(f"{issue['title']} {why_not}.")
    _decide(output, now, key, purpose, "accepted" if accept else "declined", scope=scope if accept else "clip")
    return latest(storage.record_path(output), now)
