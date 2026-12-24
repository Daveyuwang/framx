"""A shared transcript for chat and Quick cut, bound to the words and their original source times."""

from collections import Counter
import hashlib
import json
import math
from pathlib import Path

from . import edit


def identity(idx):
    # Re-indexing can change timings and sentence boundaries even if the movie has not changed. Sharper word edges
    # (fillers.tighten) leave the numbers as they are.
    source = Path(idx.source)
    stat = source.stat()
    data = [str(source.resolve()), stat.st_mtime_ns, stat.st_size, [[w["w"], w["s"], w["e"]] for w in idx.words], idx.sentences]
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def span(idx, first, last):
    start, end = edit.span(idx.words, first, last)
    # Only generated boundaries are rounded. A last syllable can come right up to EOF.
    return [start, min(end, idx.meta["duration"])]


def passage(idx, number):
    row = idx.sentences[number-1]
    first, last = row["w0"], row["w1"]
    uncertain = [w["w"] for w in idx.words[first:last+1] if edit.unsure(w)]
    return {"number": number, "text": row["text"], "cut": span(idx, first, last),
            **({"uncertain": uncertain} if uncertain else {})}


def outline(idx):
    """Extract one real line from each part of a long recording. Give the agent offsets for reading on."""
    count = len(idx.sentences)
    width = max(6, math.ceil(count / 12))
    rows = []
    terms = [edit.tokens(s["text"]) for s in idx.sentences]
    frequency = Counter(word for sentence in terms for word in set(sentence))
    for i in range(0, count, width):
        stop = min(i + width, count)
        local = Counter(word for sentence in terms[i:stop] for word in sentence)
        weights = {t: math.log(1 + count / frequency[t]) * math.log(1+n) for t, n in local.items()}

        def score(k):
            distinct = set(terms[k])
            return sum(weights[word] for word in sorted(distinct)) / math.sqrt(4 + len(distinct))

        chosen = max(range(i, stop), key=score)
        row = passage(idx, chosen + 1)
        text = row["text"]
        rows.append({"offset": i, "through": stop, "start": idx.sentences[i]["s"],
                     "sample": row["number"], "text": text[:156] + ("…" if len(text) > 156 else "")})
    return rows


def resolve(idx, selection):
    """Consecutive sentences share a single cut and keep their natural pause. The user chooses playback order."""
    if not isinstance(selection, dict) or set(selection) != {"transcript", "sentences"}:
        raise ValueError("selection needs transcript from prepare_edit and a list of sentence numbers in sentences.")
    check(idx, selection["transcript"])
    numbers = selection["sentences"]
    if (not isinstance(numbers, list) or not numbers
            or any(type(n) is not int or not 1 <= n <= len(idx.sentences) for n in numbers)):
        raise ValueError(f"Use sentence numbers from 1 to {len(idx.sentences)} in playback order.")
    cuts = []
    previous = None
    for number in numbers:
        start, end = passage(idx, number)["cut"]
        if previous is not None and number == previous+1:
            cuts[-1][1] = end
        else:
            cuts.append([start, end])
        previous = number
    return cuts


def check(idx, transcript):
    if identity(idx) != transcript:
        raise ValueError("The transcript changed. Reopen it or run prepare_edit again before choosing sentences.")


def word_list(idx, row):
    return [{"number": i+1, "text": word["w"], "start": word["s"], "end": word["e"],
             **({"uncertain": True} if edit.unsure(word) else {})}
            for i in range(row["w0"], row["w1"]+1) if (word := idx.words[i])["w"]]


def removals(idx, request):
    """Drop only selected takes or words. A repeated token elsewhere stays in the recording."""
    if (not isinstance(request, dict) or "transcript" not in request
            or set(request) - {"transcript", "words", "sentences"}):
        raise ValueError("remove needs source ranges, or a transcript ID with sentence or word numbers.")
    check(idx, request["transcript"])
    chosen = set()
    for key, items in (("sentences", idx.sentences), ("words", idx.words)):
        if key not in request:
            continue
        numbers = request[key]
        if not isinstance(numbers, list) or any(type(n) is not int or not 1 <= n <= len(items) for n in numbers):
            raise ValueError(f"Use {key} numbers from 1 to {len(items)} from prepare_edit.")
        for number in numbers:
            if key == "sentences":
                sentence = items[number-1]
                chosen.update(range(sentence["w0"], sentence["w1"]+1))
            else:
                chosen.add(number-1)
    if not chosen:
        raise ValueError("Choose at least one sentence or word to remove.")
    groups = []
    for k in sorted(chosen):
        if groups and k == groups[-1][1]+1:
            groups[-1][1] = k
        else:
            groups.append([k, k])
    spans = []
    for first, last in groups:
        start, end = span(idx, first, last)
        # Overlapping timings and words without a usable boundary need an explicit editorial choice.
        begin = max(0, first - 2)
        near = idx.words[begin:last+3]
        boundaries = edit.edges(near, start, end)
        if (boundaries != (first-begin, last-begin)
                or any(edit.clips(word, t) for word in near for t in (start, end))):
            raise ValueError(f"Word {first+1} to {last+1} has no clear boundary. Listen and give remove ranges in seconds.")
        spans.append([start, end])
    return edit.without_ranges(spans, idx.meta["duration"])


def join_preview(cuts, duration, *, handle=1.5):
    """A short audition of both sides of every removal, merging adjacent excerpts."""
    samples = []
    for start, end in cuts:
        pieces = []
        if start > 0:
            pieces.append([start, min(end, start + handle)])
        if end < duration:
            pieces.append([max(start, end - handle), end])
        for left, right in pieces:
            if samples and samples[-1][1] >= left:
                samples[-1][1] = right
            else:
                samples.append([left, right])
    return samples
