"""Speech recognition on this Mac: speed, memory and accuracy of the Whisper model framx uses, at full precision
and quantized, on talks with a human transcript.

For each precision it transcribes each talk the way index_video does (the same chunks at quiet points, the same
greedy decoding), and measures:
- seconds of compute and the real-time factor, after a warm-up, with nothing else on the GPU;
- the model's weight size and the peak memory of the run;
- word error rate against the human transcript, over the stretch both cover, with framx's own word tokens;
- how far each word's start and end move from the full-precision run: framx cuts in the pauses next to words,
  so a model that shifts word times would move cuts.

Usage (framx's environment): asr_bench.py OUT_DIR TALK.mp4=REFERENCE.txt ... [--bits 16 8 6 4] [--group 64]
Reference transcripts are not part of framx; stage marks such as (Laughter) are dropped from them.
"""
import argparse, difflib, json, re, sys, time
from pathlib import Path

import mlx.core as mx
import mlx.nn as nn
import mlx_whisper
from mlx_whisper.load_models import load_model

from framx.capcheck import tokens

mt = sys.modules["mlx_whisper.transcribe"]  # the module; the package's own name for it is the function
from framx.index import DECODE, SR, asr_model, chunk_bounds, energy_db, load_audio, reuse_encoding


def model_at(bits: int, group: int):
    path = asr_model()
    mt.ModelHolder.model = None
    model = load_model(path, dtype=mx.float16)
    if bits < 16:
        nn.quantize(model, group_size=group, bits=bits,
                    class_predicate=lambda p, m: isinstance(m, (nn.Linear, nn.Embedding)) and m.weight.shape[-1] % group == 0)
    mx.eval(model.parameters())
    size = sum(v.nbytes for _, v in nn.utils.tree_flatten(model.parameters()))
    return model, size


def transcribe(model, audio, bounds) -> tuple[list[dict], float]:
    mt.ModelHolder.model, mt.ModelHolder.model_path = model, "bench"
    words, spent = [], 0.0
    for a, b in zip(bounds[:-1], bounds[1:]):
        t = time.perf_counter()
        r = mlx_whisper.transcribe(audio[int(a * SR):int(b * SR)], path_or_hf_repo="bench", language="en",
                                   word_timestamps=True, **DECODE)
        spent += time.perf_counter() - t
        words += [{"w": w["word"].strip(), "s": w["start"] + a, "e": w["end"] + a} for seg in r["segments"]
                  for w in seg.get("words", []) if w["word"].strip()]
    return words, spent


def wer(words: list[dict], ref: list[str]) -> float:
    hyp = [t for w in words for t in tokens(w["w"])]
    sm = difflib.SequenceMatcher(None, hyp, ref, autojunk=False)
    blocks = [b for b in sm.get_matching_blocks() if b.size]
    a0, a1, b0, b1 = blocks[0].a, blocks[-1].a + blocks[-1].size, blocks[0].b, blocks[-1].b + blocks[-1].size
    errors = 0
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, hyp[a0:a1], ref[b0:b1], autojunk=False).get_opcodes():
        errors += 0 if op == "equal" else max(i2 - i1, j2 - j1)
    return errors / (b1 - b0)


def drift(words: list[dict], base: list[dict]) -> dict:
    """Start and end moves, in ms, of the words both runs have in the same place."""
    key = lambda ws: [" ".join(tokens(w["w"])) for w in ws]
    moves = []
    for blk in difflib.SequenceMatcher(None, key(words), key(base), autojunk=False).get_matching_blocks():
        for k in range(blk.size):
            w, v = words[blk.a + k], base[blk.b + k]
            moves.append(max(abs(w["s"] - v["s"]), abs(w["e"] - v["e"])) * 1000)
    moves.sort()
    q = lambda f: round(moves[min(len(moves) - 1, int(f * len(moves)))], 1) if moves else None
    return {"matched": len(moves), "median_ms": q(0.5), "p90_ms": q(0.9), "over_50ms": round(sum(m > 50 for m in moves) / max(1, len(moves)), 4)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("talks", nargs="+", help="TALK.mp4=REFERENCE.txt")
    ap.add_argument("--bits", type=int, nargs="+", default=[16, 8, 6, 4])
    ap.add_argument("--group", type=int, default=64)
    ap.add_argument("--reuse", action="store_true", help="reuse the audio encoding for word timing, as framx does")
    a = ap.parse_args()
    if a.reuse:
        reuse_encoding()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    talks = []
    for spec in a.talks:
        video, ref = spec.split("=")
        audio = load_audio(Path(video))
        bounds = chunk_bounds(energy_db(audio), len(audio) / SR)
        ref_tokens = tokens(re.sub(r"\([^)]*\)", " ", Path(ref).read_text()))
        talks.append((Path(video).stem, audio, bounds, ref_tokens))
    base, rows = {}, []
    for bits in sorted(a.bits, reverse=True):  # full precision first: the others are compared with it
        model, size = model_at(bits, a.group)
        transcribe(model, talks[0][1][:10 * SR], [0.0, 10.0])  # warm-up: compile and load before timing
        for name, audio, bounds, ref in talks:
            mx.reset_peak_memory()
            words, spent = transcribe(model, audio, bounds)
            dur = len(audio) / SR
            row = {"bits": bits, "group": a.group if bits < 16 else None, "talk": name, "audio_s": round(dur, 1),
                   "compute_s": round(spent, 1), "rtf": round(spent / dur, 4), "weights_mb": round(size / 2**20),
                   "peak_mb": round(mx.get_peak_memory() / 2**20), "wer": round(wer(words, ref), 4), "words": len(words)}
            if bits == 16:
                base[name] = words
            elif name in base:
                row["timing_vs_16bit"] = drift(words, base[name])
            rows.append(row)
            (out / f"{name}-{bits}bit.json").write_text(json.dumps({"row": row, "words": words}))
            print(json.dumps(row), flush=True)
        del model
        mt.ModelHolder.model = None
        mx.clear_cache()
    (out / "summary.json").write_text(json.dumps(rows, indent=1))
    print("\nbits  weights  peak   speed (x real time)   WER          word time moves vs 16 bit (median / p90 ms)")
    for bits in sorted(a.bits, reverse=True):
        rs = [r for r in rows if r["bits"] == bits]
        speed = sum(r["audio_s"] for r in rs) / sum(r["compute_s"] for r in rs)
        werr = " ".join(f"{r['talk'][:12]} {100 * r['wer']:.2f}%" for r in rs)
        moves = " ".join(f"{r['timing_vs_16bit']['median_ms']}/{r['timing_vs_16bit']['p90_ms']}" for r in rs if "timing_vs_16bit" in r)
        print(f"{bits:>4}  {rs[0]['weights_mb']:>5} MB  {max(r['peak_mb'] for r in rs):>5} MB  {speed:>6.1f}x   {werr}   {moves}")


if __name__ == "__main__":
    main()
