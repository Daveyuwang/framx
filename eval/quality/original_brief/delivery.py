"""Replay all decisions through the MP4 publishing path and inspect the resulting files offline."""
import argparse
import contextlib
import os
import tempfile
from collections import Counter, OrderedDict
from pathlib import Path
from unittest.mock import patch

import numpy as np

from framx import agent_settings, capcheck, media, render, review, review_agent, review_frames, review_intent
from framx import review_preview, self_review, timeline
from ..models import digest, read, save
from ..self_review.run import PLAIN
from ..self_review.score import require, sound_hash
from .ballots import collect
from .films import AUTHOR, HERE, SPLITS, setup
from .run import CAMERA, PREVIEW, V092, order, review_mode


def replay(root, name, case, trial, before, after, *, split=None):
    key, arm = name.split("-")
    calls = list(trial["calls"])

    def reply(meta, text, schema, image, cancel, timeout):
        call = calls.pop(0)
        require(all(meta[k] == v for k, v in AUTHOR.items()), "Changed model settings")
        require(call["prompt"] == digest(text) and call["schema"] == digest(str(schema))
                and call["image"] == digest(image), "Review input changed")
        if "failure" in call:
            raise ValueError(call["failure"])
        return call["answer"], {k: call[k] for k in ("seconds", "usage", "served")}

    def local(proposal, n, takes, send):
        return takes[1], takes[1].option.answer(takes[1].evidence[0], "local")

    def accept(proposal, ask, n, changed, evidence, **kwargs):
        return {"frame": evidence}  # Plain has no second vote.

    with contextlib.ExitStack() as stack:
        use = stack.enter_context
        use(review_mode(split, arm))
        use(patch.object(review_agent, "ask", reply))
        use(patch.object(review_preview, "_votes", OrderedDict()))
        use(patch.object(review_preview, "order", lambda count: order(key, count)))
        if arm in ("plain", "checked", "previous"):
            # Match the archived encoder's stream signatures during replay.
            use(patch.object(render, "__version__", "0.9.2" if split in V092 else "0.9.1"))
        if arm == "plain":
            use(patch.object(self_review, "GUIDE", PLAIN))
            use(patch.object(self_review, "second_look", accept))
        elif arm == "checked":
            use(patch.object(self_review.secrets, "choice", return_value=trial["candidate_side"]))
        elif arm == "local":
            use(patch.object(review_preview, "vote", local))
        elif arm == "generic":
            interpret = review_intent.read
            use(patch.object(review_intent, "read", lambda brief: interpret(brief, targeted=False)))
        try:
            result = self_review.review_copy(before, case["brief"], AUTHOR["agent"], after,
                                             original_brief=arm in PREVIEW)
        except ValueError as exc:
            if trial["status"] not in ("invalid", "timeout") or str(exc) != trial["error"]:
                raise
            result = dict(decision=trial["status"])
        require(not calls and result["decision"] == trial["status"], f"Different decision on {name}")
        require(after.exists() == (result["decision"] == "proposed"), "Unexpected publication")
        return result


def camera_frames(before, after):
    """Measure the delivered bookends at native resolution, independently of preview sampling."""
    first, last = (review.record(path)["timeline"] for path in (before, after))
    shot = first["video"][0]
    info = media.probe(shot["source"])
    size = (info["width"], info["height"])
    frames = [0, first["frames"] - 1]
    a, b = (review_frames._sample(path, frames, first["size"], None) for path in (before, after))
    errors = [round(float(np.abs(np.asarray(x, dtype=float) - np.asarray(y)).mean()), 4) for x, y in zip(a, b)]

    def crop(n, k):
        return [round(x, 9) for x in render.crop_window(n["video"][0], n["size"], size, k, float(timeline.rate(n)))]

    return dict(before=[crop(first, f) for f in frames], after=[crop(last, f) for f in frames], rgb_mae=errors)


def audit(root, cases, records):
    setup(root)
    split = records.get("inputs", {}).get("split")
    save(agent_settings.settings_path(), dict(agents={AUTHOR["agent"]: {k: AUTHOR[k] for k in ("model", "effort")}}))
    rows, findings = {}, {}

    def inspect(path, sha):
        if sha not in findings:
            issues = capcheck.check_video(str(path), use_cloud=False)["findings"]
            findings[sha] = sorted(f["kind"] for f in issues)
        return findings[sha]

    for name, trial in sorted(records["trials"].items()):
        key = name.split("-")[0]
        row = rows[name] = dict(decision=trial["status"])
        if trial["status"] == "missing":
            continue
        original = root / "cuts" / f"{key}.mp4"
        before = original
        if name.split("-")[1] not in PREVIEW and trial.get("native_base"):
            before = root / "baseline" / original.name
            if not before.exists():
                before.parent.mkdir(exist_ok=True)
                with patch.object(render, "__version__", "0.9.2" if split in V092 else "0.9.1"):
                    render.render_timeline(review.record(original)["request"], before, use_defaults=False)
        require(render._movie_hash(before) == trial["movie"], "Different first delivery")
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            after = Path(tmp) / "option.mp4"
            result = replay(root, name, cases[key], trial, before, after, split=split)
            require(render._movie_hash(before) == trial["movie"], "Changed original")
            if after.exists():
                require(render._movie_hash(after) == trial["candidate"] == review.record(after)["movie_hash"],
                        "Different final export")
                if split in ("canyon", *V092):
                    row.update(before_bytes=before.stat().st_size, after_bytes=after.stat().st_size)
                if split in CAMERA:
                    row["framing"] = camera_frames(before, after)
                row.update(guard=result["guard"], candidate=trial["candidate"],
                           audio_packets_equal=sound_hash(before) == sound_hash(after),
                           before=inspect(before, trial["movie"]), after=inspect(after, trial["candidate"]))
                row["added"] = sorted((Counter(row["after"]) - Counter(row["before"])).elements())
                render.record_path(after).unlink(missing_ok=True)
        print(name, row["decision"], row.get("added", ""), flush=True)
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("split", choices=SPLITS)
    args = parser.parse_args()
    os.environ["HF_HUB_OFFLINE"] = "1"
    root = args.root.resolve()
    cases = read(HERE / f"{args.split}.json")
    save(root / "delivery.json", audit(root, cases, collect(root, cases)))
