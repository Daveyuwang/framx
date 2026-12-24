"""Shots that look like a description: image and text vectors from SigLIP 2, computed on this Mac with MLX.

The model is google/siglip2-base-patch16-256 at a pinned revision, read from the publisher's safetensors. It
is downloaded on first use (about 1.5 GB), converted once to BITS and cached as one file per tower, so that
indexing loads only the image tower and a query only the text tower. Both give unit vectors: a shot's score
for a query is the dot product with its closest keyframe, and only the order of the scores carries meaning.

A video's keyframe vectors are kept in its index folder: visual.npy (16-bit floats, one row per keyframe) and
visual.json (model, revision, precision, version, and each keyframe's shot number and time). They are made during
index_video or on first search, and only with the optional extra visual, which adds the tokenizer.
"""
import importlib.util
import io
import json
import os
import threading
import time
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

import numpy as np

from .storage import cache_dir, write_json
from .media import capture, check_cancel, ffmpeg, held_frame, sampled_pictures, sdr

MODEL = "google/siglip2-base-patch16-256"
REVISION = "3f9f96cb90da5dbc758b01813f2f6f1aee24c1ab"
FILES = ["config.json", "model.safetensors", "tokenizer.json"]
BITS = 8  # the smallest precision whose vectors match the publisher's (tests/test_visual.py)
VERSION = 2  # Keyframes now use the picture displayed at the requested time, including screen holds.
SIZE, WIDTH, CAP = 256, 768, 1500  # input pixels, vector size, keyframes per video
EOS = 1


def available() -> bool:
    """Whether the optional extra visual is installed: it adds the tokenizer of the text tower."""
    return importlib.util.find_spec("tokenizers") is not None


def keyframes(shots: list[dict]) -> list[tuple[int, float]]:
    """(shot number, time) of each keyframe, in time order: the middle of a shot under 2 s, otherwise 15%,
    50% and 85% of it, plus one every 10 s in shots over 30 s. Past CAP, every shot keeps its middle frame
    and the other frames go to the longest shots first."""
    chosen = []
    for sh in shots:
        s, e = sh["s"], sh["e"]
        n = e - s
        chosen.append((sh["i"], s + n / 2, 0))
        if n >= 2:
            chosen += [(sh["i"], s + f * n, n) for f in (0.15, 0.85)]
        if n > 30:
            chosen += [(sh["i"], t, n) for t in np.arange(s + 10, e - 1, 10)]
    if len(chosen) > CAP:
        middle = [k for k in chosen if not k[2]]
        rest = sorted((k for k in chosen if k[2]), key=lambda k: -k[2])
        chosen = middle + rest[:max(0, CAP - len(middle))]
    return sorted((i, round(float(t), 3)) for i, t, _ in chosen)


def frames(src, times: list[float], hdr: str | None = None, cancel=None, threads=3):
    """The pictures at these times as SIZE x SIZE RGB arrays, yielded in order: the whole frame, brought to SDR as
    framx shows it, resized with bilinear filtering as the publisher's processor does. Near the end, where the
    picture can stop before the sound does, the last picture up to 2 s before the time; None where there is none."""
    from PIL import Image

    def grab(t):
        args, hold = held_frame(src, t, max_tail=2)
        r = capture([ffmpeg(), "-v", "error", *args, "-frames:v", "1", "-vf", f"{hold}{sdr(hdr)}",
                     "-f", "image2pipe", "-c:v", "ppm", "pipe:1"], cancel=cancel)
        if not r.returncode and r.stdout:
            return np.asarray(Image.open(io.BytesIO(r.stdout)).convert("RGB").resize((SIZE, SIZE), Image.BILINEAR))
        return None
    # Only a few grabs wait in the queue: a reader left running at exit, as index_video leaves one, makes Python run
    # every queued grab before it can end.
    ex, queued = ThreadPoolExecutor(threads), deque()
    try:
        for t in times:
            queued.append(ex.submit(grab, t))
            if len(queued) > 2 * threads:
                yield queued.popleft().result()
        while queued:
            yield queued.popleft().result()
    finally:  # a reader that stops early leaves no decodes queued
        ex.shutdown(cancel_futures=True)


def model_path(report=lambda frac, msg: None, download=True) -> Path | None:
    """The model's folder: downloaded on first use (about 1.5 GB), then read without any network access. With
    download false, None when it is not downloaded yet."""
    from huggingface_hub import snapshot_download
    from huggingface_hub.errors import LocalEntryNotFoundError
    try:
        return Path(snapshot_download(MODEL, revision=REVISION, allow_patterns=FILES, local_files_only=True))
    except LocalEntryNotFoundError:
        if not download:
            return None
        report(0.0, f"downloading the picture model {MODEL} (first use only, about 1.5 GB)")
        return Path(snapshot_download(MODEL, revision=REVISION, allow_patterns=FILES))


def _towers():
    """The two towers as MLX modules whose parameter names are the checkpoint's."""
    import mlx.core as mx
    import mlx.nn as nn

    @partial(mx.compile, shapeless=True)  # one kernel instead of a temporary per operation
    def gelu(x):  # the tanh form the model was trained with
        return 0.5 * x * (1 + mx.tanh(0.7978845608028654 * (x + 0.044715 * x * x * x)))

    def attend(q, k, v):
        b = q.shape[0]
        split = [t.reshape(b, t.shape[1], 12, 64).transpose(0, 2, 1, 3) for t in (q, k, v)]
        return mx.fast.scaled_dot_product_attention(*split, scale=64 ** -0.5).transpose(0, 2, 1, 3).reshape(b, -1, WIDTH)

    class Attention(nn.Module):
        def __init__(self):
            super().__init__()
            self.q_proj, self.k_proj, self.v_proj, self.out_proj = (nn.Linear(WIDTH, WIDTH) for _ in range(4))

        def __call__(self, x):
            return self.out_proj(attend(self.q_proj(x), self.k_proj(x), self.v_proj(x)))

    class MLP(nn.Module):
        def __init__(self):
            super().__init__()
            self.fc1, self.fc2 = nn.Linear(WIDTH, 4 * WIDTH), nn.Linear(4 * WIDTH, WIDTH)

        def __call__(self, x):
            return self.fc2(gelu(self.fc1(x)))

    class Layer(nn.Module):
        def __init__(self):
            super().__init__()
            self.self_attn, self.mlp = Attention(), MLP()
            self.layer_norm1, self.layer_norm2 = nn.LayerNorm(WIDTH, eps=1e-6), nn.LayerNorm(WIDTH, eps=1e-6)

        def __call__(self, x):
            x = x + self.self_attn(self.layer_norm1(x))
            return x + self.mlp(self.layer_norm2(x))

    class Encoder(nn.Module):
        def __init__(self):
            super().__init__()
            self.layers = [Layer() for _ in range(12)]

        def __call__(self, x):
            for layer in self.layers:  # evaluated layer by layer: one lazy graph of all twelve holds every intermediate
                x = layer(x)
                mx.eval(x)
            return x

    class Pooling(nn.Module):  # one learned query attends over the patches (torch MultiheadAttention's layout)
        def __init__(self):
            super().__init__()
            self.in_proj_weight, self.in_proj_bias = mx.zeros((3 * WIDTH, WIDTH)), mx.zeros((3 * WIDTH,))
            self.out_proj = nn.Linear(WIDTH, WIDTH)

        def __call__(self, q, x):
            (wq, wk, wv), (bq, bk, bv) = mx.split(self.in_proj_weight, 3), mx.split(self.in_proj_bias, 3)
            return self.out_proj(attend(q @ wq.T + bq, x @ wk.T + bk, x @ wv.T + bv))

    class Head(nn.Module):
        def __init__(self):
            super().__init__()
            self.probe = mx.zeros((1, 1, WIDTH))
            self.attention, self.layernorm, self.mlp = Pooling(), nn.LayerNorm(WIDTH, eps=1e-6), MLP()

        def __call__(self, x):
            h = self.attention(mx.broadcast_to(self.probe, (x.shape[0], 1, WIDTH)).astype(x.dtype), x)
            return (h + self.mlp(self.layernorm(h)))[:, 0]

    class VisionEmbeddings(nn.Module):
        def __init__(self):
            super().__init__()
            self.patch_embedding = nn.Conv2d(3, WIDTH, 16, stride=16)
            self.position_embedding = nn.Embedding((SIZE // 16) ** 2, WIDTH)

        def __call__(self, pixels):
            x = self.patch_embedding(pixels)
            return x.reshape(x.shape[0], -1, WIDTH) + self.position_embedding.weight

    class VisionModel(nn.Module):
        def __init__(self):
            super().__init__()
            self.embeddings, self.encoder, self.head = VisionEmbeddings(), Encoder(), Head()
            self.post_layernorm = nn.LayerNorm(WIDTH, eps=1e-6)

        def __call__(self, pixels):
            return self.head(self.post_layernorm(self.encoder(self.embeddings(pixels))))

    class TextEmbeddings(nn.Module):
        def __init__(self):
            super().__init__()
            self.token_embedding, self.position_embedding = nn.Embedding(256000, WIDTH), nn.Embedding(64, WIDTH)

        def __call__(self, ids):
            return self.token_embedding(ids) + self.position_embedding.weight[:ids.shape[1]]

    class TextModel(nn.Module):
        def __init__(self):
            super().__init__()
            self.embeddings, self.encoder, self.head = TextEmbeddings(), Encoder(), nn.Linear(WIDTH, WIDTH)
            self.final_layer_norm = nn.LayerNorm(WIDTH, eps=1e-6)

        def __call__(self, ids):  # the last position stands for the text, padding included
            return self.head(self.final_layer_norm(self.encoder(self.embeddings(ids)))[:, -1])

    class Vision(nn.Module):
        def __init__(self):
            super().__init__()
            self.vision_model = VisionModel()

        def __call__(self, pixels):
            return self.vision_model(pixels)

    class Text(nn.Module):
        def __init__(self):
            super().__init__()
            self.text_model = TextModel()

        def __call__(self, ids):
            return self.text_model(ids)

    return {"vision": Vision, "text": Text}


_held, _hold = {}, threading.Lock()
_run = threading.Lock()  # one model call at a time: index_video's reading of pictures can run beside a search


def tower(part: str, report=lambda frac, msg: None):
    """The 'vision' or 'text' tower at BITS, converted from the publisher's weights on first use, then held."""
    import mlx.core as mx
    import mlx.nn as nn
    from mlx.utils import tree_flatten
    with _hold:
        if part in _held:
            return _held[part]
        small = cache_dir() / "models" / f"{MODEL.split('/')[1]}-{REVISION[:8]}-{BITS}bit" / f"{part}.safetensors"

        def quantize(m):  # the linear layers and the word table; positions stay as they are
            if BITS < 16:
                nn.quantize(m, group_size=64, bits=BITS,
                            class_predicate=lambda path, mod: isinstance(mod, nn.Linear) or path.endswith("token_embedding"))
            return m
        if not small.exists():  # convert once, then load small
            full = _towers()[part]()
            weights = mx.load(str(model_path(report) / "model.safetensors"))
            mine = {k: v for k, v in weights.items() if k.startswith(f"{part}_model.")}
            conv = "vision_model.embeddings.patch_embedding.weight"
            if conv in mine:
                mine[conv] = mine[conv].transpose(0, 2, 3, 1)  # torch keeps channels first
            full.load_weights([(k, v.astype(mx.float16)) for k, v in mine.items()])
            quantize(full)
            small.parent.mkdir(parents=True, exist_ok=True)
            tmp = small.with_name(f".{part}.{os.getpid()}.{threading.get_ident()}.safetensors")  # MLX adds the suffix otherwise
            try:
                mx.save_safetensors(str(tmp), dict(tree_flatten(full.parameters())))
                tmp.replace(small)
            finally:
                if tmp.exists():
                    tmp.unlink()
            del full, weights, mine
        m = quantize(_towers()[part]())
        m.load_weights(str(small))
        m.eval()
        mx.eval(m.parameters())
        _held[part] = m
        return m


def _tokenizer():
    from tokenizers import Tokenizer
    with _hold:
        if "tokenizer" not in _held:
            tok = Tokenizer.from_file(str(model_path() / "tokenizer.json"))
            # Append EOS before padding. Tokenizers 1.x runs encoding on a compiled tokenizer.
            if hasattr(tok, "compile"):
                tok.padding = tok.truncation = None
                tok = tok.compile()
            else:
                tok.no_padding()
                tok.no_truncation()
            _held["tokenizer"] = tok
        return _held["tokenizer"]


def _unit(v) -> np.ndarray:
    import mlx.core as mx
    v = np.array(v.astype(mx.float32))
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def embed_images(pictures, batch=16, report=lambda frac, msg: None, cancel=None, total=0) -> np.ndarray:
    """Unit vectors of SIZE x SIZE RGB pictures (an iterable of uint8 arrays; total, when known, for progress).
    MLX's buffer cache is emptied afterwards, so a long-lived process keeps only the weights."""
    import mlx.core as mx
    model, out, chunk = tower("vision", report), [], []

    def flush():
        check_cancel(cancel)
        x = mx.array(np.stack(chunk).astype(np.float32) / 127.5 - 1.0).astype(mx.float16)  # 1/255, mean and std 0.5
        with _run:
            out.append(_unit(model(x)))
        chunk.clear()
        if total:
            done = sum(map(len, out))
            report(done / total, f"reading the shots' pictures for search: {done} of {total} frames")
    for p in pictures:
        chunk.append(p)
        if len(chunk) == batch:
            flush()
    if chunk:
        flush()
    mx.clear_cache()
    return np.concatenate(out) if out else np.zeros((0, WIDTH), np.float32)


def embed_text(queries: list[str], report=lambda frac, msg: None) -> np.ndarray:
    """Unit vectors of the queries: lowercased, the end token appended, padded with 0 to 64 tokens."""
    import mlx.core as mx
    model, tok = tower("text", report), _tokenizer()
    rows = [tok.encode(q.lower(), add_special_tokens=False).ids[:63] + [EOS] for q in queries]
    with _run:
        return _unit(model(mx.array([r + [0] * (64 - len(r)) for r in rows])))


def _load(folder: Path) -> tuple[np.ndarray, dict] | None:
    try:
        record = json.loads((folder / "visual.json").read_text())
        vectors = np.load(folder / "visual.npy")
    except (OSError, ValueError, EOFError):
        return None
    same = isinstance(record, dict) and [record.get(k) for k in ("version", "model", "revision", "bits")] == [
        VERSION, MODEL, REVISION, BITS]
    return (vectors, record) if same and vectors.shape == (len(record["keyframes"]), WIDTH) else None


def ready(folder: Path) -> bool:
    """Whether a video's keyframes are read: their vectors made by this model, precision and version, which _load
    checks in full. Their vectors stay on disk."""
    try:
        record = json.loads((folder / "visual.json").read_text())
    except (OSError, ValueError):
        return False
    return isinstance(record, dict) and [record.get(k) for k in ("version", "model", "revision", "bits")] == [
        VERSION, MODEL, REVISION, BITS] and (folder / "visual.npy").is_file()


def ensure(src, info: dict, folder: Path, shots: list[dict], cancel=None, report=lambda frac, msg: None):
    """The vectors of a video's keyframes and their record, kept in its index folder and made now if they are missing
    or were made by another model, precision or version. None without the optional extra, or for a file without a
    picture. A reading under way, such as the one index_video leaves running, holds visual.lock: this waits for it."""
    if not available() or not shots or not info.get("width"):
        return None
    if (got := _load(folder)) is not None:
        return got
    from .index import lock
    with lock(folder / "visual.lock", lambda: report(0.0, "waiting for the reading of the shots' pictures for search"), cancel):
        if (got := _load(folder)) is None:
            started, marks, kept = time.time(), keyframes(shots), []

            def readable():  # a moment ffmpeg cannot show is left out, not the whole video
                for mark, picture in zip(marks, frames(src, [t for _, t in marks], info.get("hdr"), cancel)):
                    if picture is not None:
                        kept.append([mark[0], mark[1]])
                        yield picture
            vectors = embed_images(readable(), report=report, cancel=cancel, total=len(marks)).astype(np.float16)
            record = {"version": VERSION, "model": MODEL, "revision": REVISION, "bits": BITS,
                      "keyframes": kept, "seconds": round(time.time() - started, 1)}
            tmp = folder / ".visual.npy.tmp"
            with open(tmp, "wb") as f:  # a file object: np.save would add .npy to a name
                np.save(f, vectors)
            tmp.replace(folder / "visual.npy")
            write_json(folder / "visual.json", record, compact=True)  # last: it vouches for visual.npy
            got = (vectors, record)
    return got


def of(idx, cancel=None, report=lambda frac, msg: None):
    """ensure for an indexed video (an edit.Index)."""
    return ensure(idx.source, idx.meta, idx.dir, idx.shots, cancel, report)


def rank(indexes: list, query: str, top: int, report=lambda frac, msg: None, cancel=None, vector=None) -> list[tuple]:
    """The shots of these indexed videos whose closest keyframe looks most like the query, best first, as (score,
    index, shot, time of that keyframe). Videos without a picture are left out; a video without vectors gets them
    here, and progress, once reported, ends at 1. vector is the query's, when the caller has embedded it."""
    last = [1.0]

    def note(frac, msg):
        last[0] = frac
        report(frac, msg)
    q = embed_text([query], note)[0] if vector is None else vector
    found = []
    for k, idx in enumerate(indexes):
        got = of(idx, cancel, lambda f, msg, k=k: note((k + f) / len(indexes), msg))
        if got is None:
            continue
        vectors, record = got
        shots, best = {sh["i"]: sh for sh in idx.shots}, {}
        for (i, t), score in zip(record["keyframes"], vectors.astype(np.float32) @ q):
            if i in shots and (i not in best or score > best[i][0]):
                best[i] = (float(score), t)
        found += [(score, idx, shots[i], t) for i, (score, t) in best.items()]
    if last[0] < 1:
        report(1.0, "done")
    return sorted(found, key=lambda x: -x[0])[:top]


DENSE = 2.0  # pictures a second that search with ranges scores inside a shot
_dense, _dense_lock = OrderedDict(), threading.Lock()  # the vectors of recent ranges, by file, its change time and range


def dense(src, info: dict, a: float, b: float, cancel=None) -> tuple[np.ndarray, np.ndarray]:
    """The pictures of [a, b] DENSE times a second, from one decode of that range, and their unit vectors: (times,
    vectors), to score a shot's moments against a query. Each picture is brought to SDR and taken whole, as keyframes
    are. The vectors of the last 32 ranges stay in memory."""
    from PIL import Image
    p = Path(src).expanduser().resolve()
    key = (str(p), p.stat().st_mtime_ns, round(a, 3), round(b, 3))
    with _dense_lock:
        if key in _dense:
            _dense.move_to_end(key)
            return _dense[key]
    scale = min(1.0, 512 / max(info["width"], info["height"]))  # 2x the model's input, then resized as keyframes are
    w, h = (max(2, round(v * scale / 2) * 2) for v in (info["width"], info["height"]))
    args, frames_filter = sampled_pictures(p, a, b - a, DENSE, info)
    r = capture([ffmpeg(), "-v", "error", "-nostdin", *args, "-map", "0:v:0",
                 "-vf", f"{frames_filter},scale={w}:{h}:flags=area{sdr(info.get('hdr'))},format=rgb24", "-f", "rawvideo", "-"],
                cancel=cancel)
    n = len(r.stdout) // (w * h * 3)
    if r.returncode or not n:
        log = r.stderr.decode("utf-8", errors="replace").strip()[-300:]
        raise RuntimeError(f"ffmpeg could not read the pictures of {p.name} from {a:.2f} to {b:.2f} s"
                           + (f": {log}" if log else ": none there"))
    frames = np.frombuffer(r.stdout, np.uint8, n * w * h * 3).reshape(n, h, w, 3)
    pictures = (np.asarray(Image.fromarray(f).resize((SIZE, SIZE), Image.BILINEAR)) for f in frames)
    got = (a + np.arange(n) / DENSE, embed_images(pictures, cancel=cancel))
    with _dense_lock:
        _dense[key] = got
        while len(_dense) > 32:
            _dense.popitem(last=False)
    return got
