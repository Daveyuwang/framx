"""Use the same private publication path as the app, with an already built, durable sequence."""

import argparse
import json
from pathlib import Path

from framx import proposals, render, review, revision

from check import check


def stage(base, candidate, output):
    if output.exists():
        raise FileExistsError("Choose a fresh destination")
    report = check(base, candidate, False)
    original, new = [json.loads((p / "timeline.json").read_text()) for p in (base, candidate)]
    render.render_timeline(original, output, use_defaults=False)
    body = {"version": str(review.record(output)["mtime"])}
    p = proposals.Proposal(
        output,
        body,
        "Start a second later, finish at 9 seconds.",
        "claude",
        None,
        saved=True,
        rules={"version": 1, "preserve": [{"track": "mix"}]},
    )
    try:
        p.finish(json.dumps({"changes": {"video": new["video"]}, "summary": "Retimed the wings."}))
        p.run.set(status="done")
        for staged, expected in [(p.before, base), (p.movie, candidate)]:
            audit = revision.compare(staged, expected / "courtyard.mp4")
            if (
                audit["changes"]
                or not audit["alignment"]
                or any(row["state"] != "checked" for row in audit["coverage"])
            ):
                raise ValueError("Staged delivery differs from checked footage")
        p.accept()
        saved = review.record(output)
        if saved["request"]["video"] != new["video"] or not saved["history"]:
            raise ValueError("Reopened version lost its assets or history")
        report["published"] = saved["comparison"]
        print(json.dumps(report, indent=2))
    finally:
        p.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("base", "revision", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    stage(args.base.resolve(), args.revision.resolve(), args.output.resolve())
