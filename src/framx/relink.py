"""Reconnect a saved edit to the exact original files in a folder chosen by its owner."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading

from . import drafts, edit, media, render, review, sequence, storage, timeline


def _files(n):
    """Ordinary media and side inputs of the normalized timeline. A sequence pattern is not a single file."""
    paths = set()
    for row in [*n["video"], *n["audio"], *n["overlays"], n.get("caption_file") or {}]:
        for key in ("source", "image", "path", "background"):
            if row.get("sequence") and key in ("source", "path"):
                continue
            value = row.get(key)
            if isinstance(value, str) and value.startswith("/"):
                paths.add(value)
        if lut := (row.get("look") or {}).get("lut"):
            paths.add(lut)
    return sorted(paths)


def _hash(path, cancel=None, stop=None):
    digest = hashlib.sha256()
    with open(path, "rb") as src:
        while data := src.read(4 * 1024 * 1024):
            media.check_cancel(cancel)
            media.check_cancel(stop)
            digest.update(data)
    return digest.hexdigest()


def _cache(stamp):
    return storage.cache_dir() / "source-hashes" / ("-".join(map(str, stamp)) + ".json")


def _save_hash(stamp, digest):
    try:
        storage.write_json(_cache(stamp), digest)
    except OSError:
        pass  # this cache only saves the cost of reading the source again


def _fingerprint(path, stamp, cancel=None, stop=None):
    """Reuse a digest only for the same device, inode, size, modification time and change time."""
    try:
        cached = storage.read_json(_cache(stamp))
        if isinstance(cached, str) and len(cached) == 64:
            return cached
    except (OSError, ValueError):
        pass
    digest = _hash(path, cancel, stop)
    if render._stamp(path) != stamp:
        raise ValueError(f"{path} changed while reading it. Try again once it stops changing.")
    _save_hash(stamp, digest)
    return digest


@contextmanager
def recording(n, previous, cancel, skip):
    """Hash the originals alongside encoding. A preview has no saved project to reconnect."""
    files = {}
    inputs = {} if skip else {path: render._stamp(path) for path in _files(n)}
    old = (previous or {}).get("source_files", {})
    pending = []
    for path, stamp in inputs.items():
        if stamp and old.get(path, {}).get("stamp") == stamp:
            files[path] = old[path]
        elif stamp:
            pending.append((path, stamp))

    def identify():
        for path, stamp in pending:
            media.check_cancel(cancel)
            media.check_cancel(stop)
            try:
                digest = _fingerprint(path, stamp, cancel, stop)
            except OSError:
                continue  # if the render can use the earlier movie, a missing file must not prevent it
            files[path] = {"stamp": stamp, "sha256": digest}

    if pending:
        stop = threading.Event()
        with ThreadPoolExecutor(max_workers=1) as pool:
            work = pool.submit(identify)
            try:
                yield files
                work.result()
            finally:
                stop.set()
    else:
        yield files
    # Even a cached source may have changed while FFmpeg was reading it.
    for path, stamp in inputs.items():
        if render._stamp(path) != stamp:
            raise ValueError(f"{path} changed during rendering. Try again once it stops changing.")


def _matches(folder, missing, movie, *, cancel=None, exclude=None):
    """Look below one folder, never follow symlinks or select the finished movie as its own source."""
    if not missing:
        return {}
    by_size = {}
    for entry in missing.values():
        by_size.setdefault(entry["stamp"][2], set()).add(entry["sha256"])
    matches = {}

    def fail(error):
        raise error

    for base, folders, names in os.walk(folder, onerror=fail):
        if exclude and Path(base) == exclude.parent and exclude.name in folders:
            folders.remove(exclude.name)
        for name in names:
            media.check_cancel(cancel)
            path = Path(base) / name
            if path == movie or path.is_symlink() or not path.is_file():
                continue
            stamp = render._stamp(str(path))
            if not stamp or stamp[2] not in by_size:
                continue
            digest = _hash(path, cancel)
            if render._stamp(str(path)) != stamp:
                raise ValueError(f"{path} changed while reading it. Try again.")
            if digest in by_size[stamp[2]]:
                matches.setdefault(digest, []).append((str(path), stamp))
    changes, problems = {}, []
    for src, entry in missing.items():
        found = matches.get(entry["sha256"], [])
        if not found:
            problems.append(f"No byte-for-byte match for {src} in {folder}. Check the folder or restore the original.")
        elif len(found) > 1:
            problems.append(f"More than one match for {src}: {found[0][0]} and {found[1][0]}. Choose a narrower folder.")
        else:
            changes[src] = found[0]
    if problems:
        raise ValueError("\n".join(problems))
    return changes


def _rewrite(data, paths, stamps):
    """Replace only media references. A title, transcript or note may itself contain a path."""
    if isinstance(data, list):
        return [_rewrite(v, paths, stamps) for v in data]
    if not isinstance(data, dict):
        return data
    result = {}
    for key, value in data.items():
        if key in ("source", "image", "path", "background", "lut", "caption_file") and isinstance(value, str):
            # The saved request may use a home directory or a symlinked parent, e.g. /var on macOS.
            name = str(Path(value).expanduser().resolve()) if value not in paths and value.startswith(("/", "~/")) else value
            result[key] = paths.get(name, value)
        elif key == "shots" and isinstance(value, dict):  # selectable subtitles are pinned by file name
            names = {f"{kind} {json.dumps(old, ensure_ascii=False)}": f"{kind} {json.dumps(new, ensure_ascii=False)}"
                     for old, new in paths.items() for kind in ("freeze", "image")}
            names.update(paths)
            result[key] = {names.get(name, name): spans for name, spans in value.items()}
        elif key == "footage" and isinstance(value, list) and all(isinstance(v, int) for v in value):
            result[key] = stamps.get(tuple(value), value)
        else:
            result[key] = _rewrite(value, paths, stamps)
    return result


def _paths(row, changes, files):
    """An earlier edit at the same path may have used completely different footage."""
    if row.get("outside"):
        return {}
    known = row.get("source_files") or {}
    return {old: new for old, (new, _) in changes.items()
            if (old == new or new not in known) and known.get(old, {}).get("sha256") == files[old]["sha256"]}


def _rewrite_version(row, changes, files):
    use = _paths(row, changes, files)
    if not use:
        return row
    known = row["source_files"]
    stamps = {tuple(known[path]["stamp"][2:4]): changes[path][1][2:4] for path in use}
    revised = {key: _rewrite(value, use, stamps) if key in ("request", "timeline", "sound") else value
               for key, value in row.items()}
    if row.get("source") in use:
        revised["source"] = use[row["source"]]
    if row.get("corrected"):
        revised["corrected"] = [[use.get(path, path), *rest] for path, *rest in row["corrected"]]
    if row.get("settings") and row.get("timeline"):
        revised["settings"] = {**row["settings"], **render.media_labels(revised["timeline"])}
    revised["source_files"] = {
        use.get(path, path): {**entry, "stamp": changes[path][1]} if path in use else entry
        for path, entry in known.items()}
    return revised


def _indexes(changes, files):
    """Transcripts and word fixes are indexed by the old path, size and mtime. Never overwrite another transcript."""
    for old, (new, _) in changes.items():
        src = edit.index_at(Path(old), *files[old]["stamp"][2:4])
        if not (src / "meta.json").is_file():
            continue
        dst = edit.index_dir(new)
        if src == dst:
            continue
        meta = storage.read_json(src / "meta.json")
        if meta.get("source") != old:
            raise ValueError(f"{old}: the saved transcript belongs to another recording.")
        if dst.exists():
            same = (storage.read_json(dst / "meta.json") or {}).get("source") == new
            if not same or any(storage.read_json(src / name) != storage.read_json(dst / name)
                               for name in ("words.json", "sentences.json", "fixes.json")):
                raise ValueError(f"{new} already has a different index. Use a fresh location to keep both transcripts.")
            continue
        yield src, dst, {**meta, "source": new}


def _drafts(rec, revised, changes):
    """Carry unsaved work only for versions whose own source identity matched."""
    old_folder = drafts._folder(rec)
    if (old := rec.get("renamed")) and not Path(old).exists():
        old_folder = drafts._folder({"output": old})
    for before, after in zip([rec, *rec.get("history", [])], [revised, *revised.get("history", [])], strict=True):
        src = old_folder / f"{drafts.timeline_id(before)}.json"
        dst = drafts._folder(revised) / f"{drafts.timeline_id(after)}.json"
        if src != dst and src.is_file():
            paths = _paths(before, changes, rec.get("source_files") or {})
            data = _rewrite(storage.read_json(src), paths, {})
            if not dst.exists():
                yield dst, data
            elif storage.read_json(dst) != data:
                raise ValueError("There is a different unsaved draft for the new paths. Keep both locations separate.")


def _check_files(revised):
    for path, info in revised["source_files"].items():
        if render._stamp(path) != info["stamp"]:
            raise ValueError(f"{path} changed during relinking. Try again.")


def _record(movie):
    """A restored export can have the same path as a newer edit. Only Studio merges their histories."""
    rec = review.record(movie)
    here = storage.read_json(storage.record_path(movie))
    if here and (rec.get("renamed") or here.get("movie_hash") != rec.get("movie_hash")):
        raise ValueError("Another edit has this movie's name. Open this movie in Studio first.")
    return rec


def _commit(movie, stamp, rec, revised, changes, indexes):
    """Publish one atomic record only after each index and draft is available. Never replace existing user files."""
    target = storage.record_path(movie)
    staged = []
    with tempfile.TemporaryDirectory(dir=storage.cache_dir()) as scratch:
        for src, dst, meta in indexes:
            folder = Path(scratch) / dst.name
            folder.mkdir()
            for f in src.iterdir():
                if f.is_file() and not f.is_symlink() and f.suffix in (".json", ".npy") and not f.name.startswith("."):
                    shutil.copyfile(f, folder / f.name)
            storage.write_json(folder / "meta.json", meta)
            staged.append((folder, dst))
        with storage.locked():
            if render._stamp(str(movie)) != stamp or _record(movie) != rec:
                raise ValueError("The movie or its edit changed during relinking. Open it again.")
            _check_files(revised)
            created = []
            try:
                for folder, dst in staged:
                    if dst.exists():
                        raise ValueError(f"The index at {dst} changed. Try again.")
                    folder.rename(dst)
                    created.append(dst)
                for dst, data in _drafts(rec, revised, changes):
                    storage.write_json(dst, data)
                    created.append(dst)
                storage.write_json(target, revised)
            except BaseException:
                for dst in reversed(created):
                    if dst.is_dir():
                        shutil.rmtree(dst)
                    else:
                        dst.unlink(missing_ok=True)
                raise
            render.remember_movie(target, revised)


def relink(movie, folder=None, *, dry_run=False, remember=False):
    """Find all missing originals in one folder tree. The movie and the original media never change."""
    if remember == (folder is not None):
        raise ValueError("Give a folder to search, or use --remember before moving your original files.")
    if not remember:
        folder = Path(folder).expanduser().resolve()
        if not folder.is_dir():
            raise ValueError(f"{folder} is not a folder.")
    movie = Path(movie).expanduser().resolve()
    stamp = render._stamp(str(movie))
    rec = _record(movie)
    if (not stamp or not rec.get("request") or rec.get("outside") or rec.get("mtime") != stamp[3]
            or not rec.get("movie_hash") or rec["movie_hash"] != render._movie_hash(movie)):
        raise ValueError("Use an unchanged movie with its original framx edit.")
    for row in [*rec["timeline"]["video"], *rec["timeline"]["overlays"]]:
        if seq := row.get("sequence"):
            try:
                unchanged = sequence.inspect(seq, headers=False)["identity"] == seq["identity"]
            except ValueError:
                unchanged = False
            if not unchanged:
                raise ValueError(f"Restore the original numbered frames at {seq['pattern']}.")
    files = dict(rec.get("source_files") or {})
    missing, changes = {}, {}
    for path in _files(rec["timeline"]):
        current, expected = render._stamp(path), files.get(path)
        if current and not Path(path).is_file():
            raise ValueError(f"{path} is no longer a regular file. Restore the original before relinking.")
        if not expected:
            if not remember or not current:
                raise ValueError(f"No saved fingerprint for {path}. Restore the original, then run framx relink "
                                 "with --remember before moving it.")
            if current[3] / 1e9 > rec.get("rendered_at", stamp[3] / 1e9):
                raise ValueError(f"{path} is newer than the edit. Render again with the intended original.")
            files[path] = {"stamp": current, "sha256": _hash(path)}
        elif current is None:
            if remember:
                raise ValueError(f"Restore {path} before using --remember.")
            missing[path] = expected
        elif current != expected["stamp"]:
            if current[2] != expected["stamp"][2] or _hash(path) != expected["sha256"]:
                raise ValueError(f"{path} changed. Restore the original before relinking.")
            changes[path] = (path, current)
    if missing:
        changes.update(_matches(folder, missing, movie))
    names = [changes[path][0] if path in changes else path for path in files]
    if len(set(names)) != len(names):
        raise ValueError("Two sources would become one file. Keep a separate copy for each.")
    for row in [*rec["timeline"]["video"], *rec["timeline"]["overlays"]]:
        if row.get("link") and any(row.get(key) in changes for key in ("source", "image", "path")):
            raise ValueError("Restore the linked shot with its original project and shot record.")
    revised = _rewrite_version({**rec, "source_files": files}, changes, files)
    revised.pop("renamed", None)
    revised["history"] = [_rewrite_version(h, changes, files) for h in rec.get("history") or []]
    _check_files(revised)
    if changes and _files(timeline.normalize(revised["request"])) != sorted(names):
        raise ValueError("The saved edit would open different files. Restore its originals before relinking.")
    indexes = list(_indexes(changes, files))
    moved = {old: new for old, (new, _) in changes.items()}
    if dry_run:
        list(_drafts(rec, revised, changes))  # report any conflicts before writing
    elif changes or files != rec.get("source_files", {}):
        _commit(movie, stamp, rec, revised, changes, indexes)
        for path, info in revised["source_files"].items():
            if info != rec.get("source_files", {}).get(path):
                _save_hash(info["stamp"], info["sha256"])
    return {"movie": str(movie), "files": len(files), "relinked": moved, "dry_run": dry_run, "remember": remember}


def summary(result):
    lines = [f"{a} -> {b}" for a, b in result["relinked"].items()]
    if result["dry_run"]:
        lines.append("Dry run. Nothing changed.")
    elif result["remember"]:
        lines.append(f"Saved fingerprints for {result['files']} files.")
    elif lines:
        lines.append("Reopen the movie in Studio or continue it in chat. The movie is unchanged.")
    else:
        lines.append("All saved files are in place.")
    return "\n".join(lines)
