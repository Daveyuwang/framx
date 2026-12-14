"""Count completed local ballots. One randomized page per viewer, separate from model votes."""
import argparse
import json
from collections import Counter
from pathlib import Path

from .ballot import arrange, edits, fingerprint, shots
from .models import read
from .score import RESULTS
from .study import OVERLAP


def tally(records, checks=None):
    if not records:
        raise ValueError("No completed ballots.")
    arms = records[0]["arms"]
    editing = arms == ["bare", "framx"]
    review = arms == ["original", "reviewed"]
    overlap = records[0]["overlap"]
    original_brief = arms == ["original", "brief"]
    if original_brief:
        from .original_brief.watch import movies as brief_pairs
        if checks is not None or overlap:
            raise ValueError("Use the fixed original brief comparison.")
        movies = brief_pairs()
        if fingerprint(arms, movies) != records[0]["fingerprint"]:
            from .original_brief.score import RESULTS as study
            followup = study / "canyon" / "records.json"
            if followup.exists():
                data = read(followup)
                movies = brief_pairs(data)
                if fingerprint(arms, movies) != records[0]["fingerprint"]:
                    from .original_brief.recheck import current
                    movies = brief_pairs(current(data, read(followup.with_name("current.json"))))
    elif review:
        from .self_review.watch import movies as reviewed
        if checks is not None or overlap:
            raise ValueError("Use the fixed self-review comparison.")
        movies = reviewed()
    elif editing:
        if checks is not None or overlap:
            raise ValueError("The editing comparison only uses the archived films.")
        movies = edits(read(RESULTS / "editing" / "trial.json")["media"])
    else:
        if checks is None:
            checks = read(RESULTS / "trial.json")["checks"]
        movies = shots(checks, arms, overlap)
    key = fingerprint(arms, movies)
    counts = {case: Counter() for case in movies}
    seen = set()
    for row in records:
        if (row["version"] != 2 or row["kind"] != "human" or row["arms"] != arms
                or row["overlap"] != overlap or row["fingerprint"] != key):
            raise ValueError("Use ballots from the same comparison and exports.")
        if row["seed"] in seen:
            raise ValueError("Repeated ballot seed. Generate a separate page for each viewer.")
        seen.add(row["seed"])
        order = list(movies)
        sides = arrange(order, row["seed"])
        for case, side, vote in zip(order, sides, row["votes"], strict=True):
            display = arms[::-1] if side else arms
            choices = {"A": display[0], "B": display[1], "tie": "tie"}
            if (vote["case"] != case or vote["display"] != display or vote["choice"] not in choices
                    or vote["preferred"] != choices[vote["choice"]]):
                raise ValueError("A vote does not match the randomized display.")
            counts[case][vote["preferred"]] += 1

    # Report each actual pair. Avoid treating repeated briefs or votes as independent experiments.
    groups = {}
    for case, votes in counts.items():
        group = "editing" if editing else "overlap" if case in OVERLAP else "primary"
        if original_brief:
            group = "brief"
        elif review:
            group = "titles" if case.startswith("titles-") else case.split("-")[2]
        groups.setdefault(group, {})[case] = {name: votes[name] for name in [*arms, "tie"]}
    return dict(ballots=len(seen), fingerprint=key, cases=groups)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--checks", type=Path, help="checks.json from your own renders")
    args = parser.parse_args()
    try:
        result = tally([read(path) for path in args.files], read(args.checks) if args.checks else None)
    except (KeyError, ValueError, TypeError, OSError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))
