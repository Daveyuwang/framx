"""The portable part of a saved edit. Only manifest entries may name files in a project."""

import hashlib
import json
from pathlib import Path
import re
import unicodedata

from . import edit, render, timeline

MANIFEST = "framx.json"
VERSION = 1
INDEX_FILES = ("meta", "words", "sentences", "shots", "fixes", "fillers")
INDEX_META = frozenset("""
    duration audio width height fps alpha starts hdr matrix half_colour primaries format own_times stored still
    pause_breaks n_sentences version framx language language_detected other_languages speech sounds n_words
    n_shots tagged speech_seconds unsure_words
""".split())
# No reviews, jobs, credentials, draft state or paths to caches. Earlier versions have their own requests.
FIELDS = frozenset("""
    output mtime rendered_at by framx source timeline request cues source_files corrected word_events written typed_subtitles srt_hash
    title_edit_points dialogue cuts joins findings card text_spans caption_box patched_title movie_hash reused sound
    settings layout took next_version history revision first_version comparison
""".split())
HISTORY_FIELDS = frozenset("id time by duration size clips request source_files typed_subtitles".split())


def _require(ok, what):
    if not ok:
        raise ValueError(f"Invalid framx backup. Check {what}.")


def _name(path, prefix=""):
    """The only paths we accept are a single filename after a prefix we construct ourselves."""
    name = Path(path).name
    _require(name and not name.startswith(".") and path == prefix + name and not re.search(r"[\\:\x00-\x1f]", name),
             f"file path {path!r}")
    return name


def _digest(text):
    return isinstance(text, str) and re.fullmatch("[0-9a-f]{64}", text)


def _references(value, allowed):
    """Check both the editable request and playback data, before resolving or probing any files.
    A title or a line of dialogue may itself look like a path.
    """
    found = set()
    if isinstance(value, list):
        for item in value:
            found.update(_references(item, allowed))
    elif isinstance(value, dict):
        for key, item in value.items():
            if item is None:
                continue
            if key in ("link", "sequence", "alternative", "audition") and item:
                raise ValueError("Project backups need ordinary files. Finish linked shots, numbered sequences "
                                 "and alternative takes first.")
            if key in ("subtitles", "caption_words", "words_file") and isinstance(item, str):
                raise ValueError("A saved backup must contain the actual subtitles and timed words.")
            if key == "filters" and item:
                # Framx itself writes crop filters for some shots. Arbitrary filter graphs can read other files.
                if not re.fullmatch(r"crop=\d+:\d+:\d+:\d+", item):
                    raise ValueError("Project backups cannot carry custom filters. Render the effect into a source first.")
            if key in ("image", "source", "path", "background", "lut", "caption_file") and isinstance(item, str):
                if key == "background" and (item in ("blur", "none") or item.startswith("#")):
                    continue
                if key == "source" and item == "speech" and "language" in value:
                    continue
                _require(item in allowed, f"media path {item!r}")
                found.add(item)
            elif key == "shots" and isinstance(item, dict):
                for name in item:
                    if name.startswith(("title ", "color ")):
                        continue
                    if name.startswith(("freeze ", "image ")):
                        name = json.loads(name.split(" ", 1)[1])
                    _require(name in allowed, "subtitle shot paths")
            else:
                found.update(_references(item, allowed))
    return found


def _playback_references(n, request, known):
    # The request's filters have already passed the ordinary allowlist. Only the exact crop
    # generated from this same layer's region may appear in addition to those filters.
    playback = n.copy()
    for track in ("video", "overlays"):
        _require(isinstance(n.get(track, []), list), f"{track} layers")
        layers = n.get(track, []).copy()
        for i, item in enumerate(request.get(track) or []):
            if "region" in item:
                expected = timeline.picture_filters(item, track)
                _require(i < len(layers) and layers[i].get("filters") == expected, f"{track} crop")
                layers[i] = {**layers[i], "filters": item.get("filters")}
        playback[track] = layers
    return _references(playback, known)


def _version(row, media, *, history=False):
    _require(row.keys() <= (HISTORY_FIELDS if history else FIELDS), "edit fields")
    known = row.get("source_files", {})
    for path, entry in known.items():
        _require(path in media and entry["sha256"] == media[path]["sha256"] and len(entry["stamp"]) == 5
                 and entry["stamp"][2] == media[path]["bytes"] and all(type(n) is int for n in entry["stamp"]),
                 f"source fingerprint for {path}")
    request = row["request"]
    _require(request.get("video"), "saved timeline")
    _require(_references(request, known) == known.keys(), "the files used by the timeline")
    timeline.check_edit_fields(request)
    slots = row.get("typed_subtitles", [])
    _require(isinstance(slots, list) and all(type(i) is int and 0 <= i < len(request.get("subtitles") or []) for i in slots),
             "subtitles rewritten in Studio")
    if history:
        _require(re.fullmatch(r"v\d+", row["id"]) and row["by"], "earlier save")
    else:
        n = row["timeline"]
        _require(isinstance(row["settings"], dict) and row["settings"]["size"] and isinstance(row["sound"], dict)
                 and row["rendered_at"] > 0 and isinstance(row["cues"], list), "saved edit details")
        _require(n["video"] and n["frames"] > 0 and n["duration"] > 0 and len(n["size"]) == 2 and n["fps"] and
                 _playback_references(n, request, known) == known.keys(), "saved playback timeline")
        for shot in n["video"]:
            if lut := shot.get("lut"):
                _require(_digest(lut["sha256"]) and lut["sha256"] == known[shot["look"]["lut"]]["sha256"], "colour table")
        _references(row.get("sound"), known)
        _require(not row.get("source") or row["source"] in known, "primary source")
        _require(all(line[0] in known for line in row.get("corrected", [])), "corrected words")
    return set(known)


def _index(index, path):
    _require(set(INDEX_FILES[:4]) <= index.keys() <= set(INDEX_FILES), "transcript files")
    meta = index["meta"]
    _require(meta["source"] == path and meta["version"] == edit.VERSION and meta.keys() <= INDEX_META | {"source", "cloud"}
             and set(meta["cloud"]) == {"used", "restored"} and meta["cloud"]["restored"] is True,
             f"transcript for {path}")
    _require(all(isinstance(index[key], list) for key in ("words", "sentences", "shots"))
             and len(index["words"]) == meta["n_words"] and len(index["sentences"]) == meta["n_sentences"]
             and isinstance(index.get("fixes", {}), dict), "transcript data")


def _validate(data):
    _require(set(data) == {"format", "version", "include_media", "selected", "movies", "media"}, "manifest fields")
    _require(data["format"] == "framx" and type(data["include_media"]) is bool, "manifest format")
    selected, movies, media = data["selected"], data["movies"], data["media"]
    _require(isinstance(selected, list) and selected and set(selected) <= movies.keys(), "selected movies")
    names = {unicodedata.normalize("NFC", _name(name)).casefold() for name in selected}
    _require(len(names) == len(selected), "duplicate movie names")
    for i, (path, item) in enumerate(media.items(), 1):
        _name(path, f"media/{i}/")
        _require(item.keys() <= {"bytes", "sha256", "index"} and _digest(item["sha256"])
                 and type(item["bytes"]) is int and item["bytes"] >= 0, f"media entry {path}")
        if "index" in item:
            _index(item["index"], path)
    used, parents = set(), {}
    for i, (path, entry) in enumerate(movies.items(), 1):
        name = _name(path, "" if path in selected else f"earlier/{i}/")
        _require(Path(name).suffix.lower() in (".mp4", ".mov", ".m4v") and type(entry["bytes"]) is int
                 and entry["bytes"] > 0, f"movie {path}")
        rec = entry["edit"]
        _require(rec["output"] == path and _digest(rec["movie_hash"]) and type(rec["mtime"]) is int
                 and rec.get("first_version", path) in movies, f"movie record for {path}")
        used.update(_version(rec, media))
        _require(len(rec["history"]) <= render.HISTORY_LIMIT, "version count")
        for row in rec["history"]:
            used.update(_version(row, media, history=True))
        if pair := rec.get("revision"):
            base, candidate = pair["base"], pair["candidate"]
            _require(isinstance(pair["edits"], list) and pair["total_edits"] >= len(pair["edits"]) and
                     {"verification", "first_review", "coverage", "tolerances", "rules", "changes", "queue",
                      "total_changes"} <= pair["report"].keys(), "comparison report")
            parents[path] = base["output"]
            _require(base["output"] in movies, "earlier movie path")
            for side, saved in ((base, movies[base["output"]]["edit"]), (candidate, rec)):
                _require(side["version"] == str(saved["mtime"]) and side["digest"] == saved["movie_hash"],
                         "the versions being compared")
    seen = set()
    for movie in selected:
        branch = set()
        while movie:
            _require(movie not in branch, "circular version history")
            branch.add(movie)
            movie = parents.get(movie)
        seen.update(branch)
    _require(seen == movies.keys() and used == media.keys(), "unrelated files")


def _checksum(data):
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def encode(data):
    """Check our own output by the same rules as a restore. The digest detects accidental metadata damage."""
    _validate(data)
    return json.dumps({"sha256": _checksum(data), "project": data},
                      ensure_ascii=False, indent=1, allow_nan=False).encode()


def decode(raw):
    try:
        wrapper = json.loads(raw)
        data = wrapper["project"]
        if type(data["version"]) is not int or data["version"] != VERSION:
            raise ValueError("Unsupported framx backup version. Open it with a compatible version of framx.")
        _validate(data)
        _require(_checksum(data) == wrapper["sha256"], "the manifest checksum")
        return data
    except (AttributeError, TypeError, LookupError, RecursionError, OverflowError, json.JSONDecodeError) as error:
        raise ValueError("Invalid framx backup. Check framx.json.") from error
