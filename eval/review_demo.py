"""Rehearse a review with a local recording and music. No network or agent CLI."""

import argparse
import json
import shutil
from pathlib import Path

from framx import proposals, render, review, revision

RULES = {
    "version": 1,
    "require": [{"op": "trim_head", "seconds": 3}],
    "preserve": [{"track": "mix", "scope": "retained"}],
}


def finish(proposal, changes, name):
    proposal.finish(
        json.dumps({"summary": "Cut the opening and corrected the name.", "changes": changes, "at": 45})
    )
    proposal.run.set(status="done")
    data = proposal.comparison
    root = proposal.output.parent
    shutil.copyfile(proposal.movie, root / (name + ".mp4"))
    shutil.copyfile(proposal.before, root / (name + "-before.mp4"))
    (root / (name + ".json")).write_text(json.dumps(data, indent=2))
    print(name, revision.summary(data), data["review"]["after_s"][:5])


def run(video, music, root):
    root.mkdir(exist_ok=True, parents=True)
    if any(root.iterdir()):
        raise ValueError("Choose an empty output folder")
    out = root / "demo.mp4"
    tl = {
        "size": "640x360",
        "fps": 12,
        "captions": False,
        "video": [
            {"source": str(video), "in": 0, "out": 58, "mute": True},
            {"title": ["Closing"], "duration": 2},
        ],
        "overlays": [{"text": "Jon", "start": 25, "end": 27}],
        "audio": [{"source": str(music), "role": "effect", "in": 0}],
    }
    render.render_timeline(tl, out, use_defaults=False)
    original = out.read_bytes()
    rec = review.record(out)
    body = {
        "version": str(rec["mtime"]),
        "clips": [{"i": 0}, {"i": 1, "title": ["Thanks for watching"]}],
        "settings": rec["settings"],
    }
    p = proposals.Proposal(
        out, body, "Remove 3 seconds from the opening and change Jon to Jean.", "claude", None, rules=RULES
    )
    changes = {
        "video": [dict(p.timeline["video"][0], **{"in": 3}), p.timeline["video"][1]],
        "overlays": [{"text": "Jean", "start": 22, "end": 24}],
        "audio": [dict(tl["audio"][0], **{"in": 2.75})],
    }
    try:
        finish(p, changes, "planted")
        assert p.comparison["verification"] == "fail"
        (change,) = [row for row in p.comparison["changes"] if row["track"] == "mix"]
        assert abs(change["offset_s"] - 0.25) < 0.001 and p.comparison["queue"][0]["ids"] == [change["id"]]
        try:
            p.accept()
        except ValueError:
            assert original == out.read_bytes()
        else:
            raise AssertionError("Accepted the planted shift")
        fixed = p.retry("Restore the retained music exactly.", None)
        try:
            changes["audio"][0]["in"] = 3
            finish(fixed, changes, "fixed")
            assert [row["track"] for row in fixed.comparison["changes"]] == ["timeline", "picture"]
            assert fixed.comparison["changes"][1]["after_s"] == [22, 24]
            assert fixed.before.read_bytes() == p.before.read_bytes()
            fixed.accept()
            assert out.read_bytes() == (root / "fixed.mp4").read_bytes()
        finally:
            fixed.close()
    finally:
        p.close()
    saved = review.record(out)
    assert saved["request"]["video"][-1]["title"] == ["Thanks for watching"]
    assert saved["request"]["overlays"][0]["text"] == "Jean"
    new = proposals.Proposal(
        out,
        {"version": str(saved["mtime"])},
        "Add the date.",
        "claude",
        None,
        saved=True,
        rules={"version": 1, "preserve": [{"track": "mix"}]},
    )
    try:
        finish(
            new,
            {"overlays": [*saved["request"]["overlays"], {"text": "December", "start": 9, "end": 10}]},
            "reopened",
        )
        new.accept()
    finally:
        new.close()
    exported = revision.compare(root / "fixed-before.mp4", root / "fixed.mp4", RULES)
    assert exported["verification"] == "pass" and exported["base"]["record"] == "absent"
    (root / "exported.json").write_text(json.dumps(exported, indent=2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("video", "music", "root"):
        ap.add_argument(name, type=Path)
    a = ap.parse_args()
    run(a.video.resolve(), a.music.resolve(), a.root.resolve())
