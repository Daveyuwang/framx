"""Replay deterministic preference decisions against the framx on PYTHONPATH, using disposable data."""
import json
import os
import tempfile
from unittest.mock import patch

from framx import __version__, edit_log, habits


def run(votes):
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, FRAMX_DATA=folder):
        for source, value, duration, platform in votes:
            edit_log.log(dict(source=f"{folder}/{source}.mov", output=f"{folder}/{source}.mp4", purpose=platform,
                              seconds={"before": 50, "after": duration}, before={"fit": "crop"},
                              ops=[dict(op="set", field="fit", to=value)], cost={"total": 1}))
        choices = habits.suggestions()
        return sorted(s["item"]["value"] for s in choices if s["kind"] == "default"), [
            s["seconds"] for s in choices if s["kind"] == "length"]


def replay():
    a = ("a", "blur", 12, "LinkedIn")
    b = ("b", "blur", 32, "LinkedIn")
    c = ("c", "pad", 24, "LinkedIn")
    d = ("d", "pad", 28, "LinkedIn")
    cases = [
        ("one source saved six times", [a]*6, ([], [])),
        ("independent agreement", [a, b], (["blur"], [22])),
        ("uneven save counts", [a]*6 + [b], (["blur"], [22])),
        ("last setting reversed", [a, b, ("a", "pad", 12, "LinkedIn")], ([], [22])),
        ("two against two", [a, b, c, d], ([], [26])),
        ("three against two", [a, b, c, d, ("e", "pad", 36, "LinkedIn")], (["pad"], [28])),
        ("different platforms", [a, ("b", "blur", 32, "TikTok")], ([], [])),
        ("lengthening after a cut", [a, b, ("a", "blur", 65, "LinkedIn")], (["blur"], [])),
    ]
    rows = []
    for name, inputs, expected in cases:
        actual = run(inputs)
        rows.append(dict(case=name, expected=expected, actual=actual, passed=expected == actual))
    return {"version": __version__, "passed": sum(row["passed"] for row in rows), "cases": rows}


if __name__ == "__main__":
    print(json.dumps(replay(), indent=2))
