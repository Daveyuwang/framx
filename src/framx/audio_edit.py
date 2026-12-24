"""Acoustic cuts on the source clock, shared by the movie editor and sound-only delivery."""
import math
import os
from pathlib import Path
import re
import tempfile

import numpy as np

from . import delivery, edit, media, sound, storage, timeline

FORMATS = {".wav": lambda samples: ["-c:a", "pcm_s24le"], ".flac": lambda samples: ["-c:a", "flac"],
           ".m4a": lambda samples: sound.aac(samples, "192k"), ".mp3": lambda samples: ["-c:a", "libmp3lame", "-b:a", "192k"]}


def silence_settings(value):
    if value is True:
        value = {}
    if not isinstance(value, dict) or set(value) - {"threshold_db", "min_silence", "padding"}:
        raise ValueError("Use remove_silence=true or an object with threshold_db, min_silence and padding.")
    return {k: timeline.num(value.get(k, default), "remove_silence." + k, lo, hi)
            for k, default, lo, hi in (("threshold_db", -38., -100, -5), ("min_silence", .6, .05, 120),
                                       ("padding", .12, 0, 10))}


def trim(path, info, settings, *, audio_only=False, without=(), cancel=None):
    """Scan every channel in a single streaming pass. Never add opposite channels to assess silence. The ranges in
    `without` count as silent, so that a filler goes together with the pauses beside it."""
    if not info["audio"] or not info["duration"]:
        raise ValueError("Silence removal needs a recording with an audio stream and a duration.")
    duration, padding = info["duration"], settings["padding"]
    db, minimum = settings["threshold_db"], settings["min_silence"]
    # The filter switches on whole blocks of samples, so start one block early.
    muted = f"volume=0:enable='{media.added([f'between(t,{a - .03:.3f},{b})' for a, b in without])}'," if without else ""
    command = [media.ffmpeg(), "-nostdin", "-nostats", "-xerror", "-hide_banner", "-i", str(path),
               "-map", "0:a:0", "-af", f"{muted}silencedetect=noise={db:g}dB:duration={minimum:g}",
               "-map_metadata", "-1", "-f", "null", "-"]
    result = media.capture(command, cancel=cancel, text=True)
    if result.returncode:
        raise ValueError("Could not measure quiet passages. " + result.stderr[-300:])
    events = re.findall(r"^\[(?:Parsed_)?silencedetect[^\]]*\]\s+silence_(start|end):\s*([-+.eE0-9]+)", result.stderr, re.M)
    if events and events[-1][0] == "start":
        events.append(("end", str(duration)))
    if any(kind != ("end" if i%2 else "start") for i, (kind, _) in enumerate(events)):
        raise ValueError("The audio decoder returned incomplete silence boundaries. Check the source.")
    # Only take whole quiet frames. Preserve extra samples rather than rounding into speech.
    rate = (info.get("fps") or 30) if not audio_only else sound.RATE
    gaps = []
    for (_, raw_start), (_, raw_end) in zip(events[::2], events[1::2]):
        start, end = max(0., float(raw_start)), min(duration, float(raw_end))
        if start == 0 and end >= duration-.015:
            raise ValueError(f"The entire recording falls below {db:g} dB. Lower threshold_db to keep quieter sounds.")
        left = 0 if not start else math.ceil((start+padding)*rate-1e-7)/rate
        right = duration if end >= duration-.015 else math.floor((end-padding)*rate+1e-7)/rate
        # Protect a brief sound at either edge even when the caller chooses zero padding.
        if left and left - (gaps[-1][1] if gaps else 0) < max(.021, 1/rate):
            left += max(.021, 1/rate)
        if right < duration and duration-right < max(.021, 1/rate):
            right -= max(.021, 1/rate)
        if right-left >= .02:
            gaps.append([round(left, 6), round(right, 6)])
    return gaps


def deliver(path, output, info, version, gaps, settings, clean, target, dry_run, cancel):
    """Expose the same edit boundaries for audio files without manufacturing a picture or a transcript."""
    cuts = edit.without_ranges(gaps, info["duration"])[0] if gaps else [[0., info["duration"]]]
    length = math.fsum(b-a for a,b in cuts)
    result = {"audio_only": True, "output": str(output), "input": str(path), "input_version": version,
              "duration": round(length, 6), "cuts": cuts, "removed": gaps, "voice_clean": bool(clean),
              "remove_silence": settings, "status": "planned"}
    if not info["audio"] or not info["duration"]:
        raise ValueError("Give an input with a playable audio track.")
    if os.path.lexists(output):
        raise ValueError("Choose a new output name for this audio edit.")
    if dry_run:
        return result
    media.check_cancel(cancel)
    output.parent.mkdir(parents=True, exist_ok=True)
    samples = sound.decode(path, cancel=cancel)
    parts = []
    for a, b in cuts:
        piece = samples[round(a * sound.RATE):round(b * sound.RATE) if b < info["duration"] else None]
        if not len(piece):
            raise ValueError("The requested interval has no decoded audio.")
        if gaps:
            ramp = min(len(piece)//2, sound.RATE//200)
            sound.ramp(piece, ramp if a else 0, ramp if b < info["duration"] else 0)
        parts.append(piece)
    x = parts[0] if len(parts) == 1 else np.concatenate(parts)
    del parts, samples, piece
    if clean:
        x = sound.clean_voice(x, cancel=cancel)
    stats = {}
    x = sound.master(x, target, stats, cancel=cancel)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        staged = Path(tmp)/("mix" + output.suffix.lower())
        command = [media.ffmpeg(), "-nostdin", "-v", "error", "-f", "f32le", "-ar", str(sound.RATE), "-ac", "2",
                   "-i", "-", *FORMATS[staged.suffix](len(x)), str(staged)]
        write = media.capture(command, input=memoryview(x.ravel()).cast("B"), cancel=cancel)
        if write.returncode:
            raise ValueError("Cannot encode the audio. " + write.stderr.decode(errors="replace")[-300:])
        length = len(x)/sound.RATE
        del x
        meta = media.probe(staged, cancel=cancel)
        # AAC and MP3 encoders may pad the last packet.
        heard = sound.decode(staged, cancel=cancel)
        if not meta["audio"] or abs(len(heard)/sound.RATE - length) > .05:
            raise RuntimeError("Decoded audio differs from the selected duration.")
        loud, peak = sound.measure(heard, cancel=cancel)
        stats.update(loudness=loud, peak=peak)
        delivery.version(path, version)
        media.check_cancel(cancel)
        storage.link(staged, output)
    result.update(status="ready", media=meta, duration=round(length, 6), version=delivery.version(output), audio=stats)
    return result
