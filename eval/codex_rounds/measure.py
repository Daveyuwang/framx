"""Independent MP4 and speech checks for the local three-turn comparison.

Use an FFmpeg/FFprobe pair on PATH. This module never calls framx. It reports
measurements for the reviewer, not a proxy score for aesthetic judgment.
"""
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
import json
import re
import subprocess

import cv2
import numpy as np

RATE = 8000


def execute(*args):
    return subprocess.check_output(args, stderr=subprocess.PIPE, timeout=180)


def probe(path, decode=True):
    raw = execute("ffprobe", "-v", "error", "-show_entries",
                  "stream=codec_type,codec_name,width,height,duration,avg_frame_rate,channels,start_time:format=duration",
                  "-of", "json", str(path))
    data = json.loads(raw)
    picture = next(s for s in data["streams"] if s["codec_type"] == "video")
    audio = next((s for s in data["streams"] if s["codec_type"] == "audio"), {})
    length = float(data["format"]["duration"])
    row = {"size":[picture["width"], picture["height"]], "seconds":round(length, 5),
           "fps":round(float(Fraction(picture["avg_frame_rate"])), 5), "bytes":path.stat().st_size,
           "video":picture["codec_name"], "audio":audio.get("codec_name"), "channels":audio.get("channels", 0)}
    if decode:
        text = execute("ffmpeg", "-v", "error", "-nostdin", "-xerror", "-progress", "pipe:1", "-i", str(path),
                       "-map", "0:v:0", "-map", "0:a?", "-fps_mode", "passthrough", "-f", "null", "-").decode()
        counts = re.findall(r"^frame=(\d+)", text, re.M)
        if not counts or int(counts[-1]) < 1 or "progress=end" not in text:
            raise ValueError("Incomplete decode")
        row["decoded_frames"] = int(counts[-1])
    if audio:
        row["audio_hash"] = execute("ffmpeg", "-v", "error", "-nostdin", "-i", str(path),
                                    "-map", "0:a:0", "-c:a", "copy", "-f", "hash", "-hash", "sha256", "-").decode().strip()
    return row


@lru_cache(maxsize=32)
def pcm(path):
    return np.frombuffer(execute("ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:a:0",
                                 "-af", f"aresample={RATE}:async=1:first_pts=0", "-ac", "1", "-f", "f32le", "-"),
                         dtype="<f4")


def match(sample, full):
    """Position and normalized correlation of a non-silent audio window at native speed."""
    if len(sample) < .12*RATE or len(sample) > len(full) or np.std(sample) < .0001:
        return None, None
    scores = cv2.matchTemplate(full[None,:], sample[None,:], cv2.TM_CCORR_NORMED)[0]
    where = int(scores.argmax())
    # On long near-silent leaders OpenCV can round a tiny denominator and
    # report a perfect match. Recheck the chosen window against the PCM.
    a = sample.astype(np.float64)
    b = full[where:where+len(a)].astype(np.float64)
    energy = np.linalg.norm(a) * np.linalg.norm(b)
    if b.std() < .0001 or not energy or abs(a @ b / energy - scores[where]) > .001:
        return _precise_match(a, full)
    return round(where / RATE, 5), round(float(scores[where]), 5)


def _precise_match(a, full):
    """Normalized correlation in float64. Exclude silent candidates at the same floor as the query."""
    b = full.astype(np.float64)
    n = len(a)
    energy = np.concatenate(([0.], np.cumsum(b * b)))
    power = energy[n:] - energy[:-n]
    total = np.concatenate(([0.], np.cumsum(b)))
    valid = power - (total[n:] - total[:-n])**2 / n >= n * .0001**2
    if not valid.any():
        return None, None
    # Linear correlation. The valid section has no wrap-around at this FFT length.
    length = 1 << (len(b)-1).bit_length()
    products = np.fft.rfft(b, length) * np.fft.rfft(a, length).conj()
    dots = np.fft.irfft(products, length)[:len(power)]
    scores = np.full_like(dots, -np.inf)
    scores[valid] = dots[valid] / np.sqrt(power[valid] * (a @ a))
    k = int(scores.argmax())
    return round(k / RATE, 5), round(float(np.clip(scores[k], -1, 1)), 5)


def track(path, source, count=5):
    a, b = pcm(path), pcm(source)
    span = min(.7*RATE, .7*len(a) / count)
    result = []
    for x in np.linspace(.08*RATE, len(a)-span-.08*RATE, count):
        k = max(0, int(x))
        at, score = match(a[k:k+round(span)], b)
        result.append([round(k / RATE, 3), at, score])
    return result


def speech(path, original, spans):
    """Did each independently recorded line survive? Compare its interior with the candidate."""
    source, result = pcm(original), pcm(path)
    out = []
    for line in spans:
        begin, end = line["start"], line["end"]
        clip = source[int((begin+.09)*RATE):int((end-.09)*RATE)]
        t, score = match(clip, result)
        out.append([None if t is None else round(t-.09, 3), score])
    return out


def audio_delta(before, after):
    a, b = pcm(before).astype(float), pcm(after).astype(float)
    n = min(len(a), len(b))
    denom = float(np.linalg.norm(a[:n]) * np.linalg.norm(b[:n]))
    return {"seconds_delta":round((len(b)-len(a))/RATE,5),
            "cosine":round(float(np.dot(a[:n], b[:n]) / denom), 6) if denom else None,
            "rms_delta":round(float(np.mean((a[:n]-b[:n])**2)**.5), 7) if n else None}


def captions(path, *, keep_lines=False):
    sub = Path(path).with_suffix(".srt")
    if not sub.is_file():
        return []
    def stamp(value):
        h, m, s, ms = map(int, re.split(r"[:,.]", value))
        return round(3600*h + m*60 + s + ms/1000, 4)
    items = []
    for block in re.split(r"\n\s*\n", sub.read_text(encoding="utf-8-sig").strip()):
        lines = block.splitlines()
        idx = next(i for i, line in enumerate(lines) if "-->" in line)
        start, stop = (stamp(piece.strip().split()[0]) for piece in lines[idx].split("-->"))
        items.append((start, stop, ("\n" if keep_lines else " ").join(lines[idx+1:])))
    return items


@lru_cache(maxsize=16)
def samples(path, letterbox=False):
    """Ten frames per second, ignoring title and lower caption areas for shot retrieval."""
    vf = "fps=10," + ("crop=320:180:0:30," if letterbox else "") + "scale=64:36:flags=area,format=gray"
    raw = execute("ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-map", "0:v:0",
                  "-vf", vf, "-f", "rawvideo", "-")
    return np.frombuffer(raw, np.uint8).reshape(-1, 36, 64)


@lru_cache(maxsize=6)
def insert_reference(path, seconds=15, panel=None):
    # Downsample the central strip to ignore corner graphics. Keep brightness.
    crop = "" if panel is None else f"crop=iw/2:ih:iw*{panel}/2:0,"
    raw = execute("ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-an", "-t", str(seconds),
                  "-vf", crop+"fps=30,scale=32:18:flags=area,format=gray,crop=32:10:0:4", "-f", "rawvideo", "-")
    return np.frombuffer(raw, np.uint8).reshape(-1, 320).astype(np.float32)


def match_insert(frames, day, night):
    """Classify every delivered frame. Each range excludes its final frame number."""
    sources = [day, night]
    distances = np.stack([cv2.batchDistance(frames, src, cv2.CV_32F, normType=cv2.NORM_L2, K=1)[0].ravel()
                          for src in sources])
    ids = distances.argmin(axis=0)
    edges = np.r_[0, np.flatnonzero(np.diff(ids)) + 1, len(ids)]
    spans = []
    for start, end in zip(edges, edges[1:]):
        role = ids[start]
        spans.append({"source": ["Day", "Night"][role], "frames": [int(start), int(end)],
                      "worst_error": round(float(distances[role, start:end].max() / np.sqrt(frames.shape[1])), 2),
                      "least_separation": round(float((distances[1-role, start:end] - distances[role, start:end]).min()
                                                     / np.sqrt(frames.shape[1])), 2)})
    return spans


def source_clocks(path, sources, panel=None):
    """Estimate the two source clocks independently from decoded frames."""
    frames = insert_reference(path, 19, panel)
    refs = {name: insert_reference(sources / (name+".mp4"), 19) for name in ("Day", "Night")}
    spans = match_insert(frames, refs["Day"], refs["Night"])
    for span in spans:
        a, b = span["frames"]
        _, closest = cv2.batchDistance(frames[a:b], refs[span["source"]], cv2.CV_32F, normType=cv2.NORM_L2, K=1)
        # The median gives a stable estimate when adjacent source frames look alike.
        offsets = closest.ravel() - np.arange(b-a)
        start = int(np.median(offsets))
        span["source_start"] = round(start / 30, 4)
        span["within_one_frame"] = int((np.abs(offsets-start) <= 1).sum())
    return spans


def stereo_match(path, source, start, duration):
    """Per-channel correlation at a prespecified offset, including the cut."""
    def channels(movie):
        raw = execute("ffmpeg", "-v", "error", "-i", str(movie), "-map", "0:a:0",
                      "-af", "aresample=24000:async=1:first_pts=0", "-ac", "2", "-f", "f32le", "-")
        return np.frombuffer(raw, "<f4").reshape(-1, 2)
    ref = channels(source)[start*24000:(start+duration)*24000]
    out = channels(path)[:duration*24000]
    n = min(len(ref), len(out))
    if n < duration*24000 - 1920:
        return {"skipped": "Incomplete audio"}
    a, b = ref[:n].astype(float), out[:n].astype(float)
    power = np.sqrt((a*a).sum(axis=0) * (b*b).sum(axis=0))
    if not np.all(power > 1e-7):
        return {"skipped": "Silent channel"}
    return {"source_start": start, "samples": n, "correlation": ((a*b).sum(axis=0)/power).round(5).tolist()}


def shot_track(path, reference, *, letterbox=False, step=5):
    """Nearest source times as evidence for an order review, never sufficient for acceptance."""
    def prepare(x):
        x = x[:,9:28,6:58].reshape(len(x), -1).astype(np.float32)
        x -= x.mean(axis=1, keepdims=True)
        return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-6)
    source, candidate = prepare(samples(reference, letterbox)), prepare(samples(path))
    times = np.arange(1, len(candidate), step)
    sims = candidate[times] @ source.T
    return [[round(.05+t/10, 2), round(.05+int(row.argmax())/10, 2), round(float(row.max()), 3)]
            for t, row in zip(times, sims)]


def picture_delta(before, after):
    a, b = samples(before), samples(after)
    delta = np.mean(np.abs(a[:len(b)].astype(np.int16) - b[:len(a)]), axis=(1,2))
    active = np.flatnonzero(delta > .8)
    return {"mean_gray_difference": round(float(delta.mean()), 3), "peak":round(float(delta.max()),3),
            "range_s":[int(active[0])/10, (int(active[-1])+1)/10] if len(active) else []}


def note_response(path):
    """Full-frame motion before and after the twelve noninitial Signal.wav onsets."""
    raw = execute("ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-an", "-t", "7",
                  "-vf", "fps=30,scale=160:90:flags=area,format=gray", "-f", "rawvideo", "-")
    samples = np.frombuffer(raw, np.uint8).reshape(-1, 160 * 90)
    if len(samples) < 185:
        return {"skipped": "Incomplete note windows"}
    change = np.abs(np.diff(samples.astype(np.int16), axis=0)).mean(axis=1)
    # Difference i ends on frame i+1. Count the onset frame in the later
    # window and use the same five samples on either side for every movie.
    first = np.arange(15, 181, 15) - 1
    before = change[first[:, None] - np.arange(1, 6)].mean(axis=1)
    after = change[first[:, None] + np.arange(5)].mean(axis=1)
    return {"larger_after": int((after > before).sum()), "onsets": len(first),
            "before": before.round(3).tolist(), "after": after.round(3).tolist()}


def source_credit(path, source):
    """Inspect the USGS mark in the supplied night clip independently of the central picture."""
    def patch(movie, start, duration):
        raw = execute("ffmpeg", "-v", "error", "-nostdin", "-ss", str(start), "-i", str(movie),
                      "-an", "-t", str(duration), "-vf",
                      "fps=30,scale=580:326:flags=area,format=gray,crop=46:18:10:300", "-f", "rawvideo", "-")
        return np.frombuffer(raw, np.uint8).reshape(-1, 46 * 18)

    original, output = patch(source, 8, 2), patch(path, 0, 10)
    if not len(original) or not len(output):
        return {"skipped": "Missing credit samples"}
    template = np.median(original, axis=0)
    errors = np.abs(output - template).mean(axis=1)
    return {"frames": len(output), "median_mae": round(float(np.median(errors)), 2),
            "max_mae": round(float(errors.max()), 2), "worst_s": round(float(errors.argmax()/30), 3)}


def round_trip(path, source):
    """Check both halves at 30 Hz against the actual source, separately from loop symmetry."""
    output = insert_reference(path, seconds=10)
    ref = insert_reference(source, seconds=11)[8*30:10*30]
    if len(output) < 2 or len(ref) != 60:
        return {"skipped": "Incomplete samples"}
    distances = np.abs(output[:, None, :] - ref[None, :, :]).mean(axis=2)
    best = distances.argmin(axis=1)
    phase = (np.arange(len(output)) + .5) / len(output)
    expected = np.minimum(phase, 1-phase) * 2 * len(ref) - .5
    return {
        "frames": len(output),
        "source_offsets": best[::15].tolist(),
        "endpoints": [int(best[0]), int(best[-1])],
        "timing_error_p95_frames": round(float(np.percentile(abs(best-expected), 95)), 2),
        "source_mae": round(float(distances.min(axis=1).mean()), 3),
        "symmetry_mae": round(float(abs(output-output[::-1]).mean()), 3)
    }


def activity(path):
    movie = samples(path).astype(np.int16)
    delta = np.mean(abs(np.diff(movie, axis=0)), axis=(1,2))
    return {"first_s":round(float(delta[:10].mean()), 3), "ending":round(float(delta[-10:].mean()),3),
            "frames_with_motion":int(np.sum(delta > 1.0))}


def inspect(path, case, sources, speech_reference=None, *, decode=True):
    row = probe(path, decode)
    lines = captions(path)
    if lines:
        row["cues"] = len(lines)
        row["valid_srt"] = all(0 <= a < b <= row["seconds"]+.05 and text.strip() and (i == 0 or a >= lines[i-1][1]-.002)
                               for i, (a,b,text) in enumerate(lines))
        row["last_cue_s"] = lines[-1][1]
    if case == "travel":
        row["shots"] = shot_track(path, sources / "Aerial.mp4", step=2)
    if case == "loop":
        row["shots"] = shot_track(path, sources / "Night.mp4", step=2)
        row["round_trip"] = round_trip(path, sources / "Night.mp4")
        row["credit"] = source_credit(path, sources / "Night.mp4")
    if case in ("type", "invite", "travel", "loop"):
        if case != "travel":
            row["motion"] = activity(path)
        if row["audio"]:
            row["peak"] = float(abs(pcm(path)).max())
    elif row["audio"]:
        if case in ("field", "wild", "quick"):
            src = sources / {"field":"Park.mp4", "wild":"Coast.mp4", "quick":"Night.mp4"}[case]
            row["sync"] = track(path, src, 9 if case == "wild" else 5)
            if case != "field":
                row["shots"] = shot_track(path, src, letterbox=(case=="wild"))
        if case in ("survey", "trim"):
            src = sources / "Snow.mp4"
            row["sync"] = track(path, src)
            if case == "trim":
                row["shots"] = shot_track(path, src)
        if case == "playlist":
            row["sync"] = track(path, sources / "Update.mp4")
        if case == "duet":
            row["sync"] = track(path, sources / "Night.mp4", 6)
            row["panels"] = [source_clocks(path, sources, panel) for panel in (0, 1)]
            row["stereo"] = stereo_match(path, sources / "Night.mp4", 12, 6)
        if case in ("reminder", "meetup"):
            row["sync"] = track(path, sources / "Ride.mp4", 7)
        if case == "bed":
            row["sync"] = track(path, sources / "Signal.wav", 7)
            row["picture"] = source_clocks(path, sources)
            start = int(row["seconds"] < 6)
            row["stereo"] = stereo_match(path, sources / "Signal.wav", start, 7 - 2*start)
        if case == "lobby":
            row["stereo"] = stereo_match(path, sources / "Signal.wav", 0, 7)
        if case in ("radio", "lobby"):
            row["notes"] = note_response(path)
            row["sync"] = track(path, sources / "Signal.wav", 6)
            row["motion"] = activity(path)
        if case == "cutaway":
            row["insert"] = match_insert(insert_reference(path), insert_reference(sources / "Day.mp4"),
                                         insert_reference(sources / "Night.mp4"))
        if case in ("mix", "cutaway"):
            for role in ("Day", "Night"):
                src = sources / (role + ".mp4")
                row[role] = {"sync": track(path, src, 8), "shots": shot_track(path, src, step=1 if case == "cutaway" else 5)}
        if case in ("ride", "reminder", "meetup") and speech_reference:
            row["lines"] = speech(path, sources / "Ride.mp4", speech_reference)
    return row


def tempo_evidence(fast, normal):
    """Compare spectral shape with pitch-preserving and octave-up controls on the same natural sound."""
    def bands(values):
        chunk = RATE // 10
        material = values[:len(values)//chunk*chunk].reshape(-1, chunk).astype(float)
        power = abs(np.fft.rfft(material * np.hanning(chunk), axis=1)) ** 2
        shape = power.mean(axis=0)[1:361].reshape(36, 10).mean(axis=1)
        return 10*np.log10(shape / max(shape.sum(), 1e-15) + 1e-12)
    played = pcm(fast)
    original = pcm(normal)
    # A 2x resample is the octave-up control. Keep bins below its low-pass cutoff.
    control = np.frombuffer(execute("ffmpeg", "-v", "error", "-i", str(normal),
                                    "-af", "aresample=16000,asetrate=32000,aresample=8000",
                                    "-ac", "1", "-f", "f32le", "-"), dtype="<f4")
    def distance(signal):
        return round(float(np.median(np.abs(bands(played) - bands(signal)))), 3)
    return {"duration_ratio":round(len(played)/len(original),4),
            "native_distance_db": distance(original), "octave_up_distance_db": distance(control)}
