"""Where a recording or a film changes to another shot, seen in tiny grey pictures of all its frames."""
import tempfile
from fractions import Fraction
from pathlib import Path

import numpy as np

from .media import busy_rate, capture, ffmpeg, opening, picture_input, probe, sdr

DARK = 21  # of 255. Black is 16 in video
SMALL = "scale=32:18:flags=area", 32 * 18


def shots(path, info: dict, cancel=None) -> list[dict]:
    """The shots of a whole file by number, start and end. "approximate" marks one that starts or ends in the middle of a fade or a
    dissolve."""
    path, end = str(Path(path).resolve()), round(info["duration"], 3)
    rate, (small,) = read(path, 0, end, [SMALL], cancel)
    firsts, slow = starts(small, rate)
    edges = [(0., False), *((round(opening(path, float(k / rate), rate) or float(k / rate), 3), k in slow) for k in firsts[1:]), (end, False)]
    return [{"i": i, "s": a, "e": b, **({"approximate": True} if mixed or then else {})}
            for i, ((a, mixed), (b, then)) in enumerate(zip(edges, edges[1:]))]


def read(path, start, end, looks, cancel=None) -> tuple[Fraction, list[np.ndarray]]:
    """How many frames a second a video has, and each frame of a part of it in grey. `looks` are filters that make it small and the number
    of values that they leave."""
    info = probe(path, cancel=cancel)
    rate = busy_rate(path, info)
    args, clock = picture_input(path, start, info)
    timed = f"fps={rate}:start_time=0,trim=duration={end - start:.9f}"  # last, so a picture that stays is made small once
    if info["hdr"]:  # at the full size this takes longer than to decode 4K
        clock += f",scale=640:-2:flags=area{sdr(info['hdr'])}"
    with tempfile.TemporaryDirectory() as folder:
        r = capture([ffmpeg(), "-v", "error", "-nostdin", "-y", *args, "-filter_complex",
                     f"[0:v:0]{clock},format=gray,split={len(looks)}" + "".join(f"[a{k}]" for k in range(len(looks)))
                     + "".join(f";[a{k}]{filters},{timed}[b{k}]" for k, (filters, _) in enumerate(looks)),
                     *(part for k in range(len(looks)) for part in ("-map", f"[b{k}]", "-f", "rawvideo", f"{folder}/{k}"))], cancel=cancel)
        if r.returncode:
            raise RuntimeError(f"framx could not look for shots in {Path(path).name}: {r.stderr.decode(errors='replace')[-300:]}")
        return rate, [np.fromfile(f"{folder}/{k}", np.uint8).reshape(-1, n) for k, (_, n) in enumerate(looks)]


def starts(small, rate) -> tuple[list[int], set[int]]:
    """The first picture of every shot, and those that are in the middle of a fade or a dissolve. A black part between cuts is one too."""
    firsts, slow = [0, *_cuts(small, rate)], set()
    for k in (*_ends(small, rate, firsts), *_mixes(small, rate)):
        if all(abs(k - other) > .5 * rate for other in firsts):
            firsts.append(k)
            slow.add(k)
    return [k for k in sorted(firsts) if not k or len(small) - k >= .1 * rate], slow


def _unlike(some, others):
    """How little pictures, as rows of grey values, look like others: 0 for the same one, brighter or darker, and 1 for any other."""
    some, others = (rows - rows.mean(axis=1, keepdims=True) for rows in (some.astype(np.float32), others.astype(np.float32)))
    return 1 - _dot(some, others) / (np.sqrt(_dot(some, some) * _dot(others, others)) + 1e-3)


def _dot(some, others):
    return np.einsum("ij,ij->i", some, others)


def _cuts(small, rate) -> list[int]:
    """The first picture after each cut. At least three tenths of what is not black differ from the last one, and it is unlike that one.
    It also changes more than the pictures around it did or, in the dark, is far less like the last one than those are on the calmer
    side of the cut. A flash or a light keeps the likeness, a jolt moves less of the picture, and a fast move goes on. Where all else
    stands still, a cut can keep the likeness too, as from one card to the same one in another colour."""
    unlike, change, share = np.zeros((3, len(small)))
    for k in range(1, len(small), 4096):
        some = small[k-1:k+4096]
        moved, lit = np.abs(np.diff(some.astype(np.float32), axis=0)), np.maximum(some[1:], some[:-1]) > DARK
        change[k:k+4096] = moved.mean(axis=1) / 255
        share[k:k+4096] = ((moved > 8) & lit).sum(axis=1) / np.maximum(lit.sum(axis=1), 1)
        unlike[k:k+4096] = _unlike(some[1:], some[:-1])

    def beside(values):  # the most in the two pictures before and in the two after
        wide = np.pad(values, 2)
        return np.maximum(wide[:-4], wide[1:-3]), np.maximum(wide[3:-1], wide[4:])
    sudden, apart = change - np.maximum(*beside(change)), unlike - np.minimum(*beside(unlike))
    found = []
    for k in np.flatnonzero((share > .3) & ((unlike > .1) & ((sudden > .04) | (apart > .4) & (change > .02))
                                            | (sudden > .9 * change) & (change > .06))).tolist():
        if k - (found or [0])[-1] >= .13 * rate:
            found.append(k)
        elif found:  # a blended or doubled picture beside the cut
            found[-1] = max(found[-1], k, key=lambda j: change[j])
    return found


def _ends(small, rate, cuts) -> list[int]:
    """The first picture after each fade to a plain one, such as black, that another shot follows."""
    detail, found = np.concatenate([part.std(axis=1) for part in np.array_split(small, len(small) // 4096 + 1)]), []
    for a, b in np.flatnonzero(np.diff(np.r_[False, detail < 3, False].astype(int))).reshape(-1, 2).tolist():
        if 0 < a and b < len(small) and not any(a - 2 <= k <= b + 2 for k in cuts):
            before, after = (k + int(detail[k:k+round(rate)].argmax()) for k in (max(0, a - round(rate)), b))
            if min(detail[before], detail[after]) > 8 and _unlike(small[before][None], small[after][None])[0] > .3:
                found.append(b)
    return found


def _mixes(small, rate) -> list[int]:
    """The middle of each dissolve: a picture that two unlike ones, some time before and after it, mix to. A camera that moves makes
    no such picture, and a title that fades in leaves most of the picture as it was."""
    far, least = np.zeros(len(small)), 9 * small.shape[1]
    for half in (.25, .5, .8):  # s
        d = max(2, round(half * rate))
        for k in range(d, len(small) - d, 4096):
            some = small[k-d:k+d+4096].astype(np.float32)
            most = (np.abs(some[2*d:] - some[:-2*d]) > 8).mean(axis=1) > .45
            some -= some.mean(axis=1, keepdims=True)
            a, m, b = some[:-2*d], some[d:-d], some[2*d:]
            aa, bb, ab, am, bm, mm = _dot(a, a), _dot(b, b), _dot(a, b), _dot(a, m), _dot(b, m), _dot(m, m)
            p, q = (np.clip(side / (aa * bb - ab * ab + 1), 0, 1) for side in (am * bb - bm * ab, bm * aa - am * ab))
            rest, moved = m - p[:, None] * a - q[:, None] * b, np.minimum(aa - 2 * am, bb - 2 * bm) + mm
            apart = 1 - ab / (np.sqrt(aa * bb) + 1)
            alike = _dot(rest, rest) < np.minimum(.2, apart / 2) * moved
            mixed = most & (np.minimum(aa, bb) > least) & (moved > 4 * least) & (apart > .3) & alike & (np.minimum(p, q) > .25)
            far[k:k+len(p)] = np.maximum(far[k:k+len(p)], mixed * moved)
    found = []
    for k in np.argsort(-far)[:np.count_nonzero(far)].tolist():  # the middle is the furthest from both
        if all(abs(k - other) > rate for other in found):
            found.append(k)
    return found
