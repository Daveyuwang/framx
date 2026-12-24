"""The files framx keeps on this Mac: where they live, the lock its processes share, and JSON that is replaced in one step."""
import errno
import fcntl
import hashlib
import json
import os
import shutil
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

DATA = None  # a folder to use in this process instead of the one FRAMX_DATA names
_held = threading.local()


def data_dir() -> Path:
    """Where preferences, reviews, runs and app settings live."""
    return Path(DATA or os.environ.get("FRAMX_DATA") or Path.home() / "Library" / "Application Support" / "framx")


def cache_dir() -> Path:
    """Where indexes, renders, thumbnails and helpers live."""
    return Path(os.environ.get("FRAMX_CACHE") or Path.home() / ".cache" / "framx")


def record_path(output) -> Path:
    """Where render notes what it made, so the app and check_video know the timeline behind a file."""
    return cache_dir() / "renders" / (hashlib.sha1(str(Path(output).expanduser().resolve()).encode()).hexdigest()[:12] + ".json")


def library_overrides() -> dict[str, str]:
    """Carry an explicitly chosen library into another process, even from a different working directory."""
    return {key: str(folder.absolute()) for key, folder in (("FRAMX_DATA", data_dir()), ("FRAMX_CACHE", cache_dir()))
            if os.environ.get(key)}


@contextmanager
def locked():
    """Hold the data folder's lock. A thread that already holds it goes on without waiting, so a reader that takes
    the lock can run inside a writer that holds it."""
    if getattr(_held, "lock", False):
        yield
        return
    d = data_dir()
    d.mkdir(parents=True, exist_ok=True)
    with open(d / ".lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        _held.lock = True
        try:
            yield
        finally:
            _held.lock = False


def read_json(path: Path, empty=None):
    return json.loads(path.read_text()) if path.exists() else empty


def write_json(path: Path, obj, *, compact=False):
    """Replace a file in one step. Whoever reads it finds the old one or the new one, also while others write it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    form = {"ensure_ascii": False, "separators": (",", ":")} if compact else {"indent": 1}
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(json.dumps(obj, **form))
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def link(source, target):
    """Put a finished file at `target` too, never over a file that is there. Drives without hard links, such as exFAT, get a copy."""
    try:
        os.link(source, target)
    except OSError as err:
        if err.errno not in (errno.ENOTSUP, errno.EPERM, errno.ENOSYS, errno.EXDEV):
            raise
        open(target, "xb").close()
        try:
            shutil.copy2(source, target)
        except BaseException:
            Path(target).unlink(missing_ok=True)
            raise


def made(target: Path, make, room: float) -> Path:
    """A file of the cache. `make` writes it to the path it is given when it is missing. Its folder keeps about `room` bytes."""
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as folder:
            part = Path(folder) / target.name
            make(part)
            part.replace(target)
        prune((file for file in target.parent.glob("[!.]*.*") if file.suffix != ".json"), room)
    os.utime(target)
    return target


def prune(files, room: float, spare: float = 3600):
    """Remove those of a cache's files that were not used for the longest time once they take more than `room` bytes, each with the notes
    beside it. A file used in the last `spare` seconds stays."""
    for file in sorted(files, key=lambda file: file.stat().st_mtime, reverse=True):
        room -= file.stat().st_size
        if room < 0 and time.time() - file.stat().st_mtime > spare:
            for part in (file, file.with_suffix(".json")):
                part.unlink(missing_ok=True)
