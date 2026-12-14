"""Prepare, run and replay the visual preference pilot. See protocol.md."""
import argparse
import json
import random
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from framx import prompts

from .models import CLAUDE, CODEX, digest, fields, read, save, trial

HERE = Path(__file__).resolve().parent
ARMS = ("base", "timing", "match", "full")
BRIEFS = read(HERE / "briefs.json")
OVERLAP = {
    "13": "Dreamlike Paris street. Three shots, end on the rain.",
    "14": "Product commercial. Show what turns and finish with the full speaker.",
    "15": "Screen recording. Teach the shortcut from a long cut to a shorter cut.",
}
LEGACY = "a171e74580aacfa0e3542e5d4cda1f1fbcd225d7"
ENGINE = "08ee09e76e285e80dafb58b6a4706014d5e9f01f"
# Includes all 60 treatments, prompts, IDs, links and both source revisions.
INPUT_SHA256 = "7b7ea80d0a4b9a0cd59ccc0c84bc3f2727aab251257c959263a2a8c48a289fca"
AUTHOR = """Make an original silent motion illustration, 6 seconds, 960 by 540, 24 fps, for this request:
{brief}

Deliver the complete animation in a single self-contained SVG with xmlns and viewBox='0 0 960 540'.
Use original shapes, rich art direction and legible motion. No writing, logos, well-known characters or borrowed scenes.
Use native SVG SMIL animate/animateTransform/animateMotion and presentation attributes. Chrome will seek to exact times.
Give the full frame a background. Plain SVG shapes, groups, local defs, gradients, masks, clips, patterns,
local references and simple filters are available. No style, text, foreignObject, image, links to files, external URLs,
scripts, HTML, fonts, events or CSS. Use single quotes around XML attributes and ensure valid XML.
Keep the SVG compact, ideally under 10,000 characters. Answer with JSON only, field svg. Do not use tools or files."""
RUBRIC = """You are comparing four finished six-second silent animations for this request:
{brief}

All must be original and text-free. The four sheets A B C D show decoded frames in reading order,
four samples per second, with times in seconds. Use pictures alone. Do not use tools or files.
Rank what you would show the client. Check the requested subject and restrictions, readability of the action,
composition, continuity, rhythm and how well the feeling comes across. Penalize clear brief violations
even in attractive work. Inspect each sheet across time. Do not assume motion between samples.
Tie visibly equivalent versions. A difference in style alone is no reason to prefer one.
Reply with just one JSON object with keys A, B, C, D. Each value is an object with rank (integer 1 best
to 4 worst, use equal ranks for ties), violation (a specific hard brief violation or the empty string)
and evidence (one concise observation with a specific visible time in seconds). Do not explain the procedure."""
AUTHOR_SCHEMA = fields(svg={"type": "string"})
JUDGE_SCHEMA = fields(**{letter: fields(rank={"type": "integer", "enum": [1, 2, 3, 4]},
                                      violation={"type": "string"}, evidence={"type": "string"}) for letter in "ABCD"})


def _archived(revision, command, data):
    """Run the pinned framx build in isolation, without changing the checkout."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        archive = subprocess.check_output(["git", "archive", "--format=tar", revision, "src/framx"], cwd=HERE.parents[1])
        subprocess.run(["tar", "-xf", "-", "-C", tmp], input=archive, check=True)
        setup = "import sys,json;sys.path[:0]=['src',sys.argv[1]];data=json.load(sys.stdin);"
        return json.loads(subprocess.check_output([sys.executable, "-I", "-c", setup+command, HERE.parents[1]],
                                                 cwd=root, text=True, input=json.dumps(data)))


def contexts(brief, example):
    result = prompts.search(brief, 6, "16:9")
    chosen = prompts.selected(result)

    def note(shot, plan):
        parts = []
        if shot:
            parts.append(shot["idea"])
        if plan:
            parts.append(prompts.format_beats(plan))
        if shot:
            parts.append("Check the export. " + shot["check"])
        return ("Optional shot idea. Keep the brief and confirmed choices first. Borrow only the relevant action.\n"
                + "\n".join(parts)) if parts else ""

    neutral = prompts.treatment(brief, 6, "16:9")
    return dict(base=note(example, None), timing=note(example, neutral), match=note(chosen or example, None),
                full=note(chosen or example, result if chosen else None)), chosen


def inputs():
    cases = {**BRIEFS, **OVERLAP}
    untouched = {"outside": "Two tuning forks ring in a vacuum.", "skip": "Paris without examples",
                 "edit": "Correct a name in the captions."}
    briefs = {**cases, **untouched}
    old = _archived(LEGACY, "from framx import creative;"
                    "print(json.dumps({k:creative.discover(b).get('example') for k,b in data.items()}))", briefs)
    treatments = _archived(ENGINE, "from eval.quality.study import contexts;"
                           "print(json.dumps({k:contexts(*v) for k,v in data.items()}))",
                           {k: [brief, old[k]] for k, brief in briefs.items()})
    for name in untouched:
        notes, _ = treatments[name]
        if not notes["base"] == notes["match"] == notes["full"] == "":
            raise AssertionError(f"Unexpected treatment for {name}")
    data = {}
    for case, brief in cases.items():
        notes, chosen = treatments[case]
        data[case] = dict(brief=brief, old=old[case], match=chosen, notes=notes)
    plan = dict(cases=data, untouched=untouched, author=AUTHOR, judge=RUBRIC, engine=ENGINE, legacy=LEGACY)
    verify_inputs(plan)
    return plan


def verify_inputs(plan):
    # Permit unrelated bug fixes only when every experimental input remains byte-identical.
    if digest(json.dumps(plan, indent=2, ensure_ascii=False) + "\n") != INPUT_SHA256:
        raise ValueError(f"Inputs no longer match {ENGINE}. Use the archived inputs.json for this experiment.")


def order():
    work = []
    for seed, cases in ((903, BRIEFS), (904, OVERLAP)):
        jobs = [(k, arm) for k in cases for arm in ARMS]
        random.Random(seed).shuffle(jobs)
        work.extend(jobs)
    return work


def author_prompt(inputs, case, arm):
    row = inputs["cases"][case]
    return "\n\n".join(filter(bool, (inputs["author"].format(brief=row["brief"]), row["notes"][arm])))


def produce(root, jobs):
    plan = read(root / "inputs.json")
    verify_inputs(plan)

    def render(job):
        case, arm = job
        target = root / "art" / f"{case}-{arm}.json"
        trial(target, CODEX, author_prompt(plan, case, arm), AUTHOR_SCHEMA)

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        # Submit one batch at a time, so a network error cannot start the rest of the study.
        queue = order()
        for i in range(0, len(queue), jobs):
            list(pool.map(render, queue[i:i + jobs]))


def positions():
    rng = random.Random(905)
    tasks = []
    for case in [*BRIEFS, *OVERLAP, "cal1", "cal2", "sensitivity"]:
        names = list(ARMS)
        rng.shuffle(names)
        tasks.extend([(case, pos) for pos in (names, names[::-1])])
    random.Random(906).shuffle(tasks)
    return tasks


def review(root, judge, jobs):
    from .screen import sheets, CONTROLS
    plan = read(root / "inputs.json")
    verify_inputs(plan)
    model = {"opus": CLAUDE, "astra": CODEX}[judge]

    def grade(task):
        i, (case, pos) = task
        brief = CONTROLS[case] if case in CONTROLS else plan["cases"][case]["brief"]
        prompt = plan["judge"].format(brief=brief)
        images = sheets(root, case, pos)
        path = root / "judges" / judge / f"{i:02}.json"
        trial(path, model, prompt, JUDGE_SCHEMA, images)

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        queue = list(enumerate(positions()))
        for i in range(0, len(queue), jobs):
            list(pool.map(grade, queue[i:i + jobs]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("stage", choices=("prepare", "produce", "opus", "astra"))
    parser.add_argument("--jobs", type=int, choices=range(1, 4), default=1)
    args = parser.parse_args()
    if args.stage == "prepare":
        target = args.root / "inputs.json"
        if target.exists():
            raise FileExistsError(target)
        save(target, inputs())
        print("Inputs SHA256", digest(target.read_bytes()))
    elif args.stage == "produce":
        produce(args.root, args.jobs)
    else:
        review(args.root, args.stage, args.jobs)
