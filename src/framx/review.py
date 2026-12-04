"""Review: the user changes a rendered video in the app, clip by clip and word by word, framx renders it again,
logs what changed and offers what to remember."""
import json
import threading
import time
from functools import cache
from pathlib import Path

from . import edit, feedback, render, timeline
from .generate import made_note
from .media import probe
from .render import index_of, record_path, render_preview, render_timeline

CONTEXT = 12  # words shown around each spoken clip, so its edges can move out by a few words


def record(output) -> dict:
    out = Path(output).expanduser().resolve()
    path = record_path(out)
    if not out.exists() or not path.exists():
        raise LookupError(f"{output} was not rendered by framx: render it first")
    rec = json.loads(path.read_text())
    if "timeline" not in rec:
        raise LookupError(f"{output} was rendered by an older framx: render it again to review it")
    return rec


def adopt(output, change: str) -> str:
    """Keep a change made with other tools to a video framx rendered, written over the same file, as part of that
    render: its record takes the file's new mtime and notes the change under "outside". The file must keep the size
    and length its timeline makes (render.unlike). Not a new version: the timeline did not change."""
    out = Path(output).expanduser().resolve()
    change = " ".join(str(change or "").split())
    if not change:
        raise ValueError('change: say what you changed, in a few words, such as "colour grade with a LUT"')
    rec = record(out)
    mtime = out.stat().st_mtime_ns
    if rec["mtime"] == mtime:
        raise ValueError(f"{out.name} has not changed since framx rendered it or you last adopted it: there is nothing to adopt")
    why = render.unlike(probe(out), rec["timeline"], out.name)
    if why:
        raise ValueError(why)
    with feedback.locked():
        now = record(out)
        if now["mtime"] != rec["mtime"] or out.stat().st_mtime_ns != mtime:
            raise ValueError(f"{out.name} changed again while adopting it, or framx rendered it again: check it with "
                             "check_video, then adopt it again if it still has your change")
        feedback._write(record_path(out), {**now, "mtime": mtime, "outside": (now.get("outside") or []) + [change]})
    return (f"adopted {out}: {change}. check_video checks it with its timeline again and reads its captions and picture "
            "from the file; the app opens, checks and saves it. A new render of this file, yours or the user's in the "
            "app, starts from the timeline without this change.")


def parts_in(m: dict, a: dict) -> list:
    """The music's parts where the track plays, in output seconds, with their letters."""
    out = []
    for s in m["sections"]:
        t0, t1 = (a["start"] + (t - a["in"]) / a["speed"] for t in (s["s"], s["e"]))
        if t1 > a["start"] and t0 < a["end"]:
            out.append([round(max(t0, a["start"]), 3), s.get("part", "")])
    return out


def word_range(words: list, start: int, stop: int) -> list:
    return [{"k": k, "w": words[k]["w"], "s": words[k]["on"], "e": words[k]["off"],
             "fixed": words[k].get("src") == "user", "unsure": edit.unsure(words[k])}
            for k in range(max(0, start), min(len(words), stop))]


def asked(row: dict) -> dict:
    """A proposal the user used or discarded, as a line in the Assistant conversation."""
    t = row.get("t") or time.mktime(time.strptime(row["time"], "%Y-%m-%d %H:%M:%S"))  # rows before "t": local time
    return {"t": t, "text": row.get("instruction") or "",
            "outcome": "accepted" if row.get("outcome") == "accepted" else "discarded",
            "summary": row.get("proposal_summary") or row.get("summary") or ""}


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
        clip = {"i": k, "kind": c["kind"], "t": round(s, 3), "end": round(e, 3), "d": round(e - s, 3), "label": timeline.name_of(c),
                "source": c.get("source") or c.get("image"), "words": [], "first": None, "last": None,
                "transition": c["transition"] and {"type": c["transition"]["type"],
                                                   "d": round(c["transition"]["frames"] / float(timeline.rate(n)), 3)}}
        clip.update({key: c[key] for key in ("in", "out", "speed", "reverse", "mute", "at", "title") if key in c},
                    split=timeline.split(c),  # two crops the agent placed, which the app's crop controls would replace
                    made=clip["source"] and made_note(clip["source"]))  # where the file came from, from its .made.json
        if c["kind"] == "clip" and c["speed"] == 1 and not c["reverse"]:
            idx = index(c["source"])
            span = idx and edit.edges(idx.words, c["in"], c["out"])
            if span:
                clip.update(first=span[0], last=span[1],
                            words=word_range(idx.words, span[0] - CONTEXT, span[1] + CONTEXT + 1))
        clips.append(clip)
    audio = []
    for k, (a, note) in enumerate(zip(n["audio"], rec["sound"]["tracks"])):
        try:
            m = sound.music(a["source"]) if a["role"] == "music" and timeline.keeps_audio_timing(a.get("filters")) else None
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
    info = index(first["source"]) if first and not first.get("sequence") else None
    dimensions = info.meta if info else (first or {}).get("sequence")
    names = list(dict.fromkeys(Path(c["source"]).name for c in clips if c["source"]))
    logged = feedback.edits(out, include_rejected=True)
    own = n.get("caption_file")  # the agent's own subtitle script, which the app cannot change
    return {"output": out, "name": Path(out).name, "version": rec["mtime"], "duration": n["duration"],
            "caption_file": own and {"name": Path(own["path"]).name, "captions": len(own["captions"])},
            # changes made outside framx and adopted, which a render here leaves out; or one not adopted yet
            "outside": rec.get("outside") or [], "changed": bool(changed := render.changed_after(Path(out).expanduser().resolve())),
            "replaced": not changed and Path(out).expanduser().resolve().stat().st_mtime_ns != rec["mtime"],
            "source_name": names[0] if len(names) == 1 else f"{len(names)} files" if names else "titles",
            "source_size": f"{dimensions['width']}x{dimensions['height']}" if dimensions else None, "size": st["size"],
            "settings": {**{k: st.get(k) for k in ("size", "fit", "focus", "captions", "length", "purpose", "caption_style")},
                         "focus": "follow" if st.get("reframe") == "follow" else st.get("focus"),
                         "caption_style": feedback.kept_look(st.get("caption_style"), st.get("size"), whole=True),
                         "caption_highlight_default": render.caption_highlight_default(n)},
            "simple": bool(st.get("cuts")), "clips": clips, "audio": audio, "wave": waves["clips"],
            "overlays": [{"i": k, **{key: o[key] for key in ("kind", "start", "end") if key in o},
                          **({"text": o["text"], "position": o["position"]} if o["kind"] == "text"
                             else {"name": f"Waveform of the {o['waveform']}", "waveform": o["waveform"], "box": o["box"]}
                             if o["kind"] == "waveform"
                             else {"name": Path(o["path"]).name, "path": o["path"], "box": o["box"], "still": o["still"],
                                   "blend": o.get("blend", "normal")})}
                         for k, o in enumerate(n["overlays"])],
            "cues": rec.get("cues") or [], "sound": {k: rec["sound"].get(k) for k in ("loudness", "peak", "voices")},
            "history": [{"id": h["id"], "time": h["time"], "by": h["by"], "duration": h["duration"],
                         "size": h["size"], "clips": h["clips"], "outside": h.get("outside") or []}
                        for h in reversed(rec.get("history") or [])],
            "reference_id": (ref := feedback.reference_for(out)) and ref["id"],
            "reviews": sum(e.get("kind", "review") != "proposal_rejected" for e in logged),
            "asks": [asked(e) for e in logged if e.get("kind") == "proposal_rejected" or e.get("outcome") == "accepted"],
            "profile": feedback.profile()}


def save(out: str, body: dict, lock: threading.Lock) -> dict:
    with lock:
        return _save(out, body)


CHANGED = ("This video changed outside framx after it was rendered, and rendering it here would replace that change. "
           "Ask the agent that changed it to adopt the change or to render the video again.")
REPLACED = ("This video was changed outside framx to another length or size, so it is no longer the edit shown here. "
            "Ask the agent to make that change in the timeline and render it again, or to keep its version in another file.")


def _current_render(out: str, body: dict) -> dict:
    """The record of the render the page shows, which the app may render over: refused when a newer render replaced
    it, or when the file changed outside framx since it was rendered."""
    rec = record(out)
    if body.get("version") is not None and str(rec["mtime"]) != str(body["version"]):
        raise ValueError("A newer render is available. Reopen the clip to edit that version.")
    p = Path(out).expanduser().resolve()
    if p.stat().st_mtime_ns != rec["mtime"]:
        raise ValueError(CHANGED if render.changed_after(p) else REPLACED)
    return rec


def _edited_timeline(rec: dict, body: dict, index) -> dict:
    req, before = rec["request"], rec["settings"]
    video, used = [], set()
    for c in body["clips"]:
        base = dict(req["video"][int(c["i"])]) if c.get("i") is not None else \
            {"title": c["title"]} if c.get("title") else {"image": c["image"]} if c.get("image") else {"source": c["source"]}
        if c.get("i") is None and c.get("at") is not None:  # a frame of the source, held
            base["at"] = float(c["at"])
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
        if c.get("speed") is not None and (base.get("source") or base.get("sequence")) and "at" not in base:
            base["speed"] = float(c["speed"])
        if "transition" in c:  # {"type", "d"} from the clip before, or None for a straight cut
            base.pop("transition", None)
            if c["transition"]:
                base["transition"] = {"type": c["transition"]["type"], "duration": float(c["transition"]["d"])}
        video.append(base)
    if not video:
        raise ValueError("the clip would be empty: keep at least one clip")
    video[0].pop("transition", None)  # nothing comes before the first clip to fade from
    if "title" in video[0] and video[0].get("background") == "blur":  # a blurred card shows the frame before it
        video[0].pop("background")
    st = body.get("settings") or {}
    size = st.get("size") or "source"
    if req.get("caption_file"):  # drawn in the frame's pixels, so the shape stays
        first = next((c for c in rec["timeline"]["video"] if c.get("source")), None)
        if size == "source" and first:  # the editor's name for the shape of the first clip's footage (state's source_size)
            meta = first.get("sequence")
            if not meta:
                info = index(first["source"])
                meta = info.meta if info else probe(first["source"])
            size = f"{meta['width']}x{meta['height']}"
        if size != before.get("size"):
            raise ValueError(f"The captions come from {Path(req['caption_file']).name}, which the agent wrote for this "
                             "shape. Ask the agent to change the shape.")
    tl = {**req, "video": video, "captions": bool(st.get("captions")), "size": size}
    if "caption_style" in st:
        tl["caption_style"] = st["caption_style"] or None
    for field in ("fit", "focus"):  # a change here is meant for the whole video: it replaces the clips' own
        prev = ("follow" if before.get("reframe") == "follow" else before.get("focus")) if field == "focus" else before.get(field)
        if st.get(field) and st[field] != prev:
            tl[field] = st[field]
            tl["video"] = video = [{k: v for k, v in c.items() if k != field} for c in video]
    length = float(st["length"]) if st.get("length") not in (None, "") else None
    speech = [c for c in video if c.get("source") and "at" not in c]
    card = video[-1] if "title" in video[-1] else None
    simple = (bool(speech) and len({c["source"] for c in speech}) == 1
              and len(speech) == len(video) - bool(card)
              and all(c.get("speed", 1) == 1 and not c.get("reverse") and not c.get("transition") for c in speech)
              and not (card and card.get("transition"))
              and bool(index_of(speech[0]["source"])))
    if length and simple:  # the pauses absorb small differences; an end card takes 1 to 3 s of the total
        idx = index(speech[0]["source"])
        edges = [[c.get("in", 0), c.get("out", idx.meta["duration"])] for c in speech]
        cuts = edit.fit(idx, edges, length - 2.0 if card else length)
        try:
            left = timeline.card_room(cuts, idx.meta.get("fps") or 30.0, length, bool(card))
        except ValueError:
            spoken = sum(e - s for s, e in edges)
            if before.get("length") is None or float(before["length"]) != length:  # the user asked for this length now
                raise ValueError(f"the kept words run {spoken:.1f} s, which does not fit {length:g} s"
                                 + (" with an end card of 1 to 3 s" if card else "")
                                 + ": change the length, or keep more or fewer words") from None
            # the length came with the clip, and the words the user kept no longer fill it: the clip follows the edit
            length, cuts = None, edges
            left = min(3.0, max(1.0, float(card.get("duration") or 2.0))) if card else 0.0
        for c, (s, e) in zip(speech, cuts):
            c["in"], c["out"] = s, e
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
        keys = ("text", "start", "end", "position", "box", "blend")
        tl["overlays"] = [{**req["overlays"][int(o["i"])], **{k: o[k] for k in keys if o.get(k) is not None}} if o.get("i") is not None
                          else {"image": o["image"], "start": o.get("start", 0), "end": o.get("end"), "box": o.get("box"),
                                "blend": o.get("blend", "normal")} if o.get("image")
                          else {"text": o["text"], "start": o.get("start", 0), "end": o.get("end"), "position": o.get("position", "top")}
                          for o in body["overlays"]]
    return tl


def preview(out: str, body: dict, destination: Path, lock: threading.Lock) -> dict:
    with lock:
        rec = _current_render(out, body)
        tl = _edited_timeline(rec, body, cache(edit.Index))
        return render_preview(tl, destination, body.get("fixes") or [], body.get("preview_frames"))


_UNSET = object()


def _validate_fixes(body: dict, index):
    for f in body.get("fixes") or []:
        index(f["source"])
        int(f["k"])


def apply_fixes(body: dict, index) -> list:
    fixes = []
    for f in body.get("fixes") or []:
        idx, k, text = index(f["source"]), int(f["k"]), " ".join(str(f["text"]).split())
        if text and 0 <= k < len(idx.words) and text != idx.words[k]["w"]:
            fixes.append({**idx.fix(k, text), "term": feedback.spelling(idx, k, text)})
    return fixes


def _save(out: str, body: dict) -> dict:
    rec = _current_render(out, body)
    index = cache(edit.Index)
    _validate_fixes(body, index)
    tl = _edited_timeline(rec, body, index)
    r = render_timeline(tl, out, by="user", use_defaults=False, fixes=body.get("fixes") or [])
    warning = None
    try:
        fixes = apply_fixes(body, index)
    except (OSError, LookupError, ValueError) as err:
        fixes, warning = [], f"Saved the clip, but could not save word fixes to the source index: {err}"
    saved_rec = record(out)
    after = saved_rec["settings"]
    sent, had = (body.get("settings") or {}).get("length"), rec["settings"].get("length")
    if after.get("length") is None and had is not None and sent not in (None, "") and float(sent) == float(had):
        after = {**after, "length": had}  # the length yielded to the words the user left out; they did not change it
    # the changes made outside framx that this save replaced, as the record it replaced had them (read under its lock)
    logged = log_review(out, {**rec, "outside": r.get("replaced")}, after, r["duration"], body, fixes, final_rec=saved_rec)
    cuts = timeline.cuts_of(r["timeline"])
    idx = index_of(cuts[0]) if cuts else None
    problems = [p for p in edit.check(idx, cuts[1]) if "overlaps" in p or "cuts into" in p] if cuts and idx else r["clipped"]
    out_res = {"state": state(out), **logged, "problems": problems}
    if warning:
        out_res["warning"] = warning
    return out_res


def log_review(out, rec, after, duration, body, fixes, *, final_rec=None, instruction: str = "",
               outcome: str | None = None, proposal_summary: str = "", proposal_ops: list | None = None,
               after_source=_UNSET):
    out = str(Path(out).expanduser().resolve())
    before = rec["settings"]
    src_before = rec.get("source")
    src_after = (final_rec.get("source") if final_rec else src_before) if after_source is _UNSET else after_source
    idx_manual = index_of(src_before) if src_before and src_before == src_after else None
    ch = feedback.changes(idx_manual, before, after, fixes)
    note = " ".join(str(body.get("note") or "").split())
    clean_instr = " ".join(str(instruction or "").split())
    final_seconds = None
    if proposal_ops is not None and final_rec:
        idx_final = index_of(src_before) if src_before and src_before == final_rec.get("source") else None
        net_ch = feedback.changes(idx_final, before, final_rec["settings"], fixes)
        ops_for_props = net_ch["ops"]
        secs_for_props = net_ch["seconds"]
        final_seconds = net_ch["seconds"]
    else:
        ops_for_props = ch["ops"] + (proposal_ops or [])
        secs_for_props = ch["seconds"]
    final_src = final_rec.get("source") if final_rec else src_after
    idx_for_props = index_of(final_src) if final_src else None
    props = feedback.proposals(idx_for_props, ops_for_props, before.get("purpose"), fixes, note, kept=duration,
                               after=final_rec or after, seconds=secs_for_props, output=out,
                               source=final_src, instruction=clean_instr)
    payload = {"output": out, "source": src_before, "purpose": before.get("purpose"), "before": before,
               "after": after, "ops": ch["ops"], "cost": ch["cost"], "seconds": ch["seconds"], "note": note,
               "proposals": props}
    if clean_instr:
        payload["instruction"] = clean_instr
    if outcome:
        payload["outcome"] = outcome
    if proposal_summary:
        payload["proposal_summary"] = proposal_summary
    if proposal_ops:
        payload["proposal_ops"] = proposal_ops
    if final_seconds:
        payload["final_seconds"] = final_seconds
    if rec.get("outside"):  # the version this save replaced had changes made outside framx, which it leaves out
        payload["outside"] = rec["outside"]
    entry = feedback.log(payload)
    for p in props:
        p["edit"] = entry["id"]
    return {"edit": entry["id"], "changes": [feedback.say(o) for o in ch["ops"]], "cost": ch["cost"], "proposals": props}


def revert(out: str, rev_id: str, lock: threading.Lock) -> dict:
    """Restore an earlier timeline snapshot of `out` by re-rendering it, keeping the displaced version in history."""
    with lock:
        rec = _current_render(out, {})
        hit = next((h for h in rec.get("history") or [] if h["id"] == rev_id), None)
        if not hit:
            raise LookupError(f"no saved version {rev_id}")
        render_timeline(hit["request"], out, by="revert", use_defaults=False)
        return {"reverted": rev_id, "state": state(out)}
