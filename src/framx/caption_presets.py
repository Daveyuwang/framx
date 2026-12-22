"""Output-clock caption tracks. Retain what was said independently of its presentation."""
import json
import math
from pathlib import Path

PRESETS = {
    "clean": {"highlight": False},
    "bold-box": {"background": "#11131CF2", "highlight": False},
    "karaoke-highlight": {"highlight": "#FFD60A"},
    "word-pop": {"size": 1.32, "highlight": False},
    "bilingual-stack": {"highlight": False},
}


def import_words(request, output=None):
    """Snapshot the timed script, so reopening a cut never needs the sidecar again."""
    if not isinstance(request, dict):
        return request
    style = request.get("caption_style")
    if isinstance(style, dict) and "words_file" in style:
        if "caption_words" in request:
            raise ValueError("Use caption_words or caption_style.words_file once.")
        style = dict(style)
        request = {**request, "caption_words": style.pop("words_file"), "caption_style": style}
    if "caption_words" not in request:
        return request
    raw = request["caption_words"]
    if isinstance(raw, str):
        path = Path(raw).expanduser().resolve()
        if not path.name.endswith(".words.json") or not path.is_file():
            raise ValueError(f"Give the path to an existing .words.json file. Got {raw!r}.")
        if output and Path(output).expanduser().resolve().with_suffix(".words.json").resolve() == path:
            raise ValueError("Choose a new output stem to preserve the input .words.json.")
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (ValueError, OSError) as error:
            raise ValueError(f"Cannot read the .words.json file. {error}") from None
        raw = data.get("words") if isinstance(data, dict) else None
    if not isinstance(raw, list) or not raw:
        raise ValueError('Give caption_words as a .words.json path or a nonempty list of {"w":text,"s":start,"e":end}.')
    return {**request, "caption_words": raw, "captions": request.get("captions", True)}


def validate(raw, duration):
    """A user's external word times apply to the finished cut. Never guess a recording offset."""
    from .timeline import num
    result = []
    for i, word in enumerate(raw):
        label = f"caption_words[{i}]"
        if isinstance(word, dict):  # subtitles spell the same three fields out
            word = {key: word.get(key, word.get(long)) for key, long in (("w", "text"), ("s", "start"), ("e", "end"))}
        if not isinstance(word, dict) or not isinstance(word.get("w"), str) or not word["w"].strip():
            raise ValueError(f"{label} needs text in w and times s and e in seconds.")
        start = num(word.get("s"), label + ".s", 0)
        end = num(word.get("e"), label + ".e", 0)
        if not start < end or (result and start < result[-1]["s"]):
            raise ValueError(f"{label} needs s < e and a start in chronological order.")
        if start >= duration or end > duration + .05:
            raise ValueError(f"{label} runs past the cut. Use output times inside {duration:g} seconds.")
        result.append({"w": " ".join(word["w"].split()), "s": start, "e": min(end, duration)})
    return result


def pop_events(rows, stop, fps):
    """One event per visible onset. Group tokens on the same frame instead of dropping them."""
    groups = []
    for row in rows:
        for word in row:
            start = word[0]
            frame = math.ceil((start - .0005) * fps)
            if not groups or groups[-1][0] != frame:
                groups.append((frame, []))
            groups[-1][1].append(word)
    for i, (frame, words) in enumerate(groups):
        start = float(frame / fps)
        end = float(groups[i + 1][0] / fps) if i + 1 < len(groups) else stop
        if end > start:
            yield start, end, words


def pop_scale(seconds, fit):
    """Rise, settle and hold. Reserve room at peak scale even for one very long word."""
    peak = max(1, min(106, int(100 * fit)))
    settle = max(1, round(peak / 1.06))
    entry = max(1, round(settle * .82))
    a = max(1, min(82, round(seconds * 350)))
    b = max(a + 1, min(144, round(seconds * 650)))
    scale = lambda pct: rf"\fscx{pct}\fscy{pct}"
    return rf"{scale(entry)}\t(0,{a},{scale(peak)})\t({a},{b},{scale(settle)})"


def stacked_lines(spoken, translations):
    """Sweep independently timed tracks into nonoverlapping SRT intervals, speech first."""
    edges = []
    for k, (start, end, text) in enumerate([*spoken, *translations]):
        edges.extend(((start, k, text), (end, k, None)))
    result, active, before = [], {}, 0
    for time, key, text in sorted(edges, key=lambda x: x[0]):
        if time > before and active:
            words = "\n".join(active[k] for k in sorted(active))
            if result and result[-1][1:] == (before, words):
                result[-1] = (result[-1][0], time, words)
            else:
                result.append((before, time, words))
        if text:
            active[key] = text
        else:
            active.pop(key, None)
        before = time
    return result
