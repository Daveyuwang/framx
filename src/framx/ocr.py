"""The text in a video's pictures, read by Apple Vision: its lines, how long each stays up, and which of them are captions."""
import json
import os
import re
import tempfile
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from . import edit, recognition
from .captioning import caption_bottom
from .index import SAME
from .media import capture, check_cancel, compile_swift, ffmpeg, sampled_pictures

FPS = 10        # OCR samples per second
STATIC = 8.0    # longer than this on screen means an overlay, not a caption
READERS = 4     # processes reading pictures at once: Vision reads one at a time in each
BAND = 0.55     # OCR reads the picture from this share of its height down, unless a render drew captions higher
FILLER = {"uh", "um", "ah", "er", "mm", "hmm"}
OCR_LOOKALIKE = str.maketrans({"1": "i", "l": "i", "|": "i", "0": "o"})


OCR_LANGUAGES = {"zh": "zh-Hans", "yue": "zh-Hant", "ja": "ja-JP", "ko": "ko-KR", "fr": "fr-FR", "de": "de-DE",
                 "es": "es-ES", "it": "it-IT", "pt": "pt-BR", "ru": "ru-RU", "uk": "uk-UA", "th": "th-TH", "vi": "vi-VT"}


def tokens(text: str) -> list[str]:
    """Words to compare captions and speech by; each Chinese or Japanese character is one."""
    out = []
    for part in re.findall(f"[{edit.HAN}]|[^{edit.HAN}]+", text):
        out += [part] if re.match(f"[{edit.HAN}]", part) else latin_tokens(part)
    return out


LATIN_FOLD = {"ß": "ss", "œ": "oe", "æ": "ae", "ø": "o", "ł": "l", "ı": "i", "đ": "d", "ð": "d", "þ": "th"}


def latin_tokens(text: str) -> list[str]:
    norm = re.sub(r"['\u2019]", "", unicodedata.normalize("NFC", text)).lower()
    out = []
    non_latin = False
    for ch in norm:
        if ch.isascii():
            out.append(ch if ch.isalnum() else " ")
            non_latin = False
        elif ch.isalnum():
            if "LATIN" in unicodedata.name(ch, ""):
                folded = LATIN_FOLD.get(ch) or unicodedata.normalize("NFKD", ch).encode("ascii", "ignore").decode()
                out.append(folded if folded.isalnum() else ch)
                non_latin = False
            else:
                out.append(ch)
                non_latin = True
        elif unicodedata.category(ch) in ("Mn", "Mc"):
            if non_latin:
                out.append(ch)
        else:
            out.append(" ")
            non_latin = False
    raw = []
    for t in "".join(out).split():
        if raw and raw[-1].isascii() and t in ("re", "ll", "ve", "m", "d", "s", "t"):
            raw[-1] += t  # OCR read an apostrophe as a space: "you re"
        else:
            raw.append(t)
    return [us(x) for t in raw if t not in FILLER for x in SAME.get(t, t).split()]


DOUBLED = re.compile(r"^(cancel|travel|model|label|level|signal|fuel|dial|counsel|marvel|quarrel|total|equal|channel|"
                     r"tunnel|panel|jewel|shovel|unravel|rival|spiral|duel|refuel|initial|pedal)l(ed|ing|er|ers)$")


def us(t: str) -> str:  # used by tokens(), so captions and speech compare in one spelling
    """The American spelling of common British endings ("stigmatise", "colour", "centre", "cancelled")."""
    if m := DOUBLED.match(t):  # British doubles the l before an ending; "called" and "telling" are not in the list
        return m[1] + m[2]
    for a, b in (("isation", "ization"), ("ising", "izing"), ("ised", "ized"), ("ises", "izes"), ("ise", "ize"),
                 ("yse", "yze"), ("tre", "ter"), ("ogue", "og")):
        if t.endswith(a) and len(t) > len(a) + 2:
            return t[:-len(a)] + b
    return t[:-3] + "or" if t.endswith("our") and len(t) >= 6 else t


_HAN_DIGITS = str.maketrans("零〇一二两兩三四五六七八九", "0012223456789")


def _numeral(t: str) -> str:
    """Allow alternate readings of digits and ordinary counts while comparing a differing span."""
    digits = unicodedata.normalize("NFKC", t).translate(_HAN_DIGITS)
    if m := re.fullmatch(r"([1-9]?)十([1-9]?)", digits):
        return (m[1] or "1") + (m[2] or "0")
    return digits


def variant(cap: list[str], spoken: list[str]) -> bool:
    """A caption span that is not an error: spacing, spelling or OCR look-alikes, or words the alignment
    grouped with neighbours. A name given to index_video is not let through here: it is flagged like any
    word Whisper hears otherwise and settled by the second listen, so a wrong word given as a name still shows."""
    look = lambda ts: [t.translate(OCR_LOOKALIKE) for t in ts]
    a, b = "".join(cap), "".join(spoken)
    if a != b and _numeral(a).isdecimal() and _numeral(b).isdecimal():
        return _numeral(a) == _numeral(b)
    return a == b or a.translate(OCR_LOOKALIKE) == b.translate(OCR_LOOKALIKE) or set(look(cap)) <= set(look(spoken))


def ocr_tool(cancel=None) -> str:
    """The Apple Vision helper, compiled from ocr.swift on first use."""
    return compile_swift("ocr.swift", "ocr", "the caption check", cancel=cancel)


def line_band(rec: dict | None, start: float, end: float) -> list[float] | None:
    """Where a render drew a line of captions, as [top, bottom] shares of the frame's height. None when its record does not say."""
    if not (box := rec and rec.get("caption_box")):
        return None
    low = caption_bottom(rec.get("timeline") or {}, box[1], start, end)
    return [low - (box[1] - box[0]), low]


def caption_bands(rec: dict | None) -> list[list[float]]:
    """Every such place: the usual one, then those of lines that keep clear of text in the picture."""
    if not (box := rec and rec.get("caption_box")):
        return []
    return [box, *(line_band(rec, s, e) for s, e, low in (rec.get("timeline") or {}).get("caption_places") or [] if low)]


def band_top(rec: dict | None) -> float:
    """Where OCR starts reading, as a share of the frame's height from the top: BAND, or higher when the render's
    record says its captions reach above it (caption_box [top, bottom]), with a little room over them."""
    return max(0.0, min([BAND, *(top - 0.03 for top, _ in caption_bands(rec))]))


def ocr_lines(video: Path, lang: str = "en", top: float = BAND, cancel=None, *, start: float = 0.0,
              length: float | None = None, rate: float = FPS, readings=None, step: int = 1) -> list[list[dict]]:
    """Per frame of the picture from `top` (a share of its height) down, `rate` frames a second (of the `length`
    seconds from `start`, or all): [{text, conf, y, box}], with y measured up from the bottom of that part and box its
    [x, y, width, height] there. Read as the video's language, and English. With `step`, only every step-th frame is
    read, and the frames between two of those where the lines differ. The others show what the two around them do."""
    with tempfile.TemporaryDirectory() as tmp:
        args, sample = sampled_pictures(video, start, length, rate) if length else (["-i", str(video)], f"fps={rate}")
        r = capture(
            [ffmpeg(), "-v", "error", *args,
             "-vf", f"{sample},crop=iw:ih*{1 - top:.4f}:0:ih*{top:.4f}",  # full resolution: downscaling turns "I" into "U"
             "-compression_level", "1", f"{tmp}/f%05d.png"],
            cancel=cancel, text=True,
        )
        if r.returncode:
            detail = (r.stderr or r.stdout or "").strip()[-300:] or f"exit {r.returncode}"
            raise RuntimeError(f"ffmpeg could not extract frames for caption OCR: {detail}")
        paths = sorted(Path(tmp).glob("f*.png"))
        read = lambda at: dict(zip(at, recognize([paths[i] for i in at], lang, readings, cancel)))
        first = sorted({*range(0, len(paths), step), *range(len(paths))[-1:]})
        found = read(first)
        found |= read([i for a, b in zip(first, first[1:]) if _seen(found[a]).keys() != _seen(found[b]).keys()
                       for i in range(a + 1, b)])
        return [found[i] if i in found else found[i - i % step] for i in range(len(paths))]


def _seen(lines: list[dict]) -> dict:
    """The lines of a frame that read clearly, by their words."""
    return {" ".join(tokens(l["text"])): l for l in lines if l["conf"] >= 0.5 and tokens(l["text"])}


def languages(lang):
    return ",".join(dict.fromkeys([OCR_LANGUAGES.get(lang, "en-US"), "en-US"]))


def recognize(paths, lang, readings, cancel):
    """Read the ordered list of images, sharing identical recognition work."""
    langs, tool = languages(lang), ocr_tool(cancel)
    keys = list(recognition.image_keys(paths, tool, langs))
    check_cancel(cancel)
    # Even a static frame still participates at every timestamp in the event and timing checks.
    known, needed = {}, {}
    for key, path in zip(keys, paths):
        if key in known or key in needed:
            continue
        if readings is not None and (cached := readings.get(key)) is not None:
            known[key] = cached
        else:
            needed[key] = str(path)
    if needed:
        def share(items):
            r = capture([tool], input="\n".join(path for _, path in items), cancel=cancel, text=True,
                        env={**os.environ, "FRAMX_OCR_LANGUAGES": langs})
            if r.returncode:
                detail = (r.stderr or r.stdout or "").strip()[-300:] or f"exit {r.returncode}"
                raise RuntimeError(f"Apple Vision OCR helper failed (exit {r.returncode}): {detail}")
            lines = r.stdout.splitlines()
            if len(lines) != len(items):
                raise RuntimeError("Apple Vision did not return every sampled frame.")
            for (key, path), line in zip(items, lines):
                row = json.loads(line)
                if row["file"] != path or any("error" in word for word in row["lines"]):
                    raise RuntimeError(f"Apple Vision could not read {Path(path).name}.")
                known[key] = [{"text": l["text"], "conf": l.get("conf", 0), "y": l["box"][1], "box": l["box"]}
                              for l in row["lines"] if "text" in l]
        todo = list(needed.items())
        with ThreadPoolExecutor(READERS) as pool:
            list(pool.map(share, [todo[k::READERS] for k in range(min(READERS, len(todo)))]))
    if readings is not None:
        readings.current.update(known)
    return [known[k] for k in keys]


def stacked(a: list, b: list) -> bool:
    """Whether two OCR boxes (as ocr_lines gives them) read as lines of one caption: one above the other, less than
    nine tenths of the smaller line's height apart, and the narrower within the wider across. Other text that
    changes with a caption, such as a recorded talk's own caption a line's height above it, sits further away."""
    (ax, ay, aw, ah), (bx, by, bw, bh) = a, b
    return (max(ay, by) - min(ay + ah, by + bh) <= 0.9 * min(ah, bh)
            and min(ax + aw, bx + bw) - max(ax, bx) >= 0.8 * min(aw, bw))


def ocr_events(frames: list[list[dict]]) -> list[dict]:
    """Caption candidates: runs of the same OCR line, with the rows of a caption joined top to bottom, and where each
    line was read (boxes, as ocr_lines gives them, each line's median over every frame it was read in: the frame a
    line appears in can read it smaller). Lines that appear and leave together and are stacked are rows of one
    caption, and so are rows linked through another row, as the top and bottom rows of three are, in whatever order
    OCR reads them. Other text that changes with a caption stays apart. A caption keeps the times of its first row."""
    open_runs, runs = {}, []
    for i, lines in enumerate(frames + [[]]):
        t = i / FPS
        now = _seen(lines)
        for key in list(open_runs):
            if key not in now:
                runs.append({**open_runs.pop(key), "t1": round(t, 2)})
        for key, l in now.items():
            run = open_runs.setdefault(key, {"t0": round(t, 2), "text": l["text"], "key": key, "y": l["y"], "seen": []})
            run["seen"] += [l["box"]] if l.get("box") else []
    merged = []  # OCR flicker splits one line into runs a frame or two apart
    for e in sorted(runs, key=lambda e: e["t0"]):
        prev = next((m for m in reversed(merged[-4:]) if m["key"] == e["key"]), None)
        if prev and e["t0"] - prev["t1"] <= 0.25:
            prev["t1"] = e["t1"]
            prev["seen"] += e["seen"]
        else:
            merged.append(e)
    for e in merged:
        seen = e.pop("seen")
        e["box"] = [float(v) for v in np.median(seen, axis=0)] if seen else None
    rows = lambda a, b: (abs(a["t0"] - b["t0"]) <= 0.15 and abs(a["t1"] - b["t1"]) <= 0.15
                         and (not a["box"] or not b["box"] or stacked(a["box"], b["box"])))
    grouped = []  # each a caption's rows, in the order of their last row's start
    for e in merged:
        k = len(grouped)
        while k and grouped[k - 1][-1]["t0"] >= e["t0"] - 0.15:  # the groups a line starting now can join
            k -= 1
        linked = [g for g in grouped[k:] if any(rows(l, e) for l in g)]
        grouped[k:] = [g for g in grouped[k:] if all(g is not x for x in linked)] + [[l for g in linked for l in g] + [e]]
    events = []
    for g in grouped:
        first = min(g, key=lambda l: (l["t0"], l["t1"]))
        if 0.3 <= first["t1"] - first["t0"] <= STATIC:
            events.append({"t0": first["t0"], "t1": first["t1"], "text": " ".join(l["text"] for l in sorted(g, key=lambda l: -l["y"])),
                           "boxes": [l["box"] for l in g if l["box"]]})
    return sorted(events, key=lambda e: (e["t0"], e["t1"]))


def caption_boxes(events: list[dict], top: float) -> list[list[float]]:
    """Where each caption candidate's lines were read, as [left, top, right, bottom] shares of the whole frame, from
    OCR boxes in the part read from `top` down (origin at its bottom left)."""
    return [[x, top + (1 - top) * (1 - y - h), x + w, top + (1 - top) * (1 - y)] for e in events for x, y, w, h in e["boxes"]]


def follows(ev: dict, cap: list[str], shift: float, end: float, words: list[dict], events: list[dict]) -> bool:
    """Whether a line keeps pace with the speech as a caption does: at least half the words said while it is up (until
    `end`, shown `shift` seconds after its words) are on it, or on the line stacked with it, which OCR reads apart when
    one of them flickers, in runs of the same words. A label, a step title, a counter or an app's own text stays up
    while more is said than it shows, and a name tag stays up over several captions in turn: of those, only one up for
    most of its time counts."""
    said = Counter(t for w in words if ev["t0"] - shift <= (w["s"] + w["e"]) / 2 <= end - shift for t in tokens(w["w"]))
    stack = [(o, set(tokens(o["text"])), min(o["t1"], ev["t1"]) - max(o["t0"], ev["t0"])) for o in events
             if o is not ev and o["t0"] < ev["t1"] and o["t1"] > ev["t0"]
             and any(stacked(a, b) for a in ev.get("boxes") or [] for b in o.get("boxes") or [])]
    same = lambda a, b: 2 * len(a & b) >= min(len(a), len(b))  # runs of one row: OCR misreads a word or two
    one_row = all(same(a, b) for _, a, _ in stack for _, b, _ in stack)
    block = [o for o, ts, _ in stack
             if one_row or sum(up for _, us, up in stack if same(ts, us)) >= 0.8 * (ev["t1"] - ev["t0"])]
    shown = Counter(cap + [t for o in block for t in tokens(o["text"])])
    return 2 * sum((said & shown).values()) >= sum(said.values())
