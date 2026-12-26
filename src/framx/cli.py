"""The framx command line: the MCP tools as commands, plus `framx mcp` to serve them."""
import argparse
import json
import signal
import sys
import threading
from pathlib import Path

from . import __version__, contract, edit


def progress(frac: float, msg: str):
    print(f"\r{100 * frac:5.1f}% {msg[:70]:<70}", end="", file=sys.stderr, flush=True)
    if frac >= 1:
        print(file=sys.stderr)


def _is_file(arg: str) -> bool:
    try:
        return Path(arg).is_file()
    except OSError:
        return False


def cut_list(arg: str):
    """Read a JSON argument or the path of a JSON file."""
    try:
        return json.loads(Path(arg).read_text() if _is_file(arg) else arg)
    except json.JSONDecodeError as err:
        raise ValueError(f"{arg[:80]!r} is neither a JSON file nor valid JSON. {err}") from None


def _argument(raw, name):
    """An empty path, null or bad JSON must never silently turn a partial edit into a full render."""
    if raw is None:
        return None
    try:
        data = cut_list(raw)
    except ValueError as e:
        raise ValueError(f"--{name} needs JSON or a file. {e}") from None
    if data is None:
        raise ValueError(f"--{name} needs JSON or a file, got null.")
    return data


def _hide(a):
    """What to blur: every face, areas of the video or both. [] shows everything again."""
    if a.hide_areas is None:
        return {True: "faces", False: [], None: None}[a.hide_faces]
    areas = _argument(a.hide_areas, "hide-areas")
    if a.hide_faces is False or not isinstance(areas, list) or not all(isinstance(row, (dict, list)) for row in areas):
        raise ValueError("Give --hide-areas a list of areas, and leave out --no-hide-faces.")
    return ["faces"] * bool(a.hide_faces) + areas


def _subtitles(raw):
    """Lines as JSON, or a subtitle file by its path."""
    path = Path(raw or "").expanduser()
    return str(path.resolve()) if path.suffix.lower() in (".srt", ".vtt", ".ass", ".ssa") else _argument(raw, "subtitles")


def _option(field):
    from typing import get_args

    def parse(value):
        try:
            return contract.valid_option(field, value)
        except ValueError as error:
            raise argparse.ArgumentTypeError(str(error)) from None

    return {"type": parse, "choices": get_args(contract.EDIT_OPTIONS[field])}


def _preview_times(group):
    options = group.add_mutually_exclusive_group()
    options.add_argument("--at", dest="preview_times", action="append", type=edit.secs, metavar="SEC",
                         help="preview one output time, up to six. With --dry-run, render only these frames")
    options.add_argument("--preview-times", "--preview_times", type=cut_list, metavar="JSON",
                         help="same as repeated --at, e.g. '[0,2.5,5]'")


def _edit_commands(sub):
    versions = sub.add_parser("deliver-versions", help="reframe a video or saved edit at several sizes and verify the mix",
                              description="Compare the same output frames across sizes. Timed findings come first. "
                                          "Repeat --at to choose the frames yourself.")
    versions.add_argument("video", help="video file or saved framx movie")
    versions.add_argument("directory", help="new delivery folder")
    versions.add_argument("--version", help="pin a version from prepare-edit, required for --layouts")
    versions.add_argument("--size", dest="sizes", action="append", required=True, help="repeat for 9:16, 4:5, 1:1, 16:9 or WIDTHxHEIGHT")
    versions.add_argument("--fit", **_option("fit"), default="auto")
    versions.add_argument("--max-bytes", type=int, help="hard byte limit for each movie, excluding sidecars")
    versions.add_argument("--layouts", help="per-size shot and overlay framing as JSON or a file")
    versions.add_argument("--sync-text", help='change one title or caption across saved edits, e.g. '
                          '{"old":"Day one","new":"Day two","versions":{"9:16":"Phone.mp4"}}')
    versions.add_argument("--preview", "--sheet", type=Path,
                          help="new JPEG or auto for draft frames (--dry-run --at) or final frames (--sidecars none)")
    _preview_times(versions)
    versions.add_argument("--check", **_option("check"), default="auto",
                          help="auto verifies streams and mix, reads written captions per size. Full adds editorial checks")
    versions.add_argument("--dry-run", action="store_true", help="plan every layout without creating the delivery folder")
    versions.add_argument("--json", action="store_true", help="machine-readable result")
    prep = sub.add_parser("prepare-edit", help="read passages, shots or the editable timeline of a delivery")
    source = prep.add_mutually_exclusive_group(required=True)
    source.add_argument("video", nargs="?")
    source.add_argument("--video", dest="source", metavar="FILE", help="alternative to the positional path")
    prep.add_argument("--mode", **_option("mode"), default="auto")
    prep.add_argument("--query", default="", help="speech with context, or shot tags and on-screen text")
    prep.add_argument("--words", action="store_true", help="include stable word numbers and times for speech")
    prep.add_argument("--marks", help='saved version and up to 8 frame notes as JSON or a file, e.g. {"version":"…","frames":[{"frame":15,"point":[0.2,0.4]}]}')
    prep.add_argument("--offset", type=int, default=0)
    prep.add_argument("--limit", type=int, default=24, help="page size, capped at 80. Use the returned next offset")
    make = sub.add_parser(
        "edit-video", help="make or revise a movie in chat",
        usage="%(prog)s OUTPUT (--video FILE | --timeline JSON | --base FILE --version ID) [options]",
        description="Cut in seconds. Reuse an export as --video to revise the original tracks. "
                    "JSON options accept a value or a file.",
        epilog="framx edit-video out.mp4 --video in.mp4 --cuts '[[2,6]]' --sidecars none",
    )
    make.add_argument("output", help="new .mp4, .mov or .m4v")
    edit_group = make.add_argument_group("Select footage")
    edit_group.add_argument("--video", metavar="FILE", help="whole movie unless a selection follows")
    edit_group.add_argument("--cuts", metavar="JSON", help="ordered [start,end] pairs")
    edit_group.add_argument("--trim", nargs=2, type=float, metavar=("HEAD", "TAIL"), help="seconds off each end before speed")
    spoken = edit_group.add_mutually_exclusive_group()
    spoken.add_argument("--quote", metavar="TEXT", action="append", dest="quotes", help="repeat exact passages in order")
    spoken.add_argument("--quote-range", nargs=2, metavar=("FIRST", "LAST"),
                        help="keep from the opening through the closing words. Use an empty string for either movie edge")
    edit_group.add_argument("--selection", metavar="JSON", help='{"transcript":"ID","sentences":[5,6,3]}')
    edit_group.add_argument("--remove", metavar="JSON", help="ranges, a transcript ID with words or sentences, or fillers for every um and uh")
    edit_group.add_argument("--order", metavar="JSON", help="reorder all saved shots, e.g. [2,0,1]")
    edit_group.add_argument("--max-pause", metavar="SEC", type=float, help="cap pauses between words")
    edit_group.add_argument("--trim-silence", "--remove-silence", action="store_true", help=argparse.SUPPRESS)
    edit_group.add_argument("--silence-db", type=float, help=argparse.SUPPRESS)
    edit_group.add_argument("--min-silence", type=float, metavar="SEC", help=argparse.SUPPRESS)
    edit_group.add_argument("--silence-padding", type=float, metavar="SEC", help=argparse.SUPPRESS)
    edit_group.add_argument("--voice-clean", action=argparse.BooleanOptionalAction,
                            help=argparse.SUPPRESS)
    timing = edit_group.add_mutually_exclusive_group()
    edit_group.add_argument("--fps", help='output frame rate, e.g. 24, 30000/1001, or source to keep the input rate')
    timing.add_argument("--speed", metavar="N", type=float, help="playback rate, 0.1 to 100")
    timing.add_argument("--retime-to", metavar="SEC", type=float, help="fit total duration to nearest frame")
    edit_group.add_argument("--smooth", action=argparse.BooleanOptionalAction, help="draw the pictures that slow motion lacks, so that it moves in every frame")
    edit_group.add_argument("--direction", **_option("direction"), help="play selected shots backwards or forward then back once")
    silent = edit_group.add_mutually_exclusive_group()
    silent.add_argument("--mute", action="store_true", help="video without an audio track, or only the sound given with --audio")
    silent.add_argument("--mute-parts", metavar="JSON", help='silence words each time they are said, or seconds, e.g. \'["big shot",[12.3,12.8]]\'')
    edit_group.add_argument("--music-bed", **_option("music_bed"), help="continuous source music under cuts")
    edit_group.add_argument("--flatten", action="store_true", help=argparse.SUPPRESS)
    edit_group.add_argument("--unsaved", action="store_true", help="start from what the user changed in Studio and has not saved")

    project = make.add_argument_group("Build or revise a timeline")
    project.add_argument("--timeline", metavar="JSON", help="complete timeline")
    project.add_argument("--panels", metavar="JSON", help='split screen with video ranges or a slide ({"image":"slide.png"}), layout and sound index, '
                         'or --video pair.mp4 --panels \'{"order":[1,0]}\' to swap views')
    project.add_argument("--base", metavar="FILE", help="revise saved tracks with --version")
    project.add_argument("--version", metavar="ID", help="from prepare-edit")
    project.add_argument("--replace", metavar="JSON", help='{"/overlays/0/text":"Go"}')
    project.add_argument("--replace-text", nargs=2, metavar=("OLD", "NEW"),
                         help="change one exact phrase in a saved title, motion label or written subtitle")
    project.add_argument("--rules", metavar="JSON", help="v1 safeguards for --base, also YAML file")

    picture = make.add_argument_group("Picture and text")
    picture.add_argument("--stabilize", action=argparse.BooleanOptionalAction, help=argparse.SUPPRESS)
    colour = picture.add_mutually_exclusive_group()
    colour.add_argument("--lut", metavar="FILE.cube", help=argparse.SUPPRESS)
    colour.add_argument("--look", metavar="JSON", help=argparse.SUPPRESS)
    picture.add_argument("--hide-faces", action=argparse.BooleanOptionalAction, help="blur every face, also in later cuts and sizes")
    picture.add_argument("--hide-areas", metavar="JSON", help='blur areas of the video, e.g. \'[{"box":[0.6,0.05,0.35,0.06],"start":3,"end":8}]\'')
    picture.add_argument("--region", metavar="JSON", help="crop [left,top,width,height] in fractions or active for black bars")
    picture.add_argument("--size", metavar="SIZE", help="WxH, source, 9:16, 16:9, 4:5 or 1:1")
    picture.add_argument("--fit", **_option("fit"), help="how the picture fills a new shape. auto frames each shot on its own")
    picture.add_argument("--layout", metavar="JSON", help='per shot, e.g. {"video":{"0":{"focus":[0.7,0.5]}}}')
    picture.add_argument("--add-text", metavar="JSON", help='{"text":"Go","position":"top-left","end":3}, '
                         '{"text":"Ada\\nAnalyst","style":"lower-third","shot":"last"} or a list')
    picture.add_argument("--overlays", metavar="JSON", help="append image, text or video layers in output seconds")
    picture.add_argument("--audio", metavar="JSON", help="add music, voice or effects, or set replace=true in a single layer to replace the mix")
    picture.add_argument("--captions", action=argparse.BooleanOptionalAction, help="speech captions, on for quotes and selections")
    picture.add_argument("--caption-style", metavar="JSON", help='preset, words_file, scale and one bottom edge for all lines, e.g. {"preset":"word-pop","size":1.2}')
    picture.add_argument("--subtitles", metavar="FILE|JSON", help="an .srt, .vtt or .ass file timed to the given video, or a list of {start,end,text} in output seconds")
    picture.add_argument("--subtitle-tracks", metavar="JSON", help='tracks viewers switch on, e.g. \'[{"source":"/en.srt","language":"en"}]\'. "speech" as source writes what is said, [] removes them')

    output = make.add_argument_group("Delivery")
    output.add_argument("--codec", **_option("codec"), help="H.264, HEVC or copy the original picture, whole or one range cut at keyframes")
    output.add_argument("--max-bytes", metavar="N", type=int, help="compress with --video FILE --max-bytes N alone. Keep size, rate and available tracks")
    output.add_argument("--max-duration", metavar="SEC", type=float, help="duration limit, never speeds up")
    output.add_argument("--loudness", type=lambda s: False if s.lower() in ("false", "off") else float(s),
                        metavar="LUFS", help="false to preserve levels or a target from -40 to -5 LUFS")
    for cmd in (output, versions):
        cmd.add_argument("--sidecars", **_option("sidecars"), default="all",
                         help="editing files (default), subtitles or movies only")
    output.add_argument("--dry-run", action="store_true", help="plan without exporting a movie")
    _preview_times(output)
    output.add_argument("--check", **_option("check"), default="auto",
                        help="auto decodes streams, reads written cues and finds clipping and long silences. "
                             "Full also transcribes and reads the whole movie")
    for cmd in (prep, output, versions):
        cmd.add_argument("--progress", action=argparse.BooleanOptionalAction, default=None,
                         help="show incremental progress on stderr (default on in terminals)")
    for cmd in (prep, output):
        cmd.add_argument("--purpose", help="purpose used for preferences")
        cmd.add_argument("--sheet", type=Path, help="new JPEG or auto for a unique temporary sheet")
        cmd.add_argument("--listen", type=Path, help="new WAV or auto for up to 20 s of sound")
        cmd.add_argument("--listen-from", type=edit.secs, help="excerpt start in seconds (default 1 s before a speech query hit, otherwise 0)")
        cmd.add_argument("--json", action="store_true", help="machine-readable result")


def _edit_progress(a):
    # Carriage-return updates are useful at a terminal. A captured log preserves
    # every repaint, including hundreds of near-identical lines for a long video.
    enabled = sys.stderr.isatty() if a.progress is None else a.progress
    return progress if enabled else lambda fraction, message: None


def _edit_command(a):
    from . import delivery, headless, verify
    report = _edit_progress(a)
    selected = []
    if a.sheet and a.sheet != Path("auto") and (a.sheet.is_symlink() or a.sheet.exists() or a.sheet.suffix.lower() not in (".jpg", ".jpeg")):
        raise ValueError("--sheet needs a new .jpg file. Use --sheet auto for a unique path.")
    if a.listen and a.listen != Path("auto") and (a.listen.is_symlink() or a.listen.exists() or a.listen.suffix.lower() != ".wav"):
        raise ValueError("--listen needs a new .wav file. Use --listen auto for a unique path.")
    if a.listen_from is not None and not a.listen:
        raise ValueError("--listen-from needs --listen FILE.wav")
    if a.cmd == "prepare-edit":
        result = headless.prepare_edit(a.video or a.source, mode=a.mode, query=a.query, purpose=a.purpose, words=a.words,
                                       offset=a.offset, limit=a.limit, marks=_argument(a.marks, "marks"), report=report)
    else:
        if a.dry_run and a.listen:
            raise ValueError("--listen needs a finished file. Leave it out for --dry-run.")
        if a.dry_run and a.sheet and not a.preview_times:
            raise ValueError("Choose at least one --at SEC for a --dry-run sheet.")
        settings = {key: val for key, val in (("threshold_db", a.silence_db), ("min_silence", a.min_silence),
                                               ("padding", a.silence_padding)) if val is not None}
        if settings and not a.trim_silence:
            raise ValueError("Use --trim-silence with the silence settings.")
        quotes = a.quotes
        if a.quote_range:
            quotes = {key: text for key, text in zip(("from", "through"), a.quote_range) if text}
        result = headless.edit_video(a.output, video=a.video, cuts=_argument(a.cuts, "cuts"), trim=a.trim,
                                     region="active" if a.region == "active" else _argument(a.region, "region"),
                                     order=_argument(a.order, "order"), quotes=quotes, selection=_argument(a.selection, "selection"),
                                     remove="fillers" if a.remove == "fillers" else _argument(a.remove, "remove"), music_bed=a.music_bed, layout=_argument(a.layout, "layout"),
                                     overlays=_argument(a.overlays, "overlays"), audio=_argument(a.audio, "audio"),
                                     remove_silence=settings if a.trim_silence else None, voice_clean=a.voice_clean,
                                     max_pause=a.max_pause, captions=a.captions, subtitles=_subtitles(a.subtitles),
                                     subtitle_tracks=_argument(a.subtitle_tracks, "subtitle-tracks"),
                                     caption_style=_argument(a.caption_style, "caption-style"),
                                     sidecars=a.sidecars, size=a.size, flatten=a.flatten, unsaved=a.unsaved,
                                     max_duration=a.max_duration, max_bytes=a.max_bytes, speed=a.speed, retime_to=a.retime_to, fps=a.fps,
                                     direction=a.direction, mute=a.mute or _argument(a.mute_parts, "mute-parts") or False, loudness=a.loudness, codec=a.codec,
                                     stabilize=a.stabilize, look={"lut": a.lut} if a.lut is not None else _argument(a.look, "look"),
                                     hide=_hide(a), smooth=a.smooth,
                                     preview_times=a.preview_times, preview=selected.append,
                                     fit=a.fit, purpose=a.purpose, check=a.check, dry_run=a.dry_run, report=report,
                                     timeline=_argument(a.timeline, "timeline"), base=a.base, version=a.version,
                                     panels=_argument(a.panels, "panels"),
                                     replace=_argument(a.replace, "replace"), replace_text=a.replace_text, add_text=_argument(a.add_text, "add-text"),
                                     rules=verify.load(a.rules) if a.rules is not None else None)
    start = a.listen_from
    if start is None:
        start = "match" if result.get("mode") == "speech" and a.query.strip() else 0
    sheet_path = a.sheet
    if result.get("preview_times"):
        sheet_path = (sheet_path or Path("auto")) if selected else None
    for path, suffix, make in ((sheet_path, ".jpg", headless.sheet), (a.listen, ".wav", lambda r: headless.listen(r, start))):
        if not path:
            continue
        try:
            data = selected[0] if selected and suffix == ".jpg" else make(result)
            target = delivery.save_sample(data, suffix, path)
            if suffix == ".jpg":
                result["sheet"] = target
            else:
                result["audio_excerpt"]["path"] = target
        except (OSError, RuntimeError, ValueError) as e:
            result.setdefault("preview_errors", []).append(str(e))
    print(json.dumps(result, indent=2, ensure_ascii=False) if a.json else headless.summary(result))
    if result.get("status") == "needs_review":
        sys.exit({"fail": 3, "unknown": 4}.get(result.get("comparison", {}).get("verification"), 2))
    if result.get("preview_errors"):
        sys.exit(1)


def main():
    p = argparse.ArgumentParser(prog="framx", description="An editing bench for agents on a Mac: by what is said, to music, "
                                                         "from one file or several.")
    p.add_argument("--version", action="version", version=f"framx {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    _edit_commands(sub)
    i = sub.add_parser("index", help="transcribe a video with word timing and find its shots (cached)")
    i.add_argument("video")
    i.add_argument("--names", nargs="*", help="names and terms, spelled as captions should show them "
                                               "(replaces the earlier list; give none to clear it)")
    i.add_argument("--cloud", action=argparse.BooleanOptionalAction, default=None,
                   help="check disagreements with the configured cloud listener (default: on when configured)")
    i.add_argument("--no-speech", action="store_true", help="footage without talk: find the shots only, in seconds")
    i.add_argument("--language", help="main spoken language code (such as en, zh, ja) when detection is wrong")
    i.add_argument("--other-languages", action=argparse.BooleanOptionalAction, default=None,
                   help="scan between main-language words for other languages (default: sample first)")
    md = sub.add_parser("media", help="what a file is, or the video, sound and picture files in a folder")
    md.add_argument("path")
    ins = sub.add_parser("inspect", help="show a movie's streams, duration and render record status")
    ins.add_argument("video")
    ins.add_argument("--json", action="store_true")
    rel = sub.add_parser("relink", help="reconnect a saved edit to unchanged originals that moved")
    rel.add_argument("movie", help="movie exported by framx")
    rel.add_argument("folder", nargs="?", help="search this folder and its subfolders for missing originals")
    rel.add_argument("--remember", action="store_true", help="record identities for an older edit before moving the files")
    rel.add_argument("--dry-run", action="store_true", help="check matches without changing the saved edit")
    rel.add_argument("--json", action="store_true", help="machine-readable result")
    backup = sub.add_parser("backup", help="copy a saved framx edit and its originals to a portable folder")
    backup.add_argument("movie", help="a saved movie in this library")
    backup.add_argument("--also", action="append", default=[], metavar="MOVIE", help="include another saved version, sharing originals")
    backup.add_argument("--no-media", action="store_true", help="leave sources out and match them by content at restore time")
    restore = sub.add_parser("restore", help="restore an editable copy of a framx backup")
    restore.add_argument("backup", help="folder containing framx.json")
    restore.add_argument("--media", metavar="FOLDER", help="find the originals of a --no-media backup here")
    for cmd in (backup, restore):
        cmd.add_argument("directory", help="new folder to create")
        cmd.add_argument("--dry-run", action="store_true", help="check files and conflicts before copying")
        cmd.add_argument("--json", action="store_true", help="machine-readable result")
    diff = sub.add_parser("diff", help="compare the decoded picture and mix of two local deliveries")
    diff.add_argument("before")
    diff.add_argument("after")
    diff.add_argument("--rules", help="version 1 rules as an inline JSON object or a JSON or YAML file")
    diff.add_argument("--json", action="store_true")
    diff.add_argument("--focus", type=Path, help="JSON list of review cues with track, at in seconds and label")
    diff.add_argument("--ab", type=Path, help="save paired before/after highlights to a new MP4")
    sh = sub.add_parser("shots", help="contact sheets of a video's shots, saved as JPEG files")
    sh.add_argument("video")
    sh.add_argument("--start", type=edit.secs)
    sh.add_argument("--end", type=edit.secs)
    sh.add_argument("--every", type=float, help="one picture every this many seconds instead of one per shot")
    sh.add_argument("--out", default=".", help="folder for the sheets (default: here)")
    mu = sub.add_parser("music", help="a track's tempo, beats, bars, sections and how it ends")
    mu.add_argument("file")
    mu.add_argument("--length", type=float, help="plan how to play the track in this many seconds with whole phrases")
    mu.add_argument("--start", type=edit.secs, help="with --length: where in the track to begin")
    sn = sub.add_parser("snap", help="move times to the nearest beat, bar, shot change or pause")
    sn.add_argument("file", help="the music file (beats, bars) or the indexed video (shots, pauses)")
    sn.add_argument("to", choices=["beats", "bars", "shots", "pauses"])
    sn.add_argument("times", nargs="+", type=edit.secs)
    sn.add_argument("--offset", type=float, default=0.0,
                    help="for music at speed 1: where its 0 s falls in the output (its start minus its in)")
    fx = sub.add_parser("fix-words", help="correct words the transcript got wrong")
    fx.add_argument("video")
    fx.add_argument("fixes", help='JSON list of {"wrong", "right", optional "at"} objects, or a file holding one')
    nr = sub.add_parser("narrate", help="speak a script into a .wav file with sentence times")
    nr.add_argument("text", help="the script as text, or the path of a text file")
    nr.add_argument("output", help="path of the .wav file to write")
    nr.add_argument("--provider", choices=("say", "piper", "elevenlabs"),
                    help="local by default. elevenlabs sends the script to a paid service")
    nr.add_argument("--voice", help="macOS voice name, Piper speaker number or ElevenLabs voice ID")
    nr.add_argument("--speed", type=float, default=1.0, help="speaking speed, 0.6 to 1.6 (default 1.0)")
    t = sub.add_parser("transcript", help="what is said, by sentence or by word")
    t.add_argument("video")
    t.add_argument("--start", type=edit.secs)
    t.add_argument("--end", type=edit.secs)
    t.add_argument("--words", action="store_true")
    s = sub.add_parser("search", help="find the sentences and shots that match, in a video or a folder of them")
    s.add_argument("video", help="an indexed video, or a folder: every indexed video in it")
    s.add_argument("query", help="keywords or an exact phrase, or what a shot shows")
    s.add_argument("--top", type=int, default=8, help="how many sentences, and how many shots that look like the query")
    s.add_argument("--context", type=int, default=0)
    s.add_argument("--ranges", type=int, default=0, metavar="N",
                   help="1 to 3: instead, up to N distinct source ranges worth cutting, with a contact sheet")
    s.add_argument("--hold", action="store_true", help="with --ranges: the steadiest 3 to 6 s stretches, for a quiet hold")
    s.add_argument("--json", action="store_true", help="with --ranges: the candidates as JSON")
    s.add_argument("--out", help="with --ranges: folder for the contact sheet (default: here)")
    f = sub.add_parser("frames", help="save pictures of a video at given times as JPEG files")
    f.add_argument("video")
    f.add_argument("times", nargs="+", type=edit.secs)
    f.add_argument("--width", type=int, default=640)
    f.add_argument("--grid", nargs="?", const=True, default=False, choices=["instagram-reels"],
                   help="draw a line every 0.1 of the width and height, labelled; --grid instagram-reels also "
                        "outlines Meta's safe zone for Reels ads")
    f.add_argument("--region", nargs=4, type=float, metavar=("X", "Y", "W", "H"),
                   help="only this part of the picture, in fractions from the top left as in overlay boxes, "
                        "never wider than its own pixels")
    f.add_argument("--out", default=".", help="folder for the pictures (default: here)")
    pl = sub.add_parser("plan", help="snap a cut list to quiet points and whole sentences, fit a length, check it")
    pl.add_argument("video")
    pl.add_argument("cuts", help="JSON list of [start, end] pairs in output order, or a file holding one")
    pl.add_argument("--target", type=float)
    pl.add_argument("--word", action="store_true", help="snap to word gaps only, not whole sentences")
    pl.add_argument("--purpose", help="warn when the cuts run over twice the length you keep for this purpose")
    r = sub.add_parser("render", help="render a cut list with captions")
    r.add_argument("video")
    r.add_argument("cuts")
    r.add_argument("output")
    r.add_argument("--no-captions", action="store_true")
    r.add_argument("--size", help='such as 1080x1920, or "source" (default: your profile, else the source size)')
    r.add_argument("--fit", **_option("fit"), help="default: your profile, else crop")
    r.add_argument("--focus", nargs="+", metavar="FOCUS",
                   help='with --fit crop: "follow", or two fractions X Y (default 0.5 0.5)')
    r.add_argument("--end-card", nargs="+", metavar="LINE", help="lines of a closing title card")
    r.add_argument("--card-seconds", type=float, default=2.0)
    r.add_argument("--length", type=float, help="total length with the end card; the card takes what the cuts leave")
    r.add_argument("--purpose", help="who the video is for and where it goes, such as 'LinkedIn reel for managers'")
    tl = sub.add_parser("timeline", help="render any edit from a timeline: several files, music, text, transitions")
    tl.add_argument("timeline", help="the timeline as JSON text or the path of a JSON file (see 'framx skill --ref timelines')")
    tl.add_argument("output")
    tl.add_argument("--draft", action="store_true", help="fast, low quality, for a look")
    tl.add_argument("--preview-frames", type=int, nargs=2, metavar=("START", "END"), help="preview output frames [START, END) in a new file")
    tl.add_argument("--dry-run", action="store_true", help="render nothing: check it and say what would play")
    c = sub.add_parser("check", help="a video's burned-in captions against its speech, and its sound")
    c.add_argument("video")
    c.add_argument("--source", help="the source video, if framx did not render this one")
    c.add_argument("--cloud", action=argparse.BooleanOptionalAction, default=None)
    c.add_argument("--json", action="store_true", help="machine-readable report")
    c.add_argument("--strict", action="store_true", help="exit 2 when problems remain")
    ex = sub.add_parser("export", help="write a rendered edit as a project for Final Cut Pro, Resolve, Premiere Pro or Jianying")
    ex.add_argument("video")
    ex.add_argument("--format", choices=("project", "jianying"), default="project",
                    help="project (FCPXML, OTIO and captions) or jianying (experimental local draft folder)")
    g = sub.add_parser("generate", help="make a picture or a video shot with the generation API set up in FRAMX_GEN_*, "
                                        "into a material folder with a record of how it was made")
    g.add_argument("folder", help="the material folder to save into")
    g.add_argument("prompt", nargs="?", help="what to make")
    g.add_argument("--video", action="store_true", help="a video shot instead of a picture")
    g.add_argument("--size", help="a picture's size, WIDTHxHEIGHT")
    g.add_argument("--transparent", action="store_true", help="a picture on a transparent background (PNG)")
    g.add_argument("--references", nargs="+", metavar="PICTURE",
                   help="pictures whose subject or look the result keeps (for a shot, instead of --image)")
    g.add_argument("--seconds", type=int, help="shot length (default 5 on Ark, 4 on Veo)")
    g.add_argument("--ratio", help="a shot's shape, such as 9:16")
    g.add_argument("--draft", action="store_true", help="a quick 480p draft of the shot, without sound")
    g.add_argument("--from-draft", help="the task id of a draft: the finished shot from it")
    g.add_argument("--image", help="a picture to start the shot from")
    g.add_argument("--last-image", help="the picture the shot ends on (with --image)")
    g.add_argument("--audio", action="store_true", help="a shot with sound made by the model")
    g.add_argument("--resolution", help="480p, 720p, 1080p or 4k")
    g.add_argument("--name", help="the file's name")
    g.add_argument("--task", help="fetch a shot that was still being made, or 'pending' to look for the task of a "
                                  "shot request that got no reply")
    ad = sub.add_parser("adopt", help="keep a change made with other tools to a video framx rendered, as that render")
    ad.add_argument("video")
    ad.add_argument("change", help="what you changed, in a few words, such as 'colour grade with a LUT'")
    aa = sub.add_parser("ask-to-accept", help="ask the user to accept a problem check found that you leave, with your reason")
    aa.add_argument("video")
    aa.add_argument("problem", type=int, help="the problem's number in the latest check report of the video")
    aa.add_argument("why", help="why you leave it, which the user reads beside it; at most 300 characters")
    ap = sub.add_parser("app", help="open the framx app in your browser (serves until Ctrl-C)")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--page", default="library", help="library, new, run/ID, clip/ID, clip/ID/export, review/ID, memory or settings")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--inspect", dest="action", action="store_const", const="inspect", help="print saved state without a browser")
    mode.add_argument("--action", choices=["open", "inspect", "pause", "resume", "dismiss", "restore"], default="open")
    ap.add_argument("--item", default="", help="Memory rule ID or suggestion key")
    ap.add_argument("--version", default="", help="Memory item version")
    ap.add_argument("--query", default="", help="with --inspect, find saved clips by name, title, caption or dialogue")
    ap.add_argument("--json", action="store_true", help="return errors as JSON too, with --inspect")
    ap.add_argument("--offset", type=int, default=0, help="continue from next in a page result")
    prefs = sub.add_parser("settings", help="read or change local app settings for future runs")
    prefs.add_argument("--agent", choices=["claude", "codex", "dsh", "opencode"], default="", help="scope of the model and effort")
    prefs.add_argument("--choices", action="store_true", help="include presets and effort levels for this agent")
    prefs.add_argument("--model", default="", help="model ID to save and use, or auto to inherit")
    prefs.add_argument("--effort", default="", help="reasoning effort, or auto to inherit")
    prefs.add_argument("--remove", default="", help="forget a custom model ID")
    prefs.add_argument("--default-agent", default="", help="agent selected for new clips")
    prefs.add_argument("--access", choices=["own", "full"], default="")
    prefs.add_argument("--language", choices=["system", "en", "zh"], default="", help="Studio interface language")
    prefs.add_argument("--appearance", choices=["system", "light", "dark"], default="")
    prefs.add_argument("--clips", default="", help="absolute folder for new clips")
    ap.add_argument("--model", help="opening model for Auto, such as claude-opus-5-5. A saved model takes priority")
    v = sub.add_parser("review", help="open a rendered video in the framx app (serves until Ctrl-C)")
    v.add_argument("video")
    v.add_argument("--port", type=int, default=0)
    fb = sub.add_parser("feedback", help="what changed in reviews of a rendered video (or recent videos) since last asked")
    fb.add_argument("video", nargs="?")
    fb.add_argument("--purpose")
    sub.add_parser("lessons", help="which kinds of problems agents leave unfixed, from every check_video run")
    us = sub.add_parser("usage", help="how long framx's tool calls took and what they sent back to the agent, framx's "
                                      "fixed footprint (--static), or a Claude Code log's tokens, price and time by tool")
    us.add_argument("--since", type=float, metavar="DAYS", help="only the calls of the last DAYS days")
    us.add_argument("--run", metavar="ID", help="only the calls of one run (FRAMX_RUN)")
    us.add_argument("--static", action="store_true", help="what each tool definition, the instructions and the skill add")
    us.add_argument("--without", metavar="TOOLS", help="with --static: the total with these tools hidden, as a,b")
    us.add_argument("--log", metavar="FILE", help="a Claude Code stream-json log (claude -p --output-format stream-json "
                                                  "--verbose) to attribute by tool")
    us.add_argument("--json", action="store_true")
    pr = sub.add_parser("profile", help="your preferences: setting defaults, rules, reference cuts and spellings")
    pr.add_argument("--purpose")
    learn = sub.add_parser("learn-rules", help="discover editorial rules from saved reviews and optionally save them")
    learn.add_argument("--purpose", required=True)
    learn.add_argument("--rule", help="a reusable editorial choice inferred from the cited reviews")
    learn.add_argument("--reviews", nargs="+", metavar="ID", help="supporting review IDs for --rule")
    learn.add_argument("--save", action="store_true", help="persist inferences (default: preview only)")
    rf = sub.add_parser("reference", help="save a finished clip as an approved reference cut for a purpose")
    rf.add_argument("video")
    rf.add_argument("--purpose")
    rf.add_argument("--note", default="")
    rm = sub.add_parser("remember", help="add a rule to your preferences (it applies at once)")
    rm.add_argument("rule")
    rm.add_argument("--purpose")
    rm.add_argument("--replaces", nargs="+", default=(), metavar="ID", help="rules it merges or replaces")
    fo = sub.add_parser("forget", help="remove a preference by the id profile shows")
    fo.add_argument("item")
    example = sub.add_parser("sample", help="copy 12 seconds of product footage to Speaker.mp4 for a first edit")
    example.add_argument("output", type=Path, nargs="?", default=Path("Speaker.mp4"), help="new .mp4 path")
    it = sub.add_parser("init", help="register framx's MCP server and skill with the agent harnesses on this Mac")
    it.add_argument("--harness", nargs="+", choices=["claude", "codex", "opencode", "antigravity", "dsh", "generic"],
                    help="which ones (default: every one installed)")
    it.add_argument("--dry-run", action="store_true", help="say what would change, change nothing")
    it.add_argument("--json", action="store_true")
    dr = sub.add_parser("doctor", help="check that framx works here and is set up in your agent harnesses")
    dr.add_argument("--json", action="store_true")
    dr.add_argument("--creative", action="store_true", help="include optional tools for creating material")
    dr.add_argument("--no-live", action="store_true", help="skip starting the MCP server")
    ct = sub.add_parser("creative-tools", help="find tools and resources for a shot without starting them")
    ct.add_argument("brief", nargs="?", default="", help="narrow suggestions to this shot")
    ct.add_argument("--json", action="store_true")
    ct.add_argument("--no-examples", action="store_true", help="omit shot examples and prompt collections")
    sr = sub.add_parser("self-review", help="review sampled frames with your agent and keep the original",
                        description="Review a full-quality framx MP4. Choose the original brief or a new direction. "
                                    "Only a verified alternative creates a separate MP4.")
    sr.add_argument("video")
    direction = sr.add_mutually_exclusive_group(required=True)
    direction.add_argument("--goal", help="send a new direction, edit details and sampled frames in up to two calls")
    direction.add_argument("--brief", help="reuse the original request, up to one call with the brief and sampled frames")
    sr.add_argument("--agent", choices=["claude", "codex"], required=True)
    sr.add_argument("--out", required=True, help="a new MP4 to create only if the edit passes review")
    sr.add_argument("--json", action="store_true")
    vp = sub.add_parser("video-prompts", help="preview local shot ideas without starting an edit")
    vp.add_argument("brief", help="what you want to see")
    vp.add_argument("--length", type=float, help="seconds for this shot")
    vp.add_argument("--shape", choices=("16:9", "9:16", "1:1", "4:5"))
    vp.add_argument("--timing", action="store_true", help="include the optional three-part shot plan")
    vp.add_argument("--pick", help="show one ID with its source and check, or off for the untouched brief")
    vp.add_argument("--purpose", help="respect saved editing rules for this audience")
    view = vp.add_mutually_exclusive_group()
    view.add_argument("--details", action="store_true", help="include checks, credits and source links")
    view.add_argument("--json", action="store_true", help="return structured matches without repeating the brief")
    view.add_argument("--prompt", action="store_true", help="print the portable draft without source links")
    sk = sub.add_parser("skill", help="print the framx skill (how an agent edits with framx), or install it")
    sk.add_argument("--harness", choices=["generic", "claude", "codex"], default="generic")
    sk.add_argument("--install", metavar="DIR", help="write the framx and create-and-edit-video-with-framx skills under DIR, such as ~/.agents/skills")
    sk.add_argument("--ref", help="print one bundled reference file (timelines, graphics, captions, material, moments, headless, directing, "
                                  "review-memory)")
    sk.add_argument("--list", action="store_true", help="list files installed by --install")
    tools = sub.add_parser("tools", help="list available MCP tools or show one exact input schema")
    tools.add_argument("name", nargs="?", default="list")
    call = sub.add_parser("call", help="run an MCP tool with its exact JSON arguments and return JSON")
    call.add_argument("name")
    call.add_argument("arguments", nargs=argparse.REMAINDER,
                      help="JSON object, file, - for stdin, or generated flags. Use framx call NAME --help")
    mc = sub.add_parser("mcp", help="serve the tools over MCP on stdio (default) or localhost Streamable HTTP")
    mc.add_argument("--video-prompts", action="store_true", help="also expose the read-only video_prompts tool")
    mc.add_argument("--self-review", action="store_true", help="expose self_review, which sends frames to Codex or Claude Code")
    mc.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    mc.add_argument("--http", action="store_true", help="shorthand for --transport streamable-http on 127.0.0.1")
    mc.add_argument("--host", default="127.0.0.1", help="loopback bind host for HTTP mode (default 127.0.0.1)")
    mc.add_argument("--port", type=int, default=8765, help="port for HTTP mode (default 8765)")
    mc.add_argument("--token", help="explicit Bearer token for HTTP mode (default: ~/.config/framx/http-token)")
    mc.add_argument("--no-auth", action="store_true", help="disable Bearer auth on localhost HTTP mode")
    # Chat agents sometimes use the tool spelling in a terminal. Only map
    # the subcommand. Never rewrite file names, quoted text or option values.
    argv = sys.argv[1:]
    if argv and contract.command(argv[0]) in sub.choices:
        argv[0] = contract.command(argv[0])
    a = p.parse_args(argv)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # so ffmpeg stops too and unfinished files go

    try:
        if a.cmd == "tools":
            from .server import mcp
            print(json.dumps(mcp.describe(a.name), indent=2, ensure_ascii=False))
        elif a.cmd == "call":
            import asyncio
            from . import tool_call
            args = tool_call.arguments(a.name, a.arguments, cut_list)
            answer = asyncio.run(tool_call.invoke(a.name, args))
            print(json.dumps(answer, ensure_ascii=False), flush=True)
            if answer.get("isError"):
                sys.exit(1)
            tool_call.serve_open_page(a.name, args)
        elif a.cmd == "deliver-versions":
            from . import delivery, versions
            if a.preview:
                if a.preview != Path("auto") and (a.preview.suffix.lower() not in (".jpg", ".jpeg")
                                                  or a.preview.is_symlink() or a.preview.exists()):
                    raise ValueError("Use --preview NEW.jpg or --preview auto.")
                if a.dry_run and not a.preview_times:
                    raise ValueError("Choose one to six --at times for a draft preview.")
                if not a.dry_run and a.sidecars == "all":
                    raise ValueError("A comparison sheet is already included. Omit --preview or set --sidecars none.")

            def save_preview(image):
                saved.append(delivery.save_sample(image, ".jpg", a.preview))

            saved = []
            result = versions.deliver_versions(a.video, a.directory, a.sizes, version=a.version, fit=a.fit,
                                               sync_text=_argument(a.sync_text, "sync_text"),
                                               layouts=_argument(a.layouts, "layouts"), preview_times=a.preview_times,
                                               max_bytes=a.max_bytes, sidecars=a.sidecars, preview=save_preview if a.preview else None,
                                               check=a.check, dry_run=a.dry_run, report=_edit_progress(a))
            if saved:
                result["sheet"] = saved[0]
            print(json.dumps(result, indent=2, ensure_ascii=False) if a.json else versions.summary(result))
            if result["status"] in ("partial", "error", "needs_review"):
                sys.exit(1 if result["status"] == "error" else 2)
        elif a.cmd in ("prepare-edit", "edit-video"):
            _edit_command(a)
        elif a.cmd == "index":
            from .index import build, summary
            print(summary(build(a.video, a.names, a.cloud, progress, False if a.no_speech else None,
                                a.other_languages, a.language)))
        elif a.cmd in ("media", "shots", "music", "snap", "fix-words", "narrate"):
            from . import server  # the same code the agent's tools run
            if a.cmd == "media":
                print(server.media(a.path))
            elif a.cmd == "music":
                print(server.music(a.file, a.length, a.start))
            elif a.cmd == "snap":
                print(server.snap(a.times, a.to, a.file, a.offset))
            elif a.cmd == "fix-words":
                print(server.fix_words(a.video, cut_list(a.fixes)))
            elif a.cmd == "narrate":
                script_text = Path(a.text).read_text() if _is_file(a.text) else a.text
                print(server.narrate(script_text, a.output, a.voice, a.speed, provider=a.provider))
            else:
                text, *sheets = server.shots(a.video, a.start, a.end, a.every)
                print(text)
                Path(a.out).mkdir(parents=True, exist_ok=True)
                for k, sheet in enumerate(sheets, 1):
                    path = Path(a.out) / f"{Path(a.video).stem}-shots-{k}.jpg"
                    path.write_bytes(sheet.data)
                    print(path)
        elif a.cmd == "transcript":
            print(edit.transcript(edit.Index(a.video), a.start, a.end, a.words, limit=10 ** 9))
        elif a.cmd == "search" and (a.ranges or a.hold or a.json or a.out is not None):
            from . import server  # the same code the agent's tool runs
            if not a.ranges and (a.json or a.out is not None):
                raise ValueError("--json and --out go with --ranges N (1 to 3); ordinary search prints text")
            found = server.ranged(a.video, a.query, a.ranges, a.hold, progress)
            data = found.data()
            if found.sheet:
                target, out = Path(a.video).expanduser().resolve(), Path(a.out or ".")
                out.mkdir(parents=True, exist_ok=True)
                path = out / f"{target.name if target.is_dir() else target.stem}-ranges.jpg"
                path.write_bytes(found.sheet)
                data["sheet"] = str(path.resolve())
            print(json.dumps(data, indent=1, ensure_ascii=False) if a.json else
                  found.text() + (f"\n{data['sheet']}" if found.sheet else ""))
        elif a.cmd == "search":
            from . import server  # the same code the agent's tool runs
            print(server.search(a.video, a.query, a.top, a.context, progress))
        elif a.cmd == "frames":
            from .media import frame_time, frames, zone_place
            Path(a.out).mkdir(parents=True, exist_ok=True)
            part = "-region-" + "-".join(f"{v:g}" for v in a.region) if a.region else ""  # a crop keeps its own name
            for t, jpeg in frames(a.video, a.times, a.width, a.grid, a.region):
                path = Path(a.out) / f"{Path(a.video).stem}-{frame_time(t)}{part}.jpg"
                path.write_bytes(jpeg)
                print(path)
            if a.region and isinstance(a.grid, str):
                print(f"region [{', '.join(f'{v:g}' for v in a.region)}]: {zone_place(a.grid, a.region)}")
        elif a.cmd == "plan":
            from . import memory
            p = edit.plan(edit.Index(a.video), cut_list(a.cuts), a.target, not a.word)
            if not a.target and (why := memory.too_long(a.purpose, p["length"])):
                p["problems"].append(why)
            print(edit.plan_report(p))
        elif a.cmd == "render":
            from .render import render, report
            focus = None
            if a.focus:
                if a.focus == ["follow"]:
                    focus = "follow"
                elif len(a.focus) == 2:
                    focus = [float(a.focus[0]), float(a.focus[1])]
                else:
                    raise ValueError('--focus takes "follow" or two numbers X Y')
            print(report(render(edit.Index(a.video), cut_list(a.cuts), a.output, False if a.no_captions else None,
                                a.size, a.fit, focus, a.end_card, a.card_seconds, a.length, a.purpose)))
        elif a.cmd == "timeline":
            from .render import render_timeline, report
            from .timeline import check_edit_fields
            request = cut_list(a.timeline)
            check_edit_fields(request)
            print(report(render_timeline(request, a.output, a.draft, a.dry_run, preview_frames=a.preview_frames)))
        elif a.cmd == "inspect":
            from . import revision
            info = revision.inspect(a.video)
            print(json.dumps(info, indent=1) if a.json else
                  f"{info['duration_s']:g} s, {info['width']}x{info['height']}, {info['fps']} fps, {info['format']}\n"
                  f"Render record {info['record']}. Comparison covers {info['scope']}.")
        elif a.cmd == "relink":
            from . import relink
            result = relink.relink(a.movie, a.folder, dry_run=a.dry_run, remember=a.remember)
            print(json.dumps(result, indent=2, ensure_ascii=False) if a.json else relink.summary(result))
        elif a.cmd in ("backup", "restore"):
            from . import projects
            if a.cmd == "backup":
                result = projects.backup(a.movie, a.directory, also=a.also, no_media=a.no_media, dry_run=a.dry_run)
            else:
                result = projects.restore(a.backup, a.directory, media=a.media, dry_run=a.dry_run)
            print(json.dumps(result, indent=2, ensure_ascii=False) if a.json else projects.summary(a.cmd, result))
        elif a.cmd == "diff":
            from . import revision, saved_comparison, verify
            try:
                rules = verify.load(a.rules) if a.rules is not None else None
                focus = json.loads(a.focus.read_text()) if a.focus else None
                if a.focus and not isinstance(focus, list):
                    p.error("--focus needs a JSON list")
                result = revision.compare(a.before, a.after, rules, report=progress, focus=focus,
                                          spans=saved_comparison.lined_up(a.before, a.after))
                if a.ab and result["highlights"]:
                    result["ab"] = revision.export_ab(result, a.ab)
                elif a.ab:
                    print("No paired highlights. Review the full comparison.", file=sys.stderr)
            except verify.InvalidRules as e:
                p.error(str(e))
            print(json.dumps(result, indent=1) if a.json else revision.summary(result))
            sys.exit({"fail": 3, "unknown": 4}.get(result["verification"], 0))
        elif a.cmd == "check":
            from . import capcheck, checks
            result = capcheck.check_video(a.video, a.source, progress, a.cloud)
            checks.numbered(a.video, result)
            print(json.dumps(result, indent=2, ensure_ascii=False) if a.json else checks.as_text(result))
            if a.strict and result["findings"]:
                sys.exit(2)
        elif a.cmd == "export":
            from .export import export_text
            print(export_text(a.video, format=a.format))
        elif a.cmd == "generate":
            from . import generate as gen
            cfg = gen.config()
            if not cfg:
                raise ValueError("no generator is set up: set FRAMX_GEN_API_KEY (and FRAMX_GEN_BASE_URL, FRAMX_GEN_IMAGE_MODEL, "
                                 "FRAMX_GEN_VIDEO_MODEL, FRAMX_GEN_LIMIT for other than the defaults). "
                                 "See https://github.com/Daveyuwang/framx/blob/main/docs/setup.md#image-and-video-generation")
            if a.task:
                r = gen.fetch(cfg, a.folder, a.task)
            elif a.video or a.from_draft:
                r = gen.video(cfg, a.folder, a.prompt, a.seconds, a.ratio, a.draft, a.from_draft, a.image, a.resolution, a.name,
                              references=a.references, last_image=a.last_image, audio=a.audio)
            elif not a.prompt:
                raise ValueError("give a prompt")
            elif a.image or a.last_image or a.audio:
                raise ValueError("--image, --last-image and --audio are for a shot (--video); a picture keeps the look of "
                                 "pictures given with --references")
            else:
                r = gen.picture(cfg, a.folder, a.prompt, a.size, a.transparent, a.name, references=a.references)
            print(gen.report(r, a.folder, cfg))
        elif a.cmd == "sample":
            from .sample_files import MOVIE, save_sample
            path = a.output.expanduser()
            if path.suffix.lower() != ".mp4":
                raise ValueError("choose a new .mp4 file")
            try:
                print(save_sample(MOVIE.read_bytes(), ".mp4", path))
            except FileExistsError:
                raise ValueError(f"{path} already exists. Choose another path, e.g. framx sample Take2.mp4") from None
        elif a.cmd == "init":
            from . import init
            r = init.run(a.harness, a.dry_run)
            print(json.dumps(r, indent=1) if a.json else init.report(r))
            if any(h["status"] == "failed" for h in r["harnesses"]):
                sys.exit(1)
        elif a.cmd == "doctor":
            from . import doctor
            r = doctor.run(live=not a.no_live, creative=a.creative)
            print(json.dumps(r, indent=1) if a.json else doctor.report(r))
            if not r["ok"]:
                sys.exit(1)
        elif a.cmd == "creative-tools":
            from . import creative
            inventory = creative.discover(a.brief, examples=not a.no_examples)
            print(json.dumps(inventory, indent=1) if a.json else creative.report(inventory))
        elif a.cmd == "self-review":
            from .self_review import review_copy
            result = review_copy(a.video, a.brief if a.brief is not None else a.goal, a.agent, a.out,
                                 original_brief=a.brief is not None)
            if a.json:
                print(json.dumps(result, separators=(",", ":"), ensure_ascii=False))
            else:
                print(result["message"])
                if "candidate" in result:
                    print(f'{result["at"]:.2f}s  {result["evidence"]}\nCompare with {result["candidate"]}')
        elif a.cmd == "video-prompts":
            from . import prompts
            result = prompts.lookup(a.brief, a.length, a.shape, pick=a.pick, purpose=a.purpose, timing=a.timing)
            if a.json:
                # The caller has the original wording. Only --prompt returns it.
                result.pop("brief")
                for match in result["matches"]:
                    if match["source"] == match["url"]:
                        match.pop("source")
                print(json.dumps(result, separators=(",", ":"), ensure_ascii=False))
            else:
                print(prompts.enhanced(result) if a.prompt else prompts.report(result, compact=not (a.details or a.pick)))
        elif a.cmd == "skill":
            from . import skill
            if a.list:
                print("\n".join(skill.installation(a.harness)))
            elif a.ref:
                print(skill.reference(a.ref), end="")
            else:
                print(f"wrote {skill.install(a.install, a.harness)}" if a.install else skill.text(a.harness), end="" if not a.install else "\n")
        elif a.cmd == "adopt":
            from .review import adopt
            print(adopt(a.video, a.change))
        elif a.cmd == "ask-to-accept":
            from .checks import ask
            print(ask(a.video, a.problem, a.why))
        elif a.cmd == "settings":
            from .app import App
            from .app_control import compact, configure
            print(compact(configure(App(), agent=a.agent, model=a.model, effort=a.effort, remove=a.remove,
                                    choices=a.choices, default_agent=a.default_agent, access=a.access,
                                    appearance=a.appearance, clips=a.clips, language=a.language)))
        elif a.cmd in ("app", "review"):
            from .app_control import compact, interact, route
            from .app import App, open_page
            page = App()
            if a.cmd == "app":
                if a.json and a.action != "inspect":
                    raise ValueError("Use app --inspect --json to read saved state without opening a browser.")
                if a.action and a.action != "open":
                    if a.model:
                        raise ValueError("Use --model only for open. Use settings to save a model.")
                    print(compact(interact(page, a.page, a.action, a.offset, a.item, a.version, a.query)))
                    return
                if a.item or a.version or a.offset or a.query:
                    raise ValueError("Specify --inspect for a search or pagination, or the Memory action.")
                if a.model:
                    page.use_model(a.model)
            url = page.url(route(a.page), port=a.port) if a.cmd == "app" else page.clip_url(a.video, a.port)
            page.publish()
            print(url, flush=True)
            open_page(url)
            print("serving the framx app; Ctrl-C stops it", file=sys.stderr)
            try:
                threading.Event().wait()
            except KeyboardInterrupt:
                pass
            finally:
                from .review import stop_saving
                page.unpublish()
                stop_saving()
        elif a.cmd == "usage":
            from . import usage
            if a.static or a.without:
                r = usage.static([t.strip() for t in (a.without or "").split(",") if t.strip()])
                print(json.dumps(r, indent=1) if a.json else usage.static_text(r))
            elif a.log:
                r = usage.attribute(Path(a.log).expanduser(), usage.read())
                print(json.dumps(r, indent=1) if a.json else usage.attribution_text(r))
            else:
                rows, where = usage.read(since_days=a.since, run=a.run), str(usage.log_path())
                print(json.dumps({"log": where, "calls": len(rows), "tools": usage.summary(rows)}, indent=1) if a.json
                      else usage.summary_text(rows, where))
        elif a.cmd in ("feedback", "learn-rules", "profile", "reference", "remember", "forget", "lessons"):
            from . import briefing, memory, reference_cuts
            if a.cmd == "feedback":
                print(briefing.feedback_text(a.video, a.purpose))
            elif a.cmd == "learn-rules":
                from .learning import learn_rules
                print(json.dumps(learn_rules(a.purpose, a.rule, a.reviews, a.save), ensure_ascii=False))
            elif a.cmd == "lessons":
                from . import lessons
                print(lessons.report())
            elif a.cmd == "profile":
                print(briefing.profile_text(a.purpose))
            elif a.cmd == "reference":
                item = reference_cuts.add_reference(a.video, a.purpose, a.note, report=progress)
                print(f"remembered [{item['id']}] {memory.describe(item)}")
            elif a.cmd == "remember":
                item = memory.remember(a.rule, a.purpose, None, a.replaces, confirmed=True)
                print(f"remembered [{item['id']}] {memory.describe(item)}")
            else:
                print(memory.forget(a.item))
        else:
            from .server import serve
            transport = "streamable-http" if a.http else a.transport
            serve(transport=transport, host=a.host, port=a.port, token=a.token, no_auth=a.no_auth,
                  prompt_tool=a.video_prompts, review_tool=a.self_review)
    except (OSError, LookupError, ValueError, RuntimeError) as e:
        if a.cmd == "call" or (a.cmd in ("prepare-edit", "edit-video", "deliver-versions", "app", "relink", "backup", "restore") and a.json):
            print(json.dumps({"status": "error", "command": a.cmd, "error": str(e)}, ensure_ascii=False))
            sys.exit(1)
        sys.exit(f"framx: {e}")
    except Exception as e:  # a tool's own error, raised for the agent: its message is the whole story
        if type(e).__name__ != "ToolError":
            raise
        sys.exit(f"framx: {e}")
