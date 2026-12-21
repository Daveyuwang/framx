"""Audit local trial logs without exporting messages, paths, identifiers or credentials."""
import argparse
from datetime import datetime
import json
from pathlib import Path

from .evidence import ALL_BRIEFS, collect, read, sha, totals
from .run import MODEL, write


def covered_seconds(intervals):
    """Return the union of logged tool windows in a single turn."""
    last = None
    total = 0.
    for start, end in sorted(intervals):
        if end < start:
            raise ValueError("Clock reversed during a tool call")
        total += end-start if last is None else max(0., end-max(last, start))
        last = end if last is None else max(last, end)
    return total


def requests(root):
    threads = {}
    for file in root.rglob("*.jsonl"):
        turns = []
        session = None
        with file.open() as handle:
            for line in handle:
                event = json.loads(line)
                body = event["payload"]
                kind = body.get("type")
                now = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00")).timestamp()
                if event["type"] == "session_meta":
                    session = body["id"]
                elif kind == "task_started":
                    calls, windows = {}, []
                    row = dict(input=0, cached=0, output=0, exchanges=0, tool_s=0, start=now, requests=0)
                    turns.append(row)
                elif event["type"] == "turn_context":
                    row.update(model=body["model"], effort=body.get("effort"))
                elif kind in ("function_call", "custom_tool_call"):
                    calls[body["call_id"]] = now
                elif kind in ("function_call_output", "custom_tool_call_output") and body.get("call_id") in calls:
                    begin = calls.pop(body["call_id"])
                    windows.append((begin, now))
                    row["tool_s"] += now - begin
                    row["exchanges"] += 1
                elif kind == "token_count":
                    info = (body.get("info") or {}).get("last_token_usage") or {}
                    if info.get("input_tokens"):
                        row.setdefault("first_input", info["input_tokens"])
                        row.setdefault("first_uncached", info["input_tokens"] - info.get("cached_input_tokens", 0))
                        row["requests"] += 1
                    row["input"] += info.get("input_tokens", 0)
                    row["cached"] += info.get("cached_input_tokens", 0)
                    row["output"] += info.get("output_tokens", 0)
                elif kind == "task_complete":
                    row["elapsed"] = now - row["start"]
                    row["tool_union_s"] = covered_seconds(windows)
                    row["open_calls"] = len(calls)
        if turns:
            if not session or session in threads:
                raise ValueError("Unexpected session layout")
            threads[session] = turns
    return threads


def verify(folder, case, sources):
    setup = read(folder / "setup.json")
    expected = {name: sha(sources / name) for name in ALL_BRIEFS[case]["files"]}
    if setup["files"] != expected or setup["warm"] or setup["model"] != MODEL:
        raise ValueError("Unexpected setup")
    base = Path((folder / "path").read_text())
    clocks = requests(base / "home/.codex/sessions")
    rows = collect(folder, case)
    start, end = None, 0
    for row in rows:
        ref = read(folder / str(row["turn"]) / "summary.json")
        if start is None:
            start = ref["start"]
        request = clocks[ref["thread_id"]].pop(0)
        if request["model"] != MODEL or request["effort"] != "medium":
            raise ValueError("Unexpected model or effort")
        if any(request[k] != row[k] for k in ("input", "cached", "output")):
            raise ValueError("Per-request counts disagree with the CLI")
        if (abs(request["elapsed"] - row["seconds"]) >= 5 or abs(ref.get("clock_delta", 0)) >= 2
                or ref["start"] < end - .1):
            raise ValueError("Clock interruption or overlapping requests")
        end = ref["start"] + row["seconds"]
        row.update(tool_s=round(request["tool_s"], 3), exchanges=request["exchanges"],
                   prompted=False, trigger=bool(row["tools"]))
    if any(clocks.values()):
        raise ValueError("Unexpected extra requests in these sessions")
    return {"totals": totals(rows), "turns": rows}, (start, end)


def inspect(folder, case, sources, rows, ride=None):
    from . import measure
    if case in ("ride", "reminder", "meetup") and not ride:
        raise ValueError("Provide the timing file made by ride.py")
    previous = None
    prior_audio = False
    for row in rows:
        turn = row["turn"]
        results = read(folder / str(turn) / "summary.json")["files"]
        paths = []
        for movie in row["movies"]:
            rel, = [name for name, data in results.items() if Path(name).name == movie["file"]
                    and data.get("hash") == movie["sha256"]]
            path = folder / str(turn) / "snapshot" / rel
            paths.append(path)
            meta = movie["media"] = measure.inspect(path, case, sources, read(ride) if ride else None)
            if previous:
                if meta["audio"] and prior_audio:
                    meta["audio_delta"] = measure.audio_delta(previous, path)
                    meta["same_audio"] = meta.get("audio_hash") == measure.probe(previous, False).get("audio_hash")
                if previous.with_suffix(".srt").exists() and path.with_suffix(".srt").exists():
                    meta["same_srt"] = sha(previous.with_suffix(".srt")) == sha(path.with_suffix(".srt"))
                if case != "field" or turn == 2:
                    meta["pixels"] = measure.picture_delta(previous, path)
                if case == "loop" and turn == 3:
                    meta["same_size"] = meta["size"] == measure.probe(previous, False)["size"]
                if case == "wild" and turn == 3:
                    meta["reorder_audio"] = measure.track(path, previous, 10)
                    meta["reorder_picture"] = measure.shot_track(path, previous, step=3)
                if case == "quick" and turn == 3:
                    meta["double_rate"] = measure.tempo_evidence(path, previous)
            if meta.get("cues"):
                meta["captions"] = measure.captions(path)
        previous = paths[0] if len(paths) == 1 else None
        prior_audio = previous and row["movies"][0]["media"]["audio"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=ALL_BRIEFS)
    for arg in ("folder", "sources", "out"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--ride", type=Path)
    parser.add_argument("--counters-only", action="store_true")
    args = parser.parse_args()
    report, _ = verify(args.folder, args.case, args.sources)
    if not args.counters_only:
        inspect(args.folder, args.case, args.sources, report["turns"], args.ride)
    write(args.out, report)
    print(args.case, report["totals"])


if __name__ == "__main__":
    main()
