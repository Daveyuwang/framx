"""Session-scoped preview handles for the local editor's own sources and picked media."""
from collections import OrderedDict
from pathlib import Path
import json
import secrets
import shutil
import tempfile
import threading

from . import saved_comparison

TYPES = {
    ".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/mp4", ".webm": "video/webm",
    ".mkv": "video/x-matroska", ".avi": "video/x-msvideo", ".mpg": "video/mpeg", ".mpeg": "video/mpeg",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
    ".gif": "image/gif", ".bmp": "image/bmp", ".tif": "image/tiff", ".tiff": "image/tiff",
    ".heic": "image/heic", ".heif": "image/heif", ".avif": "image/avif",
    ".mp3": "audio/mpeg", ".wav": "audio/wav", ".aiff": "audio/aiff", ".m4a": "audio/mp4",
    ".aac": "audio/aac", ".flac": "audio/flac", ".ogg": "audio/ogg", ".opus": "audio/ogg",
}


class Sources:
    """Never accept a client-supplied path on a byte-range endpoint."""

    def __init__(self):
        self._lock = threading.Lock()
        self._files = OrderedDict()
        self._keys = {}

    def register(self, filename):
        if not filename or Path(filename).suffix.lower() not in TYPES:
            return None
        try:
            path = Path(filename).resolve(strict=True)
            if not path.is_file() or path.suffix.lower() not in TYPES:
                return None
            identity = (path, saved_comparison.stamp(path.stat()))
        except (OSError, RuntimeError):
            return None
        return self._handle(identity)

    def _handle(self, identity):
        with self._lock:
            if identity in self._keys:
                key = self._keys[identity]
                self._files.move_to_end(key)
                return key
            if len(self._files) >= 4096:
                _, expired = self._files.popitem(last=False)
                self._keys.pop(expired)
            key = secrets.token_urlsafe(18)
            self._files[key] = identity
            self._keys[identity] = key
            return key

    def lookup(self, key):
        """A file and its stamp when the handle was given out, or the pattern of a frame sequence, None and the sequence as JSON."""
        with self._lock:
            if key not in self._files:
                raise LookupError("Reopen the clip to load its source.")
            self._files.move_to_end(key)
            return self._files[key]

    def attach(self, state):
        added = [row for key in ("draft", "waiting") for row in _added((state.get(key) or {}).get("changes"))]
        for row in added:
            del row["media_id"]  # from the page that stored these changes
        for row in (*state["clips"], *state["overlays"], *state["audio"], *added):
            path, frames = row.get("source") or row.get("path"), row.get("sequence")
            if key := self._handle((Path(path), None, json.dumps(frames))) if frames else self.register(path):
                row["media_id"] = key
        return state

    def confirm(self, changes):
        """Before unsaved changes are stored: a file keeps its handle only when this server gave it out for that path."""
        for row in _added(changes):
            try:
                known = self.lookup(row["media_id"])[0] == Path(row.get("source") or row["path"]).resolve()
            except LookupError:
                known = False
            if not known:
                del row["media_id"]


def _added(changes):
    """The files that unsaved changes bring in."""
    return [row["set"] for track in ("clips", "overlays", "audio") for row in (changes or {}).get(track, ())
            if row["set"].get("media_id")]


def import_file(stream, name: str, count: int, root: Path):
    """File drops arrive as bytes, never as a local path. Keep the copy beside the user's projects."""
    from .media import probe
    if not name or name != Path(name).name or any(ord(c) < 32 or c in "\\:" for c in name):
        raise ValueError("Use a plain filename for dropped media.")
    if Path(name).suffix.lower() not in TYPES:
        raise ValueError("Drop a video, still picture or sound file.")
    if count <= 0:
        raise ValueError("This file is empty.")
    root.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(root).free < count + 2**20:
        raise ValueError("Not enough space to copy this file. Use the file picker to keep it in place.")
    folder = Path(tempfile.mkdtemp(prefix="Import ", dir=root))
    target = folder / name
    try:
        with target.open("xb") as writer:
            while count:
                block = stream.read(min(count, 1 << 20))
                if not block:
                    raise ValueError("The copy was interrupted. Drop the file again.")
                writer.write(block)
                count -= len(block)
        info = probe(target)
        if not (info.get("audio") or info.get("width")):
            raise ValueError("The file has no playable media.")
        return str(target.resolve())
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
