"""Build an offline comparison from the audited reports. No model, API or web server needed."""
import argparse
import json
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory

from . import dialogue, turns
from .evidence import ALL_BRIEFS, HERE, read, sha


def default_order(path):
    case = path.stem
    if m := re.fullmatch(r"round-(\d+)", case):
        number = int(m[1])
        return (-1 if number >= 9 else 1), -number
    return (0 if case == "confirm" else 2), case


def script(directory, filename, key, value):
    payload = json.dumps(value, allow_nan=False, ensure_ascii=False, separators=(",", ":"))
    (directory / filename).write_text(f"window.{key}={payload};\n", encoding="utf-8")


def movies(reports):
    for doc in reports:
        for p in doc["pairs"]:
            for arm in ("alone", "framx"):
                for row in p[arm]["turns"]:
                    for movie in row["movies"]:
                        yield (doc["tag"], p["case"], arm, row["turn"]), movie


def gather(directory, source, reports):
    """Copy the requested films only. Never include original paths or session data."""
    from .measure import captions

    written, copied = {}, {}
    for _, movie in movies(reports):
        key = movie["sha256"]
        if not re.fullmatch(r"[0-9a-f]{64}", key):
            raise ValueError("Invalid movie digest")
        folder = key[:18]
        if copied.setdefault(folder, key) != key:
            raise ValueError("Ambiguous movie folder")
        full = directory / "media" / folder / "movie.mp4"
        src = source / folder / "movie.mp4"
        if not full.exists():
            full.parent.mkdir(parents=True)
            shutil.copyfile(src, full)
            if sha(full) != key:
                raise ValueError(f"Wrong movie in {folder}")
        if movie["srt"] and folder not in written:
            shutil.copyfile(src.with_suffix(".srt"), full.with_suffix(".srt"))
            expected = movie["media"].get("captions")
            if expected is not None and [list(c) for c in captions(full)] != expected:
                raise ValueError(f"Wrong subtitle file in {folder}")
            written[folder] = captions(full, keep_lines=True)
    return written


def quality(reports):
    slots = {k: m["sha256"] for k, m in movies(reports) if k[1] == "ride"}
    stats = {}
    for r in dialogue.report(reports):
        key = slots[r["experiment"], "ride", r["arm"], r["turn"]]
        stats[key] = {"dialogue": r}
    selected = {m["sha256"] for _, m in movies(reports)}
    for name, record in read(HERE / "fidelity.json").items():
        if record["movie"] in selected and "mean" in record:
            stats[record["movie"]] = {"detail":record["mean"], "prior":name.endswith("/3"),
                                      "level":record.get("audio", {}).get("rms_change_db")}
    return stats


def build(dest, reports, source=None):
    if dest.exists() or dest.is_symlink():
        raise FileExistsError("Choose a new directory")
    tags = {doc["tag"] for doc in reports}
    if not tags or len(tags) != len(reports):
        raise ValueError("Select one or more distinct reports")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / "viewer"
        stage.mkdir()
        with (stage / "turns.csv").open("w", newline="", encoding="utf-8") as out:
            turns.write(reports, out)
        root = HERE.parents[1]
        for name in ("index.html", "studio.css", "studio.js"):
            shutil.copyfile(HERE / "studio" / name, stage / name)
        for name in ("OFL-Inter.txt", "inter.woff2"):
            shutil.copyfile(root / "src/framx/ui" / name, stage / name)
        shutil.copyfile(root / "website/assets/mark.svg", stage / "mark.svg")
        for name, field in (("actions", "actions"), ("latency", "latency"), ("origins", "lineage")):
            data = read(HERE / (field + ".json"))
            script(stage, name + ".js", name.upper(), {tag:data[tag] for tag in sorted(tags) if tag in data})
        script(stage, "data.js", "STUDY", {"briefs": ALL_BRIEFS, "reports": reports, "keepAudio": turns.KEEP_AUDIO,
                                          "metricsOnly": source is None})
        script(stage, "projects.js", "PROJECTS", {})
        script(stage, "quality.js", "QUALITY", quality(reports))
        letters = read(HERE / "lettering.json")
        script(stage, "lettering.js", "LETTERING", {
            m["sha256"][:18]: letters[m["sha256"]] for _, m in movies(reports) if m["sha256"] in letters})
        script(stage, "cues.js", "CUES", gather(stage, source, reports) if source else {})
        stage.rename(dest)
    return dest / "index.html"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path, help="New output folder")
    parser.add_argument("reports", nargs="*", type=Path, help="Choose reports in order, default all")
    parser.add_argument("--movies", type=Path, help="Optional audited media directory with SHA256 prefix folders")
    args = parser.parse_args()
    docs = args.reports or sorted((HERE / "results").glob("*.json"), key=default_order)
    print(build(args.dest, list(map(read, docs)), args.movies).resolve().as_uri())
