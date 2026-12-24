"""A rendered edit as a project for an editing app, to finish it there: FCPXML for Final Cut Pro and DaVinci
Resolve, OpenTimelineIO for Premiere Pro and Resolve, and the captions as an .srt. The clips point at the
original files, so grading starts from the source. What an editing app cannot take as framx drew it comes
along another way, and the result says how: title cards and plain colours as main-track stills, held
frames as stills of the source, text on screen as markers, captions as the .srt; waveforms of the sound are
left out and named in the notes."""
import itertools
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path

import numpy as np

from . import captioning, edit, footage, kinetic, records, render, sequence, sound, spoken_words, subtitle_tracks, timeline
from .media import bt709, ffmpeg, held_frame, probe, rate, sdr

DISSOLVE = "FxPlug:4731E73A-8DAC-4113-9A30-AE85B1761265"  # Final Cut Pro's Cross Dissolve
ROLES = {"music": "music", "voice": "dialogue", "effect": "effects"}


def secs(x) -> str:
    """A time as FCPXML writes it: whole or rational seconds."""
    x = Fraction(x)
    return f"{x.numerator}s" if x.denominator == 1 else f"{x.numerator}/{x.denominator}s"


def placed(n: dict) -> list[dict]:
    """Each video clip as an editing app holds it: a transition sits centred on the cut, so a clip runs from the
    middle of the transition into it to the middle of the one out of it, and the source beyond is its handle.
    `at` and `frames` are in output frames; `fade` is half the transition into the clip, in frames; a clip of
    a video also gets where its source starts at that point (`in`) and its `speed`."""
    fps, video, out = timeline.rate(n), n["video"], []
    heads = [c["transition"]["frames"] // 2 if c["transition"] else 0 for c in video]
    starts = [c["start"] + h for c, h in zip(video, heads)] + [n["frames"]]
    for k, (c, head) in enumerate(zip(video, heads)):  # a clip ends where the next begins, whatever the rounding
        item = {"c": c, "at": starts[k], "frames": starts[k + 1] - starts[k], "fade": head}
        if c["kind"] == "clip":
            item["speed"] = Fraction(str(c["speed"]))
            item["in"] = Fraction(str(c["in"])) + Fraction(head) / fps * item["speed"]
        out.append(item)
    return out


class Files:
    """What each file is, asked once: its size, frame rate and length on its own frame grid."""

    def __init__(self):
        self.seen = {}

    def __call__(self, path: str) -> dict:
        if path not in self.seen:
            p = probe(path)
            fps = Fraction(rate(p["fps"])) if p["fps"] else None
            still = path.lower().endswith(timeline.IMAGES)
            length = Fraction(str(p["duration"]))
            self.seen[path] = {**p, "fps": fps, "still": still,
                               "length": Fraction(int(length * fps), 1) / fps if fps else length}
        return self.seen[path]

    def grid(self, path: str, t) -> Fraction:
        """A time in a file, on that file's own frames."""
        fps = self(path)["fps"]
        t = Fraction(t)
        return Fraction(round(t * fps)) / fps if fps else t.limit_denominator(48000)


def grab(path: str, t: float, dest: Path):
    """The frame on screen at time t, as the render holds it: the last one shown up to t."""
    info = probe(path)
    args, hold = held_frame(path, t, info)
    r = subprocess.run([ffmpeg(), "-v", "error", "-y", *args,
                        "-vf", f"{hold}{sdr(info['hdr'], alpha=bool(info.get('alpha_decoder')))}", "-frames:v", "1", str(dest)],
                       capture_output=True, text=True)
    if r.returncode or not dest.exists():
        raise RuntimeError(f"could not take a still of {Path(path).name} at {t:.2f} s: {r.stderr[-300:]}")


def poses(c: dict, n: dict, frames: range, file: dict, first: int = 0, block=None) -> list[tuple[int, float, float, float]]:
    """How an editor that fits a picture to the frame sets it to lie where the movie has it, over `frames` of a shot, or of an overlay
    that starts at frame `first`: (frame, scale, x, y), with its middle x pixels right of the frame's and y above it. A move has a row
    for each of its turns, with straight lines between them."""
    (w, h), moving = n["size"], c.get("camera") or c.get("zoom") or c.get("move") or c.get("focus") == "follow"
    if timeline.split(c):  # an editor has one picture, where the movie has two crops of it
        c = {**c, "focus": [.5, .5]}
    places = np.array([footage.placement(c, n, k, first, block)[0] for k in (frames if moving else frames[:1])])
    fit = min(w / file["width"], h / file["height"])
    left, top, right, bottom = places[turns := _turns(places)].T
    return [*zip((frames[k] for k in turns), (right - left) / file["width"] / fit, (left + right - w) / 2, (h - top - bottom) / 2)]


def _turns(places: np.ndarray, off: float = .5) -> list[int]:
    """The rows of a path that it needs for straight lines between them to stay within `off` pixels of all others, from where it starts
    to move to where it stops. One when it rests."""
    if np.ptp(places, axis=0).max() <= off:
        return [0]
    away = lambda end: np.flatnonzero(np.abs(places - places[end]).max(axis=1) > .01)
    span = int(away(0)[0]) - 1, int(away(-1)[-1]) + 1
    keep, spans = {*span}, [span]
    while spans:
        a, b = spans.pop()
        line = places[a] + (places[b] - places[a]) * (np.arange(b - a + 1) / (b - a))[:, None]
        gaps = np.abs(places[a:b + 1] - line).max(axis=1)
        if gaps[k := int(gaps.argmax())] > off:
            keep.add(a + k)
            spans += (a, a + k), (a + k, b)
    return sorted(keep)


def having(n: dict, setting: str) -> list[str]:
    """The shots and overlays with a setting."""
    return [f"{name} {k}" for name, track in (("clip", n["video"]), ("overlay", n["overlays"])) for k, item in enumerate(track, 1) if item.get(setting)]


def cut_away(n: dict) -> list[str]:
    """The shots and overlays of which the movie shows a part, while an editor has the rest of the picture beside it."""
    out = []
    for name, track in (("clip", n["video"]), ("overlay", n["overlays"])):
        for k, c in enumerate(track, 1):
            if c["kind"] in ("title", "color", "text", "waveform") or c.get("motion") or timeline.split(c):
                continue
            whole, shown = footage.placement(c, n, 0, 0 if name == "clip" else timeline.overlay_frames(c, timeline.rate(n))[0])
            seen = *(max(0, v) for v in whole[:2]), *map(min, whole[2:], n["size"])
            if max(abs(a - b) for a, b in zip(seen, shown)) > 2:
                out.append(f"{name} {k}")
    return out


def passes(o: dict, first: int, end: int, files: Files, fps: Fraction) -> list[tuple[int, int]]:
    """The output frames [f0, f1) of each pass of a media overlay: one, or for a looped overlay one each time it plays
    from its in point again."""
    if not o.get("loop"):
        return [(first, end)]
    have = (files(o["path"])["length"] - files.grid(o["path"], Fraction(str(o["in"])))) / Fraction(str(o.get("speed", 1))) * fps
    starts = list(itertools.takewhile(lambda f: f < end, (first + round(j * have) for j in itertools.count())))
    return list(zip(starts, starts[1:] + [end]))


def _pin_meta(a: dict) -> dict:
    """The timeline pin shape for a pinned audio track, reconstructed from its anchor."""
    anc = a["anchor"]
    pin = {"source": anc["source"], "at": anc["at"]}
    raw_in = anc["in"] if "in" in anc else a["in"]
    if anc.get("sync") is not None and (
        anc["sync"] != raw_in or ("in" not in anc and a["start"] == 0 and anc.get("resolved_at") == 0 and anc["sync"] > 0)
    ):
        pin["sync"] = anc["sync"]
    if anc.get("until") is not None:
        pin["until"] = anc["until"]
    return pin


def _link_meta(link: dict) -> dict:
    meta: dict = {"id": link["id"], "take": link["take"], "stage": link["stage"]}
    if link.get("project"):
        meta["project"] = link["project"]
    meta["timing"] = dict(link.get("timing") or {})
    return meta


def _ai_material(tl: dict) -> list[str]:
    files_src = [
        (c.get("sequence") or {}).get("pattern") or c.get("source") or c.get("image")
        for c in tl["video"]
    ] + [
        (o.get("sequence") or {}).get("pattern") or o.get("path")
        for o in tl["overlays"]
    ]
    return sorted({
        f"{Path(f).name} ({rec.get('model') or 'a generator'})"
        for f in files_src
        if f and records.ai(rec := records.made(f))
    })


def notes_for(n: dict, srt: Path | None, levels: list, outside: list | None = None, req: dict | None = None, *,
              ai_files: list[str] | None = None, shots: dict | None = None, tracks: list[Path] = ()) -> list[str]:
    """What the project holds differently from the render, for the person finishing it."""
    video, out = n["video"], []

    def clips(test) -> str:
        k = [str(i + 1) for i, c in enumerate(video) if test(c)]
        return f"clip {k[0]}" if len(k) == 1 else f"clips {', '.join(k[:-1])} and {k[-1]}"
    if outside:
        out.append(f"Changes made to the video after framx rendered it are not here ({'; '.join(outside)}).")
    if shown := having(n, "hide"):
        out.append(f"WARNING: the faces and areas that framx blurs can be seen here, since the project plays the original files "
                   f"({', '.join(shown)}). Blur them in the editor before you share anything made from it.")
    if drawn := having(n, "smooth"):
        out.append(f"Both .fcpxml files ask for Optical Flow where framx drew smooth motion ({', '.join(drawn)}). With the .otio, turn it on in "
                   "the editor.")
    if srt:
        out.append(f"Captions are in {srt.name}, not burned in: import it as captions or subtitles.")
    if tracks:
        out.append(f"Subtitle tracks viewers switch on are in {', '.join(path.name for path in tracks)}: import them as captions.")
    own = n.get("caption_file")
    if own:
        k = len(own.get("other") or [])
        rest = "its line in another style is not here" if k == 1 else f"its {k} lines in other styles are not here" if k else ""
        kept = "its Caption lines are in the .srt as plain text, without their look" if own["captions"] else ""
        out.append(f"{Path(own['path']).name} is left out: " + (", and ".join(x for x in (kept, rest) if x) or "none of its lines are here") + ".")
    if any(c.get("motion") for c in video):
        out.append("Motion titles are ProRes 422 HQ clips. Change their text and animation in framx, then export again.")
    if any(c["kind"] in ("title", "color") for c in video):
        out.append(f"Title cards and plain colours are main-track stills ({clips(lambda c: c['kind'] in ('title', 'color'))}); "
                   "a title's words are also in a marker.")
    if any(c["kind"] == "freeze" for c in video):
        out.append(f"Held frames are stills of the source frame ({clips(lambda c: c['kind'] == 'freeze')}).")
    if any(o["kind"] == "text" for o in n["overlays"]):
        out.append("Text on screen is a marker with its words and times: set it in the editor's own titles.")
    waves = [(k, o) for k, o in enumerate(n["overlays"], 1) if o["kind"] == "waveform"]
    if waves:
        out.append("Waveforms of the sound are left out (" + "; ".join(
            f"overlay {k}, of the {o['waveform']}, {o['start']:.2f}-{o['end']:.2f} s" for k, o in waves)
            + "): draw them with the editor's own audio visualizer, or keep the render's picture.")
    card = lambda c: c["kind"] in ("title", "color") or c.get("motion")
    moves = lambda c: not card(c) and (c.get("camera") or c.get("zoom") or c["kind"] == "clip" and c.get("focus") == "follow")
    if any(map(moves, video)):
        out.append(f"The picture moves in {clips(moves)}. Both .fcpxml files have that as keys for its position and scale, the .otio does not.")
    if any(card(c) and c.get("zoom") for c in video):
        out.append(f"Push-ins behind a card are left out ({clips(lambda c: card(c) and c.get('zoom'))}).")
    if beside := cut_away(n):
        out.append(f"The movie shows a part of the picture in {', '.join(beside)}. Here the rest is beside it: crop it in the editor.")
    for k,c in enumerate(video, 1):
        if table := (c.get("look") or {}).get("lut"):
            out.append(f"Reapply {Path(table).name} to clip {k}.")
        if c.get("stabilize") and c["kind"] != "freeze":
            out.append(f"Reapply stabilization to clip {k}.")
    if any(c.get("look") or c.get("filters") for c in video) or n.get("filters"):
        out.append("Colour looks and ffmpeg filters are left out: grade in the editor.")
    for k, o in enumerate(n["overlays"], 1):
        if o.get("blend", "normal") != "normal":
            out.append(f"Overlay {k} uses {o['blend']} in FCPXML. In OTIO it is recorded in the clip's framx metadata.")
        if o.get("filters") and not o.get("auto_window"):
            out.append(f"Reapply overlay {k}'s ffmpeg filters in the editor: {o['filters']}.")
        if o.get("fit") in ("pad", "blur"):
            out.append(f"Overlay {k} has a background of its own in the render. Here the shot shows beside it: put a background under it.")
        if o.get("move"):
            out.append(f"Overlay {k} moves to another box: the .fcpxml files have keys for its position and scale; "
                       "the .otio holds the move only in the clip's framx metadata.")
        if o.get("above_captions"):
            out.append(f"Overlay {k} covers the captions in the render, but an editor draws captions over every picture: "
                       "to keep it on top, set the captions as titles under it.")
    splits = []
    for i, c in enumerate(video, 1):
        parts = ([f"J-cut {c['j_cut']:.2f} s"] if c.get("j_cut") else []) \
            + ([f"L-cut {c['l_cut']:.2f} s"] if c.get("l_cut") else [])
        if parts:
            splits.append(f"clip {i} ({', '.join(parts)})")
    if splits:
        out.append(f"Split edits ({', '.join(splits)}) are written as audioStart/audioDuration in the .fcpxml "
                   "and in clip framx metadata in the .otio; the 5 ms crossfades at the split edges are not exported.")
    parts = [f"{name} {k}" for name, track in (("clip", "video"), ("overlay", "overlays"), ("audio track", "audio"))
             for k, item in enumerate(n[track], 1) if item.get("mute_at") and not item.get("mute")]
    if parts:
        out.append(f"Muted parts ({', '.join(parts)}) are volume keys in the .fcpxml; the .otio holds them only in the clip's "
                   "framx metadata.")
    pin_items = placed(n) if any(a.get("anchor") and not a.get("lost") for a in n["audio"]) else None
    fps = timeline.rate(n) if pin_items is not None else None
    seq_end = Fraction(n["frames"]) / fps if fps is not None else None
    last_frame = Fraction(max(0, n["frames"] - 1)) / fps if fps is not None else None
    for k, a in enumerate(n["audio"], 1):
        if a.get("lost"):
            anc = a.get("anchor") or {}
            why = anc.get("reason") or f"moment {anc.get('at', 0):.2f} s of {Path(anc.get('source') or a['source']).name} is not in the cut"
            out.append(f"Audio track {k} ({Path(a['source']).name}) is left out because its pinned cue was lost ({why}).")
            continue
        if (anc := a.get("anchor")) and anc.get("clip") is not None and pin_items is not None and 0 <= anc["clip"] < len(pin_items):
            p0 = Fraction(str(a["start"]))
            t0 = Fraction(round(p0 * fps)) / fps
            if p0 < seq_end and t0 >= seq_end:
                t0 = last_frame
            it = pin_items[anc["clip"]]
            c_start, c_end = Fraction(it["at"]) / fps, Fraction(it["at"] + it["frames"]) / fps
            if not (c_start <= t0 < c_end):
                out.append(f"Audio track {k} ({Path(a['source']).name}) is pinned to clip {anc['clip'] + 1} but starts outside "
                           "that clip's picture span, so the .fcpxml connects it to the clip playing at its start.")
        if a.get("filters"):
            out.append(f"Reapply audio track {k}'s ffmpeg filters in the editor: {a['filters']}.")
    if any(c["kind"] == "clip" and c["reverse"] for c in video):
        out.append(f"{clips(lambda c: c['kind'] == 'clip' and c['reverse']).capitalize()} play forward here; framx played them reversed.")
    if any(timeline.split(c) for c in video):
        out.append(f"The render shows two crops of one picture in {clips(timeline.split)}; here each is the whole picture "
                   "filled to the frame: put a second copy above it and crop the two.")
    if any(c["kind"] != "title" and (c["fit"] == "blur" or (c["fit"] == "pad" or c.get("alpha")) and c.get("background") == "blur")
           for c in video):
        out.append("A blurred fill behind a picture becomes plain bars.")
    if any(c.get("auto_window") for c in video):
        out.append("Automatic framing uses an extended background in the movie. Recreate the edge fill in the editor.")
    if any(c["kind"] != "title" and c.get("background") not in (None, "blur", "#000000") and (c["fit"] == "pad" or c.get("alpha")) for c in video):
        out.append("A colour or picture behind a picture becomes black: put it on a track below.")
    other = sorted({c["transition"]["type"] for c in video if c["transition"] and c["transition"]["type"] not in ("fade", "dissolve")})
    if other:
        out.append(f"Every transition is a cross dissolve here ({', '.join(other)} in the render).")
    if n["fade_in"] or n["fade_out"] or any(o["fade"] for o in n["overlays"] if o["kind"] == "media"):
        out.append("Fades of the whole picture and of overlays are left out.")
    ai = _ai_material(n) if ai_files is None else ai_files
    if ai:
        out.append(f"AI-generated material, with how each was made in the .made.json beside it: {', '.join(ai)}.")
    shot_map = records.status(n) if shots is None else shots
    if shot_map:
        shot_names = ", ".join(f"{track} ({entry['id']}, take {entry['take']}, {entry['stage']})"
                               for track, entry in shot_map.items())
        out.append(f"Linked shots ({shot_names}) keep their shot id, take, stage and timing in clip framx metadata in the .otio.")
        for track, entry in shot_map.items():
            for r in entry["reasons"]:
                code = r["code"]
                if code == "preview":
                    mw, mh = r["media_size"]
                    fw, fh = r["final_size"]
                    out.append(f"Warning: {track} (shot {entry['id']}, take {entry['take']}) is a preview take "
                               f"({mw}x{mh} for final {fw}x{fh}); render final frames and export again before finishing.")
                elif code == "frames_changed":
                    out.append(f"Warning: {track} (shot {entry['id']}, take {entry['take']}) is stale ({r['detail']}); "
                               "render the edit and export again before finishing.")
                elif code == "source_changed":
                    out.append(f"Warning: {track} (shot {entry['id']}, take {entry['take']}) is stale ({r['detail']}); "
                               "re-render the take, render the edit and export again before finishing.")
                elif code in ("protect_trimmed", "range_outside", "timing_moved"):
                    out.append(f"Warning: {track} (shot {entry['id']}, take {entry['take']}) has a timing warning ({r['detail']}); "
                               "adjust the clip or shot timing and export again if this change is unintended.")
    kept_audio = [(a, lv) for a, lv in zip(n["audio"], levels) if not a.get("lost")]
    if kept_audio:
        set_ = [f"{Path(a['source']).name} at {lv:+.1f} dB" + (f", {a['under']:g} dB under the voices" if a["under"] is not None else "")
                + (f", {a['duck']['by']:g} dB higher between them" if a["duck"] and a["under"] is not None else "")
                for a, lv in kept_audio]
        out.append(f"Each sound track keeps the level framx set, against its own file: {'; '.join(set_)}.")
    if n.get("voice_clean"):
        out.append("Reapply voice cleanup on clip sound and narration. The exported tracks use the original audio.")
    if n["loudness"] is not None and (kept_audio or any(c["kind"] == "clip" and not c["mute"] for c in video)):
        out.append(f"The whole mix is not brought to {n['loudness']:g} LUFS here, and has no limiter: master it in the editor.")
    raw_video = (req or {}).get("video") or []
    raw_outline = [s.strip() for s in req["story"] if isinstance(s, str) and s.strip()] if isinstance((req or {}).get("story"), list) else []
    if raw_outline:
        out.append(f"Story outline ({', '.join(raw_outline)}) is kept in the .otio timeline framx metadata.")
    if len(raw_video) == len(video):
        story_k = [str(i + 1) for i, rc in enumerate(raw_video) if isinstance(rc, dict) and isinstance(rc.get("story"), str) and rc["story"].strip()]
        if story_k:
            which = f"clip {story_k[0]}" if len(story_k) == 1 else f"clips {', '.join(story_k[:-1])} and {story_k[-1]}"
            out.append(f"Story labels ({which}) are markers in the .fcpxml and clip framx metadata in the .otio.")
        alt_k = [str(i + 1) for i, rc in enumerate(raw_video) if isinstance(rc, dict) and rc.get("alternative") is not None]
        if alt_k:
            which = f"clip {alt_k[0]}" if len(alt_k) == 1 else f"clips {', '.join(alt_k[:-1])} and {alt_k[-1]}"
            out.append(f"Alternative shots ({which}) are not exported as clips: each summary is in clip framx metadata in the .otio.")
    out.append("The .otio carries the cut, speeds, dissolves, the tracks and markers; levels and framing are in the "
               ".fcpxml (in the .otio a track's level is in its name).")
    return out


def project_folder(out: Path) -> Path:
    """The folder that framx made for this movie, or the next free name. A folder of the user's, the project of clip.mov
    beside clip.mp4 and one that Final Cut Pro has saved into stay as they are."""
    for k in itertools.count(1):
        folder = out.with_name(f"{out.stem} project{f' {k}' if k > 1 else ''}")
        if not folder.exists():
            return folder
        try:
            made = json.loads((folder / f"{out.stem}.otio").read_text())["metadata"]["framx"]
            saved = [path.read_text() for name in ("fcpxml", "resolve.fcpxml") if (path := folder / f"{out.stem}.{name}").exists()]
            # Final Cut Pro gives the event an ID. Older projects do not name their movie.
            if made.get("movie", out.name) == out.name and all('<event name="framx">' in xml for xml in saved):
                return folder
        except (OSError, ValueError, LookupError):
            continue


def export(output, *, format="project") -> dict:
    """Write a conventional project or an independent local Jianying draft."""
    from .review import record
    out = Path(output).expanduser().resolve()
    rec = record(out)
    if format == "project":
        folder = project_folder(out)
        new = not folder.exists()
        try:
            return _project(out, rec, folder)
        except BaseException:
            if new:
                shutil.rmtree(folder, ignore_errors=True)
            raise
    if format != "jianying":
        raise ValueError("Choose project (FCPXML, OTIO) or jianying.")
    # An imported draft may already contain changes made in the other editor.
    # Never update it or register anything in the user's desktop application.
    from .headless import revision_guard
    check = revision_guard(out, rec)
    check()
    folder = Path(tempfile.mkdtemp(prefix=f"{out.stem} Jianying ", dir=out.parent))
    try:
        result = _project(out, rec, folder, draft=True)
        check()
        return result
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def _project(out, rec, folder, *, draft=False):
    original = rec["timeline"]
    # Read .made.json provenance and linked shot status before sequence sources are swapped to ProRes paths.
    prev_snap = (rec.get("history") or [None])[-1]
    ai_files = _ai_material(original)
    shot_status = records.status(original, prev=prev_snap, check_prev_identity=False)
    n = {**original, "video": [dict(c) for c in original["video"]], "overlays": [dict(o) for o in original["overlays"]]}
    render.keep_paths({}, n)
    stills_dir = folder / "stills"
    # ProRes 4444 carries the matte and rational frame rate into editors using AVFoundation.
    # Give each source revision its own name so existing projects keep their referenced media.
    assets = {}
    files = Files()
    for item in (*n["video"], *n["overlays"]):
        if not (seq := item.get("sequence")):
            continue
        key = hashlib.sha256(json.dumps(seq, sort_keys=True).encode()).hexdigest()
        if key not in assets:
            sequence.check_current(seq)
            path = folder / "sequences" / f"{sequence.frame_path(seq, 0).stem}-{key[:16]}-4444.mov"
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
                movie = Path(tmp) / "sequence.mov"
                r = subprocess.run([ffmpeg(), "-v", "error", "-xerror", "-y", *sequence.inputs(seq), "-frames:v",
                                    str(seq["count"]), "-vf", bt709("yuva444p10le"), "-c:v", "prores_ks", "-profile:v", "4444",
                                    "-alpha_bits", "16", "-progress", "pipe:1", str(movie)],
                                   capture_output=True, text=True, check=True)
                if f"frame={seq['count']}" not in r.stdout.splitlines():
                    raise ValueError(f"export did not encode all frames of {seq['pattern']}")
                sequence.check_current(seq)
                movie.replace(path)
            assets[key] = str(path)
            rate_ = Fraction(seq["fps"])
            files.seen[str(path)] = {"width": seq["width"], "height": seq["height"], "fps": rate_,
                                     "still": False, "audio": False, "length": seq["count"] / rate_}
        if item["kind"] == "sequence":
            item.update(kind="clip", source=assets[key])
        else:
            item["path"] = assets[key]
    pcm = draft_writer = None
    if draft:
        from .jianying import Draft
        draft_writer = Draft(out.stem, folder, n, files)
        if (rec.get("sound") or {}).get("source_packets"):
            # Packet copies bypass the 5 ms anti-click ramps and limiter.
            count = round(n["frames"] / timeline.rate(n) * sound.RATE)
            pcm = sound.fit(sound.decode(n["video"][0]["source"]), count)
            draft_writer.audio("Source", 0, pcm)
        elif n["audio"] or timeline.sound_runs(n) or any(
                o["kind"] == "media" and not o["mute"] and not o["still"] for o in n["overlays"]):
            pcm, _ = sound.mix(original, write_stem=draft_writer.audio)
    for c in n["video"]:
        if not c.get("motion"):
            continue
        # Each graphic is a moving asset with handles for the adjoining transitions.
        spec = [n["size"], n["fps"], c["frames"], c["title"], c["motion"], c["background"]]
        if version := kinetic.art_version(c):
            spec.append(version)
        levels = None
        if kinetic.reactive(c):
            if pcm is None:
                pcm = sound.mix(original)[0]
            levels = kinetic.spectrum(pcm, c, timeline.rate(n), c["frames"])
            spec.append(hashlib.sha256(levels.tobytes()).hexdigest())
        key = hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()
        path = folder / "titles" / f"{c['motion']['style']}-{key[:16]}.mov"
        fps = timeline.rate(n)
        if str(path) not in files.seen:
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
                movie = Path(tmp) / path.name
                kinetic.draw_clip(c, n["size"], fps, movie, c["frames"], output="project", levels=levels)
                movie.replace(path)
            w, h = n["size"]
            files.seen[str(path)] = {"width": w, "height": h, "fps": fps, "still": False,
                                     "audio": False, "length": c["frames"] / fps}
        c.update(kind="clip", source=str(path), speed=1, reverse=False, mute=True, fit="crop",
                 focus=[.5, .5], **{"in": 0, "out": float(c["frames"]/fps)})
    # Prepare every still before replacing assets referenced by an earlier export.
    folder.mkdir(parents=True, exist_ok=True)
    items = placed(n)
    stills = {}
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        for k, it in enumerate(items):
            c = it["c"]
            if c["kind"] == "freeze":
                name = f"{k + 1:02d} held frame.png"
                grab(c["source"], c["at"], Path(tmp) / name)
            elif c["kind"] in ("title", "color"):
                name = f"{k + 1:02d} {'title' if c['kind'] == 'title' else 'colour'}.png"
                render.card_still(original, k, Path(tmp) / name)
            else:
                continue
            stills[k] = stills_dir / name
        if stills:
            stills_dir.mkdir(exist_ok=True)
            for path in stills.values():
                (Path(tmp) / path.name).replace(path)
    for old in set(stills_dir.glob("*.png")) - set(stills.values()):
        if re.fullmatch(r"\d+ (held frame|title|colour)\.png", old.name):  # the user may keep pictures here too
            old.unlink()
    if not stills and stills_dir.is_dir() and not any(stills_dir.iterdir()):
        stills_dir.rmdir()
    lines = captioning.subtitle_lines(n, rec.get("cues") or [])
    # The renderer reserves the configured caption rows even when a particular cue only uses one.
    block = None
    own_cues = (n.get("caption_file") or {}).get("captions") or []
    if (n["subtitles"] or len(rec.get("cues") or []) > len(own_cues)) and any(
            c["fit"] in ("pad", "blur") and c["kind"] not in ("title", "color") for c in n["video"]):
        look = captioning.caption_look(n, captioning.spoken_cjk(spoken_words.speech_of(n)) if n["subtitles"] else False)
        block = captioning.caption_box(n, look, look["rows"])
    if draft_writer is not None:
        return draft_writer.finish(items, stills, lines, rec, ai_files, shot_status, block)
    tracks = (rec.get("sound") or {}).get("tracks") or []
    if n["audio"] and (len(tracks) != len(n["audio"]) or any("level" not in t for t in tracks)):
        from .sound import mix  # rendered before framx kept each track's level: work it out again
        tracks = mix(n)[1]["tracks"]
    levels = [t.get("level", a["gain"]) for a, t in zip(n["audio"], tracks)]
    ducks = [t.get("ducks") or [] for t in tracks]
    srt = folder / f"{out.stem}.srt" if lines else None
    if srt:
        srt.write_text(edit.srt(lines))
    switched = subtitle_tracks.files([track for track in n.get("subtitle_tracks") or [] if track["lines"]], folder, out.stem)
    paths = {"fcpxml": folder / f"{out.stem}.fcpxml", "resolve": folder / f"{out.stem}.resolve.fcpxml", "otio": folder / f"{out.stem}.otio"}
    req = rec.get("request")
    for app in ("fcpxml", "resolve"):
        paths[app].write_text(fcpxml(n, items, stills, levels, ducks, out.stem, files, block, req=req, resolve=app == "resolve"))
    project = otio(n, items, stills, levels, out.stem, files, req=req, original=original)
    project["metadata"]["framx"]["movie"] = out.name
    paths["otio"].write_text(json.dumps(project, indent=1))
    return {"folder": str(folder), **{kind: str(path) for kind, path in paths.items()},
            "srt": str(srt) if srt else None, **({"subtitle_tracks": [str(path) for path in switched]} if switched else {}),
            "stills": len(stills), "notes": notes_for(n, srt, levels, rec.get("outside"), req=req, ai_files=ai_files,
                                                      shots=shot_status, tracks=switched)}


def export_text(output, *, format="project") -> str:
    r = export(output, format=format)
    if format == "jianying":
        return "\n".join([f"Jianying draft folder: {r['folder']}",
                          "Experimental local JSON. Keep the original media in place. No desktop library was changed.",
                          f"{r['video']} picture, {r['text']} text and {r['audio']} sound tracks.",
                          *[f"- {note}" for note in r["notes"]]])
    lines = [f"wrote {r['folder']}:", *(f"  {Path(r[kind]).name}: open in {app}" for kind, app in (
        ("fcpxml", "Final Cut Pro"), ("resolve", "DaVinci Resolve"), ("otio", "Premiere Pro (26 or later)")))]
    if r["srt"]:
        lines.append(f"  {Path(r['srt']).name}: the captions")
    lines += [f"  {Path(path).name}: a subtitle track" for path in r.get("subtitle_tracks") or []]
    if r["stills"]:
        lines.append(f"  stills/: {r['stills']} picture{'' if r['stills'] == 1 else 's'} the clips use")
    return "\n".join(lines + ["The clips point at the original files; keep them where they are.", "What differs from the render:"]
                     + [f"- {x}" for x in r["notes"]])


# --- FCPXML ---

def fcpxml(n: dict, items: list, stills: dict, levels: list, ducks: list, name: str, files: Files, caption_block=None,
           req: dict | None = None, resolve: bool = False) -> str:
    """The project for Final Cut Pro, or for DaVinci Resolve, which reads positions in another unit."""
    fps, (W, H) = timeline.rate(n), n["size"]
    frame = lambda f: Fraction(f) / fps
    on_frames = lambda t: Fraction(round(Fraction(t) * fps)) / fps
    root = ET.Element("fcpxml", version="1.9")
    res = ET.SubElement(root, "resources")
    ids = (f"r{i}" for i in itertools.count(1))
    seq_format = next(ids)
    ET.SubElement(res, "format", id=seq_format, frameDuration=secs(1 / fps), width=str(W), height=str(H))
    assets, formats = {}, {}

    def asset(path: str) -> str:
        if path not in assets:
            f = files(path)
            w, h, shape = f.get("stored") or (f["width"], f["height"], None)
            key = (w, h, shape, f["fps"])
            if f["width"] and key not in formats:
                formats[key] = next(ids)
                attrs = {"id": formats[key], "width": str(w), "height": str(h)}
                if shape:
                    attrs.update(zip(("paspH", "paspV"), shape.split("/")))
                if f["fps"]:
                    attrs["frameDuration"] = secs(1 / f["fps"])
                else:
                    attrs["name"] = "FFVideoFormatRateUndefined"
                ET.SubElement(res, "format", attrs)
            assets[path] = next(ids)
            attrs = {"id": assets[path], "name": Path(path).stem, "start": "0s",
                     "duration": "0s" if f["still"] else secs(f["length"])}
            if f["width"]:
                attrs.update(hasVideo="1", format=formats[key])
            if f["audio"]:
                attrs.update(hasAudio="1", audioSources="1", audioChannels="2")
            a = ET.SubElement(res, "asset", attrs)
            ET.SubElement(a, "media-rep", kind="original-media", src=Path(path).as_uri())
        return assets[path]

    dissolve = None
    spine, entries = [], []  # entries: (element, offset, local start, anchored items, markers)

    def retime(el, f: dict, speed: Fraction, smooth=False):
        tm = ET.SubElement(el, "timeMap", {"frameSampling": "optical-flow"} if smooth else {})
        ET.SubElement(tm, "timept", time="0s", value="0s", interp="linear")
        ET.SubElement(tm, "timept", time=secs(f["length"] / speed), value=secs(f["length"]), interp="linear")

    def still(path: str, dur, **attrs) -> tuple[ET.Element, ET.Element]:
        """A picture as Final Cut Pro writes one: a clip holding the picture. Settings go on the clip, before it."""
        return (ET.Element("clip", duration=secs(dur), tcFormat="NDF", **attrs),
                ET.Element("video", ref=asset(path), offset="0s", duration=secs(dur)))

    def arrange(el: ET.Element, c: dict, f: dict, frames: range, start: Fraction, first: int = 0, block=None):
        """The picture where the movie has it, with keys for a move."""
        ET.SubElement(el, "adjust-conform", type="fit")
        # Final Cut Pro counts a position in hundredths of the frame's height. Resolve does so too, and then takes only the share of it that the
        # fitted picture has of the frame's width, or height.
        fit = min(W / f["width"], H / f["height"])
        across, down = (100 / H * W / f["width"] / fit, 100 / f["height"] / fit) if resolve else (100 / H, 100 / H)
        rows = poses(c, n, frames, f, first, block)
        values = {"position": [f"{x * across:.4f} {y * down:.4f}".replace("-0.0000", "0.0000") for _, _, x, y in rows],
                  "scale": [f"{scale:.6f} {scale:.6f}" for _, scale, *_ in rows]}
        if len(rows) == 1 and values == {"position": ["0.0000 0.0000"], "scale": ["1.000000 1.000000"]}:
            return
        transform = ET.SubElement(el, "adjust-transform", {name: value[0] for name, value in values.items()})
        for name, value in values.items():
            if len(set(value)) > 1:
                anim = ET.SubElement(ET.SubElement(transform, "param", name=name), "keyframeAnimation")
                for (k, *_), v in zip(rows, value):
                    ET.SubElement(anim, "keyframe", time=secs(start + frame(k - frames[0])), value=v, curve="linear")

    def silence(keys: list, item: dict, level: float, start: Fraction, since: Fraction, speed: Fraction) -> list:
        """Volume keys that also take the level away where mute_at does. At `start` the element plays its file from `since`."""
        ramp = Fraction(1, 200)
        for part in item.get("mute_at", ()):
            a, b = (start + (Fraction(str(t)) - since) / speed for t in part)
            before, after = (np.interp(float(t), *zip(*((float(at), v) for at, v in keys))) if keys else level for t in (a, b))
            keys = sorted([*(key for key in keys if not a <= key[0] <= b), (a, before), (a + ramp, -96), (b - ramp, -96), (b, after)],
                          key=lambda key: key[0])
        return keys

    def volume(el: ET.Element, amount: str, keys: list, fade_in: float = 0, fade_out: float = 0):
        vol = ET.SubElement(el, "adjust-volume", amount=amount)
        if not (keys or fade_in or fade_out):
            return
        param = ET.SubElement(vol, "param", name="amount")
        if fade_in:
            ET.SubElement(param, "fadeIn", type="easeIn", duration=secs(Fraction(str(fade_in))))
        if fade_out:
            ET.SubElement(param, "fadeOut", type="easeOut", duration=secs(Fraction(str(fade_out))))
        if keys:
            anim = ET.SubElement(param, "keyframeAnimation")
            for when, v in keys:
                ET.SubElement(anim, "keyframe", time=secs(when.limit_denominator(48000)), value=f"{v:.2f}dB")

    video = n["video"]
    raw_video = (req or {}).get("video") or []
    for k, it in enumerate(items):
        c, at, dur = it["c"], frame(it["at"]), frame(it["frames"])
        if it["fade"]:
            if dissolve is None:
                dissolve = next(ids)
                ET.SubElement(res, "effect", id=dissolve, name="Cross Dissolve", uid=DISSOLVE)
            tr = ET.Element("transition", name="Cross Dissolve", offset=secs(frame(it["at"] - it["fade"])),
                            duration=secs(frame(2 * it["fade"])))
            ET.SubElement(tr, "filter-video", ref=dissolve, name="Cross Dissolve")
            spine.append(tr)
        if c["kind"] == "clip":
            f = files(c["source"])
            speed = it["speed"]
            start = files.grid(c["source"], it["in"]) if speed == 1 else on_frames(it["in"] / speed)
            el = ET.Element("asset-clip", ref=asset(c["source"]), offset=secs(at), name=timeline.name_of(c),
                            start=secs(start), duration=secs(dur), tcFormat="NDF")
            if c["mute"]:
                el.set("srcEnable", "video")
            else:
                j_own = c.get("j_cut")
                l_prev = video[k - 1].get("l_cut") if k > 0 else None
                l_own = c.get("l_cut")
                j_nxt = video[k + 1].get("j_cut") if k + 1 < len(video) else None
                start_delta = (-Fraction(str(j_own)) if j_own else Fraction(0)) + (Fraction(str(l_prev)) if l_prev else Fraction(0))
                end_delta = (Fraction(str(l_own)) if l_own else Fraction(0)) - (Fraction(str(j_nxt)) if j_nxt else Fraction(0))
                if start_delta or end_delta:
                    a_start = max(Fraction(0), start + start_delta)
                    a_end = min(f["length"], start + dur + end_delta)
                    if a_end > a_start:
                        el.set("audioStart", secs(a_start))
                        el.set("audioDuration", secs(a_end - a_start))
                    else:
                        el.set("srcEnable", "video")
            if speed != 1 or c.get("smooth"):
                retime(el, f, speed, c.get("smooth"))
        else:
            path = str(stills[k]) if k in stills else c["image"]
            f, start = files(path), Fraction(0)
            el, inner = still(path, dur, offset=secs(at), name=timeline.name_of(c))
        if c["kind"] in ("title", "color") or c.get("motion"):  # framx drew the whole frame
            ET.SubElement(el, "adjust-conform", type="fit")
        else:  # a reversed clip plays forward in this project, and so does its crop
            arrange(el, {**c, "reverse": False}, f, range(it["fade"], it["fade"] + it["frames"]), start, block=caption_block)
        if c["kind"] == "clip" and not c["mute"] and (c["gain"] or c.get("mute_at")):
            volume(el, f"{c['gain']:g}dB", silence([], c, c["gain"], start, it["in"], speed))
        if c["kind"] != "clip":
            el.append(inner)
        marks = [ET.Element("marker", start=secs(start), duration=secs(dur), value=" / ".join(c["title"]))] if c.get("title") else []
        raw_c = raw_video[k] if len(raw_video) == len(video) and isinstance(raw_video[k], dict) else None
        if raw_c and isinstance(raw_c.get("story"), str) and raw_c["story"].strip():
            marks.append(ET.Element("marker", start=secs(start), duration=secs(dur), value=f"story: {raw_c['story'].strip()}"))
        spine.append(el)
        entries.append([el, at, start, [], marks])

    def anchor(t) -> tuple[list, Fraction]:
        """The spine clip playing at output time t, and t in that clip's own time."""
        e = next((e for e in reversed(entries) if e[1] <= t), entries[0])
        return e, e[2] + (t - e[1])

    for k, o in enumerate(n["overlays"]):
        first, end = (min(f, n["frames"]) for f in timeline.overlay_frames(o, fps))
        if end <= first:
            continue
        if o["kind"] == "text":
            host, local = anchor(frame(first))
            host[4].append(ET.Element("marker", start=secs(local), duration=secs(frame(end - first)), value=o["text"] or "text"))
            continue
        if o["kind"] == "waveform":  # nothing in the project draws it: notes_for lists it
            continue
        f, speed = files(o["path"]), Fraction(str(o.get("speed", 1)))
        for f0, f1 in passes(o, first, end, files, fps):
            host, local = anchor(frame(f0))
            inner, start = None, Fraction(0)
            if o["still"]:
                el, inner = still(o["path"], frame(f1 - f0), lane=str(k + 1), offset=secs(local), name=Path(o["path"]).name)
            else:
                src_in = Fraction(str(o["in"]))
                start = files.grid(o["path"], src_in) if speed == 1 else on_frames(src_in / speed)
                el = ET.Element("asset-clip", ref=asset(o["path"]), lane=str(k + 1), offset=secs(local), name=Path(o["path"]).name,
                                start=secs(start), duration=secs(frame(f1 - f0)), tcFormat="NDF")
                if o["mute"]:
                    el.set("srcEnable", "video")
                if speed != 1 or o.get("smooth"):
                    retime(el, f, speed, o.get("smooth"))
            arrange(el, o, f, range(f0 - first, f1 - first), start, first, caption_block)
            mode = {"multiply": "4", "screen": "10", "add": "8"}.get(o.get("blend"))
            if mode or o["opacity"] < 1:
                ET.SubElement(el, "adjust-blend", amount=f"{o['opacity']:g}", **({"mode": mode} if mode else {}))
            if not o["still"] and not o["mute"] and (o["gain"] or o.get("mute_at")):
                volume(el, f"{o['gain']:g}dB", silence([], o, o["gain"], start, Fraction(str(o["in"])), speed))
            if inner is not None:
                el.append(inner)
            host[3].append(el)

    seq_end = frame(n["frames"])
    last_frame = frame(max(0, n["frames"] - 1))
    for k, (a, level, dips) in enumerate(zip(n["audio"], levels, ducks)):
        if a.get("lost"):
            continue
        f, speed = files(a["source"]), Fraction(str(a["speed"]))
        s, e = Fraction(str(a["start"])), Fraction(str(a["end"]))
        src_dur = Fraction(str(f["duration"])) if "duration" in f else f["length"]
        have = (src_dur - Fraction(str(a["in"]))) / speed
        if have <= 0:
            continue
        pieces, t = [], s
        while t < e:  # a looped track plays from its in point again each time it runs out
            pieces.append((t, min(e, t + have)))
            t += have
            if not a["loop"]:
                break
        anc = a.get("anchor")
        for p0, p1 in pieces:
            t0 = on_frames(p0)
            if p0 < seq_end and t0 >= seq_end:
                t0 = last_frame
            if anc and p0 == s and anc.get("clip") is not None and 0 <= anc["clip"] < len(entries):
                target = entries[anc["clip"]]
                target_dur = frame(items[anc["clip"]]["frames"])
                if target[1] <= t0 < target[1] + target_dur:
                    host, local = target, target[2] + (t0 - target[1])
                else:
                    host, local = anchor(t0)
            else:
                host, local = anchor(t0)
            src_in = Fraction(str(a["in"]))
            start = src_in if speed == 1 else src_in / speed
            piece_dur = on_frames(p1 - p0)
            if piece_dur <= 0:
                piece_dur = frame(1)
            if seq_end > t0:
                piece_dur = min(piece_dur, seq_end - t0)
            # Resolve imports both streams of an asset-clip even with srcEnable="audio".
            tag, role = ("audio", "role") if f["width"] else ("asset-clip", "audioRole")
            el = ET.Element(tag, ref=asset(a["source"]), lane=str(-(k + 1)), offset=secs(local),
                            name=Path(a["source"]).name, start=secs(start), duration=secs(piece_dur),
                            **{role: ROLES[a["role"]]})
            if speed != 1:
                retime(el, f, speed)
            fade_in = a["fade_in"] if p0 == s else 0
            fade_out = a["fade_out"] if p1 == e else 0
            keys = []
            if a["duck"]:
                by, att, rel = a["duck"]["by"], a["duck"]["attack"], a["duck"]["release"]
                for d0, d1 in dips:
                    if d1 <= p0 or d0 >= p1:
                        continue
                    for when, v in ((d0, level), (min(d0 + att, d1), level - by), (max(d1 - rel, d0), level - by), (d1, level)):
                        keys.append((start + (Fraction(str(when)) - p0), v))
            volume(el, f"{level:.2f}dB", silence(keys, a, level, start, src_in, speed), fade_in, fade_out)
            host[3].append(el)

    for el, _, _, anchored, marks in entries:  # the order the DTD asks for: anchored items, then markers
        el.extend(anchored)
        el.extend(marks)
    library = ET.SubElement(root, "library")
    event = ET.SubElement(library, "event", name="framx")
    project = ET.SubElement(event, "project", name=name)
    seq = ET.SubElement(project, "sequence", format=seq_format, duration=secs(frame(n["frames"])), tcStart="0s",
                        tcFormat="NDF", audioLayout="stereo", audioRate="48k")
    ET.SubElement(seq, "spine").extend(spine)
    ET.indent(root)
    # Text from other programs may hold control characters, such as PowerPoint's line break. XML allows none of them.
    xml = re.sub("[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", ET.tostring(root, encoding="unicode"))
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n{xml}\n'


# --- OpenTimelineIO ---

def _rt(value, r) -> dict:
    return {"OTIO_SCHEMA": "RationalTime.1", "rate": float(r), "value": float(value)}


def _range(start, duration, r) -> dict:
    """A time range from seconds, counted in frames at rate r."""
    return {"OTIO_SCHEMA": "TimeRange.1", "start_time": _rt(Fraction(start) * r, r), "duration": _rt(Fraction(duration) * r, r)}


def _item(schema: str, name: str, source_range, **kw) -> dict:
    return {"OTIO_SCHEMA": schema, "name": name, "source_range": source_range, "effects": [], "markers": [], "metadata": {}, **kw}


def _clip(name: str, path: str, start, duration, r, files: Files, speed=Fraction(1)) -> dict:
    f = files(path)
    ref = {"OTIO_SCHEMA": "ExternalReference.1", "name": Path(path).name, "target_url": path, "metadata": {},
           "available_range": None if f["still"] or not f["length"] else _range(0, f["length"], f["fps"] or r)}
    clip = _item("Clip.1", name, _range(start, duration, f["fps"] or r), media_reference=ref)
    if speed != 1:
        clip["effects"].append({"OTIO_SCHEMA": "LinearTimeWarp.1", "name": "", "effect_name": "LinearTimeWarp",
                                "time_scalar": float(speed), "metadata": {}})
    return clip


def _gap(duration, r) -> dict:
    return _item("Gap.1", "", _range(0, duration, r))


def _track(name: str, kind: str, children: list) -> dict:
    return _item("Track.1", name, None, kind=kind, children=children)


def _marker(name: str, start, duration, r) -> dict:
    return {"OTIO_SCHEMA": "Marker.2", "name": name, "color": "PURPLE", "metadata": {}, "marked_range": _range(start, duration, r)}


def _dissolve(frames: int, r) -> dict:
    return {"OTIO_SCHEMA": "Transition.1", "name": "Cross Dissolve", "transition_type": "SMPTE_Dissolve",
            "in_offset": _rt(frames, r), "out_offset": _rt(frames, r), "metadata": {}}


def otio(n: dict, items: list, stills: dict, levels: list, name: str, files: Files,
         req: dict | None = None, original: dict | None = None) -> dict:
    fps = timeline.rate(n)
    frame = lambda f: Fraction(f) / fps
    v1, a1, markers = [], [], []
    raw_video = (req or {}).get("video") or []
    alt_probed: dict = {}
    base_n = original or n
    for k, it in enumerate(items):
        c, dur = it["c"], frame(it["frames"])
        if it["fade"]:
            v1.append(_dissolve(it["fade"], fps))
            if a1 and a1[-1]["OTIO_SCHEMA"] == "Clip.1" and c["kind"] == "clip" and not c["mute"]:
                a1.append(_dissolve(it["fade"], fps))
        if c["kind"] == "clip":
            clip = _clip(timeline.name_of(c), c["source"], files.grid(c["source"], it["in"]), dur, fps, files, it["speed"])
            v1.append(clip)
            a1.append(_clip(timeline.name_of(c), c["source"], files.grid(c["source"], it["in"]), dur, fps, files, it["speed"])
                      if not c["mute"] else _gap(dur, fps))
        else:
            path = str(stills[k]) if k in stills else c["image"]
            v1.append(_clip(timeline.name_of(c), path, 0, dur, fps, files))
            a1.append(_gap(dur, fps))
        if c.get("camera"):  # as the timeline gives it, with its windows as [x, y, width, height] of its picture
            cam = c["camera"]
            v1[-1]["metadata"].setdefault("framx", {})["camera"] = {
                **{key: cam[key] for key in (*timeline.CAMERA_KEYS, "picture") if key in cam},
                "windows": [[w[0], w[1], w[2] - w[0], w[3] - w[1]] for w in cam["windows"]]}
        if c.get("j_cut") or c.get("l_cut"):
            split_meta = {key: c[key] for key in ("j_cut", "l_cut") if c.get(key)}
            v1[-1]["metadata"].setdefault("framx", {}).update(split_meta)
            if a1[-1]["OTIO_SCHEMA"] == "Clip.1":
                a1[-1]["metadata"].setdefault("framx", {}).update(split_meta)
        if c.get("mute_at"):
            v1[-1]["metadata"].setdefault("framx", {})["mute_at"] = c["mute_at"]
        if c.get("link"):
            v1[-1]["metadata"].setdefault("framx", {})["link"] = _link_meta(c["link"])
        if c.get("title"):
            markers.append(_marker(" / ".join(c["title"]), frame(it["at"]), dur, fps))
        if c.get("motion"):
            v1[-1]["metadata"].setdefault("framx", {}).update({k: c[k] for k in ("motion", "title", "background")})
        raw_c = raw_video[k] if len(raw_video) == len(items) and isinstance(raw_video[k], dict) else None
        if raw_c:
            if isinstance(raw_c.get("story"), str) and raw_c["story"].strip():
                v1[-1]["metadata"].setdefault("framx", {})["story"] = raw_c["story"].strip()
            if raw_c.get("alternative") is not None:
                alt = timeline.alternative_info(raw_c, base_n, k, probed=alt_probed)
                v1[-1]["metadata"].setdefault("framx", {})["alternative"] = {
                    "label": alt["label"],
                    "kind": alt["kind"],
                    "source": alt["source"],
                    "duration": alt["duration"],
                    "fits": alt["fits"],
                    "shortfall": alt["shortfall"],
                    "story": alt["story"],
                }
    tracks = [_track("V1", "Video", v1)]
    for k, o in enumerate(n["overlays"]):
        first, end = (min(f, n["frames"]) for f in timeline.overlay_frames(o, fps))
        s, e = frame(first), frame(end)
        if e <= s:
            continue
        if o["kind"] == "text":
            markers.append(_marker(o["text"] or "text", s, e - s, fps))
            continue
        if o["kind"] == "waveform":
            continue
        meta = {"box": o["box"], "opacity": o["opacity"]}
        if o.get("blend", "normal") != "normal":
            meta["blend"] = o["blend"]
        meta.update({key: o[key] for key in ("move", "above_captions", "loop", "speed", "mute_at") if key in o})
        if o.get("link"):
            meta["link"] = _link_meta(o["link"])
        clips = []
        for f0, f1 in passes(o, first, end, files, fps):
            clip = _clip(Path(o["path"]).name, o["path"], 0 if o["still"] else files.grid(o["path"], Fraction(str(o["in"]))),
                         frame(f1 - f0), fps, files, Fraction(str(o.get("speed", 1))))
            clip["metadata"]["framx"] = dict(meta)
            clips.append(clip)
        tracks.append(_track(f"V{len(tracks) + 1}", "Video", ([_gap(s, fps)] if s else []) + clips))
    tracks.append(_track("A1", "Audio", a1))
    audio_num = 2
    for a, level in zip(n["audio"], levels):
        if a.get("lost"):
            continue
        f = files(a["source"])
        s, e, speed = Fraction(str(a["start"])), Fraction(str(a["end"])), Fraction(str(a["speed"]))
        src_dur = Fraction(str(f["duration"])) if "duration" in f else f["length"]
        have = (src_dur - Fraction(str(a["in"]))) / speed
        if have <= 0:
            continue
        label = f"{Path(a['source']).name} ({level:+.1f} dB)" if level else Path(a["source"]).name
        children, t = ([_gap(s, fps)] if s else []), s
        pin_meta = {"pin": _pin_meta(a), "anchor": a["anchor"]} if a.get("anchor") else None
        while t < e:
            dur = min(e, t + have) - t
            if dur <= 0:
                break
            clip = _clip(label, a["source"], Fraction(str(a["in"])), dur, fps, files, speed)
            clip["metadata"]["framx"] = {"level_db": level, "role": a["role"], "fade_in": a["fade_in"], "fade_out": a["fade_out"],
                                         **{k: a[k] for k in ("mute_at",) if k in a}, **(pin_meta or {})}
            children.append(clip)
            t += have
            if not a["loop"]:
                break
        track = _track(f"A{audio_num}", "Audio", children)
        if pin_meta:
            track["metadata"]["framx"] = dict(pin_meta)
        tracks.append(track)
        audio_num += 1
    stack = _item("Stack.1", "tracks", None, children=tracks)
    stack["markers"] = markers
    framx_meta: dict = {"size": n["size"], "fps": n["fps"]}
    if isinstance((req or {}).get("story"), list):
        beats = [s.strip() for s in req["story"] if isinstance(s, str) and s.strip()]
        if beats:
            framx_meta["story"] = beats
    return {"OTIO_SCHEMA": "Timeline.1", "name": name, "global_start_time": _rt(0, fps), "tracks": stack,
            "metadata": {"framx": framx_meta}}
