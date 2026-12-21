"""Supplementary checks on requested Mandarin SRTs. The editorial grade is independent.

Use the scripted original and measured speech durations from generation. Locate
each retained take by its audio in the final movie. Compare a cue boundary only
when it lines up with a complete utterance in the text. This deliberately leaves
unmatched or combined boundaries unscored, and reports the denominator.
"""
import argparse
import json
from pathlib import Path
from statistics import median
import unicodedata

from .evidence import HERE, read
from .ride import LINES

LENGTHS = read(HERE / "utterances.json")


def letters(value):
    return "".join(c for c in unicodedata.normalize("NFKC", value) if c.isalnum())


def distance(a, b):
    costs = list(range(len(b)+1))
    for i, x in enumerate(a, 1):
        previous, costs = costs, [i]
        for j, y in enumerate(b, 1):
            costs.append(min(costs[-1]+1, previous[j]+1, previous[j-1]+(x != y)))
    return costs[-1]


def alignment(media, turn):
    keep = [0, 1, 4, 5, 6, 7] + ([8] if turn == 1 else [])
    expected = "".join(letters(LINES[i]) for i in keep)
    starts, ends = {}, {}
    actual = ""
    for start, end, text in media["captions"]:
        starts[len(actual)] = start
        actual += letters(text)
        ends[len(actual)] = end

    result = {"characters": len(expected), "edits": distance(expected, actual), "possible": len(keep)*2}
    errors, offset = [], 0
    for i in keep:
        left = offset
        offset = left + len(letters(LINES[i]))
        stamp, certainty = media["lines"][i]
        if stamp is None or certainty < .9 or actual != expected:
            continue
        if left in starts:
            errors.append(starts[left] - stamp)
        if offset in ends:
            errors.append(ends[offset] - (stamp + LENGTHS[i]))
    result["compared"] = len(errors)
    if errors:
        result["median_absolute_ms"] = round(median(map(abs, errors)) * 1000, 1)
        result["max_absolute_ms"] = round(max(map(abs, errors)) * 1000, 1)
    return result


def report(reports):
    for doc in reports:
        for pair in doc["pairs"]:
            if pair["case"] != "ride":
                continue
            for arm in ("alone", "framx"):
                for turn in pair[arm]["turns"][:2]:
                    for movie in turn["movies"]:
                        media = movie["media"]
                        if media.get("captions") and media.get("lines"):
                            yield dict(experiment=doc["tag"], arm=arm, turn=turn["turn"],
                                       **alignment(media, turn["turn"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", nargs="+", type=Path)
    print(json.dumps(list(report(map(read, parser.parse_args().reports))), indent=2))
