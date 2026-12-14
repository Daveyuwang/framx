"""Fast, offline index diagnostic. These catalogue-derived labels do not measure creative quality."""
import argparse
import json
import statistics
import time
from pathlib import Path

from framx import prompts
from framx.prompts import library


def queries(dataset="lookup"):
    for row in Path(__file__).with_name(dataset + ".txt").read_text().splitlines():
        if row and not row.startswith("#"):
            brief, expected = row.split("|")
            yield brief, set() if expected == "-" else set(expected.split())


def evaluate(dataset="lookup"):
    examples = list(queries(dataset))
    subjects = set().union(*(entry.subjects for entry in library.shots().values()))
    results = []
    for query, allowed in examples:
        if allowed - library.shots().keys():
            raise ValueError(f"unknown reference for {query}")
        result = prompts.search(query)
        full = [match["id"] for match in result["matches"]]
        # Preserve the original explicit skip decision. Remove descriptive modifiers and format evidence.
        simple = []
        if result["status"] in ("matched", "unmatched"):
            terms, excluded = library.concepts(query)
            terms = {k: v for k, v in terms.items() if k in subjects}
            simple = [shot.key for shot, why in library.rank(terms, excluded, None, None)]
        results.append(dict(query=query, allowed=sorted(allowed), full=full, subject=simple))
    positives = [r for r in results if r["allowed"]]
    negatives = [r for r in results if not r["allowed"]]
    scores = {}
    for arm in ("subject", "full"):
        scores[arm] = dict(first=sum(bool(set(r[arm][:1]).intersection(r["allowed"])) for r in positives),
                           either=sum(bool(set(r[arm]).intersection(r["allowed"])) for r in positives),
                           abstain=sum(not r[arm] for r in negatives))
    return dict(queries=len(positives), skip=len(negatives), scores=scores, results=results)


def measure(repeats, dataset="lookup"):
    # Warm steady state, no network, memory profile I/O or server startup.
    qs = [q for q, _ in queries(dataset)]
    times = []
    for _ in range(repeats):
        for q in qs:
            t = time.perf_counter_ns()
            prompts.search(q)
            times.append((time.perf_counter_ns() - t) / 1e6)
    return dict(lookups=len(times), median_ms=round(statistics.median(times), 3),
                p95_ms=round(statistics.quantiles(times, n=20)[-1], 3))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--set", choices=("lookup", "stress", "transfer"), default="lookup")
    p.add_argument("--time", action="store_true", help="also measure warmed searches")
    p.add_argument("--details", action="store_true", help="show expected and returned references")
    args = p.parse_args()
    stats = evaluate(args.set)
    if not args.details:
        stats.pop("results")
    if args.time:
        stats.update(measure(25, args.set))
    print(json.dumps(stats, indent=2, ensure_ascii=False))
