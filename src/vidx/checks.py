"""Findings shared by the editor and the text report. A position is in the finished video, in seconds."""
import json
import re
from pathlib import Path

from . import edit, feedback


def _track(label: str) -> dict | None:
    match = re.fullmatch(r"(audio|video clip) ([1-9]\d*)", label)
    if match:
        return {"kind": "audio" if match[1] == "audio" else "video", "index": int(match[2]) - 1}
    return None


def finding(title: str, detail: str, at: float | None = None, end: float | None = None, *, track: str | None = None) -> dict:
    issue = {"title": title, "detail": detail, "at": at, "end": end}
    if track:
        issue.update(detail=f"{track}: {detail}", track=_track(track))
    return issue


def as_text(result: dict) -> str:
    issues = result["findings"]
    if issues:
        n = len(issues)
        lines = [f"NOT READY: {n} problem{'' if n == 1 else 's'} to fix before you hand the video over "
                 "(fix each and render again, or tell the user which one you leave and why):"]
        lines.extend(f"{i}. {issue['detail']}" for i, issue in enumerate(issues, 1))
        if result["note"]:
            lines.append(result["note"])
    else:
        lines = ["READY: no problems found"]
    if result.get("notice"):
        lines += ["", result["notice"]]
    return "\n".join([*lines, "", "measurements:", *result["measurements"]])


def cache_path(record: Path) -> Path:
    return edit.cache_dir() / "checks" / record.name


def latest(record: Path, version: str) -> dict | None:
    path = cache_path(record)
    if path.exists():
        try:
            result = json.loads(path.read_text())
            if result["version"] == version:
                for issue in result["findings"]:
                    # Earlier reports carry the numbered track only in the CLI detail.
                    if "track" not in issue and (track := _track(issue["detail"].partition(":")[0])):
                        issue["track"] = track
                return result
        except (OSError, ValueError, KeyError, TypeError):
            return None
    return None


def save(video: Path, record: Path, result: dict):
    with feedback.locked():
        if str(video.stat().st_mtime_ns) != result["version"]:
            raise ValueError("The video changed during the check. Check the new render.")
        feedback._write(cache_path(record), result)
