"""Sound: the mix a timeline asks for (placement, gains, fades, ducking under voices, loudness), and what a
piece of music is made of (tempo, beats, bars, sections), so an agent that cannot hear can cut to it."""
import errno
import fcntl
import functools
import hashlib
import json
import math
import os
import re
import shutil
import tempfile
from fractions import Fraction
from pathlib import Path

import numpy as np

from . import timeline, usage
from .edit import Index
from .storage import cache_dir, write_json
from .media import capture, check_cancel, ffmpeg

RATE = 48000   # the mix
ARATE = 22050  # music analysis
HOP = 256
CEILING = -1.0  # dBFS the mix may peak at
LIMIT = 6.0     # dB the limiter may take off the loudest peaks to reach the loudness target


@functools.cache
def _apples_encoder() -> bool:
    """Whether Apple's AAC encoder starts here. In a sandbox it may not."""
    return not capture([ffmpeg(), "-nostdin", "-v", "quiet", "-f", "lavfi", "-i", "anullsrc=r=48000:d=0.1", "-c:a", "aac_at", "-f", "null", "-"]).returncode


def aac(samples: int, rate: str = "160k") -> list[str]:
    """How ffmpeg encodes that many samples as AAC. Apple's encoder comes closer to the sound than ffmpeg's own in less than half the
    time. It adds up to a packet of silence, so the packets end here with the last sample."""
    if not _apples_encoder():
        return ["-c:a", "aac", "-b:a", rate]
    return ["-c:a", "aac_at", "-b:a", rate, "-bsf:a", f"noise=drop=gte(pts\\,{samples}),setts=duration=min(DURATION\\,{samples}-PTS)"]


def silent_track(path, *, cancel=None):
    """A completely silent first audio stream. Uncertain or quiet still counts as sound."""
    command = [ffmpeg(), "-hide_banner", "-nostdin", "-nostats", "-xerror", "-i", str(path),
               "-map", "0:a:0", "-af", "astats=measure_perchannel=none:measure_overall=Peak_level+Number_of_samples",
               "-map_metadata", "-1", "-f", "null", "-"]
    result = capture(command, cancel=cancel)
    if result.returncode:
        return False
    # Measure channels without downmixing. Summing opposite stereo channels
    # could turn a real track into silence.
    levels = re.findall(rb"^\[Parsed_astats_\S+ @ [^\]]+\] Peak level dB: (\S+)", result.stderr, re.M)
    samples = re.findall(rb"^\[Parsed_astats_\S+ @ [^\]]+\] Number of samples: (\d+)", result.stderr, re.M)
    return levels == [b"-inf"] and len(samples) == 1 and int(samples[0]) > 0


# An hour of the mix fills 1.4 GB, so what follows works in place, a minute at a time, and keeps no second copy.
MINUTE = 60 * RATE


def read(args, channels=2, *, input=None, cancel=None) -> tuple:
    """What an ffmpeg command answers, and the samples it decodes. They come through a file, since the pieces read from a pipe and the
    whole would fill the memory twice."""
    with tempfile.TemporaryFile() as file:
        r = capture([*args, "-f", "f32le", "-"], input=input, stdout=file, cancel=cancel)
        file.seek(0)
        return r, None if r.returncode else np.fromfile(file, np.float32).reshape(-1, channels)


def by_hop(x: np.ndarray, hop: int, level) -> np.ndarray:
    """level(frames) for every whole `hop` samples of a sound."""
    n, step = len(x) // hop, MINUTE // hop
    return np.concatenate([level(x[k * hop:min(k + step, n) * hop].reshape(-1, hop, x.shape[1])) for k in range(0, max(n, 1), step)])


def loudest(frames: np.ndarray) -> np.ndarray:
    return np.abs(frames).max(axis=(1, 2))


def decibels(frames: np.ndarray) -> np.ndarray:
    return 20 * np.log10(np.sqrt((frames ** 2).mean(axis=(1, 2))) + 1e-9)


def stretch(levels: np.ndarray, hop: int, start: int, stop: int) -> np.ndarray:
    """The samples start to stop of a curve with one level in the middle of every `hop` samples."""
    return np.interp(np.arange(start, stop), (np.arange(len(levels)) + 0.5) * hop, levels)


def decode(path, start=0.0, seconds=None, speed=1.0, rate=RATE, channels=2, *, cancel=None) -> np.ndarray:
    """Samples of a file's sound as float32, shaped (n, channels). `seconds` counts in the file, before speed."""
    if not math.isfinite(speed) or speed <= 0:
        raise ValueError(f"speed must be positive, not {speed!r}")
    p = str(Path(path).expanduser().resolve())
    af, s = [], speed
    while s > 2.0:
        af.append("atempo=2.0")
        s /= 2
    while s < 0.5:
        af.append("atempo=0.5")
        s *= 2
    if abs(s - 1) > 1e-6:
        af.append(f"atempo={s:.6f}")
    st = max(0.0, start)
    ss = f"{st:.4f}" if abs(st - round(st, 4)) < 1e-9 else f"{st:.6f}"
    # Input seeking at zero can skip an AAC priming packet and also trim the
    # first 1024 samples. Decode through the beginning for very short seeks.
    seek = ["-ss", ss] if st >= .25 else []
    if st and not seek:
        af[:0] = [f"atrim=start={ss}", "asetpts=PTS-STARTPTS"]
        if seconds is not None:
            seconds += st
    args = [ffmpeg(), "-v", "error", *seek] + (["-t", f"{seconds:.6f}"] if seconds is not None else []) \
        + ["-i", p, "-vn", "-map", "0:a:0"] + (["-af", ",".join(af)] if af else []) \
        + ["-ac", str(channels), "-ar", str(rate)]
    r, x = read(args, channels, cancel=cancel)
    if r.returncode:
        raise RuntimeError(f"ffmpeg could not decode the sound of {path}: {r.stderr.decode(errors='replace')[-300:]}")
    return x


def fit(x: np.ndarray, n: int) -> np.ndarray:
    return x[:n] if len(x) >= n else np.concatenate([x, np.zeros((n - len(x), x.shape[1]), np.float32)])


def filter_track(x: np.ndarray, filters: str, source: str, *, cancel=None) -> np.ndarray:
    """Shape one placed stereo track continuously across loop seams, keeping its timeline slot."""
    form = ["-ar", str(RATE), "-ac", "2"]
    r, y = read([ffmpeg(), "-v", "error", "-f", "f32le", *form, "-i", "-", "-af", filters, "-t", f"{len(x) / RATE:.9f}", *form],
                input=memoryview(x.ravel()).cast("B"), cancel=cancel)
    if r.returncode:
        raise ValueError(f"audio filters for {Path(source).name}: {r.stderr.decode(errors='replace')[-400:]}")
    return fit(y, len(x))


def ramp(x: np.ndarray, fade_in: int, fade_out: int):
    """Linear fades over the first and last samples, in place."""
    a, b = min(fade_in, len(x)), min(fade_out, len(x))
    if a > 1:
        x[:a] *= np.linspace(0.0, 1.0, a, dtype=np.float32)[:, None]
    if b > 1:
        x[-b:] *= np.linspace(1.0, 0.0, b, dtype=np.float32)[:, None]


def track_fades(x: np.ndarray, track: dict):
    """Apply the authored fades and the mixer's 5 ms de-click at both edges."""
    ramp(x, *(max(RATE // 200, round(track.get(k, 0) * RATE)) for k in ("fade_in", "fade_out")))


def hush(x: np.ndarray, parts: list, start: float, end: float, speed: float = 1) -> np.ndarray:
    """The sound of a file from `start` to `end` with some parts of the file silent, in place. The 5 ms ramps lie inside each
    part, so what is around it stays whole. A part that comes this close to an edge goes on past it: a J or L cut crossfades
    for 5 ms there, and the last frame can play on for a moment."""
    click, near = RATE // 200, .0075 * speed
    for a, b in parts:
        a = -math.inf if a <= start + near else (a - start) / speed * RATE
        b = math.inf if b >= end - near else (b - start) / speed * RATE
        at = np.arange(math.ceil(max(0, a)), math.floor(min(len(x), b)))
        if len(at):
            x[at[0]:at[-1] + 1] *= np.clip(1 - np.minimum(at - a, b - at) / click, 0, 1)[:, None]
    return x


def gain(db: float) -> float:
    return float(10 ** (db / 20))


def duck_curve(voice: np.ndarray, by: float, attack: float, release: float) -> np.ndarray:
    """A gain per sample that drops `by` dB while the voice bus sounds: down over `attack` seconds, finished
    as the voice starts, and back up over `release` seconds once it has been quiet for a third of a second."""
    hop = RATE // 100
    n = len(voice) // hop
    if n < 2:
        return np.ones(len(voice), np.float32)
    db = by_hop(voice, hop, decibels)
    if db.max() < -60:
        return np.ones(len(voice), np.float32)
    on = db > max(-50.0, np.percentile(db, 95) - 30.0)  # relative to how loud this voice is
    idx = np.flatnonzero(on)
    held = np.zeros(n, bool)
    lead, hold = round(attack * 100), 35
    for i in idx:  # active from `attack` before each sounding frame until a third of a second after it
        held[max(0, i - lead):i + hold + 1] = True
    target = np.where(held, -by, 0.0)
    down, up = by / max(attack, 0.01) / 100, by / max(release, 0.01) / 100
    g, cur = np.empty(n), float(target[0])
    for i in range(n):
        cur = max(target[i], cur - down) if target[i] < cur else min(target[i], cur + up)
        g[i] = cur
    out = np.empty(len(voice), np.float32)
    for k in range(0, len(out), MINUTE):
        out[k:k + MINUTE] = 10 ** (stretch(g, hop, k, min(k + MINUTE, len(out))) / 20)
    return out


def limit(x: np.ndarray, ceiling: float, *, curve_out=None) -> tuple[np.ndarray, float]:
    """Hold the peaks at `ceiling` dBFS, in place: the gain dips over the 5 ms before a peak that would pass it and comes
    back over about 100 ms. Returns the sound and the deepest dip in dB."""
    hop = RATE // 1000
    n = len(x) // hop
    if n < 12:
        return x, 0.0
    need = np.minimum(1.0, gain(ceiling) / np.maximum(by_hop(x, hop, loudest), 1e-9))
    if need.min() >= 1.0:
        return x, 0.0
    pad = np.pad(need, 7, mode="edge")
    held = np.minimum.reduce([pad[k:k + n + 4] for k in range(11)])     # the lowest gain needed 5 ms either side
    held = np.convolve(held, np.ones(5) / 5, "valid")                    # reached by a 5 ms ramp
    g, cur, up = np.empty(n), 1.0, 1 - np.exp(-1 / 100)
    for i in range(n):
        cur = min(held[i], cur + (1.0 - cur) * up)
        g[i] = cur
    for k in range(0, len(x), MINUTE):
        dip = stretch(g, hop, k, min(k + MINUTE, len(x))).astype(np.float32)[:, None]
        for track in (x, curve_out) if curve_out is not None else (x,):
            track[k:k + MINUTE] *= dip
    return x, round(float(-20 * np.log10(g.min())), 1)


def measure(x: np.ndarray, *, cancel=None) -> tuple[float | None, float | None]:
    """Integrated loudness in LUFS (EBU R 128) and true peak in dBFS; None for silence."""
    # ebur128 also knows the true peak, but takes twice as long over both as two filters side by side.
    each = [arg for af in ("ebur128=framelog=quiet", f"aresample={4 * RATE}:osf=flt,astats=measure_perchannel=none:measure_overall=Peak_level")
            for arg in ("-map", "0:a", "-af", af, "-f", "null", "-")]
    r = capture([ffmpeg(), "-hide_banner", "-nostats", "-f", "f32le", "-ar", str(RATE), "-ac", "2", "-i", "-", *each],
                input=memoryview(np.ascontiguousarray(x, np.float32).ravel()).cast("B"), cancel=cancel)
    text = r.stderr.decode(errors="replace")
    i, p = re.search(r"I:\s+(-?[\d.]+) LUFS", text), re.search(r"Peak level dB: (-?[\d.]+)", text)
    loud = float(i[1]) if i else None
    return (loud if loud is not None and loud > -69 else None), (round(float(p[1]), 1) if p else None)


WAVE = 20  # envelope points per second kept for the app's waveforms


def envelope(x: np.ndarray, start: int, total: int) -> np.ndarray:
    """The peak level of a placed sound in each 1/WAVE s of the output."""
    hop = RATE // WAVE
    out = np.zeros(total // hop + 1, np.float32)
    x = x[:max(0, total - start)]
    if len(x):
        head = min(len(x), -start % hop)  # up to the next point
        rest = x[head:]
        level = [*(loudest(x[None, :head]) if head else ()), *by_hop(rest, hop, loudest),
                 *(loudest(rest[None, len(rest) // hop * hop:]) if len(rest) % hop else ())]
        out[start // hop:start // hop + len(level)] = level[:len(out) - start // hop]
    return out


def spans(on: np.ndarray, rate: float) -> list[list[float]]:
    """Runs of True as [start, end] in seconds."""
    edges = np.flatnonzero(np.diff(np.concatenate([[False], on, [False]]).astype(np.int8)))
    return [[round(a / rate, 2), round(b / rate, 2)] for a, b in zip(edges[::2], edges[1::2])]


def _run_bounds(n: dict, run: list[int]) -> tuple[int, int, float, float, int, int, bool]:
    """Sample window (s, e), source bounds (src_in, edge_out), edge fade samples (fade_in, fade_out), and whether
    the end edge crossfades into a sounding neighbour across a J or L cut."""
    fps = Fraction(n["fps"])
    at = lambda frame: round(frame / fps * RATE)
    click = RATE // 200
    video = n["video"]
    first, last_i = run[0], run[-1]
    c, last = video[first], video[last_i]
    prev = video[first - 1] if first > 0 else None
    nxt = video[last_i + 1] if last_i + 1 < len(video) else None
    prev_sound = bool(prev and prev["kind"] == "clip" and not prev["mute"])
    nxt_sound = bool(nxt and nxt["kind"] == "clip" and not nxt["mute"])
    s0, e0 = at(c["start"]), at(last["start"] + last["frames"])

    j_own = c.get("j_cut")
    l_prev = prev.get("l_cut") if prev else None
    if j_own:
        ov = round(j_own * RATE)
        s = s0 - ov
        fade_in = min(click, ov) if prev_sound and ov >= 2 else click
        src_in = max(0.0, c["in"] - ov / RATE)
    elif l_prev:
        ov = round(l_prev * RATE)
        edge = s0 + ov
        if ov >= 2:
            fade_in = min(click, ov)
            s = edge - fade_in
        else:
            fade_in = click
            s = edge
        src_in = c["in"] + (s - s0) / RATE
    else:
        s = s0
        fade_in = at(c["transition"]["frames"]) if c["transition"] else click
        src_in = c["in"]

    l_own = last.get("l_cut")
    j_nxt = nxt.get("j_cut") if nxt else None
    split_end = False
    if l_own:
        ov = round(l_own * RATE)
        e = e0 + ov
        fade_out = min(click, ov) if nxt_sound and ov >= 2 else click
        edge_out = last["out"] + l_own
        split_end = nxt_sound
    elif j_nxt:
        ov = round(j_nxt * RATE)
        edge = e0 - ov
        if ov >= 2:
            fade_out = min(click, ov)
            e = edge + fade_out
        else:
            fade_out = click
            e = edge
        edge_out = last["out"] - j_nxt
        split_end = True
    else:
        e = e0
        fade_out = at(nxt["transition"]["frames"]) if nxt and nxt["transition"] else click
        edge_out = last["out"]
    return s, e, src_in, edge_out, fade_in, fade_out, split_end


def plays(n: dict) -> dict:
    """How many samples of each sound run's slot play its file, keyed by the run's first clip. The sound plays for as
    long as the frames show the file, which can be up to a frame past the out point: a sound cut at the out point
    would leave that much silence before the next clip. If the source's index has a word that starts in that stretch,
    the sound ends at the out point instead, so that the cut lets no word in. An audio track of the same file that
    starts within a frame of where the run ends (a voice carried across a cutaway) takes over at its "in" or where
    it starts, whichever comes first but not before the out point, with a 5 ms crossfade, so that stretch is not
    heard twice."""
    fps = Fraction(n["fps"])
    total = round(n["frames"] / fps * RATE)
    click = RATE // 200
    video, words, out = n["video"], {}, {}
    for run in timeline.sound_runs(n):
        c, last = video[run[0]], video[run[-1]]
        if c["kind"] != "clip" or c["mute"]:
            continue
        nxt = video[run[-1] + 1] if run[-1] + 1 < len(video) else None
        s, e, src_in, edge_out, _, _, split_end = _run_bounds(n, run)
        play = e - s
        if not split_end:
            to_out = round((edge_out - src_in) / c["speed"] * RATE)
            fill = src_in + play / RATE * c["speed"]  # where the sound would stop in the file
            if c["source"] not in words:
                try:
                    words[c["source"]] = Index(c["source"]).words
                except (OSError, LookupError):
                    words[c["source"]] = []
            # the run ends with its frames, or with its running time (out point) for an agent that counts that way
            if last.get("l_cut"):
                ends = (e / RATE, s / RATE + (edge_out - src_in) / c["speed"])
            else:
                ends = ((last["start"] + last["frames"]) / fps, c["start"] / fps + (last["out"] - c["in"]) / c["speed"])
            pinned_handoff = None
            if not c["reverse"] and not (nxt and nxt["transition"]):
                for a in n["audio"]:
                    if (a.get("anchor") and not a.get("lost") and a["role"] == "voice"
                            and a["source"] == c["source"] and abs(a["speed"] - c["speed"]) < 1e-6
                            and abs(a["in"] - edge_out) <= 0.002 + 1e-9
                            and any(abs(a["start"] - t) <= 1 / fps + 0.001 for t in ends)):
                        need_end = min(total, round(a["start"] * RATE) + click)
                        if need_end > s:
                            pinned_handoff = need_end - s
                            break
            if pinned_handoff is not None:
                play = pinned_handoff
            else:
                if any(edge_out - 0.02 <= w["on"] < fill + 0.02 for w in words[c["source"]]):
                    play = min(play, to_out)
                for a in n["audio"]:
                    if a.get("lost"):
                        continue
                    if a["source"] == c["source"] and not c["reverse"] and a["in"] < fill \
                            and any(abs(a["start"] - t) <= 1 / fps + 0.001 for t in ends):
                        # the track takes over at its "in", or where it starts if that comes first; the run's sound goes on
                        # one click more and fades out there as the track fades in over the same sound, so the level holds
                        take = min(round((a["in"] - src_in) / c["speed"] * RATE), round(a["start"] * RATE) - s)
                        play = min(play, max(to_out, take + click))
        out[run[0]] = play
    return out


def original_aac(n, *, cancel=None, part=False):
    """A whole, unaltered AAC run may span several shots with different framing. With part, a trim counts too."""
    if (n.get("voice_clean") or n["loudness"] is not None or n["fade_in"] or n["fade_out"] or n["audio"]
            or len(timeline.sound_runs(n)) != 1
            or any(c.get("j_cut") or c.get("l_cut") or c.get("link") or c.get("mute_at") for c in n["video"])
            or any(a["out"] != b["in"] for a, b in zip(n["video"], n["video"][1:]))
            or any(o["kind"] == "waveform" or (o["kind"] == "media" and not o["mute"]) for o in n["overlays"])):
        return None
    clip = n["video"][0]
    if (clip["kind"] != "clip" or clip["mute"] or clip["gain"] or (clip["in"] and not part) or clip["speed"] != 1
            or clip["reverse"]):
        return None
    from .media import probe
    src = Path(clip["source"])
    if src.suffix.lower() not in (".mp4", ".m4v", ".mov"):
        return None
    info = probe(src, cancel=cancel)
    whole = not clip["in"] and n["video"][-1]["out"] == info["duration"]
    if not (whole or part) or ", aac " not in info["format"]:
        return None
    return copied(src, None if whole else clip["in"], n["duration"], cancel=cancel)


def copied(src, start, seconds, *, cancel=None):
    """Describe sound whose packets stay as they are. start is None for a whole file.
    Measure the actual signal and keep the editor's waveform. Do not substitute
    a mix with fades at the boundaries for a stream that will be copied."""
    samples = decode(src, cancel=cancel) if start is None else decode(src, start, seconds, cancel=cancel)
    loud, peak = measure(samples, cancel=cancel)
    wave = envelope(samples, 0, round(seconds * RATE))
    return src, {**({"source_packets": True} if start is None else {}), "ducked": 0., "voices": None, "tracks": [],
                 "target": None, "change": 0., "loudness": loud, "peak": peak, "held_back": 0., "limited": 0.,
                 "waves": {"clips": [int(v) for v in (wave * 255).clip(0, 255)], "audio": []}}


def clean_voice(samples, *, cancel=None):
    """Process the dialogue bus once, leaving music, effects and word times intact."""
    # afftdn delays the waveform by a 25 ms window. Flush a partial hop,
    # discard the startup delay and retain exactly the original sample count.
    delay = RATE // 40
    filters = (f"apad=pad_len={2*delay},highpass=f=75,afftdn=nr=7:nf=-44,"
               f"atrim=start_sample={delay},asetpts=PTS-STARTPTS,"
               "deesser=i=.22:m=.35,acompressor=threshold=.13:ratio=2.2:attack=12:release=130")
    return filter_track(samples, filters, "voice_clean", cancel=cancel)


def master(out, target, stats, *, cancel=None, curve_out=None):
    """Master stereo PCM at the requested loudness, using the same peak guard for audio and video."""
    loud, peak = measure(out, cancel=cancel)
    stats.update(loudness=loud, peak=peak, target=target, change=0.0, held_back=0.0, limited=0.0)
    if loud is not None and peak is not None:
        room = CEILING - peak  # what the peaks leave before the ceiling
        if target is None:
            change = min(0.0, room)
            out *= gain(change)
            stats.update(change=round(change, 2), loudness=round(loud + change, 1), peak=round(peak + change, 1))
        else:  # to the target; where the peaks are in the way, a limiter takes up to LIMIT dB off them
            change = min(target - loud, room + LIMIT)
            out *= gain(change)
            if change > room:
                out, stats["limited"] = limit(out, CEILING, curve_out=curve_out)
                loud2, peak2 = measure(out, cancel=cancel)
                if loud2 is not None and peak2 is not None:
                    again = min(target - loud2, LIMIT - stats["limited"]) if stats["limited"] < LIMIT else 0.0
                    if again > 0.2:  # the limiter took some loudness with it: once more
                        out *= gain(again)
                        out, more = limit(out, CEILING, curve_out=curve_out)
                        change, stats["limited"] = change + again, round(stats["limited"] + more, 1)
                        loud2, peak2 = measure(out, cancel=cancel)
                    if loud2 is not None and peak2 is not None and peak2 > CEILING:  # peaks between the samples, which the limiter does not see
                        out *= gain(CEILING - peak2)
                        change, loud2, peak2 = change + CEILING - peak2, loud2 + CEILING - peak2, CEILING
            else:
                loud2, peak2 = loud + change, peak + change
            stats.update(change=round(change, 2),
                         held_back=round(target - loud2, 2) if loud2 is not None else 0.0,
                         loudness=round(loud2, 1) if loud2 is not None else None,
                         peak=round(peak2, 1) if peak2 is not None else None)
        if curve_out is not None:
            curve_out *= gain(change)
    return out


def _passages(n, cancel):
    """Share one bounded decode across nearby excerpts, in either playback order."""
    samples = plays(n)
    slots = []
    for run in timeline.sound_runs(n):
        clip = n["video"][run[0]]
        if clip["kind"] == "clip" and not clip["mute"]:
            s, e, start, last, head, tail, _ = _run_bounds(n, run)
            slots.append((clip, s, e, head, tail, samples[run[0]], start, (timeline.muted(n, run), start, last)))
    i = 0
    while i < len(slots):
        c, *_, play, start, silent = slots[i]
        end = start + play/RATE
        j = i+1
        # Stop at a speed change or a long seek. At 48 kHz stereo the block stays under 30 MB.
        if c["speed"] == 1:
            while j < len(slots):
                other, *_, count, at, _ = slots[j]
                stop = at + count/RATE
                if (other["source"] != c["source"] or other["speed"] != 1 or
                        max(at-end, start-stop) > 5 or max(end,stop)-min(start,at) > 75):
                    break
                start, end = min(start, at), max(end, stop)
                j += 1
        if j == i+1:
            speed = c["speed"]
            # Leave a short tail for atempo rounding.
            block = decode(c["source"], start, play/RATE*speed + .1*max(1.,speed), speed, cancel=cancel)
            yield *slots[i][:-2], hush(block, *silent, speed)
        else:
            origin = math.floor(start)
            block = decode(c["source"], origin, end-origin+.1, cancel=cancel)
            for *slot, play, start, silent in slots[i:j]:
                check_cancel(cancel)
                pos = round((start-origin)*RATE)
                yield *slot, play, hush(block[pos:pos+play].copy(), *silent)  # excerpts can overlap
        del block
        i = j


def mix(n: dict, voices: bool = False, *, cancel=None, write_stem=None) -> tuple:
    """The whole sound of a normalized timeline as 48 kHz stereo, and what was done to it; with `voices`, also the
    voices alone (the clips' own sound and voice tracks, or timeline.talk_on_screen) at the level they have in the mix,
    for a waveform of the speech that music does not fill. When exporting separate tracks, write_stem receives the
    track name, first sample and stereo PCM after the mix's shared fades, gain and peak protection."""
    check_cancel(cancel)
    fps = Fraction(n["fps"])
    at = lambda frame: round(frame / fps * RATE)
    total = at(n["frames"])
    voice, beside = np.zeros((total, 2), np.float32), []  # the voices alone, for the music to duck under, and all else
    click = RATE // 200  # 5 ms, so a hard cut does not click

    parts = []
    clean = n.get("voice_clean")
    talk = timeline.talk_on_screen(n)
    speaks = lambda item: item.get("role") == "voice" or any(item is x for x in talk)

    def place(x, start, role, speech=True):
        x = x[:max(0, total - start)]
        if len(x):
            if speech:
                voice[start:start + len(x)] += x
            else:
                beside.append((start, x))
            if write_stem is not None and not (clean and speech):
                parts.append((role, start, x))

    for c, s, e, fade_in, fade_out, play, x in _passages(n, cancel):
        heard = min(len(x), play)
        x = fit(x[:heard], max(e - s, play))
        x *= gain(c["gain"])
        if c["reverse"]:  # reversed once trimmed, so that it runs back through the stretch the frames show
            x = np.ascontiguousarray(x[::-1])
        if heard < len(x):  # the sound ends before the frames do: fade it where it ends without double-ramping
            if c["reverse"]:
                ramp(x, 0 if fade_in <= click else fade_in, fade_out)
                ramp(x[len(x) - heard:], click, 0)
            else:
                ramp(x, fade_in, 0 if fade_out <= click else fade_out)
                ramp(x[:heard], 0, click)
        else:
            ramp(x, fade_in, fade_out)
        place(x, s, "Source")
    waves = {"clips": envelope(voice, 0, total), "audio": []}
    for o in n["overlays"]:
        if o["kind"] == "media" and not o["mute"] and not o["still"]:
            need = round((o["end"] - o["start"]) * RATE)
            last = o["in"] + o["end"] - o["start"]
            x = hush(decode(o["path"], o["in"], o["end"] - o["start"], cancel=cancel), o.get("mute_at", ()), o["in"], last)
            x = fit(x, need) * gain(o["gain"])
            ramp(x, *(max(click, round(sec * RATE)) for sec in timeline.overlay_fades(o)))
            place(x, round(o["start"] * RATE), "Overlay", speaks(o))
    tracks = []
    for a in n["audio"]:
        if a.get("lost"):
            tracks.append(np.zeros((0, 2), np.float32))
            continue
        need = round((a["end"] - a["start"]) * RATE)
        if a["loop"]:
            x = decode(a["source"], a["in"], None, a["speed"], cancel=cancel)
            x = hush(x, a.get("mute_at", ()), a["in"], a["in"] + len(x) / RATE * a["speed"], a["speed"])
            x = np.tile(x, (need // max(1, len(x)) + 1, 1))[:need] if len(x) else np.zeros((need, 2), np.float32)
        else:
            x = decode(a["source"], a["in"], (a["end"] - a["start"]) * a["speed"] + 0.1, a["speed"], cancel=cancel)
            x = fit(hush(x, a.get("mute_at", ()), a["in"], a["in"] + (a["end"] - a["start"]) * a["speed"], a["speed"]), need)
        if a.get("filters"):
            x = filter_track(x, a["filters"], a["source"], cancel=cancel)
        tracks.append(x)
        if speaks(a):  # voices first: the other tracks sit under them
            x *= gain(a["gain"])
            track_fades(x, a)
            place(x, round(a["start"] * RATE), a["role"].title())
    if clean:
        voice = clean_voice(voice, cancel=cancel)
        if write_stem is not None and np.any(voice):
            parts.insert(0, ("Clean voice", 0, voice))
    spoken = measure(voice, cancel=cancel)[0] if any(a["under"] is not None and not a.get("lost") for a in n["audio"]) else None
    stats = {"ducked": 0.0, "voices": spoken, "tracks": []}
    for a in n["audio"]:
        x = tracks.pop(0)
        if a.get("lost"):
            waves["audio"].append(envelope(x, 0, total))
            stats["tracks"].append({"under": None, "ducks": [], "level": round(a["gain"], 2), "lost": True})
            continue
        start, note, level = round(a["start"] * RATE), {"under": None, "ducks": []}, a["gain"]
        if not speaks(a):
            own = measure(x, cancel=cancel)[0] if a["under"] is not None and spoken is not None else None
            if own is not None:  # `under` dB below the voices while they play; a ducked track rises between them
                level = spoken - a["under"] - own + (a["duck"]["by"] if a["duck"] else 0.0) + a["gain"]
                note["under"] = a["under"]
            x *= gain(level)
            track_fades(x, a)
            if a["duck"]:
                curve = duck_curve(voice, a["duck"]["by"], a["duck"]["attack"], a["duck"]["release"])[start:start + len(x)]
                x = x[:len(curve)]
                x *= curve[:, None]
                low = curve[::RATE // 100] < 0.99
                note["ducks"] = [[round(s + a["start"], 2), round(e + a["start"], 2)] for s, e in spans(low, 100)]
                stats["ducked"] = max(stats["ducked"], round(float(low.sum()) / 100, 1))
            place(x, start, a["role"].title(), False)
        waves["audio"].append(envelope(x, start, total))
        note["level"] = round(level, 2)  # dB against its own file, before ducking lowers it: what an export sets
        stats["tracks"].append(note)
    out = voice.copy() if voices or write_stem else voice
    for start, x in beside:
        out[start:start + len(x)] += x
    fades = round(n["fade_in"] * RATE), round(n["fade_out"] * RATE)
    ramp(out, *fades)
    curve = None
    if parts:
        curve = np.ones((total, 1), np.float32)
        ramp(curve, *fades)
    out = master(out, n["loudness"], stats, cancel=cancel, curve_out=curve)
    for role, start, samples in parts:
        check_cancel(cancel)
        write_stem(role, start, samples * curve[start:start + len(samples)])
    level = lambda env: [int(v) for v in np.clip(env * gain(stats["change"]) * 255, 0, 255).round()]
    stats["waves"] = {"clips": level(waves["clips"]), "audio": [level(w) for w in waves["audio"]]}
    if not voices:
        return out, stats
    voice *= gain(stats["change"])
    return out, stats, voice


PREVIEW_CACHE_BYTES = 1024**3


def _link_pcm(source, dest):
    """A private path remains readable after another preview evicts the shared cache entry."""
    try:
        os.link(source, dest)
    except FileExistsError:
        pass  # the caller already holds this mix revision
    except OSError as err:
        if err.errno != errno.EXDEV:
            raise
        shutil.copyfile(source, dest)


def _prune_pcm(cache):
    entries = sorted((p for p in cache.iterdir() if re.fullmatch(r"[0-9a-f]{64}", p.name)),
                     key=lambda p: p.stat().st_mtime_ns, reverse=True)
    total = 0
    for entry in entries:
        size = sum(p.stat().st_size for p in entry.glob("*.f32"))
        if total + size > PREVIEW_CACHE_BYTES:
            shutil.rmtree(entry)
        else:
            total += size


def preview_pcm(n, directory, voices=False, *, cancel=None):
    """Full-clock stereo PCM for a range preview. Picture-only edits can reuse an exact finished mix."""
    clips = [{k: c[k] for k in ("source", "in", "out", "speed", "reverse", "gain", "mute_at", "start", "frames", "transition", "j_cut", "l_cut") if k in c}
             if c["kind"] == "clip" and not c["mute"] else {"transition": c["transition"]} for c in n["video"]]
    overlays = [{k: o[k] for k in ("path", "in", "start", "end", "gain", "mute_at", "fade") if k in o} for o in n["overlays"]
                if o["kind"] == "media" and not o["mute"] and not o["still"]]
    paths = {c["source"] for c in clips if "source" in c} | {a["source"] for a in n["audio"] if not a.get("lost")} | {o["path"] for o in overlays}
    if not paths:
        # A sparse file also supplies silence on the original clock to waveform overlays.
        path = directory / "silence.f32"
        with path.open("wb") as f:
            f.truncate(round(n["frames"] / timeline.rate(n) * RATE) * 8)
        return path, path, "silence"
    settings = {k: n[k] for k in ("fps", "frames", "audio", "fade_in", "fade_out", "loudness")}
    if n.get("voice_clean"):
        settings["voice_clean"] = True
    sources = {}
    for path in paths:
        stat = Path(path).stat()
        sources[path] = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    # plays() reads the sources' indexes, which the stats above leave out
    key = hashlib.sha256(json.dumps([3, clips, overlays, settings, sources, voices, plays(n)], sort_keys=True).encode()).hexdigest()
    # An arbitrary FFmpeg chain may depend on another file or an external clock.
    reusable = all(not a.get("filters") for a in n["audio"])
    samples = round(n["frames"] / timeline.rate(n) * RATE)
    cacheable = reusable and samples * 8 * (2 if voices else 1) <= PREVIEW_CACHE_BYTES
    private = directory / key if cacheable else directory
    private.mkdir(exist_ok=True)
    names = ("mix.f32", "voices.f32") if voices else ("mix.f32",)
    result = private / "mix.f32", private / "voices.f32"
    if reusable:
        cache = cache_dir() / "preview-audio"
        cache.mkdir(parents=True, exist_ok=True)
        entry = cache / key
        with (cache / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if cacheable and entry.is_dir():
                for name in names:
                    _link_pcm(entry / name, private / name)
                os.utime(entry)
                _prune_pcm(cache)
                return *result, "cached full mix"
            if not cacheable:
                _prune_pcm(cache)
    mixed, _, *voice = mix(n, voices=voices, cancel=cancel)
    with tempfile.TemporaryDirectory(dir=private) as tmp:
        for name, pcm in zip(names, (mixed, *voice)):
            path = Path(tmp) / name
            pcm.tofile(path)
            path.replace(private / name)
    if cacheable:
        with (cache / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not entry.exists():
                with tempfile.TemporaryDirectory(dir=cache) as tmp:
                    stage = Path(tmp)
                    for name in names:
                        _link_pcm(private / name, stage / name)
                    stage.rename(entry)
            os.utime(entry)
            _prune_pcm(cache)
    return *result, "full mix"


# --- music ---

def onsets(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Onset strength per frame (rise in loudness over 40 log-spaced bands) and the same for the bass alone."""
    if len(x) < 2048:
        return np.zeros(1), np.zeros(1)
    frames = np.lib.stride_tricks.sliding_window_view(x, 1024)[::HOP]
    mag = np.abs(np.fft.rfft(frames * np.hanning(1024).astype(np.float32), axis=1))
    edges = np.unique(np.geomspace(2, mag.shape[1] - 1, 41).astype(int))
    bands = np.log1p(100 * np.add.reduceat(mag, edges[:-1], axis=1))
    flux = np.maximum(0.0, np.diff(bands, axis=0, prepend=bands[:1]))
    cut = int(np.searchsorted(edges, 150 * 1024 / ARATE))  # bands under about 150 Hz
    return flux.sum(axis=1), flux[:, :max(1, cut)].sum(axis=1)


def tempo_period(onset: np.ndarray) -> float:
    """The beat period in frames: the strongest repeat of the onset pattern, preferring tempi near 120 BPM."""
    fr = ARATE / HOP
    o = onset - onset.mean()
    ac = np.fft.irfft(np.abs(np.fft.rfft(o, 2 * len(o))) ** 2)[:len(o)]
    lags = np.arange(max(2, int(fr * 60 / 240)), min(len(o) - 1, int(fr * 60 / 40)))
    if len(lags) < 3:
        return fr * 0.5
    bpm = 60 * fr / lags
    score = ac[lags] * np.exp(-0.5 * (np.log2(bpm / 120) / 0.7) ** 2)
    k = int(np.argmax(score))
    if 0 < k < len(lags) - 1:  # between-frame precision from a parabola through the peak
        a, b, c = score[k - 1], score[k], score[k + 1]
        return float(lags[k] + 0.5 * (a - c) / (a - 2 * b + c)) if a - 2 * b + c else float(lags[k])
    return float(lags[k])


def track(onset: np.ndarray, period: float) -> np.ndarray:
    """Beat frames by dynamic programming (Ellis 2007): beats sit on strong onsets about one period apart."""
    n = len(onset)
    sd = onset.std()
    if n < 4 or not sd:
        return np.array([], int)
    win = np.exp(-0.5 * (np.arange(-period, period + 1) * 32.0 / period) ** 2)
    local = np.convolve(onset / sd, win, "same")
    lags = np.arange(max(1, round(period / 2)), round(period * 2) + 1)
    cost = -100.0 * np.log(lags / period) ** 2
    score, back = local.copy(), np.full(n, -1)
    first = 0.01 * local.max()
    for i in range(n):
        prev = i - lags
        ok = prev >= 0
        if not ok.any():
            continue
        cand = score[prev[ok]] + cost[ok]
        j = int(np.argmax(cand))
        if cand[j] > first or local[i] < first:
            score[i] = local[i] + cand[j]
            back[i] = prev[ok][j]
    peaks = np.flatnonzero((score[1:-1] > score[:-2]) & (score[1:-1] >= score[2:])) + 1
    if not len(peaks):
        return np.array([], int)
    good = peaks[score[peaks] >= 0.5 * np.median(score[peaks])]
    last = good[-1] if len(good) else peaks[int(np.argmax(score[peaks]))]
    beats = [int(last)]
    while back[beats[-1]] >= 0:
        beats.append(int(back[beats[-1]]))
    beats = np.array(beats[::-1])
    strong = local[beats] > 0.5 * np.sqrt((local[beats] ** 2).mean())  # drop weak beats before the music starts and after it ends
    keep = np.flatnonzero(strong)
    return beats[keep[0]:keep[-1] + 1] if len(keep) else beats


def grid(beats: np.ndarray) -> np.ndarray | None:
    """One fixed grid through the beats when nearly all of them sit on it, else None. Produced music keeps one
    tempo, so the few beats off the grid are the tracker following off-beat accents for a while."""
    gaps = np.diff(beats)
    p0 = float(gaps[np.abs(gaps / np.median(gaps) - 1) < 0.15].mean())  # a mean, finer than the frames' 11.6 ms steps
    best = (0.0, p0, 0.0)
    for p in p0 * (1 + np.linspace(-0.006, 0.006, 241)):  # the period to 0.005 %, so the grid holds over minutes
        phase = np.angle(np.exp(2j * np.pi * beats / p).mean()) * p / (2 * np.pi)
        off = (beats - phase + p / 2) % p - p / 2
        best = max(best, (float((np.abs(off) < 0.08 * p).mean()), p, phase))
    share, p, phase = best
    if share < 0.6:
        return None
    k = np.round((beats - phase) / p)
    on = np.abs(beats - phase - k * p) < 0.08 * p
    slope, t0 = np.polyfit(k[on], beats[on], 1)
    return t0 + slope * np.arange(k[0], k[-1] + 1)


def beat_features(x: np.ndarray, beats: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per beat: the harmony (energy per pitch class, 30 Hz to 4 kHz, bass notes included) and the timbre (the
    shape of the spectrum over 16 bands, 60 Hz to 10 kHz, without its overall level)."""
    n, hop = 4096, 2048
    f = np.fft.rfftfreq(n, 1 / ARATE)
    band = (f > 30) & (f < 4000)
    pc = np.round(12 * np.log2(f[band] / 440)).astype(int) % 12
    edges = np.geomspace(60, 10000, 17)
    which = np.digitize(f, edges) - 1
    win = np.hanning(n).astype(np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(x, n)[::hop] if len(x) >= n else np.zeros((0, n), np.float32)
    chroma, timbre = np.zeros((len(frames), 12)), np.zeros((len(frames), 16))
    for a in range(0, len(frames), 256):  # in blocks, to keep memory small on long tracks
        mag = np.abs(np.fft.rfft(frames[a:a + 256] * win, axis=1))
        for c in range(12):
            chroma[a:a + 256, c] = mag[:, band][:, pc == c].sum(axis=1)
        for k in range(16):
            timbre[a:a + 256, k] = np.log10((mag[:, which == k] ** 2).sum(axis=1) + 1e-6)
    chroma /= chroma.sum(axis=1, keepdims=True) + 1e-9
    timbre -= timbre.mean(axis=1, keepdims=True)
    centre = (np.arange(len(frames)) * hop + n / 2) / ARATE
    cut = np.searchsorted(centre, np.append(beats, beats[-1] + np.median(np.diff(beats))))
    per = lambda v: np.array([v[a:max(a + 1, b)].mean(axis=0) if a < len(v) else np.zeros(v.shape[1]) for a, b in zip(cut[:-1], cut[1:])])
    return per(chroma), per(timbre)


def parts(chroma: np.ndarray, timbre: np.ndarray, level: np.ndarray, starts: list[int]) -> list[tuple[int, str]]:
    """Where the music changes, at bar starts, and which parts are the same music again: bars are compared by
    harmony, timbre and level, a change is where the four bars before differ from the four after (Foote's
    novelty), and a part gets an earlier part's letter when its bars resemble that part's bars as much as
    each part's bars resemble each other."""
    bars = [(a, b) for a, b in zip(starts, starts[1:] + [len(level)]) if b > a]
    if len(bars) < 8:
        return [(starts[0] if starts else 0, "A")]
    z = lambda v: (v - v.mean(axis=0)) / (v.std(axis=0) + 1e-9)
    feat = np.hstack([z(np.array([chroma[a:b].mean(axis=0) for a, b in bars])),
                      z(np.array([timbre[a:b].mean(axis=0) for a, b in bars])),
                      3 * z(np.array([[level[a:b].mean()] for a, b in bars]))])
    unit = feat / (np.linalg.norm(feat, axis=1, keepdims=True) + 1e-9)
    sim = unit @ unit.T
    n, w = len(bars), 4
    g = np.exp(-0.5 * (np.arange(-w + 0.5, w) / (w / 2)) ** 2)
    kernel = np.outer(g, g) * np.where((np.arange(2 * w)[:, None] < w) == (np.arange(2 * w)[None, :] < w), 1, -1)
    pad = np.pad(sim, w, mode="edge")
    nov = np.array([(pad[i:i + 2 * w, i:i + 2 * w] * kernel).sum() for i in range(n)])
    peaks = [i for i in range(2, n - 1) if nov[i] >= nov[i - 1] and nov[i] > nov[i + 1] and nov[i] > nov.mean() + nov.std()]
    cuts = []
    for i in sorted(peaks, key=lambda i: -nov[i]):  # the clearest changes first, parts at least four bars long
        if all(abs(i - j) >= 4 for j in cuts + [0, n]):
            cuts.append(i)
    edges = [0] + sorted(cuts) + [n]
    blocks = [(a, b) for a, b in zip(edges[:-1], edges[1:])]
    inner = [sim[a:b, a:b].mean() for a, b in blocks]
    letters = []
    for k, (a, b) in enumerate(blocks):
        same = [j for j in range(k) if sim[a:b, blocks[j][0]:blocks[j][1]].mean() > 0.8 * min(inner[k], inner[j])]
        letters.append(letters[max(same, key=lambda j: sim[a:b, blocks[j][0]:blocks[j][1]].mean())] if same
                       else chr(ord("A") + len(set(letters))))
    out = []
    for (a, _), letter in zip(blocks, letters):
        if out and out[-1][1] == letter:
            continue  # the same music going on is one part
        out.append((bars[a][0], letter))
    return out


def meter(low: np.ndarray, change: np.ndarray) -> tuple[int, int]:
    """Beats to the bar (3 or 4) and which beat starts the first bar, from where the bass hits hardest and the
    harmony changes most."""
    z = lambda v: (v - v.mean()) / v.std() if v.std() else v * 0
    d = z(low) + z(change)
    lift = {m: [d[k::m].mean() for k in range(m)] for m in (3, 4)}
    contrast = {m: max(v) - np.mean(v) for m, v in lift.items()}
    m = 3 if contrast[3] > 1.5 * contrast[4] else 4  # 4/4 unless three clearly fits better
    return m, int(np.argmax(lift[m]))


def music(path, *, cancel=None) -> dict:
    """What a piece of music is made of, cached per file: tempo, beats, bars (3/4 or 4/4), its parts and which
    of them come back, loudness and how it ends."""
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"{path}: no such file")
    st = p.stat()
    cache = cache_dir() / "music" / (hashlib.sha1(f"{p}|{st.st_size}|{st.st_mtime_ns}|8".encode()).hexdigest()[:16] + ".json")
    usage.note("music", music_cache="hit" if cache.exists() else "miss")
    if cache.exists():
        try:
            return json.loads(cache.read_text())
        except (OSError, ValueError):
            pass
    x = decode(p, rate=ARATE, channels=1, cancel=cancel)[:, 0]
    duration = len(x) / ARATE
    onset, bass = onsets(x)
    period = tempo_period(onset)
    z = lambda v: v / v.std() if v.std() else v
    check_cancel(cancel)
    frames = track(z(onset) + 2 * z(bass), period)  # the bass carries the pulse: a kick outweighs an off-beat hat
    times = (frames * HOP + 512) / ARATE  # a frame is centred 512 samples in
    fixed = grid(times) if len(times) >= 8 else None
    if fixed is not None:
        times = fixed[(fixed >= 0) & (fixed < duration)]
        frames = np.clip(np.round((times * ARATE - 512) / HOP).astype(int), 0, len(bass) - 1)
    keep = np.round(times, 3) < duration - 1 / ARATE
    times, frames = times[keep], frames[keep]
    beats = [round(float(t), 3) for t in times]
    out = {"source": str(p), "duration": round(duration, 2), "tempo": None, "steady": fixed is not None, "beats": beats,
           "meter": None, "bars": [], "sections": [], "loudness": None, "peak": None, "last_sound": None, "fade_out": 0.0}
    full = decode(p, cancel=cancel)
    out["loudness"], out["peak"] = measure(full, cancel=cancel)
    hop = RATE // 10
    env = 20 * np.log10(np.sqrt((full[:len(full) // hop * hop].reshape(-1, hop, full.shape[1]) ** 2).mean(axis=(1, 2))) + 1e-9)
    if len(env):
        top = np.percentile(env, 95)
        if top > -60:
            sounding = np.flatnonzero(env > top - 40)
            if len(sounding):
                out["last_sound"] = round(float((sounding[-1] + 1) / 10), 1)
                tail = env[:sounding[-1] + 1]
                below = np.flatnonzero(tail > top - 9)  # the last moment at near-full level
                out["fade_out"] = round(max(0.0, float((sounding[-1] - below[-1]) / 10)), 1) if len(below) else 0.0
    if len(beats) >= 8:
        gaps = np.diff(beats)
        out["tempo"] = round(float(60 * (len(beats) - 1) / (beats[-1] - beats[0])), 1)  # the average over the whole track
        low = np.array([bass[max(0, f - 2):f + 3].max() for f in frames])
        chroma, timbre = beat_features(x, np.array(beats))
        m, phase = meter(low, np.concatenate([[0.0], np.abs(np.diff(chroma, axis=0)).sum(axis=1)]))
        out["meter"], out["bars"] = m, beats[phase::m]
        # level per beat, in dB under the loudest stretch, and the parts: where the music changes, and which return
        edges = np.clip((np.array(beats + [min(duration, beats[-1] + float(np.median(gaps)))]) * ARATE).astype(int), 0, len(x))
        level = np.array([10 * np.log10((x[a:b] ** 2).mean() + 1e-10) if b > a else -100.0 for a, b in zip(edges[:-1], edges[1:])])
        top = np.percentile(np.convolve(level, np.ones(4) / 4, "same"), 95)
        found = parts(chroma, timbre, level, ([0] if phase else []) + list(range(phase, len(level), m)))
        for (a, letter), (b, _) in zip(found, found[1:] + [(len(level), "")]):
            rel = float(level[a:b].mean() - top)
            out["sections"].append({"s": beats[a], "e": round(float(edges[b] / ARATE), 2), "level": round(rel, 1),
                                    "energy": "loud" if rel > -3 else "medium" if rel > -9 else "quiet", "part": letter})
    write_json(cache, out, compact=True)
    return out


def shorten(m: dict, length: float, start: float | None = None) -> list[dict]:
    """Ways to play a track in `length` seconds that keep its phrases whole: from `start` (or the first bar),
    either straight through to a phrase end, or with one jump from the end of a phrase to the start of a later
    one, so the song loses whole phrases from its middle and keeps its ending. Best first: closest to the
    length, then jumps that land where a part begins and keep the level."""
    bars, parts = m["bars"], m["sections"]
    if len(bars) < 4 or not m["meter"]:
        return []
    bar_len = float(np.median(np.diff(bars)))
    first = min(bars, key=lambda b: abs(b - start)) if start is not None else bars[0]
    end = m["last_sound"] or m["duration"]
    part_starts = [p["s"] for p in parts]
    # phrase boundaries: every fourth bar from the first, and every part start
    marks = sorted({round(b, 3) for k, b in enumerate(bars) if k % 4 == bars.index(min(bars, key=lambda b: abs(b - first))) % 4}
                   | {round(p, 3) for p in part_starts} | {round(end, 3)})
    level = lambda t, tol=0.05: next((p["level"] for p in reversed(parts) if p["s"] <= t + tol), parts[0]["level"] if parts else 0.0)
    letter = lambda t, tol=0.05: next((p.get("part", "") for p in reversed(parts) if p["s"] <= t + tol), parts[0].get("part", "") if parts else "")
    near_part = lambda t: min((abs(t - p) for p in part_starts), default=99) < 0.1
    plans = []
    for x in marks:
        if x <= first + 2 * bar_len:
            continue
        straight = x - first
        if abs(straight - length) <= 2 * bar_len:
            plans.append({"ranges": [[first, x]], "length": round(straight, 2), "joins": [],
                          "score": abs(straight - length) + (0 if near_part(x) or x == end else 0.5 * bar_len)})
        for y in marks:
            if y <= x + 2 * bar_len:
                continue
            total = (x - first) + (end - y)
            if abs(total - length) > 2 * bar_len or end - y < 2 * bar_len:
                continue
            lx, ly = letter(x, -0.05), letter(y)
            jump = f"{x:.2f} (end of a phrase in part {lx}) to {y:.2f} (start of {'part ' + ly if near_part(y) else 'a phrase in part ' + ly})"
            score = abs(total - length) + (0 if near_part(y) else 0.5 * bar_len) + 0.15 * abs(level(x, -0.05) - level(y)) \
                + (0 if ly == lx or near_part(y) else 0.25 * bar_len)
            plans.append({"ranges": [[first, x], [y, end]], "length": round(total, 2), "joins": [jump], "score": score})
    plans.sort(key=lambda p: p["score"])
    out, seen = [], set()
    for p in plans:
        key = tuple(round(v) for r in p["ranges"] for v in r)
        if key not in seen:
            seen.add(key)
            out.append({k: v for k, v in p.items() if k != "score"})
        if len(out) == 3:
            break
    return out


def music_text(m: dict) -> str:
    name = Path(m["source"]).name
    loud = f", {m['loudness']:.1f} LUFS, peak {m['peak']:.1f} dBFS" if m["loudness"] is not None else ", silent"
    if not m["tempo"]:
        return f"{name}: {m['duration']:.2f} s{loud}\nno steady beat found: place cuts by ear or by the sections of your own choosing"
    beats, gap = m["beats"], 60 / m["tempo"]
    steady = "steady: the beats are one fixed grid" if m["steady"] else "the tempo moves: the beats follow the playing"
    lines = [f"{name}: {m['duration']:.2f} s, {m['tempo']:g} BPM ({steady}), a beat every {gap:.3f} s{loud}",
             f"{len(beats)} beats from {beats[0]:.2f} to {beats[-1]:.2f} s. If cuts on every beat feel rushed, use the bars; "
             "if the tempo reads double or half of what the music feels like, use every second beat or the midpoints.",
             f"bars ({m['meter']}/4 by where the bass hits and the chords change; the first beat of the bar is a best guess), "
             f"{len(m['bars'])}: " + " ".join(f"{b:.2f}" for b in m["bars"]),
             "all beats: " + " ".join(f"{b:.2f}" for b in beats),
             "parts, where the harmony, sound or level changes; a letter that comes back is the same music again "
             "(level in dB under the loudest stretch):"]
    prev = None
    for s in m["sections"]:
        step = "" if prev is None else f", {'rises' if s['level'] > prev else 'drops'} {abs(s['level'] - prev):.0f} dB here"
        lines.append(f"  {s['s']:.2f}-{s['e']:.2f} {s.get('part', '')} {s['energy']} ({s['level']:+.0f} dB){step}")
        prev = s["level"]
    back = [s for s in m["sections"] if sum(x.get("part") == s.get("part") for x in m["sections"]) > 1]
    if back:
        top = max(back, key=lambda s: s["level"])
        lines.append(f"the loudest part that comes back is {top['part']}, first at {top['s']:.2f} s: in a song that is "
                     "usually the chorus or the drop")
    if m["last_sound"] is not None:
        lines.append(f"the sound ends at {m['last_sound']:.1f} s" + (f", fading over its last {m['fade_out']:.0f} s" if m["fade_out"] >= 2
                                                                    else ", on a hard stop"))
    return "\n".join(lines)


def nearest(times: list[float], marks: list[float]) -> list[tuple[float, float]]:
    """Each time moved to the closest mark, with how far it moved."""
    if not marks:
        raise ValueError("there is nothing to snap to")
    arr = np.array(marks)
    out = []
    for t in times:
        m = float(arr[int(np.argmin(np.abs(arr - t)))])
        out.append((round(m, 3), round(m - t, 3)))
    return out
