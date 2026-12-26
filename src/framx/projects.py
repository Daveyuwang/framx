"""Back up saved movies and restore independent, editable copies in a new folder."""

from contextlib import ExitStack
import hashlib
import os
from pathlib import Path
import tempfile

from .media import check_cancel
from . import drafts, edit, project_format as fmt, relink, render, storage, timeline, timeline_diff


def _destination(folder):
    path = Path(folder).expanduser().absolute()
    if os.path.lexists(path):
        raise ValueError(f"{path} already exists. Choose a new folder to keep both copies.")
    if not path.parent.is_dir():
        raise ValueError(f"Choose an existing parent folder for {path}.")
    return path.parent.resolve() / path.name


def _saved(movie):
    rec = relink._record(movie)
    if not rec.get("request") or rec.get("outside") or not rec.get("movie_hash") or not movie.is_file():
        raise ValueError(f"Open an unchanged, fully rendered framx edit for {movie.name}.")
    if rec["mtime"] != movie.stat().st_mtime_ns:
        raise ValueError(f"{movie.name} changed after it was saved. Open the saved version in Studio.")
    if pending := drafts.pending_movie(rec):
        raise ValueError(f"{Path(pending).name} has an unsaved draft. Save or discard it in Studio before backing up.")
    return rec


def _collect(selected):
    """Follow exact saved bases, never another cut that later took a parent's name."""
    movies, sources = {}, {}
    queue = list(selected)
    for path in queue:
        if path in movies:
            continue
        rec = movies[path] = _saved(Path(path))
        if pair := rec.get("revision"):
            queue.append(pair["base"]["output"])
        for row in [rec, *rec.get("history", [])]:
            if row.get("outside") or row.get("shots") or row.get("sequences") or any(
                    item.get("sequence") or item.get("link") for key in ("video", "overlays")
                    for item in row.get("timeline", {}).get(key, [])):
                raise ValueError(f"{path} uses outside edits, linked shots or numbered sequences. "
                                 "Save an edit from ordinary files first.")
            known = row.get("source_files") or {}
            if row is rec and set(relink._files(row["timeline"])) != known.keys():
                raise ValueError(f"No complete fingerprints for {path}. Run framx relink MOVIE --remember first.")
            for name, info in known.items():
                if sources.setdefault(name, info)["sha256"] != info["sha256"]:
                    raise ValueError(f"Two versions used different contents of {name}. Keep their originals separate.")
    return movies, sources


def _transcript(source, info, name):
    folder = edit.index_at(Path(source), *info["stamp"][2:4])
    if not (folder / "meta.json").is_file():
        return None
    index = {key: storage.read_json(folder / f"{key}.json") for key in fmt.INDEX_FILES
             if (folder / f"{key}.json").is_file()}
    meta = index["meta"]
    if meta.get("source") != source or meta.get("version") != edit.VERSION:
        raise ValueError(f"Reindex {source} before backing up its transcript.")
    # The user's name list and glossary can include people never mentioned in this recording.
    index["meta"] = {key: value for key, value in meta.items() if key in fmt.INDEX_META}
    index["meta"].update(source=name, cloud={"used": bool(meta.get("cloud", {}).get("used")), "restored": True})
    return index


def _rewrite(rec, outputs, media):
    """Rebase one movie, all its snapshots and both sides of its comparison, in either direction."""
    def version(row, fields):
        clean = {key: value for key, value in row.items() if key in fields}
        files = clean.get("source_files", {})
        return relink._rewrite_version(clean, {path: media[path] for path in files}, files)

    result = version(rec, fmt.FIELDS)
    result["history"] = [version(row, fmt.HISTORY_FIELDS) for row in rec.get("history", [])]
    path, stamp = outputs[rec["output"]]
    result.update(output=path, mtime=stamp)
    if first := rec.get("first_version"):
        result["first_version"] = outputs.get(first, (path, stamp))[0]
    if pair := rec.get("revision"):
        base, candidate = pair["base"], pair["candidate"]
        parent, when = outputs[base["output"]]
        result["revision"] = {**pair, "base": {**base, "output": parent, "version": str(when)},
                              "candidate": {**candidate, "version": str(stamp)}}
    return result


def _snapshot(selected, include_media):
    records, sources = _collect(selected)
    outputs, media, files = {}, {}, {}
    project = {"format": "framx", "version": fmt.VERSION, "include_media": include_media, "movies": {}, "media": {},
               "selected": [Path(p).name for p in selected]}
    for i, (path, rec) in enumerate(records.items(), 1):
        name = Path(path).name if path in selected else f"earlier/{i}/{Path(path).name}"
        if pair := rec.get("revision"):
            base = pair["base"]
            parent = records[base["output"]]
            if base["version"] != str(parent["mtime"]) or base["digest"] != parent["movie_hash"]:
                raise ValueError(f"An earlier version of {path} changed. Restore the saved original before packing it.")
            # A byte-identical copy can have its own modification time. _check verifies both movies in full.
            if pair["candidate"]["digest"] != rec["movie_hash"]:
                raise ValueError(f"{path} changed after its last comparison. Open the saved version in Studio.")
        outputs[path] = name, rec["mtime"]
        files[name] = Path(path)
    for i, (path, info) in enumerate(sources.items(), 1):
        name = f"media/{i}/{Path(path).name}"
        size, mtime = info["stamp"][2:4]
        media[path] = name, [0, 0, size, mtime, 0]
        entry = project["media"][name] = {"bytes": size, "sha256": info["sha256"]}
        if index := _transcript(path, info, name):
            entry["index"] = index
        if include_media:
            files[name] = Path(path)
    for path, rec in records.items():
        name = outputs[path][0]
        project["movies"][name] = {"bytes": files[name].stat().st_size, "edit": _rewrite(rec, outputs, media)}
    # A change of background, LUT or subtitle file can leave full paths in the comparison text.
    for item in project["movies"].values():
        if pair := item["edit"].get("revision"):
            parent = project["movies"][pair["base"]["output"]]["edit"]
            pair.update(timeline_diff.listed(timeline_diff.changes(parent, item["edit"])))
    return project, files


def _expected(data):
    for name, entry in data["movies"].items():
        yield name, entry["bytes"], entry["edit"]["movie_hash"]
    if data["include_media"]:
        for name, entry in data["media"].items():
            yield name, entry["bytes"], entry["sha256"]


def _check(data, files, root=None, cancel=None):
    errors, stamps = [], {}
    for name, size, digest in _expected(data):
        file = files[name]
        try:
            # A valid manifest inside a folder with a redirected file or subfolder is still unsafe.
            if file.is_symlink() or file.resolve() != file or root and not file.is_relative_to(root):
                errors.append(f"Unexpected link in {file}. Use a regular file inside the backup.")
            elif not file.is_file():
                errors.append(f"Missing file {file}. Restore the original.")
            else:
                stamp = stamps[name] = render._stamp(str(file))
                if not stamp or stamp[2] != size or relink._hash(file, cancel) != digest or render._stamp(str(file)) != stamp:
                    errors.append(f"{file} changed. Its size or SHA-256 does not match the saved edit.")
        except (OSError, RuntimeError) as error:
            errors.append(str(error))
    if errors:
        raise ValueError("\n".join(errors))
    return stamps


def _ensure_unchanged(files, stamps):
    for name, file in files.items():
        if file.resolve() != file or render._stamp(str(file)) != stamps[name]:
            raise ValueError(f"{file} changed during the copy. Try again.")


def _new_dir(path, undo):
    path.mkdir()
    undo.callback(path.rmdir)


def _copy(data, files, target, undo, cancel):
    """Exclusive creation also protects a destination another process creates after preflight."""
    _new_dir(target, undo)
    made = {target}
    for name, _, digest in _expected(data):
        dest = target / name
        for folder in reversed(dest.parents):
            if folder.is_relative_to(target) and folder not in made:
                _new_dir(folder, undo)
                made.add(folder)
        with files[name].open("rb") as src, dest.open("xb") as out:
            undo.callback(dest.unlink, missing_ok=True)
            while block := src.read(4 * 1024 * 1024):
                check_cancel(cancel)
                out.write(block)
        if relink._hash(dest, cancel) != digest:
            raise ValueError(f"Could not verify the copy of {name}. Check the drive and try again.")


def _result(data, target, dry_run, raw, expected):
    digest = hashlib.sha256(raw).hexdigest()
    if expected and digest != expected:
        raise ValueError("The project changed after the preview. Check it again.")
    movies = [str(target / name) for name in data["selected"]]
    return {"directory": str(target), "manifest_sha256": digest, "movie": movies[0], "movies": movies,
            "earlier": len(data["movies"]) - len(movies),
            "earlier_movies": [name for name in data["movies"] if name not in data["selected"]],
            "saves": sum(len(entry["edit"]["history"]) for entry in data["movies"].values()),
            "include_media": data["include_media"], "media": list(data["media"]),
            "transcripts": sum("index" in item for item in data["media"].values()),
            "bytes": sum(size for _, size, _ in _expected(data)), "dry_run": dry_run}


def backup(movie, directory, *, also=(), no_media=False, dry_run=False, expected=None, cancel=None):
    """Make a portable directory containing just the requested saved versions and their dependencies."""
    target = _destination(directory)
    selected = [str(Path(p).expanduser().resolve()) for p in (movie, *also)]
    data, files = _snapshot(selected, not no_media)
    raw = fmt.encode(data)
    result = _result(data, target, dry_run, raw, expected)
    stamps = _check(data, files, cancel=cancel)
    if not dry_run:
        with ExitStack() as undo:
            _copy(data, files, target, undo, cancel)
            _ensure_unchanged(files, stamps)
            if _snapshot(selected, not no_media)[0] != data:
                raise ValueError("A saved edit or transcript changed during backup. Try again.")
            check_cancel(cancel)
            with (target / fmt.MANIFEST).open("xb") as out:
                undo.callback((target / fmt.MANIFEST).unlink, missing_ok=True)
                out.write(raw)
            undo.pop_all()
    return {**result, "manifest": str(target / fmt.MANIFEST)}


def _originals(data, folder, backup, cancel):
    if data["include_media"] or not data["media"]:
        if folder is not None:
            raise ValueError("This project needs no separate sources. Omit --media.")
        return {}
    if folder is None:
        raise ValueError("This backup excludes the originals. Give --media FOLDER to find matching files.")
    root = Path(folder).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"{root} is not a folder.")
    if root.is_relative_to(backup):
        raise ValueError("Choose originals outside the backup so the restored project can work on its own.")
    missing = {name: {"stamp": [0, 0, item["bytes"]], "sha256": item["sha256"]} for name, item in data["media"].items()}
    found = relink._matches(root, missing, None, cancel=cancel, exclude=backup)
    if len({path for path, _ in found.values()}) != len(found):
        raise ValueError("Two originals would become one file. Use a backup that includes the media.")
    return found


def _indexes(data, media):
    indexes = {}
    for name, entry in data["media"].items():
        if not (index := entry.get("index")):
            continue
        path, stamp = media[name]
        folder = edit.index_at(Path(path), *stamp[2:4])
        meta = {**index["meta"], "source": path, "names": [], "glossary": [], "name_fixes": []}
        if folder.is_symlink():
            raise ValueError(f"Unexpected link in the transcript folder for {path}.")
        if os.path.lexists(folder):
            # A reference restore may use an already indexed original. Do not replace its corrections.
            local = storage.read_json(folder / "meta.json") or {}
            if local.get("source") != path or local.get("version") != edit.VERSION or any(
                    storage.read_json(folder / f"{key}.json") != index.get(key)
                    for key in ("words", "sentences", "fixes", "fillers")):
                raise ValueError(f"{path} has a different transcript. Use a separate copy of the recording.")
        else:
            indexes[folder] = {**index, "meta": meta}
    return indexes


def _available(data, target):
    for name in data["movies"]:
        path = target / name
        if os.path.lexists(storage.record_path(path)) or drafts._folder({"output": str(path)}).exists():
            raise ValueError(f"An edit or a draft already belongs to {path}. Choose a new folder.")


def _locations(names, root):
    return {name: (str(root / name), render._stamp(str(root / name))) for name in names}


def _publish(data, target, media, undo):
    outputs = {name: (str(target / name), (target / name).stat().st_mtime_ns) for name in data["movies"]}
    records = [_rewrite(entry["edit"], outputs, media) for entry in data["movies"].values()]
    with storage.locked():
        _available(data, target)
        for rec in records:
            if rec.get("source_files"):
                relink._check_files(rec)
        for folder, index in _indexes(data, media).items():
            folder.parent.mkdir(parents=True, exist_ok=True)
            _new_dir(folder, undo)
            for key, value in index.items():
                file = folder / f"{key}.json"
                storage.write_json(file, value, compact=True)
                undo.callback(file.unlink, missing_ok=True)
        # Publish only complete JSON files. Even a different library lock cannot replace an existing edit.
        storage.cache_dir().mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=storage.cache_dir()) as scratch:
            for rec in records:
                path = storage.record_path(rec["output"])
                file = Path(scratch) / path.name
                storage.write_json(file, rec)
                path.parent.mkdir(parents=True, exist_ok=True)
                storage.link(file, path)
                undo.callback(path.unlink, missing_ok=True)
        undo.pop_all()
        for rec in records:
            render.remember_movie(storage.record_path(rec["output"]), rec, keep_existing=True)


def read_manifest(root):
    manifest = root / fmt.MANIFEST
    if manifest.is_symlink() or not manifest.is_file():
        raise ValueError(f"Choose a framx backup folder containing a regular {fmt.MANIFEST} file.")
    raw = manifest.read_bytes()
    return raw, fmt.decode(raw)


def restore(backup, directory, *, media=None, dry_run=False, expected=None, expected_paths=None, cancel=None):
    """Validate the entire project first. The new edit never depends on the backup's location."""
    root = Path(backup).expanduser().resolve()
    target = _destination(directory)
    if target.is_relative_to(root):
        raise ValueError("Choose a folder outside the backup.")
    raw, data = read_manifest(root)
    result = _result(data, target, dry_run, raw, expected)
    _available(data, target)
    files = {name: root / name for name, _, _ in _expected(data)}
    stamps = _check(data, files, root, cancel)
    external = _originals(data, media, root, cancel)
    reconnected = {key: path for key, (path, _) in external.items()}
    if expected_paths is not None and expected_paths != reconnected:
        raise ValueError("Source files moved after the preview. Check their new locations before restoring.")
    sources = external or _locations(data["media"], root)
    _indexes(data, sources)
    for entry in data["movies"].values():
        rec = entry["edit"]
        for row in [rec, *rec["history"]]:
            check_cancel(cancel)
            known = row.get("source_files", {})
            paths = {key: sources[key] for key in known}
            request = relink._rewrite_version(row, paths, known)["request"]
            normalized = timeline.normalize(request)
            if relink._files(normalized) != sorted(path for path, _ in paths.values()):
                raise ValueError("The saved edit would open different files. Check the backup.")
            if row is rec and any(normalized[key] != rec["timeline"][key] for key in ("frames", "fps", "size", "duration")):
                raise ValueError(f"The saved timeline for {rec['output']} has a different size or timing. Check the backup.")
    if not dry_run:
        with ExitStack() as undo:
            _copy(data, files, target, undo, cancel)
            _ensure_unchanged(files, stamps)
            if read_manifest(root)[0] != raw:
                raise ValueError("The backup changed during restore. Try again.")
            check_cancel(cancel)
            _publish(data, target, external or _locations(data["media"], target), undo)
    return {**result, "relinked": reconnected}


def summary(action, result):
    lines = [f"Selected movies {len(result['movies'])}, earlier movies {result['earlier']}, earlier saves {result['saves']}.",
             f"Source files {len(result['media'])}, transcripts {result['transcripts']}. "
             f"Movies and media total {result['bytes']:,} bytes."]
    if result["dry_run"]:
        lines.extend([*result["movies"], *result["earlier_movies"]])
        if not result.get("relinked"):
            lines.extend(result["media"])
    lines += [f"{a} -> {b}" for a, b in result.get("relinked", {}).items()]
    if not result["include_media"] and result["media"] and action == "backup":
        lines.append("Originals excluded. Keep them for restore --media FOLDER.")
    if result["dry_run"]:
        lines.append("Dry run. Nothing copied.")
    elif action == "backup":
        lines.append(f"Backed up to {result['directory']}. Keep the whole folder together.")
    else:
        lines += ["Open in Studio or continue editing:", *result["movies"]]
    return "\n".join(lines)
