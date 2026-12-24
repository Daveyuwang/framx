"""The saved edit behind a file used as footage.

An agent can cut a finished movie as if it came from a camera, or carry on from a copy that another tool gave new sound or
subtitle tracks. The shots, titles and captions are then only part of the picture. The reply names the edit that has them."""
import re
from pathlib import Path

from . import media, render, review


def notes(files, flatten=False, cancel=None) -> list[str]:
    """One line for each file that is a movie framx made, or a copy with the same encoded picture."""
    found, others = {}, {}
    for path in dict.fromkeys(Path(f).expanduser() for f in files if f):
        if path.suffix.lower() not in (".mp4", ".mov", ".m4v", ".mkv"):
            continue
        if render.has_edit(path):
            try:
                rec = review.record(path)
            except (LookupError, ValueError):  # a much older framx made it
                continue
            if rec["mtime"] == path.stat().st_mtime_ns and not rec.get("outside"):
                found[path] = rec, None
        elif (info := media.probe(path, cancel=cancel))["fps"]:
            others[path] = [info["width"], info["height"]], round(info["duration"] * info["fps"]), []
    lengths = {frames for _, frames, _ in others.values()}
    near = lambda a, b: abs(a - b) <= 3  # another sound can end a little later than the picture
    for rec in render.saved_movies(lambda text: any(near(int(k), n) for k in re.findall(rb'"frames": (\d+)', text) for n in lengths)):
        for size, frames, like in others.values():
            if rec["timeline"]["size"] == size and near(rec["timeline"]["frames"], frames):
                like.append(rec)
    for path, (_, _, like) in others.items():
        mine = _streams(path, cancel) if like else {}
        same = [(theirs["a"] != mine["a"], -rec["rendered_at"], theirs, rec) for rec in like
                if (theirs := _streams(rec["output"], cancel))["v"] == mine["v"] != []]
        if same:
            *_, theirs, rec = min(same, key=lambda x: x[:2])
            if not mine["s"]:  # tracks that the file has not are nothing to keep in it: it may be the video they were added to
                rec = {**rec, "timeline": {**rec["timeline"], "subtitle_tracks": None}}
            found[path] = rec, [what for kind, what in (("a", "sound"), ("s", "subtitle tracks")) if theirs[kind] != mine[kind]]
    return [_note(path, *found[path], flatten) for path in found if _inside(found[path][0]["timeline"])][:3]


def _streams(path, cancel):
    """A hash of the packets in each stream, by kind. A new container or a file's other streams do not change it."""
    out = media.capture([media.ffmpeg(), "-nostdin", "-v", "error", "-i", str(path), "-map", "0:v:0", "-map", "0:a?", "-map", "0:s?",
                         "-c", "copy", "-f", "streamhash", "-hash", "sha256", "-"], text=True, cancel=cancel).stdout
    found = re.findall(r"^\d+,([vas]),SHA256=(\w+)$", out, re.M)
    return {kind: [digest for k, digest in found if k == kind] for kind in "vas"}


def _inside(n):
    """What the edit keeps apart and the file only shows, in words. Sound is left out, since footage has its own."""
    shots, texts = len(n["video"]), sum(o["kind"] == "text" for o in n["overlays"]) + sum(c["kind"] == "title" for c in n["video"])
    counts = (shots if shots > 1 else 0, "shot"), (texts, "title"), (sum(o["kind"] != "text" for o in n["overlays"]), "graphic")
    parts = [f"{k} {what}{'s' if k > 1 else ''}" for k, what in counts if k]
    parts += ["captions"] * bool(n["captions"] or n.get("caption_file")) + ["subtitles"] * bool(n["subtitles"]) \
        + ["subtitle tracks"] * bool(n.get("subtitle_tracks"))
    return " and ".join(filter(None, (", ".join(parts[:-1]), *parts[-1:])))


def _note(path, rec, changed, flatten):
    inside = f"one flat picture with {_inside(rec['timeline'])} in it"
    if changed is None:
        return (f"{path.name} is a saved edit, used here as {inside}. To keep those editable, pass it as video "
                + ("without flatten." if flatten else "with cuts, overlays or add_text, or as base with replace or timeline."))
    other = " and ".join(changed)
    return (f"{path.name} is the saved edit {rec['output']}{f' with other {other}' if other else ''}. The file is {inside}. "
            f"To change those, pass {rec['output']} as video{f', then change the {other} again' if other else ''}.")
