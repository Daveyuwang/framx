"""Check the captions burned into a video against its own sound.

Apple Vision reads the lower part of the picture ten times a second (for a video framx rendered, from
just above the captions it drew), Whisper hears the words with their times, and ffmpeg finds the
visual cuts. Reported:
  wrong words  caption words that differ from the words spoken while the line is on screen
  carryover    a caption still on screen after a cut although all its words were spoken before it
  unread       a video framx captioned in which the check read none of its captions
An OCR line counts as a caption when it has at least two words, stays on screen 0.3 to 8 s, at least
half of its words are spoken around it, and it keeps pace with the speech: at least half of what is said
while it is up (up to a cut it is held past) is on it or on the line stacked with it, and shown by
captions. Other text on screen is ignored: a label, a step title, a name tag or an app's own text stays
up while more is said than it shows, a headline that echoes the narration is up while words no caption
shows are said, and text that changes with a caption is joined to it only when stacked with it. A
caption's words are not compared with words the caption before or after it shows, and a title that
repeats a caption's words is not compared with words the caption shows. Captions framx did not draw (the
agent's own, burned in with framx's captions off, or another tool's) are read and compared the same way.
With a cloud listener configured, every flagged line gets a second listen, and the three transcripts decide.
"""
import difflib
import json
import math
import os
import re
import shlex
import subprocess
import tempfile
import threading
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from functools import partial
from pathlib import Path

import cv2
import numpy as np

from . import checks, cloud, edit, hide, index, recognition, records, sequence, timeline
from .checks import finding
from .index import DECODE, FULL_WIDTH, PROMPTS, SAME, TIGHT
from .media import SR, added, capture, check_cancel, compile_swift, ffmpeg, filtered_size, held_frame, load_audio, probe, sampled_pictures, video_input
from .partial import leave_out
from .captioning import caption_bottom, caption_box, caption_look, spoken_cjk
from .render import crop_window, placed_region, record_path
from .spoken_words import played_through, silenced_words, speech_of
from .timeline import halves, keeps_audio_timing, split

FPS = 10        # OCR samples per second
WINDOW = 0.6    # seconds of slack around a caption when looking for its words
WIDE = 4.0      # how far a caption's words are looked for when they are not where it is shown
LATE = 0.6      # captions shown this far before or after their words, at the median, are out of time
STATIC = 8.0    # longer than this on screen means an overlay, not a caption
STEP = 3        # frames: ocr_events drops a line up for less than this, so reading every third frame first misses none
READERS = 4     # processes reading pictures at once: Vision reads one at a time in each
BAND = 0.55     # OCR reads the picture from this share of its height down, unless a render drew captions higher
READABLE = 0.5  # a caption framx drew for this long, with two words or more, is one the check should read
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
        read = lambda at: dict(zip(at, _recognize([paths[i] for i in at], lang, readings, cancel)))
        first = sorted({*range(0, len(paths), step), *range(len(paths))[-1:]})
        found = read(first)
        found |= read([i for a, b in zip(first, first[1:]) if _seen(found[a]).keys() != _seen(found[b]).keys()
                       for i in range(a + 1, b)])
        return [found[i] if i in found else found[i - i % step] for i in range(len(paths))]


def _seen(lines: list[dict]) -> dict:
    """The lines of a frame that read clearly, by their words."""
    return {" ".join(tokens(l["text"])): l for l in lines if l["conf"] >= 0.5 and tokens(l["text"])}


def _languages(lang):
    return ",".join(dict.fromkeys([OCR_LANGUAGES.get(lang, "en-US"), "en-US"]))


def _recognize(paths, lang, readings, cancel):
    """Read the ordered list of images, sharing identical recognition work."""
    langs, tool = _languages(lang), ocr_tool(cancel)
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


def asr_words(audio, report, lang: str = "en", cancel=None) -> list[dict]:
    import mlx_whisper
    with index.lock(index.asr_lock(), lambda: report(0.5, "waiting for another video's transcription"), cancel):
        model = index.asr_model(report)
        check_cancel(cancel)
        r = mlx_whisper.transcribe(audio, path_or_hf_repo=model, word_timestamps=True, language=lang,
                                   initial_prompt=PROMPTS.get(lang), **DECODE)
    fix = (lambda t: t.translate(FULL_WIDTH)) if lang in TIGHT else (lambda t: t)
    return [{"w": fix(w["word"].strip()), "s": w["start"], "e": w["end"], "p": w["probability"]}
            for seg in r["segments"] for w in seg.get("words", []) if w["word"].strip()]


def scene_cuts(video: Path, cancel=None) -> list[float]:
    r = capture([ffmpeg(), "-v", "error", "-i", str(video), "-vf", "select='gt(scene,0.3)',metadata=print:file=-",
                        "-an", "-f", "null", "-"], cancel=cancel, text=True)
    if r.returncode:
        detail = (r.stderr or r.stdout or "").strip()[-300:] or f"exit {r.returncode}"
        raise RuntimeError(f"ffmpeg scene cut check failed (exit {r.returncode}): {detail}")
    return [float(x) for x in re.findall(r"pts_time:([0-9.]+)", r.stdout)]


def find(events: list[dict], words: list[dict], cut_times: list[float], joins: list[float] | None = None) -> dict:
    """`joins` are the edit's own cuts, when framx rendered the video: a caption held through a pause may stay
    over a camera change inside one clip, but not past a join, where the picture moves to other speech.
    A line is a caption when at least half its words are spoken around it, or it shows them away from where they are
    spoken (which the timing measures), it keeps pace with the speech, and at least half of what is said while it is
    up is shown by captions: a caption shown LATE or more early or late is up while its neighbours' words are said, and
    a headline that echoes the narration is up while words no caption shows are said. A line held past a cut after all
    its words is judged up to the cut, and reported as held over. Its words are compared with the speech around it,
    but not with words the caption before or after it shows: what the line has in their place is other text read
    with it, such as a button OCR joined to the caption's line. Text up at the same time, such as the footage's own
    subtitles or a pop-up, excuses a word only when the line just repeats some of its words, as a title over the
    caption does, or at the line's start or end when it shows none of them, as a tooltip beside the caption does."""
    cuts = cut_times if joins is None else joins
    text_issues, carry, lines = [], [], []
    for ev in events:
        cap = tokens(ev["text"])
        if len(cap) < 2:
            continue
        lag, placed = offset(cap, ev, words)
        near = [k for k, w in enumerate(words) if w["e"] > ev["t0"] - WINDOW and w["s"] < ev["t1"] + WINDOW]
        spoken = [(k, n) for k in near for n, _ in enumerate(tokens(words[k]["w"]))]  # each token: its word, its place
        flat = [t for k in near for t in tokens(words[k]["w"])]
        sm = difflib.SequenceMatcher(None, cap, flat, autojunk=False)
        blocks = [b for b in sm.get_matching_blocks() if b.size]
        shown = {spoken[j] for b in blocks for j in range(b.b, b.b + b.size)}
        said_by = max((words[k]["e"] for k, _ in shown), default=None)
        held = [c for c in cuts if ev["t0"] < c - 0.05 and ev["t1"] - c >= 0.1 and said_by is not None and said_by < c]
        end = min(held, default=ev["t1"])
        # offset()'s lag can start from a common first word said earlier ("the"), and a short line with a wrong word has
        # none: where the line's start is found among the words around it gives another, and it is also judged as shown.
        here = ev["t0"] - words[spoken[blocks[0].b][0]]["s"] if blocks and blocks[0].a <= 1 else None
        shift = next((s for s in (lag, here, 0.0) if s is not None and follows(ev, cap, s, end, words, events)), None)
        if shift is not None and (2 * len(shown) >= len(cap) or lag is not None):  # otherwise: other text on screen
            lines.append({"ev": ev, "cap": cap, "lag": lag, "spoken": spoken, "flat": flat, "sm": sm, "shown": shown,
                          "found": shown | placed, "shift": shift, "end": end, "held": held})
    captioned = {t for x in lines for t in x["found"]}  # where the lines are shown, and at their lag

    def covered(x: dict) -> bool:
        s = x["shift"] if abs(x["shift"]) < LATE else 0.0  # further from its words, it is up while others' are said
        said = [(k, n) for k, w in enumerate(words) if x["ev"]["t0"] - s <= (w["s"] + w["e"]) / 2 <= x["end"] - s
                for n, _ in enumerate(tokens(w["w"]))]
        return 2 * sum(t in captioned for t in said) >= len(said)
    lines = [x for x in lines if covered(x)]
    for x in lines:
        ev, cap, spoken, flat = x["ev"], x["cap"], x["spoken"], x["flat"]
        if 2 * len(x["shown"]) < len(cap):
            continue  # a caption shown away from its words: counted in the timing, not compared here
        others = [o for o in lines if o is not x]
        apart = lambda o: o["ev"]["t0"] >= ev["t1"] - 0.1 or o["ev"]["t1"] <= ev["t0"] + 0.1  # the caption before or after
        within = {t for o in others if apart(o) or x["shown"] <= o["shown"] for t in o["shown"]}  # or one this repeats
        edge = within | {t for o in others if not o["shown"] & x["shown"] for t in o["shown"]}  # or one beside it
        for op, i1, i2, j1, j2 in x["sm"].get_opcodes():
            excused = edge if i1 == 0 or i2 == len(cap) else within
            if op == "replace" and not variant(cap[i1:i2], flat[j1:j2]) and not all(spoken[j] in excused
                                                                                     for j in range(j1, j2)):
                p = [round(words[k]["p"], 2) for k in sorted({spoken[j][0] for j in range(j1, j2)})]
                text_issues.append({**ev, "shown": " ".join(cap[i1:i2]), "said": " ".join(flat[j1:j2]), "p": p})
        carry += [{**ev, "cut": c, "overhang": round(ev["t1"] - c, 2)} for c in x["held"]]

    def caption_lag(x: dict) -> float:
        """A row OCR read apart from the rest of its caption is up while the rows above it are said: it is measured
        from when the first of the caption lines stacked with it appeared to the first word any of them shows."""
        with_x = [o for o in lines if o["lag"] is not None and o["ev"]["t0"] < x["ev"]["t1"] and o["ev"]["t1"] > x["ev"]["t0"]
                  and any(stacked(a, b) for a in x["ev"].get("boxes") or [] for b in o["ev"].get("boxes") or [])] or [x]
        return min(o["ev"]["t0"] for o in with_x) - min(o["ev"]["t0"] - o["lag"] for o in with_x)
    lags = [caption_lag(x) for x in lines if x["lag"] is not None]
    late = float(np.median(lags)) if len(lags) >= 2 else 0.0
    return {"captions": len(lines), "words": len(words), "cuts": cut_times, "text": text_issues, "carryover": carry,
            "lag": round(late, 2) if abs(late) >= LATE else None, "lags": len(lags)}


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


def offset(cap: list[str], ev: dict, words: list[dict]) -> tuple[float | None, set]:
    """How far a caption is shown after (positive) or before its words start, and the spoken tokens it shows (word
    index, place in the word): its tokens found in order among the words within WIDE seconds, most of them in one
    run; (None, empty) when they are not found there."""
    near = [k for k, w in enumerate(words) if w["e"] > ev["t0"] - WIDE and w["s"] < ev["t1"] + WIDE]
    spoken = [(k, n) for k in near for n, _ in enumerate(tokens(words[k]["w"]))]
    flat = [t for k in near for t in tokens(words[k]["w"])]
    blocks = [b for b in difflib.SequenceMatcher(None, cap, flat, autojunk=False).get_matching_blocks() if b.size]
    if not blocks or sum(b.size for b in blocks) < max(2, 0.6 * len(cap)):
        return None, set()
    if blocks[0].a > 1:
        return None, set()  # the start of the line is not among the words: no time to measure from
    return ev["t0"] - words[spoken[blocks[0].b][0]]["s"], {spoken[j] for b in blocks for j in range(b.b, b.b + b.size)}


def unread_fix(rec: dict, spans: list) -> str | None:
    """Where to change the unread captions the finding points at (the first span): in the agent's caption_file when
    one of its Caption lines is up then, otherwise with caption_style."""
    own = (rec.get("timeline") or {}).get("caption_file") or {}
    if spans and any(s < spans[0][1] and e > spans[0][0] for s, e, _ in own.get("captions") or []):
        return f"in {Path(own['path']).name}"
    return "with caption_style"


def unread(events: list[dict], cues: list, hidden: list | None = None) -> list:
    """The captions a render drew that the check should read (READABLE seconds or more, two words or more, not under
    a title card or other text the check leaves out, `hidden`) when there are three or more and OCR read none of
    them, else []. A caption is read when a line of two words or more, on screen with it, has at least half its
    words among the caption's."""
    readable = [(s, e, set(tokens(t))) for s, e, t in cues if e - s >= READABLE and len(tokens(t)) >= 2
                and not any(s < he + 0.1 and e > hs - 0.1 for hs, he in hidden or [])]
    lines = [(ev["t0"], ev["t1"], set(tokens(ev["text"]))) for ev in events]
    read = lambda s, e, drawn: any(t0 < e + WINDOW and t1 > s - WINDOW and len(got) >= 2 and 2 * len(got & drawn) >= len(got)
                                   for t0, t1, got in lines)
    if len(readable) < 3 or any(read(*c) for c in readable):
        return []
    return [[s, e] for s, e, _ in readable]


GLYPHS = str.maketrans({"1": "i", "l": "i", "|": "i", "!": "i", "u": "i", "0": "o"})  # in caption fonts


def one_edit(a: str, b: str) -> bool:
    """a and b differ by at most one inserted, deleted or changed character."""
    if abs(len(a) - len(b)) > 1:
        return False
    k = next((k for k, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return a[k + 1:] == b[k + 1:] or a[k + 1:] == b[k:] or a[k:] == b[k + 1:]


def misread(t: str, heard: list[list[str]]) -> bool:
    """Whether OCR could have made t from words that were heard (each list in `heard` is one listener's
    words in order): a lone glyph other than "a" or "i" (an "I" read as "U", "0" or "l"); the same word
    up to glyphs OCR confuses ("U'd" for "I'd", "l'm" for "I'm"); a stray i or l where an apostrophe
    was ("donit" for "don't"); or neighbouring words run together, with at most one glyph wrong
    ("Xin" for "X in", "Dright" for "I right"). A speech recognition error is another word altogether
    ("sabre" for "stable", "and tired" for "entire")."""
    c = lambda s: s.translate(GLYPHS).replace("rn", "m")
    words = {h for seq in heard for h in seq}
    singles = {c(h) for h in words}
    expanded = SAME.get(c(t), "").split()
    merged = {c("".join(seq[k:k + n])) for seq in heard for n in (2, 3, 4) for k in range(len(seq) - n + 1)}
    return ((len(t) == 1 and t.isascii() and t not in "ai" and ("i" in words or not t.isdigit())) or c(t) in singles
            or any(c(t[:k] + t[k + 1:]) in singles for k, ch in enumerate(t) if ch in "il1|")
            or bool(expanded) and all(x in words for x in expanded)
            or any(one_edit(c(t), m) for m in merged))


def verdict(issue: dict, heard: str, drawn: set[str] | None, names: set[str] = frozenset()) -> str:
    """Two of three: a flag means Whisper disagrees with the caption. If the second listen hears the
    caption's words, the caption is fine; if neither listener heard them, the caption is wrong, unless
    OCR misread it. For a video framx rendered, `drawn` holds the words actually drawn at that time.
    A name (a capitalized word, or one of `names`) that the second listen heard as something close is reported
    apart; one it heard as something else is wrong like any other word.
    One small word heard as another ("are" as "of", "this" as "it") is reported apart: speech models often
    mishear unstressed small words, and both listeners heard "the bottom of the arts" for TED's "the
    bottom are the arts". On a set of test reels this set apart 3 of 43 flags, all small-word swaps."""
    got = tokens(heard)
    near = lambda t, n=0.8: any(difflib.SequenceMatcher(None, t, h).ratio() >= n for h in got) if len(t) >= 4 else False
    missing = [t for t in tokens(issue["shown"]) if t not in got and not near(t)]  # "lanching" heard is "launching" shown
    if not missing:
        return "caption ok"
    if not got:
        return "unclear"
    capital = {t for k, w in enumerate(issue["text"].split()) if k and w[:1].isupper() for t in tokens(w)}
    pairs = {"".join(got[k:k + n]) for n in (1, 2) for k in range(len(got) - n + 1)}
    if all(t in capital or t in names for t in missing) and difflib.get_close_matches("".join(missing), pairs, 1, 0.75):
        return "name"  # a name neither model knows, heard as something close ("Timor" for "Tim Urban")
    is_misread = (lambda t: t not in drawn) if drawn is not None else (lambda t: misread(t, [got, tokens(issue["said"])]))
    if all(is_misread(t) for t in missing):
        return "ocr misread"
    small = lambda ts: bool(ts) and all(t in edit.STOP for t in ts)
    return "small words" if small(missing) and small(tokens(issue["said"])) else "caption wrong"


LOCALES = {"en": "en-US", "zh": "zh-CN", "yue": "yue-CN", "ja": "ja-JP", "ko": "ko-KR", "fr": "fr-FR", "de": "de-DE",
           "es": "es-ES", "it": "it-IT", "pt": "pt-BR"}


def listen_tool(cancel=None) -> str:
    """The helper that listens with Apple's own speech model, compiled from listen.swift on first use."""
    return compile_swift("listen.swift", "listen", "the second listen", flags=("-parse-as-library",), cancel=cancel)


def apple_unavailable(lang: str, version: str) -> str | None:
    """Why Apple's speech model cannot give a second listen on a Mac running macOS `version`, before trying it."""
    major = version.split(".")[0]
    if major.isdigit() and int(major) < 26:
        return f"Apple's speech model needs macOS 26, and this Mac runs macOS {version}"
    if lang not in LOCALES:
        return f"Apple's speech model is not used for this language ({lang})"
    return None


def apple_listen(audio: np.ndarray, spans: list[tuple[float, float]], lang: str, cancel=None) -> list[str]:
    """What Apple's speech model, on this Mac, hears in each span of the audio: a second opinion from another
    model family, for the captions Whisper's two transcriptions disagree on. Raises RuntimeError saying why
    when this Mac cannot listen: macOS before 26, the language's model not installed, or the helper failing."""
    import platform
    import wave
    if not spans:
        return []
    if why := apple_unavailable(lang, platform.mac_ver()[0]):
        raise RuntimeError(why)
    with tempfile.TemporaryDirectory() as tmp:
        paths = []
        for k, (a, b) in enumerate(spans):
            check_cancel(cancel)
            clip = audio[int(a * SR):int(b * SR)]
            path = f"{tmp}/{k}.wav"
            with wave.open(path, "wb") as w:
                w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR)
                w.writeframes((np.clip(clip, -1, 1) * 32767).astype(np.int16).tobytes())
            paths.append(path)
        try:
            r = capture([listen_tool(cancel), LOCALES[lang], *paths], cancel=cancel, text=True, timeout=300)
        except subprocess.TimeoutExpired:
            raise RuntimeError("Apple's speech model took more than 5 minutes") from None
        except (OSError, RuntimeError) as e:
            raise RuntimeError(f"the helper for Apple's speech model could not run: {str(e)[:200]}") from None
        if r.returncode == 3:
            raise RuntimeError(f"Apple's speech model for {LOCALES[lang]} is not installed on this Mac")
        if r.returncode:
            raise RuntimeError(f"Apple's speech model failed: {r.stderr.strip()[-200:]}")
        try:
            heard = {x["file"]: " ".join(w[0] for w in x.get("words", []))
                     for line in r.stdout.splitlines() if line.strip()
                     for x in (json.loads(line),)}
        except (ValueError, KeyError, TypeError):
            raise RuntimeError("could not read what Apple's speech model heard") from None
    return [heard.get(p, "") for p in paths]


def _load_record(path: Path, version: int) -> dict | None:
    if not path.exists():
        return None
    try:
        rec = json.loads(path.read_text())
        return rec if isinstance(rec, dict) and rec.get("mtime") == version else None
    except (OSError, ValueError, TypeError):
        return None


def _speech_joins(rec: dict | None, visual_joins: list[float]) -> list[float] | None:
    """Cut times where speech changes, for carryover checks. Timelines without J/L cuts or pinned voice tracks
    keep the render's visual joins; split edits move the cut to the sound edge, and visual cuts strictly inside
    a continuous speech span (such as a pinned voice continuation or split-ended reframed run) are dropped."""
    if not rec:
        return None
    n = rec.get("timeline")
    if not n:
        return visual_joins
    video = n.get("video") or []
    has_splits = any(c.get("j_cut") or c.get("l_cut") for c in video)
    has_pinned_voice = any(a.get("anchor") and not a.get("lost") and a.get("role") == "voice"
                           for a in n.get("audio") or [])
    if not (has_splits or has_pinned_voice):
        return visual_joins
    fps = float(timeline.rate(n))
    spans = timeline.times(n)
    through = timeline.seamless(n)
    cuts = []
    for k in range(1, len(video)):
        if k in through:
            continue
        prev, c = video[k - 1], video[k]
        s = spans[k][0]
        if prev.get("l_cut"):
            cuts.append(round(s + prev["l_cut"], 2))
        elif c.get("j_cut"):
            cuts.append(round(s - c["j_cut"], 2))
        else:
            tr = c["transition"]["frames"] / fps / 2 if c.get("transition") else 0.0
            cuts.append(round(s + tr, 2))
    speech_spans = [(at, at + (b - a) / sp) for _, _, _, a, b, at, sp in played_through(speech_of(n), n)]
    cuts = [t for t in cuts if not any(a + 0.05 < t < b - 0.05 for a, b in speech_spans)]
    return sorted(set(cuts))


def _no_dialogue(rec):
    """Trust only a matching, native timeline with all source audio off and music explicitly labelled."""
    if not rec or rec.get("outside") or rec.get("cues"):
        return False
    tl = rec.get("timeline") or {}
    original = rec.get("request") or {}
    if (not tl.get("video") or tl.get("captions") is not False or tl.get("caption_file")
            or tl.get("subtitles") or original.get("captions") is not False):
        return False
    if any(c.get("kind") == "clip" and not c.get("mute") for c in tl["video"]):
        return False
    if any(o.get("mute") is False for o in tl.get("overlays", [])):
        return False
    audio, tracks = original.get("audio") or [], tl.get("audio") or []
    return (len(audio) == len(tracks) and
            all(isinstance(a, dict) and a.get("role") == "music" for a in [*audio, *tracks]))


def _spoken_source(rec):
    """A muted opening shot cannot establish the language of the voice-over."""
    n = rec.get("timeline") or {}
    if not n.get("video"):
        return rec.get("source")
    sources = {c.get("source") for c in n["video"] if c.get("kind") == "clip" and not c.get("mute")}
    sources.update(a.get("source") for a in n.get("audio") or [] if a.get("role") == "voice" and not a.get("lost"))
    sources.update(o.get("path") for o in n.get("overlays") or [] if o.get("mute") is False)
    return next(iter(sources)) if len(sources) == 1 else None


def run(video, source=None, use_cloud=None, report=lambda frac, msg: None, cancel=None) -> dict:
    v = Path(video).expanduser().resolve()
    if not v.is_file():
        raise FileNotFoundError(f"{video}: no such file")
    rec = _load_record(record_path(v), v.stat().st_mtime_ns)
    no_dialogue = not source and _no_dialogue(rec)
    idx = edit.Index(source) if source else None
    if rec and not idx and not no_dialogue and (spoken := _spoken_source(rec)):
        try:
            idx = edit.Index(spoken)
        except (FileNotFoundError, LookupError, OSError):
            pass  # the source moved or changed since: check without its transcript
    source = idx and idx.source
    cfg = cloud.config() if use_cloud is not False else None
    if use_cloud and cfg is None:
        raise ValueError("a second listen needs FRAMX_CLOUD_BASE_URL, FRAMX_CLOUD_API_KEY and FRAMX_CLOUD_MODEL")
    transcribe = not no_dialogue and probe(v, cancel=cancel)["audio"]
    audio = load_audio(v, cancel) if transcribe else np.zeros(0, dtype=np.float32)
    if no_dialogue:
        lang = "en"
    elif idx and idx.meta.get("speech", True):
        lang = idx.meta.get("language", "en")
    else:  # An index of pictures alone carries a placeholder language. Listen to the finished sound.
        report(0.0, "telling the language")
        if len(audio) >= SR:
            with index.lock(index.asr_lock(), lambda: report(0.0, "waiting for another video's transcription"), cancel):
                lang = index.detect_language(audio, report)
        else:
            lang = "en"
    report(0.05, "reading the captions")
    top = band_top(rec)
    timeline_record = (rec or {}).get("timeline") or {}
    supplied = (rec or {}).get("written") or timeline_record.get("subtitles") or []
    spoken_lines = (rec or {}).get("cues") or (timeline_record.get("caption_file") or {}).get("captions")
    written = subtitle_language(supplied) if supplied else lang
    readings = recognition.Readings(v, rec) if rec and rec.get("timeline") and not rec.get("outside") else None
    # A Chinese-first recognizer can miss English speech captions beside a translation.
    # Keep speech independent and read the authored text in its own script.
    reading = written if lang == "en" and not spoken_lines else lang
    pops = (rec or {}).get("word_events") if not (rec or {}).get("outside") else None
    def read_picture():
        step = 1 if pops else STEP  # a single word can come and go within a step
        frames = ocr_lines(v, reading, top, cancel, readings=readings, step=step)
        written_frames = frames
        if supplied and written != reading and (spoken_lines or written != "en"):
            written_frames = ocr_lines(v, written, top, cancel, readings=readings, step=step)
        if supplied and step > 1 and subtitle_readings(written_frames, supplied, top, rec)["unread"]:
            written_frames = ocr_lines(v, written, top, cancel, readings=readings)  # one clear reading of a line is enough
        coverage = subtitle_readings(frames, pops, top, rec) if pops else None
        return ocr_events(without_text_on_screen(frames, rec)), written_frames, coverage

    words = []
    if len(audio):
        key = recognition.speech_key(audio, lang) if readings else None
        if key and (saved := readings.get(key)) is not None:
            words = saved
            events, written_frames, coverage = read_picture()
        else:
            # Vision runs in a separate process. Keep MLX on this thread and
            # wait for both before saving anything into the recognition cache.
            with ThreadPoolExecutor(max_workers=1) as pool:
                picture = pool.submit(read_picture)
                report(0.5, "reading captions and transcribing the sound")
                words = asr_words(audio, report, lang, cancel)
                events, written_frames, coverage = picture.result()
            if key:
                readings.current[key] = words
    else:
        events, written_frames, coverage = read_picture()
    if readings:
        readings.save()
        words = sorted([*words, *silenced_words(timeline_record)], key=lambda w: w["s"])  # shown, and silent on purpose
    report(0.85, "finding cuts")
    joins = [round(t, 2) for t in rec.get("joins") or []] if rec else []
    seen = [c for c in scene_cuts(v, cancel) if all(abs(c - j) > 0.05 for j in joins)]  # a join is seen a frame early or late
    cut_times = sorted({round(c, 2) for c in seen} | set(joins))
    # Names given to index_video that look like names (CamelCase, or not a dictionary word): a misheard word is
    # nearly always a real word, and passing it as a name must not make it one.
    from .index import dictionary, name_targets
    names = set(name_targets(idx.meta["names"], dictionary())) if idx else set()
    r = find(events, words, cut_times, _speech_joins(rec, joins))
    if coverage:
        # Single words often disappear between OCR samples. Look for each one
        # in its own window, independently of the sustained-phrase detector.
        r["word_pop"] = coverage
        if timing := written_timing(pops, words):
            coverage["script_timing"] = timing
            if not coverage["unread"]:
                r.update(captions=timing["count"], lags=timing["count"],
                         lag=timing["median"] if abs(timing["median"]) >= LATE else None)
    guarded = not coverage and rec and rec.get("caption_box") and not r["captions"] and ocr_reads(rec["cues"], lang)
    r.update(band=top, unread=unread(events, rec["cues"], hidden_spans(rec)) if guarded else [],
             subtitles=bool(supplied), supplied=subtitle_readings(written_frames, supplied, top, rec),
             caption_boxes=caption_boxes(events, top))
    if supplied and timeline.by_word(timeline_record) and timeline_record["caption_style"]["preset"] == "word-pop":
        r["supplied"]["unit"] = "words, shown one at a time,"
    # Written cues are removed before looking for other text in the picture.
    # Attribute lag to the author's track only when every cue is visible and
    # its unmodified script matches the whole independent transcript.
    if (supplied and not spoken_lines and not rec.get("outside")
            and not r["supplied"]["unread"] and (timing := written_timing(supplied, words))):
        r["written_timing"] = timing
        if r["lag"] is not None:
            r["other_text_lag"] = r["lag"]
        r.update(captions=timing["count"], lags=timing["count"],
                 lag=timing["median"] if abs(timing["median"]) >= LATE else None)
    r["fix_in"] = unread_fix(rec, r["unread"]) if r["unread"] else None
    # The lines framx's record says it drew. Without them, each flag is judged as in a file framx did not render. In a
    # file changed outside framx since (adopted), a line is taken as one framx drew when half its words or more are
    # among them: the change may have drawn lines of its own, such as a translation.
    cues = rec.get("cues") if rec else None
    outside = bool(rec and rec.get("outside"))
    own = ((rec or {}).get("timeline") or {}).get("caption_file") or {}
    sent = 0.0
    for n, x in enumerate(r["text"]):
        check_cancel(cancel)
        x["verdict"] = "not checked"
        on = lambda lines: [text for s, e, text in lines if s < x["t1"] + 0.1 and e > x["t0"] - 0.1]
        drawn = {t for text in on(cues) for t in tokens(text)} if cues else None  # the words drawn while the line was up
        read = set(tokens(x["text"]))
        if drawn is not None and outside and 2 * len(read & drawn) < len(read):
            drawn = None
        mine = {t for text in on(own.get("captions") or []) for t in tokens(text)}
        if mine and 2 * len(read & mine) >= len(read):  # read from a line of the agent's file, not framx's next to it
            x["where"] = f"in {Path(own['path']).name}"
        elif drawn is None:
            x["where"] = "in your own captions" if rec and not rec.get("cues") else \
                "where it was drawn (with fix_words, if framx drew it)"
        if drawn is not None and not any(t in drawn for t in tokens(x["shown"])):
            x["verdict"] = "ocr misread"
        elif not cfg:
            x["drawn"] = drawn  # settled below, by Apple's model on this Mac, in one call for every flag
        elif cfg:
            report(0.9 + 0.1 * n / len(r["text"]), "second listen")
            check_cancel(cancel)
            t0, t1 = max(0.0, x["t0"] - 1.0), x["t1"] + 1.0  # a second either side: clip edges lose words
            try:
                x["heard"] = cloud.listen(cfg, audio[int(t0 * SR):int(t1 * SR)], lang=lang)
                x["verdict"] = verdict(x, x["heard"], drawn, names)
                sent += t1 - t0
            except cloud.CloudError as e:
                x["error"] = str(e)
    local = [x for x in r["text"] if x["verdict"] == "not checked" and "drawn" in x]
    unheard = None
    if local:
        report(0.95, "second listen on this Mac")
        spans = [(max(0.0, x["t0"] - 1.0), x["t1"] + 1.0) for x in local]  # a second either side: clip edges lose words
        try:
            for x, h in zip(local, apple_listen(audio, spans, lang, cancel)):
                x["heard"], x["verdict"], x["by"] = h, verdict(x, h, x["drawn"], names), "apple"
        except RuntimeError as e:
            unheard = str(e)
    for x in r["text"]:
        x.pop("drawn", None)
    r.update(video=str(v), source=source, cloud_seconds=round(sent, 1), unheard=unheard,
             clipped=[], lang=lang, no_dialogue=no_dialogue)
    return r


CLIPPED = 20    # stretches of three or more samples at full scale: more than this and the sound is distorted
DEAD = 2.0      # seconds of digital silence inside a video that make dead air
DROP = 30       # dB the sound falls within 10 ms where a cut stops it; sound fades slower on its own
FADED = 12      # dB below the loudest 5 ms of the half second before: a cut there stops a fading tail or a pause
RISEN = 6       # dB above the quietest 10 ms just before: a sound (a word, a breath) starts before the cut
SILENT = -90    # dB: below the least step of 16-bit sound, digital silence, as at a join


def envelope(x: np.ndarray) -> np.ndarray:
    """The level of decoded sound (as sound.decode gives it) every 5 ms, in dB over all its channels."""
    from . import sound
    hop = int(0.005 * sound.RATE)
    n = len(x) // hop
    return 20 * np.log10(np.sqrt((x[:n * hop].reshape(n, hop, x.shape[1]) ** 2).mean(axis=(1, 2))) + 1e-9)


def stop_shape(env, k: int) -> tuple[float, float, float]:
    """(fall, rise, quiet) where the sound stops at 5 ms frame k: its last 20 ms (past the few ms of fade a renderer
    puts at a join) below the loudest 5 ms of the half second before, and above the quietest 10 ms of the
    185 ms before those 20 ms, whose level is `quiet`."""
    tail = float(env[max(0, k - 4):k].max())
    power = 10 ** (env[max(0, k - 41):max(0, k - 4)] / 10)
    quiet = float(10 * np.log10((power[1:] + power[:-1]).min() / 2 + 1e-18)) if len(power) > 1 else tail
    return float(env[max(0, k - 100):k].max()) - tail, tail - quiet, quiet


def stops(env: np.ndarray) -> list[tuple[float, float, float, float]]:
    """Where the sound in an envelope (as `envelope` gives it) stops abruptly: it falls DROP dB within 10 ms from within
    12 dB of the voice's median level, more than 0.1 s from either end. Each stop with stop_shape's measures, as
    (time, fall, rise, quiet). Falls that start 10 ms or less apart are one stop; any later stop is judged on its own,
    however soon it follows one that passed."""
    voiced = env[env > -45]
    level = float(np.median(voiced)) if len(voiced) else -60.0
    n = len(env)
    drops = [k for k in range(2, n - 2) if env[k - 1] > level - 12 and env[k + 1] < env[k - 1] - DROP
             and 0.1 < k * 0.005 < n * 0.005 - 0.1]
    return [(k * 0.005, *stop_shape(env, k)) for i, k in enumerate(drops) if not i or k - drops[i - 1] > 2]


def sound_problems(video: Path, rec: dict | None, cancel=None) -> list[dict]:
    """What the sound itself shows is broken: distortion from clipping, dead air nobody asked for, and, for a
    file framx did not render (whose cuts it cannot see), sound that a cut stops while it is still loud."""
    from . import sound
    if not probe(video, cancel=cancel)["audio"]:
        return []
    x = sound.decode(str(video), cancel=cancel)
    if not len(x):
        return []
    full = np.abs(x).max(axis=1) >= 0.98
    out = []
    three = full[2:] & full[1:-1] & full[:-2]  # three samples in a row at full scale
    runs = int(np.sum(three & ~np.r_[False, three[:-1]]))
    if runs > CLIPPED:
        out.append(finding("Audio is distorted",
                           f"the sound is clipped: {runs} stretches hit full scale, which is heard as distortion; render it again "
                           "with the level framx sets, or turn it down before mixing", float(np.argmax(three)) / sound.RATE,
                           kind="clipped_sound"))
    env = envelope(x)
    quiet, start, dur = env < -55, None, len(env) * 0.005
    meant = timeline.silenced(rec["timeline"]) if rec and rec.get("timeline") else []
    for i, q in enumerate([*quiet, False]):
        if q and start is None:
            start = i
        elif not q and start is not None:
            a, b = start * 0.005, i * 0.005
            if b - a - sum(max(0, min(b, y) - max(a, x)) for x, y in meant) >= DEAD and a > 0.3 and b < dur - 0.3:
                out.append(finding(f"{b - a:.1f} seconds of silence",
                                   f"dead air: the sound is silent for {b - a:.1f} s at {a:.1f}-{b:.1f} s inside the video; cut "
                                   "the gap out, or put sound under it", a, b, kind="dead_air"))
            start = None
    if not rec:
        # Without the record the cuts are unknown: find where the sound stops abruptly, and judge each stop by the
        # sound just before it. A stop on a tail that has faded, with nothing starting again, is a cut in a pause.
        # The measures are rounded away from the level that passes, so a message never gives one that passes.
        loud = []
        for t, fall, rise, low in stops(env):
            if rise > RISEN:
                after = "after digital silence" if low < SILENT else f"{math.ceil(rise)} dB above a quieter moment"
                loud.append((t, f"{after} in the 0.2 s before: a cut there clips a sound that has just started, such as "
                             f"a word or a breath; end the cut in that {'silence' if low < SILENT else 'quieter moment'}"))
            elif fall < FADED:
                loud.append((t, f"{math.floor(fall)} dB below its peak in the half second before: a cut there clips "
                             "a word or a sound before it fades; move it into a pause"))
        for t, why in loud[:6]:
            out.append(finding("Sound cut off while loud", f"the sound stops abruptly at {t:.2f} s while it is "
                               f"still loud, {why}", t, kind="clipped_word", loud=True))
    return out


def _track_beats(a: dict, m: dict) -> list[float]:
    """Beat timestamps of a music track in output time, tiled when the track loops."""
    cycle = (m["duration"] - a["in"]) / a["speed"]
    if not a.get("loop") or cycle <= 0:
        beats = [a["start"] + (b - a["in"]) / a["speed"] for b in m["beats"]]
        return [b for b in beats if a["start"] <= b <= a["end"]]
    out, offset = [], 0.0
    src_beats = [b for b in m["beats"] if b >= a["in"]]
    while src_beats and a["start"] + offset <= a["end"]:
        for b in src_beats:
            t = a["start"] + offset + (b - a["in"]) / a["speed"]
            if a["start"] <= t <= a["end"]:
                out.append(t)
        offset += cycle
    return out


def sound_report(video, rec: dict | None, cancel=None) -> list[str]:
    """What the sound of a rendered video measures: loudness, peaks, silent stretches, and how its cuts sit on
    the beats of its music."""
    from . import sound
    if not probe(video, cancel=cancel)["audio"]:
        return ["sound: the video has no sound"]
    x = sound.decode(video, cancel=cancel)
    if not len(x):
        return ["sound: the video has no sound"]
    loud, peak = sound.measure(x, cancel=cancel)
    if loud is None:
        return ["sound: silent throughout"]
    lines = [f"sound: {loud:.1f} LUFS, peak {peak:.1f} dBFS" + (" (peaks this high can distort on phones)" if peak > -0.5 else "")
             + ("; platforms play back near -14 LUFS, so this will sound quiet" if loud < -20 else "")]
    hop = sound.RATE // 10
    n_hops = len(x) // hop
    env = 20 * np.log10(np.sqrt((x[:n_hops * hop].reshape(n_hops, hop, x.shape[1]) ** 2).mean(axis=(1, 2))) + 1e-9)
    quiet, gaps, start = env < -55, [], None
    for i, q in enumerate([*quiet, False]):
        if q and start is None:
            start = i
        elif not q and start is not None:
            if i - start >= 10:
                gaps.append(f"{start / 10:.1f}-{i / 10:.1f}")
            start = None
    if gaps:
        lines.append("silent for a second or more at " + ", ".join(gaps[:8]) + " s")
    n = rec and rec.get("timeline")
    per = {}
    for a in (n["audio"] if n else []):
        if a["role"] != "music" or not rec.get("joins") or not keeps_audio_timing(a.get("filters")):
            continue
        try:
            m = sound.music(a["source"], cancel=cancel)
        except (OSError, RuntimeError, ValueError):
            continue
        beats = _track_beats(a, m)
        if len(beats) < 4:
            continue
        frame = 1 / float(Fraction(n["fps"]))
        off = [(j, j - min(beats, key=lambda b: abs(b - j))) for j in rec["joins"] if a["start"] <= j <= a["end"]]
        if off:
            per.setdefault(Path(a["source"]).name, []).extend((j, d, abs(d) <= frame + 1e-3) for j, d in off)
    for name, off in per.items():
        on = [j for j, d, ok in off if ok]
        lines.append(f"{len(on)} of {len(off)} cuts land on a beat of {name} (within one frame)"
                     + ("; off the beat: " + ", ".join(f"{j:.2f} s by {d:+.2f} s" for j, d, ok in off if not ok)[:400]
                        if len(on) < len(off) else "")
                     + ("; cuts in speech follow the pauses, so this matters only where a cut should follow the music"
                        if rec.get("cues") and len(on) < len(off) else ""))
    return lines


def ocr_reads(cues: list, lang: str) -> bool:
    """Whether OCR can read captions in this language: one Apple Vision is asked for, or Latin letters."""
    letters = [c for _, _, t in cues for c in t if c.isalpha()]
    latin = sum("LATIN" in unicodedata.name(c, "") for c in letters)
    return lang in OCR_LANGUAGES or (bool(letters) and latin >= 0.9 * len(letters))


def subtitle_language(lines):
    """Apple Vision also reads English when the written lines use an East Asian script."""
    text = "".join(t for _, _, t in lines)
    if re.search(r"[ぁ-ヿ]", text):
        return "ja"
    if edit.HANGUL.search(text):
        return "ko"
    return "zh" if re.search(f"[{edit.HAN}]", text) else "en"


def _letters(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def _written_rows(frame, target, top=0., box=None):
    """Match consecutive whole rows, top to bottom. A button saying “Start” does not verify “art”."""
    if not target:
        return set()
    rows = []
    for i, line in sorted(enumerate(frame), key=lambda x: -x[1]["y"]):
        middle = 1 - (1 - top) * (line["y"] + (line["box"][3] / 2 if line.get("box") else 0))
        if line["conf"] >= .5 and (not box or box[0] - .03 <= middle <= box[1] + .03):
            if text := _letters(line["text"]):
                rows.append((i, text))
    for start in range(len(rows)):
        value = ""
        matched = set()
        previous, skipped = None, False
        for i, text in rows[start:]:
            current = frame[i].get("box")
            # A corner logo can sort between the two rows. Pass it over only
            # when it lies wholly outside their column and both rows stack.
            if previous and current and not target.startswith(value + text):
                x, _, w, _ = previous
                if current[0] + current[2] < x or current[0] > x + w:
                    skipped = True
                    continue
            if skipped and not (current and stacked(previous, current)):
                break
            previous, skipped = current, False
            value += text
            matched.add(i)
            if value == target:
                return matched
            if not target.startswith(value):
                break
    return set()


def subtitle_readings(frames, lines, top, rec):
    """Look for each supplied line on at least one sampled frame, including wrapped rows."""
    if not lines:
        return None
    missing = []
    for start, end, text in lines:
        target = _letters(text)
        window = frames[math.ceil(round(start * 100) * FPS / 100):math.ceil(round(end * 100) * FPS / 100)]
        if not any(_written_rows(frame, target, top, line_band(rec, start, end)) for frame in window):
            missing.append(start)
    return {"total": len(lines), "unread": missing}


def written_timing(lines, words):
    """Use cue starts only when the entire written track matches what was heard, in order.

    A credit in the footage may repeat a spoken phrase for several seconds.
    It cannot establish the timing of the caption track above it.
    """
    if len(lines) < 2:
        return None
    heard = [(t, w["s"]) for w in words for t in tokens(w["w"])]
    cursor = 0
    offsets = []
    for start, _, text in lines:
        row = tokens(text)
        if not row or row != [t for t, _ in heard[cursor:cursor+len(row)]]:
            return None
        offsets.append(start - heard[cursor][1])
        cursor += len(row)
    if cursor == len(heard):
        worst = max(range(len(offsets)), key=lambda i: abs(offsets[i]))
        return {"count": len(lines), "median": round(float(np.median(offsets)), 3),
                "worst": round(abs(offsets[worst]), 3), "at": lines[worst][0], "offset": round(offsets[worst], 3)}


def _direct_track(n):
    """One audible cut under a muted insert, or a continuous independent soundtrack."""
    if (not .5 <= n["duration"] <= 90
            or any(n.get(k) for k in ("captions", "caption_file", "subtitles", "filters", "fade_in", "fade_out", "voice_clean"))):
        return None
    if len(n["video"]) <= 16 and all(c["kind"] in ("clip", "color") or c.get("motion") for c in n["video"]):
        if track := timeline.continuous_track(n, allow_fades=True):
            return track
    if len(n["video"]) != 1:
        return None
    clip = n["video"][0]
    if any(clip.get(k) for k in ("transition", "camera", "look", "filters", "reverse", "j_cut", "l_cut")):
        return None
    inserts = [o for o in n["overlays"] if o["kind"] != "text"]
    if (inserts and not n["audio"] and clip["kind"] == "clip" and not clip["mute"] and clip["speed"] == 1
            and all(o["kind"] == "media" and o["mute"] and not o["still"] and not o.get("filters")
                    and not o.get("loop") and not o.get("sequence") for o in inserts)):
        return clip
    return None


def _window_match(reference, movie, edges, cancel):
    """Test both channels at the supplied clock. A silent or uncertain match proves nothing."""
    scores, gains = [], []
    for a, b in zip(edges, edges[1:]):
        check_cancel(cancel)
        x, y = reference[a:b].astype(float), movie[a:b].astype(float)
        p, q = np.sum(x*x, axis=0), np.sum(y*y, axis=0)
        active = np.maximum(p, q) > (b-a)*1e-7
        if np.any(active):
            pq = p[active]*q[active]
            if not np.all(pq > 0):
                return None
            corr = np.sum(x*y, axis=0)[active] / np.sqrt(pq)
            if not np.all(corr >= .94):
                return None
            scores.append(float(corr.min()))
            gains.extend(10*np.log10(q[active]/p[active]))
    if not scores or max(gains)-min(gains) > 1.5:
        return None
    return {"windows": len(scores), "min_correlation": round(min(scores), 4),
            "gain_db": round(float(np.median(gains)), 2)}


def clip_evidence(video, n, cancel=None):
    """Read back each run of plain source audio. Do not certify a partial set of shots."""
    from . import sound
    if (not .5 <= n["duration"] <= 90 or not 1 <= len(n["video"]) <= 16
            or n["audio"] or n.get("fade_in") or n.get("fade_out")
            or any(c["kind"] != "clip" or c["mute"] or c["speed"] != 1 or
                   any(c.get(k) for k in ("transition", "reverse", "j_cut", "l_cut")) for c in n["video"])
            or any(o["kind"] == "media" and not o["still"] and not o["mute"] for o in n["overlays"])):
        return None
    rate, fps = sound.RATE, timeline.rate(n)
    # Leave out 40 ms at both ends for ramps, codec transients and frame rounding.
    margin = round(.04 * rate)
    movie = sound.decode(video, seconds=n["duration"], cancel=cancel)
    rows = []
    for run in timeline.sound_runs(n):
        check_cancel(cancel)
        first, last = n["video"][run[0]], n["video"][run[-1]]
        start = round(first["start"] * rate / fps)
        stop = round((last["start"] + last["frames"]) * rate / fps)
        count = min(stop - start, round((last["out"] - first["in"]) * rate))
        if count < rate // 5 or start + count > len(movie):
            return None
        ref = sound.hush(sound.decode(first["source"], first["in"], count/rate, cancel=cancel),
                         timeline.muted(n, run), first["in"], last["out"])
        if len(ref) < count - 16:
            return None
        steps = int(np.ceil((count - 2*margin)/(rate/2)))
        edges = np.linspace(margin, count-margin, steps+1, dtype=int)
        match = _window_match(ref, movie[start:start+count], edges, cancel)
        if not match:
            return None
        rows.append({"slots": list(run), "file": Path(first["source"]).name, "source_in": first["in"],
                     "output_frame": first["start"], **match})
    return rows or None


def source_match(video, n, cancel=None):
    """Check every half-second of decoded stereo against the intended source clock.

    Compare at zero lag. Do not search for a better alignment: a displaced
    passage, dropped channel or uncertain match proves nothing.
    """
    from . import sound
    track = _direct_track(n)
    if track is None or sound_problems(video, {"timeline": n}, cancel):
        return None
    count = round(n["frames"] * sound.RATE / timeline.rate(n))
    reference = sound.hush(sound.decode(track["source"], track["in"], n["duration"], cancel=cancel),
                           track.get("mute_at", ()), track["in"], track["in"] + n["duration"])
    movie = sound.decode(video, cancel=cancel)
    if min(len(reference), len(movie)) < count - 16:
        return None
    # Apply the requested envelope to the reference only. Check the edges
    # at the same clock and thresholds as the rest of the exported track.
    if n["audio"]:
        sound.track_fades(reference[:count], track)
    end = min(count, len(reference), len(movie))
    edges = [*range(0, end, sound.RATE // 2), end]
    if not (match := _window_match(reference, movie, edges, cancel)):
        return None
    source = Path(track["source"]).name
    return {"scope": "source", "file": source, "source_in": track["in"], **match,
            "notice": f"Decoded audio matches {source} from {track['in']:g} s in {match['windows']} audible windows "
                      f"(minimum correlation {match['min_correlation']:g} at zero lag, median level {match['gain_db']:+g} dB). "
                      "Checked clipping and long silences. Inspect pictures and text separately."}


def sound_check(video, n, cancel=None):
    """The light check of speech and of a mix with no single source to compare it with."""
    if not probe(video, cancel=cancel)["audio"]:
        return None
    problems = sound_problems(video, {"timeline": n}, cancel)
    unsure = " The sound could not be matched to its source. Listen to it." if not problems and _direct_track(n) else ""
    return {"scope": "sound", **({"findings": problems} if problems else {}),
            "notice": f"Decoded streams. Checked clipping and long silences.{unsure} Speech, text and composition unchecked."}


def _unread_rows(paths, frames, cues, top, rec, language, readings, cancel):
    """Cues OCR did not find in these frames. Retry a few on enlarged luminance from the same decoded frames."""
    seen = lambda frame, start, end, text: _written_rows(frame, _letters(text), top, line_band(rec, start, end))
    missing = [i for i, (frame, cue) in enumerate(zip(frames, cues)) if not seen(frame, *cue)]
    if not missing or len(missing) > 4:
        return missing
    from PIL import Image
    detail = []
    for i in missing:
        check_cancel(cancel)
        with Image.open(paths[i]) as frame:
            # Bound the enlarged input. Its coordinates stay in the same normalized band.
            if frame.width > 1920 or frame.height > 1080:
                return missing
            path = paths[i].with_suffix(".large.png")
            frame.convert("L").resize((2 * frame.width, 2 * frame.height), Image.Resampling.LANCZOS).save(path)
            detail.append(path)
    enlarged = _recognize(detail, language, readings, cancel)
    return [i for frame, i in zip(enlarged, missing) if not seen(frame, *cues[i])]


def _read_elsewhere(video, cue, top, rec, language, readings, cancel):
    """Whether OCR reads this line a quarter or three quarters into its time. What moves behind it can spoil one frame."""
    start, end, text = cue
    frames = ocr_lines(video, language, top, cancel, start=start, length=.75 * (end - start), rate=2 / (end - start), readings=readings)
    return any(_written_rows(frame, _letters(text), top, line_band(rec, start, end)) for frame in frames)


def verify_written(video: Path, version: str, cancel=None, same=()):
    """Read every authored cue on its middle frame, a few that are missed there on two more, and check decoded sound.

    Report a miss with its time. An unusual track arrangement or a missing record returns nothing.
    This never compares a translation or a written script to an ASR transcript. A line found earlier
    counts again on a frame that is a copy from the movie before (`same`, as partial.unchanged gives it).
    """
    from .captioning import subtitle_frames
    from .render import _movie_hash
    rec = _load_record(record_path(video), int(version))
    if not rec or rec.get("outside") or not rec.get("timeline") or rec.get("cues"):
        return None
    n = rec["timeline"]
    if timeline.by_word(n) and n["caption_style"]["preset"] == "word-pop":
        return None  # one short word is easy to misread
    cues = rec.get("written") or n.get("subtitles")
    if not cues or len(cues) > 240 or not rec.get("caption_box"):
        return None
    if any(c.isalpha() for _, _, text in cues for c in text) and not ocr_reads(cues, subtitle_language(cues)):
        return None
    fps, top = timeline.rate(n), band_top(rec)
    ticks = [subtitle_frames(s, e, fps) for s, e, _ in cues]
    sample = [(a+b-1)//2 for a, b in ticks if a < b]
    if len(set(sample)) != len(cues) or sample != sorted(sample):
        return None
    language, readings = subtitle_language(cues), recognition.Readings(video, rec)
    reader = recognition.engine(ocr_tool(cancel), _languages(language))

    def before(k):
        for first, end, shift in same:
            if first <= k < end:
                return readings.get(recognition.frame_key(reader, rec["revision"]["base"]["digest"], k + shift, top))
    lines = {i: rows for i, k in enumerate(sample) if (rows := before(k)) and _written_rows(rows, _letters(cues[i][2]), top, line_band(rec, *cues[i][:2]))}
    unread, left = [], [i for i in range(len(cues)) if i not in lines]
    if left:
        choose = added([f"eq(round(t*{fps})\\,{sample[i]})" for i in left])
        seen = np.ones(n["frames"], dtype=bool)
        for first, end, _ in same:
            seen[first:end] = any(first <= sample[i] < end for i in left)
        with tempfile.TemporaryDirectory() as tmp:
            r = capture([ffmpeg(), "-nostdin", "-v", "error", "-xerror", *leave_out(seen, fps), "-i", str(video), "-map", "0:v:0",
                         "-vf", f"select={choose},crop=iw:ih*{1-top:.4f}:0:ih*{top:.4f}",
                         "-fps_mode", "passthrough", "-frames:v", str(len(left)), f"{tmp}/f%05d.png"], cancel=cancel)
            paths = sorted(Path(tmp).glob("f*.png"))
            if r.returncode or len(paths) != len(left):
                return None
            frames = _recognize(paths, language, readings, cancel)
            unread = [left[k] for k in _unread_rows(paths, frames, [cues[i] for i in left], top, rec, language, readings, cancel)]
        if len(unread) <= 4:
            unread = [i for i in unread if not _read_elsewhere(video, cues[i], top, rec, language, readings, cancel)]
        lines.update(zip(left, frames))
    movie = rec.get("movie_hash") or _movie_hash(video)
    readings.current.update({recognition.frame_key(reader, movie, sample[i], top): rows for i, rows in lines.items()})
    readings.save()
    problems = [finding("Check this subtitle", f"OCR could not read the written line at {cues[i][0]:g}–{cues[i][1]:g} s. Look at "
                        f"the frame at {float(sample[i] / fps):.2f} s.", cues[i][0], cues[i][1], kind="caption_unread",
                        unread="line")
                for i in unread[:5]] + sound_problems(video, rec, cancel)
    read = f"all {len(cues)}" if not unread else f"{len(cues) - len(unread)} of {len(cues)}"
    return {"scope":"subtitles", "read":len(cues) - len(unread), "frames":sample, **({"findings": problems} if problems else {}),
            "notice":f"Decoded streams. OCR matched {read} written cues. "
                      "Checked clipping and long silences. Speech and translation not compared."}


def hidden_spans(rec: dict) -> list:
    """Times where a card replaces the whole picture. Keep speech visible behind translations and labels."""
    n = rec.get("timeline") or {}
    words = Counter((o["start"], o["end"]) for o in n.get("overlays") or [] if o.get("kind") == "text")
    words.update((s, e) for s, e, _ in n.get("subtitles") or [])
    hidden = []
    for s, e in rec.get("text_spans") or []:
        if words[s, e]:
            words[s, e] -= 1
        else:
            hidden.append([s, e])
    return hidden


def without_text_on_screen(frames: list[list[dict]], rec: dict | None) -> list[list[dict]]:
    """Omit whole cards and just the written lines of labels and translations. Concurrent speech stays testable."""
    if not rec:
        return frames
    n = rec.get("timeline") or {}
    kept = list(frames)

    def at(s, e):
        return range(max(0, math.ceil(s * FPS - 1)), min(len(kept), math.floor(e * FPS + 1) + 1))

    for s, e in hidden_spans(rec):
        for i in at(s, e):
            kept[i] = []
    labels = [(o["start"], o["end"], o["text"]) for o in n.get("overlays") or []
              if o.get("kind") == "text" and o.get("text")]
    for s, e, text in labels + (n.get("subtitles") or []) + ((n.get("caption_file") or {}).get("other") or []):
        words = set(tokens(text))
        target = _letters(text)

        def drawn(line):
            got = set(tokens(line["text"]))
            return bool(got) and len(got & words) >= 0.6 * len(got)
        for i in at(s, e):
            # Prefer the exact rows so a nearby speech caption with a single wrong word survives.
            if matches := _written_rows(kept[i], target):
                kept[i] = [line for j, line in enumerate(kept[i]) if j not in matches]
            else:
                kept[i] = [line for line in kept[i] if not drawn(line)]
    return kept


def shot_checks(rec: dict | None) -> tuple[list[dict], list[str]]:
    """Findings and one measurement line for linked shots on a rendered timeline; empty when none exist."""
    if not rec or not rec.get("timeline"):
        return [], []
    n = rec["timeline"]
    history = rec.get("history") or []
    prev = history[-1] if history else None
    shots = records.status(n, prev=prev, check_prev_identity=False)
    if not shots:
        return [], []
    fps = timeline.rate(n)
    problems: list[dict] = []
    summary_items: list[str] = []
    for track, entry in shots.items():
        out_start, out_end = entry["output_frames"]
        at = round(float(Fraction(out_start, 1) / fps), 3)
        end = round(float(Fraction(out_end, 1) / fps), 3) if out_end > out_start else None
        tag = f"shot {entry['id']} (take {entry['take']})"
        timing_parts: list[str] = []
        for r in entry["reasons"]:
            code = r["code"]
            if code == "preview":
                mw, mh = r["media_size"]
                fw, fh = r["final_size"]
                size_note = f"{mw}x{mh} scaled {r['scale']:g}x to {fw}x{fh}" if (mw, mh) != (fw, fh) else f"{mw}x{mh}"
                from_proj = f" from {Path(entry['project']).name}" if entry.get("project") else ""
                detail = (f"{tag} uses preview frames ({size_note}): render final {fw}x{fh} frames{from_proj} "
                          "and swap the timeline path before handing over")
                problems.append(finding("Preview shot frames in delivery", detail, at, end,
                                        kind="shot_preview", track=track))
            elif code == "frames_changed":
                detail = f"{tag}: {r['detail']}: render again so the delivery matches the frames on disk"
                problems.append(finding("Shot frames changed after render", detail, at, end,
                                        kind="shot_stale", track=track))
            elif code == "source_changed":
                paths = r.get("paths") or []
                missing = r.get("missing") or []
                names = ", ".join(Path(p).name for p in paths)
                if missing and len(missing) == len(paths):
                    why = f"project input{'s' if len(missing) != 1 else ''} missing ({names})"
                elif missing:
                    why = f"project inputs changed or missing ({names})"
                else:
                    why = f"project input{'s' if len(paths) != 1 else ''} changed after this take ({names})"
                rebuild = f" with `{shlex.join(entry['rebuild'])}`" if entry.get("rebuild") else ""
                detail = f"{tag}: {why}: re-render the take{rebuild} and render the edit again"
                problems.append(finding("Shot project inputs changed", detail, at, end,
                                        kind="shot_source_changed", track=track))
            elif code == "timing_moved":
                moved_parts = []
                for m in r["moved"]:
                    if m["was"] is not None and m["now"] is not None:
                        moved_parts.append(f"mark {m['mark']} moved {records.fmt_clock(m['was'])} -> {records.fmt_clock(m['now'])}")
                    elif m["now"] is None:
                        moved_parts.append(f"mark {m['mark']} (was {records.fmt_clock(m['was'])}) is outside the clip")
                    else:
                        moved_parts.append(f"mark {m['mark']} now lands at {records.fmt_clock(m['now'])}")
                timing_parts.append("; ".join(moved_parts))
            elif code in ("protect_trimmed", "range_outside"):
                timing_parts.append(r["detail"])
        if timing_parts:
            detail = (f"{tag}: {'; '.join(timing_parts)}: adjust the clip or shot timing so approved marks and "
                      "protected frames stay intact")
            problems.append(finding("Shot timing changed", detail, at, end, kind="shot_timing", track=track))
        marks_str = ", ".join(
            f"{name} at {records.fmt_clock(t)}" if t is not None else f"{name} outside"
            for name, t in (entry.get("marks") or {}).items()
        )
        summary_items.append(
            f"{entry['id']} ({track}, take {entry['take']}, {entry['stage']}, {entry['status']}"
            + (f"; {marks_str}" if marks_str else "") + ")"
        )
    return problems, ["shots: " + "; ".join(summary_items)]


def faces_left(video, n, checked=(), cancel=None) -> list[dict]:
    """Faces that show in a movie whose edit hides them. `checked` are frames that came from an earlier movie."""
    return [finding("A face may still show", f"something like a face shows at {a:.1f}-{b:.1f} s, although this edit hides faces. Look "
                    'at it, and if it is one, add its area to "hide" on that shot', a, b, kind="face_shows")
            for a, b in hide.left(video, n, checked, cancel)]


def check_video(video, source=None, report=None, use_cloud=None, *, expected_version=None, cancel=None) -> dict:
    """Check the finished file once and keep its findings for review in the editor."""
    v = Path(video).expanduser().resolve()
    check_cancel(cancel)
    version = v.stat().st_mtime_ns
    record = record_path(v)
    if expected_version is not None and str(version) != str(expected_version):
        if str(expected_version).isdigit() and _load_record(record, int(expected_version)):  # the render the page shows
            from .render import changed_after
            from .review import REPLACED
            raise ValueError("The video changed outside framx after it was rendered. Ask the agent that changed it to adopt "
                             "the change or to render the video again." if changed_after(v) else REPLACED)
        raise ValueError("The video changed before the check started. Open the latest render to check it.")
    rec = _load_record(record, version)
    r = run(video, source, use_cloud, report or (lambda frac, msg: None), cancel)
    problems, details = caption_findings(r)
    notice = unheard_notice(r)
    if rec and rec.get("outside"):
        details.append(f"changed outside framx after the render: {'; '.join(rec['outside'])}. Cut edges, sound timing and "
                       "caption placement are checked from the render's timeline; the captions and the picture are read "
                       f"from the file, the captions from {r['band']:.0%} of its height down")
    from .render import changed_after
    from .timeline_checks import timeline_findings
    if not rec and changed_after(v):  # first: it says why the checks below are fewer
        problems.insert(0, finding("Changed after framx rendered it",
                                   "the file changed after framx rendered it, so this check could not use its timeline (cut "
                                   "edges, framing, caption placement, music joins) and the app cannot check or save it: "
                                   "if the change is yours, call adopt with what you changed and check again; otherwise "
                                   "remove the file and render it again", kind="changed_after"))
    if rec and rec.get("timeline"):  # measured again, so checks added since the render apply
        problems += timeline_findings(rec["timeline"], placed=bool(rec.get("caption_box")))
        problems += faces_left(v, rec["timeline"], cancel=cancel)
    check_cancel(cancel)
    problems += framing(v, rec, cancel)
    check_cancel(cancel)
    still, still_details = still_picture(v, rec, r, cancel)
    problems += still
    check_cancel(cancel)
    picture, picture_details = picture_checks(v, rec, r, cancel)
    problems += picture
    check_cancel(cancel)
    problems += sound_problems(v, rec, cancel)
    shot_issues, shot_details = shot_checks(rec)
    problems += shot_issues
    from . import lessons
    result = {"version": str(version), "findings": problems, "lessons": lessons.left_before(problems, exclude=v), "notice": notice,
              # The page's own words for the notice need only this: the caption lines left, or none without speech.
              "unheard": 0 if r.get("no_dialogue") else sum(x["verdict"] == "not checked" for x in r["text"]),
              "measurements": details + still_details + picture_details + sound_report(str(v), rec, cancel) + shot_details}
    if rec and rec.get("timeline") and (made := records.provenance(rec["timeline"])):
        result["measurements"].append(made)
    if rec and rec.get("timeline") and rec.get("request"):
        from .timeline_checks import story_notes
        result["measurements"].extend(story_notes(rec["request"], rec["timeline"]))
    check_cancel(cancel)
    if rec:  # the editor opens outputs with a render record; what the user accepted applies whenever it is read
        checks.save(v, record, result)
    purpose = (rec or {}).get("settings", {}).get("purpose")
    result = checks.apply(result, str(v) if rec else None, purpose)
    lessons.log(v, result["findings"], purpose, result["accepted"])
    return result


def check_text(video, source=None, report=None, use_cloud=None, *, cancel=None) -> str:
    """The report the agent reads. ask_to_accept takes a problem by its number here."""
    result = check_video(video, source, report, use_cloud, cancel=cancel)
    checks.numbered(video, result)
    return checks.as_text(result)


def unheard_notice(r: dict) -> str | None:
    """Disclose skipped transcription or caption flags without a second listen."""
    if r.get("no_dialogue"):
        return "Speech recognition skipped. The timeline has no dialogue tracks and captions are off."
    n = sum(x["verdict"] == "not checked" for x in r["text"])
    if not r.get("unheard") or not n:
        return None
    lines = "1 caption line that Whisper heard differently stays" if n == 1 \
        else f"{n} caption lines that Whisper heard differently stay"
    return (f"No second listen: {r['unheard']}, and no cloud listener is set up, so {lines} flagged until someone "
            "listens. Set FRAMX_CLOUD_BASE_URL, FRAMX_CLOUD_API_KEY and FRAMX_CLOUD_MODEL to have a cloud model settle them.")


def caption_findings(r: dict) -> tuple[list[dict], list[str]]:
    """(problems to fix, measurements) from a caption check."""
    cuts = ", ".join(f"{c:.2f}" for c in r["cuts"])
    if r.get("word_pop"):
        details = [f"checked single-word captions against {r['words']} spoken words" + (f", cuts at {cuts}" if cuts else "")]
    elif r.get("no_dialogue"):
        details = [f"cuts at {cuts}"] if cuts else []
    else:
        details = [f"checked {r['captions']} caption lines against {r['words']} spoken words" + (f"; cuts at {cuts}" if cuts else "")]
    if supplied := r.get("supplied"):
        missing = supplied["unread"]
        count = supplied["total"]
        note = (f"OCR matched {count - len(missing)} of {count} supplied {supplied.get('unit', 'lines')} on sampled frames, "
                "ignoring case and punctuation. ")
        note += "Check wording and translation by hand."
        if missing:
            note += " Inspect " + ", ".join(f"{s:g} s" for s in missing[:5]) + (" and more." if len(missing) > 5 else ".")
        details.append(note)
    if timing := r.get("written_timing"):
        details.append(f"The words in all {timing['count']} written cues match the transcript. "
                       f"Median start offset {timing['median']:+.3f} s, largest absolute offset {timing['worst']:.3f} s.")
        if r.get("other_text_lag") is not None:
            details.append("Other on-screen words also resemble the speech. Check those separately.")
    if pops := r.get("word_pop"):
        count, missing = pops["total"], pops["unread"]
        note = f"OCR matched {count-len(missing)} of {count} word pops inside their display windows at {FPS} fps."
        if missing:
            note += " Inspect " + ", ".join(f"{s:.2f} s" for s in missing[:5]) + (" and more." if len(missing)>5 else ".")
        if aligned := pops.get("script_timing"):
            note += f" The timed script matches the transcript with median onset offset {aligned['median']:+.3f} s."
        else:
            note += " The script and independent transcript could not be aligned word for word."
        details.append(note)
    elif not r["captions"] and r["words"] and not r["unread"] and not r["subtitles"]:  # a measurement: no captions may be wanted
        details.append(f"no text on screen read as captions of the speech; the check reads the frame from {r['band']:.0%} "
                       "of its height down")
    by = lambda v: [x for x in r["text"] if x["verdict"] == v]
    shown = lambda x: f'{x["t0"]:.2f}-{x["t1"]:.2f} "{x["text"]}" shows "{x["shown"]}" where Whisper heard "{x["said"]}"'
    second = lambda x: "Apple's speech model on this Mac" if x.get("by") == "apple" else "a second listen"
    # a line framx did not draw from the transcript is corrected where it was drawn, not with fix_words
    fix = lambda x: f"correct it {x['where']} and render again, or tell the user if it is part of the source footage"
    problems = [finding(f'Correct the caption “{x["shown"]}”', f"wrong caption words: {shown(x)} ({second(x)} agrees): "
                        + (fix(x) if x.get("where") else "correct them with fix_words"), x["t0"], x["t1"], kind="caption_words",
                        shown=x["shown"], said=x["said"])
                for x in by("caption wrong")]
    problems += [finding(f'Listen to “{x["shown"]}”', f"possibly wrong caption words: {shown(x)}, confidence {x['p']}: "
                         + (f"listen with a second check; if it is wrong, {fix(x)}" if x.get("where")
                            else "listen with a second check, or fix_words"), x["t0"], x["t1"], kind="caption_listen",
                         shown=x["shown"], said=x["said"])
                 for x in by("not checked")]
    problems += [finding(f'Listen to “{x["shown"]}”', f"a caption the second listen could not settle: {shown(x)}", x["t0"], x["t1"],
                         kind="caption_listen", shown=x["shown"], said=x["said"]) for x in by("unclear")]
    problems += [finding("Caption stays past the cut",
                         f'a caption stays on screen past a cut: {x["t0"]:.2f}-{x["t1"]:.2f} "{x["text"]}" stays {x["overhang"]:.2f} s '
                         f'past the cut at {x["cut"]:.2f}', x["cut"], x["t1"], kind="caption_carryover") for x in r["carryover"]]
    problems += [finding("Cut interrupts speech", detail, kind="clipped_word") for detail in r["clipped"]]
    if r.get("lag"):
        offset = f"{abs(r['lag']):.1f} s {'behind' if r['lag'] > 0 else 'ahead of'} the speech"
        problems.append(finding(f"Captions are {offset}", f"captions are out of time with the speech: they show {offset} "
                                f"(the median over {r['lags']} lines); render them from the transcript, or move the subtitles by that much",
                                kind="caption_timing", lag=r["lag"]))
    elif timing and timing["worst"] >= LATE:
        sign = "after" if timing["offset"] > 0 else "before"
        problems.append(finding("Check this subtitle start",
                                f"A written cue at {timing['at']:g} s starts {timing['worst']:g} s {sign} "
                                "the first word heard. Listen before adjusting it.",
                                timing["at"], kind="caption_timing", late=timing["offset"]))
    if pops and len(pops["unread"])*2 >= pops["total"]:
        problems.append(finding("Check the single words",
                                "OCR missed at least half the timed words. Inspect their position and contrast on the movie.",
                                pops["unread"][0], kind="caption_unread", unread="words"))
    if r["unread"]:
        s, e = r["unread"][0]
        problems.append(finding("Captions could not be read",
                                f"the check could not read the captions: it read none of the {len(r['unread'])} captions this render "
                                f"drew, looking at the frame from {r['band']:.0%} of its height down, so none was compared with the "
                                "speech. They may sit outside that part of the frame, or the picture behind them may hide them: "
                                f"look at a frame while one is up (frames at {(s + e) / 2:.1f} s), then move them or give them a "
                                f"background {r.get('fix_in') or 'with caption_style'}", s, e, kind="caption_unread"))
    if by("name"):
        details.append("names the listeners heard differently; check their spelling, and pass names to index_video:")
        details += [f"- {shown(x)}" for x in by("name")]
    if by("small words"):
        details.append("one small word heard as another, which speech models often mishear (listen before changing it):")
        details += [f"- {shown(x)}" for x in by("small words")]
    if by("caption ok") or by("ocr misread"):
        details.append(f"dismissed: {len(by('caption ok'))} flags where the second listen heard the caption's words, "
                       f"{len(by('ocr misread'))} OCR misreads")
    if any(x.get("by") == "apple" for x in r["text"]):
        details.append("second listens by Apple's speech model, on this Mac")
    if r["cloud_seconds"]:
        details.append(f"{r['cloud_seconds']:.0f} s of audio sent for second listens")
    return problems, details


def cut_side(row: dict, *, check_vertical: bool = False) -> str | None:
    """The edge ("left", "right", or with `check_vertical` also "top" or "bottom") where the frame cuts a person
    in one picture, from Apple Vision's boxes. People and faces only: on a picture with no clear subject,
    attention saliency returns a broad box around whatever is there, captions included, and a crop "cuts" it on
    any plain background. A face cut by the edge always counts. A person's body cut by the edge counts unless
    the frame holds their face whole and in its middle half: a close-up crops the shoulders by design, while a
    speaker pushed to the edge is badly framed."""
    at_edge = lambda x: x[0] <= 0.01 or x[0] + x[2] >= 0.99
    side = lambda x: "left" if x[0] <= 0.01 else "right"
    faces = [x for x in row.get("faces", []) if x[3] >= 0.15]
    whole = [f for f in faces if not at_edge(f) and 0.25 <= f[0] + f[2] / 2 <= 0.75]
    for f in faces:
        if at_edge(f):
            return side(f)
        if check_vertical:
            if f[1] <= 0.01:
                return "top"
            if f[1] + f[3] >= 0.99:
                return "bottom"
    for p in row.get("people", []):
        if p[4] >= 0.5 and p[3] >= 0.3 and at_edge(p) and not any(p[0] <= f[0] + f[2] / 2 <= p[0] + p[2] for f in whole):
            return side(p)
    return None


FACE_CUT = 0.2  # share of a face's height a crop may trim at the top or bottom; Vision's box runs from about the brows


def rows_side(faces: list, box) -> str | None:
    """The edge ("top" or "bottom") where the part of the source a crop shows (`box`: left, top, right, bottom, as
    shares) trims FACE_CUT or more of a face Apple Vision found in the source. Faces small in the frame, as in a
    crowd, and faces whose middle is outside the crop's columns do not count."""
    left, top, right, bottom = box
    for f in faces:
        if f[3] < 0.15 * (bottom - top) or not left <= f[0] + f[2] / 2 <= right:
            continue
        if top - max(0.0, f[1]) >= FACE_CUT * f[3]:
            return "top"
        if min(1.0, f[1] + f[3]) - bottom >= FACE_CUT * f[3]:
            return "bottom"
    return None


def rows_cut(c: dict, fps: float, every: float, window, cancel=None) -> list[tuple[float, str | None]]:
    """(time, "top", "bottom" or None) every `every` seconds of a cropped clip whose crop or zoom trims the source's
    rows (rows_side), from the faces Apple Vision finds in the source (after the clip's own filters), where they are
    whole, and the part of the source the clip shows at each frame (`window`: render.crop_window, or half_window for
    one crop of a split). On the rendered frame Vision boxes a face whose eyes the top edge cuts off a little below
    that edge, as if it were whole, so the frame alone cannot tell it from a close-up."""
    from . import follow
    a, span, hits = c["start"] / fps, (c["out"] - c["in"]) / c["speed"], []
    for i, row in enumerate(follow.subjects(c["source"], c["in"], c["out"], every=every * c["speed"],
                                            own=follow.own(c), cancel=cancel)):
        if i * every >= span:
            break
        t = a + (span - i * every if c["reverse"] else i * every)
        hits.append((t, rows_side(row.get("faces", []), window(round((t - a) * fps)))))
    return sorted(hits)


def followed_cut(c: dict, fps: float, window, cancel=None) -> list[tuple[float, str | None]]:
    """(time, "left", "right" or None) for each look at a clip that follows its subject: where the part of the source it
    shows (`window`: render.crop_window) cuts what following keeps in view. A crowd is cut by any crop."""
    from . import follow
    a, span, hits = c["start"] / fps, (c["out"] - c["in"]) / c["speed"], []
    for i, row in enumerate(follow.subjects(c["source"], c["in"], c["out"], own=follow.own(c), cancel=cancel)):
        at = i / follow.FPS / c["speed"]
        if at >= span:
            break
        t = span - at if c["reverse"] else at
        left, _, right, _ = window(round(t * fps))
        hits.append((a + t, follow.cut(follow.subject(row), left, right)))
    return sorted(hits)


def half_window(c: dict, point, size, src_size, k: int | None = None) -> tuple[float, float, float, float]:
    """The part of the source (left, top, right, bottom, as shares) that one crop of a split, `size` in pixels, shows
    at its k-th frame, or at its tightest zoom when k is None, as render cuts it: the picture scaled to cover the crop
    and a window the crop's size centred on its point, kept inside the picture; a steady zoom scales it zoom times
    more, a push in or out then zooms toward the point frame by frame."""
    (w, h), (sw, sh) = size, src_size
    z = c.get("zoom")
    steady = bool(z) and z[0] == z[1]
    s = max(w / sw, h / sh) * (z[0] if steady else 1.0)
    wide, tall = sw * s, sh * s
    left = max(0.0, min(wide - w, point[0] * wide - w / 2)) / wide
    top = max(0.0, min(tall - h, point[1] * tall - h / 2)) / tall
    cw, ch = w / wide, h / tall
    if z and not steady:
        zk = max(z) if k is None else z[0] + (z[1] - z[0]) * min(k, c["frames"] - 1) / max(1, c["frames"] - 1)
        left, top, cw, ch = left + cw * (1 - 1 / zk) * point[0], top + ch * (1 - 1 / zk) * point[1], cw / zk, ch / zk
    return left, top, left + cw, top + ch


def window_side(row: dict, box) -> str | None:
    """The edge where the part of the source a window shows (`box`: left, top, right, bottom, as shares) cuts a person
    Apple Vision found in the source: at the left or right as cut_side finds it in the boxes as the window holds them,
    at the top or bottom as rows_side does. A box the window shows nothing of does not count at the sides."""
    left, top, right, bottom = box
    w, h = right - left, bottom - top

    def shown(b):  # the part of a box inside the window, as shares of the window
        x0, y0, x1, y1 = max(b[0], left), max(b[1], top), min(b[0] + b[2], right), min(b[1] + b[3], bottom)
        return [(x0 - left) / w, (y0 - top) / h, (x1 - x0) / w, (y1 - y0) / h, *b[4:]] if x1 > x0 and y1 > y0 else None

    inside = {key: [s for s in map(shown, row.get(key, [])) if s] for key in ("faces", "people")}
    return cut_side(inside) or rows_side(row.get("faces", []), box)


CAMERA_MOMENTS = {"start": "where the camera starts", "move": "where its move starts", "landing": "where it lands",
                  "end": "at the clip's end"}


def camera_looks(c: dict, fps: Fraction, cancel=None) -> list[tuple[str, int, dict]]:
    """(moment, the clip's frame, what Apple Vision finds in the picture shown there) for a camera clip, one look at
    each of its first frame, the frame its move starts from, the one it lands on and its last frame (CAMERA_MOMENTS),
    in the picture its own filters make; a camera that holds one window, at its first and last frame. The looks are
    cached, so a dry run and check_video share them."""
    from . import follow
    (a, b), windows = c["camera"]["frames"], c["camera"]["windows"]
    moments = {}  # a camera that holds one window is looked at where it starts and at the clip's end
    for name, f in (("start", 0), ("end", c["frames"] - 1)) if windows[0] == windows[1] else \
            (("start", 0), ("move", a), ("landing", b - 1), ("end", c["frames"] - 1)):
        moments.setdefault(f, name)
    own = (c["filters"], 1, False) if c.get("filters") else None
    out = []
    for f, name in moments.items():
        j = c["frames"] - 1 - f if c.get("reverse") else f  # the frame playing forward shows, as render.last_frame has it
        if c["kind"] == "image":
            path, t = c["image"], 0.0
        elif c["kind"] == "freeze":
            path, t = c["source"], c["at"]
        elif c["kind"] == "sequence":
            first, stop = sequence.source_range(c)
            shown = first + math.ceil((j + Fraction(1, 2)) * sequence.playback_rate(c["sequence"], c["speed"]) / fps) - 1
            path, t = str(sequence.frame_path(c["sequence"], min(stop - 1, shown))), 0.0
        else:
            path, t = c["source"], min(c["in"] + float(j / fps) * c["speed"], max(c["in"], c["out"] - float(1 / fps)))
        try:  # 25 a second: a still lasts one such frame, and so may the last frame of a video
            rows = follow.subjects(path, t, t + 0.04, every=0.04, own=own, cancel=cancel)
        except RuntimeError:  # past the last frame the video decodes, which a render holds: as media.frames, look earlier
            rows = follow.subjects(path, max(0.0, t - 0.5), max(0.0, t - 0.5) + 0.04, every=0.04, own=own, cancel=cancel)
        if rows:
            out.append((name, f, rows[0]))
    return out


def camera_cuts(c: dict, looks: list, fps: Fraction) -> list[dict]:
    """Where a camera clip's windows cut a person (window_side), from camera_looks: for each window ("from", which
    the camera starts on, "to", which it lands on, or "both" for a camera that holds one window) and edge, the
    moments and their times in the output."""
    out, held = {}, c["camera"]["windows"][0] == c["camera"]["windows"][1]
    for name, f, row in looks:
        side = window_side(row, timeline.camera_at(c, f))
        if side:
            which = "both" if held else "from" if name in ("start", "move") else "to"
            out.setdefault((which, side), []).append((name, float((c["start"] + f) / fps)))
    return [{"window": which, "side": side, "moments": seen} for (which, side), seen in out.items()]


def camera_findings(k: int, c: dict, cuts: list[dict], fps: Fraction) -> list[dict]:
    """subject_cut problems for video clip k, a camera clip, from camera_cuts: the fix moves the window's point
    toward the cut edge or zooms it out."""
    out = []
    for cut in cuts:
        side, which = cut["side"], cut["window"]
        axis = "y = 0 is the top" if side in ("top", "bottom") else "x = 0 is the left"
        when = " and ".join(f"{CAMERA_MOMENTS[name]} ({t:.2f} s)" for name, t in cut["moments"])
        times = [t for _, t in cut["moments"]]
        where = f"{'at the' if side in ('top', 'bottom') else 'on the'} {side}"
        points = '"from" and "to" points' if which == "both" else f'"{which}" point'
        out.append(finding(f"Subject is cut off {where}",
                           f"the subject is cut by the frame's {side} edge {when}: move the camera's {points} "
                           f"toward the {side} ({axis}), or give it a smaller zoom", min(times), max(times) + float(1 / fps),
                           kind="subject_cut", track=f"video clip {k}", side=side))
    return out


def camera_problems(n: dict, cancel=None) -> list[dict]:
    """The people each camera move cuts, from the looks the render already took."""
    fps = timeline.rate(n)
    return [x for k, c in enumerate(n["video"], 1) if c.get("camera")
            for x in camera_findings(k, c, camera_cuts(c, camera_looks(c, fps, cancel), fps), fps)]


def framing(video: Path, rec: dict | None, cancel=None) -> list[dict]:
    """Where a cropped clip cuts its subject at the frame's edge, the source being the picture the clip's own filters
    make. In a frame narrower than its source (or cropped by the clip's own filters), Apple Vision looks at the
    rendered picture for a face or person cut by an edge. A crop that follows its subject is held to what following
    keeps in view (followed_cut). Where the crop or its zoom trims the source's rows, as in a frame wider than its
    source or a zoomed tall crop, it looks at the source for a face the crop trims at the top or bottom (rows_cut).
    Each crop of a split is looked at as a picture of its own. It looks twice a second, and four times in a clip shorter
    than two seconds, so a cut seen in two looks in a row counts in a quick cut too. A clip with a camera is looked at
    in the source on all four edges of its windows, where the camera starts, where its move starts, where it lands and
    at its end (camera_looks)."""
    n = rec and rec.get("timeline")
    if not n:
        return []
    from . import follow
    w, h = n["size"]
    fps = float(Fraction(n["fps"]))
    spans = []
    block = None
    for k, c in enumerate(n["video"], 1):
        two = split(c)
        if c.get("camera"):
            spans.append((k, c, "camera", None, None, False, False))
            continue
        if c["kind"] != "clip":
            continue
        padded = not two and c["fit"] in ("pad", "blur")
        own_crop = re.search(r"(?:^|,)\s*(?:crop|zoompan)\b", c.get("filters") or "")
        if padded and not own_crop:
            continue
        try:
            src = probe(c["source"], cancel=cancel)
            pic = filtered_size(c["source"], c["filters"], c["in"], cancel=cancel) if c.get("filters") else (src["width"], src["height"])
        except (OSError, ValueError):
            continue
        if not pic[0]:
            continue
        cropped = pic != (src["width"], src["height"])  # by the clip's own filters, whose crop the agent placed
        if padded:
            # The render places pictures clear of the configured caption area, even for single-row cues.
            own_cues = (n.get("caption_file") or {}).get("captions") or []
            drawn = len(rec["cues"]) > len(own_cues) if "cues" in rec else n.get("captions")
            if block is None and (drawn or n.get("subtitles")):
                look = caption_look(n, spoken_cjk(speech_of(n)) if n.get("subtitles") else False)
                block = caption_box(n, look, look["rows"])
            spans.append((k, c, "x", None, placed_region(pic, (w, h), block), True, True))
            continue
        filter_crop = cropped or bool(own_crop) \
            or bool(re.search(r"(?:^|,)\s*(?:crop|zoompan)\b", n.get("filters") or ""))
        if two:  # each crop is a picture of its own, checked at the edges where it trims the source
            names = halves((w, h))
            stacked = names[0] == "top"
            a = (h if stacked else w) // 4 * 2  # the crops' sizes, as render makes them
            sizes = [(w, a), (w, h - a)] if stacked else [(a, h), (w - a, h)]
            for half, point, size in zip(names, c["focus"], sizes):
                region = (0, 0, 1, a / h) if half == "top" else (0, a / h, 1, 1 - a / h) if half == "bottom" else \
                    (0, 0, a / w, 1) if half == "left" else (a / w, 0, 1 - a / w, 1)
                win = half_window(c, point, size, pic)  # at its tightest
                if win[2] - win[0] < 0.9 or cropped:
                    spans.append((k, c, "x", half, region, cropped, False))
                if win[3] - win[1] < 0.9:
                    spans.append((k, c, partial(half_window, c, point, size, pic), half, None, cropped, False))
            continue
        ratio = (w / h) / (pic[0] / pic[1])
        view = partial(crop_window, c, (w, h), pic, fps=fps)
        if filter_crop or ratio <= 0.9 and c.get("focus") != "follow":
            spans.append((k, c, "x", None, None, cropped, filter_crop))
        elif ratio <= 0.9:
            spans.append((k, c, "follow", None, view, cropped, False))
        try:
            kept = min(v[3] - v[1] for v in (view(0), view(c["frames"] - 1)))  # rows, at the zoom's tightest
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            continue
        if kept < 0.9:
            spans.append((k, c, view, None, None, cropped, False))
    out = []
    for k, c, how, half, region, cropped, check_v in spans:
        check_cancel(cancel)
        if how == "camera":
            rate = Fraction(n["fps"])
            try:
                looks = camera_looks(c, rate, cancel)
            except (OSError, ValueError):  # a file gone since the render, as probe finds above for other clips
                continue
            out += camera_findings(k, c, camera_cuts(c, looks, rate), rate)
            continue
        a, b = c["start"] / fps, (c["start"] + c["frames"]) / fps
        every = min(0.5, (b - a) / 4)
        if how == "x":
            rows = follow.subjects(str(video), a, b, every=every, region=region, cancel=cancel)
            hits = [(a + i * every, cut_side(row, check_vertical=check_v)) for i, row in enumerate(rows) if a + i * every < b]
        elif how == "follow":
            hits = followed_cut(c, fps, region, cancel)
        else:  # the part of the source shown, whose rows the crop or zoom trims
            hits = rows_cut(c, fps, every, how, cancel=cancel)
        out += cut_findings(k, hits, b, c.get("focus") == "follow", half, least=2 * every,
                            zooms=bool(c.get("zoom")), cropped=cropped, fit=c["fit"])
    return out[:12]


def cut_findings(k: int, hits: list[tuple[float, str | None]], end: float, follows: bool, half: str | None = None,
                 least: float = 1.0, zooms: bool = False, cropped: bool = False, fit: str = "crop") -> list[dict]:
    """Problems for video clip k, from (time, side the frame cuts the subject at, or None) samples ending at `end`,
    for each cut that lasts `least` seconds or more: two samples, since a subject walking out of a shot is brief.
    At a side, a clip with a fixed focus is told first to move it toward the cut side, then to follow the subject;
    a clip that follows, to be split where the subject moves with each part framed on its own. At the top or
    bottom, which following does not move, it is told to move its focus there, or zoom less in a clip that `zooms`.
    One crop of a split (`half`: top, bottom, left or right) is told to move its focus point. The whole picture on a
    background is last. A clip whose own filters crop its picture (`cropped`) is told to move that crop, or to leave
    the framing to "follow"."""
    out, run_start, side = [], None, None
    seam = {"left": "right", "right": "left", "top": "bottom", "bottom": "top"}.get(half)  # where it meets the other crop
    sides = set()
    for t, sd in hits + [(end, None)]:
        if sd:
            sides.add(sd)
            if run_start is None:
                run_start, side = t, sd
        elif run_start is not None:
            if t - run_start >= least - 1e-6:
                split_it = 'split it where the subject moves and frame each part with its own "focus"'
                if half:
                    fix = (f"move the {'first' if half in ('top', 'left') else 'second'} focus point toward the {side}, or "
                           "split the clip where the subject moves and give each part its own two points; one picture in "
                           'place of the split ("focus": [x, y]) is the last resort')
                else:
                    last = '; the whole picture on the clip\'s "background" ("fit": "pad") is the last resort'
                    if cropped:
                        follow_fix = ('give the clip "fit": "crop" with "focus": "follow"' if fit in ("pad", "blur")
                                      else 'let "follow" frame the clip' if follows else 'give the clip "focus": "follow"')
                        fix = (f'that clip\'s own "filters" crop its picture: move their crop toward the {side}, or take the '
                               'crop out of "filters" and ' + follow_fix)
                    elif side in ("top", "bottom"):
                        fix = (f'give that clip a "focus" [x, y] with y toward the {side} (y = 0 is the top)'
                               + (' or a smaller "zoom"' if zooms else "") + f", or {split_it}{last}")
                    elif follows:
                        fix = f"the clip already follows its subject, so {split_it}{last}"
                    else:
                        fix = f'move that clip\'s "focus" toward the {side}, give it "focus": "follow", or {split_it}{last}'
                edge = "seam" if side == seam else f"{side} edge"
                where = f"{'at the' if side in ('top', 'bottom') else 'on the'} {side}"
                if cropped and not half and fit in ("pad", "blur") and len(sides) > 1:
                    edge = " and ".join(sorted(sides)) + " edges"
                    where = "at multiple edges"
                    fix = ('widen the crop in that clip\'s "filters", or remove it and give the clip '
                           '"fit": "crop" with "focus": "follow"')
                out.append(finding(f"Subject is cut off {where}"
                                   + (f" of the {half} half" if half else ""),
                                   f"the subject{f' in the {half} half' if half else ''} is cut by the frame's {edge} at "
                                   f"{run_start:.1f}-{t:.1f} s: {fix}", run_start, t, kind="subject_cut", track=f"video clip {k}",
                                   side="edges" if where == "at multiple edges" else side, half=half))
            run_start = None
            sides.clear()
    return out


STILL_RATE = 2      # pictures a second the still check compares
STILL_WIDTH = 160   # pixels across: a small picture-in-picture or a thin waveform still shows its movement
MOVES = 1.0         # mean change in grey level over the 4x4 block of the frame that changes most: movement
NEW_PICTURE = 0.10  # share of the frame that changes at once at a cut or a new card
SUSTAINED = 4       # changes in a row (2 s) that make movement, unlike a label swapped or a title fading in on a card
STILL_NOTE = 3.0    # a still stretch this long is measured
STILL_LONG = 10.0   # one this long and over half the video is a problem
# On four rounds of an agent benchmark (40 clips) these flagged the four Mandarin readings delivered as one card with
# changing captions (39 of 40 s still) and no other clip; a keynote with a small speaker inset and an audiogram with
# a thin waveform never stood still, and end cards measured 2 to 8 s.


def still_spans(change, area) -> list[tuple[float, float]]:
    """Where the picture stands still, as (start, end) seconds, from each pair of frames 1/STILL_RATE s apart: how much
    its most changed block changes and what share of the frame changes. A change breaks a still stretch when it changes
    NEW_PICTURE of the frame or more (a cut, a new card) or when SUSTAINED pairs in a row change (movement); a few
    changes in a small part of the frame, such as a label swapped on a card, do not."""
    moving = [c >= MOVES for c in change]
    breaks, k = [False] * len(moving), 0
    while k < len(moving):
        if not moving[k]:
            k += 1
            continue
        j = k
        while j < len(moving) and moving[j]:
            j += 1
        for i in range(k, j):
            breaks[i] = j - k >= SUSTAINED or area[i] >= NEW_PICTURE
        k = j
    out, start = [], None
    for i, b in enumerate([*breaks, True]):
        if not b and start is None:
            start = i
        elif b and start is not None:
            out.append((start / STILL_RATE, i / STILL_RATE))
            start = None
    return out


def still_mask(rec: dict | None, r: dict, h: int, w: int) -> np.ndarray:
    """The part of a (h, w) frame the still check leaves out, where captions change while the picture stands still:
    the caption bands a render drew, 2% wider each way, or, for the agent's own caption_file (drawn anywhere) and a
    file with no captions framx drew, everywhere OCR read a caption line in the whole video. Never frame by frame: a
    caption OCR missed for a moment would read as movement."""
    m = np.zeros((h, w), bool)
    if (bands := caption_bands(rec)) and list(bands[0]) != [0.0, 1.0]:
        for top, bottom in bands:
            m[max(0, int((top - 0.02) * h)):min(h, int(np.ceil((bottom + 0.02) * h))), :] = True
        return m
    for left, top, right, bottom in r.get("caption_boxes") or []:
        m[max(0, int((top - 0.01) * h)):min(h, int(np.ceil((bottom + 0.01) * h))),
          max(0, int((left - 0.01) * w)):min(w, int(np.ceil((right + 0.01) * w)))] = True
    return m


def still_picture(video: Path, rec: dict | None, r: dict, cancel=None) -> tuple[list[dict], list[str]]:
    """(problems, measurements): where nothing in the frame but the captions changes. A still stretch of STILL_NOTE s
    is measured; one of STILL_LONG s that is over half the video is a problem: a voice over one unchanging card."""
    p = probe(video, cancel=cancel)
    if not p["width"] or not p["duration"]:
        return [], []
    h = max(4, round(p["height"] * STILL_WIDTH / p["width"] / 2) * 2)
    proc = capture([ffmpeg(), "-v", "error", "-i", str(video), "-an", "-vf",
                           f"fps={STILL_RATE},scale={STILL_WIDTH}:{h},format=gray", "-f", "rawvideo", "-"],
                          cancel=cancel)
    if proc.returncode:
        detail = proc.stderr.decode("utf-8", "replace").strip()[-300:] or f"exit {proc.returncode}"
        raise RuntimeError(f"ffmpeg still-picture check failed (exit {proc.returncode}): {detail}")
    raw = proc.stdout
    size = h * STILL_WIDTH
    frames = np.frombuffer(raw[:len(raw) // size * size], np.uint8).reshape(-1, h, STILL_WIDTH).astype(np.int16)
    keep = ~still_mask(rec, r, h, STILL_WIDTH)
    if len(frames) < 2 or keep.mean() < 0.2:
        return [], []
    d = np.abs(np.diff(frames, axis=0))
    bh, bw, change = h // 4, STILL_WIDTH // 4, np.zeros(len(d))
    for i in range(4):
        for j in range(4):
            k = keep[i * bh:(i + 1) * bh, j * bw:(j + 1) * bw]
            if k.mean() >= 0.2:  # a block mostly under the captions says little
                change = np.maximum(change, d[:, i * bh:(i + 1) * bh, j * bw:(j + 1) * bw][:, k].mean(axis=1))
    area = (d[:, keep] > 12).mean(axis=1)
    spans = [(a, b) for a, b in still_spans(change, area) if b - a >= STILL_NOTE]
    if not spans:
        return [], []
    dur = p["duration"]
    a, b = max(spans, key=lambda s: s[1] - s[0])
    details = [f"picture still (nothing but the captions changes) for {STILL_NOTE:g} s or more at "
               + ", ".join(f"{s:.1f}-{e:.1f}" for s, e in spans[:8]) + f" s, the longest {b - a:.1f} s of {dur:.1f} s"]
    if b - a < STILL_LONG or b - a <= dur / 2:
        return [], details
    return [finding("Picture stands still",
                    f"the picture stands still for {b - a:.1f} s of the {dur:.1f} s ({a:.1f}-{b:.1f} s): nothing in the "
                    "frame changes but the captions, so a viewer has nothing to watch. Give the voice something that "
                    'moves with it: a waveform overlay ({"waveform": "voices", "box": [x, y, width, height]}, clear of the '
                    "captions), a new card or picture for each part of what is said, or pictures or footage under the "
                    "voice that you find or make; or tell the user why the picture stays still", a, b, kind="still_picture")], details


# --- the picture: the frames framx rendered, the transparency it drew, and what a viewer may trip over ---

SCAN_WIDTH = 160    # pixels across of the small frames the picture checks measure, every frame of the video
FLAT_SHARE = 0.995  # share of a frame within FLAT_LEVELS of its median colour that makes it a single colour: all but
# a speck, so a plain picture with a small moving square (0.7% of the frame) or a slide with a line of text is not one
FLAT_LEVELS = 8     # 8-bit levels from the median colour that still count as that colour
BLANK = 0.5         # s of a single colour, with no colour clip, title card or fade to explain it, worth a word
JUMP_SPAN = 0.5     # s either side of a cut whose frames are compared, past any transition
JUMP_LUMA = 0.2     # change in mean luma (black 0, white 1) across a cut worth a word
JUMP_TINT = 0.05    # change in mean colour offset (Cb and Cr, shares of the colour range) across a cut worth a word
FLICKER = 4         # 8-bit levels the mean luma moves from frame to frame, up and down in turn, that make flicker
FLICKER_RUN = 8     # such changes in a row that make a flickering stretch
LOW_CONTRAST = 3.0  # WCAG contrast below which even large text is hard to read
AI_TEXT_RATE = 2    # frames a second OCR reads inside AI-generated clips
SEEN_TWICE = 2      # reads of a line it takes to list it as text in an AI-generated picture: one read may be a texture
KEYS = re.compile(r"key|alphamerge|maskedmerge|alphaextract")  # filters that make part of a picture transparent
# Where an overlay's picture is transparent, an adopted change must leave the picture under it: compared in blocks of
# 4x4 pixels with the render drawn again, after the rest of the picture is matched to it (so a grade passes), the part
# is drawn opaque when OPAQUE_SHARE of its blocks differ by more than OPAQUE_LEVELS and it differs on average
# OPAQUE_RATIO times as much as the rest of the picture does.
OPAQUE_LEVELS = 12
OPAQUE_SHARE = 0.5
OPAQUE_RATIO = 3.0
# why a render's timeline may not draw again: a file gone, or a record an older framx wrote; then it is said, not checked
UNDRAWN = (OSError, RuntimeError, ValueError, KeyError, TypeError)


def scan_size(p: dict) -> tuple[int, int]:
    """(width, height) of the small frames: SCAN_WIDTH across, a height divisible by 4 for 4x4 blocks and colour."""
    return SCAN_WIDTH, max(4, round(p["height"] * SCAN_WIDTH / p["width"] / 4) * 4)


def planes(raw: bytes, w: int, h: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The y, u and v planes of one yuv420p frame."""
    a = np.frombuffer(raw, np.uint8)
    return (a[:w * h].reshape(h, w), a[w * h:w * h * 5 // 4].reshape(h // 2, w // 2),
            a[w * h * 5 // 4:w * h * 3 // 2].reshape(h // 2, w // 2))


def scan(video: Path, size: tuple[int, int], keep: np.ndarray, picks=(), cancel=None) -> dict:
    """Every frame the file holds, in one decode: each one's time and, measured small (size) over the part `keep`
    leaves clear of the captions, its exposure (motion.exposure), the share of it at its median colour and that
    colour; and the frames numbered in `picks` at full size, as (y, u, v) planes."""
    from .motion import exposure
    w, h = size
    p = probe(video, cancel=cancel)
    full_w, full_h = p["width"], p["height"]
    picks = sorted(set(picks))
    chosen = added([f"eq(n,{k})" for k in picks])
    graph = (f"[0:v:0]showinfo=checksum=0,split=2[a][b];[a]scale={w}:{h}:flags=area:out_range=tv,format=yuv420p[s];"
             + (f"[b]select='{chosen}',scale=out_range=tv,format=yuv420p[k]" if picks else "[b]nullsink"))
    keep_uv = keep.reshape(h // 2, 2, w // 2, 2).all(axis=(1, 3))
    stats, held = [], []

    def measure(chunk):
        a = np.frombuffer(b"".join(chunk), np.uint8).reshape(len(chunk), -1)
        y = a[:, :w * h].reshape(-1, h, w)[:, keep]
        u = a[:, w * h:w * h * 5 // 4].reshape(-1, h // 2, w // 2)[:, keep_uv]
        v = a[:, w * h * 5 // 4:].reshape(-1, h // 2, w // 2)[:, keep_uv]
        mid = [np.median(x, axis=1, keepdims=True) for x in (y, u, v)]
        near = lambda x, m: np.abs(x.astype(np.int16) - m) <= FLAT_LEVELS
        flat = np.minimum(near(y, mid[0]).mean(axis=1), (near(u, mid[1]) & near(v, mid[2])).mean(axis=1))
        for k in range(len(chunk)):
            stats.append((*exposure(y[k], u[k], v[k]), flat[k], *(float(m[k, 0]) for m in mid)))

    out, into = os.pipe() if picks else (None, None)
    with tempfile.TemporaryFile() as errors:
        try:
            proc = subprocess.Popen([ffmpeg(), "-nostdin", "-nostats", "-v", "info", "-i", str(video), "-filter_complex", graph,
                                     "-map", "[s]", "-fps_mode", "passthrough", "-f", "rawvideo", "pipe:1",
                                     *(["-map", "[k]", "-fps_mode", "passthrough", "-f", "rawvideo", f"pipe:{into}"] if picks else [])],
                                    stdout=subprocess.PIPE, stderr=errors, pass_fds=(into,) if picks else (),
                                    start_new_session=True)
        finally:
            if into is not None:
                os.close(into)

        def drain():
            size_full = full_w * full_h * 3 // 2
            with os.fdopen(out, "rb") as f:
                while len(b := f.read(size_full)) == size_full:
                    held.append(planes(b, full_w, full_h))
        reader = threading.Thread(target=drain, daemon=True) if picks else None
        if reader:
            reader.start()
        frame, chunk = w * h * 3 // 2, []
        try:
            while len(b := proc.stdout.read(frame)) == frame:
                chunk.append(b)
                if len(chunk) == 128:
                    check_cancel(cancel)
                    measure(chunk)
                    chunk = []
            if chunk:
                measure(chunk)
        except BaseException:
            proc.kill()
            raise
        finally:
            proc.stdout.close()
            proc.wait()
            if reader:
                reader.join()
        errors.seek(0)
        log = errors.read().decode("utf-8", "replace")
    if proc.returncode or not stats:
        detail = "\n".join(x for x in log.splitlines() if "showinfo" not in x).strip()[-300:]
        raise RuntimeError(f"ffmpeg could not decode the picture of {video.name} to check it: {detail}")
    a = np.array(stats)
    times = [float(x) for x in re.findall(r"n:\s*\d+ pts:\s*\S+ pts_time:\s*(-?[0-9.]+)", log)]
    if len(times) != len(a):  # a frame without a time: count them at the probed rate
        times = list(np.arange(len(a)) / (p["fps"] or 30))
    return {"times": np.array(times), "luma": a[:, 0], "black": a[:, 1], "white": a[:, 2], "cb": a[:, 3], "cr": a[:, 4],
            "flat": a[:, 5], "colour": a[:, 6:9], "picks": dict(zip(picks, held))}


def missing_frames(n: dict, times: np.ndarray) -> tuple[dict | None, str | None]:
    """(problem, measurement): frames the render made that the file no longer has, and where they went missing; or
    frames it has that the render did not make."""
    fps, want, got = timeline.rate(n), n["frames"], len(times)
    if got > want:
        return None, f"frames: the file has {got} frames where framx rendered {want}: some frames repeat"
    if got == want:
        return None, None
    step, end = float(1 / fps), float(want / fps)
    gaps = ([(0.0, float(times[0]))] if times[0] > step / 2 else []) \
        + [(float(a) + step, float(b)) for a, b in zip(times[:-1], times[1:]) if b - a > 1.5 * step] \
        + ([(float(times[-1]) + step, end)] if end - (times[-1] + step) > step / 2 else [])
    if gaps:
        where = "missing at " + ", ".join(f"{a:.2f}-{b:.2f} s" for a, b in gaps[:6])
        at, stop = gaps[0][0], gaps[-1][1]
    else:
        where = f"dropped throughout: it plays {got / end:.3g} frames a second where the render made {float(fps):g}"
        at, stop = 0.0, end
    return finding("Frames missing", f"frames are missing: the file has {got} of the {want} frames framx rendered, {where}. "
                   "The change made to it after the render dropped them, so the edit ends early or jumps: make that change in "
                   "the timeline and render again, or redo it keeping every frame", at, stop, kind="frames_missing"), None


def ranges(frames, gap: int = 12) -> list[tuple[int, int]]:
    """The frames as [start, end) runs, one run while they are fewer than `gap` frames apart."""
    out = []
    for f in sorted(set(frames)):
        if out and f - out[-1][1] < gap:
            out[-1][1] = f + 1
        else:
            out.append([f, f + 1])
    return [(a, b) for a, b in out]


def drawn_again(rec: dict, tl: dict, frames, size: tuple[int, int], cancel=None) -> dict:
    """Output frames of the timeline `tl`, the request of a render's record or a change of it, drawn again through framx's
    lossless range preview: {frame: (y, u, v)} at full size."""
    from .render import render_timeline
    w, h = size
    got = {}
    with tempfile.TemporaryDirectory() as tmp:
        for i, (a, b) in enumerate(ranges(frames)):
            out = Path(tmp) / f"{i}.mov"
            render_timeline(tl, out, use_defaults=False, preview_frames=[a, b], reuse_from=(None, rec), cancel=cancel)
            want = [f for f in sorted(set(frames)) if a <= f < b]
            r = capture([ffmpeg(), "-v", "error", "-i", str(out), "-vf",
                         "select='" + added([f"eq(n,{f - a})" for f in want]) + "',format=yuv420p",
                         "-fps_mode", "passthrough", "-f", "rawvideo", "-"], cancel=cancel)
            if r.returncode:
                raise RuntimeError(f"ffmpeg could not read a preview: {r.stderr.decode('utf-8', 'replace').strip()[-300:]}")
            one = w * h * 3 // 2
            for j, f in enumerate(want[:len(r.stdout) // one]):
                got[f] = planes(r.stdout[j * one:(j + 1) * one], w, h)
    return got


def shown_in(n: dict, rec: dict) -> list[tuple]:
    """(start, end, text) of every line framx drew: captions, text overlays, title cards, subtitles, the caption file."""
    own = n.get("caption_file") or {}
    lines = [tuple(x) for x in rec.get("cues") or []] + [tuple(x) for x in n.get("subtitles") or []] \
        + [tuple(x) for x in (own.get("captions") or []) + (own.get("other") or [])] \
        + [(o["start"], o["end"], o["text"]) for o in n["overlays"] if o["kind"] == "text"]
    return lines + [(s, e, " ".join(c["title"])) for c, (s, e) in zip(n["video"], timeline.times(n)) if c["kind"] == "title"]


def colour_name(y: float, u: float, v: float) -> str:
    if abs(u - 128) <= 6 and abs(v - 128) <= 6:
        if y <= 24:
            return "black"
        if y >= 228:
            return "white"
        return "grey"
    r, g, b = (int(round(255 * c)) for c in rgb_of(np.array(y), np.array(u), np.array(v)))
    return f"#{r:02X}{g:02X}{b:02X}"


def rgb_of(y, u, v) -> np.ndarray:
    """sRGB from 0 to 1 of 8-bit video-level BT.709 values (arrays of one shape)."""
    y, u, v = (np.asarray(y, float) - 16) / 219, (np.asarray(u, float) - 128) / 224, (np.asarray(v, float) - 128) / 224
    return np.clip(np.stack([y + 1.5748 * v, y - 0.1873 * u - 0.4681 * v, y + 1.8556 * u], -1), 0, 1)


def luminance(rgb) -> np.ndarray:
    """WCAG relative luminance of sRGB values from 0 to 1."""
    rgb = np.asarray(rgb, float)
    return np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4) @ np.array([0.2126, 0.7152, 0.0722])


# Gate: a transparent part of an overlay drawn opaque by a change made after the render.

def alpha_samples(n: dict) -> dict:
    """{overlay: three output frames} for each picture overlay with transparency: after it starts, its middle and
    before it ends."""
    out = {}
    for k, o in enumerate(n["overlays"]):
        a, b = timeline.overlay_frames(o, timeline.rate(n))
        b = min(b, n["frames"])
        if o["kind"] == "media" and o.get("alpha") and b > a:
            edge = max(1, (b - a) // 10)
            out[k] = sorted({min(a + edge, b - 1), (a + b) // 2, max(a, b - 1 - edge)})
    return out


def mask_timeline(n: dict, req: dict, k: int) -> dict:
    """Overlay k alone over black and made opaque, in the place and size the render gives it after its own filters:
    mid grey where its picture is transparent, white where it is not."""
    o = dict(req["overlays"][k])
    # 8-bit grey before the levels: ProRes 4444 decodes with 12-bit alpha, where 255 and 128 would draw near black
    o.update(filters=",".join(x for x in (o.get("filters"), "alphaextract,format=gray", "lutyuv=y='if(gt(val,0),255,128)'") if x),
             opacity=1, fade=0, blend="normal", mute=True)
    w, h = n["size"]
    return {"size": f"{w}x{h}", "fps": n["fps"], "captions": False, "overlays": [o],
            "video": [{"color": "#000000", "duration": float(Fraction(n["frames"]) / timeline.rate(n))}]}


def blocks(planes_: tuple, f: int = 4) -> np.ndarray:
    """A frame's (y, u, v) as the means of f x f blocks: (rows, columns, 3)."""
    y, u, v = planes_
    hh, ww, g = y.shape[0] // f, y.shape[1] // f, f // 2
    return np.stack([y[:hh * f, :ww * f].reshape(hh, f, ww, f).mean(axis=(1, 3)),
                     u[:hh * g, :ww * g].reshape(hh, g, ww, g).mean(axis=(1, 3)),
                     v[:hh * g, :ww * g].reshape(hh, g, ww, g).mean(axis=(1, 3))], -1)


def opaque_difference(shown: tuple, under: tuple, mask: np.ndarray, band=None, f: int = 4):
    """How the file's frame (shown) differs from the render drawn again (under) where the overlay's picture is
    transparent (mid grey in the mask frame) and in the rest of the picture (black there), after the rest is matched
    to the render: (share of the transparent part's blocks beyond OPAQUE_LEVELS, its mean difference, the rest's
    mean difference, the median colour the file shows there), or None when either part is too small to tell."""
    hh, ww = mask.shape[0] // f, mask.shape[1] // f
    whole = lambda m: m[:hh * f, :ww * f].reshape(hh, f, ww, f).all(axis=(1, 3)).astype(np.uint8)
    inner = lambda m: cv2.erode(m, np.ones((3, 3), np.uint8)).astype(bool)
    clear, rest = inner(whole((mask > 60) & (mask < 190))), inner(whole(mask < 40))
    if band:  # the caption band: captions are drawn from the sources' transcripts, which may have changed since
        clear[int(band[0] * hh):int(np.ceil(band[1] * hh))] = False
        rest[int(band[0] * hh):int(np.ceil(band[1] * hh))] = False
    if clear.sum() < 16 or rest.sum() < 64:
        return None
    a, b = blocks(shown, f), blocks(under, f)
    fit = lambda m: np.c_[b[m], np.ones(int(m.sum()))]
    mapping = np.linalg.lstsq(fit(rest), a[rest], rcond=None)[0]
    err = np.abs(a[rest] - fit(rest) @ mapping).max(axis=1)
    ok = err <= max(3 * float(np.median(err)), 2.0)  # a change of its own somewhere in the picture does not skew the match
    if ok.sum() >= 64:
        mapping = np.linalg.lstsq(fit(rest)[ok], a[rest][ok], rcond=None)[0]
    off = lambda m: np.abs(a[m] - fit(m) @ mapping).max(axis=1)
    there, elsewhere = off(clear), off(rest)
    return float((there > OPAQUE_LEVELS).mean()), float(there.mean()), float(elsewhere.mean()), np.median(a[clear], axis=0)


def changed_since(n: dict, rendered_at: float) -> str | None:
    """A file the timeline draws that is gone or changed since the render, by name: drawn again, it would differ. A
    numbered sequence goes by its pattern's name, and is gone or changed when any of its frames is."""
    from . import grade
    for clip in n["video"]:
        if stored := clip.get("lut"):
            path = clip["look"]["lut"]
            try:
                if grade.inspect(path) != stored:
                    return Path(path).name
            except ValueError:
                return Path(path).name
    drawn = {}  # each file, or sequence of frames, once: its name and its files
    for f in [c.get("sequence") or c.get("source") or c.get("image") for c in n["video"]] \
            + [c.get("background") for c in n["video"]] + [o.get("sequence") or o.get("path") for o in n["overlays"]] \
            + [(n.get("caption_file") or {}).get("path")]:
        if isinstance(f, dict):
            drawn.setdefault((f["pattern"], f["start_number"], f["count"]),
                             (Path(f["pattern"]).name, map(partial(sequence.frame_path, f), range(f["count"]))))
        elif f and isinstance(f, str) and not f.startswith("#") and f != "blur":
            drawn.setdefault(f, (Path(f).name, [Path(f)]))
    for name, files in drawn.values():
        for path in files:
            try:
                if path.stat().st_mtime > rendered_at:
                    return name
            except OSError:
                return name
    return None


def transparency(n: dict, rec: dict, samples: dict, shown: dict, cancel=None) -> tuple[list[dict], list[str]]:
    """(problems, measurements): each picture overlay with transparency compared, in its sample frames, with the
    render drawn again; a change made after the render that fills its transparent parts is a problem."""
    req, size, fps = rec["request"], n["size"], timeline.rate(n)
    if n["filters"]:  # they may move the picture, and the overlay's place with it
        return [], ["transparency: not compared with the render, since the timeline's filters apply to the whole picture"]
    if gone := changed_since(n, rec.get("rendered_at") or 0.0):
        return [], [f"transparency: not compared with the render, since {gone} changed after it"]
    band = rec.get("caption_box") if rec.get("caption_box") != [0.0, 1.0] else None
    try:
        under = drawn_again(rec, req, [f for fs in samples.values() for f in fs], size, cancel)
    except UNDRAWN as e:
        return [], [f"transparency: not compared with the render, which could not be drawn again: {str(e)[:200]}"]
    problems, lines = [], []
    for k, frames in samples.items():
        o = n["overlays"][k]
        name = Path(o["path"]).name
        try:
            mask = drawn_again(rec, mask_timeline(n, req, k), frames, size, cancel)
        except UNDRAWN as e:
            lines.append(f"transparency: overlay {k + 1} ({name}) not compared: {str(e)[:200]}")
            continue
        got = [(f, d) for f in frames if f in shown and f in under and f in mask
               and (d := opaque_difference(shown[f], under[f], mask[f][0], band)) is not None]
        if not got:
            continue
        bad = [(f, d) for f, d in got if d[0] >= OPAQUE_SHARE and d[1] >= OPAQUE_RATIO * max(d[2], 1.0)]
        there, elsewhere = max(d[1] for _, d in got), max(d[2] for _, d in got)
        lines.append(f"transparency: overlay {k + 1} ({name}) compared with the render in {len(got)} frames: where it is "
                     f"transparent the file differs by up to {there:.1f} levels, elsewhere by up to {elsewhere:.1f}")
        if bad:
            at = ", ".join(f"{float(f / fps):.2f}" for f, _ in bad)
            problems.append(finding("Transparent region drawn opaque",
                                    f"overlay {k + 1} ({name}) is drawn opaque where its picture is transparent: at {at} s "
                                    f"the file shows {colour_name(*bad[0][1][3])} there, where the render shows the picture "
                                    "under the overlay. The change made to the file after the render lost the overlay's "
                                    "transparency: make that change in the timeline and render again, or redo it keeping "
                                    "the overlay's alpha", o["start"], o["end"], kind="transparency_lost"))
    return problems, lines


# Measurements: reported with where they are, never a reason to hold the video back.

def blank_spans(s: dict, n: dict | None) -> list[str]:
    """Stretches of BLANK s or more where the picture is one colour, with no colour clip, title card or fade there."""
    times = s["times"]
    explained = np.zeros(len(times), bool)
    if n:
        fps = float(timeline.rate(n))
        spans = [(a, b) for c, (a, b) in zip(n["video"], timeline.times(n)) if c["kind"] in ("color", "title")]
        spans += [(0.0, n["fade_in"]), (n["duration"] - n["fade_out"], n["duration"])]
        spans += [(c["start"] / fps, (c["start"] + c["transition"]["frames"]) / fps) for c in n["video"]
                  if c["transition"] and c["transition"]["type"] in ("fadeblack", "fadewhite")]
        for a, b in spans:
            explained |= (times >= a - 1e-6) & (times < b - 1e-6)
    blank = (s["flat"] >= FLAT_SHARE) & ~explained
    step = float(np.median(np.diff(times))) if len(times) > 1 else 1 / 30
    out, k = [], 0
    while k < len(times):
        if not blank[k]:
            k += 1
            continue
        j = k + 1
        while j < len(times) and blank[j] and np.abs(s["colour"][j] - s["colour"][k]).max() <= FLAT_LEVELS:
            j += 1
        a, b = float(times[k]), float(times[j - 1]) + step
        if b - a >= BLANK:
            out.append(f"{colour_name(*s['colour'][k])} for {b - a:.1f} s at {a:.2f}-{b:.2f} s")
        k = j
    return out


def cut_windows(n: dict | None, r: dict, duration: float) -> list[tuple[float, float, float, float, float]]:
    """(cut, before from, before to, after from, after to) in seconds, for each cut between two pictures: the
    timeline's joins between clips of footage or stills, past any transition, or the cuts seen in a file framx did not
    render."""
    if not n:
        cuts = [0.0, *(r.get("cuts") or []), duration]
        return [(t, max(cuts[i - 1], t - JUMP_SPAN), t - 0.05, t + 0.05, min(cuts[i + 1], t + JUMP_SPAN))
                for i, t in enumerate(cuts) if 0 < i < len(cuts) - 1]
    fps, span, out = float(timeline.rate(n)), round(JUMP_SPAN * float(timeline.rate(n))), []
    pictures = ("clip", "freeze", "image", "sequence")
    for k in range(1, len(n["video"])):
        a, b = n["video"][k - 1], n["video"][k]
        if k in timeline.seamless(n) or a["kind"] not in pictures or b["kind"] not in pictures:
            continue
        joined = b["transition"]["frames"] if b["transition"] else 0
        settled = a["start"] + (a["transition"]["frames"] if a["transition"] else 0)
        before, after = max(settled, b["start"] - span), min(b["start"] + b["frames"], b["start"] + joined + span)
        if b["start"] > before and after > b["start"] + joined:
            out.append(((b["start"] + joined / 2) / fps, before / fps, b["start"] / fps, (b["start"] + joined) / fps, after / fps))
    return out


def exposure_jumps(s: dict, n: dict | None, r: dict) -> list[str]:
    """Cuts across which the exposure or the tint of the picture jumps (motion.exposure, frames averaged each side)."""
    t, out = s["times"], []
    for cut, a0, a1, b0, b1 in cut_windows(n, r, float(t[-1]) if len(t) else 0.0):
        before, after = (t >= a0) & (t < a1), (t >= b0) & (t < b1)
        if not before.any() or not after.any():
            continue
        luma = [float(s["luma"][m].mean()) for m in (before, after)]
        cb, cr = (float(s[x][after].mean() - s[x][before].mean()) for x in ("cb", "cr"))
        said = []
        if abs(luma[1] - luma[0]) >= JUMP_LUMA:
            said.append(f"{'brighter' if luma[1] > luma[0] else 'darker'}, mean luma {luma[0]:.2f} to {luma[1]:.2f}")
        if math.hypot(cb, cr) >= JUMP_TINT:
            said.append(("bluer" if cb > 0 else "yellower") if abs(cb) >= abs(cr) else ("redder" if cr > 0 else "greener"))
            said[-1] += f" by {math.hypot(cb, cr):.2f}"
        if said:
            out.append(f"{cut:.2f} s ({a0:.2f}-{b1:.2f} s): {' and '.join(said)}")
    return out


def flicker_spans(s: dict) -> list[str]:
    """Stretches where the mean luma moves FLICKER levels or more up and down in turn, frame after frame."""
    t, d = s["times"], np.diff(s["luma"] * 219)
    big, out, start = np.abs(d) >= FLICKER, [], None
    step = float(np.median(np.diff(t))) if len(t) > 1 else 1 / 30
    for i in range(len(d) + 1):
        if i < len(d) and big[i] and start is not None and np.sign(d[i]) == -np.sign(d[i - 1]):
            continue
        if start is not None and i - start >= FLICKER_RUN:
            out.append(f"{float(t[start]):.2f}-{float(t[i]) + step:.2f} s ({i - start} changes of "
                       f"{float(np.abs(d[start:i]).mean()):.0f} levels on average)")
        start = i if i < len(d) and big[i] else None
    return out


def text_samples(n: dict) -> dict:
    """{overlay: its middle frame} for each text overlay drawn without a box of its own."""
    out = {}
    for k, o in enumerate(n["overlays"]):
        a, b = timeline.overlay_frames(o, timeline.rate(n))
        b = min(b, n["frames"])
        if o["kind"] == "text" and o["text"] and not o["background"] and o["opacity"] > 0 and b > a:
            out[k] = (a + b) // 2
    return out


def text_contrast(o: dict, n: dict, band, shown: tuple, under: tuple) -> float | None:
    """The WCAG contrast of text overlay `o` against the picture under it, from the same frame drawn without the
    text: over the worst tenth of the picture around the letters, each point counting the better of the text's colour
    and the black outline framx draws around unboxed text (WCAG counts a narrow border as part of the letter). The
    letters are where the frame differs from that one. None when they cannot be told apart from the picture."""
    from .captioning import text_y, title_rows
    w, h = n["size"]
    size = min(w, h) * o["size"]
    reach = size * (0.8 * len(title_rows(o, n)) + 0.5)
    middle = text_y(o, n, band) * h
    top, bottom = max(0, int(middle - reach)), min(h, int(middle + reach) + 1)
    letters = np.abs(shown[0][top:bottom].astype(np.int16) - under[0][top:bottom]) > 40
    if letters.sum() < 20 or letters.mean() > 0.5:
        return None
    rows, cols = np.nonzero(letters)
    pad = int(size * 0.25)
    r0, r1 = max(0, rows.min() - pad), min(bottom - top, rows.max() + pad + 1)
    c0, c1 = max(0, cols.min() - pad), min(w, cols.max() + pad + 1)
    around = ~cv2.dilate(letters[r0:r1, c0:c1].astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    rows_, cols_ = slice(top + r0, top + r1), slice(c0, c1)
    up = lambda p: p.repeat(2, axis=0).repeat(2, axis=1)[rows_, cols_]
    picture = luminance(rgb_of(under[0][rows_, cols_], up(under[1]), up(under[2]))[around])
    if picture.size < 20:
        return None
    a = o["opacity"]  # partly transparent text, and its outline, show the picture through them
    text = a * float(luminance([int(o["color"][i:i + 2], 16) / 255 for i in (1, 3, 5)])) + (1 - a) * picture
    ratio = lambda x: (np.maximum(x, picture) + 0.05) / (np.minimum(x, picture) + 0.05)
    return float(np.percentile(np.maximum(ratio(text), ratio((1 - a) * picture)), 10))


def contrasts(n: dict, rec: dict, samples: dict, shown: dict, cancel=None) -> str | None:
    """Each text overlay's contrast against the picture under it, those below LOW_CONTRAST marked."""
    req = rec["request"]
    quiet = {**req, "overlays": [{**o, "opacity": 0} if o.get("text") else o for o in req.get("overlays") or []]}
    try:
        under = drawn_again(rec, quiet, samples.values(), n["size"], cancel)
    except UNDRAWN as e:
        return f"text contrast: not measured, the frames could not be drawn again without the text: {str(e)[:200]}"
    band = rec.get("caption_box") if rec.get("caption_box") != [0.0, 1.0] else None
    said = []
    for k, f in samples.items():
        o = n["overlays"][k]
        c = text_contrast(o, n, band, shown[f], under[f]) if f in shown and f in under else None
        if c is not None:
            name = o["text"] if len(o["text"]) <= 30 else o["text"][:28] + "..."
            said.append(f"'{name}' {c:.1f}:1 at {o['start']:.2f}-{o['end']:.2f} s"
                        + (", too low: give it a background, or a colour further from the picture's" if c < LOW_CONTRAST else ""))
    return ("text contrast (WCAG, the letters with their black outline against the worst tenth of the picture around "
            "them); below 3:1 even large text is hard to read: " + "; ".join(said)) if said else None


def ai_text(video: Path, rec: dict, lang: str, cancel=None) -> str | None:
    """Lines OCR reads inside the clips and overlays whose .made.json says AI-generated, other than framx's own text:
    generated pictures often letter signs and labels with misspelt or made-up words."""
    from .generate import ai, made
    n = rec["timeline"]
    spans = [(s, e, Path(c.get("source") or c.get("image")).name) for c, (s, e) in zip(n["video"], timeline.times(n))
             if (c.get("source") or c.get("image")) and ai(made(c.get("source") or c.get("image")))]
    spans += [(o["start"], o["end"], Path(o["path"]).name) for o in n["overlays"] if o["kind"] == "media" and ai(made(o["path"]))]
    if not spans:
        return None
    drawn = shown_in(n, rec)
    seen = {}
    for s, e, name in spans:
        for i, lines in enumerate(ocr_lines(video, lang, 0.0, cancel, start=s, length=e - s, rate=AI_TEXT_RATE)):
            t = s + i / AI_TEXT_RATE
            ours = {x for a, b, text in drawn if a - 0.2 <= t <= b + 0.2 for x in tokens(text)}
            for line in lines:
                got = tokens(line["text"])
                if line["conf"] >= 0.5 and got and len(set(got) & ours) < 0.6 * len(set(got)):
                    seen.setdefault((" ".join(got), name), []).append((t, line["text"]))
    said = [f"'{reads[0][1]}' at {reads[0][0]:.2f}-{reads[-1][0] + 1 / AI_TEXT_RATE:.2f} s in {name}"
            for (_, name), reads in seen.items() if len(reads) >= SEEN_TWICE]
    return ("text in AI-generated pictures, for review (generated lettering is often misspelt or made up): "
            + "; ".join(said[:8])) if said else None


def first_picture(o: dict, cancel=None) -> np.ndarray | None:
    """The first picture an overlay shows, as rgb at most 320 pixels across."""
    seq = o.get("sequence")
    path = str(sequence.frame_path(seq, sequence.boundary(seq, o["in"]))) if seq else o["path"]
    p = probe(path, cancel=cancel)
    if not p["width"]:
        return None
    w = min(320, p["width"]) // 2 * 2
    h = max(2, round(p["height"] * w / p["width"] / 2) * 2)
    args, frame = (video_input(path, p), "null") if o["still"] or seq else held_frame(path, o["in"], p)
    r = capture([ffmpeg(), "-v", "error", *args, "-frames:v", "1",
                 "-vf", f"{frame},scale={w}:{h}:flags=area,format=rgb24", "-f", "rawvideo", "-"], cancel=cancel)
    return np.frombuffer(r.stdout, np.uint8).reshape(h, w, 3) if not r.returncode and len(r.stdout) == w * h * 3 else None


def flat_border(pic: np.ndarray) -> str | None:
    """The colour of a picture's border when the border is one flat colour around a picture that is not: a graphic
    on a plain ground, as one saved without its transparency looks."""
    h, w, _ = pic.shape
    e = max(2, round(0.03 * min(h, w)))
    ring = np.concatenate([pic[:e].reshape(-1, 3), pic[-e:].reshape(-1, 3), pic[e:-e, :e].reshape(-1, 3),
                           pic[e:-e, -e:].reshape(-1, 3)]).astype(np.int16)
    ground = np.median(ring, axis=0)
    if (np.abs(ring - ground).max(axis=1) <= 12).mean() < 0.97:
        return None
    inner = pic[e:-e, e:-e].reshape(-1, 3).astype(np.int16)
    if (np.abs(inner - ground).max(axis=1) > 24).mean() < 0.05:
        return None  # a plain picture, not a graphic on a ground
    r, g, b = (int(x) for x in ground)
    if max(r, g, b) - min(r, g, b) <= 12:
        return "black" if max(r, g, b) <= 24 else "white" if min(r, g, b) >= 232 else "grey"
    return f"#{r:02X}{g:02X}{b:02X}"


def flat_grounds(n: dict, cancel=None) -> str | None:
    """Opaque picture overlays, drawn plainly with no key filter, whose picture sits on a flat ground: their
    transparency may have been lost when they were saved."""
    said = []
    for k, o in enumerate(n["overlays"]):
        if (o["kind"] != "media" or o.get("alpha") or o["blend"] != "normal" or o["fit"] in ("pad", "blur")
                or KEYS.search(o["filters"] or "")):
            continue
        pic = first_picture(o, cancel)
        ground = flat_border(pic) if pic is not None else None
        if ground:
            said.append(f"overlay {k + 1} ({Path(o['path']).name}) at {o['start']:.2f}-{o['end']:.2f} s sits on a flat "
                        f"{ground} ground")
    return ("opaque overlay with a flat border, no blend and no key: " + "; ".join(said) + ". If that ground was meant to "
            "be transparent, the picture lost its alpha: use a PNG with transparency, ProRes 4444 or WebM with alpha, set "
            "blend, or key the colour out with filters") if said else None


def picture_checks(video: Path, rec: dict | None, r: dict, cancel=None) -> tuple[list[dict], list[str]]:
    """(problems, measurements) of the picture, from one decode of every frame. Problems only on the evidence of the
    render's record: frames it made that the file lacks, and an overlay's transparent parts that a change made after
    the render drew opaque. Measured, with where: stretches of a single colour, exposure and tint jumps at cuts,
    flicker, the contrast of text overlays, text inside AI-generated pictures, and opaque overlays on a flat ground."""
    p = probe(video, cancel=cancel)
    if not p["width"] or not p["height"]:
        return [], []
    n = (rec or {}).get("timeline")
    size = scan_size(p)
    keep = ~still_mask(rec, r, size[1], size[0])
    if keep.mean() < 0.2:
        keep[:] = True
    alpha = alpha_samples(n) if n and rec.get("outside") and rec.get("request") else {}
    texts = text_samples(n) if n and rec.get("request") else {}
    s = scan(video, size, keep, [f for fs in alpha.values() for f in fs] + list(texts.values()), cancel)
    problems, lines = [], []
    aligned = True
    if n:
        gap, extra = missing_frames(n, s["times"])
        problems += [gap] if gap else []
        lines += [extra] if extra else []
        aligned = not gap and not extra  # the frames picked by number are the render's own
    if alpha and aligned:
        check_cancel(cancel)
        found, said = transparency(n, rec, alpha, s["picks"], cancel)
        problems += found
        lines += said
    if blank := blank_spans(s, n):
        lines.append("single colour, with no colour clip, title card or fade there: " + "; ".join(blank[:8]))
    if jumps := exposure_jumps(s, n, r):
        lines.append("exposure jumps at cuts: " + "; ".join(jumps[:8]))
    if flicker := flicker_spans(s):
        lines.append("flicker: the brightness goes up and down frame after frame at " + "; ".join(flicker[:8]))
    if texts and aligned:
        check_cancel(cancel)
        lines += [c] if (c := contrasts(n, rec, texts, s["picks"], cancel)) else []
    if n:
        check_cancel(cancel)
        lines += [t] if (t := ai_text(video, rec, r.get("lang", "en"), cancel)) else []
        lines += [g] if (g := flat_grounds(n, cancel)) else []
    return problems, lines
