"""Count turns with visible checks and tool calls without copying raw logs or arguments."""
from collections import Counter
from pathlib import Path
import posixpath
from urllib.parse import unquote, urlsplit
import argparse
import json
import re

from .evidence import COMMAND, SUBTITLES, calls, read

PROBE = re.compile(r"(?<![\w.-])ffprobe(?=['\"\s]|$)")
HELP = re.compile(r"(?:^|[\s/\"'])framx['\"]?(?: +[a-z][a-z-]+)? +(?:-h|--help)\b")
FULL = re.compile(r"(?:^|\s)--check[= ]+['\"]?full\b")


SKILL_HEADER = re.compile(r"^---\r?\nname: (framx|create-and-edit-video-with-framx)\r?\ndescription: ", re.M)


def flags(events):
    """Count each indicator at most once per message. Shell mentions need not be executed."""
    found = set()
    for event in events:
        if event.get("type") != "item.completed":
            continue
        item = event["item"]
        kind = item["type"]
        if kind == "command_execution":
            cmd = item["command"]
            # Two entry points can be read in one command or across separate calls.
            for name in SKILL_HEADER.findall(item.get("aggregated_output") or ""):
                found.add("app_guide" if name == "framx" else "edit_guide")
            if PROBE.search(cmd):
                found.add("ffprobe")
            if HELP.search(cmd):
                found.add("help")
            if any(FULL.search(m[2]) for m in COMMAND.finditer(cmd)):
                found.add("full")
        elif kind == "mcp_tool_call" and item.get("server") == "framx":
            if (item.get("arguments") or {}).get("check") == "full":
                found.add("full")
            result = item.get("result") or {}
            data = result.get("structured_content") or result.get("structuredContent") or {}
            if (item.get("tool") == "edit_video" and item.get("status") == "completed"
                    and not item.get("error") and not result.get("is_error") and not result.get("isError")
                    and isinstance(data, dict) and data.get("status") == "decoded"
                    and isinstance(data.get("resumed"), dict) and data["resumed"].get("version")
                    and data["resumed"].get("base") == (item.get("arguments") or {}).get("video")
                    and data["resumed"].get("base")):
                found.add("mcp_resumed")
                if data.get("renamed") is True:
                    found.add("mcp_renamed")
        elif kind == "tool_call" and item.get("tool", "").split("__")[-1] == "view_image":
            found.add("view_image")
    stats = calls(events)
    for name in stats["tools"]:
        found.add(name.split(".")[0])
    if stats["nonzero"]:
        found.add("error")
    if stats["skill_reads"]:
        found.add("skill")
    return sorted(found)


def linked_files(message, project):
    """Match inline Markdown links to project-relative names, without following links or opening paths."""
    result = set()
    for angle, raw in re.findall(r"\[[^\]\n]*\]\(\s*(?:<([^>\n]+)>|([^\s)]+))\s*\)", message):
        try:
            url = urlsplit(angle or raw)
        except ValueError:
            continue
        if url.scheme not in ("", "file") or url.netloc not in ("", "localhost"):
            continue
        target = posixpath.normpath(posixpath.join(str(project), unquote(url.path)))
        rel = posixpath.relpath(target, project)
        if not rel.startswith("../") and rel != "..":
            result.add(rel)
    return result


def reply_links(case, row, events, folder):
    """Compare the last agent message with the paths and digests at the time of the turn."""
    if not row["requested_files"]:
        return False
    text = next((e["item"].get("text", "") for e in reversed(events)
                 if e["type"] == "item.completed" and e["item"]["type"] == "agent_message"), "")
    project = Path((folder / "path").read_text().strip()) / "Movies"
    files = read(folder / str(row["turn"]) / "summary.json")["files"]
    links = linked_files(text, project)
    for movie in row["movies"]:
        matches = [p for p in links if Path(p).name == movie["file"] and files.get(p, {}).get("hash") == movie["sha256"]]
        if not matches:
            return False
        if case in SUBTITLES and row["turn"] < 3:
            lines = {str(Path(p).with_suffix(".srt")) for p in matches}
            if not lines.intersection(links, files):
                return False
    return bool(row["movies"])


def collect(data, doc):
    result = {}
    for arm, edition in (("alone", "plain"), ("framx", doc["edition"])):
        counts, rows = Counter(), {}
        for pair in doc["pairs"]:
            run = f"{pair['run']}-{pair['case']}"
            folder = data / f"{run}-{edition}"
            for row in pair[arm]["turns"]:
                turn = row["turn"]
                path = folder / str(turn) / "events.jsonl"
                with path.open() as f:
                    events = [json.loads(line) for line in f]
                stats = calls(events)
                if any(stats[k] != row[k] for k in stats):
                    raise ValueError(f"Log and measured row differ at {run} {arm} {turn}")
                steps = flags(events)
                if reply_links(pair["case"], row, events, folder):
                    steps.append("links")
                counts.update(steps)
                rows[f"{run}-{turn}"] = steps
        result[arm] = dict(turns=len(rows), counts=dict(counts), rows=rows)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("reports", nargs="+", type=Path)
    args = parser.parse_args()
    print(json.dumps({p.stem: collect(args.data, read(p)) for p in args.reports}, sort_keys=True, indent=2))
