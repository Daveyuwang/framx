"""What the sound of a finished video shows: distortion, dead air, a cut into a sound, its level and its beats, and whether
it is still the sound of its sources."""
import math
from fractions import Fraction
from pathlib import Path

import numpy as np

from . import timeline
from .checks import finding
from .media import check_cancel, probe
from .timeline import keeps_audio_timing

CLIPPED = 20    # stretches of three or more samples at full scale: more than this and the sound is distorted
DEAD = 2.0      # seconds of digital silence inside a video that make dead air
DROP = 30       # dB the sound falls within 10 ms where a cut stops it; sound fades slower on its own
FADED = 12      # dB below the loudest 5 ms of the half second before: a cut there stops a fading tail or a pause
RISEN = 6       # dB above the quietest 10 ms just before: a sound (a word, a breath) starts before the cut
SILENT = -90    # dB: below the least step of 16-bit sound, digital silence, as at a join


def envelope(x: np.ndarray) -> np.ndarray:
    """The level of decoded sound (as sound.decode gives it) every 5 ms, in dB over all its channels."""
    from . import sound
    hop = int(0.005 * sound.RATE)
    n = len(x) // hop
    return 20 * np.log10(np.sqrt((x[:n * hop].reshape(n, hop, x.shape[1]) ** 2).mean(axis=(1, 2))) + 1e-9)


def stop_shape(env, k: int) -> tuple[float, float, float]:
    """(fall, rise, quiet) where the sound stops at 5 ms frame k: its last 20 ms (past the few ms of fade a renderer
    puts at a join) below the loudest 5 ms of the half second before, and above the quietest 10 ms of the
    185 ms before those 20 ms, whose level is `quiet`."""
    tail = float(env[max(0, k - 4):k].max())
    power = 10 ** (env[max(0, k - 41):max(0, k - 4)] / 10)
    quiet = float(10 * np.log10((power[1:] + power[:-1]).min() / 2 + 1e-18)) if len(power) > 1 else tail
    return float(env[max(0, k - 100):k].max()) - tail, tail - quiet, quiet


def stops(env: np.ndarray) -> list[tuple[float, float, float, float]]:
    """Where the sound in an envelope (as `envelope` gives it) stops abruptly: it falls DROP dB within 10 ms from within
    12 dB of the voice's median level, more than 0.1 s from either end. Each stop with stop_shape's measures, as
    (time, fall, rise, quiet). Falls that start 10 ms or less apart are one stop; any later stop is judged on its own,
    however soon it follows one that passed."""
    voiced = env[env > -45]
    level = float(np.median(voiced)) if len(voiced) else -60.0
    n = len(env)
    drops = [k for k in range(2, n - 2) if env[k - 1] > level - 12 and env[k + 1] < env[k - 1] - DROP
             and 0.1 < k * 0.005 < n * 0.005 - 0.1]
    return [(k * 0.005, *stop_shape(env, k)) for i, k in enumerate(drops) if not i or k - drops[i - 1] > 2]


def sound_problems(video: Path, rec: dict | None, cancel=None) -> list[dict]:
    """What the sound itself shows is broken: distortion from clipping, dead air nobody asked for, and, for a
    file framx did not render (whose cuts it cannot see), sound that a cut stops while it is still loud."""
    from . import sound
    if not probe(video, cancel=cancel)["audio"]:
        return []
    x = sound.decode(str(video), cancel=cancel)
    if not len(x):
        return []
    full = np.abs(x).max(axis=1) >= 0.98
    out = []
    three = full[2:] & full[1:-1] & full[:-2]  # three samples in a row at full scale
    runs = int(np.sum(three & ~np.r_[False, three[:-1]]))
    if runs > CLIPPED:
        out.append(finding("Audio is distorted",
                           f"the sound is clipped: {runs} stretches hit full scale, which is heard as distortion; render it again "
                           "with the level framx sets, or turn it down before mixing", float(np.argmax(three)) / sound.RATE,
                           kind="clipped_sound"))
    env = envelope(x)
    quiet, start, dur = env < -55, None, len(env) * 0.005
    meant = timeline.silenced(rec["timeline"]) if rec and rec.get("timeline") else []
    for i, q in enumerate([*quiet, False]):
        if q and start is None:
            start = i
        elif not q and start is not None:
            a, b = start * 0.005, i * 0.005
            if b - a - sum(max(0, min(b, y) - max(a, x)) for x, y in meant) >= DEAD and a > 0.3 and b < dur - 0.3:
                out.append(finding(f"{b - a:.1f} seconds of silence",
                                   f"dead air: the sound is silent for {b - a:.1f} s at {a:.1f}-{b:.1f} s inside the video; cut "
                                   "the gap out, or put sound under it", a, b, kind="dead_air"))
            start = None
    if not rec:
        # Without the record the cuts are unknown: find where the sound stops abruptly, and judge each stop by the
        # sound just before it. A stop on a tail that has faded, with nothing starting again, is a cut in a pause.
        # The measures are rounded away from the level that passes, so a message never gives one that passes.
        loud = []
        for t, fall, rise, low in stops(env):
            if rise > RISEN:
                after = "after digital silence" if low < SILENT else f"{math.ceil(rise)} dB above a quieter moment"
                loud.append((t, f"{after} in the 0.2 s before: a cut there clips a sound that has just started, such as "
                             f"a word or a breath; end the cut in that {'silence' if low < SILENT else 'quieter moment'}"))
            elif fall < FADED:
                loud.append((t, f"{math.floor(fall)} dB below its peak in the half second before: a cut there clips "
                             "a word or a sound before it fades; move it into a pause"))
        for t, why in loud[:6]:
            out.append(finding("Sound cut off while loud", f"the sound stops abruptly at {t:.2f} s while it is "
                               f"still loud, {why}", t, kind="clipped_word", loud=True))
    return out


def track_beats(a: dict, m: dict) -> list[float]:
    """Beat timestamps of a music track in output time, tiled when the track loops."""
    cycle = (m["duration"] - a["in"]) / a["speed"]
    if not a.get("loop") or cycle <= 0:
        beats = [a["start"] + (b - a["in"]) / a["speed"] for b in m["beats"]]
        return [b for b in beats if a["start"] <= b <= a["end"]]
    out, offset = [], 0.0
    src_beats = [b for b in m["beats"] if b >= a["in"]]
    while src_beats and a["start"] + offset <= a["end"]:
        for b in src_beats:
            t = a["start"] + offset + (b - a["in"]) / a["speed"]
            if a["start"] <= t <= a["end"]:
                out.append(t)
        offset += cycle
    return out


def sound_report(video, rec: dict | None, cancel=None) -> list[str]:
    """What the sound of a rendered video measures: loudness, peaks, silent stretches, and how its cuts sit on
    the beats of its music."""
    from . import sound
    if not probe(video, cancel=cancel)["audio"]:
        return ["sound: the video has no sound"]
    x = sound.decode(video, cancel=cancel)
    if not len(x):
        return ["sound: the video has no sound"]
    loud, peak = sound.measure(x, cancel=cancel)
    if loud is None:
        return ["sound: silent throughout"]
    lines = [f"sound: {loud:.1f} LUFS, peak {peak:.1f} dBFS" + (" (peaks this high can distort on phones)" if peak > -0.5 else "")
             + ("; platforms play back near -14 LUFS, so this will sound quiet" if loud < -20 else "")]
    hop = sound.RATE // 10
    n_hops = len(x) // hop
    env = 20 * np.log10(np.sqrt((x[:n_hops * hop].reshape(n_hops, hop, x.shape[1]) ** 2).mean(axis=(1, 2))) + 1e-9)
    quiet, gaps, start = env < -55, [], None
    for i, q in enumerate([*quiet, False]):
        if q and start is None:
            start = i
        elif not q and start is not None:
            if i - start >= 10:
                gaps.append(f"{start / 10:.1f}-{i / 10:.1f}")
            start = None
    if gaps:
        lines.append("silent for a second or more at " + ", ".join(gaps[:8]) + " s")
    n = rec and rec.get("timeline")
    per = {}
    for a in (n["audio"] if n else []):
        if a["role"] != "music" or not rec.get("joins") or not keeps_audio_timing(a.get("filters")):
            continue
        try:
            m = sound.music(a["source"], cancel=cancel)
        except (OSError, RuntimeError, ValueError):
            continue
        beats = track_beats(a, m)
        if len(beats) < 4:
            continue
        frame = 1 / float(Fraction(n["fps"]))
        off = [(j, j - min(beats, key=lambda b: abs(b - j))) for j in rec["joins"] if a["start"] <= j <= a["end"]]
        if off:
            per.setdefault(Path(a["source"]).name, []).extend((j, d, abs(d) <= frame + 1e-3) for j, d in off)
    for name, off in per.items():
        on = [j for j, d, ok in off if ok]
        lines.append(f"{len(on)} of {len(off)} cuts land on a beat of {name} (within one frame)"
                     + ("; off the beat: " + ", ".join(f"{j:.2f} s by {d:+.2f} s" for j, d, ok in off if not ok)[:400]
                        if len(on) < len(off) else "")
                     + ("; cuts in speech follow the pauses, so this matters only where a cut should follow the music"
                        if rec.get("cues") and len(on) < len(off) else ""))
    return lines


def _direct_track(n):
    """One audible cut under a muted insert, or a continuous independent soundtrack."""
    if (not .5 <= n["duration"] <= 90
            or any(n.get(k) for k in ("captions", "caption_file", "subtitles", "filters", "fade_in", "fade_out", "voice_clean"))):
        return None
    if len(n["video"]) <= 16 and all(c["kind"] in ("clip", "color") or c.get("motion") for c in n["video"]):
        if track := timeline.continuous_track(n, allow_fades=True):
            return track
    if len(n["video"]) != 1:
        return None
    clip = n["video"][0]
    if any(clip.get(k) for k in ("transition", "camera", "look", "filters", "reverse", "j_cut", "l_cut")):
        return None
    inserts = [o for o in n["overlays"] if o["kind"] != "text"]
    if (inserts and not n["audio"] and clip["kind"] == "clip" and not clip["mute"] and clip["speed"] == 1
            and all(o["kind"] == "media" and o["mute"] and not o["still"] and not o.get("filters")
                    and not o.get("loop") and not o.get("sequence") for o in inserts)):
        return clip
    return None


def _window_match(reference, movie, edges, cancel):
    """Test both channels at the supplied clock. A silent or uncertain match proves nothing."""
    scores, gains = [], []
    for a, b in zip(edges, edges[1:]):
        check_cancel(cancel)
        x, y = reference[a:b].astype(float), movie[a:b].astype(float)
        p, q = np.sum(x*x, axis=0), np.sum(y*y, axis=0)
        active = np.maximum(p, q) > (b-a)*1e-7
        if np.any(active):
            pq = p[active]*q[active]
            if not np.all(pq > 0):
                return None
            corr = np.sum(x*y, axis=0)[active] / np.sqrt(pq)
            if not np.all(corr >= .94):
                return None
            scores.append(float(corr.min()))
            gains.extend(10*np.log10(q[active]/p[active]))
    if not scores or max(gains)-min(gains) > 1.5:
        return None
    return {"windows": len(scores), "min_correlation": round(min(scores), 4),
            "gain_db": round(float(np.median(gains)), 2)}


def clip_evidence(video, n, cancel=None):
    """Read back each run of plain source audio. Do not certify a partial set of shots."""
    from . import sound
    if (not .5 <= n["duration"] <= 90 or not 1 <= len(n["video"]) <= 16
            or n["audio"] or n.get("fade_in") or n.get("fade_out")
            or any(c["kind"] != "clip" or c["mute"] or c["speed"] != 1 or
                   any(c.get(k) for k in ("transition", "reverse", "j_cut", "l_cut")) for c in n["video"])
            or any(o["kind"] == "media" and not o["still"] and not o["mute"] for o in n["overlays"])):
        return None
    rate, fps = sound.RATE, timeline.rate(n)
    # Leave out 40 ms at both ends for ramps, codec transients and frame rounding.
    margin = round(.04 * rate)
    movie = sound.decode(video, seconds=n["duration"], cancel=cancel)
    rows = []
    for run in timeline.sound_runs(n):
        check_cancel(cancel)
        first, last = n["video"][run[0]], n["video"][run[-1]]
        start = round(first["start"] * rate / fps)
        stop = round((last["start"] + last["frames"]) * rate / fps)
        count = min(stop - start, round((last["out"] - first["in"]) * rate))
        if count < rate // 5 or start + count > len(movie):
            return None
        ref = sound.hush(sound.decode(first["source"], first["in"], count/rate, cancel=cancel),
                         timeline.muted(n, run), first["in"], last["out"])
        if len(ref) < count - 16:
            return None
        steps = int(np.ceil((count - 2*margin)/(rate/2)))
        edges = np.linspace(margin, count-margin, steps+1, dtype=int)
        match = _window_match(ref, movie[start:start+count], edges, cancel)
        if not match:
            return None
        rows.append({"slots": list(run), "file": Path(first["source"]).name, "source_in": first["in"],
                     "output_frame": first["start"], **match})
    return rows or None


def source_match(video, n, cancel=None):
    """Check every half-second of decoded stereo against the intended source clock.

    Compare at zero lag. Do not search for a better alignment: a displaced
    passage, dropped channel or uncertain match proves nothing.
    """
    from . import sound
    track = _direct_track(n)
    if track is None or sound_problems(video, {"timeline": n}, cancel):
        return None
    count = round(n["frames"] * sound.RATE / timeline.rate(n))
    reference = sound.hush(sound.decode(track["source"], track["in"], n["duration"], cancel=cancel),
                           track.get("mute_at", ()), track["in"], track["in"] + n["duration"])
    movie = sound.decode(video, cancel=cancel)
    if min(len(reference), len(movie)) < count - 16:
        return None
    # Apply the requested envelope to the reference only. Check the edges
    # at the same clock and thresholds as the rest of the exported track.
    if n["audio"]:
        sound.track_fades(reference[:count], track)
    end = min(count, len(reference), len(movie))
    edges = [*range(0, end, sound.RATE // 2), end]
    if not (match := _window_match(reference, movie, edges, cancel)):
        return None
    source = Path(track["source"]).name
    return {"scope": "source", "file": source, "source_in": track["in"], **match,
            "notice": f"Decoded audio matches {source} from {track['in']:g} s in {match['windows']} audible windows "
                      f"(minimum correlation {match['min_correlation']:g} at zero lag, median level {match['gain_db']:+g} dB). "
                      "Checked clipping and long silences. Inspect pictures and text separately."}


def sound_check(video, n, cancel=None):
    """The light check of speech and of a mix with no single source to compare it with."""
    if not probe(video, cancel=cancel)["audio"]:
        return None
    problems = sound_problems(video, {"timeline": n}, cancel)
    unsure = " The sound could not be matched to its source. Listen to it." if not problems and _direct_track(n) else ""
    return {"scope": "sound", **({"findings": problems} if problems else {}),
            "notice": f"Decoded streams. Checked clipping and long silences.{unsure} Speech, text and composition unchecked."}
