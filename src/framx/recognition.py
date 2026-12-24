"""Local recognition results for the current export and its direct parent.

Only identical OCR inputs or PCM can share work. Never cache a verdict, joined
events, caption placement or a decision by the user.
"""
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import tempfile

from . import checks, index, storage

_LIMIT = 4 * 1024 * 1024


def _path(movie):
    return checks.cache_path(storage.record_path(movie)).with_suffix(".recognition.json")


def _key(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def speech_key(audio, lang):
    """Identify the exact signal, language, prompt, local model and decode settings."""
    from huggingface_hub import try_to_load_from_cache
    config = try_to_load_from_cache(index.ASR_MODEL, "config.json")
    if not isinstance(config, str):
        return None
    return _key("words-v1", hashlib.sha256(audio).hexdigest(), audio.dtype.str, len(audio), lang,
                index.PROMPTS.get(lang), index.ASR_MODEL, index.ASR_BITS, index.DECODE,
                Path(config).parent.name, importlib.metadata.version("mlx-whisper"))


def engine(binary, languages):
    return _key("vision-v1", os.uname().release, languages, hashlib.sha256(Path(binary).read_bytes()).hexdigest())


def image_keys(paths, binary, languages):
    reader = engine(binary, languages)
    for path in paths:
        yield _key(reader, hashlib.sha256(path.read_bytes()).hexdigest())


def frame_key(reader, movie_hash, frame, top):
    """One frame of a movie, from `top` down. A later movie can hold the same encoded picture."""
    return _key(reader, movie_hash, frame, top)


class Readings:
    def __init__(self, movie, record):
        self.path = _path(movie)
        self.prior = {}
        self.current = {}
        previous = ((record.get("revision") or {}).get("base") or {}).get("output")
        for path in ([_path(previous)] if previous else []) + [self.path]:
            try:
                if path.stat().st_size <= _LIMIT:
                    data = json.loads(path.read_text())
                    if isinstance(data, dict):
                        self.prior.update(data)
            except (OSError, ValueError):
                continue

    def get(self, key):
        if key in self.current:
            return self.current[key]
        entry = self.prior.get(key)
        if isinstance(entry, dict) and isinstance(entry.get("value"), list) and entry.get("digest") == _key(key, entry["value"]):
            self.current[key] = entry["value"]
            return entry["value"]

    def save(self):
        if not self.current:
            return
        # Stage and replace atomically. Concurrent checks may miss a hit, never see a partial file.
        try:
            data = json.dumps({key: {"value": val, "digest": _key(key, val)}
                               for key, val in self.current.items()}, separators=(",", ":"))
            if len(data) > _LIMIT:
                return
            self.path.parent.mkdir(exist_ok=True, parents=True)
            with tempfile.NamedTemporaryFile(mode="w", dir=self.path.parent, delete=False) as f:
                tmp = Path(f.name)
                try:
                    f.write(data)
                    f.flush()
                    tmp.replace(self.path)
                finally:
                    tmp.unlink(missing_ok=True)
        except OSError:
            pass
