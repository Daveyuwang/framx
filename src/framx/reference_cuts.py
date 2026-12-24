"""Finished cuts and revisions for the next video to follow: how they open, what they say, how long their shots last."""
import json
import statistics
from collections import Counter
from pathlib import Path

from . import edit, memory, storage, taste

CUT_SCRIPT_WORDS = 110
EXCERPT_WORDS = 28


def clip_text(text: str, max_words: int = EXCERPT_WORDS) -> str:
    """Shorten a sentence or excerpt cleanly for prompt budgets, handling both Latin and CJK text."""
    s = " ".join(str(text or "").split())
    if not s:
        return ""
    if len(edit.TIGHT.findall(s)) > len(s) / 3:
        cap = max_words * 2
        return s if len(s) <= cap else s[:cap].rstrip() + "..."
    ws = s.split()
    return s if len(ws) <= max_words else " ".join(ws[:max_words]).rstrip(",;:") + "..."


def _script_excerpt(lines: list[str], max_words: int = CUT_SCRIPT_WORDS) -> str:
    """Compact excerpt of a spoken clip that keeps both the opening hook and the closing payoff."""
    clean = [" ".join(str(x).split()) for x in lines if str(x).strip()]
    if not clean:
        return ""
    full = edit.join(clean)
    if len(edit.TIGHT.findall(full)) > len(full) / 3:
        cap = max_words * 2
        if len(full) <= cap:
            return full
        head = round(cap * 0.55)
        tail = max(12, cap - head - 5)
        return f"{full[:head].rstrip()} [...] {full[-tail:].lstrip()}"
    ws = full.split()
    if len(ws) <= max_words:
        return full
    head = round(max_words * 0.55)
    tail = max(12, max_words - head - 2)
    return f"{' '.join(ws[:head])} [...] {' '.join(ws[-tail:])}"


def _played_lines(idx: edit.Index, cuts: list) -> list[str]:
    """The spoken lines played by `cuts`, preserving mid-sentence trims."""
    seq = taste.spoken(idx, cuts)
    if not seq:
        return []
    sent_of = {k: s for s in idx.sentences for k in range(s["w0"], s["w1"] + 1)}
    lines, cur_i, cur_words = [], None, []
    for k in seq:
        s = sent_of.get(k)
        si = s["i"] if s else -1
        if si != cur_i and cur_words:
            lines.append(edit.join(cur_words))
            cur_words = []
        cur_i = si
        if idx.words[k]["w"]:
            cur_words.append(idx.words[k]["w"])
    if cur_words:
        lines.append(edit.join(cur_words))
    return lines


def _timeline_style_bits(n: dict | None, st: dict) -> dict:
    """Compact style metadata from a normalized timeline or settings dict."""
    bits = {}
    if n:
        trs = [c["transition"] for c in n.get("video") or [] if c.get("transition")]
        if trs:
            kinds = Counter(t["type"] for t in trs)
            bits["transitions"] = ", ".join(f"{cnt} {typ}" for typ, cnt in kinds.most_common(2))
        else:
            bits["transitions"] = "straight cuts"
        ov_text = [o for o in n.get("overlays") or [] if o.get("kind") == "text"]
        if ov_text:
            pos = Counter(str(o.get("position", "center")) for o in ov_text).most_common(1)[0][0]
            bits["overlays"] = f"{taste.count(len(ov_text), 'text overlay')} ({pos})"
        music = next((a for a in n.get("audio") or [] if a.get("role", "music") == "music"), None)
        if music:
            parts = ([f"{music['under']:g} dB under"] if music.get("under") is not None else []) \
                + (["ducked"] if music.get("duck") else []) \
                + ([f"fade out {music['fade_out']:g} s"] if music.get("fade_out") else [])
            if parts:
                bits["music"] = ", ".join(parts)
        if n.get("snap"):
            bits["snap"] = n["snap"]["to"]
    else:
        if st.get("music") is not None:
            bits["music"] = f"{st['music']:g} dB under" + (", ducked" if st.get("duck") else "")
        if st.get("snap"):
            bits["snap"] = st["snap"]
    return bits


def cut_digest(idx: edit.Index | None, rec_or_state: dict) -> dict:
    """Compact structural summary of an approved clip, covering both spoken and non-speech timelines."""
    n = rec_or_state.get("timeline")
    st = rec_or_state.get("settings") or rec_or_state
    cuts = st.get("cuts")
    if not cuts and n:
        from . import timeline as tl_mod
        got = tl_mod.cuts_of(n)
        cuts = got[1] if got else None
    lines = []
    if idx and cuts:
        lines = _played_lines(idx, cuts)
    elif rec_or_state.get("cues"):
        lines = [c[2] for c in rec_or_state["cues"] if len(c) >= 3 and str(c[2]).strip()]
    elif idx and rec_or_state.get("imported") and idx.sentences:
        lines = [s["text"] for s in idx.sentences if s.get("text")]
    style = _timeline_style_bits(n, st)
    if lines:
        return {"mode": "speech",
                "opening": clip_text(lines[0], EXCERPT_WORDS),
                "closing": clip_text(lines[-1], EXCERPT_WORDS) if len(lines) > 1 else "",
                "script": _script_excerpt(lines, CUT_SCRIPT_WORDS),
                "passages": len(cuts) if cuts else (len([c for c in n["video"] if c["kind"] != "title"]) if n else 1),
                **style}
    # Non-speech / multi-track / shot-driven timeline digest
    durs = []
    if n:
        from . import timeline as tl_mod
        fps = float(tl_mod.rate(n))
        durs = [c["frames"] / fps for c in n["video"] if c["kind"] != "title"]
    elif rec_or_state.get("shots"):
        durs = [max(0.0, s["e"] - s["s"]) for s in rec_or_state["shots"] if s["e"] > s["s"]]
    med = round(statistics.median(durs), 2) if durs else None
    summary_bits = ([f"{taste.count(len(durs), 'clip')} (median {med:g} s)"] if durs and med else []) \
        + ([f"snapped to {style['snap']}"] if style.get("snap") else []) \
        + ([style["transitions"]] if style.get("transitions") else []) \
        + ([style["overlays"]] if style.get("overlays") else []) \
        + ([f"music {style['music']}"] if style.get("music") else [])
    return {"mode": "timeline", "clips": len(durs), "median_clip_s": med, **style,
            "summary": ", ".join(summary_bits) or "visual edit"}


def revision_digest(ops: list[dict], seconds: dict | None = None, instruction: str = "") -> dict | None:
    """Compact high-signal summary of what the user changed in a draft, preserving hook and contrast."""
    instr = " ".join(str(instruction or "").split())
    drops, adds, other = [], [], []
    for o in ops:
        op = o.get("op")
        if op == "drop":
            drops.append(f'dropped "{clip_text(o["text"], EXCERPT_WORDS)}"')
        elif op == "add":
            adds.append(f'added "{clip_text(o["text"], EXCERPT_WORDS)}"')
        elif op == "trim":
            drops.append(f'trimmed "{clip_text(o["words"], 14)}" from "{clip_text(o["sentence"], 18)}"')
        elif op == "extend":
            adds.append(f'kept "{clip_text(o["words"], 14)}" in "{clip_text(o["sentence"], 18)}"')
        elif op == "out":
            drops.append(f'{"unmuted" if o["kind"] == "muted" else "removed " + o["kind"]} "{clip_text(o["what"], 16)}"')
        elif op == "in":
            adds.append(f'{"muted" if o["kind"] == "muted" else "added " + o["kind"]} "{clip_text(o["what"], 16)}"')
        elif op == "retime":
            other.append(f'retimed "{o["from"]}" -> "{o["to"]}"')
        elif op in ("reorder", "move"):
            other.append("reordered passages" if op == "reorder" else "reordered clips")
    highlights = drops[:2] + adds[:2]
    if other and len(highlights) < 4:
        highlights.append(other[0])
    highlights = highlights[:4]
    if not highlights:
        return None
    out = {"highlights": highlights}
    if instr:
        out["instruction"] = clip_text(instr, EXCERPT_WORDS)
    if seconds and seconds.get("before") is not None and seconds.get("after") is not None:
        out["seconds"] = {"before": seconds["before"], "after": seconds["after"]}
    return out


def examples_for(purpose: str | None, *, rationale_only: bool = True) -> tuple[list[dict], list[dict]]:
    """Approved reference cuts and concrete revision pairs matching this purpose, best first.
    With rationale_only=True (the default for planning), raw unexplained diffs are excluded and
    reference cuts prefer explicitly pinned or annotated clips."""
    exs = [x for x in memory.profile()["examples"] if not purpose or not x.get("purpose") or memory.related(purpose, x["purpose"]) > 0]
    raw_cuts = [x for x in exs if x.get("example_kind") == "cut"]
    if rationale_only:
        curated_cuts = [x for x in raw_cuts if x.get("pinned", False) or x.get("note")]
        raw_cuts = curated_cuts
    cuts = sorted(raw_cuts, key=lambda x: (-memory.related(purpose, x.get("purpose")), not x.get("pinned", False), -int(x["id"][1:])))
    raw_revs = [x for x in exs if x.get("example_kind") == "revision"]
    if rationale_only:
        raw_revs = [x for x in raw_revs if x.get("instruction") or x.get("pinned", False)]
    revs = sorted(raw_revs, key=lambda x: (-memory.related(purpose, x.get("purpose")), not bool(x.get("instruction")), -int(x["id"][1:])))
    return cuts, revs


def distinct(items: list[dict], limit: int) -> list[dict]:
    """Select up to `limit` examples, preferring distinct source videos so one recording never dominates."""
    picked, seen_src = [], set()
    for x in items:
        src = x.get("source") or x.get("output") or x["id"]
        if src not in seen_src:
            picked.append(x)
            seen_src.add(src)
            if len(picked) >= limit:
                return picked
    for x in items:
        if x not in picked:
            picked.append(x)
            if len(picked) >= limit:
                break
    return picked


def reference_for(output) -> dict | None:
    """The pinned reference cut item for a rendered video path, if any."""
    out = str(Path(output).expanduser().resolve())
    return next((x for x in memory.profile()["examples"]
                 if x.get("example_kind") == "cut" and x.get("output") == out), None)


def _record(movie: Path) -> dict | None:
    """What framx saved with a movie it made, unless the file has changed since."""
    try:
        rec = json.loads(storage.record_path(movie).read_text())
        return rec if rec.get("mtime") == movie.stat().st_mtime_ns and "timeline" in rec else None
    except (OSError, ValueError):
        return None


def _cuts(n: dict) -> tuple[list[float], float]:
    """When each shot after the first one starts, and how long the movie is."""
    from .timeline import rate
    return [c["start"] / float(rate(n)) for c in n["video"][1:]], n["duration"]


def _add_rhythm(item: dict, starts: list[float], duration: float):
    """Note how the cuts of a reference fall on the beat of its music."""
    from . import film, media
    if media.probe(item["output"])["audio"] and (beats := film.rhythm(item["output"], starts, duration)):
        item["digest"]["rhythm"] = beats


def keep(items: list[dict]) -> list[dict]:
    """Store what the user ticked after a save. The rhythm of a cut is read only now, since that would hold up every save."""
    for x in items:
        if x.get("example_kind") == "cut" and x.get("output") and (rec := _record(Path(x["output"]))):
            _add_rhythm(x, *_cuts(rec["timeline"]))
    return memory.keep(items)


def add_reference(video, purpose: str | None = None, note: str = "", pinned: bool = True,
                  report=None, speech: bool | None = None) -> dict:
    """Store a finished clip (rendered by framx or imported from disk) as a reference cut in profile.json."""
    from . import index as idx_mod, media
    v = Path(video).expanduser().resolve()
    if not v.is_file():
        raise FileNotFoundError(f"{video}: no such file")
    clean_note = " ".join(str(note or "").split())
    if rec := _record(v):
        st = rec["settings"]
        use_purpose = " ".join(str(purpose or st.get("purpose") or "").split()) or None
        idx = edit.index_of(rec["source"]) if rec.get("source") else None
        item = {"kind": "examples", "example_kind": "cut", "purpose": use_purpose,
                "source": rec.get("source") or str(v), "output": str(v), "name": v.name,
                "duration": round(rec["timeline"]["duration"], 1), "size": st.get("size"),
                "captions": st.get("captions"), "caption_file": st.get("caption_file"), "end_card": st.get("end_card") or [],
                "pinned": pinned, "imported": False, "note": clean_note, "digest": cut_digest(idx, rec)}
        _add_rhythm(item, *_cuts(rec["timeline"]))
    else:
        info = media.probe(v)
        if not info["width"] or not info["duration"]:
            raise ValueError(f"{v.name} is not a video")
        use_purpose = " ".join(str(purpose or "").split()) or None
        use_speech = False if not info["audio"] else speech
        idx_mod.build(v, report=report or (lambda frac, msg: None), speech=use_speech)
        idx = edit.Index(v)
        dig = cut_digest(idx, {"imported": True, "duration": info["duration"],
                               "size": f"{info['width']}x{info['height']}", "shots": idx.shots})
        item = {"kind": "examples", "example_kind": "cut", "purpose": use_purpose,
                "source": str(v), "output": str(v), "name": v.name,
                "duration": round(info["duration"], 1), "size": f"{info['width']}x{info['height']}",
                "captions": None, "end_card": [], "pinned": pinned, "imported": True,
                "note": clean_note, "digest": dig}
        _add_rhythm(item, [s["s"] for s in idx.shots[1:]], info["duration"])
    return memory.keep([item])[0]


def as_text(x: dict) -> str:
    src = Path(x.get("source") or x.get("output") or "").name
    src_note = f"from {src}" if src else ""
    if x.get("example_kind") == "cut":
        bits = ([f"{x['duration']:g} s"] if x.get("duration") else []) \
            + ([x["size"]] if x.get("size") else []) \
            + ([f"captions from {x['caption_file']}"] if x.get("caption_file")
               else [f"captions {'on' if x['captions'] else 'off'}"] if x.get("captions") is not None else []) \
            + (["end card"] if x.get("end_card") else []) \
            + ([src_note] if src_note else [])
        dig = x.get("digest") or {}
        if dig.get("mode") == "speech":
            extra = ", ".join(v for k in ("music", "transitions", "overlays") if (v := dig.get(k)) and v != "straight cuts")
            body = f'"{dig.get("script") or dig.get("opening") or ""}"' + (f" [{extra}]" if extra else "")
        else:
            body = dig.get("summary") or "visual edit"
        if dig.get("rhythm"):
            from . import film
            body += f". {film.rhythm_text(dig['rhythm'])}"
        note = f' [user note: "{x["note"]}"]' if x.get("note") else ""
        return f"- [{x['id']}] {', '.join(bits)}: {body}{note}"
    sec = x.get("seconds") or {}
    span = f"{sec['before']:g} s -> {sec['after']:g} s" if sec.get("before") is not None and sec.get("after") is not None else ""
    head = ", ".join(b for b in (span, src_note) if b)
    parts = ([f'user asked: "{x["instruction"]}"'] if x.get("instruction") else []) \
        + (["; ".join(x["highlights"])] if x.get("highlights") else [])
    return f"- [{x['id']}]" + (f" ({head})" if head else "") + f" {' -> '.join(parts)}"
