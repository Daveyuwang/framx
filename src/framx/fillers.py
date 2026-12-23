"""The "um"s and "uh"s a transcript leaves out, each with a cut that takes it out and spares the words beside it.

Whisper writes clean sentences: it drops most of these sounds and stretches the words around them over the gap. With a few
in its prompt it writes them down, at rough times. So each sound is measured, cut out on trial, and the result is heard
again. A cut that changes a word beside it moves away from that word and is tried once more, then given up."""
from collections import Counter
import difflib
import re

import numpy as np

from . import edit, index
from .media import SR, check_cancel, load_audio
from .storage import read_json, write_json

VERSION = 1
SOUNDS = {"en": {"um", "umm", "uhm", "uh", "uhh", "erm"}}
PROMPTS = {"en": ("Um, so, uh, you know, like, I mean, um, well, basically, uh, yeah.", "Uh, um, uh, er, um.")}
LOOP = 2.4  # Whisper's own limit: text that compresses better than this repeats itself
WINDOW = 29  # seconds: Whisper reads its prompt only for the first 30 s of a call
AROUND = 4  # seconds heard again on each side of a cut
PAUSE, FULL_STOP = .3, .45  # what is left of the pauses around a filler, within a sentence and after one
SHORTEST = .15  # a shorter sound is the start of a word
LONG = .7  # a word that lasts longer than this, and .05 s more for each letter, may hide a filler the first hearing left out
TOUCHING = .04  # with this much quiet beside it, a cut cannot reach the word there
STEP = .06  # how far a cut backs off from a word it changed, or goes on when the filler is still heard
HOP = .005
UNLIKE = 1.7  # two spectra further apart than this are different sounds


def asked(remove):
    """(whether these removals ask for the fillers, the ranges that are left). "fillers" stands alone or among ranges."""
    items = remove if isinstance(remove, list) else [remove]
    named = [x for x in items if isinstance(x, str)]
    if set(re.findall(r"filler words?|\w+", ", ".join(named).lower())) - {"filler words", "fillers"}.union(*SOUNDS.values()):
        raise ValueError('Use remove="fillers" for um and uh, or give ranges in seconds. For other words use prepare_edit with '
                         'words=true, then remove={"transcript":"ID","words":[12,13]}.')
    return bool(named), ([x for x in items if not isinstance(x, str)] or None) if named else remove


def named(query: str) -> bool:
    """Whether a search asks for these sounds, which a transcript rarely holds."""
    return bool(set(re.findall(r"\w+", query.lower())) & {"um", "uh", "uhm", "erm", "filler", "fillers"})


def hears(idx) -> bool:
    return (idx.meta.get("language") or "en") in SOUNDS


def find(src, report=lambda frac, msg: None, cancel=None) -> list[dict]:
    """The fillers in a recording that has an index, in order: text, start and end of the sound, the words before and after,
    and "cut", the range to take out. One without "cut" runs into a word and stays. Kept with the index."""
    idx = edit.Index(src)
    language = idx.meta.get("language") or "en"
    if not hears(idx):
        raise ValueError(f"framx finds um and uh in English speech so far, and this is {language}. Listen and give remove ranges in seconds.")
    if (rows := kept(idx.dir)) is not None:
        return rows
    if not idx.words:
        return []
    audio = load_audio(src, cancel)
    with index.lock(index.asr_lock(), lambda: report(0, "waiting for another video's transcription"), cancel):
        if (rows := kept(idx.dir)) is not None:
            return rows
        rows, duration = [], len(audio) / SR

        def listen(pieces):
            words = _hear(audio, pieces, language, lambda f: report(.6 * f, "listening for um and uh"), cancel)
            rows.extend([row for row in _measured(audio, words, idx, SOUNDS[language]) if not _over(rows, row["start"], row["end"])])
        listen([[0, duration]])
        if long := [w for w in idx.words if w["e"] - w["s"] > LONG + .05 * len(w["w"]) and not _over(rows, w["s"], w["e"])]:
            listen(edit.union([[max(0, w["s"] - AROUND), min(duration, w["e"] + AROUND)] for w in long]))
            rows.sort(key=lambda row: row["start"])
        _try(audio, rows, language, lambda f: report(.6 + .4 * f, "listening to the cuts"), cancel)
        write_json(idx.dir / "fillers.json", {"version": VERSION, "fillers": rows}, compact=True)
    return rows


def _over(rows, start, end) -> bool:
    return any(row["start"] < end and row["end"] > start for row in rows)


def kept(folder):
    """The fillers found before in the recording this index folder belongs to, or None."""
    saved = read_json(folder / "fillers.json")
    return saved["fillers"] if saved and saved["version"] == VERSION else None


def tighten(words, rows):
    """Keep the fillers out of the words beside them, whose times Whisper stretched over the sound. Cuts, captions and checks
    then agree on where a word is said. Text, numbering and recognition times stay."""
    at = {key: k for k, key in enumerate(edit._word_keys(words))}
    for row in rows:
        (start, end), (lo, hi) = row.get("cut") or (row["start"], row["end"]), row["room"]
        before, after = (words[at[key]] if key in at else None for key in row["keys"])
        if before and before["on"] + .02 < lo:
            before.update(off=min(before["off"], lo), clear_to=min(before["cut_after"], start))
        if after:
            after.setdefault("ums", []).append([row["start"], row["end"]])
            after.update(on=max(after["on"], hi), off=max(after["off"], row["after_ends"], hi + .05), clear_from=end)
        for key in row["own"]:  # an um the transcript did write
            if key in at:
                words[at[key]].update(on=row["start"], off=row["end"])


def _plain(word: str) -> str:
    word = re.sub(r"[^\w']", "", word)
    return word if word.isupper() and len(word) > 1 else word.lower()  # UM is a name


def _hear(audio, pieces, language, report, cancel) -> list[dict]:
    """The words in these [start, end] pieces of the recording played one after another, at their times in the recording."""
    import mlx_whisper
    model = index.asr_model()
    calls, room = [], 0
    for a, b in pieces:
        while b - a > WINDOW:
            near = a + WINDOW * .7
            cut = near + index.quietest(index.energy_db(audio[round(near * SR):round((a + WINDOW) * SR)]), 0, WINDOW * .3)[0]
            calls.append([[a, cut]])
            a, room = cut, 0
        if b - a > room:
            calls.append([])
            room = WINDOW
        calls[-1].append([a, b])
        room -= b - a
    words = []
    for n, call in enumerate(calls):
        check_cancel(cancel)
        report(n / len(calls))
        parts, starts, at = [], [], 0.
        for a, b in call:
            part = audio[round(a * SR):round(b * SR)].copy()
            ramp = min(len(part) // 2, SR // 200)
            part[:ramp] *= np.linspace(0, 1, ramp)
            part[len(part) - ramp:] *= np.linspace(1, 0, ramp)
            parts.append(part)
            starts.append(at)
            at += len(part) / SR
        for prompt in (*PROMPTS[language], None):  # a prompt can send Whisper round in circles
            heard = mlx_whisper.transcribe(np.concatenate(parts), path_or_hf_repo=model, language=language, word_timestamps=True,
                                           initial_prompt=prompt, **index.DECODE)["segments"]
            if all(segment["compression_ratio"] < LOOP for segment in heard):
                break
        for segment in heard:
            for n, w in enumerate(segment.get("words", [])):
                k = max(0, int(np.searchsorted(starts, w["start"] + .02, "right")) - 1)
                shift = call[k][0] - starts[k]
                start, end = float(w["start"] + shift), float(min(w["end"] + shift, call[k][1]))
                if n and not w["word"][:1].isspace():  # the rest of a word such as uh-huh
                    words[-1].update(w=words[-1]["w"] + w["word"], e=end)
                elif w["word"].strip():
                    words.append({"w": w["word"].strip(), "s": start, "e": end})
    return words


def _measured(audio, words, idx, sounds) -> list[dict]:
    """The sound of every filler among these words, and the pauses beside it. What the transcript has a word for is no filler."""
    said = [k for k, w in enumerate(words) if _plain(w["w"]) not in sounds]
    ours = [k for k, w in enumerate(idx.words) if _plain(w["w"]) and _plain(w["w"]) not in sounds]
    same = {}  # words of this hearing: the same word in the transcript
    match = difflib.SequenceMatcher(None, [_plain(words[k]["w"]) for k in said], [_plain(idx.words[k]["w"]) for k in ours], autojunk=False)
    for i, j, n in match.get_matching_blocks():
        same.update({said[i + d]: ours[j + d] for d in range(n)})
    keys, rows, k = edit._word_keys(idx.words), [], 0
    while k < len(words):
        j = k
        while j < len(words) and _plain(words[j]["w"]) in sounds:
            j += 1
        if j == k:
            k += 1
            continue
        before, after = words[k - 1] if k else None, words[j] if j < len(words) else None
        left = next((same[n] for n in range(k - 1, -1, -1) if n in same), -1)
        right = next((same[n] for n in range(j, len(words)) if n in same), len(idx.words))
        span = _sound(audio, before, {**words[k], "e": words[j - 1]["e"]}, after)
        other = [n for n in range(left + 1, right) if _plain(idx.words[n]["w"]) not in sounds | {""}]
        if span and span[1] - span[0] >= SHORTEST and not any(
                idx.words[n]["s"] < span[1] and idx.words[n]["e"] > span[0] for n in other):
            left = max((n for n in other if idx.words[n]["e"] <= span[0]), default=left)
            right = min((n for n in other if idx.words[n]["s"] >= span[1]), default=right)
            rows.append({"text": " ".join(w["w"].strip(",.") for w in words[k:j]).lower(), "start": span[0], "end": span[1],
                         "before": before and before["w"], "after": after and after["w"],
                         "keys": [keys[left] if left >= 0 else None, keys[right] if right < len(keys) else None],
                         "own": [keys[n] for n in range(left + 1, right) if _plain(idx.words[n]["w"]) in sounds],
                         "after_ends": after["e"] if after else 0,
                         "room": [idx.words[left]["off"] if left >= 0 else None, idx.words[right]["on"] if right < len(keys) else None],
                         "said": words[max(0, k - 8):j + 8],
                         "beside": [[n - max(0, k - 8) for n in range(max(0, k - 2), k) if n in same],
                                    [n - max(0, k - 8) for n in range(j, j + 2) if n in same]], "quiet": span[2:]})
        k = j
    return rows


class _Speech:
    """Level and spectrum of one stretch of a recording, every 5 ms."""

    def __init__(self, audio, start, end):
        self.start = max(0, start)
        x = audio[round(self.start * SR):round(end * SR)]
        self.n = max(1, int(len(x) / SR / HOP))
        frames = np.lib.stride_tricks.sliding_window_view(np.pad(x, 200), 400)[(np.arange(self.n) * HOP * SR).astype(int)]
        power = np.abs(np.fft.rfft(frames * np.hanning(400), 512)) ** 2
        freq = np.fft.rfftfreq(512, 1 / SR)
        level = lambda low, high: _smooth(power[:, (freq > low) & (freq < high)].sum(1) + 1e-6)
        self.level = level(90, 1000)
        self.open = level(450, 3000) - level(90, 350)  # high in a vowel, low in a hum such as m
        mel = np.linspace(0, 1, 25) ** 1.6 * 4000
        bank = np.stack([np.clip(np.minimum((freq - a) / (b - a), (c - freq) / (c - b)), 0, None) for a, b, c in zip(mel, mel[1:], mel[2:])])
        shape = np.log(power @ bank.T + 1e-6)
        self.shape = shape - shape.mean(1, keepdims=True)
        change = np.sqrt(((self.shape[6:] - self.shape[:-6]) ** 2).mean(1)) if self.n > 6 else np.zeros(1)
        self.change = np.convolve(np.pad(change, 8, mode="edge"), np.ones(11) / 11, "valid")[:self.n]

    def at(self, t) -> int:
        return int(np.clip(round((t - self.start) / HOP), 0, self.n - 1))


def _smooth(power):
    return 10 * np.log10(np.convolve(np.pad(power, 2, mode="edge"), np.ones(5) / 5, "valid"))


def _sound(audio, before, filler, after):
    """(start, end, quiet before, quiet after) of a filler's own sound, or None. A filler holds one vowel, so take the
    steadiest one there and walk out from it, to the quiet on either side or to where another sound takes over."""
    lo = max(0, filler["s"] - .06)
    hi = min(after["s"] + .04, after["e"]) if after else min(len(audio) / SR, filler["e"] + .8)
    sp = _Speech(audio, lo - 3, hi + 3)
    first, last = sp.at(lo), sp.at(hi)
    level = sp.level[first:last + 1]
    if len(level) < 12:
        return None
    top, floor = np.percentile(level, 97), np.percentile(sp.level[sp.at(lo - .3):last + 1], 3)
    if top - floor < 6:
        return None
    voiced = []
    for k in np.flatnonzero(level > max(floor + .5 * (top - floor), top - 18)) + first:
        if voiced and k - voiced[-1][1] <= 8:
            voiced[-1][1] = int(k)
        else:
            voiced.append([int(k), int(k)])
    voiced = [v for v in voiced if v[1] - v[0] >= 11]
    voiced = [v for v in voiced if v[0] > first + 1] or voiced  # one that is on already is the end of the word before
    if not voiced:
        return None
    power = [(10 ** (sp.level[a:b + 1] / 20)).sum() for a, b in voiced]

    def steadiest(a, b):
        ks = np.arange(a, b + 1)
        ks = ks[sp.level[ks] > sp.level[ks].max() - 10]
        ks = ks[sp.open[ks] > np.percentile(sp.open[ks], 90) - 8]
        inner = ks[(ks > a + 3) & (ks < b - 3)]
        ks = inner if len(inner) else ks
        return int(ks[sp.change[ks].argmin()])
    middle, (a, b) = min(((steadiest(*v), v) for v, p in zip(voiced, power) if p > .3 * max(power)), key=lambda m: sp.change[m[0]])
    away = np.sqrt(((sp.shape - sp.shape[max(0, middle - 4):middle + 5].mean(0)) ** 2).mean(1))
    away = np.median(np.lib.stride_tricks.sliding_window_view(np.pad(away, 2, mode="edge"), 5), axis=1)
    quiet = max(floor + min(6, .2 * (top - floor)), sp.level[middle] - 32)
    vowel = sp.open[middle]

    def walk(step, stop, limit, alone):
        k = middle
        if alone and sum(away[m] > UNLIKE and sp.open[m] > vowel - 7 for m in range(k, stop, step)) < 20:
            k = stop
        else:
            while k != limit and sp.level[k + step] > quiet and away[k + step] <= UNLIKE:
                k += step
            if step < 0:  # a hum before the vowel belongs to the word before
                return k
        low = sp.level[k]
        while (k != limit and quiet < sp.level[k + step] < low + 6
               and (alone or sp.open[k + step] < vowel - 3)):  # it closes into an m, or fades
            k += step
            low = min(low, sp.level[k])
        return k
    back = sp.at(before["s"] + .3 * (min(before["e"], filler["s"]) - before["s"])) if before else 0
    start = walk(-1, a, min(back, middle), a > first + 1)
    end = walk(1, b, max(last, middle), b < last - 1)
    # The pauses beside it, up to the nearest sound. A codec can empty parts of a quiet stretch, so what ended the walk counts too.
    hush = max(np.percentile(sp.level[max(0, start - 100):end + 101], 5) + 9, quiet + .1)
    p, q = start, end + 1
    while p > 0 and sp.level[p - 1] < hush:
        p -= 1
    while q < sp.n and sp.level[q] < hush:
        q += 1
    time = lambda k: round(float(sp.start + k * HOP), 3)
    return time(start), time(end + 1), round((start - p) * HOP, 3), round((q - end - 1) * HOP, 3)


def _cut(row) -> list[float]:
    """The filler with the pauses beside it, down to one natural pause."""
    left, right = row["quiet"]
    keep = min(left + right, FULL_STOP if (row["before"] or ".")[-1] in ".?!" else PAUSE)
    before = max(min(left, keep / 2), keep - right)
    return [round(row["start"] - left + before, 3), round(row["end"] + right - (keep - before), 3)]


def _try(audio, rows, language, report, cancel):
    """Hear every cut. Keep it when the two words on each side are still there and the filler is gone."""
    duration, open_rows = len(audio) / SR, []
    for row in rows:
        row["cut"] = _cut(row)
        open_rows.append(row)
    for turn in range(3):
        if not open_rows:
            break
        cuts = edit.union([row["cut"] for row in rows if "cut" in row])
        near = edit.union([[max(0, row["cut"][0] - AROUND), min(duration, row["cut"][1] + AROUND)] for row in open_rows])
        pieces = [[a, b] for lo, hi in near for a, b in _outside(cuts, lo, hi)]
        heard = _hear(audio, pieces, language, lambda f: report((turn + f) / 3), cancel)
        failed = []
        for row in open_rows:
            lost, still = _changed(heard, row, SOUNDS[language])
            touching = [q < TOUCHING for q in row["quiet"]]
            lost = [x and t for x, t in zip(lost, touching)]
            if not any(lost) and not still:
                continue
            a, b = row["cut"]
            if any(lost):
                a, b = a + STEP * lost[0], b - STEP * lost[1]
            else:
                a, b = a - STEP * touching[0], b + STEP * touching[1]
            if turn == 2 or b - a < SHORTEST - STEP / 2:
                del row["cut"]
            else:
                row["cut"] = [round(max(0, a), 3), round(min(duration, b), 3)]
                failed.append(row)
        open_rows = failed
    for row in rows:  # from where the word before ends to where the one after starts
        (a, b), (left, right), (off, on) = row.get("cut") or (row["start"], row["end"]), row["quiet"], row["room"]
        row["room"] = [a if off is None else round(min(off, a if a > row["start"] else min(a, row["start"] - left)), 3),
                       b if on is None else round(max(on, b if b < row["end"] else max(b, row["end"] + right)), 3)]
        del row["said"], row["quiet"], row["beside"]


def shortened(row, longest) -> list[float]:
    """The cut of a filler, widened until at most this much is left of the pause between the words beside it."""
    (a, b), (lo, hi) = row["cut"], row["room"]
    left, right = max(0, a - lo), max(0, hi - b)
    if longest is None or left + right <= longest:
        return [a, b]
    before = max(min(left, longest / 2), longest - right)
    return [round(lo + before, 3), round(hi - (longest - before), 3)]


def _outside(cuts, lo, hi):
    for a, b in cuts:
        if lo < a < hi:
            yield [lo, a]
        lo = max(lo, b) if a < hi else lo
    if hi - lo > .02:
        yield [lo, hi]


def _changed(heard, row, sounds):
    """([a word before is lost, one after is], the filler is still heard) once its cut is made."""
    words, (a, b) = row["said"], row["cut"]
    was = [n for n, w in enumerate(words) if _plain(w["w"]) not in sounds]
    now = [w for w in heard if a - 3 < w["e"] and w["s"] < b + 3]
    text = {n: _plain(words[n]["w"]) for n in was}
    match = difflib.SequenceMatcher(None, "".join(text.values()), "".join(t for w in now if (t := _plain(w["w"])) not in sounds), autojunk=False)
    owner = [n for n in was for _ in text[n]]
    letters = Counter(owner[i + d] for i, _, size in match.get_matching_blocks() for d in range(size))
    kept = {n for n in was if letters[n] >= .8 * len(text[n])}
    kept |= {n for pair in zip(was, was[1:]) if text[pair[0]] == text[pair[1]] and kept & {*pair} for n in pair}  # "the, um, the" is written once
    still = any(_plain(w["w"]) in sounds and w["s"] - .35 < b and w["e"] + .35 > a for w in now)
    return [any(n not in kept for n in side if a - 2 < words[n]["e"] and words[n]["s"] < b + 2) for side in row["beside"]], still
