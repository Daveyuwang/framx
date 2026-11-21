"""Review: the user changes a rendered video in the app, clip by clip and word by word, vidx renders it again,
logs what changed and offers what to remember."""
import json
import threading
from pathlib import Path

from . import edit, feedback, timeline
from .render import index_of, record_path, render_timeline

CONTEXT = 12  # words shown around each spoken clip, so its edges can move out by a few words


def record(output) -> dict:
    out = Path(output).expanduser().resolve()
    path = record_path(out)
    if not out.exists() or not path.exists():
        raise LookupError(f"{output} was not rendered by vidx: render it first")
    rec = json.loads(path.read_text())
    if "timeline" not in rec:
        raise LookupError(f"{output} was rendered by an older vidx: render it again to review it")
    return rec


def parts_in(m: dict, a: dict) -> list:
    """The music's parts where the track plays, in output seconds, with their letters."""
    out = []
    for s in m["sections"]:
        t0, t1 = (a["start"] + (t - a["in"]) / a["speed"] for t in (s["s"], s["e"]))
        if t1 > a["start"] and t0 < a["end"]:
            out.append([round(max(t0, a["start"]), 3), s.get("part", "")])
    return out


def state(out: str) -> dict:
    """Everything the page shows: the timeline's clips (with their words where they are speech), its text,
    its sound with waveforms and beats, the settings, the profile."""
    from . import sound
    rec = record(out)
    n, st, waves = rec["timeline"], rec["settings"], rec["sound"]["waves"]
    indexes, clips = {}, []

    def index(src):
        if src not in indexes:
            indexes[src] = index_of(src)
        return indexes[src]
    for k, (c, (s, e)) in enumerate(zip(n["video"], timeline.times(n))):
        clip = {"i": k, "kind": c["kind"], "t": round(s, 3), "d": round(e - s, 3), "label": timeline.name_of(c),
                "source": c.get("source") or c.get("image"), "words": [], "first": None, "last": None,
                "transition": c["transition"] and {"type": c["transition"]["type"],
                                                   "d": round(c["transition"]["frames"] / float(timeline.rate(n)), 3)}}
        clip.update({key: c[key] for key in ("in", "out", "speed", "reverse", "mute", "at", "title") if key in c})
        if c["kind"] == "clip" and c["speed"] == 1 and not c["reverse"]:
            idx = index(c["source"])
            span = idx and edit.edges(idx.words, c["in"], c["out"])
            if span:
                words = idx.words
                clip.update(first=span[0], last=span[1], words=[
                    {"k": j, "w": words[j]["w"], "s": words[j]["on"], "e": words[j]["off"],
                     "fixed": words[j].get("src") == "user", "unsure": edit.unsure(words[j])}
                    for j in range(max(0, span[0] - CONTEXT), min(len(words), span[1] + CONTEXT + 1))])
        clips.append(clip)
    audio = []
    for k, (a, note) in enumerate(zip(n["audio"], rec["sound"]["tracks"])):
        try:
            m = sound.music(a["source"]) if a["role"] == "music" else None
        except (OSError, RuntimeError):
            m = None  # the file moved since: the clip still opens, without beat lines
        place = lambda times: [round(a["start"] + (t - a["in"]) / a["speed"], 3) for t in times
                               if a["start"] <= a["start"] + (t - a["in"]) / a["speed"] <= a["end"]]
        audio.append({"i": k, "name": Path(a["source"]).name, **{key: a[key] for key in (
            "source", "start", "end", "in", "gain", "role", "loop", "fade_in", "fade_out")},
            "under": note["under"], "duck": a["duck"]["by"] if a["duck"] else 0, "ducks": note["ducks"],
            "wave": waves["audio"][k], "beats": place(m["beats"]) if m else [], "bars": place(m["bars"]) if m else [],
            "tempo": m["tempo"] if m else None, "parts": parts_in(m, a) if m else []})
    first = next((c for c in n["video"] if c.get("source")), None)
    info = index(first["source"]) if first else None
    names = list(dict.fromkeys(Path(c["source"]).name for c in clips if c["source"]))
    return {"output": out, "name": Path(out).name, "version": rec["mtime"], "duration": n["duration"],
            "source_name": names[0] if len(names) == 1 else f"{len(names)} files" if names else "titles",
            "source_size": f"{info.meta['width']}x{info.meta['height']}" if info else None, "size": st["size"],
            "settings": {**{k: st.get(k) for k in ("size", "fit", "focus", "captions", "length", "purpose", "caption_style")},
                         "focus": "follow" if st.get("reframe") == "follow" else st.get("focus")},
            "simple": bool(st.get("cuts")), "clips": clips, "audio": audio, "wave": waves["clips"],
            "overlays": [{"i": k, **{key: o[key] for key in ("kind", "start", "end") if key in o},
                          **({"text": o["text"], "position": o["position"]} if o["kind"] == "text" else {"name": Path(o["path"]).name})}
                         for k, o in enumerate(n["overlays"])],
            "cues": rec.get("cues") or [], "sound": {k: rec["sound"].get(k) for k in ("loudness", "peak", "voices")},
            "reviews": len(feedback.edits(out)), "profile": feedback.profile()}


def save(out: str, body: dict, lock: threading.Lock) -> dict:
    """Apply the page's changes to the timeline, render it again to the same file, log the review and propose
    what to keep. The body lists the clips, sound and text that stay, in order, each by its number in the
    rendered timeline ("i") with what changed (its words or times, speed, the transition into it), or as a new
    item. Text on screen is listed the same way, new text with its start, end and position."""
    rec = record(out)
    req, before = rec["request"], rec["settings"]
    fixes, indexes = [], {}

    def index(src):
        if src not in indexes:
            indexes[src] = edit.Index(src)
        return indexes[src]
    for f in body.get("fixes") or []:
        idx, k, text = index(f["source"]), int(f["k"]), " ".join(str(f["text"]).split())
        if text and 0 <= k < len(idx.words) and text != idx.words[k]["w"]:
            fixes.append({**idx.fix(k, text), "term": feedback.spelling(idx, k, text)})
    indexes.clear()  # read the corrected words again
    video, used = [], set()
    for c in body["clips"]:
        base = dict(req["video"][int(c["i"])]) if c.get("i") is not None else \
            {"title": c["title"]} if c.get("title") else {"source": c["source"]}
        if c.get("i") in used:
            base.pop("transition", None)  # a clip split in two keeps its transition on the first part
        used.add(c.get("i"))
        if c.get("first") is not None:
            words = index(base["source"]).words
            if not 0 <= int(c["first"]) <= int(c["last"]) < len(words):
                raise ValueError("each spoken clip needs a first word before its last word")
            base["in"], base["out"] = edit.span(words, int(c["first"]), int(c["last"]))
        elif c.get("in") is not None:
            base["in"], base["out"] = float(c["in"]), float(c["out"])
        if c.get("title") is not None:
            base["title"] = [x.strip() for x in c["title"] if x.strip()]
            if not base["title"]:
                continue
        if c.get("duration") is not None:
            base["duration"] = float(c["duration"])
        if c.get("speed") is not None and base.get("source") and "at" not in base:
            base["speed"] = float(c["speed"])
        if "transition" in c:  # {"type", "d"} from the clip before, or None for a straight cut
            base.pop("transition", None)
            if c["transition"]:
                base["transition"] = {"type": c["transition"]["type"], "duration": float(c["transition"]["d"])}
        video.append(base)
    if not video:
        raise ValueError("the clip would be empty: keep at least one clip")
    video[0].pop("transition", None)  # nothing comes before the first clip to fade from
    if video[0].get("background") == "blur":
        video[0].pop("background")
    st = body.get("settings") or {}
    tl = {**req, "video": video, "captions": bool(st.get("captions")), "size": st.get("size") or "source"}
    if "caption_style" in st:
        tl["caption_style"] = st["caption_style"] or None
    for field in ("fit", "focus"):  # a change here is meant for the whole video: it replaces the clips' own
        if st.get(field) and st[field] != before.get(field):
            tl[field] = st[field]
            tl["video"] = video = [{k: v for k, v in c.items() if k != field} for c in video]
    length = float(st["length"]) if st.get("length") not in (None, "") else None
    speech = [c for c in video if c.get("source") and "at" not in c]
    card = video[-1] if "title" in video[-1] else None
    simple = len({c["source"] for c in speech}) == 1 and len(speech) == len(video) - bool(card) and index_of(speech[0]["source"])
    if length and simple:  # the pauses absorb small differences; an end card takes 1 to 3 s of the total
        idx = index(speech[0]["source"])
        cuts = edit.fit(idx, [[c["in"], c["out"]] for c in speech], length - 2.0 if card else length)
        for c, (s, e) in zip(speech, cuts):
            c["in"], c["out"] = s, e
        left = timeline.card_room(cuts, idx.meta.get("fps") or 30.0, length, bool(card))
        if card:
            card["duration"] = left
    tl["length"] = length if simple else None
    if body.get("audio") is not None:
        tl["audio"] = []
        for a in body["audio"]:
            base = dict(req["audio"][int(a["i"])]) if a.get("i") is not None else {"source": a["source"]}
            for key in ("start", "in", "end", "fade_in", "fade_out", "gain", "under"):
                if a.get(key) is not None:
                    base[key] = float(a[key])
            if a.get("under") is not None:
                base.pop("gain", None)  # a level under the voices replaces the track's own gain
            if "duck" in a:  # the page sets how far it comes up between the voices; the timing stays as it was
                base["duck"] = {**(base["duck"] if isinstance(base.get("duck"), dict) else {}), "by": float(a["duck"])} if a["duck"] else None
            tl["audio"].append(base)
    if body.get("overlays") is not None:
        tl["overlays"] = [{**req["overlays"][int(o["i"])], **{k: o[k] for k in ("text", "start", "end") if o.get(k) is not None}}
                          if o.get("i") is not None else {"text": o["text"], "start": o.get("start", 0), "end": o.get("end"),
                                                          "position": o.get("position", "top")}
                          for o in body["overlays"]]
    with lock:
        r = render_timeline(tl, out)
    after = record(out)["settings"]
    idx = index_of(rec["source"]) if rec.get("source") else None
    ch = feedback.changes(idx, before, after, fixes)
    note = " ".join(str(body.get("note") or "").split())
    props = feedback.proposals(idx, ch["ops"], before.get("purpose"), fixes, note,
                               kept=r["duration"] if after.get("cuts") else None)
    entry = feedback.log({"output": out, "source": rec.get("source"), "purpose": before.get("purpose"), "before": before,
                          "after": after, "ops": ch["ops"], "cost": ch["cost"], "seconds": ch["seconds"], "note": note,
                          "proposals": props})
    for p in props:
        p["edit"] = entry["id"]
    cuts = timeline.cuts_of(r["timeline"])
    problems = [p for p in edit.check(idx, cuts[1]) if "overlaps" in p or "cuts into" in p] if cuts and idx else r["clipped"]
    return {"state": state(out), "edit": entry["id"], "changes": [feedback.say(o) for o in ch["ops"]],
            "cost": ch["cost"], "proposals": props, "problems": problems}
