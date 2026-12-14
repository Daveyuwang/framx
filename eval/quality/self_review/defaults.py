"""Check that turning on nothing leaves regular editing, agent inputs and media unchanged."""
import argparse
import json
import subprocess
from pathlib import Path

from ..models import digest, read

BASE = "a030b648b00f3c2ce0a3f1638989e7e9a901e39e"


def measure(rows, exports):
    # Runs in each archived checkout. No agent or paid generation is run.
    import asyncio
    import os
    import sys

    from .. import isolation
    inputs = isolation.probe_inputs(rows, legacy=False)
    from framx import prompts, runs
    matches = {key: [m["id"] for m in prompts.search(q)["matches"]] for key, q in rows.items()}
    os.environ["FRAMX_DISABLED_TOOLS"] = ",".join(runs.LOOP)
    context = asyncio.run(isolation.context())
    if set(sys.modules).intersection({"framx.self_review", "framx.review_agent", "framx.review_frames"}):
        raise ValueError("Ordinary edit loaded the reviewer")
    return dict(inputs=inputs, matches=matches, context=context, delivery=isolation.delivery(exports))


def compare(revision, ads=None, films=None, exports=None):
    from .. import retrieval, study
    from .films import ART
    titles = study._archived(BASE, "from framx.prompts import shots, chinese;"
                             "print(json.dumps({k:[v.title, chinese.copybook()[k]['title']]"
                             " for k,v in shots().items()}))", {})
    sets = retrieval.datasets(ads, films, titles)
    for i, lang in enumerate(("en", "zh")):
        sets[f"titles_{lang}"] = [(pair[i], {key}) for key, pair in titles.items()]
    rows = {f"{k}-{i}": q for k, cases in sets.items() for i, (q, _) in enumerate(cases)}
    assets = {}
    if exports:
        for k, info in read(ART)["checks"].items():
            if k.endswith("-base") and k[:2].isdigit() and not info["failure"]:
                p = exports.resolve() / f"{k}.mp4"
                if digest(p.read_bytes()) != info["sha256"]:
                    raise ValueError(f"Unexpected movie {k}")
                assets[k] = str(p)
    command = "from eval.quality.self_review.defaults import measure;print(json.dumps(measure(**data)))"
    old, new = [study._archived(rev, command, dict(rows=rows, exports=assets)) for rev in (BASE, revision)]
    for field in old:
        if old[field] != new[field]:
            raise ValueError(f"Default changed at {field}")
    tools = {"internal": len(json.loads(old["context"]["tools"]))}
    for mode in ("interactive", "generator"):
        command = "from eval.quality.isolation import sample;print(json.dumps(sample(data)))"
        a, b = [study._archived(rev, command, dict(mode=mode)) for rev in (BASE, revision)]
        if a != b:
            raise ValueError(f"Changed context for {mode}")
        tools[mode] = len(json.loads(a["tools"]))
    return dict(baseline=BASE, revision=revision, rows={k: len(v) for k, v in sets.items()},
                identical_inputs_and_matches=len(rows), tools=tools, delivery=old["delivery"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("revision", nargs="?", default="HEAD")
    for name in ("ads", "films", "exports"):
        p.add_argument(f"--{name}", type=Path)
    args = p.parse_args()
    ref = subprocess.check_output(["git", "rev-parse", "--verify", args.revision + "^{commit}"], text=True).strip()
    print(json.dumps(compare(ref, args.ads, args.films, args.exports), indent=2))
