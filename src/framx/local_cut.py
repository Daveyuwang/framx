"""Local starting cuts use the normal renderer and remain editable without an agent."""

from contextlib import suppress
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from . import delivery, edit, headless, kinetic, media, passages, timeline

SAMPLE = Path(__file__).with_name("sample")
MOVIE = SAMPLE / "mono.mp4"
SHOTS = [
    {"name": "Turn the dial", "start": 0, "frame": 1.1},
    {"name": "Show the grille", "start": 2.5, "frame": 3.8},
    {"name": "Reveal the speaker", "start": 4.5, "frame": 6.8},
    {"name": "Name the product", "start": 8, "frame": 10.0},
]


def new_folder(root: Path, name: str) -> Path:
    """Reserve the complete project, including its sidecars, in a single mkdir."""
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    n = 1
    while True:
        target = root / (name if n == 1 else f"{name} {n}")
        try:
            target.mkdir()
            return target
        except FileExistsError:
            n += 1


def sample(root: Path) -> Path:
    folder = new_folder(root, "Mono M01")
    assets = []
    try:
        # Projects must survive an upgrade or the removal of this installation.
        for src, name in [(MOVIE, "Speaker.mp4"), (SAMPLE / "wordmark.png", "Wordmark.png")]:
            with src.open("rb") as read, (folder / name).open("xb") as write:
                assets.append(folder / name)
                shutil.copyfileobj(read, write)
        source, title = map(str, assets)
        output = folder / f"{folder.name}.mp4"
        ends = [shot["start"] for shot in SHOTS[1:]] + [12]
        tl = {"story": [shot["name"] for shot in SHOTS],
              "video": [{"source": source, "in": shot["start"], "out": end, "mute": True,
                         "story": shot["name"]} for shot, end in zip(SHOTS, ends)],
              "audio": [{"source": source, "role": "music"}],
              "overlays": [{"image": title, "box": [0, 0, 1, 1], "start": 8.125, "end": 12, "fade": 0.25}],
              "captions": False, "fade_out": 0.2, "loudness": -16}
        delivery.render_edit(tl, output, by="user")
        return output
    except Exception:
        for asset in assets:
            with suppress(OSError):
                asset.unlink()
        with suppress(OSError):
            folder.rmdir()
        raise


def title_plan(body, *, preview=False, soundtrack=None):
    """Only the server's picker can supply a soundtrack. Ignore paths in the form."""
    size = body.get("size")
    if not isinstance(size, str) or (not preview and size not in headless.SIZES.values()):
        raise ValueError("Choose an output size for the title.")
    title = body.get("title")
    if (not isinstance(title, list) or not title or not title[0] or not all(isinstance(s, str) for s in title)
            or not title[0].strip() or len(title) > 4):
        raise ValueError("Enter a headline and up to three more lines.")
    if type(body.get("duration")) not in (float, int) or not .5 <= body["duration"] <= 60:
        raise ValueError("Choose a title length between 0.5 and 60 seconds.")
    clip = {"title": [" ".join(s.split()) for s in title if s.strip()], "duration": body["duration"],
            "motion": body.get("motion"), "background": body.get("background", kinetic.BACKGROUND)}
    tl = {"video": [clip], "size": size, "fps": 30, "captions": False}
    if soundtrack:
        info = media.probe(soundtrack)
        if not info["audio"] or info["duration"] < .5:
            raise ValueError("Choose a file with at least half a second of audio.")
        if body["duration"] > info["duration"] + 1/30:
            raise ValueError(f"Shorten the title to {info['duration']:.2f} s or choose a longer soundtrack.")
        tl.update(audio=[{"source": str(soundtrack), "role": "music"}], loudness=False)
    elif kinetic.reactive(clip):
        raise ValueError("Choose a soundtrack to animate the wave.")
    if preview:
        n = timeline.normalize(tl)
        width, height = n["size"]
        scale = min(1, 720 / max(width, height))
        dims = [max(2, 2*round(scale*s/2)) for s in (width, height)]
        with TemporaryDirectory() as tmp:
            target = Path(tmp) / "preview.mp4"
            if soundtrack:
                from .render import render_preview
                render_preview({**tl, "size": "%dx%d" % tuple(dims)}, target, [], [0, min(n["frames"], 90)])
            else:
                kinetic.draw_clip(n["video"][0], dims, 30, target, min(n["frames"], 90), output="preview")
            return target.read_bytes()
    return tl


def new_title(root, body, *, soundtrack=None):
    tl = title_plan(body, soundtrack=soundtrack)
    name = tl["video"][0]["title"][0]
    clean = "".join(s if s.isalnum() or s in " -_" else " " for s in name).strip()[:48]
    folder = new_folder(root, clean or "Motion title")
    output = folder / f"{folder.name}.mp4"
    try:
        delivery.render_edit(tl, output, by="user")
        return output
    except Exception:
        with suppress(OSError):
            folder.rmdir()
        raise


def cut(root: Path, source: str, ranges: list, version=None, *, captions=False, transcript=None) -> Path:
    path = Path(source)
    expected = delivery.version(path) if version is None else str(version)

    if type(captions) is not bool or (captions and not transcript):
        raise ValueError("Select the transcript before adding captions.")

    def check_source():
        if delivery.version(path) != expected:
            raise ValueError(f"{path.name} changed. Reopen Quick cut to review the new footage.")
        if transcript is not None:
            passages.check(edit.Index(path), transcript)
    check_source()
    edit.validate_ranges(ranges, media.probe(source)["duration"])
    tl = {"video": [{"source": source, "in": a, "out": b} for a, b in ranges], "captions": captions}
    folder = new_folder(root, f"{Path(source).stem[:50]} cut")
    output = folder / f"{folder.name}.mp4"
    try:
        delivery.render_edit(tl, output, guard=check_source, by="user")
        return output
    except Exception:
        with suppress(OSError):
            folder.rmdir()
        raise
