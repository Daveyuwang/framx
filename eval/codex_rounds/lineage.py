"""Supplementary source audit. Keep the original delivery and native-record counts intact."""
import argparse
from collections import Counter
from pathlib import Path
import hashlib
import json

from .evidence import read, replayable, sha


def origin(request, folder, originals, exports):
    """Classify these briefs' simple local timelines, conservatively, without writing paths."""
    inputs = set()
    if request.get("caption_file"):
        return "other"
    for track in ("video", "audio", "overlays"):
        for item in request.get(track) or []:
            if item.get("sequence") or item.get("filters"):
                return "other"
            for key in ("source", "image", "path", "background"):
                name = item.get(key)
                if key == "background" and (not name or name.startswith("#") or name == "blur"):
                    continue
                if name:
                    inputs.add(Path(name).resolve())
    root = folder.resolve()
    if not inputs:
        if request.get("video") and all(v.get("title") and v.get("motion") for v in request["video"]):
            return "motion"
        return "other"
    if inputs & {(root / p).resolve() for p in exports}:
        return "derived"
    if all(p.is_relative_to(root) and str(p.relative_to(root)) in originals for p in inputs):
        return "original"
    return "other"


def sources_for_pair(data, edition, pair):
    """Recheck bytes in the final project, including names in subfolders."""
    trial = data / f"{pair['run']}-{pair['case']}-{edition}"
    base = Path((trial / "path").read_text())
    folder = base / "Movies"
    original = read(trial / "setup.json")["files"]
    verified = {name for name, value in original.items() if (folder/name).is_file() and sha(folder/name) == value}
    exports, result = set(), {}
    for row in pair["framx"]["turns"]:
        files = read(trial / str(row["turn"]) / "summary.json")["files"]
        for movie in row["movies"]:
            digest = movie["sha256"]
            path, = [n for n, m in files.items() if Path(n).name == movie["file"] and m["hash"] == digest]
            if movie["saved"]:
                if not replayable(base, path, digest) or sha(folder / path) != digest:
                    raise ValueError("A published native record is no longer verifiable.")
                key = hashlib.sha1(str((folder / path).resolve()).encode()).hexdigest()[:12]
                record = read(base / "home/.cache/framx/renders" / (key + ".json"))
                identity = f"{pair['run']}/{pair['case']}/{row['turn']}/{digest}"
                result[identity] = origin(record["request"], folder, verified, exports)
            exports.add(path)
    return result


def report(data, docs):
    rows = {}
    for doc in docs:
        sources = {}
        for pair in doc["pairs"]:
            sources.update(sources_for_pair(data, doc["edition"], pair))
        if len(sources) != doc["summary"]["framx"]["saved"]:
            raise ValueError("Expected a single classification per saved movie.")
        rows[doc["tag"]] = {"counts": dict(Counter(sources.values())), "movies": sources}
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("reports", nargs="+", type=Path)
    args = parser.parse_args()
    print(json.dumps(report(args.data, map(read, args.reports)), sort_keys=True, indent=2))
