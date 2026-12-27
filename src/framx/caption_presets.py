"""Output-clock caption tracks. Retain what was said independently of its presentation."""
from difflib import SequenceMatcher
import json
import math
from pathlib import Path
import re

from . import edit

PRESETS = {
    "clean": {"highlight": False},
    "bold-box": {"background": "#11131CF2", "highlight": False},
    "karaoke-highlight": {"highlight": "#FFD60A"},
    "word-pop": {"highlight": False},
    "bilingual-stack": {"highlight": False},
}
BY_WORD = ("karaoke-highlight", "word-pop")
ALONE = 2  # a word on its own is this many times as large as in a line, so it stands as high as two rows
BRIEF = .1  # seconds
NEAR = .5  # how far outside its line, in seconds, a spoken word can still belong to it
OPEN = r"“‘「『（《【〈(\[{"
# One Chinese or Japanese character with the marks that touch it, as the speech is timed, or a run without spaces.
WORD = re.compile(rf"[{OPEN}]*[{edit.HAN}][^\w\s{OPEN}]*|(?:(?![{OPEN}]+[{edit.HAN}])[^\s{edit.HAN}])+")


def words_in(text):
    """A written line as the words an effect steps through, and which of them start a new row of the user's. Marks on
    their own stay with the word before them, and edit.join gives the text back as it was written."""
    words, rows = [], set()
    named = lambda word: any(map(str.isalnum, word))
    for m in WORD.finditer(text):
        part, before = m[0], text[m.start() - 1:m.start()]
        left, right = words and edit.TIGHT.match(words[-1][-1]), edit.TIGHT.match(part)
        if before == "\n":
            rows.add(len(words))
        elif words and not (named(words[-1]) and named(part) and (before == " " or left or right)):
            words[-1] += before[:before == " "] + part
            continue
        if before in ("\n", " ") and left:
            part = " " + part  # a space join leaves out beside such a character
        elif before in ("\n", " ") and words and right:
            words[-1] += " "
        words.append(part)
    return words, rows


def _beside(row, start, end, heard):
    """The words that play beside a line, and how the line's own words match them."""
    near = [w for w in heard if w[1] > start - NEAR and w[0] < end + NEAR]
    written = [edit.bare(w) for w in row]
    match = lambda at: SequenceMatcher(None, written, [edit.bare(w[2]) for w in at], autojunk=False)
    same = match(near)
    # Prefer a repeated word in this cue. Keep the margin when a line leads or trails its speech.
    inside = [w for w in near if start <= (w[0] + w[1]) / 2 < end]
    if inside and len(inside) < len(near):
        within = match(inside)
        count = lambda m: sum(b.size for b in m.get_matching_blocks())
        if count(within) == count(same) > 0:
            return inside, within
    return near, same


def said_in(text, start, end, heard):
    """For each word of a written line, the row of `heard` (start, end, word, ...) that says it, or None. A row of the text of
    which the speech says less than half has none, such as a translation that shares a word with it."""
    row, breaks = words_in(text)
    near, same = _beside(row, start, end, heard)
    found = [None] * len(row)
    for a, b, size in same.get_matching_blocks():
        found[a:a + size] = near[b:b + size]
    edges = [0, *sorted(breaks - {0}), len(row)]
    for a, b in zip(edges, edges[1:]):
        if 2 * sum(w is not None for w in found[a:b]) < b - a:
            found[a:b] = [None] * (b - a)
    return found


def after_cut(text, cut):
    """Which words of a written cue remain. As in Studio, None means the word has no match in the shot.
    Leave unmatched rows alone. A different spelling between two cut words goes with them."""
    if not any(cut):
        return text
    cut = cut.copy()
    words, breaks = words_in(text)
    edges = [0, *sorted(breaks - {0}), len(words)]
    rows = []
    for a, b in zip(edges, edges[1:]):
        # Only infer a gap within a row, never across the break before a translation.
        matched = [i for i in range(a, b) if cut[i] is not None]
        for left, right in zip(matched, matched[1:]):
            if cut[left] and cut[right]:
                for i in range(left + 1, right):
                    cut[i] = True
        if row := edit.join(words[i] for i in range(a, b) if not cut[i]).strip():
            rows.append(row)
    return "\n".join(rows)


def time_lines(lines, heard):
    """The words of each written line with their times. `heard` is what plays (spoken_words.played_words), in output seconds.

    A line keeps its start, and its end unless the next line starts first. A word the speech also says starts when it is
    said. The words between share the time by their length, and so does a whole line the speech does not say, such as a
    translation or a lyric.
    """
    timed = []
    speech = [(s, e, w["w"]) for s, e, w, *_ in heard]
    for k, (start, end, text) in enumerate(lines):
        end = min([end, *(line[0] for line in lines[k + 1:k + 2])])
        row, rows = words_in(text)
        near, same = _beside(row, start, end, speech)
        marks = [(0, start)]
        for tag, a, b, c, _ in same.get_opcodes():
            for i in range(a, b) if tag == "equal" else [a] if tag == "replace" else []:
                at = near[c + i - a][0]
                if i and marks[-1][1] < at < end:
                    marks.append((i, at))
        words = []
        for (i, at), (j, until) in zip(marks, [*marks[1:], (len(row), end)]):
            share = (until - at) / sum(edit.width(w) + 1 for w in row[i:j])
            for n, w in enumerate(row[i:j], i):
                stop = at + share * (edit.width(w) + 1)
                words.append({"w": w, "s": round(at, 3), "e": round(stop, 3), **({"new_row": True} if n in rows else {})})
                at = stop
        timed.append(words)
    return timed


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
    """One event per visible onset. A word too brief to read shares the screen with the next one, or with the one
    before it at the end of a caption."""
    groups, least = [], max(1, round(BRIEF * fps))
    for row in rows:
        for word in row:
            start = word[0]
            frame = math.ceil((start - .0005) * fps)
            if not groups or frame - groups[-1][0] >= least:
                groups.append((frame, []))
            groups[-1][1].append(word)
    if len(groups) > 1 and math.ceil((stop - .0005) * fps) - groups[-1][0] < least:
        brief = groups.pop()[1]
        groups[-1][1].extend(brief)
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
