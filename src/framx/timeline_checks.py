"""What a timeline gets wrong or leaves open that can be told without watching the movie."""
import json
import math
import re
import subprocess
from fractions import Fraction
from pathlib import Path

import numpy as np

from . import captioning, edit, index, sound, spoken_words, timeline
from .checks import finding
from .media import SR, ffmpeg


def lost_cues(n: dict) -> list[dict]:
    """Pinned audio cues whose source moment is no longer in the cut or could not be placed."""
    out = []
    for k, a in enumerate(n["audio"], 1):
        if not a.get("lost"):
            continue
        anchor = a.get("anchor") or {}
        src = Path(anchor.get("source") or a["source"]).name
        at_src = anchor.get("at")
        why = anchor.get("reason") or f"{src} at {at_src:g} s does not play in any clip"
        detail = (f"{Path(a['source']).name} is muted because {why}: re-pin it to a moment that stays in the cut, "
                  'remove the track, or replace "pin" with "start"')
        out.append(finding("Sound cue lost its moment", detail, kind="cue_lost", track=f"audio {k}"))
    return out


def timeline_findings(n: dict, speech: list | None = None, captioned: tuple | None = None, placed: bool = True) -> list[dict]:
    """What a timeline gets wrong that can be told without watching it: cut edges that clip a word, a few frames of
    another shot at a clip's edge, lines in another language without subtitles, music joined between bar lines or
    inside a sung line, lost pinned cues, and, unless `placed` is False (a file rendered before framx placed captions
    this way), captions placed where a phone app draws its own text and buttons and text that covers the captions."""
    speech = spoken_words.speech_of(n) if speech is None else speech

    def silent(name, t):
        kind, i = spoken_words.played_by(name)
        return any(x <= t <= y for x, y in n[kind][i].get("mute_at", ()))
    edges = [finding(f'Cut interrupts “{word["w"]}”', detail, at + (t - a) / speed, kind="clipped_word", track=name, word=word["w"])
             for (first, last, _, a, _, at, speed), t, word, detail in _clipped(spoken_words.played_through(speech, n), 1 / timeline.rate(n))
             if not silent(name := first if t == a else last, t)]
    own = n.get("caption_file") or {}
    found = edges + flashes(n) + unsubtitled(speech, n["subtitles"] + (own.get("captions") or []) + (own.get("other") or [])) \
        + unspoken(n, speech) + off_the_bar(n) + lost_cues(n)
    if placed:
        found += caption_place(n, *(captioned or captioning.caption_cues(n, speech)))
    return found


FAINT, SILENT = 20, -50  # dB: nobody misses a piece of a word this far under the speech around it, or as quiet as this


def _clipped(runs: list, frame: float) -> list[tuple]:
    """The edges of the runs of speech that take away an audible piece of a word, as (run, time, word, detail). Whisper
    often starts a word in the pause before it, and about half of the cuts in the pauses of real talks fell inside such
    a word. So the piece is measured, up to where the next run goes on in the same recording."""
    def joined(p, q):
        return p[2].source == q[2].source and p[4] <= q[3] and abs(p[5] + (p[4] - p[3]) / p[6] - q[5]) <= frame
    edges, pieces = [], {}
    for k, run in enumerate(runs):
        idx, a, b = run[2:5]
        for t, word, detail in edit.clipped_edges(idx, a, b):
            lo, hi = (word["on"], a) if t == a else (b, word["off"])
            if t == a and k and joined(runs[k - 1], run):
                lo = max(lo, runs[k - 1][4])
            elif t == b and k + 1 < len(runs) and joined(run, runs[k + 1]):
                hi = min(hi, runs[k + 1][3])
            if hi - lo > .02:
                edges.append(((run, t, word, detail), idx.source, (lo, hi)))
                pieces.setdefault(idx.source, []).append((lo, hi))
    heard = {source: _heard(source, cut) for source, cut in pieces.items()}
    return [edge for edge, source, piece in edges if piece in heard[source]]


def _heard(source: str, pieces: list) -> set:
    """Which of these (start, end) pieces of a file sound. All of them, when its sound cannot be read."""
    out = set()
    for first, last in edit.union([[max(0, a - 10), b + 10] for a, b in pieces], gap=30):
        try:
            db = index.energy_db(sound.decode(source, first, last - first, rate=SR, channels=1)[:, 0])
        except RuntimeError:
            return set(pieces)
        at = lambda t: max(0, round((t - first) / index.HOP))
        for a, b in pieces:
            level = db[at(a):max(at(a) + 1, at(b) - 1)]
            if first <= a <= last and len(level) and level.max() > max(np.percentile(db[at(a - 10):at(b + 10)], 85) - FAINT, SILENT):
                out.add((a, b))
    return out


FLASH = 0.2  # seconds: a piece of another shot shorter than this flashes by; a longer one reads as a quick cut
CUT = 0.1  # ffmpeg's scene score from which a shot change is a cut (hard_cut)


def hard_cut(path: str, t: float) -> bool:
    """Whether a file's picture changes at once at t, as at a cut: ffmpeg's scene score on the frame nearest t is CUT
    or more. At the cuts that flashed in real clips it was 0.23 to 1; where an index found a shot change in fast
    movement within one shot (arms swept across a crowd), about 0.05."""
    start = max(0.0, t - 0.1)
    log = subprocess.run([ffmpeg(), "-v", "error", "-ss", f"{start:.3f}", "-t", "0.2", "-i", path, "-vf",
                          "select='gte(scene,0)',metadata=print:file=-", "-an", "-f", "null", "-"],
                         capture_output=True, text=True).stdout
    scores = [(abs(start + float(p) - t), float(s)) for p, s in re.findall(r"pts_time:([0-9.]+)\s+lavfi\.scene_score=([0-9.]+)", log)]
    return bool(scores) and min(scores)[1] >= CUT


def flashes(n: dict) -> list[dict]:
    """Clips whose in or out point sits a few frames from a cut in their file, so those frames of the shot before (or
    after) flash by between the clip before and the clip's own shot: in the agent benchmark, a clip that started 0.1 s
    before a talk cut from a wide shot to a close-up flashed three frames of the wide shot. The shot changes come from
    the file's index, each confirmed as a cut in the picture. An edge the picture plays straight through
    (timeline.seamless) or a transition blends is left alone."""
    fps, through, indexes, out = float(timeline.rate(n)), timeline.seamless(n), {}, []
    for j, (c, (a, b)) in enumerate(zip(n["video"], timeline.times(n))):
        if c["kind"] != "clip":
            continue
        if c["source"] not in indexes:
            indexes[c["source"]] = edit.index_of(c["source"])
        idx = indexes[c["source"]]
        changes = [sh["s"] for sh in idx.shots if c["in"] < sh["s"] < c["out"]] if idx else []
        if not changes:
            continue
        f = idx.meta.get("fps") or fps
        nxt = n["video"][j + 1] if j + 1 < len(n["video"]) else None
        hidden = (j in through or bool(c["transition"]), j + 1 in through or bool(nxt and nxt["transition"]))
        for key, change, kept in (("in", changes[0], changes[0] - c["in"]), ("out", changes[-1], c["out"] - changes[-1])):
            head = (key == "in") != c["reverse"]  # where it plays: at the clip's start or at its end
            # the render drops the file's frames before "in", so the piece plays from the first frame after it (the
            # index gives times to the millisecond)
            first = kept - math.floor((kept + 0.001) * f) / f if key == "in" else 0.0
            frames = round(kept / c["speed"] * fps) - round(first / c["speed"] * fps)
            if hidden[0 if head else 1] or frames < 1 or kept / c["speed"] >= FLASH or not hard_cut(c["source"], change):
                continue
            at = a if head else b - kept / c["speed"]
            where, way = ("before", "earlier") if key == "in" else ("after", "later")
            out.append(finding("A few frames of another shot flash by",
                               f'"{key}" {c[key]:.2f} s is {kept:.2f} s {where} {Path(c["source"]).name} cuts to another shot '
                               f"at {change:.2f} s, so {frames} frame{'' if frames == 1 else 's'} of the shot {where} "
                               f"{'flashes' if frames == 1 else 'flash'} by: "
                               f'set "{key}" to {change:.2f}, on the shot change, or {way}, so that shot plays long enough '
                               "to be seen", at, at + kept / c["speed"], kind="flash", track=f"video clip {j + 1}"))
    return out


def unspoken(n: dict, speech: list) -> list[dict]:
    """The caption_file's Caption lines whose words are mostly not spoken within 0.6 s of them: a line written from
    other words or times, or left where it was after the edit around it changed. Only lines over speech with a
    transcript are judged; check_video compares the others with what it hears."""
    own = n.get("caption_file") or {}
    played = spoken_words.played_words(n, speech) if own.get("captions") else []
    if not played:
        return []
    from .capcheck import tokens  # capcheck imports this module
    said = [(s, e, set(tokens(w["w"]))) for s, e, w, _ in played]
    known = [(at, at + (b - a) / sp) for _, _, i, a, b, at, sp in spoken_words.played_through(speech, n)  # spans whose transcript has
             if any(w["s"] < b and w["e"] > a for w in i.words)]  # words there (not b-roll indexed without speech)
    out = []
    for s, e, text in own["captions"]:
        if not any(ks < e and ke > s for ks, ke in known):
            continue
        words = tokens(text)
        near = {t for ws, we, got in said if ws < e + 0.6 and we > s - 0.6 for t in got}
        missing = [t for t in words if t not in near]
        if 2 * len(missing) > len(words):
            line = " / ".join(text.splitlines())
            out.append(finding(f"Caption “{line[:40]}” is not what is said",
                               f'wrong caption words: {Path(own["path"]).name} has the Caption line "{line}" at {s:.2f}-{e:.2f} '
                               f"s, but {len(missing)} of its {len(words)} words are not spoken within 0.6 s of it: write it "
                               "again from the word times in the .words.json that render and dry_run write next to the video",
                               s, e, kind="caption_words", line=line))
    return out


def caption_place(n: dict, cues: list, look: dict) -> list[dict]:
    """Captions that caption_style placed under a phone app's own text and buttons (the bottom quarter and right
    edge of a 9:16 frame), captions over text that is already in the picture, and text overlays and waveforms that cover
    the captions while they are up."""
    w, h = n["size"]
    spans = sorted([(s, e) for s, e, _ in cues] + [(s, e) for s, e, _ in n["subtitles"]])
    if not spans:
        return []
    out = []
    if captioning.feed(w, h) and (look["bottom"] > 0.74 or look["right"] < 0.12 * w - 1):
        low = look["bottom"] > 0.74
        out.append(finding("Captions sit under the app's buttons",
                           f"caption_style {'position' if low else 'area'} puts the captions "
                           f"{'in the bottom quarter' if low else 'at the right edge'} of the 9:16 frame, where TikTok, "
                           "Reels and Shorts draw the account, description and buttons: give "
                           + ('"position": null for framx\'s placement (null also clears one the user\'s profile keeps), '
                              "or 0.73 or less" if low else '"area": null, or keep its right edge at 0.88 or less'),
                           spans[0][0], spans[-1][1], kind="caption_under_buttons", track="captions"))
    if over := [(s, e) for s, e, bottom in n.get("caption_places") or [] if bottom is None]:
        out.append(finding("Captions cover text in the picture",
                           "they lie over text that is already in the picture at "
                           + ", ".join(f"{s:.1f}-{e:.1f} s" for s, e in over[:4]) + ", …" * (len(over) > 4) + ": "
                           + ('leave out caption_style position, or give null, and framx puts them clear of it'
                              if (n["caption_style"] or {}).get("position") else
                              'framx found no clear place. "caption_safe": true on the shot makes room'),
                           over[0][0], over[-1][1], kind="covers_captions", track="captions", by="picture"))
    top, usual = captioning.caption_box(n, look, captioning.rows_high(n, look, cues))
    box, high = captioning.caption_box(n, look, look["rows"]), usual - top
    unit = min(w, h)
    for k, o in enumerate(n["overlays"], 1):
        if o["kind"] == "waveform":
            top, bottom = o["box"][1], o["box"][1] + o["box"][3]
        elif o["kind"] == "text":
            half = unit * o["size"] * 0.6 * len(o["text"].splitlines() or [""]) / h
            top, bottom = captioning.text_y(o, n, box) - half, captioning.text_y(o, n, box) + half
        else:
            continue
        hit = [(max(s, o["start"]), min(e, o["end"]), low) for s, e in spans if s < o["end"] and e > o["start"]
               and top < (low := captioning.caption_bottom(n, usual, s, e)) and bottom > low - high]
        if not hit:
            continue
        where = (f"sits across the captions, which span {hit[0][2] - high:.2f} to {hit[0][2]:.2f} of the frame's height, at "
                 f"{hit[0][0]:.1f}-{hit[-1][1]:.1f} s: move ")
        if o["kind"] == "waveform":
            out.append(finding("Waveform covers the captions", f"the waveform, overlay {k}, {where}its box clear of them",
                               hit[0][0], hit[-1][1], kind="covers_captions", by="waveform"))
        else:
            out.append(finding("Text covers the captions",
                               f"text overlay {k} (“{o['text'][:40]}”) {where}it with "
                               '"position": "top", "bottom" or [x, y] clear of them, or move the captions with caption_style '
                               "position", hit[0][0], hit[-1][1], kind="covers_captions", by="text"))
    return out


def problems(n: dict, speech: list | None = None, captioned: tuple | None = None) -> list[str]:
    return [issue["detail"] for issue in timeline_findings(n, speech, captioned)]


def taste(n: dict) -> dict:
    """The choices of a timeline that carry over to the next video: how captions look, whether crops follow
    their subject, how the music sits (comes up between the voices, fades out), beat snapping, and how the whole
    sounds, opens and closes."""
    crops = [c for c in n["video"] if c["kind"] == "clip" and c["fit"] == "crop" and not c.get("camera")]
    music = [a for a in n["audio"] if a["role"] == "music"]
    return {"caption_style": n.get("caption_style"),
            "reframe": ("follow" if any(c["focus"] == "follow" for c in crops) else "still") if crops else None,
            "duck": bool(music[0]["duck"]) if music else None,
            "music_fade": music[0]["fade_out"] if music else None,
            "snap": n["snap"]["to"] if n.get("snap") else None,
            "loudness": n["loudness"] or False, "voice_clean": bool(n.get("voice_clean")),
            "fade_in": n["fade_in"], "fade_out": n["fade_out"]}


def unsubtitled(speech: list, subtitles: list) -> list[dict]:
    """Lines in another language that play with no subtitle over them: captions leave them out."""
    out = []
    for what, i, a, b, at, speed in speech:
        for s in i.sentences:
            if s.get("lang") and s["s"] < b and s["e"] > a:
                t0, t1 = at + (max(s["s"], a) - a) / speed, at + (min(s["e"], b) - a) / speed
                if t1 - t0 >= 0.5 and not any(x[0] < t1 and x[1] > t0 for x in subtitles):
                    lang = edit.language(s["lang"])
                    out.append(finding(f"{lang} speech needs a subtitle",
                                       f"{lang} speech at {t0:.2f}-{t1:.2f} s has no subtitle "
                                       f"(\"{s['text'][:60]}\"): add one to the timeline's subtitles, in English", t0, t1,
                                       kind="missing_subtitle", track=what, language=s["lang"]))
    return out


def off_the_bar(n: dict) -> list[dict]:
    """Music that starts or stops between bar lines without a fade: a join in the middle of a bar is heard."""
    from . import sound
    out = []
    for k, a in enumerate(n["audio"], 1):
        if a["role"] != "music" or not timeline.keeps_audio_timing(a.get("filters")):
            continue
        try:
            m = sound.music(a["source"])
        except (OSError, RuntimeError, ValueError):
            continue
        bars = np.array(m["bars"])
        if len(bars) < 2:
            continue
        gap = float(np.median(np.diff(bars))) / (m["meter"] or 4)
        off = lambda t: float(np.min(np.abs(bars - t)))
        span = (a["end"] - a["start"]) * a["speed"]
        cycle = m["duration"] - a["in"]
        if a["loop"] and cycle > 0 and span > cycle:
            rem = span % cycle
            stop = m["duration"] if rem < 1e-6 else a["in"] + rem
        else:
            stop = a["in"] + span
        if a["in"] > 0.5 and a["fade_in"] < 0.3 and off(a["in"]) > max(0.06, 0.15 * gap):
            near = float(bars[np.argmin(np.abs(bars - a["in"]))])
            out.append(finding("Music starts between bars",
                               f"enters the song at {a['in']:.2f} s, between bar lines (nearest bar {near:.2f} s): "
                               "start on a bar, or fade in", a["start"], kind="music_off_bar", track=f"audio {k}", edge="start"))
        natural = (m["last_sound"] or m["duration"]) - stop < 0.5
        sung = edit.index_of(a["source"])  # a song with words: a join inside a sung phrase is heard however it sits on the bar
        if sung and sung.words:
            ws = sung.words
            def breath(t):  # between two sung words with a pause of a quarter second or more
                k = next((k for k, x in enumerate(ws) if x["s"] > t), len(ws))
                prev, nxt = (ws[k - 1] if k else None), (ws[k] if k < len(ws) else None)
                return not (prev and prev["e"] > t) and (not prev or not nxt or nxt["s"] - prev["e"] >= 0.25)
            for t, which in ((a["in"], "enters"), (stop, "leaves")):
                if (t > 0.5 if which == "enters" else not natural) and not breath(t):
                    good = [float(b) for b in bars if abs(b - t) <= 4 and breath(b)]
                    near = min(good, key=lambda b: abs(b - t)) if good else None
                    said = " ".join(x["w"] for x in ws if t - 2 < x["s"] < t + 2)[:60]
                    detail = (f"{which} the song at {t:.2f} s in the middle of a sung phrase (\"{said}\")"
                              + (f": the nearest bar line in a breath is {near:.2f} s" if near is not None else
                                 ": join in a breath between phrases"))
                    out.append(finding("Music cuts into a sung phrase", detail, a["start"] if which == "enters" else a["end"],
                                       kind="music_mid_phrase", track=f"audio {k}"))
        if not natural and a["fade_out"] < 0.3 and off(stop) > max(0.06, 0.15 * gap):
            near = float(bars[np.argmin(np.abs(bars - stop))])
            out.append(finding("Music ends between bars",
                               f"leaves the song at {stop:.2f} s, between bar lines (nearest bar {near:.2f} s): "
                               "end on a bar, or fade out", a["end"], kind="music_off_bar", track=f"audio {k}", edge="end"))
    return out


def audition_speech_warning(before: dict, k: int) -> str | None:
    """Warn when auditioning an unmuted clip that plays indexed speech, since the alternative's sound replaces it."""
    c = before["video"][k]
    if c["kind"] != "clip" or c["mute"] or c["reverse"]:
        return None
    idx = edit.index_of(c["source"])
    if not idx or not idx.words:
        return None
    s, e = timeline.times(before)[k]
    a, b = c["in"], c["out"]
    prev = before["video"][k - 1] if k > 0 else None
    nxt = before["video"][k + 1] if k + 1 < len(before["video"]) else None
    if j := c.get("j_cut"):
        a, s = round(max(0.0, a - j), 6), s - j
    elif prev and (lp := prev.get("l_cut")):
        a, s = round(a + lp, 6), s + lp
    if l := c.get("l_cut"):
        b, e = round(b + l, 6), e + l
    elif nxt and (jn := nxt.get("j_cut")):
        b, e = round(b - jn, 6), e - jn
    words = [w for w in idx.words if w["s"] < b and w["e"] > a]
    if not words:
        return None
    spoken = edit.join(w["w"] for w in words)
    snippet = spoken[:60] + ("..." if len(spoken) > 60 else "")
    speed_part = f', "speed": {c["speed"]:g}' if c["speed"] != 1 else ""
    return (
        f'video clip {k + 1} plays speech ("{snippet}") and is not muted, so the alternative\'s sound replaces the '
        f"spoken line in this audition. To keep the spoken line under the alternative picture, add an audio track with "
        f'"source": {json.dumps(c["source"])}, "start": {round(s, 3):g}, "in": {round(a, 3):g}, '
        f'"end": {round(e, 3):g}{speed_part}, "role": "voice" and set "mute": true on video clip {k + 1}.'
    )


def audition_lines(aud: dict) -> list[str]:
    k1 = aud["clip"]
    nw = aud["neighbour_window"]
    fps = Fraction(aud["fps"])
    pinned_top = aud.get("pinned_top") or {}
    pin_note = ""
    if pinned_top:
        kv = ", ".join(f'{json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}' for k, v in pinned_top.items())
        pin_note = f" and set {kv} on the timeline"
    lines = [
        f"Auditioning video clip {k1}: playing its alternative ({aud['alternative']}) in place of {aud['original']}. "
        f"Neighbour preview window: preview_frames [{nw[0]}, {nw[1]}] ({float(nw[0] / fps):.2f}-{float(nw[1] / fps):.2f} s).",
        f'To keep this take, replace video clip {k1} (and remove "audition"{pin_note}) with: '
        f"{json.dumps(aud['keep_clip'], ensure_ascii=False)}",
    ]
    if aud.get("speech_warning"):
        lines.append(aud["speech_warning"])
    for note in aud.get("dropped_splits") or []:
        lines.append(note)
    if aud.get("moved_cuts"):
        lines.append(
            f"snap moved {len(aud['moved_cuts'])} cut{'s' if len(aud['moved_cuts']) != 1 else ''} "
            f"for this audition: {'; '.join(aud['moved_cuts'])}"
        )
    if aud.get("audio_changes"):
        lines.append(f"audio placement changed with snap: {'; '.join(aud['audio_changes'])}")
    return lines


# Conservative SigLIP2 cosine threshold for flagging repeated timeline footage from cached keyframes:
# moments.SAME_PICTURE is 0.92 for grouping similar search candidates; 0.94 avoids false flags across
# distinct angles of the same scene while catching near-duplicate takes and repeated framing.
REPEAT_VISUAL_COSINE = 0.94


def _shots_in_range(idx, start: float, end: float) -> list[dict]:
    if not idx or not idx.shots:
        return []
    return [sh for sh in idx.shots if sh["s"] < end - 1e-3 and sh["e"] > start + 1e-3]


def story_notes(req: dict | None, n: dict, *, audition_clip: int | None = None) -> list[str]:
    """Story outline coverage, advancing beat cuts, repeated footage and alternative summaries.
    Returns nothing unless the timeline uses story, alternative or audition (strictly additive)."""
    if not timeline.uses_story(req):
        return []
    raw_video = req.get("video") or []
    video = n["video"]
    if len(raw_video) != len(video):
        return []

    fps = timeline.rate(n)
    lines: list[str] = []
    indexes: dict[str, edit.Index | None] = {}
    motions: dict[str, dict | None] = {}
    visuals: dict[str, tuple[np.ndarray, dict] | None] = {}

    def get_index(src: str):
        if src not in indexes:
            indexes[src] = edit.index_of(src)
        return indexes[src]

    def get_motion(src: str):
        if src not in motions:
            idx = get_index(src)
            if idx is None:
                motions[src] = None
            else:
                from . import motion
                motions[src] = motion._load(idx.dir / "motion.json")
        return motions[src]

    def get_visual(src: str):
        if src not in visuals:
            idx = get_index(src)
            if idx is None:
                visuals[src] = None
            else:
                from . import visual
                visuals[src] = visual._load(idx.dir)
        return visuals[src]

    # 1. Story outline, beat coverage, outside-outline labels and advancing beat cuts.
    raw_outline = [b.strip() for b in req["story"] if isinstance(b, str) and b.strip()] if isinstance(req.get("story"), list) else []
    clip_stories = [
        c["story"].strip() if isinstance(c, dict) and isinstance(c.get("story"), str) and c["story"].strip() else None
        for c in raw_video
    ]
    if raw_outline:
        positions: dict[str, list[int]] = {}
        for idx_b, beat in enumerate(raw_outline):
            positions.setdefault(beat.casefold(), []).append(idx_b)
        beat_parts = []
        missing_beats = []
        for beat in raw_outline:
            key = beat.casefold()
            covered = [k + 1 for k, s in enumerate(clip_stories) if s and s.casefold() == key]
            if not covered:
                beat_parts.append(f'"{beat}" (no clip)')
                missing_beats.append(beat)
            elif len(covered) == 1:
                beat_parts.append(f'"{beat}" (clip {covered[0]})')
            else:
                beat_parts.append(f'"{beat}" (clips {", ".join(map(str, covered))})')
        lines.append("story outline: " + "; ".join(beat_parts))
        if missing_beats:
            shown = ", ".join(f'"{b}"' for b in missing_beats)
            verb = "no clip covers this beat" if len(missing_beats) == 1 else "no clips cover these beats"
            lines.append(f"story missing beats: {shown} ({verb})")
        outside = [(k + 1, s) for k, s in enumerate(clip_stories) if s and s.casefold() not in positions]
        if outside:
            lines.append("story labels outside outline: " + "; ".join(f'clip {k} ("{s}")' for k, s in outside))

        def motion_clue(clip_idx: int, cut_t: float) -> str | None:
            c = video[clip_idx]
            if c["kind"] != "clip":
                return None
            m = get_motion(c["source"])
            if not m or not m.get("peaks"):
                return None
            c_start = float(c["start"] / fps)
            hits = []
            for p in m["peaks"]:
                pt = p.get("t")
                if pt is not None and c["in"] - 1e-6 <= pt <= c["out"] + 1e-6:
                    out_t = c_start + ((c["out"] - pt) if c["reverse"] else (pt - c["in"])) / c["speed"]
                    delta = out_t - cut_t
                    hits.append((abs(delta), float(p.get("a", 0.0)), out_t, delta))
            if not hits:
                return None
            near = [h for h in hits if h[0] <= 2.0]
            _, _, out_t, delta = max(near or hits, key=lambda h: h[1])
            if delta < -0.005:
                when = f"{abs(delta):.2f} s before cut"
            elif delta > 0.005:
                when = f"{abs(delta):.2f} s after cut"
            else:
                when = "at cut"
            return f"clip {clip_idx + 1} action peak at {out_t:.2f} s, {when}"

        for k in range(len(video) - 1):
            sa, sb = clip_stories[k], clip_stories[k + 1]
            if not (sa and sb) or sa.casefold() == sb.casefold():
                continue
            pa_list, pb_list = positions.get(sa.casefold()), positions.get(sb.casefold())
            if not (pa_list and pb_list) or not any(pb > pa for pa in pa_list for pb in pb_list):
                continue
            nxt = video[k + 1]
            cut_f = nxt["start"] + (nxt["transition"]["frames"] / 2 if nxt["transition"] else 0)
            cut_t = float(cut_f / fps)
            clues = [c for c in (motion_clue(k, cut_t), motion_clue(k + 1, cut_t)) if c]
            clue_part = f" ({'; '.join(clues)})" if clues else ""
            lines.append(
                f'story beat cut: clips {k + 1}->{k + 2} ("{sa}" -> "{sb}") at {cut_t:.2f} s{clue_part}; '
                "check action and consequence with frames"
            )
    elif any(clip_stories):
        labelled = [f'clip {k + 1} ("{s}")' for k, s in enumerate(clip_stories) if s]
        lines.append("story labels: " + "; ".join(labelled))

    # 2. Repeated footage: (a) overlapping source ranges, (b) same index shot (non-adjacent), (c) cached SigLIP keyframes.
    clip_shots: list[list[dict]] = []
    clip_vis: list[tuple[np.ndarray, list[float]] | None] = []
    for c in video:
        if c["kind"] != "clip":
            clip_shots.append([])
            clip_vis.append(None)
            continue
        idx = get_index(c["source"])
        clip_shots.append(_shots_in_range(idx, c["in"], c["out"]))
        vis = get_visual(c["source"])
        if vis is not None:
            vecs, rec = vis
            rows, times = [], []
            for row_i, (_, t) in enumerate(rec.get("keyframes") or ()):
                if c["in"] - 1e-6 <= t <= c["out"] + 1e-6:
                    rows.append(row_i)
                    times.append(float(t))
            if rows:
                sub = vecs[rows].astype(np.float32)
                norms = np.linalg.norm(sub, axis=1, keepdims=True)
                ok = (norms[:, 0] > 1e-6)
                if np.any(ok):
                    sub = sub[ok] / norms[ok]
                    times = [t for t, keep in zip(times, ok) if keep]
                    clip_vis.append((sub, times))
                else:
                    clip_vis.append(None)
            else:
                clip_vis.append(None)
        else:
            clip_vis.append(None)

    seamless_set = timeline.seamless(n)
    for i in range(len(video)):
        ci = video[i]
        for j in range(i + 1, len(video)):
            cj = video[j]
            if ci["kind"] == cj["kind"] and ci["kind"] in ("clip", "sequence") and ci["source"] == cj["source"]:
                ov_a, ov_b = max(ci["in"], cj["in"]), min(ci["out"], cj["out"])
                if ov_b - ov_a > 1e-3:
                    lines.append(
                        f"repeated footage: clips {i + 1} and {j + 1} overlap in {Path(ci['source']).name} "
                        f"({ov_a:.2f}-{ov_b:.2f} s)"
                    )
                    continue
            if j > i + 1 and ci["kind"] == cj["kind"] == "clip" and ci["source"] == cj["source"]:
                j_ids = {sh["i"] for sh in clip_shots[j]}
                shared = next((sh for sh in clip_shots[i] if sh["i"] in j_ids), None)
                if shared is not None:
                    lines.append(
                        f"repeated footage: clips {i + 1} and {j + 1} both come from shot {shared['i']} of "
                        f"{Path(ci['source']).name} ({shared['s']:.2f}-{shared['e']:.2f} s)"
                    )
                    continue
            if ci["kind"] == cj["kind"] == "clip" and clip_vis[i] is not None and clip_vis[j] is not None:
                j_ids = {sh["i"] for sh in clip_shots[j]}
                same_adj_shot = (
                    j == i + 1 and ci["source"] == cj["source"]
                    and (j in seamless_set or any(sh["i"] in j_ids for sh in clip_shots[i]))
                )
                if not same_adj_shot:
                    vi, ti = clip_vis[i]
                    vj, tj = clip_vis[j]
                    sims = vi @ vj.T
                    best = int(np.argmax(sims))
                    bi, bj = divmod(best, sims.shape[1])
                    score = float(sims[bi, bj])
                    if score >= REPEAT_VISUAL_COSINE:
                        lines.append(
                            f"repeated footage: clips {i + 1} and {j + 1} have very similar keyframes "
                            f"(SigLIP cosine {score:.2f}, {Path(ci['source']).name} at {ti[bi]:.2f} s and "
                            f"{Path(cj['source']).name} at {tj[bj]:.2f} s)"
                        )

    # 3. Alternatives: fit/shortfall/handles and neighbour preview window.
    probed: dict = {}
    for k, raw_c in enumerate(raw_video):
        if k == audition_clip or not isinstance(raw_c, dict) or raw_c.get("alternative") is None:
            continue
        info = timeline.alternative_info(raw_c, n, k, probed=probed)
        nw, ns = info["neighbour_frames"], info["neighbour_s"]
        blur_note = ", includes following blurred title" if info["blur_after"] else ""
        preview_part = f"neighbour preview preview_frames: [{nw[0]}, {nw[1]}] ({ns[0]:.2f}-{ns[1]:.2f} s{blur_note})"
        if info["missing"]:
            status = "source file missing"
        elif info["fits"]:
            status = f"fits {info['slot_duration']:.2f} s slot"
        elif info.get("reason"):
            status = info["reason"]
        elif info["shortfall"] and info["shortfall"] > 0:
            h = info["handles"]
            speed = info.get("speed") or 1.0
            need_part = f"; needs {info['shortfall'] * speed:.2f} s more source at {speed:g}x" if speed != 1.0 else ""
            handle_part = f"; source handles: {h[0]:.2f} s before in, {h[1]:.2f} s after out" if h is not None else ""
            dur_part = f"{info['duration']:.2f} s" if info["duration"] is not None else "unknown length"
            status = f"short by {info['shortfall']:.2f} s for {info['slot_duration']:.2f} s slot ({dur_part}{need_part}{handle_part})"
        else:
            status = f"out of range for {info['slot_duration']:.2f} s slot"
        lines.append(f"video clip {k + 1} alternative ({info['label']}): {status}; {preview_part}")
    return lines
