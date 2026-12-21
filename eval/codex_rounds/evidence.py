"""Summarize local trial snapshots without disclosing paths, prompts or session IDs."""
from pathlib import Path
import hashlib
import json
import re
from statistics import median

HERE = Path(__file__).resolve().parent
BRIEFS = json.loads((HERE / "briefs.json").read_text())
HOLDOUT = json.loads((HERE / "holdout.json").read_text())
ADDITIONAL = json.loads((HERE / "additional.json").read_text())
MIXED = json.loads((HERE / "mixed.json").read_text())
CASUAL = json.loads((HERE / "casual.json").read_text())
ALL_BRIEFS = BRIEFS | HOLDOUT | ADDITIONAL | MIXED | CASUAL
FILES = {
    **{name: (None, None, None) for name in CASUAL},
    "duet": ("Pair.mp4", "Swap.mp4", "Labels.mp4"),
    "reminder": ("Mail.mp4", "Inbox.mp4", "FAQ.mp4"),
    "bed": ("Music.mp4", "Late.mp4", "Nightfall.mp4"),
    "playlist": ("Playlist.mp4", "Sounds.mp4", "ParkPost.mp4"),
    "radio": ("Channel.mp4", "Second.mp4", "Broadcast.mp4"),
    "cutaway": ("Cut.mp4", "Later.mp4", "Short.mp4"),
    "survey": ("Survey.mp4", "Maine.mp4", "Floods.mp4"),
    "travel": ("Trip.mp4", "Coast.mp4", "Feed.mp4"),
    "invite": ("Tide.mp4", "Next.mp4", "Poster.mp4"),
    "trim": ("Excerpt.mp4", "Five.mp4", "Email.mp4"),
    "field": ("Sound.mp4", "Listen.mp4", None),
    "wild": ("Coastline.mp4", "Shore.mp4", "Waves.mp4"),
    "ride": ("RideCut.mp4", "Notice.mp4", "Post.mp4"),
    "quick": ("Flame.mp4", "Trim.mp4", "Fast.mp4"),
    "type": ("Open.mp4", "Sunday.mp4", "Wide.mp4"),
    "mix": ("Eight.mp4", "Dusk.mp4", "Send.mp4"),
}
SUBTITLES = {"field", "ride", "survey", "playlist", "reminder"}
TOOLS = ("prepare_edit", "edit_video", "deliver_versions", "render", "index_video", "transcript",
         "frames", "check_video", "search", "plan_cuts", "fix_words", "diff_video", "music", "narrate")
COMMAND = re.compile(r"(?:^|[\s/|;&('\"$])framx(?:['\"])?\s+([a-z][a-z_-]+)\b([^\n;&|]*)")
SKILLS = re.compile(r"(?:^|/)skills/[^\n]*framx[^\n]*SKILL\.md")
METER = ("seconds", "input", "cached", "uncached", "output")


def read(path):
    return json.loads(path.read_text())


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def usage_delta(result, previous):
    """A resumed thread reports cumulative tokens. Never subtract another thread's usage."""
    key = result["thread_id"]
    usage = result["usage"]
    old = previous.get(key, {})
    counts = {k: usage[k] - old.get(k, 0) for k in ("input_tokens", "cached_input_tokens", "output_tokens")}
    if min(counts.values()) < 0 or counts["cached_input_tokens"] > counts["input_tokens"]:
        raise ValueError("Usage counters changed semantics. Verify against per-request counts.")
    previous[key] = usage
    return {"input":counts["input_tokens"], "cached":counts["cached_input_tokens"],
            "uncached":counts["input_tokens"] - counts["cached_input_tokens"], "output":counts["output_tokens"]}


def calls(events):
    actions, failures, reads, tools, successes = 0, 0, 0, [], []
    for event in events:
        if event.get("type") != "item.completed":
            continue
        item = event.get("item", {})
        typ = item.get("type")
        if typ == "command_execution":
            command = item.get("command", "")
            reads += bool(SKILLS.search(command))
            failed = item.get("exit_code") not in (0, None)
            found = []
            for match in COMMAND.finditer(command):
                name = match[1].replace("-", "_")
                if name in TOOLS and not re.search(r"(?:--help|-h)\b", match[2]):
                    found.append("cli." + name)
        elif typ == "mcp_tool_call":
            result = item.get("result") or {}
            failed = bool(item.get("error") or item.get("status") == "failed" or
                          result.get("is_error") or result.get("isError"))
            found = ["mcp." + item["tool"]] if item.get("server") == "framx" and item.get("tool") in TOOLS else []
        else:
            continue
        actions += 1
        failures += failed
        tools.extend(found)
        if not failed:
            successes.extend(found)
    return dict(actions=actions, nonzero=failures, skill_reads=reads, tools=tools, successful_calls=successes)


def outputs(case, turn, files, prior, sources):
    expected = FILES[case][turn-1]
    movies = [k for k in files if k not in sources and Path(k).suffix.lower() in (".mp4", ".mov", ".m4v")
              and not any(part.startswith(".") for part in Path(k).parts)]
    if expected:
        return sorted(p for p in movies if Path(p).name == expected)
    return sorted(p for p in movies if p not in prior and (case not in CASUAL or Path(p).suffix.lower() == ".mp4"))


def intact(before, after, paths):
    return all(before.get(p, {}).get("hash") and before[p]["hash"] == after.get(p, {}).get("hash") for p in paths)


def replayable(base, path, digest):
    """Require a matching native edit record, the exact bytes and all direct source files."""
    movie = (base / "Movies" / path).resolve()
    key = hashlib.sha1(str(movie).encode()).hexdigest()[:12]
    record = base / "home" / ".cache" / "framx" / "renders" / (key + ".json")
    if not record.is_file() or not movie.is_file():
        return False
    data = read(record)
    if (str(movie) != data.get("output") or data.get("outside") or data.get("mtime") != movie.stat().st_mtime_ns or
            digest != data.get("movie_hash") or not data.get("request")):
        return False
    for field in ("video", "audio", "overlays"):
        for row in data["request"].get(field) or []:
            source = row.get("source") or row.get("image")
            if source and not Path(source).is_file():
                return False
    return True


def source_matches(base, path, file, digest, start):
    if "hash" in file:
        return file["hash"] == digest
    # Earlier captures only recorded WAV byte counts during each turn. Accept
    # the source if its final checksum also matches and no file metadata has
    # changed since before the turn (including replacement or writing it back).
    if start is None or Path(path).suffix.lower() != ".wav" or Path(path).name != path:
        return False
    source = base / "Movies" / path
    if source.is_symlink() or not source.is_file():
        return False
    stat = source.stat()
    return stat.st_ctime <= start and stat.st_size == file.get("bytes") and sha(source) == digest


def collect(folder, case, *, check_snapshots=True):
    setup = read(folder / "setup.json")
    base = Path((folder / "path").read_text())
    sources = setup["files"]
    previous, prior, protected, rows = {}, {}, set(), []
    for turn, brief in enumerate(ALL_BRIEFS[case]["steps"], 1):
        directory = folder / str(turn)
        if (directory / "brief.txt").read_text() != brief or "framx" in brief.lower():
            raise ValueError("Prompt mismatch or prompted use.")
        result = read(directory / "summary.json")
        if result["mode"] != ("resume" if turn == 2 else "new") or (result["thread_id"] in previous) != (turn == 2):
            raise ValueError("Conversation boundary mismatch.")
        if not result["usage"]:
            raise ValueError("A turn has no usage data. Record the interruption explicitly.")
        row = dict(turn=turn, seconds=result["wall"], **usage_delta(result, previous))
        events = (json.loads(line) for line in (directory / "events.jsonl").read_text().splitlines())
        row.update(calls(events))
        files = result["files"]
        movies = outputs(case, turn, files, prior, sources)
        row["sources_intact"] = all(
            source_matches(base, p, files.get(p, {}), digest, result.get("start"))
            for p, digest in sources.items()
        )
        row["prior_intact"] = intact(prior, files, protected)
        row["completed"] = result["rc"] == 0 and not result["error"]
        row["movies"] = []
        new_files = set(files) - set(prior) - set(sources)
        for movie in movies:
            if check_snapshots and sha(directory / "snapshot" / movie) != files[movie]["hash"]:
                raise ValueError(f"Snapshot mismatch for {case}, turn {turn}.")
            srt = str(Path(movie).with_suffix(".srt"))
            row["movies"].append({"file":Path(movie).name, "bytes":files[movie]["bytes"], "sha256":files[movie]["hash"],
                                  "srt":srt in files, "saved":replayable(base, movie, files[movie]["hash"])})
            protected.add(movie)
            if srt in files:
                protected.add(srt)
        row["extra_files"] = len({p for p in new_files - protected if not any(k.startswith(".") for k in Path(p).parts)})
        row["requested_files"] = len(movies) == (2 if case == 'field' and turn == 3 else 1) and (
            case not in SUBTITLES or turn > 2 or all(f["srt"] for f in row["movies"]))
        rows.append(row)
        prior = files
    return rows


def totals(rows):
    return {k: round(sum(row[k] for row in rows), 3) for k in METER}


def compare(pairs):
    """Keep per-case ratios, aggregate sums and the median of paired changes distinct."""
    deltas = {k: [] for k in METER}
    for bare, assisted in pairs:
        for k in METER:
            if bare[k]:
                deltas[k].append(round(100 * (1 - assisted[k] / bare[k]), 3))
    return {k: {"paired_savings_pct":changes, "median_pct":round(median(changes), 2) if changes else None,
                "wins":sum(x > 0 for x in changes)} for k, changes in deltas.items()}
