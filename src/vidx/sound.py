"""Sound: the mix a timeline asks for (placement, gains, fades, ducking under voices, loudness), and what a
piece of music is made of (tempo, beats, bars, sections), so an agent that cannot hear can cut to it."""
import hashlib
import json
import re
import subprocess
from fractions import Fraction
from pathlib import Path

import numpy as np

from .edit import CACHE
from .media import ffmpeg

RATE = 48000   # the mix
ARATE = 22050  # music analysis
HOP = 256
CEILING = -1.0  # dBFS the mix may peak at
LIMIT = 6.0     # dB the limiter may take off the loudest peaks to reach the loudness target


def decode(path, start=0.0, seconds=None, speed=1.0, reverse=False, rate=RATE, channels=2) -> np.ndarray:
    """Samples of a file's sound as float32, shaped (n, channels). `seconds` counts in the file, before speed."""
    af, s = [], speed
    while s > 2.0:
        af.append("atempo=2.0")
        s /= 2
    while s < 0.5:
        af.append("atempo=0.5")
        s *= 2
    if abs(s - 1) > 1e-6:
        af.append(f"atempo={s:.6f}")
    if reverse:
        af.append("areverse")
    args = [ffmpeg(), "-v", "error", "-ss", f"{max(0.0, start):.4f}"] + (["-t", f"{seconds:.4f}"] if seconds is not None else []) \
        + ["-i", str(path), "-vn", "-map", "0:a:0"] + (["-af", ",".join(af)] if af else []) \
        + ["-ac", str(channels), "-ar", str(rate), "-f", "f32le", "-"]
    r = subprocess.run(args, capture_output=True)
    if r.returncode:
        raise RuntimeError(f"ffmpeg could not decode the sound of {path}: {r.stderr.decode(errors='replace')[-300:]}")
    return np.frombuffer(r.stdout, dtype=np.float32).reshape(-1, channels).copy()


def fit(x: np.ndarray, n: int) -> np.ndarray:
    return x[:n] if len(x) >= n else np.concatenate([x, np.zeros((n - len(x), x.shape[1]), np.float32)])


def ramp(x: np.ndarray, fade_in: int, fade_out: int):
    """Linear fades over the first and last samples, in place."""
    a, b = min(fade_in, len(x)), min(fade_out, len(x))
    if a > 1:
        x[:a] *= np.linspace(0.0, 1.0, a, dtype=np.float32)[:, None]
    if b > 1:
        x[-b:] *= np.linspace(1.0, 0.0, b, dtype=np.float32)[:, None]


def gain(db: float) -> float:
    return float(10 ** (db / 20))


def duck_curve(voice: np.ndarray, by: float, attack: float, release: float) -> np.ndarray:
    """A gain per sample that drops `by` dB while the voice bus sounds: down over `attack` seconds, finished
    as the voice starts, and back up over `release` seconds once it has been quiet for a third of a second."""
    hop = RATE // 100
    n = len(voice) // hop
    if n < 2:
        return np.ones(len(voice), np.float32)
    mono = voice[:n * hop].mean(axis=1).reshape(n, hop)
    db = 20 * np.log10(np.sqrt((mono ** 2).mean(axis=1)) + 1e-9)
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
    g, cur = np.empty(n), 0.0
    for i in range(n):
        cur = max(target[i], cur - down) if target[i] < cur else min(target[i], cur + up)
        g[i] = cur
    curve = np.interp(np.arange(len(voice)), (np.arange(n) + 0.5) * hop, g)
    return (10 ** (curve / 20)).astype(np.float32)


def limit(x: np.ndarray, ceiling: float) -> tuple[np.ndarray, float]:
    """Hold the peaks at `ceiling` dBFS: the gain dips over the 5 ms before a peak that would pass it and comes
    back over about 100 ms. Returns the sound and the deepest dip in dB."""
    hop = RATE // 1000
    n = len(x) // hop
    if n < 12:
        return x, 0.0
    peak = np.abs(x[:n * hop]).max(axis=1).reshape(n, hop).max(axis=1)
    need = np.minimum(1.0, gain(ceiling) / np.maximum(peak, 1e-9))
    if need.min() >= 1.0:
        return x, 0.0
    pad = np.pad(need, 7, mode="edge")
    held = np.minimum.reduce([pad[k:k + n + 4] for k in range(11)])     # the lowest gain needed 5 ms either side
    held = np.convolve(held, np.ones(5) / 5, "valid")                    # reached by a 5 ms ramp
    g, cur, up = np.empty(n), 1.0, 1 - np.exp(-1 / 100)
    for i in range(n):
        cur = min(held[i], cur + (1.0 - cur) * up)
        g[i] = cur
    curve = np.interp(np.arange(len(x)), (np.arange(n) + 0.5) * hop, g).astype(np.float32)
    return x * curve[:, None], round(float(-20 * np.log10(g.min())), 1)


def measure(x: np.ndarray) -> tuple[float | None, float | None]:
    """Integrated loudness in LUFS (EBU R 128) and true peak in dBFS; None for silence."""
    r = subprocess.run([ffmpeg(), "-hide_banner", "-nostats", "-f", "f32le", "-ar", str(RATE), "-ac", "2", "-i", "-",
                        "-af", "ebur128=peak=true", "-f", "null", "-"], input=x.astype(np.float32).tobytes(), capture_output=True)
    text = r.stderr.decode(errors="replace")
    text = text[text.rfind("Summary:"):]
    i, p = re.search(r"I:\s+(-?[\d.]+) LUFS", text), re.search(r"Peak:\s+(-?[\d.]+) dBFS", text)
    loud = float(i[1]) if i else None
    return (loud if loud is not None and loud > -69 else None), (float(p[1]) if p else None)


WAVE = 20  # envelope points per second kept for the app's waveforms


def envelope(x: np.ndarray, start: int, total: int) -> np.ndarray:
    """The peak level of a placed sound in each 1/WAVE s of the output."""
    hop = RATE // WAVE
    out = np.zeros(total // hop + 1, np.float32)
    x = x[:max(0, total - start)]
    if len(x):
        pad = np.concatenate([np.zeros(start % hop, np.float32), np.abs(x).max(axis=1)])
        pad = np.concatenate([pad, np.zeros(-len(pad) % hop, np.float32)]).reshape(-1, hop).max(axis=1)
        out[start // hop:start // hop + len(pad)] = pad[:len(out) - start // hop]
    return out


def spans(on: np.ndarray, rate: float) -> list[list[float]]:
    """Runs of True as [start, end] in seconds."""
    edges = np.flatnonzero(np.diff(np.concatenate([[False], on, [False]]).astype(np.int8)))
    return [[round(a / rate, 2), round(b / rate, 2)] for a, b in zip(edges[::2], edges[1::2])]


def mix(n: dict) -> tuple[np.ndarray, dict]:
    """The whole sound of a normalized timeline as 48 kHz stereo, and what was done to it."""
    fps = Fraction(n["fps"])
    at = lambda frame: round(frame / fps * RATE)
    total = at(n["frames"])
    voice, other = np.zeros((total, 2), np.float32), np.zeros((total, 2), np.float32)
    click = RATE // 200  # 5 ms, so a hard cut does not click

    def place(bus, x, start):
        end = min(total, start + len(x))
        if end > start:
            bus[start:end] += x[:end - start]

    video = n["video"]
    for k, c in enumerate(video):
        if c["kind"] != "clip" or c["mute"]:
            continue
        s, e = at(c["start"]), at(c["start"] + c["frames"])
        x = fit(decode(c["source"], c["in"], c["out"] - c["in"], c["speed"], c["reverse"]), e - s) * gain(c["gain"])
        nxt = video[k + 1] if k + 1 < len(video) else None
        ramp(x, at(c["transition"]["frames"]) if c["transition"] else click,
             at(nxt["transition"]["frames"]) if nxt and nxt["transition"] else click)
        place(voice, x, s)
    waves = {"clips": envelope(voice, 0, total), "audio": []}
    for o in n["overlays"]:
        if o["kind"] == "media" and not o["mute"] and not o["still"]:
            x = decode(o["path"], o["in"], o["end"] - o["start"]) * gain(o["gain"])
            ramp(x, max(click, round(o["fade"] * RATE)), max(click, round(o["fade"] * RATE)))
            place(other, x, round(o["start"] * RATE))
    tracks = []
    for a in n["audio"]:
        need = round((a["end"] - a["start"]) * RATE)
        if a["loop"]:
            x = decode(a["source"], a["in"], None, a["speed"])
            x = np.tile(x, (need // max(1, len(x)) + 1, 1))[:need] if len(x) else np.zeros((need, 2), np.float32)
        else:
            x = fit(decode(a["source"], a["in"], (a["end"] - a["start"]) * a["speed"] + 0.1, a["speed"]), need)
        tracks.append(x)
        if a["role"] == "voice":  # voices first: the other tracks sit under them
            x *= gain(a["gain"])
            ramp(x, max(click, round(a["fade_in"] * RATE)), max(click, round(a["fade_out"] * RATE)))
            place(voice, x, round(a["start"] * RATE))
    spoken = measure(voice)[0] if any(a["under"] is not None for a in n["audio"]) else None
    stats = {"ducked": 0.0, "voices": spoken, "tracks": []}
    for a, x in zip(n["audio"], tracks):
        start, note = round(a["start"] * RATE), {"under": None, "ducks": []}
        if a["role"] != "voice":
            own = measure(x)[0] if a["under"] is not None and spoken is not None else None
            if own is not None:  # `under` dB below the voices while they play; a ducked track rises between them
                x *= gain(spoken - a["under"] - own + (a["duck"]["by"] if a["duck"] else 0.0) + a["gain"])
                note["under"] = a["under"]
            else:
                x *= gain(a["gain"])
            ramp(x, max(click, round(a["fade_in"] * RATE)), max(click, round(a["fade_out"] * RATE)))
            if a["duck"]:
                curve = duck_curve(voice, a["duck"]["by"], a["duck"]["attack"], a["duck"]["release"])[start:start + len(x)]
                x = x[:len(curve)] * curve[:, None]
                low = curve[::RATE // 100] < 0.99
                note["ducks"] = [[round(s + a["start"], 2), round(e + a["start"], 2)] for s, e in spans(low, 100)]
                stats["ducked"] = max(stats["ducked"], round(float(low.sum()) / 100, 1))
            place(other, x, start)
        waves["audio"].append(envelope(x, start, total))
        stats["tracks"].append(note)
    out = voice + other
    ramp(out, round(n["fade_in"] * RATE), round(n["fade_out"] * RATE))
    loud, peak = measure(out)
    stats.update(loudness=loud, peak=peak, target=n["loudness"], change=0.0, held_back=0.0, limited=0.0)
    if loud is not None and peak is not None:
        room = CEILING - peak  # what the peaks leave before the ceiling
        if n["loudness"] is None:
            change = min(0.0, room)
            out *= gain(change)
            stats.update(change=round(change, 2), loudness=round(loud + change, 1), peak=round(peak + change, 1))
        else:  # to the target; where the peaks are in the way, a limiter takes up to LIMIT dB off them
            change = min(n["loudness"] - loud, room + LIMIT)
            out *= gain(change)
            if change > room:
                out, stats["limited"] = limit(out, CEILING)
                loud2, peak2 = measure(out)
                again = min(n["loudness"] - loud2, LIMIT - stats["limited"]) if stats["limited"] < LIMIT else 0.0
                if again > 0.2:  # the limiter took some loudness with it: once more
                    out, more = limit(out * gain(again), CEILING)
                    change, stats["limited"] = change + again, round(stats["limited"] + more, 1)
                    loud2, peak2 = measure(out)
                if peak2 > CEILING:  # peaks between the samples, which the limiter does not see
                    out *= gain(CEILING - peak2)
                    change, loud2, peak2 = change + CEILING - peak2, loud2 + CEILING - peak2, CEILING
            else:
                loud2, peak2 = loud + change, peak + change
            stats.update(change=round(change, 2), held_back=round(n["loudness"] - loud2, 2), loudness=round(loud2, 1),
                         peak=round(peak2, 1))
    level = lambda env: [int(v) for v in np.clip(env * gain(stats["change"]) * 255, 0, 255).round()]
    stats["waves"] = {"clips": level(waves["clips"]), "audio": [level(w) for w in waves["audio"]]}
    return out, stats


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
    score = ac[lags] * np.exp(-0.5 * (np.log2(bpm / 120) / 1.0) ** 2)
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
    last = peaks[score[peaks] >= 0.5 * np.median(score[peaks])][-1]
    beats = [int(last)]
    while back[beats[-1]] >= 0:
        beats.append(int(back[beats[-1]]))
    beats = np.array(beats[::-1])
    strong = local[beats] > 0.5 * np.sqrt((local[beats] ** 2).mean())  # drop weak beats before the music starts and after it ends
    keep = np.flatnonzero(strong)
    return beats[keep[0]:keep[-1] + 1] if len(keep) else beats


def music(path) -> dict:
    """What a piece of music is made of, cached per file: tempo, beats, bars (4/4 assumed), sections by
    energy, loudness and how it ends."""
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"{path}: no such file")
    st = p.stat()
    cache = CACHE / "music" / (hashlib.sha1(f"{p}|{st.st_size}|{st.st_mtime_ns}|6".encode()).hexdigest()[:16] + ".json")
    if cache.exists():
        return json.loads(cache.read_text())
    x = decode(p, rate=ARATE, channels=1)[:, 0]
    duration, fr = len(x) / ARATE, ARATE / HOP
    onset, bass = onsets(x)
    period = tempo_period(onset)
    z = lambda v: v / v.std() if v.std() else v
    frames = track(z(onset) + 2 * z(bass), period)  # the bass carries the pulse: a kick outweighs an off-beat hat
    beats = [round(float((f * HOP + 512) / ARATE), 3) for f in frames]  # a frame is centred 512 samples in
    out = {"source": str(p), "duration": round(duration, 2), "tempo": None, "steady": None, "beats": beats, "bars": [],
           "sections": [], "loudness": None, "peak": None, "last_sound": None, "fade_out": 0.0}
    full = decode(p)
    out["loudness"], out["peak"] = measure(full)
    hop = RATE // 10
    env = 20 * np.log10(np.sqrt((full[:len(full) // hop * hop].mean(axis=1).reshape(-1, hop) ** 2).mean(axis=1)) + 1e-9)
    if len(env):
        top = np.percentile(env, 95)
        sounding = np.flatnonzero(env > top - 40)
        if len(sounding):
            out["last_sound"] = round(float((sounding[-1] + 1) / 10), 1)
            tail = env[:sounding[-1] + 1]
            below = np.flatnonzero(tail > top - 9)  # the last moment at near-full level
            out["fade_out"] = round(max(0.0, float((sounding[-1] - below[-1]) / 10)), 1) if len(below) else 0.0
    if len(beats) >= 8:
        gaps = np.diff(beats)
        out["tempo"] = round(float(60 * (len(beats) - 1) / (beats[-1] - beats[0])), 1)  # the average over the whole track
        out["steady"] = bool(np.std(gaps) / np.median(gaps) < 0.04)
        low = np.array([bass[max(0, f - 2):f + 3].max() for f in frames])  # the bar starts where the bass hits hardest
        phase = int(np.argmax([low[k::4].sum() for k in range(4)]))
        out["bars"] = beats[phase::4]
        # energy per beat, in dB under the loudest stretch; sections change where eight beats differ from the eight before
        edges = (np.array(beats + [min(duration, beats[-1] + float(np.median(gaps)))]) * ARATE).astype(int)
        level = np.array([10 * np.log10((x[a:b] ** 2).mean() + 1e-10) for a, b in zip(edges[:-1], edges[1:])])
        smooth = np.convolve(level, np.ones(4) / 4, "same")
        top = np.percentile(smooth, 95)
        starts = list(range(phase if phase else 4, len(level) - 4, 4))  # bar starts, as beat numbers
        jump = {k: abs(level[k:k + 8].mean() - level[max(0, k - 8):k].mean()) for k in starts}
        bounds = [0]
        for k in sorted(starts, key=lambda k: -jump[k]):  # the biggest changes first, none within two bars of another
            if jump[k] > 3.0 and all(abs(k - b) >= 8 for b in bounds):
                bounds.append(k)
        bounds = sorted(bounds) + [len(level)]
        for a, b in zip(bounds[:-1], bounds[1:]):
            rel = float(level[a:b].mean() - top)
            out["sections"].append({"s": beats[a], "e": round(float(edges[b] / ARATE), 2), "level": round(rel, 1),
                                    "energy": "loud" if rel > -3 else "medium" if rel > -9 else "quiet"})
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(out))
    return out


def music_text(m: dict) -> str:
    name = Path(m["source"]).name
    loud = f", {m['loudness']:.1f} LUFS, peak {m['peak']:.1f} dBFS" if m["loudness"] is not None else ", silent"
    if not m["tempo"]:
        return f"{name}: {m['duration']:.2f} s{loud}\nno steady beat found: place cuts by ear or by the sections of your own choosing"
    beats, gap = m["beats"], 60 / m["tempo"]
    lines = [f"{name}: {m['duration']:.2f} s, {m['tempo']:g} BPM ({'steady' if m['steady'] else 'the tempo drifts'}), "
             f"a beat every {gap:.3f} s{loud}",
             f"{len(beats)} beats from {beats[0]:.2f} to {beats[-1]:.2f} s. If cuts on every beat feel rushed, use the bars; "
             "if the tempo reads double or half of what the music feels like, use every second beat or the midpoints.",
             f"bars (every fourth beat; 4/4 assumed, the first beat of the bar is a guess), {len(m['bars'])}: "
             + " ".join(f"{b:.2f}" for b in m["bars"]),
             "all beats: " + " ".join(f"{b:.2f}" for b in beats),
             "sections by energy (dB under the loudest stretch):"]
    prev = None
    for s in m["sections"]:
        step = "" if prev is None else f", {'rises' if s['level'] > prev else 'drops'} {abs(s['level'] - prev):.0f} dB here"
        lines.append(f"  {s['s']:.2f}-{s['e']:.2f} {s['energy']} ({s['level']:+.0f} dB){step}")
        prev = s["level"]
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
