"""Find shots from a description: framx's match on Vision labels and on-screen text against an image-text model.

Each intent in the labels file names one indexed video, a query in English and in Chinese, an intent type, and
the shots that show it (shot numbers as in the index, counted from 0). Three rankings of shots are scored for
every query:

- vision: framx's rank_shots, which matches the query's words against each shot's Vision labels and on-screen
  text, read from its middle frame; shots without a matching word are not ranked
- model: the cosine similarity between the query and the shot's keyframes under an image-text model; a shot
  scores as its best keyframe
- both: the five vision shots search prints, then the model's shots not already listed

inside the intent's own video and over the shots of every video in the labels file at once. Recall@5 is the share
of an intent's shots among the first five; the reciprocal rank is 1 / the rank of the first relevant shot, or 0
when none is ranked. Each difference between two rankings carries a 95% paired bootstrap interval over intents
(10,000 resamples).

Keyframes per shot: the middle frame of a shot under 2 s, otherwise frames at 15%, 50% and 85% of it, plus one
every 10 s in shots longer than 30 s. A video keeps at most 1,500: every shot keeps its middle frame and the
others go to the longest shots first.

Run with a Python that has framx, torch, transformers and tokenizers, after indexing every video:

    python eval/retrieval_bench.py labels.json --videos DIR --out DIR

Frames, vectors and results are cached under --out; the model is fetched from Hugging Face at --revision.
"""
import argparse
import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from framx import edit
from framx.media import ffmpeg

TYPES = ["objects", "actions", "people", "look", "text"]  # objects and places, people and framing, look and mood
RANKINGS = ["vision", "model", "both"]
CAP = 1500


def keyframes(shots: list[dict]) -> list[tuple[int, float]]:
    """(shot number, time) of each keyframe, in time order."""
    chosen = []
    for sh in shots:
        s, e = sh["s"], sh["e"]
        n = e - s
        if n < 2:
            chosen.append((sh["i"], (s + e) / 2, 0))
            continue
        chosen.append((sh["i"], s + 0.5 * n, 0))
        chosen += [(sh["i"], s + f * n, n) for f in (0.15, 0.85)]
        if n > 30:
            chosen += [(sh["i"], t, n) for t in np.arange(s + 10, e - 1, 10)]
    if len(chosen) > CAP:  # every middle frame, then the other frames of the longest shots
        middle = [k for k in chosen if not k[2]]
        rest = sorted((k for k in chosen if k[2]), key=lambda k: -k[2])
        chosen = middle + rest[:max(0, CAP - len(middle))]
    return sorted((i, round(float(t), 3)) for i, t, _ in chosen)


def extract(src: Path, marks: list[tuple[int, float]], folder: Path) -> list[Path]:
    """One JPEG per keyframe at the source's size, made once."""
    folder.mkdir(parents=True, exist_ok=True)
    paths = [folder / f"{k:05d}.jpg" for k in range(len(marks))]

    def grab(k):
        if not paths[k].exists():
            subprocess.run([ffmpeg(), "-v", "error", "-ss", f"{marks[k][1]:.3f}", "-i", str(src), "-frames:v", "1",
                            "-q:v", "2", str(paths[k])], check=True)
    with ThreadPoolExecutor(3) as ex:
        list(ex.map(grab, range(len(marks))))
    return paths


class Model:
    """The publisher's implementation through transformers, on the Apple GPU when there is one."""

    def __init__(self, name: str, revision: str):
        import torch
        from transformers import AutoModel, AutoProcessor
        self.torch = torch
        self.device = "mps" if torch.backends.mps.is_available() else "cpu"
        self.model = AutoModel.from_pretrained(name, revision=revision, torch_dtype=torch.float32).to(self.device).eval()
        self.processor = AutoProcessor.from_pretrained(name, revision=revision)

    def _unit(self, x) -> np.ndarray:
        x = getattr(x, "pooler_output", x).float().cpu().numpy()
        return x / np.linalg.norm(x, axis=1, keepdims=True)

    def images(self, paths: list[Path], batch=32) -> np.ndarray:
        from PIL import Image
        out = []
        for k in range(0, len(paths), batch):
            pics = [Image.open(p).convert("RGB") for p in paths[k:k + batch]]
            inputs = self.processor(images=pics, return_tensors="pt").to(self.device)
            with self.torch.no_grad():
                out.append(self._unit(self.model.get_image_features(**inputs)))
        return np.concatenate(out)

    def texts(self, queries: list[str]) -> np.ndarray:
        # As the model was trained: lowercased, EOS appended, padded with 0 to 64 tokens, no attention mask.
        tok = self.processor.tokenizer
        rows = [tok(q.lower(), add_special_tokens=False)["input_ids"][:63] + [tok.eos_token_id] for q in queries]
        ids = self.torch.tensor([r + [0] * (64 - len(r)) for r in rows], device=self.device)
        with self.torch.no_grad():
            return self._unit(self.model.get_text_features(input_ids=ids))


def embed(labels: dict, videos: Path, out: Path, name: str, revision: str) -> dict:
    """Keyframe vectors per video, cached under out, and query vectors per language."""
    slug = name.replace("/", "--") + "@" + revision[:7]
    vec_dir = out / "vectors" / slug
    vec_dir.mkdir(parents=True, exist_ok=True)
    model, cost = None, {}
    frames = {}
    for v in labels["videos"]:
        idx = edit.Index(videos / v)
        marks = keyframes(idx.shots)
        stem = Path(v).stem
        (out / "frames").mkdir(parents=True, exist_ok=True)
        (out / "frames" / f"{stem}.json").write_text(json.dumps(marks))
        frames[v] = marks
        path = vec_dir / f"{stem}.npy"
        if path.exists():
            continue
        paths = extract(videos / v, marks, out / "frames" / stem)
        model = model or Model(name, revision)
        t0 = time.time()
        np.save(path, model.images(paths).astype(np.float32))
        cost[v] = {"keyframes": len(marks), "seconds": round(time.time() - t0, 1)}
        print(f"{v}: {len(marks)} keyframes embedded in {cost[v]['seconds']} s", flush=True)
    model = model or Model(name, revision)
    queries = {lang: model.texts([it[lang] for it in labels["intents"]]) for lang in ("en", "zh")}
    return {"slug": slug, "frames": frames, "shots": {v: np.load(vec_dir / f"{Path(v).stem}.npy") for v in labels["videos"]},
            "queries": queries, "cost": cost}


def shot_scores(vectors: np.ndarray, marks: list[tuple[int, float]], q: np.ndarray, n_shots: int) -> np.ndarray:
    """Each shot's best keyframe similarity to the query."""
    sim = vectors @ q
    best = np.full(n_shots, -np.inf)
    np.maximum.at(best, np.array([i for i, _ in marks]), sim)
    return best


def rankings(labels: dict, videos: Path, emb: dict) -> dict:
    """For each setting, language and intent: the three rankings as lists of (video, shot)."""
    idx = {v: edit.Index(videos / v) for v in labels["videos"]}
    pooled = SimpleNamespace(shots=[dict(sh, v=v) for v in labels["videos"] for sh in idx[v].shots])
    out = {}
    for setting in ("one video", "all videos"):
        for lang in ("en", "zh"):
            for k, it in enumerate(labels["intents"]):
                q = emb["queries"][lang][k]
                pool = [it["video"]] if setting == "one video" else list(labels["videos"])
                if setting == "one video":
                    vision = [(it["video"], sh["i"]) for sh in edit.rank_shots(idx[it["video"]], it[lang], top=len(idx[it["video"]].shots))]
                else:
                    vision = [(sh["v"], sh["i"]) for sh in edit.rank_shots(pooled, it[lang], top=len(pooled.shots))]
                scored = [(score, v, i) for v in pool
                          for i, score in enumerate(shot_scores(emb["shots"][v], emb["frames"][v], q, len(idx[v].shots)))]
                model = [(v, i) for _, v, i in sorted(scored, key=lambda x: (-x[0], pool.index(x[1]), x[2]))]
                both = vision[:5] + [x for x in model if x not in vision[:5]]
                out[(setting, lang, k)] = {"vision": vision, "model": model, "both": both}
    return out


def metrics(ranked: list, relevant: set) -> tuple[float, float]:
    top = set(ranked[:5])
    first = next((r for r, x in enumerate(ranked, 1) if x in relevant), None)
    return len(top & relevant) / len(relevant), (1 / first if first else 0.0)


def interval(a: np.ndarray, b: np.ndarray, rng) -> list[float]:
    """95% paired bootstrap interval of mean(a - b), resampling intents."""
    pick = rng.integers(0, len(a), size=(10000, len(a)))
    d = (a - b)[pick].mean(axis=1)
    return [round(float(x), 4) for x in np.percentile(d, [2.5, 97.5])]


def score(labels: dict, ranked: dict) -> dict:
    rng = np.random.default_rng(0)
    per = {}
    for (setting, lang, k), lists in ranked.items():
        it = labels["intents"][k]
        rel = {(it["video"], i) for i in it["relevant"]}
        per[(setting, lang, k)] = {r: metrics(lists[r], rel) for r in RANKINGS}
    table = []
    for setting in ("one video", "all videos"):
        for lang in ("en", "zh"):
            for t in TYPES + ["all"]:
                ks = [k for k, it in enumerate(labels["intents"]) if t in ("all", it["type"])]
                for m, name in enumerate(["recall@5", "mrr"]):
                    vals = {r: np.array([per[(setting, lang, k)][r][m] for k in ks]) for r in RANKINGS}
                    row = {"setting": setting, "lang": lang, "type": t, "metric": name, "n": len(ks),
                           **{r: round(float(vals[r].mean()), 4) for r in RANKINGS}}
                    for a, b in (("model", "vision"), ("both", "vision"), ("both", "model")):
                        row[f"{a}-{b}"] = round(float((vals[a] - vals[b]).mean()), 4)
                        row[f"{a}-{b} ci"] = interval(vals[a], vals[b], rng)
                    table.append(row)
    return {"table": table, "per_intent": [{"setting": s, "lang": lang, "intent": labels["intents"][k]["id"],
                                           **{r: v for r, v in m.items()}} for (s, lang, k), m in per.items()]}


def gate(table: list[dict]) -> dict:
    """The two retrieval conditions, on Recall@5 inside one video."""
    cell = {(r["setting"], r["lang"], r["type"], r["metric"]): r for r in table}
    en, zh = cell[("one video", "en", "all", "recall@5")], cell[("one video", "zh", "all", "recall@5")]
    lead_ok = en["model-vision"] >= 0.20 and en["model-vision ci"][0] > 0
    ratio = zh["model"] / en["model"] if en["model"] else 0.0
    return {"english lead over vision": en["model-vision"], "its interval": en["model-vision ci"],
            "english condition": lead_ok, "chinese / english": round(ratio, 4), "chinese condition": ratio >= 0.75}


def show(table: list[dict]) -> str:
    lines = []
    for setting in ("one video", "all videos"):
        for metric in ("recall@5", "mrr"):
            for lang in ("en", "zh"):
                lines += [f"\n{metric}, {setting}, {'English' if lang == 'en' else 'Chinese'} queries", "",
                          "| type | n | vision | model | both | model - vision | both - vision | both - model |",
                          "| --- | ---: | ---: | ---: | ---: | --- | --- | --- |"]
                for r in table:
                    if (r["setting"], r["metric"], r["lang"]) == (setting, metric, lang):
                        ci = lambda d: f"{r[d]:+.3f} [{r[d + ' ci'][0]:+.3f}, {r[d + ' ci'][1]:+.3f}]"
                        lines.append(f"| {r['type']} | {r['n']} | {r['vision']:.3f} | {r['model']:.3f} | {r['both']:.3f} | "
                                     f"{ci('model-vision')} | {ci('both-vision')} | {ci('both-model')} |")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("labels", type=Path)
    ap.add_argument("--videos", type=Path, required=True, help="folder holding the labelled videos")
    ap.add_argument("--out", type=Path, required=True, help="folder for frames, vectors and results")
    ap.add_argument("--model", default="google/siglip2-base-patch16-256")
    ap.add_argument("--revision", default="3f9f96cb90da5dbc758b01813f2f6f1aee24c1ab")
    a = ap.parse_args()
    labels = json.loads(a.labels.read_text())
    emb = embed(labels, a.videos, a.out, a.model, a.revision)
    ranked = rankings(labels, a.videos, emb)
    result = score(labels, ranked)
    result["gate"] = gate(result["table"])
    result["top10"] = [{"setting": s, "lang": lang, "intent": labels["intents"][k]["id"], **{r: lists[r][:10] for r in RANKINGS}}
                       for (s, lang, k), lists in ranked.items()]
    result["model"] = {"name": a.model, "revision": a.revision, "embedding_cost": emb["cost"]}
    (a.out / f"results-{emb['slug']}.json").write_text(json.dumps(result, indent=1, ensure_ascii=False))
    print(show(result["table"]))
    print("\ngate:", json.dumps(result["gate"]))


if __name__ == "__main__":
    main()
