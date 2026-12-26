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
check_video adds what the crops, the picture and the sound show (crop_checks, picture_checks, sound_checks) and what the
timeline alone tells (timeline_checks), and saves one report for the app and the agent.
"""
import difflib
import json
import math
import re
import shlex
import subprocess
import tempfile
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from pathlib import Path

import numpy as np

from . import checks, cloud, edit, hide, index, ocr, recognition, records, timeline
from .checks import finding, load_record as _load_record
from .crop_checks import framing
from .index import DECODE, FULL_WIDTH, PROMPTS, SAME, TIGHT
from .media import SR, added, capture, check_cancel, compile_swift, ffmpeg, load_audio, probe
from .ocr import FPS, OCR_LANGUAGES, band_top, caption_boxes, follows, line_band, ocr_events, stacked, variant
from .partial import leave_out
from .picture_checks import picture_problems, still_picture
from .sound_checks import sound_problems, sound_report
from .spoken_words import played_through, silenced_words, speech_of
from .storage import record_path

WINDOW = 0.6    # seconds of slack around a caption when looking for its words
WIDE = 4.0      # how far a caption's words are looked for when they are not where it is shown
LATE = 0.6      # captions shown this far before or after their words, at the median, are out of time
STEP = 3        # frames: ocr_events drops a line up for less than this, so reading every third frame first misses none
READABLE = 0.5  # a caption framx drew for this long, with two words or more, is one the check should read


def asr_words(audio, report, lang: str = "en", cancel=None) -> list[dict]:
    import mlx_whisper
    with index.asr(lambda: report(0.5, "waiting for another video's transcription"), cancel):
        model = index.asr_model(report)
        check_cancel(cancel)
        r = mlx_whisper.transcribe(audio, path_or_hf_repo=model, word_timestamps=True, language=lang,
                                   initial_prompt=PROMPTS.get(lang), **DECODE)
    if all(map(index.guessed, r["segments"])):  # only music or noise
        return []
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


_PRICE = re.compile(r"([$£€]\s*\d+)[kK]\b")
_GROUPED = re.compile(r"(?<![\d.,])\d{1,3}(?:,\d{3})+\b")


def _amount_text(text):
    if "," in text:
        text = _GROUPED.sub(lambda m: m[0].replace(",", ""), text)
    return _PRICE.sub(r"\g<1>000", text) if "K" in text or "k" in text else text


def tokens(text: str) -> list[str]:
    """Count a price once, even if written with a thousands separator. Only money gives K a clear meaning."""
    return ocr.tokens(_amount_text(text))


def _amounts(words):
    """Whisper may split '92,000' into '92' and ',000'. Keep the span of the whole amount."""
    out = []
    for w in words:
        t = _amount_text(w["w"])
        if (out and re.fullmatch(r"(?:,\d{3}|000)[.,?!]?", t) and re.fullmatch(r"[$£€]?\d+", out[-1]["w"])
                and "e" in out[-1] and w["s"] - out[-1]["e"] <= .1):
            prev = out[-1]
            out[-1] = {**prev, "w": prev["w"] + t.lstrip(","), "e": w["e"], "p": min(prev.get("p", 1), w.get("p", 1))}
        else:
            out.append({**w, "w": t} if t != w["w"] else w)
    return out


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
    count = len(words)
    words = _amounts(words)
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
    return {"captions": len(lines), "words": count, "cuts": cut_times, "text": text_issues, "carryover": carry,
            "lag": round(late, 2) if abs(late) >= LATE else None, "lags": len(lags)}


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
    if t.isdecimal() and any(h.isdecimal() for h in words):
        return False  # a one-digit change can be a different amount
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
    got = tokens(re.sub(r"(?<=\d) ,?(?=000\b)", "", heard))
    near = lambda t: len(t) >= 4 and not t.isdecimal() and any(difflib.SequenceMatcher(None, t, h).ratio() >= 0.8 for h in got)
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
    rec = _load_record(record_path(v), v.stat().st_mtime_ns, video=v)
    return _read_captions(v, rec, source, use_cloud, report, cancel)


def _read_captions(v, rec, source, use_cloud, report, cancel):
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
            with index.asr(lambda: report(0.0, "waiting for another video's transcription"), cancel):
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
        frames = ocr.ocr_lines(v, reading, top, cancel, readings=readings, step=step)
        written_frames = frames
        if supplied and written != reading and (spoken_lines or written != "en"):
            written_frames = ocr.ocr_lines(v, written, top, cancel, readings=readings, step=step)
        if supplied and step > 1 and subtitle_readings(written_frames, supplied, top, rec)["unread"]:
            written_frames = ocr.ocr_lines(v, written, top, cancel, readings=readings)  # one clear reading of a line is enough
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
    heard = [(t, w["s"]) for w in _amounts(words) for t in tokens(w["w"])]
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
    enlarged = ocr.recognize(detail, language, readings, cancel)
    return [i for frame, i in zip(enlarged, missing) if not seen(frame, *cues[i])]


def _read_elsewhere(video, cue, top, rec, language, readings, cancel):
    """Whether OCR reads this line a quarter or three quarters into its time. What moves behind it can spoil one frame."""
    start, end, text = cue
    frames = ocr.ocr_lines(video, language, top, cancel, start=start, length=.75 * (end - start), rate=2 / (end - start), readings=readings)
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
    reader = recognition.engine(ocr.ocr_tool(cancel), ocr.languages(language))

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
        # Decoding the audio does not depend on the frame samples or OCR.
        with ThreadPoolExecutor(max_workers=1) as pool:
            audio = pool.submit(sound_problems, video, rec, cancel)
            with tempfile.TemporaryDirectory() as tmp:
                r = capture([ffmpeg(), "-nostdin", "-v", "error", "-xerror", *leave_out(seen, fps), "-i", str(video), "-map", "0:v:0",
                             "-vf", f"select={choose},crop=iw:ih*{1-top:.4f}:0:ih*{top:.4f}",
                             "-fps_mode", "passthrough", "-frames:v", str(len(left)), f"{tmp}/f%05d.png"], cancel=cancel)
                paths = sorted(Path(tmp).glob("f*.png"))
                if r.returncode or len(paths) != len(left):
                    return None
                frames = ocr.recognize(paths, language, readings, cancel)
                unread = [left[k] for k in _unread_rows(paths, frames, [cues[i] for i in left], top, rec, language, readings, cancel)]
            if len(unread) <= 4:
                unread = [i for i in unread if not _read_elsewhere(video, cues[i], top, rec, language, readings, cancel)]
            lines.update(zip(left, frames))
            sound_findings = audio.result()
    else:
        sound_findings = sound_problems(video, rec, cancel)
    movie = rec.get("movie_hash") or _movie_hash(video)
    readings.current.update({recognition.frame_key(reader, movie, sample[i], top): rows for i, rows in lines.items()})
    readings.save()
    problems = [finding("Check this subtitle", f"OCR could not read the written line at {cues[i][0]:g}–{cues[i][1]:g} s. Look at "
                        f"the frame at {float(sample[i] / fps):.2f} s.", cues[i][0], cues[i][1], kind="caption_unread",
                        unread="line")
                for i in unread[:5]] + sound_findings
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


def _without_numbered_row(frame):
    """Adjacent numbered labels on a timeline can be read as speech when just one echoes the narration."""
    cells = [(i, int(m[1]), line["box"]) for i, line in enumerate(frame)
             if line.get("box") and line["conf"] >= .5 and (m := re.match(r"^(\d{1,3})\s+\w", line["text"]))]
    skip = set()
    for i, n, (x, y, w, h) in cells:
        row = [(j, m, u, v) for j, m, (u, a, v, b) in cells if abs(a - y) <= .5 * min(h, b)]
        left = [j for j, m, u, v in row if m == n - 1 and u + v <= x]
        right = [j for j, m, u, _ in row if m == n + 1 and u >= x + w]
        if left and right:
            skip.update([*left, i, *right])
    return [line for i, line in enumerate(frame) if i not in skip] if skip else frame


def without_text_on_screen(frames: list[list[dict]], rec: dict | None) -> list[list[dict]]:
    """Omit whole cards and just the written lines of labels and translations. Concurrent speech stays testable."""
    kept = [_without_numbered_row(frame) for frame in frames]
    if not rec:
        return kept
    n = rec.get("timeline") or {}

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
    if not v.is_file():
        raise FileNotFoundError(f"{video}: no such file")
    version = v.stat().st_mtime_ns
    record = record_path(v)
    rec = _load_record(record, version, video=v)
    if expected_version is not None and str(version) != str(expected_version):
        if not rec and str(expected_version).isdigit() and _load_record(record, int(expected_version)):  # the render the page shows
            from .render import changed_after
            from .review import REPLACED
            raise ValueError("The video changed outside framx after it was rendered. Ask the agent that changed it to adopt "
                             "the change or to render the video again." if changed_after(v) else REPLACED)
        raise ValueError("The video changed before the check started. Open the latest render to check it.")
    r = _read_captions(v, rec, source, use_cloud, report or (lambda frac, msg: None), cancel)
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
    picture, picture_details = picture_problems(v, rec, r, cancel)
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
    purpose = (rec or {}).get("settings", {}).get("purpose")
    if rec:
        checks.save(v, record, {**result, "checked_output": str(v), "checked_hash": rec.get("movie_hash")})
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
