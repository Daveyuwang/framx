"""Check the translation of a distinctive, same-size patch on one exact output frame."""
from fractions import Fraction

import numpy as np

from . import media


MIN_SCORE = .96
MIN_GAP = .05
MIN_EDGE = 12


def _unknown(reason, **details):
    return {"state": "unknown", "reason": reason, "measurement": details}


def _locate(picture, template):
    import cv2
    scores = cv2.matchTemplate(picture, template, cv2.TM_CCOEFF_NORMED)
    _, best, _, (x, y) = cv2.minMaxLoc(scores)
    # Exclude the same peak's immediate neighbourhood, then look for a second
    # plausible copy anywhere else in the image. Never prefer the expected offset.
    scores[max(0, y-2):y+3, max(0, x-2):x+3] = -2
    other = cv2.minMaxLoc(scores)[1]
    return x, y, best, other


def match(before, after, rule):
    height, width = before.shape
    x0, y0, w, h = rule["region"]
    x, y = round(x0*width), round(y0*height)
    right, bottom = round((x0+w)*width), round((y0+h)*height)
    patch = before[y:bottom, x:right]
    want = [round(v*s) for v, s in zip(rule["by"], (width, height))]
    tolerance = rule.get("tolerance_px", 1)
    details = dict(region_px=[x, y, right-x, bottom-y], expected_px=want, tolerance_px=tolerance,
                   min_score=MIN_SCORE, min_gap=MIN_GAP)
    label = f'Frame {rule["frame"]}'
    if min(patch.shape) < MIN_EDGE or np.std(patch) < 6:
        return _unknown(f"{label} needs a distinctive patch at least {MIN_EDGE} pixels on each side.", **details)
    left, top, best, other = _locate(before, patch)
    if (left, top) != (x, y) or best - other < MIN_GAP:
        return _unknown(f"{label} has no unique match in the original. Choose a more distinctive region.", **details)
    left, top, best, other = _locate(after, patch)
    details.update(score=round(best, 6), next_score=round(other, 6) if other >= -1 else None)
    if best < MIN_SCORE or best - other < MIN_GAP:
        return _unknown(f"{label} has no clear, unique match in the revision. Compare the frames manually.", **details)
    measured = [left-x, top-y]
    ok = all(abs(a-b) <= tolerance for a, b in zip(measured, want))
    if any(want) and not any(measured):
        ok = False
    return {"state": "pass" if ok else "fail",
            "reason": f"On frame {rule['frame']} the patch moved {measured} px. Expected {want} px within {tolerance} px on each axis.",
            "measurement": dict(details, shift_px=measured)}


def measure(rules, base, candidate, a, b, cancel):
    """Measure only requested positions. Multiple rules on the same frame share two native decodes."""
    groups = {}
    for rule in rules:
        if rule.get("op") == "move_region":
            groups.setdefault(rule["frame"], []).append(rule)
    if not groups:
        return {}
    size = (base["width"], base["height"])
    fps = Fraction(base["fps"] or 0)
    count = base["frames"]
    if (size != (candidate["width"], candidate["height"]) or not fps or fps != Fraction(candidate["fps"] or 0)
            or count != candidate["frames"] or not np.allclose(a.times, b.times, rtol=0, atol=1e-5)
            or not np.allclose(a.times, np.arange(count+1)/float(fps), rtol=0, atol=1e-5)):
        return {r["id"]: _unknown("Use the same frame size and constant picture clock for a region move.")
                for group in groups.values() for r in group}
    answers = {}
    for frame, group in groups.items():
        media.check_cancel(cancel)
        if frame >= count:
            answers.update({r["id"]: _unknown(f"Frame {frame} is outside this movie.") for r in group})
            continue
        try:
            before, after = (media.output_frame(info["path"], frame, fps, *size, info["hdr"], gray=True, cancel=cancel)
                             for info in (base, candidate))
        except RuntimeError as exc:
            answers.update({r["id"]: _unknown(str(exc)) for r in group})
            continue
        for r in group:
            media.check_cancel(cancel)
            answers[r["id"]] = match(before, after, r)
    return answers
