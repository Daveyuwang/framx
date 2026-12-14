"""Time one identical in-process review after restoring a recorded vote. No model calls."""
import argparse
import tempfile
import time
from collections import OrderedDict
from pathlib import Path
from unittest.mock import patch

from framx import render, review_agent, review_preview, self_review

from ..models import digest, read, save
from ..self_review.score import require
from .films import AUTHOR, HERE, setup
from .run import order
from .score import costs


def repeat(root, key, goal, trial):
    original = root / "cuts" / f"{key}.mp4"
    call, = trial["calls"]

    def answer(meta, prompt, schema, image, cancel, timeout):
        require(all(meta[k] == v for k, v in AUTHOR.items()), "Changed reviewer settings")
        require(call["prompt"] == digest(prompt) and call["image"] == digest(image)
                and call["schema"] == digest(str(schema)), "Different review")
        return call["answer"], {k: call[k] for k in ("seconds", "usage", "served")}

    with tempfile.TemporaryDirectory(dir=root) as temp, patch.object(review_preview, "_votes", OrderedDict()), \
            patch.object(review_preview, "order", lambda count: order(key, count)), \
            patch.object(review_agent, "ask", side_effect=answer) as ask:
        for i in range(2):
            output = Path(temp) / f"review-{i}.mp4"
            start = time.monotonic()
            result = self_review.review_copy(original, goal, AUTHOR["agent"], output, original_brief=True)
            elapsed = time.monotonic() - start
            require(ask.call_count == 1 and result["cached"] == bool(i), "Expected one cached decision")
            require(result["decision"] == trial["status"] and output.exists() == (trial["status"] == "proposed"),
                    "Changed decision")
            require(render._movie_hash(original) == trial["movie"], "Changed original")
            if output.exists():
                require(render._movie_hash(output) == trial["candidate"], "Changed result")
                render.record_path(output).unlink(missing_ok=True)
            ask.side_effect = AssertionError("Unexpected call on repeat")
    return round(elapsed, 3)


def measure(root):
    setup(root)
    data = read(root / "records.json")
    split = data["inputs"]["split"]
    require(split in ("test", "canyon"), "Expected a held-out set")
    cases = read(HERE / f"{split}.json")
    elapsed = {}
    for key, case in cases.items():
        r = data["trials"][key + "-brief"]
        if r.get("calls") and r["status"] in ("proposed", "declined", "blocked"):
            elapsed[key] = repeat(root, key, case["brief"], r)
    return dict(seconds=elapsed, repeat=costs([([], t) for t in elapsed.values()]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path, help="Use a completed test directory after delivery replay.")
    root = parser.parse_args().root.resolve()
    save(root / "repeat.json", measure(root))
