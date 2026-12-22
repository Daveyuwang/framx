"""Run each review in a fresh process. No judge answers are available to this program."""
import argparse
import contextlib
import os
import random
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from framx import proposals, render, review, review_agent, self_review
from ..models import digest, read, save
from ..self_review.run import PLAIN
from .films import AUTHOR, HERE, SPLITS, setup

BASE = "ae8c439ece69b6b415843ac811cc086f4c54f4cb"
RIDGE_BASE = "05e010ea9ef062697d43263be9e816ab81c850a2"
ARMS = ("plain", "checked", "local", "generic", "brief")
PREVIEW = ("local", "generic", "brief", "previous")
CAMERA = ("camera", "neutral")
V092 = ("ridge", *CAMERA)


def methods(split):
    if split in CAMERA:
        return ("previous", "brief")
    if split == "ridge":
        return ("plain", "previous", "brief")
    return ("plain", "checked", "local", "brief") if split == "canyon" else ARMS


def budget(split):
    # The tower took one call, then the authored camera pilot used 20.
    return {"dev": 160, "test": 600, "canyon": 368, "ridge": 140, "camera": 99, "neutral": 79}[split]


def review_mode(split, arm):
    """Isolate the experimental alternatives from released reviewers and older replays."""
    mode = "0"
    if arm == "brief":
        mode = "camera" if split in CAMERA else "1" if split == "ridge" else "0"
    return patch.dict(os.environ, FRAMX_REVIEW_ALTERNATIVES=mode)


def queue(cases, split):
    assignments = [(key, arm) for key in cases for arm in methods(split)]
    random.Random(9021).shuffle(assignments)
    return assignments


def order(key, count):
    return random.Random(f"9022/{key}").sample(range(count), count)


def same_cut(root, key, arm):
    """Let each version render the same MP4 once so both can reuse the mix from their own record."""
    original = root / "cuts" / f"{key}.mp4"
    if arm in PREVIEW:
        return original
    path = root / "baseline" / original.name
    if not path.exists():
        path.parent.mkdir(exist_ok=True)
        render.render_timeline(review.record(original)["request"], path, use_defaults=False)
    return path


def run(root, key, case, arm, *, split=None):
    setup(root)
    name = f"{key}-{arm}"
    trial = root / "trials" / (name + ".json")
    if trial.exists():
        return
    first = read(root / "authors" / f"{key}.json")
    if "movie" not in first:
        save(trial, dict(status="missing"))
        return
    movie = same_cut(root, key, arm)
    if digest(movie.read_bytes()) != first["movie"] or digest(case["brief"]) != first["brief"]:
        raise ValueError("First cut or its brief changed")
    other = "previous" if split in V092 else "generic"
    peer = root / "trials" / f"{key}-{other if arm == 'brief' else 'brief'}.json"
    previous = read(peer)["calls"] if arm in (other, "brief") and peer.exists() else []
    record = dict(movie=first["movie"], brief=first["brief"], calls=[], native_base=True)
    call = review_agent.ask
    # Resume only on an infrastructure error. Never ask again for a previously completed answer.
    failure = root / "failures" / f"{name}.json"
    partial = read(failure) if failure.exists() else {}
    if partial:
        record["interruptions"] = [*partial.get("interruptions", []), partial["error"]]
    preview = arm in PREVIEW
    flags = {"original_brief": True} if preview else {}
    started = time.monotonic()
    p = proposals.Proposal(movie, {"version": review.record(movie)["mtime"]}, case["brief"],
                           AUTHOR["agent"], AUTHOR["model"], saved=True, visual=True, **flags)
    stage = p.stage

    def ask(meta, text, schema, image, cancel, timeout):
        if any(meta[k] != v for k, v in AUTHOR.items()) or case["brief"] not in text:
            raise ValueError("Configuration changed")
        trace = dict(prompt=digest(text), schema=digest(str(schema)), image=digest(image),
                     prompt_bytes=len(text.encode()), image_bytes=len(image))
        record["calls"].append(trace)
        completed = partial.get("calls", [])
        index = len(record["calls"]) - 1
        if index < len(completed) and "answer" in completed[index]:
            answer = completed[index]
            if not all(trace[k] == answer[k] for k in ("prompt", "schema", "image")):
                raise RuntimeError("Cannot resume a different review")
            trace.update(answer, resumed=True)
            return answer["answer"], {k: answer[k] for k in ("seconds", "usage", "served")}
        if previous and all(trace[k] == previous[0][k] for k in ("prompt", "schema", "image")):
            original = previous[0]
            trace.update(original, reused_from=peer.stem)
            if "answer" not in original:
                raise ValueError(original["failure"])
            return original["answer"], {k: original[k] for k in ("seconds", "usage", "served")}
        begin = time.monotonic()
        try:
            answer, stats = call(meta, text, schema, image, cancel, timeout)
        except ValueError as e:
            trace.update(seconds=round(time.monotonic() - begin, 3), failure=str(e))
            raise
        trace.update(stats, answer=answer)
        return answer, stats

    def capture(*args):
        diff, rendered = stage(*args)
        record.update(guard=diff["picture_guard"], verification=diff["verification"], changes=diff["changes"],
                      alignment=diff["alignment"], clipped=len(rendered["clipped"]), reused=rendered["reused"])
        return diff, rendered

    def choose(proposal, n, takes, send):
        record["options"] = [t.option.answer(t.evidence[0], "local") for t in takes[1:]]
        record["evidence"] = [list(t.evidence) for t in takes[1:]]
        if arm == "local":
            return takes[1], record["options"][0]
        return vote(proposal, n, takes, send)

    try:
        with contextlib.ExitStack() as stack:
            use = stack.enter_context
            use(review_mode(split, arm))
            use(patch.object(review_agent, "ask", ask))
            use(patch.object(p, "stage", capture))
            if arm == "plain":
                use(patch.object(self_review, "GUIDE", PLAIN))
                use(patch.object(self_review, "second_look", return_value=None))
            if arm == "checked":
                side = "AB"[order(key, 2).index(1)]
                record["candidate_side"] = side
                use(patch.object(self_review.secrets, "choice", return_value=side))
            if preview:
                from framx import review_preview, review_intent
                vote, interpret = review_preview.vote, review_intent.read
                use(patch.object(review_preview, "vote", choose))
                use(patch.object(review_preview, "order", lambda count: order(key, count)))
                if arm == "generic":
                    use(patch.object(review_intent, "read", lambda brief: interpret(brief, targeted=False)))
            p.worker.run()
        measured = time.monotonic() - started
        reused = sum(c["seconds"] for c in record["calls"] if c.get("reused_from") or c.get("resumed"))
        record.update(seconds=round(measured + reused, 3), measured=round(measured, 3))
        last = p.run.events[-1]
        status = p.stats.get("decision", "error")
        if not last["ok"]:
            error = last["text"]
            if error.startswith("Review timed out"):
                status = "timeout"
            elif error.startswith(("The suggested edit", "The review did not cite", "The cited frame",
                                   "That change would", "The agent returned an invalid", "Invalid preview vote")):
                status = "invalid"
            else:
                save(failure, dict(record, error=error))
                raise ValueError(f"Review infrastructure failed for {name}: {error}")
            record["error"] = error
        if arm == "plain" and status == "declined":
            status = "proposed"  # saw a change that passed local checks, deliberately omitted the second look
        record["status"] = status
        if status == "blocked":
            record["error"] = last["text"]
        if p.movie.exists() and "guard" in record:
            target = root / "candidates" / (name + ".mp4")
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(p.movie, target)
            record["candidate"] = digest(target.read_bytes())
        save(trial, record)
        print(name, status, record["seconds"], "shared" if reused else "", flush=True)
    finally:
        p.close()


def freeze():
    base = Path(self_review.__file__).parent
    sources = [base / (m + ".py") for m in ("self_review", "review_frames", "review_agent", "proposals",
                                            "review_intent", "review_preview", "revision", "timeline", "render")]
    sources += [HERE / f for f in ("sources.json", "dev.json", "test.json", "protocol.md", "films.py", "run.py")]
    sources += [HERE / f for f in ("score.py", "ballots.py", "delivery.py")]
    sources += [HERE / f for f in ("canyon.md", "canyon.json", "canyon-sources.json")]
    sources += [HERE / f for f in ("ridge.md", "ridge.json", "ridge-sources.json")]
    sources += [HERE / f for f in ("camera.md", "camera.json", "camera-sources.json")]
    sources += [HERE / f for f in ("neutral.md", "neutral.json")]
    sources += [HERE.parent / "self_review" / name for name in ("ballots.py", "run.py", "films.py", "score.py")]
    sources += [HERE.parent / name for name in ("models.py", "score.py")]
    return {str(f.relative_to(base) if f.parent == base else f.relative_to(HERE.parent)): digest(f.read_bytes())
            for f in sources}


def experiment(root, split, arms=None):
    cases = read(HERE / f"{split}.json")
    version, base = ("v0.9.2", RIDGE_BASE) if split in V092 else ("v0.9.1", BASE)
    tag = subprocess.check_output(["git", "rev-parse", version + "^{commit}"], text=True).strip()
    if tag != base:
        raise ValueError("Unexpected comparator tag")
    snapshot = dict(files=freeze(), author=AUTHOR, split=split, base=base)
    lock = root / "inputs.json"
    if lock.exists() and read(lock) != snapshot:
        raise ValueError("Inputs changed. Use a fresh run directory")
    save(lock, snapshot)
    with tempfile.TemporaryDirectory() as temp:
        archive = Path(temp) / "baseline.tar"
        subprocess.run(["git", "archive", base, "src/framx", "-o", str(archive)], check=True)
        with tarfile.open(archive) as packed:
            packed.extractall(temp, filter="data")
        for key, arm in queue(cases, split):
            if (arms and arm not in arms) or (root / "trials" / f"{key}-{arm}.json").exists():
                continue
            source = Path(temp) / "src" if arm in ("plain", "checked", "previous") else Path(self_review.__file__).parents[1]
            env = {**os.environ, "PYTHONPATH": str(source) + os.pathsep + os.environ.get("PYTHONPATH", "")}
            subprocess.run([sys.executable, "-m", "eval.quality.original_brief.run", str(root), split,
                            "--one", key, arm, str(source)], env=env, check=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("split", choices=SPLITS)
    p.add_argument("--arms", nargs="+", choices=(*ARMS, "previous"))
    p.add_argument("--one", nargs=3, help=argparse.SUPPRESS)
    args = p.parse_args()
    if args.one:
        key, arm, location = args.one
        if Path(self_review.__file__).resolve().parents[1] != Path(location).resolve():
            raise ValueError("Unexpected module origin")
        run(args.root.resolve(), key, read(HERE / f"{args.split}.json")[key], arm, split=args.split)
    else:
        experiment(args.root.resolve(), args.split, args.arms)
