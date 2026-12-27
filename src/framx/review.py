"""Review: the user changes a rendered video in the app, clip by clip and word by word, framx renders it again,
logs what changed and offers what to remember."""
import copy
import json
import os
import threading
import time
from collections import Counter
from fractions import Fraction
from functools import cache
from pathlib import Path

from . import (auto_frame, captioning, drafts, edit, edit_log, follow, footage, habits, hand_edits, hide, layers, memory, records,
               recut, reference_cuts, render, sequence, spoken_words, storage, subtitle_tracks, taste, timeline, timeline_diff)
from .media import probe
from .records import made_note
from .edit import index_of
from .render import record_path, render_preview, render_timeline

CONTEXT = 12  # words shown around each spoken clip, so its edges can move out by a few words
CAPTION_LOOK = "face", "size", "colour", "box", "bottom", "left", "right"  # what the page draws captions with


def record(output) -> dict:
    out = Path(output).expanduser().resolve()
    path = record_path(out)
    if moved := render.moved_record(out):  # a copy, or another export now has this name
        return moved
    if not out.exists():
        raise LookupError(f"{output}: no such file")
    if not path.exists():
        raise LookupError(f"{output} was not rendered by framx: render it first")
    rec = json.loads(path.read_text())
    if "timeline" not in rec:
        raise LookupError(f"{output} was rendered by an older framx: render it again to review it")
    return rec


def _earlier_cut(path, rec) -> bool:
    """Whether the record at `path` is of an earlier cut of the same movie."""
    try:
        return timeline_diff.shared(json.loads(path.read_text())["timeline"], rec["timeline"]) >= hand_edits.SAME_MOVIE
    except (OSError, ValueError, KeyError):
        return False


def reopen(output) -> dict:
    """The record of a movie the app opens. One that was renamed, moved or copied first gets a record of its own, so it
    can be saved where it is. The original's record stays."""
    out = Path(output).expanduser().resolve()
    if moved := render.moved_record(out):
        if not (same := _earlier_cut(record_path(out), moved)):  # another movie had this name
            render.keep_versions(record_path(out))
        if old := moved.pop("renamed", None):
            if not same:
                record_path(out).unlink(missing_ok=True)  # its versions are not the ones of this movie
            render.save_record(record_path(out), moved, own=moved.get("history") or ())
            drafts.follow(old, moved)
            edit_log.follow(old, out)
        elif "history" in moved:  # the same movie with a new date
            storage.write_json(record_path(out), moved)
        else:  # a backup of an earlier version, put back
            render.save_record(record_path(out), moved)
    return record(out)


def follow_renames():
    """Movies someone renamed get a record at their new name, so the library still lists them. Looks only for files of
    the same length in the folder each missing movie was in."""
    lengths = {digest: int(length) for length, _, digest in (f.stem.partition("-") for f in render._movies().glob("[!.]*.json"))}
    missing = {}
    for path in (storage.cache_dir() / "renders").glob("*.json"):
        try:
            rec = json.loads(path.read_text())
            movie, length = Path(rec["output"]), lengths.get((rec.get("movie_hash") or "")[:16])
        except (OSError, ValueError, KeyError):
            continue
        if length and not movie.exists():
            missing.setdefault(movie.parent, set()).add(length)
    for folder, gone in missing.items():
        try:
            for f in os.scandir(folder):
                if f.is_file() and f.stat().st_size in gone and render.moved_record(f.path):
                    reopen(f.path)
        except OSError:  # a folder that is gone or cannot be read
            continue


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
    with storage.locked():
        now = record(out)
        if now["mtime"] != rec["mtime"] or out.stat().st_mtime_ns != mtime:
            raise ValueError(f"{out.name} changed again while adopting it, or framx rendered it again: check it with "
                             "check_video, then adopt it again if it still has your change")
        storage.write_json(record_path(out), {**now, "mtime": mtime, "outside": (now.get("outside") or []) + [change]})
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
             "cut": edit.span(words, k, k),  # where a shot starts at this word, and where one ends after it
             "fixed": words[k].get("src") == "user", "unsure": edit.unsure(words[k])}
            for k in range(max(0, start), min(len(words), stop))]


def asked(row: dict) -> dict:
    """A proposal the user used or discarded, as a line in the Assistant conversation."""
    t = row.get("t") or time.mktime(time.strptime(row["time"], "%Y-%m-%d %H:%M:%S"))  # rows before "t": local time
    return {"t": t, "text": row.get("instruction") or "",
            "outcome": "accepted" if row.get("outcome") == "accepted" else "discarded",
            "summary": row.get("proposal_summary") or row.get("summary") or ""}


def _shot_state(entry: dict) -> dict:
    out = {
        "id": entry["id"],
        "take": entry["take"],
        "stage": entry["stage"],
        "status": entry["status"],
        "reasons": entry["reasons"],
        "marks": entry["marks"],
        "size": entry["size"],
        "media_size": entry["media_size"],
        "frames": entry["frames"],
        "used_frames": entry["used_frames"],
    }
    for opt in ("params", "project", "rebuild"):
        if opt in entry:
            out[opt] = entry[opt]
    return out


def _clear(c: dict) -> bool:
    """Whether a shot can be transparent. Edits saved by framx 0.9.3 say so only for frame sequences, beside their frames."""
    return bool(c.get("alpha") or c.get("sequence", {}).get("alpha"))


def state(out: str) -> dict:
    """Everything the page shows: the timeline's clips (with their words where they are speech), its text,
    its sound with waveforms and beats, the settings, the profile."""
    from . import sound
    rec = record(out)
    n, st, waves = rec["timeline"], rec["settings"], rec["sound"]["waves"]
    req = rec.get("request") or {}
    req_video = req.get("video") or []
    prev_snap = (rec.get("history") or [None])[-1]
    shot_map = records.status(n, prev=prev_snap, check_prev_identity=False)
    alt_probed: dict = {}
    pic_probed: dict[str, list[int] | None] = {}
    indexes, clips = {}, []
    rate = timeline.rate(n)
    fps_val = float(rate)
    subtitles = []
    for i, row in enumerate(req.get("subtitles") or []):
        start, end = float(row["start"]), float(row["end"])
        first, stop = captioning.subtitle_frames(start, end, rate)
        subtitles.append({"start": start, "end": end, "text": str(row["text"]),
                          "frame": first if first < min(n["frames"], stop) else None})
        if i in rec.get("typed_subtitles", ()):
            subtitles[-1]["typed"] = True
    in_order = sorted(subtitles, key=lambda row: row["start"])
    lines = [(row["start"], row["end"], row["text"]) for row in in_order]
    for row, words, said in zip(in_order, spoken_words.written_words(n, lines), spoken_words.said_by_shots(n, lines)):
        row["words"] = [{"w": word["w"].strip(), "s": word["s"], "e": word["e"], **({"said": by} if by and not row.get("typed") else {})}
                        for word, by in zip(words, said)]
    tl_fit = req.get("fit") or "crop"
    tl_focus = req.get("focus")
    look = captioning.caption_look(n, captioning.spoken_cjk(spoken_words.speech_of(n)))
    caption_box = captioning.caption_box(n, look, look["rows"]) if n.get("subtitles") or rec.get("cues") else None

    def index(src):
        if src not in indexes:
            indexes[src] = index_of(src)
        return indexes[src]

    def source_duration(src, target=None):
        """A moved file can still be opened for review. Its trim bounds stay conservative."""
        try:
            info = probe(src)
            if target is not None:
                target["has_audio"] = bool(info.get("audio"))
                target["source_fps"] = None if info["alpha"] else info["fps"]  # nothing is drawn between transparent pictures
            return round(float(info["duration"]), 6)
        except (OSError, RuntimeError, ValueError, TypeError, KeyError):
            return None

    def clip_picture(c: dict) -> list[int] | None:
        if c["kind"] not in ("clip", "sequence", "freeze", "image"):
            return None
        if c.get("camera") and c["camera"].get("picture"):
            return [int(c["camera"]["picture"][0]), int(c["camera"]["picture"][1])]
        if c.get("sequence"):
            return [int(c["sequence"]["width"]), int(c["sequence"]["height"])]
        src_path = c.get("source") or c.get("image")
        if src_path:
            if src_path not in pic_probed:
                try:
                    meta = probe(src_path)
                except (OSError, RuntimeError, ValueError):  # a file that was moved may still have its transcript
                    meta = getattr(index(src_path), "meta", {})
                pic_probed[src_path] = [int(meta["width"]), int(meta["height"])] if meta.get("width") and meta.get("height") else None
            if pic_probed[src_path]:
                return list(pic_probed[src_path])
        if c.get("link") and c["link"].get("media_size"):
            return [int(c["link"]["media_size"][0]), int(c["link"]["media_size"][1])]
        return None

    for k, (c, (s, e)) in enumerate(zip(n["video"], timeline.times(n))):
        clip = {"i": k, "kind": c["kind"], "t": round(s, 3), "end": round(e, 3), "d": round(e - s, 3), "label": timeline.name_of(c),
                "start_frame": int(c.get("start", 0)), "frames": int(c.get("frames", 0)),
                "source": c.get("source") or c.get("image"), "words": [], "first": None, "last": None,
                "transition": c["transition"] and {"type": c["transition"]["type"],
                                                   "d": round(c["transition"]["frames"] / fps_val, 3)}}
        clip.update({key: c[key] for key in ("in", "out", "speed", "reverse", "mute", "mute_at", "at", "title", "j_cut", "l_cut") if key in c},
                    split=timeline.split(c),  # two crops the agent placed, which the app's crop controls would replace
                    made=clip["source"] and made_note(clip["source"]))  # where the file came from, from its .made.json
        if c["kind"] == "color":
            clip["color"] = c["color"]
        if c["kind"] == "sequence":
            clip["sequence"] = c["sequence"]
        if _clear(c):
            clip["alpha"] = True
        if path := c.get("crop_path") or rec.get("crop_paths", {}).get(str(k)):  # framx 0.9.3 kept it beside the edit
            clip["tracking"] = {key: path[key] for key in ("in", "keys", "native", "window")}
        if c.get("background") and str(c["background"]).startswith("#"):
            clip["background"] = c["background"]
        if c.get("motion"):
            clip.update(motion=dict(c["motion"]), background=c["background"])
        if c.get("filters") or c.get("stabilize") or c.get("slide_panels") or c.get("auto_window"):
            clip["filtered"] = True
        if view := _saved_view({**c, "crop_path": path} if path else c, n, caption_box):
            clip["view"] = view
        if c.get("hide"):
            clip["hide"] = c["hide"]
        if c["kind"] == "clip":
            clip["source_duration"] = source_duration(c["source"], clip)
        if pic := clip_picture(c):
            clip["picture"] = pic
        if c.get("zoom") is not None:
            clip["zoom"] = list(c["zoom"])
        if c.get("look"):
            clip["look"] = dict(c["look"])
        if c["kind"] == "clip" and abs(float(c.get("gain") or 0.0)) >= 0.05:
            clip["gain"] = round(float(c["gain"]), 2)
        if c.get("camera"):  # the window moving inside the picture, its windows as [x, y, width, height] of the picture
            cam = c["camera"]
            clip["camera"] = {**{key: cam[key] for key in timeline.CAMERA_KEYS if key in cam},
                              "windows": [[round(v, 4) for v in (w[0], w[1], w[2] - w[0], w[3] - w[1])] for w in cam["windows"]]}
        if c["kind"] == "clip" and c["speed"] == 1 and not c["reverse"]:
            idx = index(c["source"])
            span = idx and edit.edges(idx.words, c["in"], c["out"])
            if span:
                clip.update(first=span[0], last=span[1],
                            words=word_range(idx.words, span[0] - CONTEXT, span[1] + CONTEXT + 1))
        raw_c = req_video[k] if k < len(req_video) and isinstance(req_video[k], dict) else None
        if raw_c:
            clip.update({key: True for key in ("stabilize", "smooth") if raw_c.get(key)})
            if "camera" in clip and (raw_c.get("camera") or {}).get("land") is None:
                clip["camera"]["land"] = None  # it lands as the shot ends, also when the page makes that shorter or longer
            if "region" in raw_c:
                clip["region"] = raw_c["region"]
            if raw_c.get("fit") and raw_c["fit"] != tl_fit and not c.get("camera"):
                clip["own_fit"] = raw_c["fit"]
            if raw_c.get("focus") not in (None, "auto") and raw_c["focus"] != tl_focus and not c.get("camera") and not clip["split"]:
                clip["own_focus"] = copy.deepcopy(raw_c["focus"])
            if isinstance(raw_c.get("story"), str) and raw_c["story"].strip():
                clip["story"] = raw_c["story"].strip()
            if raw_c.get("alternative") is not None:
                alt = timeline.alternative_info(raw_c, n, k, probed=alt_probed)
                clip["alternative"] = {
                    "label": alt["label"],
                    "kind": alt["kind"],
                    "source": alt["source"],
                    "duration": alt["duration"],
                    "fits": alt["fits"],
                    "shortfall": alt["shortfall"],
                    "neighbour_frames": alt["neighbour_frames"],
                    "neighbour_s": alt["neighbour_s"],
                    "story": alt["story"],
                    **({"handles": alt["handles"]} if alt["handles"] is not None else {}),
                    **({"reason": alt["reason"]} if alt.get("reason") else {}),
                }
        if shot := shot_map.get(f"video clip {k + 1}"):
            clip["shot"] = _shot_state(shot)
        clips.append(clip)
    req_audio = req.get("audio") or []
    audio = []
    for k, (a, note) in enumerate(zip(n["audio"], rec["sound"]["tracks"])):
        try:
            m = sound.music(a["source"]) if a["role"] == "music" and timeline.keeps_audio_timing(a.get("filters")) else None
        except (OSError, RuntimeError):
            m = None  # the file moved since: the clip still opens, without beat lines
        place = lambda times: [round(a["start"] + (t - a["in"]) / a["speed"], 3) for t in times
                               if a["start"] <= a["start"] + (t - a["in"]) / a["speed"] <= a["end"]]
        entry = {"i": k, "name": Path(a["source"]).name, **{key: a[key] for key in (
            "source", "start", "end", "in", "gain", "role", "loop", "fade_in", "fade_out")},
            "speed": a["speed"], "source_duration": source_duration(a["source"]),
            "under": note["under"], "duck": a["duck"]["by"] if a["duck"] else 0, "ducks": note["ducks"],
            **({"mute_at": a["mute_at"]} if "mute_at" in a else {}),
            **({"plays_on": True} if not a.get("anchor") and req_audio[k].get("end") is None else {}),  # until the movie or its file ends
            "wave": waves["audio"][k], "beats": place(m["beats"]) if m else [], "bars": place(m["bars"]) if m else [],
            "tempo": m["tempo"] if m else None, "parts": parts_in(m, a) if m else []}
        if a.get("anchor"):
            req_a = req_audio[k] if k < len(req_audio) and isinstance(req_audio[k], dict) else {}
            raw_pin = req_a.get("pin") if isinstance(req_a.get("pin"), dict) else None
            anc = a["anchor"]
            raw_in = float(req_a["in"]) if req_a.get("in") is not None else float(anc.get("in", a["in"]))
            src_dur = anc.get("duration")
            if src_dur is None:
                src_dur = entry["source_duration"]
            pin = ({**raw_pin, "source": anc["source"]} if raw_pin else
                   {"source": anc["source"], "at": anc["at"],
                    **({"sync": anc["sync"]} if anc.get("sync") is not None and anc["sync"] != raw_in else {}),
                    **({"until": anc["until"]} if anc.get("until") is not None else {})})
            entry.update(pin=pin, anchor=dict(anc), lost=bool(a.get("lost")),
                         speed=a["speed"], request_in=round(raw_in, 6), source_duration=src_dur)
        audio.append(entry)
    first = next((c for c in n["video"] if c.get("source")), None)
    if first and first.get("link") and first["link"]["stage"] == "preview":
        source_size = first["link"]["size"]
    else:
        source_size = clip_picture({**first, "camera": None}) if first else None
    overlays = []
    req_overlays = req.get("overlays") or []
    for k, o in enumerate(n["overlays"]):
        ov = {"i": k, **{key: o[key] for key in (
            "kind", "start", "end", "in", "speed", "loop", "fit", "opacity", "fade", "size", "color",
            "background", "bold", "panel_box", "above_captions", "end_offset", "alpha") if key in o}}
        raw_o = req_overlays[k] if k < len(req_overlays) else {}
        if o.get("filters") and (raw_o.get("filters") or not raw_o.get("region")):
            ov["filtered"] = True
        if seq := o.get("sequence"):
            ov.update(sequence=seq, source_duration=round(float(seq["count"] / Fraction(seq["fps"])), 6))
        if o.get("hide"):
            ov["hide"] = o["hide"]
        if o.get("move"):
            ov["moving"] = True
        if o["kind"] == "text":
            ov.update(text=o["text"], **_text_place(o, n, caption_box))
        elif o["kind"] == "waveform":
            ov.update(name=f"Waveform of the {o['waveform']}", waveform=o["waveform"], box=o["box"])
        else:
            ov.update(name=Path(o["path"]).name, path=o["path"], box=o["box"], still=o["still"],
                      blend=o.get("blend", "normal"))
            if not o["still"] and not o.get("sequence"):
                ov["source_duration"] = source_duration(o["path"])
            if o.get("focus"):
                ov["focus"] = o["focus"]
            if raw_o.get("region"):
                ov["region"] = raw_o["region"]
            if "focus" in ov or "region" in ov:
                ov["picture"] = clip_picture({"kind": "image", "image": o["path"]})
            if note := made_note(o["path"]):
                ov["made"] = note
            if shot := shot_map.get(f"overlay {k + 1}"):
                ov["shot"] = _shot_state(shot)
        overlays.append(ov)
    titles = memory.defaults(st.get("purpose")).get("title_style")
    names = list(dict.fromkeys(Path(c["source"]).name for c in clips if c["source"]))
    logged = edit_log.edits(out, include_rejected=True)
    own = n.get("caption_file")  # the agent's own subtitle script, which the app cannot change
    raw_story = req.get("story")
    story_beats = ([s.strip() for s in raw_story if isinstance(s, str) and s.strip()]
                   if isinstance(raw_story, list) else [])
    return {"output": out, "name": Path(out).name, "version": rec["mtime"], "duration": n["duration"],
            "fps": fps_val, "frames": int(n.get("frames", 0)),
            "caption_look": {**_caption_look(n, look), "places": [place for place in n.get("caption_places") or [] if place[2]]},
            "complex_picture": bool(n.get("filters") or n.get("caption_file")),
            **({"story": story_beats} if story_beats else {}),
            **({"compared_to": Path(rec["revision"]["base"]["output"]).name}
               if rec.get("revision") and not rec.get("outside") else {}),
            "caption_file": own and {"name": Path(own["path"]).name, "captions": len(own["captions"])},
            # changes made outside framx and adopted, which a render here leaves out; or one not adopted yet
            "outside": rec.get("outside") or [], "changed": bool(changed := render.changed_after(Path(out).expanduser().resolve())),
            "replaced": not changed and Path(out).expanduser().resolve().stat().st_mtime_ns != rec["mtime"],
            "source_name": names[0] if len(names) == 1 else f"{len(names)} files" if names else "titles",
            "source_size": "x".join(map(str, source_size)) if source_size else None, "size": st["size"],
            "other_fit": "auto" if "fit" in auto_frame.by_framx(req) else req.get("fit") or "auto",  # how a frame of another shape is filled unless the user chooses
            "settings": {**{k: st.get(k) for k in ("size", "fit", "focus", "captions", "length", "purpose", "caption_style")},
                         "focus": "follow" if st.get("reframe") == "follow" else st.get("focus"),
                         "caption_style": taste.kept_look(st.get("caption_style"), st.get("size"), whole=True),
                         **({"voice_clean": True} if n.get("voice_clean") else {}),
                         "caption_highlight_default": captioning.caption_highlight_default(n)},
            "simple": bool(st.get("cuts")), "clips": clips, "audio": audio, "wave": waves["clips"],
            "overlays": overlays,
            **({"hide_faces": True} if req.get("hide") else {}),  # also in what the user adds
            # the look a title added here starts with
            **({"title_style": {k: None if v == "none" else v for k, v in titles.items()}} if titles else {}),
            "subtitles": subtitles,
            **({"subtitle_tracks": subtitle_tracks.summary(n["subtitle_tracks"])} if n.get("subtitle_tracks") else {}),
            **({"caption_words": n["caption_words"]} if n.get("caption_words") else {}),
            "cues": rec.get("cues") or [], "track_speech": spoken_words.track_speech(n),
            "talk_on_screen": bool(timeline.talk_on_screen(n)),
            "sound": {k: rec["sound"].get(k) for k in ("loudness", "peak", "voices")},
            "history": [{"id": h["id"], "time": h["time"], "by": h["by"], "duration": h["duration"],
                         "size": h["size"], "clips": h["clips"], "outside": h.get("outside") or []}
                        for h in reversed(rec.get("history") or [])],
            "saved": {"by": rec.get("by") or "agent", "time": rec.get("rendered_at", rec["mtime"] / 1e9)},
            "reference_id": (ref := reference_cuts.reference_for(out)) and ref["id"],
            "reviews": sum(e.get("kind", "review") != "proposal_rejected" for e in logged),
            "asks": [asked(e) for e in logged if e.get("kind") == "proposal_rejected" or e.get("outcome") == "accepted"],
            "profile": memory.profile()}


SAVING = set()  # what stops each save that is going on


def save(out: str, body: dict, lock: threading.Lock) -> dict:
    SAVING.add(cancel := threading.Event())
    try:
        with lock:
            return _save(out, body, cancel)
    finally:
        SAVING.discard(cancel)


def stop_saving(patience=5):
    """End the saves that are going on, before framx itself ends, and give them time to take their unfinished files away. The movies
    stay as they were, and the changes stay unsaved."""
    for cancel in list(SAVING):
        cancel.set()
    end = time.monotonic() + patience
    while SAVING and time.monotonic() < end:
        time.sleep(.05)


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


def _moves(rec: dict, tl: dict, origins: list[dict]):
    """Keep each shot's picture where it was after an edit in the app. The parts of a shot that was cut in two go on with its zoom or
    camera across the cut (timeline.move_piece); a trimmed one keeps its whole move, a camera with start and land inside its new length;
    a frame held from a shot looks as the shot does there."""
    n, video = rec["timeline"], tl["video"]
    fps, rows, played = float(timeline.rate(n)), Counter(row.get("i") for row in origins), {}
    for k, (base, row) in enumerate(zip(video, origins)):
        if row.get("i") is None:
            if "at" in base:  # of the nearest shot that shows this moment, also when that one was taken out
                near = sorted((j for j, other in enumerate(origins) if other.get("i") is not None), key=lambda j: abs(j - k))
                _hold(rec, tl, base, [*((int(origins[j]["i"]), video[j]) for j in near), *enumerate(rec["request"]["video"])])
            if base.get("camera"):
                _land(base, float(base["duration"]) if "duration" in base else (base["out"] - base["in"]) / float(base.get("speed", 1)), fps)
            continue
        c = n["video"][int(row["i"])]
        ranged = c["kind"] in ("clip", "sequence")
        speed = float(base.get("speed", 1)) if ranged else 1.0
        s_in, s_out = (float(base.get("in", c["in"])), float(base.get("out", c["out"]))) if ranged else (0.0, 0.0)
        length = (s_out - s_in) / speed if ranged else float(base.get("duration", c["frames"] / fps))
        if row.get("camera") is None and (row.get("since") is not None or rows[row["i"]] > 1):  # one part of a shot
            if ranged:
                t0, lasts = ((c["out"] - s_out) if c["reverse"] else (s_in - c["in"])) / c["speed"], (s_out - s_in) / c["speed"]
            else:  # it starts where the page says, or after the parts before it
                t0, lasts = float(row["since"]) if row.get("since") is not None else played.get(row["i"], 0.0), length
                played[row["i"]] = t0 + lasts
            if base.get("zoom") or base.get("camera"):
                base.update(timeline.move_piece(c, t0, lasts, c["speed"] / speed if ranged else 1, fps, n["size"]))
            continue
        if base.get("camera") and length < float(c["frames"] / fps) - 1e-6:
            _land(base, length, fps)


def _land(base: dict, length: float, fps: float):
    """Bring the start and the land of a shot's camera move inside its length."""
    cam = base["camera"]
    begins, land = float(cam.get("start") or 0), None if cam.get("land") is None else min(float(cam["land"]), length)
    if land is not None and float(cam["land"]) <= begins:
        return  # not a move, which timeline.normalize explains
    start = min(begins, max(0.0, (length if land is None else land) - 2 / fps))
    if start != begins or land is not None and land != cam["land"]:
        base["camera"] = {**cam, **({"land": round(land, 3)} if land is not None else {}),
                          **({"start": round(start, 3)} if "start" in cam or start else {})}


# What a shot shows of its file and how, apart from its zoom or camera.
LOOK = ("fit", "focus", "region", "filters", "look", "background")


def _hold(rec: dict, tl: dict, base: dict, shots: list[tuple[int, dict]]):
    """Give a held frame the look that the shot it was taken from, the first of `shots` to show it, has at that moment."""
    n, source = rec["timeline"], str(Path(base["source"]).expanduser().resolve())
    fps = float(timeline.rate(n))
    for i, shot in shots:
        c = n["video"][i]
        if c["kind"] != "clip" or c["source"] != source or not c["in"] <= base["at"] <= c["out"]:
            continue
        own = bool(base.get("camera"))  # a move that the user gave it
        base.update({key: copy.deepcopy(shot[key]) for key in LOOK if key in shot and not (own and key in ("fit", "focus"))})
        if own:
            return
        k = int(((c["out"] - base["at"]) if c["reverse"] else (base["at"] - c["in"])) / c["speed"] * fps + .05)
        base.update(timeline.move_piece(c, k / fps, 1 / fps, 1, fps, n["size"]))
        if (shot.get("fit") or tl.get("fit")) == "auto" and c["fit"] == "pad" and not (c.get("auto_window") or c.get("caption_safe")):
            base.update(fit="pad", background=c["background"])  # what auto found there
        return


def _splits(rec: dict, tl: dict, origins: list[dict]):
    """Keep valid j_cut and l_cut overhangs after an app edit, dropping unchanged inherited splits
    invalidated by the edit (first/last clip, transition on or colliding with the cut, inner split
    edge, speed/reverse change, or trimmed handle/neighbour). User-edited splits stay in place so
    timeline.normalize() surfaces their factual validation error."""
    video = tl["video"]
    if not any(b.get("j_cut") or b.get("l_cut") for b in video):
        return
    req_video = (rec.get("request") or {}).get("video") or []
    explicit: set[tuple[int, str]] = set()
    for idx, row in enumerate(origins):
        orig_v = req_video[int(row["i"])] if row.get("i") is not None and int(row["i"]) < len(req_video) else {}
        for key in ("j_cut", "l_cut"):
            if row.get(key) is not None:
                prev_v = orig_v.get(key)
                if prev_v is None or abs(float(row[key]) - float(prev_v)) > 1e-6:
                    explicit.add((idx, key))

    def drop(idx: int, key: str):
        if (idx, key) not in explicit:
            video[idx].pop(key, None)

    by_i: dict[int, list[int]] = {}
    for idx, row in enumerate(origins):
        if row.get("i") is not None:
            by_i.setdefault(int(row["i"]), []).append(idx)
    for idxs in by_i.values():
        if len(idxs) > 1:
            for idx in idxs[1:]:
                drop(idx, "j_cut")
            for idx in idxs[:-1]:
                drop(idx, "l_cut")
    if not any(b.get("j_cut") or b.get("l_cut") for b in video):
        return
    timing_keys = ("source", "sequence", "image", "title", "color", "colour",
                   "in", "out", "at", "duration", "speed", "reverse", "mute", "transition")
    probe_video = [{**{k: b[k] for k in timing_keys if k in b}, "fit": "crop", "focus": [0.5, 0.5]} for b in video]
    probe_tl = {"size": "160x90", "video": probe_video, "captions": False, "audio": [], "overlays": []}
    if tl.get("fps") is not None:
        probe_tl["fps"] = tl["fps"]
    try:
        placed = timeline.normalize(probe_tl)
    except ValueError:
        return
    pvid = placed["video"]
    fps = timeline.rate(placed)
    clip_len = lambda x: Fraction(x["frames"], 1) / fps
    src_len = lambda x: Fraction(str(x["out"])) - Fraction(str(x["in"]))
    sounding = lambda x: x["kind"] == "clip" and not x["mute"]
    tol = Fraction(1, 10**9)
    probed: dict[str, float] = {}

    def src_dur(path: str) -> Fraction:
        if path not in probed:
            probed[path] = float(probe(path)["duration"])
        return Fraction(str(probed[path]))

    for k, (b, c) in enumerate(zip(video, pvid)):
        if not (b.get("j_cut") or b.get("l_cut")):
            continue
        if not sounding(c) or c["speed"] != 1 or c["reverse"]:
            drop(k, "j_cut")
            drop(k, "l_cut")
            continue
        if (j := b.get("j_cut")) is not None:
            prev = pvid[k - 1] if k > 0 else None
            prev_b = video[k - 1] if k > 0 else None
            if (not (0 < float(j) <= timeline.SPLIT_MAX) or prev is None or c["transition"] or prev_b.get("l_cut")
                    or (sounding(prev) and (prev["speed"] != 1 or prev["reverse"]))
                    or Fraction(str(j)) > Fraction(str(c["in"])) + tol):
                drop(k, "j_cut")
            else:
                prev_base = min(clip_len(prev), src_len(prev)) if sounding(prev) else clip_len(prev)
                prev_tr = Fraction(prev["transition"]["frames"], 1) / fps if prev["transition"] else Fraction(0)
                if Fraction(str(j)) >= prev_base - prev_tr:
                    drop(k, "j_cut")
        if (l := b.get("l_cut")) is not None:
            nxt = pvid[k + 1] if k + 1 < len(pvid) else None
            if (not (0 < float(l) <= timeline.SPLIT_MAX) or nxt is None or nxt["transition"]
                    or (sounding(nxt) and (nxt["speed"] != 1 or nxt["reverse"]))
                    or max(Fraction(str(c["out"])), Fraction(str(c["in"])) + clip_len(c)) + Fraction(str(l)) > src_dur(c["source"]) + tol):
                drop(k, "l_cut")
            else:
                nxt_base = min(clip_len(nxt), src_len(nxt)) if sounding(nxt) else clip_len(nxt)
                nxt2 = pvid[k + 2] if k + 2 < len(pvid) else None
                nxt_tr = Fraction(nxt2["transition"]["frames"], 1) / fps if nxt2 and nxt2["transition"] else Fraction(0)
                if Fraction(str(l)) >= nxt_base - nxt_tr:
                    drop(k, "l_cut")
    for k in range(1, len(video) - 1):
        prev_l, next_j = video[k - 1].get("l_cut"), video[k + 1].get("j_cut")
        if not (prev_l and next_j):
            continue
        mid = pvid[k]
        both = Fraction(str(prev_l)) + Fraction(str(next_j))
        if sounding(mid):
            if both >= min(clip_len(mid), src_len(mid)):
                drop(k + 1, "j_cut")
        elif both > clip_len(mid):
            drop(k + 1, "j_cut")


def _is_simple_speech(video: list[dict]) -> bool:
    speech = [c for c in video if c.get("source") and "at" not in c]
    card = video[-1] if video and "title" in video[-1] and not video[-1].get("motion") else None
    return (bool(speech) and len({c["source"] for c in speech}) == 1
            and len(speech) == len(video) - bool(card)
            and all(c.get("speed", 1) == 1 and not c.get("reverse") and not c.get("transition") for c in speech)
            and not (card and card.get("transition"))
            and bool(index_of(speech[0]["source"])))


def _edited_overlay(rec, change):
    i = change.get("i")
    base = dict(rec["request"]["overlays"][int(i)]) if i is not None else {}
    if not base:
        if change.get("image"):
            base["image"] = change["image"]
        elif change.get("source"):
            base["source"] = change["source"]
            if "fit" in change:
                base["fit"] = change["fit"]
        else:
            base.update(text=change["text"], position="top")
    # The client sees resolved times. Preserve a relative end or a full-length
    # overlay across a picture edit unless its own timing was explicitly edited.
    if i is not None:
        prev = rec["timeline"]["overlays"][int(i)]
        if any(change.get(k) is not None and abs(float(change[k]) - prev[k]) > 1e-6 for k in ("start", "end")):
            if base.pop("last", None) is not None:
                base.update(start=prev["start"], end=prev["end"])
            for k in ("start", "end"):
                if change.get(k) is not None:
                    base[k] = change[k]
            # A picture that travels between two boxes takes that along when it moves. If its length changes too, the travel
            # keeps its distance from the start or the end of the overlay, whichever is nearer.
            box = base.get("box")
            if isinstance(box, dict) and "during" in box and all(change.get(k) is not None for k in ("start", "end")):
                head = float(change["start"]) - prev["start"]
                tail = float(change["end"]) - prev["end"]
                if min(abs(head), abs(tail)) > 1e-6:
                    during = box["during"]
                    near_end = sum(during) >= prev["start"] + prev["end"]
                    shift = tail if near_end and during[0] + tail >= 0 else max(head, -during[0])
                    base["box"] = {**box, "during": [round(t + shift, 6) for t in during]}
        elif "end_offset" in prev:
            base.pop("start", None)
            base.pop("end", None)
            base["last"] = prev["end_offset"]
    else:
        base.update(start=change.get("start", 0), end=change.get("end"))
    if change.get("size") is not None:
        base.pop("font_size", None)
    base.update({k: change[k] for k in ("text", "position", *timeline.TITLE_KEYS, "in", "box", "blend") if change.get(k) is not None
                 and not (k == "position" and i is not None and change[k] == prev.get(k))})  # as the edit says it
    return base


def _recount(req: dict, body: dict, index):
    """Give the words that the page cut at or corrected the numbers they have now. Their recording can have been transcribed again since
    the page read it. `on` is when they start. This changes `body`."""
    def number(source, k, on):
        words = index(source).words
        if 0 <= k < len(words) and abs(words[k]["on"] - on) < .001:
            return k
        return min(range(len(words)), key=lambda i: abs(words[i]["on"] - on), default=k)
    for row in body.get("clips") or ():
        if None not in (row.get("on") or [None]):
            source = row.get("source") or req["video"][int(row["i"])]["source"]
            row["first"], row["last"] = (number(source, int(row[key]), on) for key, on in zip(("first", "last"), row["on"]))
    for fix in body.get("fixes") or ():
        if fix.get("on") is not None:
            fix["k"] = number(fix["source"], int(fix["k"]), fix["on"])


def _edited_timeline(rec: dict, body: dict, index, *, notes: list[str] | None = None) -> dict:
    req, before = rec["request"], rec["settings"]
    _recount(req, body, index)
    video, used, origins, swaps = [], set(), [], []  # origins: the body clip each clip in video comes from
    for c in body["clips"]:
        base = copy.deepcopy(req["video"][int(c["i"])]) if c.get("i") is not None else \
            {"title": c["title"]} if c.get("title") else {"image": c["image"]} if c.get("image") else {"source": c["source"]}
        if c.get("i") is None and c.get("at") is not None:  # a frame of the source, held
            base["at"] = float(c["at"])
        is_split_continuation = c.get("i") is not None and c.get("i") in used
        if is_split_continuation:
            base.pop("transition", None)  # a clip split in two keeps its transition on the first part
            base.pop("alternative", None)  # a clip split in two keeps its alternative on the first part
        if c.get("i") is not None:
            used.add(c.get("i"))
        if c.get("first") is not None:
            words = index(base["source"]).words
            first, last = int(c["first"]), int(c["last"])
            if not 0 <= first <= last < len(words):
                raise ValueError("each spoken clip needs a first word before its last word")
            # The page sends both word numbers when either changes. An end still on its saved word keeps its saved
            # time, as the draft shows it: a pause before the first word stays when only the last word moves.
            saved = rec["timeline"]["video"][int(c["i"])] if c.get("i") is not None else None
            was = saved and edit.edges(words, saved["in"], saved["out"]) or (None, None)
            start, end = edit.span(words, first, last)
            if first != was[0]:
                base["in"] = start
            if last != was[1]:
                base["out"] = end
        elif c.get("in") is not None:
            base["in"], base["out"] = float(c["in"]), float(c["out"])
        if c.get("title") is not None:
            base["title"] = [x.strip() for x in c["title"] if x.strip()]
            if not base["title"]:
                continue
        if "motion" in c:
            if "title" not in base:
                raise ValueError("Motion belongs to a title card.")
            from . import kinetic
            bg = c.get("background", base.get("background", kinetic.BACKGROUND))
            base.update(motion=kinetic.design(c["motion"], bg, "Title"), background=bg)
        if c.get("duration") is not None:
            base["duration"] = float(c["duration"])
        if c.get("speed") is not None and (base.get("source") or base.get("sequence")) and "at" not in base:
            base["speed"] = float(c["speed"])
        for key in ("stabilize", "smooth"):
            if key in c:
                if type(c[key]) is not bool:
                    raise ValueError(f"Set {key} to true or false.")
                if c[key]:
                    base[key] = True
                else:
                    base.pop(key, None)
        if "transition" in c:  # {"type", "d"} from the clip before, or None for a straight cut
            base.pop("transition", None)
            if c["transition"]:
                base["transition"] = {"type": c["transition"]["type"], "duration": float(c["transition"]["d"])}
        for key in ("j_cut", "l_cut"):
            if key in c:
                if c[key] is None:
                    base.pop(key, None)
                else:
                    base[key] = float(c[key])
        if "mute_at" in c:
            base.pop("mute_at", None)
            if c["mute_at"]:
                base["mute_at"] = c["mute_at"]
        if "story" in c:
            if c["story"] is None or (isinstance(c["story"], str) and not c["story"].strip()):
                base.pop("story", None)
            else:
                base["story"] = timeline._story_text(c["story"], f"video clip {len(video) + 1}: story")
        if "camera" in c:
            if c["camera"] is None:
                base.pop("camera", None)
            else:
                if not isinstance(c["camera"], dict):
                    raise ValueError(f"video clip {len(video) + 1}: camera must be an object or null")
                base["camera"] = {k: v for k, v in c["camera"].items() if v is not None}
                base.pop("zoom", None)
                base.pop("focus", None)
                if base.get("fit") not in (None, "crop"):
                    base.pop("fit", None)
        take = c.get("take")
        if take not in (None, "original", "alternative"):
            raise ValueError(f'video clip {len(video) + 1}: take: give "original" or "alternative", not {take!r}')
        video.append(base)
        origins.append(c)
        if take == "alternative" and not is_split_continuation:
            swaps.append(len(video) - 1)
    if not video:
        raise ValueError("the clip would be empty: keep at least one clip")
    video[0].pop("transition", None)  # nothing comes before the first clip to fade from
    if "title" in video[0] and video[0].get("background") == "blur":  # a blurred card shows the frame before it
        video[0].pop("background")
    if isinstance(video[0].get("alternative"), dict) and "title" in video[0]["alternative"] \
            and video[0]["alternative"].get("background") == "blur":
        video[0]["alternative"].pop("background")
    st = body.get("settings") or {}
    size = st.get("size") or "source"
    if req.get("caption_file"):  # drawn in the frame's pixels, so the shape stays
        first = next((c for c in rec["timeline"]["video"] if c.get("source")), None)
        if size == "source" and first:  # the editor's name for the shape of the first clip's footage (state's source_size)
            if first.get("link") and first["link"]["stage"] == "preview":
                meta = {"width": first["link"]["size"][0], "height": first["link"]["size"][1]}
            else:
                meta = first.get("sequence") or probe(first["source"])
            size = f"{meta['width']}x{meta['height']}"
        if size != before.get("size"):
            raise ValueError(f"The captions come from {Path(req['caption_file']).name}, which the agent wrote for this "
                             "shape. Ask the agent to change the shape.")
    tl = {**req, "video": video, "captions": bool(st.get("captions")), "size": size}
    if tl.get("fps") is None:  # it comes from the first shot, which can be another one now
        rate = timeline.rate(rec["timeline"])
        tl["fps"] = rate.numerator if rate.denominator == 1 else str(rate)
    if "voice_clean" in st and st["voice_clean"] != bool(req.get("voice_clean")):
        tl["voice_clean"] = st["voice_clean"]
        if st["voice_clean"] and not tl.get("loudness"):
            tl.pop("loudness", None)  # use the cleanup target, preserve a specific mix level
    if "story" in body or "story" in st:
        raw_outline = body["story"] if "story" in body else st["story"]
        if raw_outline is None or raw_outline == []:
            tl.pop("story", None)
        else:
            tl["story"] = timeline._validate_timeline_story(raw_outline)
    # Keep omitted settings implicit when Studio sends unchanged defaults.
    if "caption_style" in st and (st["caption_style"] or "caption_style" in req):
        tl["caption_style"] = st["caption_style"] or None
    for field in ("fit", "focus"):  # a change here is meant for the whole video: it replaces the clips' own
        prev = ("follow" if before.get("reframe") == "follow" else before.get("focus")) if field == "focus" else before.get(field)
        if st.get(field) and st[field] != prev:
            if field == "fit":
                auto_frame.reopen(tl)
                if st[field] == "crop":
                    auto_frame.surround(tl)
            tl[field] = st[field]
            tl["video"] = video = [{k: v for k, v in c.items() if k != field} for c in video]
    length = float(st["length"]) if st.get("length") not in (None, "") else None
    speech = [c for c in video if c.get("source") and "at" not in c]
    card = video[-1] if "title" in video[-1] else None
    simple = _is_simple_speech(video)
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
    if "length" in req or (simple and length is not None):
        tl["length"] = length if simple else None
    _moves(rec, tl, origins)
    _splits(rec, tl, origins)
    if body.get("audio") is not None:
        tl["audio"] = []
        for a in body["audio"]:
            base = dict(req["audio"][int(a["i"])]) if a.get("i") is not None else {"source": a["source"]}
            was = rec["timeline"]["audio"][int(a["i"])] if a.get("i") is not None else {}
            if a.get("i") is None and a.get("role"):
                base["role"] = a["role"]
            if "pin" in a:
                if a["pin"] is None:
                    was_pinned = base.pop("pin", None) is not None
                    if was_pinned and a.get("i") is not None:
                        orig_n = rec["timeline"]["audio"][int(a["i"])]
                        base.setdefault("role", orig_n["role"])
                        if not orig_n.get("lost"):
                            if a.get("start") is None and a.get("end") is None:
                                base["start"] = orig_n["start"]
                                base["end"] = orig_n["end"]
                                if a.get("in") is None:
                                    base["in"] = orig_n["in"]
                            else:
                                same_span = (
                                    a.get("start") is not None
                                    and abs(float(a["start"]) - orig_n["start"]) < 1e-4
                                    and (a.get("end") is None or abs(float(a["end"]) - orig_n["end"]) < 1e-4)
                                )
                                if a.get("in") is None and same_span:
                                    base["in"] = orig_n["in"]
                else:
                    base["pin"] = dict(a["pin"])
                    base.pop("start", None)
                    base.pop("end", None)
            pinned = base.get("pin") is not None
            keys = ("in", "fade_in", "fade_out", "gain", "under") if pinned else ("start", "in", "end", "fade_in", "fade_out", "gain", "under")
            for key in keys:  # the page sends each level as it plays: one the user left alone stays as the edit has it, also open
                if a.get(key) is not None and not (key in ("gain", "under", "fade_in", "fade_out") and a[key] == was.get(key)):
                    base[key] = float(a[key])
            if a.get("under") not in (None, was.get("under")):
                base.pop("gain", None)  # a new level under the voices replaces the track's own gain
            if "duck" in a:  # the page sets how far it comes up between the voices; the timing stays as it was
                base["duck"] = {**(base["duck"] if isinstance(base.get("duck"), dict) else {}), "by": float(a["duck"])} if a["duck"] else None
            tl["audio"].append(base)
    if body.get("subtitles") is not None:
        if not isinstance(body["subtitles"], list):
            raise ValueError("Subtitles must be a list of timed lines.")
        tl["subtitles"] = list(body["subtitles"])
        if "followed_subtitles" in body:
            recut.align_subtitles(rec, tl, origins, body["followed_subtitles"])
    if body.get("overlays") is not None:
        tl["overlays"] = [_edited_overlay(rec, o) for o in body["overlays"]]
    pictures = {"video": origins, "overlays": body.get("overlays") or []}
    if any("hide" in row for rows in pictures.values() for row in rows):
        tl = hide.changed(tl, {track: [row.get("hide") for row in rows] for track, rows in pictures.items()})
    for pos in swaps:
        plan = timeline.audition_plan(
            tl, pos,
            strict_snap=not bool(tl.get("snap")),
            allow_slot_sound_change=True,
        )
        tl = plan["request"]
        if notes is not None:
            if plan["moved_cuts"]:
                notes.append(
                    f"snap moved {len(plan['moved_cuts'])} cut{'s' if len(plan['moved_cuts']) != 1 else ''}: "
                    f"{'; '.join(plan['moved_cuts'])}"
                )
            notes.extend(plan["dropped_splits"])
    if swaps:
        _splits(rec, tl, [{} for _ in tl["video"]])
        if tl.get("length") is not None and not _is_simple_speech(tl["video"]):
            tl["length"] = None
    return tl


def laid_out(rec: dict, tl: dict, body: dict, cancel=None) -> dict:
    """The timeline of a draft as it is rendered. In another shape than the saved edit has, its shots, zooms and small layers are laid
    out as in chat. Then those that the user placed in that shape go there, which leaves the others where they are."""
    from . import framing
    size = tl["size"]
    shape = "x".join(map(str, timeline.normalize(tl)["size"])) if size == "source" else size
    if not auto_frame.reshapes(shape, rec):
        if tl.get("auto_panels"):
            from . import panels
            panels.reflow(tl, shape)
        return tl
    before = {**tl, **{key: rec["request"].get(key) for key in ("fit", "caption_style")},
              "size": "x".join(map(str, rec["timeline"]["size"]))}  # the draft in the saved shape
    laid = framing.adapt(tl, shape, (body.get("settings") or {}).get("fit"),
                         saved={**rec, "request": {k: v for k, v in before.items() if v is not None}}, finished=True, cancel=cancel)
    return {**_placed(laid, body), "size": size}


def _placed(tl: dict, body: dict) -> dict:
    """A timeline with its overlays where the user put them in the shape that is on show (`layout` in what the page sends)."""
    for o, sent in zip(tl.get("overlays") or (), body.get("overlays") or ()):
        place = {key: value for key, value in (sent.get("layout") or {}).items() if key in ("position", "size", "box", "region")}
        if "size" in place:
            o.pop("font_size", None)
        o.update(place)
    return tl


def layout(out: str, body: dict, cancel=None) -> dict:
    """How the shots and layers of a draft lie in a frame of another shape than the saved edit has, for the page to draw them live."""
    rec = render.with_paths(_current_render(out, body))
    draft = _edited_timeline(rec, body, cache(edit.Index))
    tl = laid_out(rec, draft, body, cancel)
    n = timeline.normalize(tl)
    speech = spoken_words.speech_of(n) if n["captions"] is not False else []
    spoken_words.respell(speech, body.get("fixes") or [])
    n["phrased"] = captioning.by_phrase(n, rec)
    cues, look = captioning.caption_cues(n, speech, cancel=cancel)
    block = captioning.caption_box(n, look, look["rows"]) if cues or n["subtitles"] else None
    overlays = []
    for o, raw, sent in zip(n["overlays"], tl.get("overlays") or (), body.get("overlays") or ()):
        if o["kind"] == "text":
            row = {"text": o["text"], **_text_place(o, n, block)}
            row["size"] = (sent.get("layout") or {}).get("size") or round(row["text_size"], 4)  # a long title is drawn below its own size
        else:
            row = {"box": o["box"], "region": raw.get("region"), **{key: o.get(key) for key in ("fit", "focus", "background")}}
            if row["focus"] or row["region"]:
                info = probe(o["path"])
                row["picture"] = [info["width"], info["height"]]
        overlays.append(row)
    lines = [[*line, [{"w": word, "s": a, "e": b} for row in rows for a, b, word, *_ in row]]
             for line, (_, _, rows) in zip(captioning.plain(cues), cues)] if n["captions"] is not False else []
    return {"clips": _by_shot(draft, n["video"], [_view(c, n, block, cancel) for c in n["video"]]), "overlays": overlays, "cues": lines,
            "caption_look": _caption_look(n, look)}


def _by_shot(draft, clips, views):
    """The `views` of clips for each shot of the draft. A film that is framed shot by shot has `parts`: the view of each of its own
    shots, with the second of the file where that begins."""
    if len(clips) == len(draft["video"]):
        return views
    rows, k = [], 0
    for c in timeline.normalize(draft)["video"]:
        first, k = k, k + 1
        while c["kind"] == "clip" and k < len(clips) and clips[k - 1]["out"] < c["out"] - .001:
            k += 1
        rows.append(views[first] if k - first == 1 else {"parts": [[clips[j]["in"], views[j]] for j in range(first, k)]})
    return rows


def _caption_look(n: dict, look: dict) -> dict:
    """What the page draws captions with, and where the written lines break that are too long for a row."""
    if timeline.by_word(n):
        cues, rows = captioning.plain(captioning.caption_cues(n, [])[0]), {}
        for start, end, text in n["subtitles"]:
            parts = [cue for cue in cues if start - .001 <= cue[0] < end]
            if len(parts) == 1:
                rows[text] = parts[0][2]
    else:
        texts = [part for *_, text in n["subtitles"] for part in (text, *text.split("\n", 1))]  # a bilingual stack draws its two parts on their own
        rows = {text: "\n".join(edit.written_lines(text, look["max_chars"], look["keywords"])) for text in texts}
    return {**{k: look[k] for k in CAPTION_LOOK}, "breaks": {text: row for text, row in rows.items() if row != text}}


def _text_place(o: dict, n: dict, block: list | None) -> dict:
    rows = "\n".join(captioning.title_rows(o, n))
    return {"position": o["position"], "anchor": [captioning.text_anchor(o)[0], captioning.text_y(o, n, block)],
            **({"style": "lower-third", "role_scale": captioning.ROLE_SCALE} if o.get("style") == "lower-third" else {}),
            "text_size": captioning.text_pixels(o, n) / min(n["size"]), **({"rows": rows} if rows != o["text"] else {})}


def _view(c: dict, n: dict, block: list | None, cancel) -> dict | None:
    """The part of a shot's picture that the frame shows and where it lies in the frame, both as [x, y, width, height] in shares, the
    path of a crop that moves, and what is drawn around the picture: a colour, its own edges drawn out ("edges"), a blurred copy
    ("blur"), mostly in the colours of its `outer` sides where the render mixes those in, or its colours alone ("field"). A shot of a
    `region` has the part of its file `within` which all of this lies, and a zoom enlarges the whole frame `about` a point. For a shot
    with a camera that moves, only its move. None for a shot that shows two crops, is steadied or goes through other filters."""
    if (cam := c.get("camera")) and cam["windows"][0] != cam["windows"][1]:
        return {"camera": {key: cam[key] for key in timeline.CAMERA_KEYS if key in cam}}
    if timeline.split(c) or not (c.get("source") or c.get("image")) or not (within := footage.cut(c)):
        return None
    w, h = n["size"]
    (left, top, right, bottom), (x0, y0, x1, y1) = layers.showing({**c, "zoom": None}, n, block, cancel)
    view = {"part": [left, top, right - left, bottom - top], "place": [x0 / w, y0 / h, (x1 - x0) / w, (y1 - y0) / h]}
    if min(within[2:]) < 1 and not c.get("auto_window"):  # that window is a part of the whole picture already
        view["within"] = list(within)
    if c.get("zoom"):
        view.update(zoom=c["zoom"], about=[.5, .5] if c["focus"] == "follow" else c["focus"])
    if follow.moves(c) and c["kind"] == "clip":
        view["tracking"] = {"in": c["in"], **dict(zip(("keys", "native", "window"), render.follow_plan(c, (w, h))))}
    around = "blur" if c["fit"] == "blur" else c.get("background") or "#000000"
    lifted = c.get("caption_safe") and block and block[0] > .32  # a slide above the captions, always on black
    full = min(view["place"][2:]) > .998 and not _clear(c)  # nothing is left, nothing shows through
    if lifted or full or around != "blur" and not around.startswith("#"):  # or it is a picture file
        around = "#000000"
    elif c.get("auto_window") or c.get("auto_surround"):
        around = "edges" if c.get("auto_window") else "field"
    elif around == "blur" and c.get("blur_edges"):
        view["outer"] = c["blur_edges"]
    return {**view, "around": around}


def _saved_view(c: dict, n: dict, block: list | None) -> dict | None:
    """`_view` of a shot as it was rendered. None for one with a camera, which the page draws itself, where its file is gone, where a
    slide was laid out anew, and for a crop that follows someone without the path that later versions of framx keep."""
    anew = c.get("slide_panels") and block and render.panel_layout(c, n["size"], block[0])
    if c.get("camera") or anew or follow.moves(c) and "crop_path" not in c:
        return None
    try:
        return _view(c, n, block, None)
    except (OSError, RuntimeError, ValueError, KeyError):
        return None


def _typed(rec, body, tl):
    """The page distinguishes a rewrite from automatic shortening. Older pages only sent the finished lines."""
    if body.get("subtitles") is None:
        return rec.get("typed_subtitles", [])
    if "typed_subtitles" not in body:
        return timeline_diff.typed_subtitles(rec, tl, by_hand=True)
    slots = body["typed_subtitles"]
    if not isinstance(slots, list) or not all(type(i) is int and 0 <= i < len(tl["subtitles"]) for i in slots):
        raise ValueError("Choose existing subtitle lines to keep as written.")
    return slots


def with_draft(rec: dict, *, listed: bool = False) -> dict:
    """The saved edit with the changes the user has not saved in Studio, as **Save and render** would make it. To list them,
    `listed` skips the layout for a new shape, which looks at the footage."""
    kept = drafts.of(rec)
    if not (save := kept.get("save")):
        raise ValueError(f"framx has no unsaved changes to {Path(rec['output']).name} to build on.")
    tl = _edited_timeline(rec, save, cache(edit.Index))
    tl = _placed(tl, save) if listed else laid_out(rec, tl, save)
    return {**rec, "request": tl, "timeline": timeline.normalize(tl), "fixes": save.get("fixes") or [],
            "typed_subtitles": _typed(rec, save, tl),
            "unsaved": _waiting(rec, kept)}


def _waiting(rec, kept):
    return {"video": rec["output"], "edited": time.strftime("%Y-%m-%d %H:%M", time.localtime(kept["time"]))}


def unsaved(rec: dict) -> dict | None:
    """What an agent needs to know about those changes before it builds on this movie."""
    if not (kept := drafts.of(rec)):
        return None
    try:
        draft = with_draft(rec, listed=True)
    except (LookupError, OSError, ValueError):
        return _waiting(rec, kept)  # its footage moved
    return {**draft["unsaved"], **timeline_diff.listed(timeline_diff.changes(rec, draft)),
            **({"corrected_words": len(draft["fixes"])} if draft["fixes"] else {})}


def preview(out: str, body: dict, destination: Path, lock: threading.Lock) -> dict:
    with lock:
        rec = _current_render(out, body)
        notes: list[str] = []
        tl = laid_out(rec, _edited_timeline(rec, body, cache(edit.Index), notes=notes), body)
        pf = body.get("preview_frames")
        if (pf is not None and isinstance(pf, (tuple, list)) and len(pf) == 2
                and all(type(x) is int for x in pf) and 0 <= pf[0] < pf[1]):
            total = timeline.normalize(tl)["frames"]
            if pf[1] > total:
                pf = [pf[0], total] if pf[0] < total else None
        res = render_preview(tl, destination, body.get("fixes") or [], pf, prev=rec)
        if notes:
            res["notes"] = notes
        return res


def _validate_fixes(body: dict, index):
    for f in body.get("fixes") or []:
        index(f["source"])
        int(f["k"])


def apply_fixes(body: dict, index=edit.Index) -> list:
    _recount({}, {"fixes": body.get("fixes")}, index)  # a proposal can wait for hours
    fixes = []
    for f in body.get("fixes") or []:
        idx, k, text = index(f["source"]), int(f["k"]), " ".join(str(f["text"]).split())
        if text and 0 <= k < len(idx.words) and text != idx.words[k]["w"]:
            fixes.append({**idx.fix(k, text), "term": taste.spelling(idx, k, text)})
    return fixes


def _problems(n: dict, found: list[dict]) -> list[dict]:
    """What the page says is wrong with a saved cut: what the render found, and clips that play the same words. In a plain
    cut of one take only the words it clips count."""
    cuts = timeline.cuts_of(n)
    if not cuts or not index_of(cuts[0]):
        return found
    if not (any(c.get("j_cut") or c.get("l_cut") for c in n["video"])
            or any(a.get("anchor") or a.get("lost") for a in n["audio"])):
        found = [x for x in found if x["kind"] == "clipped_word"]
    starts = [s for s, _ in timeline.times(n)]
    return found + [{"kind": "repeated_words", "at": starts[k], "facts": {"clips": [j + 1, k + 1]}}
                    for k, (s, e) in enumerate(cuts[1]) for j, (a, b) in enumerate(cuts[1][:k]) if a < e and s < b]


def _save(out: str, body: dict, cancel=None) -> dict:
    rec = _current_render(out, body)
    index = cache(edit.Index)
    _validate_fixes(body, index)
    notes: list[str] = []
    own = _edited_timeline(rec, body, index, notes=notes)
    tl = laid_out(rec, own, body)
    r = render_timeline(tl, out, by="user", use_defaults=False, fixes=body.get("fixes") or [], cancel=cancel,
                        typed_subtitles=_typed(rec, body, tl))
    drafts.keep(rec, drafts.timeline_id(rec), None)  # saved now
    warning = None
    try:
        fixes = apply_fixes(body, index)
    except (OSError, LookupError, ValueError) as err:
        fixes, warning = [], f"Saved the clip, but could not save word fixes to the source index: {err}"
    mine = record(out)
    if tl is not own:  # what framx laid out for the new shape is no change of the user's
        n = timeline.normalize(_placed(own, body))
        mine = {**mine, "request": own, "timeline": n,
                "settings": render.review_settings(own, n, *(mine["settings"][key] for key in ("captions", "music")))}
    sent, had = (body.get("settings") or {}).get("length"), rec["settings"].get("length")
    if mine["settings"].get("length") is None and had is not None and sent not in (None, "") and float(sent) == float(had):
        # the length yielded to the words the user left out; they did not change it
        mine = {**mine, **{k: {**mine[k], "length": had} for k in ("settings", "request")}}
    # the changes made outside framx that this save replaced, as the record it replaced had them (read under its lock)
    logged = log_review(out, {**rec, "outside": r.get("replaced")}, mine, body, fixes)
    out_res = {"state": state(out), **logged, "problems": _problems(r["timeline"], r["timeline_findings"])}
    if r["reused"] not in ("picture", "movie"):
        from . import capcheck
        try:
            out_res["problems"] += capcheck.faces_left(out, r["timeline"], r.get("copied_ranges") or ())
        except (OSError, RuntimeError, ValueError) as err:
            warning = " ".join(filter(None, (warning, f"Saved the clip, but framx could not look for faces that still show. {err}")))
    if notes:
        out_res["notes"] = notes
    if warning:
        out_res["warning"] = warning
    return out_res


def log_review(out, rec, mine, body, fixes, *, final=None, instruction: str = "", outcome: str | None = None,
               proposal_summary: str = "") -> dict:
    """Log what a save changed in the version `rec`. `mine` is the user's version, as a record. `final` is the one that
    was saved when the user took up an agent's proposal, and `outcome` says that later edits may learn from it."""
    out = str(Path(out).expanduser().resolve())
    index = cache(index_of)

    def compare(a, b, fixes=()):
        idx = index(a["source"]) if a.get("source") and a["source"] == b.get("source") else None
        return taste.changes(idx, a["settings"], b["settings"], fixes, timeline_diff.changes(a, b))

    own, saved = compare(rec, mine, fixes), final or mine
    whole = compare(rec, final, fixes) if final else own
    learned = whole if outcome else own
    note, instruction = (" ".join(str(x or "").split()) for x in (body.get("note"), instruction))
    before, source = rec["settings"], saved.get("source")
    props = habits.proposals(index(source) if source else None, learned["ops"], before.get("purpose"), fixes, note,
                             kept=saved["timeline"]["duration"], was=rec["timeline"]["duration"], after=saved,
                             seconds=learned["seconds"], output=out, source=source, instruction=instruction)
    entry = {"output": out, "source": edit_log.video_of(rec), "purpose": before.get("purpose"), "before": before,
             "after": mine["settings"], **own, "note": note, "proposals": props}
    if final:
        offered = compare(mine, final)
        entry["proposal_edits"] = {k: offered[k] for k in ("edits", "total_edits")}
        if outcome:
            entry.update(instruction=instruction, outcome=outcome, proposal_summary=proposal_summary,
                         proposal_ops=offered["ops"], final_seconds=whole["seconds"])
    if rec.get("outside"):  # the version this save replaced had changes made outside framx, which it leaves out
        entry["outside"] = rec["outside"]
    logged = edit_log.log(entry)
    for p in props:
        p["edit"] = logged["id"]
    return {"edit": logged["id"], "changes": taste.said(whole["ops"]), "edits": whole["edits"],
            "total_edits": whole["total_edits"], "cost": own["cost"], "proposals": props,
            "group": memory.place(before.get("purpose"))}


def _snapshot_changes(hit: dict) -> tuple[list[str], list[str]]:
    """Sequences and linked movie shots whose files on disk changed since `hit` was saved."""
    seq_changed: list[str] = []
    movie_changed: list[str] = []
    seen_tracks: set[str] = set()
    for s in hit.get("sequences") or ():
        track = s["track"]
        seen_tracks.add(track)
        try:
            cur_id = sequence.inspect(s, headers=False)["identity"]
        except ValueError:
            cur_id = None
        if cur_id != s.get("identity"):
            name = Path(s["pattern"]).name
            if s.get("id"):
                seq_changed.append(f"{track} (shot {s['id']}, take {s['take']}, {name})")
            else:
                seq_changed.append(f"{track} ({name})")
    for sh in hit.get("shots") or ():
        track = sh["track"]
        if track in seen_tracks or not sh.get("source") or sh.get("identity") is None:
            continue
        try:
            st = os.stat(sh["source"])
            cur_stat = [st.st_size, st.st_mtime_ns]
        except OSError:
            cur_stat = None
        if cur_stat != sh["identity"]:
            movie_changed.append(f"{track} (shot {sh['id']}, take {sh['take']}, {Path(sh['source']).name})")
    return seq_changed, movie_changed


def history(out: str) -> dict:
    """What each save of a movie changed, by version id, with "now" for the movie as it is. Earlier timelines are rebuilt
    from their requests, so the page asks for this when its list opens. None when the files of a version have moved."""
    rec = record(out)
    found, before = {}, None
    for i, save in enumerate([*(rec.get("history") or []), rec]):
        try:
            side = {"request": save["request"], "timeline": save.get("timeline") or timeline.normalize(save["request"])}
        except (OSError, ValueError):
            side = None
        if i:
            found[save.get("id", "now")] = timeline_diff.listed(timeline_diff.changes(before, side)) if before and side else None
        before = side
    return {"version": str(rec["mtime"]), "saves": found}


def revert(out: str, rev_id: str, lock: threading.Lock) -> dict:
    """Restore an earlier timeline snapshot of `out` by re-rendering it, keeping the displaced version in history."""
    with lock:
        rec = _current_render(out, {})
        hit = next((h for h in rec.get("history") or [] if h["id"] == rev_id), None)
        if not hit:
            raise LookupError(f"no saved version {rev_id}")
        seq_changed, movie_changed = _snapshot_changes(hit)
        render_timeline(hit["request"], out, by="revert", use_defaults=False, typed_subtitles=hit.get("typed_subtitles", []))
        res = {"reverted": rev_id, "state": state(out)}
        changed = seq_changed + movie_changed
        if changed:
            if movie_changed and not seq_changed:
                what, noun = "shot media", "media"
            elif seq_changed and not movie_changed:
                what, noun = "sequence frames", "frames"
            else:
                what, noun = "shot media", "files"
            res["warning"] = (
                f"Reverted to {rev_id}, but {what} changed on disk since that version was saved "
                f"({'; '.join(changed)}), so the restored video uses the {noun} currently on disk."
            )
        return res
