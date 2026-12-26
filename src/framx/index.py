"""Build the index of a video on this Mac: a word-timed transcript with quiet cut points between
words, sentences and shots.

With a cloud listener configured (see cloud.py), a second local decode runs with shifted chunks and
no word timing. The two decodes disagree mostly where one of them misheard or hallucinated; only
those stretches, with a second of context, are sent to the cloud model, and the version it agrees
with is kept. Words both decodes got wrong leave no disagreement, so unsure non-dictionary words get
a cloud listen too. Last, near misses of the names given are corrected.
"""
import difflib
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from concurrent.futures import CancelledError, ThreadPoolExecutor
from contextlib import contextmanager, suppress
from pathlib import Path

import numpy as np

from . import __version__, cloud, memory, phrasing, shot_changes
from .edit import VERSION, current, index_dir, join
from .storage import cache_dir, read_json, write_json
from .media import JPEG, SR, capture, check_cancel, compile_swift, ffmpeg, held_frame, load_audio, probe, sdr, size_text

ASR_MODEL = "mlx-community/whisper-large-v3-turbo"
HOP = 0.01    # energy envelope hop, seconds
CHUNK = 60.0  # seconds per Whisper call; each chunk ends at the quietest point near this length
# Where a word's sound starts and ends, read from the level: within RISE dB of the neighbouring pause's
# quietest point counts as quiet. On three talks the sound ran past Whisper's word end by a median of
# 0.09 to 0.17 s (90th percentile 0.22 to 0.30 s); sound further out is laughter, applause or breath.
RISE = 10.0
TAIL = 0.4    # the most a word's sound may run past Whisper's end, seconds
LEAD = 0.15   # the most it may start before Whisper's start
# Greedy decoding without conditioning on the previous text. Whisper's default (condition on the
# previous text, decode again at a higher temperature when a chunk looks bad) produced long
# repetition loops on a 20-minute talk: 13.85% word error rate against its human transcript,
# against 5.25% with these settings, which also decode about 3x faster.
DECODE = {"condition_on_previous_text": False, "temperature": 0.0}
TIGHT = {"zh", "ja", "yue", "th", "lo", "my"}  # written without spaces: Whisper's words there are single tokens
PROMPTS = {"zh": "以下是普通话的句子。"}  # without it Whisper writes Mandarin with no full stops, so sentences run on
FULL_WIDTH = str.maketrans({",": "，", "?": "？", "!": "！", ":": "：", ";": "；"})
CONTEXT = 1.0    # seconds of audio sent on each side of a disagreement
MAX_CLIP = 10.0  # longest clip sent; a longer disagreement is a hallucination in one decode
GUESSED = 0.5    # how sure Whisper is at most of the first word that it writes for music or noise
# Makers of subtitles, whom it names there in other languages.
CREDITS = ("dimatorzok", "amara.org", "点点栏目", "字幕志愿者", "sous-titrage st'", "untertitelung des zdf")
NON_SPEECH = re.compile(r"^[\[(]?(laughter|applause|music|cheering)[\])]?[.,!]?$", re.I)
DISCOURSE = {"uh", "um", "ah", "er", "mm", "hmm", "you", "know", "like", "i", "mean", "so", "and", "yeah", "right",
             "kind", "of", "sort", "well", "just", "really", "actually", "basically", "oh", "okay"}
# Spellings of the same words, for comparing transcripts.
SAME = {"im": "i am", "youre": "you are", "theyre": "they are", "gonna": "going to", "wanna": "want to",
        "gotta": "got to", "cannot": "can not", "cant": "can not", "ok": "okay"}
SAME.update({w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve "
                                             "thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())})
SMALL = set("a an and as at but for i in is it of on or so the to with".split())


ASR_BITS = 8  # weights quantized at load: on two TED talks, the same word error rate and word times as 16 bit,
# 46% smaller weights and 30% less peak memory (eval/asr_bench.py, eval/runs/ASR.md)


def asr_model(report=lambda frac, msg: None) -> str:
    """The Whisper model's folder: downloaded on first use (about 1.6 GB), then loaded without any network
    access. The model is loaded once, quantized to ASR_BITS, and held for every transcription after."""
    from huggingface_hub import snapshot_download
    from huggingface_hub.errors import LocalEntryNotFoundError
    try:
        path = snapshot_download(ASR_MODEL, local_files_only=True)
    except LocalEntryNotFoundError:
        report(0.0, f"downloading the speech model {ASR_MODEL} (first use only, about 1.6 GB)")
        path = snapshot_download(ASR_MODEL)
    hold(path)
    return path


def hold(path: str):
    """Load the model at ASR_BITS into mlx_whisper's model holder, and let word alignment reuse the audio
    encoding that decoding just made: mlx_whisper encodes each 30 s window twice, once to decode and once
    to time the words, and the encoder is most of the work."""
    import sys
    import mlx.core as mx
    import mlx.nn as nn
    import mlx_whisper  # noqa: F401  (loads mlx_whisper.transcribe)
    from mlx_whisper.load_models import load_model
    mt = sys.modules["mlx_whisper.transcribe"]
    if mt.ModelHolder.model is None or mt.ModelHolder.model_path != path:
        small = cache_dir() / "models" / f"{Path(path).parent.parent.name}-{Path(path).name[:8]}-{ASR_BITS}bit"
        ready = (small / "weights.safetensors").exists() and (small / "config.json").exists()
        if ASR_BITS < 16 and not ready:  # quantized once, then loaded small
            import json as js
            from mlx.utils import tree_flatten
            model = load_model(path, dtype=mx.float16)
            nn.quantize(model, group_size=64, bits=ASR_BITS,
                        class_predicate=lambda p, m: isinstance(m, (nn.Linear, nn.Embedding)) and m.weight.shape[-1] % 64 == 0)
            small.parent.mkdir(parents=True, exist_ok=True)
            tmp = small.with_name(f".{small.name}.{os.getpid()}.{threading.get_ident()}.tmp")
            if tmp.exists():
                shutil.rmtree(tmp)
            tmp.mkdir(parents=True, exist_ok=True)
            try:
                mx.save_safetensors(str(tmp / "weights.safetensors"), dict(tree_flatten(model.parameters())))
                config = js.loads((Path(path) / "config.json").read_text())
                (tmp / "config.json").write_text(js.dumps({**config, "quantization": {"group_size": 64, "bits": ASR_BITS}}))
                if small.exists():
                    shutil.rmtree(small)
                tmp.replace(small)
            except BaseException:
                shutil.rmtree(tmp, ignore_errors=True)
                raise
            del model
            mx.clear_cache()
        model = load_model(str(small) if ASR_BITS < 16 else path, dtype=mx.float16)
        mt.ModelHolder.model, mt.ModelHolder.model_path = model, path
    reuse_encoding()


def reuse_encoding():
    """Make word alignment reuse the audio encoding decoding just made, for the same window."""
    import mlx.core as mx
    from mlx_whisper import whisper
    enc = whisper.AudioEncoder
    if not getattr(enc, "_framx_reuse", False):
        plain, last = enc.__call__, {}
        enc._framx_last = last

        def call(self, x):
            k = last.get(id(self))
            if k is not None and k[0].shape[-2:] == x.shape[-2:] and k[0].dtype == x.dtype and mx.array_equal(
                    k[0].reshape(-1), x.reshape(-1)).item():
                return k[1]
            out = plain(self, x)
            last[id(self)] = (x, out)
            return out
        enc.__call__, enc._framx_reuse = call, True


def release_model():
    """Give the speech model's memory back. A long-lived app or MCP server otherwise keeps the weights and every buffer
    MLX cached (up to 2.9 GB measured); loading the quantized weights again takes about 0.2 s."""
    import sys
    mt, whisper = sys.modules.get("mlx_whisper.transcribe"), sys.modules.get("mlx_whisper.whisper")
    if mt is None:
        return
    import mlx.core as mx
    mt.ModelHolder.model = mt.ModelHolder.model_path = None
    getattr(whisper.AudioEncoder, "_framx_last", {}).clear()
    mx.clear_cache()


def dictionary() -> set[str]:
    path = Path("/usr/share/dict/words")
    return {w.lower() for w in path.read_text().split()} if path.exists() else set()


# --- audio and transcription ---

def energy_db(audio: np.ndarray) -> np.ndarray:
    """RMS level in dB over 20 ms every 10 ms."""
    hop, win = int(SR * HOP), int(SR * 0.02)
    if len(audio) < win:
        audio = np.pad(audio, (0, win - len(audio)))
    frames = np.lib.stride_tricks.sliding_window_view(audio, win)[::hop]
    ms = np.concatenate([(frames[i:i + 65536] ** 2).mean(axis=1) for i in range(0, len(frames), 65536)])
    return 20 * np.log10(np.sqrt(ms) + 1e-6)


def quietest(db: np.ndarray, a: float, b: float) -> tuple[float, float]:
    i, j = max(0, int(a / HOP)), min(len(db), int(b / HOP) + 1)
    if j <= i:
        return round(a, 3), float(db[min(i, len(db) - 1)])
    k = i + int(np.argmin(db[i:j]))
    return round(k * HOP + 0.01, 3), round(float(db[k]), 1)


def chunk_bounds(db: np.ndarray, total: float, offset: float = 0.0) -> list[float]:
    bounds = [0.0]
    if offset and total > CHUNK:
        bounds.append(quietest(db, offset - 8, offset + 8)[0])
    while total - bounds[-1] > CHUNK * 1.5:
        bounds.append(quietest(db, bounds[-1] + CHUNK - 8, bounds[-1] + CHUNK + 8)[0])
    return bounds + [total]


def _sound(word) -> bool:
    """Whether this names a sound, in brackets or by a guess. In "a round of applause" someone says the word."""
    return bool(NON_SPEECH.match(word["w"])) and (word["w"][0] in "[(" or word.get("p", 1) < GUESSED)


def guessed(segment) -> bool:
    """Whether this is what Whisper writes for music or noise: "Thank you." or "you", unsure of the first word, or a credit."""
    words = segment.get("words") or []
    unsure = len(words) < 3 and (not words or words[0]["probability"] < GUESSED)
    return unsure or any(name in segment["text"].lower() for name in CREDITS)


def decode(audio: np.ndarray, bounds: list[float], path: Path, timed: bool, report, lang: str = "en", cancel=None) -> list[dict]:
    """Whisper on each chunk, in the video's language. Saved after every chunk, so an interrupted build resumes
    where it stopped. Untimed words get times spread evenly over their segment."""
    import mlx_whisper
    check_cancel(cancel)
    state = read_json(path)
    if not state or state["bounds"] != bounds or state.get("lang", "en") != lang:
        state = {"bounds": bounds, "chunks": [], "lang": lang}
    n = len(bounds) - 1
    model = asr_model(report) if len(state["chunks"]) < n else None
    for i in range(len(state["chunks"]), n):
        report(i / n, f"chunk {i + 1} of {n}")
        check_cancel(cancel)
        a, b = bounds[i], bounds[i + 1]
        r = mlx_whisper.transcribe(audio[int(a * SR):int(b * SR)], path_or_hf_repo=model, language=lang,
                                   word_timestamps=timed, initial_prompt=PROMPTS.get(lang), **DECODE)
        words, segments = [], r["segments"]
        if timed and all(map(guessed, segments)):  # nobody speaks here
            segments = []
        for seg in segments:
            if timed:
                first = True
                for w in seg.get("words", []):
                    text = w["word"].strip()
                    if not text:
                        continue
                    if lang in TIGHT:
                        text = text.translate(FULL_WIDTH)
                    elif not first and not w["word"][:1].isspace():  # Whisper splits "50%", "1.5" and "90-page" in two
                        words[-1].update(w=words[-1]["w"] + text, e=round(w["end"] + a, 3),
                                         p=min(words[-1]["p"], round(w["probability"], 3)))
                        continue
                    words.append({"w": text, "s": round(w["start"] + a, 3), "e": round(w["end"] + a, 3),
                                  "p": round(w["probability"], 3)})
                    first = False
                continue
            ws = list(seg["text"].strip().translate(FULL_WIDTH)) if lang in TIGHT else seg["text"].split()
            for k, w in enumerate(ws):
                s = a + seg["start"] + (seg["end"] - seg["start"]) * k / len(ws)
                e = a + seg["start"] + (seg["end"] - seg["start"]) * (k + 1) / len(ws)
                words.append({"w": w, "s": round(s, 3), "e": round(e, 3)})
        state["chunks"].append(words)
        write_json(path, state, compact=True)
    return [w for c in state["chunks"] for w in c]


def detect_language(audio: np.ndarray, report) -> str:
    """The video's main language: Whisper's language guess on 30 s windows at a sixth, half and five sixths of the
    way through, summed, so an intro in another language or a stretch of music does not decide it."""
    total, n = {}, len(audio)
    if n < 400:
        return "en"
    for f in ((0.5,) if n < 60 * SR else (1 / 6, 0.5, 5 / 6)):
        a = max(0, min(n - 30 * SR, int(f * n) - 15 * SR))
        for k, v in language_probs(audio[a:a + 30 * SR], report).items():
            total[k] = total.get(k, 0.0) + v
    return max(total, key=total.get) if total else "en"


def language_probs(audio: np.ndarray, report=lambda frac, msg: None) -> dict:
    """Whisper's guess at the language of up to 30 s of audio: probability by language code."""
    if not len(audio):
        return {}
    if len(audio) < 400:
        audio = np.pad(audio, (0, 400 - len(audio)))
    import sys
    import mlx.core as mx
    from mlx_whisper.audio import N_FRAMES, log_mel_spectrogram, pad_or_trim
    hold(asr_model(report))
    model = sys.modules["mlx_whisper.transcribe"].ModelHolder.model
    mel = log_mel_spectrogram(audio[:30 * SR], n_mels=model.dims.n_mels)
    return model.detect_language(pad_or_trim(mel, N_FRAMES, axis=-2).astype(mx.float16))[1]


def foreign_sentences(words: list[dict], audio: np.ndarray, main: str, vocab: set[str], cancel=None) -> dict:
    """Sentences the main transcription wrote in another language. Told to transcribe English, Whisper
    sometimes writes a French or Spanish line as it is spoken instead of leaving a gap for other_languages to
    find. A sentence with letters English does not use, or few dictionary words, is listened to again, and its
    words are tagged when it is another language. Returns seconds of speech per language found."""
    if main != "en" or not vocab or len(audio) < 400:
        return {}
    found = {}
    for s in build_sentences(words):
        check_cancel(cancel)
        ws = words[s["w0"]:s["w1"] + 1]
        toks = [t for w in ws for t in re.findall(r"[^\W\d_]+", w["w"].lower())]
        if len(toks) < 3 or s.get("lang"):
            continue
        odd = any(not c.isascii() for t in toks for c in t)
        if not odd and sum(t in vocab for t in toks) >= 0.6 * len(toks):
            continue
        seg = audio[int(s["s"] * SR):int(s["e"] * SR) + SR // 4]
        if len(seg) < 400:
            continue
        probs = language_probs(seg)
        if not probs:
            continue
        lang = max(probs, key=probs.get)
        if lang != main and probs[lang] >= 0.5:
            for w in ws:
                w["lang"] = lang
            found[lang] = round(found.get(lang, 0.0) + s["e"] - s["s"], 1)
    return found


def _trim_silent_edges(db, on, off):
    """Keep an ASR timestamp inside digital silence from masquerading as speech.

    Limit the adjustment to the margins of a confidently audible word. Use
    complete 20 ms windows and leave a further 20 ms on each side. Room tone,
    a quiet speaker, uncertain levels or a short dip retain the original guard.
    """
    a, b = max(0, int(on / HOP)), min(len(db), int(off / HOP) - 1)
    if b - a < 8 or (db[a] > -70 and db[b-1] > -70):
        return on, off
    levels = db[a:b]
    if not levels.max() > -42:
        return on, off
    active = np.flatnonzero(levels > -70)
    lead, trail = int(active[0]), len(levels) - 1 - int(active[-1])
    if lead >= 6:
        on = round(min(on + LEAD, (a + lead - 2) * HOP), 3)
    if trail >= 6:
        off = round(max(off - LEAD, (b - trail + 3) * HOP), 3)
    return on, off


def add_cut_points(words: list[dict], db: np.ndarray, duration: float) -> list[dict]:
    """For every gap between words, the quietest 10 ms point (searched slightly into the neighbouring
    words, since Whisper's word edges are only accurate to about 0.1 s). Then where each word's sound
    starts and ends ("on", "off"), never past the quiet points on either side."""
    for k, w in enumerate(words):
        nxt = words[k + 1]["s"] if k + 1 < len(words) else min(duration, w["e"] + 0.5)
        lo, hi = w["e"] - 0.06, max(w["e"] - 0.06, nxt + 0.06)
        if k + 1 < len(words):
            hi = min(hi, words[k + 1]["e"] - 0.02)
        lo = max(w["s"] + 0.02, lo)
        if k:
            lo = max(lo, words[k - 1]["cut_after"])
        hi = max(lo, hi)
        lo = min(lo, hi)
        w["cut_after"], w["cut_db"] = quietest(db, lo, hi)
    for k, w in enumerate(words):
        before, level = ((words[k - 1]["cut_after"], words[k - 1]["cut_db"]) if k
                         else quietest(db, max(0.0, w["s"] - 0.5), w["s"]))
        on = round(max(before, sound_edge(db, w["s"], w["s"] - LEAD, level + RISE)), 3)
        off = round(min(w["cut_after"], sound_edge(db, w["e"], w["e"] + TAIL, w["cut_db"] + RISE)), 3)
        w["on"], w["off"] = _trim_silent_edges(db, min(on, off), off)
    return words


def sound_edge(db: np.ndarray, t: float, limit: float, quiet: float) -> float:
    """Walking from t toward limit, the first point where the level stays at or below `quiet` for 30 ms:
    where a word's sound ends (walking on from Whisper's end) or starts (walking back from its start);
    limit when it never does. Level block i covers i * HOP to i * HOP + 0.02 s."""
    step = 1 if limit > t else -1
    i, stop = int(t / HOP), int(limit / HOP)
    while i != stop and 0 < i < len(db) - 1:
        if db[i] <= quiet and db[i + step] <= quiet:
            return max(t, i * HOP) if step > 0 else min(t, i * HOP + 0.02)
        i += step
    return limit


# what Whisper says over music, applause or silence in other languages (subtitle credits, "to be continued")
HALLUCINATED = ("продолжение следует", "субтитр", "sous-titr", "applaudissements", "untertitel", "字幕", "ご視聴",
                *CREDITS, "subtítulos", "legendas", "napisy", "bedankt voor het kijken", "grazie per la visione")


def other_languages(audio: np.ndarray, db: np.ndarray, words: list[dict], path: Path, scan, report, main: str = "en",
                    cancel=None) -> tuple[list[dict], dict]:
    """Speech in languages other than the video's main one, found in the stretches between its words: the main
    pass leaves dialogue in another language out. A sample of the longer stretches is checked first, and all
    of them only when the sample hears another language (or scan=True). Returns the found words, tagged
    with "lang", and seconds of speech per language."""
    import mlx_whisper
    dur = len(audio) / SR
    edges = [0.0] + [x for w in words for x in (w["s"], w["e"])] + [dur]
    silent = np.percentile(db, 90) - 30  # dB: no one speaks in a stretch that stays under this
    gaps = [[round(a, 2), round(b, 2)] for a, b in zip(edges[::2], edges[1::2])
            if b - a >= 1.0 and np.percentile(db[int(a / HOP):int(b / HOP)], 90) > silent]
    if scan is False or not gaps:
        return [], {}
    state = read_json(path)
    if not state or state.get("gaps") != gaps:
        state = {"gaps": gaps, "done": {}}
    long = sorted((g for g in gaps if g[1] - g[0] >= 1.5), key=lambda g: g[0])
    sample = [[a, min(b, a + 8.0)] for a, b in long[::max(1, len(long) // 8)][:8]] if scan is None else gaps
    model = asr_model(report)

    def hear(g):
        key = f"{g[0]:.2f}-{g[1]:.2f}"
        if key not in state["done"]:
            a, b = g
            ws, lang = [], None
            if b - a <= CHUNK:  # telling the language is much faster than writing the words, and only another one's are kept
                clip = audio[int(a * SR):int(b * SR)]
                heard = language_probs(np.pad(clip, (0, max(0, 30 * SR - len(clip)))))
                lang = max(heard, key=heard.get)
            cur = b if lang == main else a
            while cur < b - 0.05:
                check_cancel(cancel)
                nxt = min(b, cur + CHUNK)
                seg_audio = audio[int(cur * SR):int(nxt * SR)]
                if len(seg_audio) < 400:
                    break
                r = mlx_whisper.transcribe(seg_audio, path_or_hf_repo=model, language=lang,
                                           word_timestamps=True, **DECODE)
                chunk_lang = lang or r.get("language")
                before_n = len(ws)
                for seg in r["segments"]:
                    first = True
                    for x in seg.get("words", []):
                        text = x["word"].strip()
                        if not text:
                            continue
                        if chunk_lang in TIGHT:
                            text = text.translate(FULL_WIDTH)
                        elif not first and ws and not x["word"][:1].isspace():
                            ws[-1].update(w=ws[-1]["w"] + text, e=round(x["end"] + cur, 3),
                                          p=min(ws[-1]["p"], round(x["probability"], 3)))
                            continue
                        ws.append({"w": text, "s": round(x["start"] + cur, 3), "e": round(x["end"] + cur, 3),
                                   "p": round(x["probability"], 3)})
                        first = False
                if len(ws) > before_n and not lang:
                    lang = chunk_lang
                cur = nxt
            state["done"][key] = {"lang": lang, "words": ws}
            write_json(path, state, compact=True)
        return state["done"][key]

    def foreign(h):  # three words or more, heard with some confidence, and not one of Whisper's stock phrases
        ws = h["words"]
        text = join(w["w"] for w in ws).lower()
        return (h["lang"] not in (None, main) and len(ws) >= 3 and float(np.mean([w["p"] for w in ws])) >= 0.6
                and not any(x in text for x in HALLUCINATED))

    for k, g in enumerate(sample):
        report(k / max(1, len(sample)) * 0.3, "listening for other languages")
        if scan is None and foreign(hear(g)):  # a few seconds tell the language; then every stretch in full
            sample = gaps
            break
    else:
        if scan is None:
            return [], {}
    found, seconds = [], {}
    for k, g in enumerate(sample):
        report(0.3 + 0.7 * k / len(sample), f"other languages: stretch {k + 1} of {len(sample)}")
        h = hear(g)
        if foreign(h):
            found += [{**w, "lang": h["lang"]} for w in h["words"]]
            seconds[h["lang"]] = round(float(seconds.get(h["lang"], 0) + h["words"][-1]["e"] - h["words"][0]["s"]), 1)
    return found, seconds


LONG = 8.0  # seconds: a Chinese or Japanese sentence this long also ends at its next comma


def build_sentences(words: list[dict]) -> list[dict]:
    sentences = []
    first = sentence_start = 0
    for k, w in enumerate(words):
        gap = words[k + 1]["s"] - w["e"] if k + 1 < len(words) else 0.0
        other = k + 1 < len(words) and words[k + 1].get("lang") != w.get("lang")  # a sentence keeps to one language
        # A pause can subdivide a long sentence. Keep its existing punctuation boundaries.
        clause = w["w"].endswith(("，", "；")) and w["e"] - words[sentence_start]["s"] >= LONG
        if re.search(r"[.?!。？！][\"')\]」”]*$", w["w"]) or gap > 1.2 or other or clause or k + 1 == len(words):
            sentence_start = k+1
        elif not w.get("pause_after"):
            continue
        sentences.append({"i": len(sentences), "s": words[first]["s"], "e": w["e"], "w0": first, "w1": k,
                          "text": join(v["w"] for v in words[first:k+1]), "gap_after": round(gap, 2),
                          **({"lang": w["lang"]} if w.get("lang") else {})})
        first = k+1
    return sentences


def tagger(cancel=None) -> str:
    """The Apple Vision helper that tags pictures, compiled from tags.swift on first use."""
    return compile_swift("tags.swift", "tags", "tagging shots", cancel=cancel)


def tag_shots(src: Path, shots: list[dict], hdr: str | None = None, cancel=None) -> list[dict]:
    """What each shot's middle picture shows, by Apple Vision on this Mac: scene labels, the text on screen
    (slides, signs, titles, read in English and Chinese), and how many people and faces."""
    check_cancel(cancel)
    times = [round((s["s"] + s["e"]) / 2, 2) for s in shots]
    with tempfile.TemporaryDirectory() as tmp:
        def grab(k: int):
            args, hold = held_frame(src, times[k])
            capture([ffmpeg(), "-v", "error", *args, "-frames:v", "1", "-vf", f"{hold},scale=640:-2{sdr(hdr)},{JPEG}",
                     "-q:v", "3", f"{tmp}/{k:05d}.jpg"], cancel=cancel)
        with ThreadPoolExecutor(4) as ex:
            list(ex.map(grab, range(len(times))))
        paths = [f"{tmp}/{k:05d}.jpg" for k in range(len(times))]
        have = [q for q in paths if Path(q).exists()]
        lines = capture([tagger(cancel)], input="\n".join(have), cancel=cancel, text=True, check=True,
                               env={**os.environ, "FRAMX_OCR_LANGUAGES": "en-US,zh-Hans"}).stdout.splitlines()
    seen = dict(zip(have, (json.loads(x) for x in lines)))
    out = []
    for q in paths:
        v = seen.get(q, {})
        out.append({"labels": [n.replace("_", " ") for n, _ in v.get("labels", [])],
                    "text": " / ".join(v.get("text", []))[:240], "people": v.get("people", 0), "faces": v.get("faces", 0),
                    **{key: v[key] for key in ("lower_third", "clear_caption_band") if key in v}})
    return out


def shots_with_tags(src: Path, info: dict, path: Path, cancel=None) -> list[dict]:
    """The shots, found once and each tagged once; both kept in shots.json."""
    check_cancel(cancel)
    shots = _cached(path, lambda: shot_changes.shots(src, info, cancel) if info["width"] else [])
    if shots and any("tags" not in s for s in shots):
        try:
            tags = tag_shots(src, shots, info.get("hdr"), cancel)
        except (RuntimeError, subprocess.CalledProcessError, json.JSONDecodeError):
            return shots  # without Swift or Vision the shots stay untagged
        shots = [{**s, "tags": t} for s, t in zip(shots, tags)]
        write_json(path, shots, compact=True)
    return shots


def measure_shots(src: Path, info: dict, out: Path, shots: list[dict], report=lambda frac, msg: None, cancel=None):
    """The shots' motion, sharpness and exposure, measured into motion.json unless that is done. A picture ffmpeg
    cannot decode leaves the index without them; the shots listing then says why."""
    from . import motion
    try:
        motion.ensure(src, info, out, shots, cancel, report)
    except RuntimeError:
        pass


def embed_shots(src: Path, info: dict, out: Path, shots: list[dict], report=lambda frac, msg: None, cancel=None):
    """With the optional extra visual, the vectors of the shots' keyframes that let search find shots by what they
    show, made into visual.npy unless that is done. Without a network for the model's first download, or with a
    picture ffmpeg cannot decode, the index stays without them and search tries again."""
    from . import visual
    try:
        visual.ensure(src, info, out, shots, cancel, report)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        pass


def background(what: str, src: Path, work) -> threading.Thread:
    """Run work() in a thread of its own. A failure there leaves the index usable without what it makes, as a picture
    ffmpeg cannot decode does, and is logged on stderr (the MCP server's log)."""
    def run():
        try:
            work()
        except CancelledError:
            pass
        except Exception:  # noqa: BLE001
            print(f"framx: {what} of {src.name} failed; the index stays usable without it", file=sys.stderr)
            traceback.print_exc()
    thread = threading.Thread(target=run, name=f"framx {what}", daemon=True)
    thread.start()
    return thread


def measure_slots() -> list[Path]:
    """The two lock files that cap the measurements running on this Mac, each decoding a whole video, at two, whichever
    framx process runs them (each agent session, app run and benchmark run starts its own). Per user, in /tmp, as
    asr_lock."""
    return [Path(f"/tmp/framx-measure-{os.getuid()}-{k}.lock") for k in (0, 1)]


@contextmanager
def measuring(cancel=None):
    """Hold a free one of measure_slots, waiting while all are taken. A lock on a file opened apart from others also
    keeps out the threads of this process."""
    files = [open(path, "w") for path in measure_slots()]
    try:
        while True:
            for f in files:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    continue
                yield  # closing the file releases the lock
                return
            check_cancel(cancel)
            time.sleep(0.2)
    finally:
        for f in files:
            f.close()


def measure_noted(src: Path, info: dict, out: Path, shots: list[dict], cancel=None):
    """The shots' measurements (motion.json), then their own time in the index's meta.json as motion_seconds. At
    most two run at once on this Mac, so indexing many videos in a row, in one session or several, does not decode
    them all together; a reader that comes first measures the video itself."""
    from . import motion
    with measuring(cancel):
        m = motion.ensure(src, info, out, shots, cancel)
    if m:
        with lock(out / "build.lock", cancel=cancel):
            if meta := read_json(out / "meta.json"):
                write_json(out / "meta.json", {**meta, "motion_seconds": m["seconds"]}, compact=True)


def shots_measured(src: Path, info: dict, out: Path, cancel=None) -> tuple[list[dict], threading.Thread]:
    """shots_with_tags, then the thread that measures them, which goes on while Whisper runs and, in index_video,
    after it returns; readers wait for it on motion.lock."""
    shots = shots_with_tags(src, info, out / "shots.json", cancel)
    return shots, background("measuring the shots", src, lambda: measure_noted(src, info, out, shots, cancel))


# --- the cloud vote ---

def norm(w: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", w.lower().replace("'", "").replace("’", "")) if t]


def flat(words: list[dict]) -> tuple[list[str], list[int]]:
    toks, owner = [], []
    for k, w in enumerate(words):
        for t in norm(w["w"]):
            toks.append(t)
            owner.append(k)
    return toks, owner


def best(cand: list[str], got: list[str]) -> float:
    n = len(cand)
    return max((difflib.SequenceMatcher(None, cand, got[k:k + n + 1], autojunk=False).ratio()
                for k in range(max(1, len(got) - n + 1))), default=0.0)


def plausible(new: str, old: str, nxt: str) -> bool:
    """A replacement that keeps the old word's first letter (a mishearing keeps the onset, while a
    cloud model asked about a short clip may hear a different word altogether), of about its length,
    and not the old word merged with the next one."""
    return (new[:1] == old[:1] and 0.6 <= len(new) / max(1, len(old)) <= 1.7
            and not (nxt and new.endswith(nxt) and len(new) > len(nxt)))


def third_word(left: str | None, right: str | None, got: list[str]) -> str | None:
    """The cloud's word after the same left neighbour or before the same right neighbour, if that gives
    exactly one word. One side is enough, since a short clip often changes the words at its edges."""
    cands = {got[k] for k in range(len(got))
             if (left and k > 0 and got[k - 1] == left) or (right and k + 1 < len(got) and got[k + 1] == right)}
    return cands.pop() if len(cands) == 1 else None


def clips_for(spans: list[tuple[float, float]]) -> list[dict]:
    """Group spans (with CONTEXT seconds on each side) into clips of at most MAX_CLIP seconds."""
    clips = []
    for n, (a, b) in enumerate(spans):
        t0, t1 = max(0.0, a - CONTEXT), b + CONTEXT
        if clips and t0 <= clips[-1]["t1"] and t1 - clips[-1]["t0"] <= MAX_CLIP:
            clips[-1]["t1"] = max(clips[-1]["t1"], t1)
            clips[-1]["items"].append(n)
        else:
            clips.append({"t0": t0, "t1": t1, "items": [n]})
    return clips


def vote(A: list[dict], B: list[dict], listen) -> tuple[list[dict], dict]:
    """Merge decode A (timed) and decode B where they disagree, by the cloud's transcript of each stretch."""
    at, ao = flat(A)
    bt, bo = flat(B)
    ops = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, at, bt, autojunk=False).get_opcodes():
        kind = "equal" if op == "equal" else "replace"
        if kind == "replace" and ops and ops[-1][0] == "replace":
            ops[-1][2], ops[-1][4] = i2, j2
        else:
            ops.append([kind, i1, i2, j1, j2])
    # Expand every disagreement block until neither edge splits a multi-token word in A or B.
    changed = True
    while changed:
        changed = False
        idx = 0
        while idx < len(ops):
            if ops[idx][0] != "replace":
                idx += 1
                continue
            _, i1, i2, j1, j2 = ops[idx]
            if idx > 0 and ((0 < i1 < len(ao) and ao[i1 - 1] == ao[i1])
                            or (0 < j1 < len(bo) and bo[j1 - 1] == bo[j1])):
                prev = ops[idx - 1]
                if prev[0] == "equal":
                    prev[2] -= 1
                    prev[4] -= 1
                    ops[idx][1] -= 1
                    ops[idx][3] -= 1
                    if prev[1] == prev[2]:
                        ops.pop(idx - 1)
                        idx -= 1
                else:
                    ops[idx - 1][2], ops[idx - 1][4] = i2, j2
                    ops.pop(idx)
                    idx -= 1
                changed = True
                continue
            if idx + 1 < len(ops) and ((0 < i2 < len(ao) and ao[i2 - 1] == ao[i2])
                                       or (0 < j2 < len(bo) and bo[j2 - 1] == bo[j2])):
                nxt = ops[idx + 1]
                if nxt[0] == "equal":
                    nxt[1] += 1
                    nxt[3] += 1
                    ops[idx][2] += 1
                    ops[idx][4] += 1
                    if nxt[1] == nxt[2]:
                        ops.pop(idx + 1)
                else:
                    ops[idx][2], ops[idx][4] = nxt[2], nxt[4]
                    ops.pop(idx + 1)
                changed = True
                continue
            if idx > 0 and ops[idx - 1][0] == "replace":
                ops[idx - 1][2], ops[idx - 1][4] = i2, j2
                ops.pop(idx)
                changed = True
                continue
            idx += 1
    ops = [tuple(o) for o in ops]
    canon = lambda ts: "".join(SAME.get(t, t).replace(" ", "") for t in ts if t not in DISCOURSE)
    regions, pick = [], {}
    for op, i1, i2, j1, j2 in ops:
        if op == "equal":
            continue
        # Spelling ("pre rendering" / "prerendering", "8" / "eight"), fillers and discourse words
        # ("um", "you know"): many disagreements, none of which changes a caption.
        if canon(at[i1:i2]) == canon(bt[j1:j2]):
            pick[(i1, i2, j1, j2)] = "A"
            continue
        wa, wb = sorted({ao[i] for i in range(i1, i2)}), sorted({bo[j] for j in range(j1, j2)})
        times = [A[k][x] for k in wa for x in "se"] + [B[k][x] for k in wb for x in "se"]
        if max(times) - min(times) > MAX_CLIP:  # a long stretch only one decode filled: a hallucination
            pick[(i1, i2, j1, j2)] = "A" if i2 - i1 <= j2 - j1 else "B"
            continue
        regions.append({"ops": (i1, i2, j1, j2), "t0": min(times), "t1": max(times)})
    clips = clips_for([(r["t0"], r["t1"]) for r in regions])
    heard = listen([(c["t0"], c["t1"]) for c in clips])

    third = {}
    for c, text in zip(clips, heard):
        got = [] if isinstance(text, Exception) else [t for w in text.split() for t in norm(w)]
        raw = {} if isinstance(text, Exception) else {"".join(norm(w)): w.strip(".,!?;:\"'") for w in text.split()}
        for r in (regions[n] for n in c["items"]):
            i1, i2, j1, j2 = r["ops"]
            sa = best(at[max(0, i1 - 2):i2 + 2], got) if got else 0.0
            sb = best(bt[max(0, j1 - 2):j2 + 2], got) if got else 0.0
            side = "A" if sa > sb + 0.02 else "B" if sb > sa + 0.02 else ("A" if i2 - i1 <= j2 - j1 else "B")
            # Both decodes heard a different single word, Whisper was unsure (p < 0.7), and the cloud
            # hears a third word: take it. Without the p condition it replaced sure words too, and on
            # longer stretches the cloud's own words did worse than the vote.
            if i2 - i1 == 1 and j2 - j1 == 1 and A[ao[i1]]["p"] < 0.7:
                nxt = at[i2] if i2 < len(at) else ""
                w = third_word(at[i1 - 1] if i1 else None, nxt or None, got)
                if w and w not in (at[i1], bt[j1]) and plausible(w, at[i1], nxt):
                    side, third[r["ops"]] = "cloud", raw.get(w, w)
            pick[r["ops"]] = side

    out, taken_a, taken_b = [], set(), set()
    for op, i1, i2, j1, j2 in ops:
        side = "A" if op == "equal" else pick[(i1, i2, j1, j2)]
        if side == "cloud":  # one word: A's timing, the cloud's spelling
            k = ao[i1]
            if k not in taken_a:
                taken_a.add(k)
                out.append(dict(A[k], w=third[(i1, i2, j1, j2)] + re.search(r"[.,!?;:]*$", A[k]["w"]).group(), src="cloud"))
            continue
        if side == "A":
            idx = sorted({ao[i] for i in range(i1, i2)} - taken_a)
            taken_a.update(idx)
            out += [A[k] for k in idx]
            continue
        idx = sorted({bo[j] for j in range(j1, j2)} - taken_b)
        taken_b.update(idx)
        new = [dict(B[k], src="vote") for k in idx]
        if new:  # B's times are approximate: spread its words over A's gap
            t0 = out[-1]["e"] if out else max(0.0, new[0]["s"])
            t1 = A[ao[i2]]["s"] if i2 < len(ao) else t0 + 0.3 * len(new)
            step = max(0.0, t1 - t0) / len(new)
            new = [dict(w, s=round(t0 + step * n, 3), e=round(t0 + step * (n + 1), 3)) for n, w in enumerate(new)]
        out += new
    for w in out:  # words from B have no probability; the vote stands in for it
        w.setdefault("p", 1.0)
    return out, {"disagreements": len(regions), "clips": len(clips), "cloud_words": len(third),
                 "seconds": sum(c["t1"] - c["t0"] for c in clips),
                 "failed": [str(t) for t in heard if isinstance(t, Exception)]}


def check_rare(words: list[dict], listen, targets: dict, vocab: set[str]) -> dict:
    """Errors both decodes share leave no disagreement. Words Whisper was unsure of (p < 0.6) that are
    neither dictionary words nor names get a cloud listen, and are replaced where the cloud hears
    another word of similar length between the same neighbours."""
    common = lambda k: k in vocab or (k.endswith("s") and k[:-1] in vocab)
    ks = ["".join(norm(w["w"])) for w in words]
    idx = [k for k, w in enumerate(words) if w.get("p", 1.0) < 0.6 and not w.get("src") and len(ks[k]) >= 4
           and not common(ks[k]) and ks[k] not in targets]
    clips = clips_for([(words[k]["s"], words[k]["e"]) for k in idx])
    heard = listen([(c["t0"], c["t1"]) for c in clips])
    changed = 0
    for c, text in zip(clips, heard):
        if isinstance(text, Exception):
            continue
        got = [t for w in text.split() for t in norm(w)]
        raw = {"".join(norm(w)): w.strip(".,!?;:\"'") for w in text.split()}
        for k in (idx[n] for n in c["items"]):
            left = ks[k - 1] if k and ks[k - 1] else None
            right = ks[k + 1] if k + 1 < len(ks) and ks[k + 1] else None
            w = third_word(left, right, got)
            if w and w != ks[k] and plausible(w, ks[k], right or ""):
                words[k] = dict(words[k], w=raw.get(w, w) + re.search(r"[.,!?;:]*$", words[k]["w"]).group(), src="cloud")
                changed += 1
    return {"clips": len(clips), "seconds": sum(c["t1"] - c["t0"] for c in clips), "checked": len(idx),
            "changed": changed, "failed": [str(t) for t in heard if isinstance(t, Exception)]}


# --- names ---

def key(w: str) -> str:
    return re.sub(r"[^a-z0-9]", "", w.lower())


def name_targets(names: list[str], vocab: set[str]) -> dict[str, str]:
    """Spellings worth enforcing: CamelCase words, and capitalized words of 4+ letters that are not
    dictionary words."""
    out = {}
    for t in (t.strip(".,;:!?'\"") for name in names for t in name.split()):
        if "-" in t or not t[:1].isalpha() or any(c.isdigit() for c in t):
            continue
        k = key(t)
        plural_of_word = k.endswith("s") and k[:-1] in vocab
        if len(k) >= 4 and (re.search(r"[a-z][A-Z]", t) or (k not in vocab and not plural_of_word)):
            out[k] = t
    return out


def correct(words: list[dict], targets: dict[str, str], vocab: set[str], spans=(2, 1)) -> tuple[list[dict], list[str]]:
    """Replace one or two transcript words whose letters nearly match a name ("Lama Index" -> LlamaIndex).
    Two words only when the first is capitalized and the second is not a small word, so "like in" never
    becomes LinkedIn; plurals and possessives of a name stay as they are."""
    out, changes, k = [], [], 0
    while k < len(words):
        for n in spans:
            span = words[k:k + n]
            s = "".join(key(w["w"]) for w in span)
            if len(span) < n or not s:
                continue
            if n == 2 and (not span[0]["w"][:1].isupper() or key(span[1]["w"]) in SMALL
                           or any(key(w["w"]) in targets for w in span)):
                continue
            hit = None
            if n == 1 and s in targets:
                spelling = targets[s]
                hit = spelling if span[0]["w"].strip(".,!?;:") != spelling else None
            else:
                for t, spelling in targets.items():
                    if s in (t + "s", t + "es") or (n == 1 and s in vocab):
                        continue
                    one_letter = len(s) == len(t) >= 5 and sum(a != b for a, b in zip(s, t)) == 1
                    if one_letter or difflib.SequenceMatcher(None, s, t).ratio() >= 0.85:
                        hit = spelling
                        break
            if hit:
                tail = re.search(r"[.,!?;:]*$", span[-1]["w"]).group()
                out.append(dict(span[0], w=hit + tail, e=span[-1]["e"], src="name"))
                changes.append(f"{' '.join(w['w'] for w in span)} -> {hit + tail}")
                k += n
                break
        else:
            out.append(words[k])
            k += 1
    return out, changes


def correct_phrases(words: list[dict], phrases: list[str]) -> tuple[list[dict], list[str]]:
    """Fix one word of a multi-word name when the others match exactly ("Gillian Lynn" -> "Gillian Lynne").
    Names that are dictionary words (the macOS word list has Lynne) never become one-word targets, so the
    words around them decide; a possessive keeps its 's."""
    words, changes = list(words), []
    for phrase in phrases:
        parts = [p.strip(".,;:!?'\"") for p in phrase.split()]
        keys = [key(p) for p in parts]
        if len(parts) < 2 or not all(keys):
            continue
        for k in range(len(words) - len(parts) + 1):
            got = [re.match(r"^(.*?)((?:'s|’s)?)([.,!?;:]*)$", w["w"]).groups() for w in words[k:k + len(parts)]]
            off = [j for j, (stem, _, _) in enumerate(got) if key(stem) != keys[j]]
            if len(off) != 1:
                continue
            j = off[0]
            stem, poss, tail = got[j]
            if len(key(stem)) < 3 or difflib.SequenceMatcher(None, key(stem), keys[j]).ratio() < 0.8:
                continue
            words[k + j] = dict(words[k + j], w=parts[j] + poss + tail, src="name")
            changes.append(f"{stem + poss + tail} -> {parts[j] + poss + tail}")
    return words, changes


# --- the build ---

def asr_lock() -> Path:
    """The lock every Whisper run on this Mac takes, whatever FRAMX_CACHE each process has (a benchmark gives each run its
    own): the model takes much of the GPU's memory, and several at once can run the Mac out of it. Per user, in /tmp, as macOS's
    per-user TMPDIR is missing from the stripped environments agents and apps start servers with."""
    return Path(f"/tmp/framx-asr-{os.getuid()}.lock")


@contextmanager
def lock(path: Path, on_wait=lambda: None, cancel=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        reported = False
        while True:
            check_cancel(cancel)
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if not reported:
                    on_wait()
                    reported = True
                if cancel is None:
                    fcntl.flock(f, fcntl.LOCK_EX)
                    break
                cancel.wait(0.1)
        check_cancel(cancel)
        yield


@contextmanager
def asr(on_wait=lambda: None, cancel=None):
    """Hold the Mac's one Whisper slot, and free the model when done."""
    with lock(asr_lock(), on_wait, cancel):
        try:
            yield
        finally:
            release_model()


def _phrases(words, sentences, db):
    count = phrasing.refine(words, sentences, db, HOP)
    if count:
        sentences = build_sentences(words)
    return sentences, {"pause_breaks": count, "n_sentences": len(sentences)}


def cached_phrases(src, report, cancel):
    """Upgrade old transcripts once from local audio. Keep word keys, review fixes and cloud results."""
    out = index_dir(src)
    with lock(out / "build.lock", lambda: report(0, "waiting for another build of this video"), cancel):
        meta = read_json(out / "meta.json")
        if not meta or meta.get("version") != VERSION or "pause_breaks" in meta:
            return
        sentences = read_json(out / "sentences.json")
        if not phrasing.needed(meta, sentences):
            return
        report(.1, "Finding pauses in long passages on this Mac")
        words = read_json(out / "words.json")
        db = energy_db(load_audio(src, cancel))
        sentences, stats = _phrases(words, sentences, db)
        check_cancel(cancel)
        if index_dir(src) != out:
            raise ValueError("The recording changed while checking pauses. Reopen it and try again.")
        if stats["pause_breaks"]:
            write_json(out / "words.json", words, compact=True)
            write_json(out / "sentences.json", sentences, compact=True)
        write_json(out / "meta.json", {**meta, **stats}, compact=True)


def restore_words(src):
    """Correct a transcript from before framx 0.10 once, from what Whisper heard then. Words such as "music" were taken for sounds also
    where someone says them, and a guess such as "Thank you." stood for music. Other words, review fixes and cloud results stay.
    edit.Index does this before anyone counts the words. Unsaved changes in Studio have counted them, so theirs stay as they are, and
    so does a transcript for now while the recording is transcribed anew or its sound cannot be read.
    `sounds` in meta.json keeps each correction: its second, the words, and whether they are back or gone."""
    from . import drafts
    out = index_dir(src)

    def building():
        raise BlockingIOError
    with suppress(OSError, RuntimeError), lock(out / "sounds.lock"), lock(out / "build.lock", building):
        meta, words = read_json(out / "meta.json"), read_json(out / "words.json")
        if not meta or "sounds" in meta:
            return
        chunks = (read_json(out / "pass_a.json") or {}).get("chunks") or []
        doubted = {w["s"] for chunk in chunks if 0 < len(chunk) < 3 and chunk[0].get("p", 1) < GUESSED for w in chunk}
        kept = [w for w in words if w["s"] not in doubted or w.get("src")]
        gone = {w["s"] for w in words} - {w["s"] for w in kept}
        lost = [w for chunk in chunks for w in chunk if NON_SPEECH.match(w["w"]) and not _sound(w) and w["s"] not in doubted
                and not any(v["s"] < (w["s"] + w["e"]) / 2 < v["e"] for v in kept)]
        if (lost or len(kept) < len(words)) and drafts.count_words(src):
            lost, gone = [], ()
        elif lost or len(kept) < len(words):
            near = lambda rows: [tuple(w and w["s"] for w in three) for three in zip([None, *rows], rows, [*rows[1:], None])]
            before, words = set(near(words)), sorted(kept + lost, key=lambda w: w["s"])
            db = energy_db(load_audio(src))
            fresh = add_cut_points([dict(w) for w in words], db, meta["duration"] or len(db) * HOP) if words else []
            words = [w if three in before else edges for w, edges, three in zip(words, fresh, near(words))]  # only beside a change
            sentences = build_sentences(words)
            write_json(out / "words.json", words, compact=True)
            write_json(out / "sentences.json", sentences, compact=True)
            meta |= {"n_sentences": len(sentences), "n_words": len(words), "speech_seconds": round(sum(w["e"] - w["s"] for w in words), 1)}
        corrected = [[w["s"], w["w"], True] for w in lost] + [[chunk[0]["s"], join(w["w"] for w in chunk), False]
                                                              for chunk in chunks if len(chunk) < 3 and any(w["s"] in gone for w in chunk)]
        write_json(out / "meta.json", {**meta, "sounds": sorted(corrected)}, compact=True)


def _reusable(src, old: dict | None, names, use_cloud, other_langs, speech: bool, language: str | None) -> bool:
    return bool(current(old, src) and names is None and use_cloud is None and other_langs is None
                and old.get("speech", True) == speech and language in (None, old.get("language"))
                and ("language_detected" in old or not speech) and ("tagged" in old or not old.get("width"))
                and ("other_languages" in old or not speech))


def build(video, names=None, use_cloud=None, report=lambda frac, msg: None, speech=None, other_langs=None,
          language=None, cancel: threading.Event | None = None, wait=True) -> dict:
    """Index a video and return the index's meta. With names, use_cloud and speech all None, an existing
    index is returned as it is. Otherwise stages done before (transcripts, shots, cloud replies) are reused,
    and names=None keeps the earlier names. speech=False skips transcription, for footage without talk:
    the index then holds the shots only. other_langs: look for speech in other languages between the main
    language's words (None: when a sample hears some, True: always, False: never). language: the main spoken
    language as a code such as "en" or "zh"; None detects it. report(fraction, message) receives progress.
    wait=False returns once the transcript and the tagged shots are ready, as index_video does: the shots'
    measurement and, with the extra visual, the reading of their pictures go on in threads of this process, which
    cancel also stops; shots and search wait for them. Only the extra's first use reads the pictures here, so that
    report shows the download of its model. meta.json's build_seconds is the time until the transcript and the
    tagged shots were ready either way; the meta returned adds call_seconds, the time this call took, which
    summary reports."""
    check_cancel(cancel)
    src = Path(video).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"{video}: no such file")
    out = index_dir(src)
    glossary = memory.glossary()  # spellings the user kept in review; used here only, never sent as hints
    old = read_json(out / "meta.json")
    want_speech = (old.get("speech", True) if old else True) if speech is None else speech
    if (want_speech and old and "pause_breaks" not in old
            and _reusable(src, old, names, use_cloud, other_langs, want_speech, language)):
        cached_phrases(src, report, cancel)
        old = read_json(out / "meta.json")
    if _reusable(src, old, names, use_cloud, other_langs, want_speech, language) and old.get("glossary", []) == glossary:
        return _measured(src, out, {**old, "reused": True}, report, cancel)
    cfg = cloud.config()
    if use_cloud and cfg is None:
        raise ValueError("a cloud check needs FRAMX_CLOUD_BASE_URL, FRAMX_CLOUD_API_KEY and FRAMX_CLOUD_MODEL")
    started = time.time()
    with lock(out / "build.lock", lambda: report(0.0, "waiting for another build of this video"), cancel):
        old = read_json(out / "meta.json")
        want_speech = (old.get("speech", True) if old else True) if speech is None else speech
        if _reusable(src, old, names, use_cloud, other_langs, want_speech, language):
            if old.get("glossary", []) == glossary:
                return _measured(src, out, {**old, "reused": True}, report, cancel)
            return _measured(src, out, respell(out, old, glossary, cancel), report, cancel)
        use_cloud_eff = (cfg is not None) if use_cloud is None else use_cloud
        eff_names = old["names"] if (names is None and old) else (names or [])
        eff_names = list(dict.fromkeys(n.strip() for n in eff_names if n.strip()))
        info = probe(src, cancel=cancel)
        version_file = out / "version"
        form = str(VERSION) + f" sound from {info['starts']['a']}" * (info["starts"]["a"] >= .04)  # see edit.current
        if (version_file.read_text() if version_file.exists() else "") != form:
            for f in out.glob("[!.]*.json"):
                if f.name != "fixes.json":
                    f.unlink()
            version_file.write_text(form)
        with ThreadPoolExecutor(1) as pool:  # shots are found on the CPU and tagged by Vision while Whisper runs on the GPU
            shots_job = pool.submit(shots_measured, src, info, out, cancel)
            a_end = 0.6 if use_cloud_eff else 0.95
            stage = lambda lo, hi, what: (lambda f, msg: report(lo + (hi - lo) * f, f"{what}: {msg}"))
            words, stats, vocab, other, languages, detected = [], {}, dictionary(), [], {}, False
            audio, db, duration = np.zeros(0, np.float32), np.zeros(0, np.float32), 0.0
            if info["audio"] and want_speech:
                report(0.0, "reading the sound")
                audio = load_audio(src, cancel)
                if len(audio) >= 400:
                    db = energy_db(audio)
                    duration = len(audio) / SR
                    # One Whisper at a time on this machine.
                    with asr(lambda: report(0.01, "waiting for another video's transcription"), cancel):
                        if language is None:
                            if old and old.get("speech", True) and "language_detected" in old and old.get("language"):
                                language, detected = old["language"], bool(old["language_detected"])
                            else:
                                report(0.01, "telling the language")
                                check_cancel(cancel)
                                language, detected = detect_language(audio, report), True
                        if language != "en" and use_cloud_eff:  # the cloud check and its dictionary are English
                            use_cloud_eff, a_end = False, 0.95
                        a = decode(audio, chunk_bounds(db, duration), out / "pass_a.json", True, stage(0.02, a_end, "transcribing"),
                                   language, cancel)
                        words = [w for w in a if not _sound(w)]
                        check_cancel(cancel)
                        other, languages = other_languages(audio, db, words, out / "other_languages.json", other_langs,
                                                           stage(a_end, a_end + 0.03, "listening"), language, cancel)
                        if use_cloud_eff:
                            b = decode(audio, chunk_bounds(db, duration, CHUNK / 2), out / "pass_b.json", False,
                                       stage(a_end, 0.9, "second transcription"), language, cancel)
                            b = [w for w in b if not _sound(w)]
                    if use_cloud_eff:
                        report(0.9, f"checking disagreements with {cfg['model']}")
                        listen = _listener(cfg, audio, ", ".join(eff_names), out / "listens.json", cancel)
                        words, stats = vote(words, b, listen)
                        rare = check_rare(words, listen, name_targets(eff_names, vocab), vocab)
                        failed = stats["failed"] + rare["failed"]
                        stats = {"model": cfg["model"], "host": cfg["host"], "disagreements": stats["disagreements"],
                                 "clips": stats["clips"] + rare["clips"], "seconds_sent": round(stats["seconds"] + rare["seconds"], 1),
                                 "cloud_words": stats["cloud_words"] + rare["changed"], "failed": len(failed),
                                 "error": failed[0] if failed else None}
            name_fixes, spell = [], eff_names + [g for g in glossary if g not in eff_names]
            if spell and language not in TIGHT:  # name matching compares spaced words
                words, name_fixes = correct(words, name_targets(spell, vocab), vocab)
                words, more = correct_phrases(words, [n for n in spell if len(n.split()) > 1])
                name_fixes += more
            if other:
                words = sorted(words + other, key=lambda w: w["s"])
            if words and want_speech and (language or "en") == "en" and vocab and len(audio) >= 400:
                with asr(lambda: report(0.95, "waiting for another video's transcription"), cancel):
                    for k, v in foreign_sentences(words, audio, language or "en", vocab, cancel).items():
                        languages[k] = round(languages.get(k, 0.0) + v, 1)
            dur = info["duration"] or duration
            if words:
                words = add_cut_points(words, db, dur)
            report(0.97, "finding and tagging shots")
            shots, measuring = shots_job.result()
        sentences, breaks = _phrases(words, build_sentences(words), db)
        meta = {**info, **breaks, "source": str(src), "version": VERSION, "framx": __version__,
                "asr_model": ASR_MODEL, "asr_decode": DECODE, "language": language or "en",
                "language_detected": detected, "other_languages": languages, "speech": bool(want_speech), "sounds": [],
                "n_words": len(words), "n_shots": len(shots),
                "tagged": sum("tags" in x for x in shots),
                "speech_seconds": round(sum(w["e"] - w["s"] for w in words), 1),
                "unsure_words": sum(w.get("p", 1.0) < 0.3 and not w.get("src") for w in words),
                "names": eff_names, "glossary": glossary, "name_fixes": name_fixes,
                "cloud": {"used": True, **stats, "share_of_source": round(stats["seconds_sent"] / dur, 4) if dur else 0.0}
                if stats else {"used": False},
                "build_seconds": round(time.time() - started, 1)}
        check_cancel(cancel)
        for name, obj in (("words", words), ("sentences", sentences), ("meta", meta)):
            write_json(out / f"{name}.json", obj, compact=True)
    # Outside build.lock, which the measurement takes to note its time in meta.json. The shots' pictures are read after
    # Whisper, not beside it on the GPU.
    if wait:
        if measuring.is_alive():
            report(0.97, "measuring the shots' motion, sharpness and exposure")
        measuring.join()
        check_cancel(cancel)
    from . import visual
    if wait or (visual.available() and visual.model_path(download=False) is None):  # first use: report shows the download
        embed_shots(src, info, out, shots, lambda f, msg: report(0.97 + 0.03 * f, msg), cancel)
    else:
        background("reading the shots' pictures", src, lambda: visual.ensure(src, info, out, shots, cancel))
    report(1.0, "done")
    return {**meta, "call_seconds": round(time.time() - started, 1)}


def respell(out: Path, meta: dict, glossary: list[str], cancel=None) -> dict:
    """Apply a changed glossary to a built index without transcribing again. Spellings that would merge
    two words into one name ("Lama Index" -> LlamaIndex) need index_video with names; a forgotten
    spelling stays in indexes it was applied to until they are built again."""
    words, vocab = read_json(out / "words.json"), dictionary()
    spell = meta["names"] + [g for g in glossary if g not in meta["names"]]
    fixes, more = [], []
    if meta.get("language") not in TIGHT:
        words, fixes = correct(words, name_targets(spell, vocab), vocab, spans=(1,))
        words, more = correct_phrases(words, [n for n in spell if len(n.split()) > 1])
    meta = {**meta, "glossary": glossary, "name_fixes": meta["name_fixes"] + fixes + more}
    sentences = build_sentences(words)
    meta["n_sentences"] = len(sentences)
    check_cancel(cancel)
    for name, obj in (("words", words), ("sentences", sentences), ("meta", meta)):
        write_json(out / f"{name}.json", obj, compact=True)
    return {**meta, "respelled": fixes + more}


def _measured(src: Path, out: Path, meta: dict, report, cancel) -> dict:
    """A built index's meta, once its shots are measured and, with the optional extra visual, their pictures read
    for search (an index from before either gains them here)."""
    shots = read_json(out / "shots.json") or []
    measure_shots(src, meta, out, shots, report, cancel)
    embed_shots(src, meta, out, shots, report, cancel)
    return meta


def _cached(path: Path, fn):
    if not path.exists():
        write_json(path, fn(), compact=True)
    return read_json(path)


def _listener(cfg: dict, audio: np.ndarray, names: str, path: Path, cancel=None):
    """listen(clips) -> the cloud's transcript of each (t0, t1) clip, or the error; replies are kept on
    disk, so a rebuild sends nothing twice."""
    cache = read_json(path) or {}

    def listen(clips):
        keys = [f"{cfg['model']}|{t0:.2f}-{t1:.2f}|{names}" for t0, t1 in clips]
        todo = [(k, c) for k, c in zip(keys, clips) if k not in cache]

        def one(c):
            check_cancel(cancel)
            try:
                return cloud.listen(cfg, audio[int(c[0] * SR):int(c[1] * SR)], names)
            except cloud.CloudError as e:
                return e
        with ThreadPoolExecutor(4) as ex:
            got = dict(zip((k for k, _ in todo), ex.map(one, (c for _, c in todo))))
        cache.update({k: v for k, v in got.items() if isinstance(v, str)})
        write_json(path, cache, compact=True)
        return [cache.get(k, got.get(k)) for k in keys]
    return listen


def summary(meta: dict) -> str:
    size = f", {size_text(meta)}" if meta.get("width") else ""
    size += f" at {meta['fps']:g} fps" if meta.get("fps") else ""
    lines = [f"{Path(meta['source']).name}: {meta['duration']:.1f} s{size}",
             (f"speech: {meta['speech_seconds']:.0f} s in {meta['n_sentences']} sentences, {meta['n_words']} words; "
              if meta.get("speech", True) else "not transcribed (speech off); ") + f"{meta['n_shots']} shots"
             + (", each tagged with what Vision sees in it (scene labels, text on screen, people): the transcript shows "
                "the tags at each shot, and search finds shots by them" if meta.get("tagged") else "")]
    from mlx_whisper.tokenizer import LANGUAGES
    main = LANGUAGES.get(meta.get("language", "en"), "english").title()
    if meta.get("language", "en") != "en" and meta.get("speech", True):
        lines.append(f"language: {main}" + (" (detected; pass language if that is wrong)" if meta.get("language_detected") else "")
                     + (". Words are single characters: cut, search and caption by them as by words" if meta["language"] in TIGHT else "")
                     + ". The cloud check is for English only")
    if meta.get("other_languages"):
        said = ", ".join(f"{LANGUAGES.get(k, k).title()} {v:.0f} s" for k, v in meta["other_languages"].items())
        lines.append(f"speech in other languages: {said}, transcribed as spoken and marked in the transcript. Captions "
                     f"show only {main}: write subtitles for those lines with the timeline's \"subtitles\"")
    if meta["unsure_words"]:
        lines.append(f"{meta['unsure_words']} words Whisper was unsure of are marked (?) in the transcript")
    c = meta["cloud"]
    if c.get("restored"):
        lines.append("restored transcript, originally checked in the cloud" if c["used"]
                     else "restored transcript, no cloud check recorded")
    elif c["used"]:
        lines.append(f"cloud check with {c['model']} at {c['host']}: {c['disagreements']} disagreements between the two "
                     f"local transcriptions; {c['clips']} clips, {c['seconds_sent']:.0f} s of audio "
                     f"({c['share_of_source']:.1%} of the video) sent; {c['cloud_words']} words taken from the cloud")
        if c["failed"]:
            lines.append(f"cloud check failed on {c['failed']} clips, which kept the local transcript: {c['error']}")
    else:
        lines.append("cloud check off: everything stayed on this Mac")
    if meta["names"] or meta.get("glossary"):
        fixes = "; ".join(meta["name_fixes"]) or "none needed"
        given = ", ".join(meta["names"]) or "none given"
        kept = f"; the user's spellings: {', '.join(meta['glossary'])}" if meta.get("glossary") else ""
        lines.append(f"names: {given}{kept} (fixed: {fixes})")
    if "respelled" in meta:
        lines.append(f"applied the user's spellings to the existing index: {'; '.join(meta['respelled']) or 'no changes'}")
    else:
        lines.append("returned the existing index" if meta.get("reused") else f"indexed in {meta['call_seconds']:.0f} s")
    return "\n".join(lines)
