"""Replay the Paris edit as three saved revisions. No agent, no user profile and no network."""
import argparse
import contextlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from framx import media, proposals, render, review


def decoded(movie):
    return subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(movie), "-map", "0:v:0", "-map", "0:a:0",
                                    "-c:a", "pcm_f32le", "-f", "streamhash", "-hash", "sha256", "-"], text=True).splitlines()


def run(folder, original, final, accelerated):
    folder.mkdir()
    movie = folder / "cut.mp4"
    render.render_timeline(original, movie, use_defaults=False)
    ending = dict(op="change_within", track="picture", window_s=[12, 14.5])
    steps = [
        ("Remove the closing title", {"overlays": []}, "mix", "picture", 13),
        ("Remove the hiss", {"audio": final["audio"]}, "picture", "mix", 3.25),
        ("Reframe the closing shot", {"video": final["video"]}, "mix", "picture", 13),
    ]
    rows = []
    for i, (label, changes, protected, track, at) in enumerate(steps):
        rules = dict(version=1, preserve=[dict(track=protected)],
                     require=[dict(op="duration_under", seconds=15)] + ([ending] if track == "picture" else []))
        body = {"version": str(review.record(movie)["mtime"])}
        with contextlib.ExitStack() as stack:
            if not accelerated:
                stack.enter_context(patch.object(render, "reusable_stream", return_value=None))
            p = proposals.Proposal(movie, body, label, "codex", None, saved=True, rules=rules)
            stack.callback(p.close)
            if i == 1:
                old = render._movie_hash(movie)
                p.finish(json.dumps({"changes": {**changes, "overlays": original["overlays"]}}))
                p.run.set(status="done")
                assert p.comparison["verification"] == "fail"
                try:
                    p.accept()
                except ValueError:
                    assert old == render._movie_hash(movie)
                else:
                    raise AssertionError("accepted a restored title")
                p = p.retry("Keep the picture", None)
                stack.callback(p.close)
            began = time.perf_counter()
            p.finish(json.dumps({"changes": changes, "focus": [dict(track=track, at=at, label=label)]}))
            p.run.set(status="done")
            report = p.comparison
            assert report["verification"] == "pass" and report["highlights"], report["rules"]
            encode = json.loads(p.record.read_text())["took"]
            p.accept()
            elapsed = time.perf_counter() - began
            rows.append(dict(step=label, reused=report["reused"], render_s=encode, proposal_s=round(elapsed, 3),
                             decoded=decoded(movie), changes=len(report["changes"]), protected=protected,
                             ab_s=round(sum((c["after_s"][1] - c["after_s"][0])*2 for c in report["highlights"]), 3)))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("final", type=Path)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    inputs = [json.loads(p.read_text()) for p in (args.original, args.final)]
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        with patch.dict(os.environ, FRAMX_DATA=str(root / "data"), FRAMX_CACHE=str(root / "cache")):
            for i in range(args.repeats):
                trial = {}
                for accelerated in ([False, True] if i % 2 == 0 else [True, False]):
                    tag = "reuse" if accelerated else "full"
                    trial[tag] = run(root / f"{i}-{tag}", *inputs, accelerated)
                for a, b in zip(trial["full"], trial["reuse"], strict=True):
                    assert a["decoded"] == b["decoded"], (a, b)
                results.append(trial)
                print(f"Pair {i + 1} matched.", file=sys.stderr)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
