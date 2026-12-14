"""Compare ranked IDs against the earlier matcher. Source files are optional and stay local."""
import argparse
import json
import subprocess
from pathlib import Path

from . import lookup, study
from .isolation import PREVIEW, compare_inputs

FOLLOW_UP = "994e11c087a9f1af862b2f4c38ba2af2d2c43cbb"
ADS = "14560e28daf23aef5a955a65860ee361e32d7e2479dcf8ca66730be976b6c569"
FILMS = "04f1310024b1a16a5b9c8c2d3803fa921f86fc971e3406d41849b70b81ff1c94"


def source(path, fingerprint):
    raw = path.read_bytes()
    if study.digest(raw) != fingerprint:
        raise ValueError(f"{path.name} is not the pinned source revision")
    return json.loads(raw)


def datasets(ads, films, supported):
    result = {k: list(lookup.queries(k)) for k in ("lookup", "stress", "transfer")}
    if ads:
        rows = [r for section in source(ads, ADS)["sections"] for r in section["prompts"]]
        result["ad_titles"] = [(r["title"], {r["slug"]}) for r in rows]
        result["ad_descriptions"] = [(r["prompt"], {r["slug"]}) for r in rows]
    if films:
        rows = source(films, FILMS)["templates"]
        result["film_titles"] = [(r["title"], {r["id"]}) for r in rows if r["id"] in supported]
    return result


def outcomes(cases, ids):
    hits, skips = set(), set()
    first, either, empty = set(), set(), set()
    for i, ((_, accepted), returned) in enumerate(zip(cases, ids, strict=True), 1):
        if accepted:
            hits.add(i)
            if accepted.intersection(returned[:1]):
                first.add(i)
            if accepted.intersection(returned):
                either.add(i)
        else:
            skips.add(i)
            if not returned:
                empty.add(i)
    return dict(first=hits - first, either=hits - either, skip=skips - empty)


def compare(cases, versions):
    # Store row numbers for mistakes and regressions without redistributing external prompt text.
    scores = {k: outcomes(cases, ids) for k, ids in versions.items()}
    positive = sum(bool(accepted) for _, accepted in cases)
    totals = dict(first=positive, either=positive, skip=len(cases)-positive)
    return dict(total=totals,
                correct={k: {m: totals[m]-len(v) for m, v in d.items()} for k, d in scores.items()},
                misses={k: {m: sorted(v) for m, v in d.items()} for k, d in scores.items()},
                lost_vs_preview={m: sorted(v-scores["preview"][m]) for m, v in scores["candidate"].items()})


def run(revision, ads=None, films=None, check_inputs=False):
    # Freeze the denominator. A missing entry in the candidate must still be tested.
    titles = study._archived(PREVIEW, "from framx.prompts import shots, chinese;"
                             "print(json.dumps({k:[v.title, chinese.copybook()[k]['title']]"
                             " for k,v in shots().items()}))", {})
    sets = datasets(ads, films, titles)
    command = ("from framx import prompts;"
               "print(json.dumps({k:[[m['id'] for m in prompts.search(q)['matches']] for q in qs]"
               " for k,qs in data.items()}))")
    builds = dict(preview=PREVIEW, before_transfer=FOLLOW_UP, candidate=revision)
    inputs = {k: [q for q, _ in rows] for k, rows in sets.items()}
    ids = {k: study._archived(ref, command, inputs) for k, ref in builds.items()}
    result = dict(revisions=builds, results={name: compare(cases, {k: v[name] for k, v in ids.items()})
                                             for name, cases in sets.items()})
    if check_inputs:
        for i, lang in enumerate(("en", "zh")):
            sets[f"titles_{lang}"] = [(pair[i], {key}) for key, pair in titles.items()]
        result["production_inputs"] = compare_inputs(revision, sets)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision", nargs="?", default="HEAD")
    parser.add_argument("--ads", type=Path, help="pinned prompts.json")
    parser.add_argument("--films", type=Path, help="pinned templates/index.json")
    parser.add_argument("--check-inputs", action="store_true",
                        help="check production messages and fail on individual retrieval regressions")
    args = parser.parse_args()
    ref = subprocess.check_output(["git", "rev-parse", "--verify", args.revision + "^{commit}"], text=True).strip()
    report = run(ref, args.ads, args.films, args.check_inputs)
    print(json.dumps(report, indent=2))
    if args.check_inputs and any(any(row["lost_vs_preview"].values()) for row in report["results"].values()):
        raise SystemExit("Retrieval regressed on previously correct rows. See lost_vs_preview.")
