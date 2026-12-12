"""Validate a small, explicit subset of v1 revision rules. Never infer permissions from an edit."""
import math


class InvalidRules(ValueError):
    pass


def load(path):
    import yaml

    class UniqueLoader(yaml.SafeLoader):
        def construct_mapping(self, node, deep=False):
            mapping = super().construct_mapping(node, deep=deep)
            if len(mapping) != len(node.value):
                raise InvalidRules("duplicate rule field")
            return mapping

    try:
        document = yaml.load(path.read_text(), Loader=UniqueLoader)
    except yaml.YAMLError as e:
        raise InvalidRules(str(e)) from e
    if document is None:
        raise InvalidRules("empty rules file")
    return document


def parse(document):
    if document is None:
        return []
    if (not isinstance(document, dict) or type(document.get("version")) is not int or document["version"] != 1
            or document.keys() - {"version", "preserve", "require"}):
        raise InvalidRules("expected version 1 with preserve or require rules")
    rules, ids = [], set()
    for group in ("preserve", "require"):
        rows = document.get(group, [])
        if not isinstance(rows, list):
            raise InvalidRules(f"{group} must be a list")
        for idx, row in enumerate(rows, 1):
            if not isinstance(row, dict):
                raise InvalidRules("each rule must be an object")
            rid = row.get("id", f"{group}-{idx}")
            if not isinstance(rid, str) or not rid.strip() or rid in ids:
                raise InvalidRules("rule IDs must be unique nonempty strings")
            ids.add(rid)
            if group == "preserve":
                if (row.keys() - {"id", "track", "scope"} or row.get("track") not in ("mix", "picture", "music", "narration")
                        or row.get("scope", "absolute") not in ("absolute", "retained")):
                    raise InvalidRules("preserve takes track (mix, picture, music or narration) and scope (absolute or retained)")
            else:
                seconds = row.get("seconds")
                if (row.keys() - {"id", "op", "seconds"} or row.get("op") not in ("duration_under", "trim_head")
                        or type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds <= 0):
                    raise InvalidRules("require takes op (duration_under or trim_head) and positive seconds")
            rules.append({**row, "id": rid})
    if not rules:
        raise InvalidRules("give at least one rule or omit rules for plain comparison")
    return rules


def _judge(rule, result):
    changes = result["changes"]
    if rule.get("op") == "duration_under":
        length = result["candidate"]["duration_s"]
        return ("pass" if length < rule["seconds"] else "fail"), f"Measured duration {length:g} s.", []
    if not result["alignment"]:
        return "unknown", "Cannot align the retained material.", []
    if rule.get("op") == "trim_head":
        alignment = result["alignment"][0]
        trim = alignment["before_s"][0]
        match = trim > 0 and abs(trim - rule["seconds"]) <= alignment["frame_s"] + 1e-9
        edits = [c["id"] for c in changes if c["track"] == "timeline"]
        return ("pass" if match else "fail"), f"Observed head trim {trim:g} s.", edits
    track = rule["track"]
    if track in ("music", "narration"):
        return "unknown", "The delivery has no isolated stem.", []
    hits = [c["id"] for c in changes if c["track"] == track or
            (c["track"] == "timeline" and rule.get("scope") != "retained")]
    if hits:
        return "fail", f"The protected {track} changed.", hits
    if track == "picture" and any(c["state"] == "approximate" for c in result["coverage"]):
        return "unknown", "Decoded pixels differ below the localisation threshold.", []
    if track == "mix" and not result["base"]["audio"]:
        return "unknown", "There is no mix to verify.", []
    return "pass", f"The retained {track} matches within the reported tolerances.", []


def evaluate(rules, result):
    answers = []
    for rule in rules:
        state, reason, changes = _judge(rule, result)
        answers.append(dict(**rule, state=state, reason=reason, changes=changes))
    states = {row["state"] for row in answers}
    result["rules"] = answers
    result["verification"] = next((s for s in ("fail", "unknown", "pass") if s in states), "not_requested")
