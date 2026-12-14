"""Record the production self-review and its two component ablations on identical exports."""
import argparse
import contextlib
import random
import shutil
import time
from pathlib import Path
from unittest.mock import patch

from framx import proposals, review, review_agent, self_review

from ..models import digest, read, save
from .films import AUTHOR, CASES, HERE, setup

PLAIN = (
    "You are an experienced film editor. Critique the finished film against the goal. Make your best single "
    "creative improvement using the available controls. Consider story, timing, framing and readability. "
    "Keep if a change would not help. "
)


def assignments():
    queue = [(key, goal, arm) for key in CASES for goal in ("brief", "note") for arm in ("plain", "focused")]
    rng = random.Random(9011)
    rng.shuffle(queue)
    return [(key, goal, arm, rng.choice("AB")) for key, goal, arm in queue]


def run(root, assignment, cases=CASES, replay=None):
    key, goal, arm, side = assignment
    name = f"{key}-{goal}-{arm}"
    path = root / ("replay" if replay is not None else "trials") / f"{name}.json"
    if path.exists():
        return
    author = read(root / "authors" / f"{key}.json")
    if "movie" not in author:
        save(path, dict(status="missing"))
        return
    base = root / "cuts" / f"{key}.mp4"
    if digest(base.read_bytes()) != author["movie"]:
        raise ValueError("First cut changed")
    result = dict(movie=author["movie"], calls=[])
    started = time.monotonic()
    p = proposals.Proposal(base, {"version": review.record(base)["mtime"]}, cases[key][goal],
                           AUTHOR["agent"], AUTHOR["model"], saved=True, visual=True)
    call, look, stage = review_agent.ask, self_review.second_look, p.stage

    def ask(meta, text, schema, image, cancel, timeout):
        if any(meta[k] != v for k, v in AUTHOR.items()):
            raise ValueError("Reviewer configuration differs from author")
        trace = dict(prompt=digest(text), image=digest(image), prompt_bytes=len(text.encode()), image_bytes=len(image))
        result["calls"].append(trace)
        if replay is not None:
            i = len(result["calls"]) - 1
            if i < len(replay["calls"]):
                old = replay["calls"][i]
                if old["prompt"] == trace["prompt"] and old["image"] == trace["image"]:
                    trace.update(old, replay=True)
                    return old["answer"], dict(seconds=old["seconds"], usage=old["usage"], served=old["served"])
            if not i:
                raise ValueError("First review changed")
            if (key, goal, arm) not in RECHECK:
                raise ValueError("Unexpected new second look")
        answer, usage = call(meta, text, schema, image, cancel, timeout)
        trace.update(usage, answer=answer)
        return answer, usage

    def compare(*args, **kwargs):
        result["first_seconds"] = round(time.monotonic() - started, 3)
        if arm == "plain":
            return None
        result["candidate_side"] = side
        return look(*args, **kwargs)

    def record(*args):
        diff, rendered = stage(*args)
        result.update(guard=diff["picture_guard"], verification=diff["verification"], changes=diff["changes"],
                      alignment=diff["alignment"], clipped=len(rendered["clipped"]), reused=rendered["reused"])
        result["blocked"] = self_review.protection(diff, rendered)
        return diff, rendered

    try:
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(review_agent, "ask", ask))
            stack.enter_context(patch.object(self_review.secrets, "choice", return_value=side))
            stack.enter_context(patch.object(self_review, "second_look", compare))
            stack.enter_context(patch.object(p, "stage", record))
            if arm == "plain":
                stack.enter_context(patch.object(self_review, "GUIDE", PLAIN))
            p.worker.run()
        seconds = round(time.monotonic() - started, 3)
        last = p.run.events[-1]
        status = p.stats.get("decision", "error")
        if arm == "plain" and status == "declined":
            status = "staged"
        if status in ("proposed", "staged", "declined"):
            result["blocked"] = ""
        if not last["ok"]:
            reason = last["text"]
            if reason.startswith("Review timed out"):
                status = "timeout"
            elif reason.startswith(("The suggested edit", "The review did not cite", "The cited frame",
                                    "That change would", "The agent returned an invalid")):
                status = "invalid"
            else:
                # Stop on setup problems. Do not silently turn a failed batch into abstentions.
                save(root / "failure" / f"{name}.json", dict(result, seconds=seconds, error=reason))
                raise ValueError(f"Review unavailable on {name}: {reason}")
        result.update(status=status, seconds=seconds)
        if p.movie.exists() and "guard" in result:
            if replay is None:
                target = root / "candidates" / f"{name}.mp4"
                target.parent.mkdir(exist_ok=True)
                shutil.copyfile(p.movie, target)
            result["candidate"] = digest(p.movie.read_bytes())
        if replay is not None and replay.get("candidate") != result.get("candidate"):
            raise ValueError("Replay changed a movie")
        save(path, result)
        print(name, status, seconds, flush=True)
    finally:
        p.close()


# New evidence is available only for these inspected cases. No resampling the first call.
RECHECK = {(name, "note", "focused") for name in ("steam", "dawn", "hop", "scales")}


def freeze():
    """Bind the prompts, sampling, safeguards, ballots and first-cut inputs to this run."""
    source = Path(self_review.__file__).parent
    files = [source / f"{name}.py" for name in ("review_agent", "self_review", "review_frames", "proposals", "revision")]
    files += [HERE / name for name in ("cases.json", "films.py", "run.py", "ballots.py", "protocol.md")]
    return {path.name: digest(path.read_bytes()) for path in files}


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    root = p.parse_args().root.resolve()
    setup(root)
    protocol = root / "freeze.json"
    if not read(root / "calibration.json")["passed"]:
        raise ValueError("Calibration incomplete")
    if protocol.exists() and read(protocol) != freeze():
        raise ValueError("Study inputs changed")
    save(protocol, freeze())
    for row in assignments():
        run(root, row)
