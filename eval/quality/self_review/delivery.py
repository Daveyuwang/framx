"""Run the final CLI path on frozen decisions and check both delivered movies. No agent calls."""
import argparse
import os
import tempfile
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from framx import capcheck, render, review, review_agent, self_review

from ..models import read, save, digest
from . import titles
from .films import AUTHOR, CASES, setup
from .score import require, sound_hash
from .transfer import portraits


def audit(root, cases, trials):
    setup(root)
    results = {}
    for name, trial in sorted(trials.items()):
        if not name.endswith("focused"):
            continue
        key, goal, _ = name.split("-")
        before = root / "cuts" / f"{key}.mp4"
        require(render._movie_hash(before) == trial["movie"], "Changed first cut")
        calls = list(trial["calls"])

        def reply(meta, text, schema, image, cancel, timeout):
            call = calls.pop(0)
            require(call["prompt"] == digest(text) and call["image"] == digest(image), "Review input changed")
            return call["answer"], dict(seconds=call["seconds"], usage=call["usage"], served=call["served"])

        with tempfile.TemporaryDirectory(dir=root) as tmp, patch.object(review_agent, "ask", reply), \
                patch.object(self_review.secrets, "choice", return_value=trial.get("candidate_side")):
            after = Path(tmp) / "option.mp4"
            result = self_review.review_copy(before, cases[key][goal], AUTHOR["agent"], after)
            require(not calls and result["decision"] == trial["status"], f"Different decision on {name}")
            require(render._movie_hash(before) == trial["movie"], "Changed original")
            require(after.exists() == (result["decision"] == "proposed"), "Unexpected publication")
            row = results[name] = dict(decision=result["decision"])
            if after.exists():
                require(render._movie_hash(after) == trial["candidate"] == review.record(after)["movie_hash"],
                        "Different delivery")
                row.update(guard=result["guard"], audio_packets_equal=sound_hash(before) == sound_hash(after))
                for label, path in (("before", before), ("after", after)):
                    findings = capcheck.check_video(str(path), use_cloud=False)["findings"]
                    row[label] = sorted(f["kind"] for f in findings)
                row["added"] = sorted((Counter(row["after"]) - Counter(row["before"])).elements())
                render.record_path(after).unlink(missing_ok=True)
            print(name, result["decision"], row.get("before"), row.get("after"), flush=True)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("study", type=Path)
    parser.add_argument("portrait", type=Path)
    parser.add_argument("titles", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    os.environ["HF_HUB_OFFLINE"] = "1"
    results = {}
    for group, cases, directory in (("study", CASES, "replay"), ("portrait", portraits(), "trials"),
                                    ("titles", titles.cases(), "trials")):
        root = getattr(args, group).resolve()
        trials = {p.stem: read(p) for p in (root / directory).glob("*.json")}
        require(len(trials) == {"study": 48, "titles": 6, "portrait": 20}[group], "Incomplete records")
        results[group] = audit(root, cases, trials)
    save(args.out, results)
