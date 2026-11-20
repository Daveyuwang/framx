"""The vidx command line: the MCP tools as commands, plus `vidx mcp` to serve them."""
import argparse
import json
import sys
import threading
from pathlib import Path

from . import __version__, edit


def progress(frac: float, msg: str):
    print(f"\r{100 * frac:5.1f}% {msg[:70]:<70}", end="", file=sys.stderr, flush=True)
    if frac >= 1:
        print(file=sys.stderr)


def cut_list(arg: str) -> list:
    """A cut list given as JSON text or as the path of a JSON file."""
    return json.loads(Path(arg).read_text() if Path(arg).is_file() else arg)


def main():
    p = argparse.ArgumentParser(prog="vidx", description="Edit video by what is said in it, on a Mac.")
    p.add_argument("--version", action="version", version=f"vidx {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("index", help="transcribe a video with word timing and find its shots (cached)")
    i.add_argument("video")
    i.add_argument("--names", nargs="*", help="names and terms, spelled as captions should show them "
                                               "(replaces the earlier list; give none to clear it)")
    i.add_argument("--cloud", action=argparse.BooleanOptionalAction, default=None,
                   help="check disagreements with the configured cloud listener (default: on when configured)")
    t = sub.add_parser("transcript", help="what is said, by sentence or by word")
    t.add_argument("video")
    t.add_argument("--start", type=edit.secs)
    t.add_argument("--end", type=edit.secs)
    t.add_argument("--words", action="store_true")
    s = sub.add_parser("search", help="find sentences by keywords or a phrase")
    s.add_argument("video")
    s.add_argument("query")
    s.add_argument("--top", type=int, default=8)
    s.add_argument("--context", type=int, default=0)
    f = sub.add_parser("frames", help="save pictures of a video at given times as JPEG files")
    f.add_argument("video")
    f.add_argument("times", nargs="+", type=edit.secs)
    f.add_argument("--width", type=int, default=640)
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
    r.add_argument("--fit", choices=["crop", "pad"], help="default: your profile, else crop")
    r.add_argument("--focus", type=float, nargs=2, metavar=("X", "Y"),
                   help="with --fit crop, the point to keep in frame as fractions of the picture (default 0.5 0.5)")
    r.add_argument("--end-card", nargs="+", metavar="LINE", help="lines of a closing title card")
    r.add_argument("--card-seconds", type=float, default=2.0)
    r.add_argument("--length", type=float, help="total length with the end card; the card takes what the cuts leave")
    r.add_argument("--purpose", help="who the video is for and where it goes, such as 'LinkedIn reel for managers'")
    c = sub.add_parser("check", help="compare a video's burned-in captions with its sound")
    c.add_argument("video")
    c.add_argument("--source", help="the source video, if vidx did not render this one")
    c.add_argument("--cloud", action=argparse.BooleanOptionalAction, default=None)
    ap = sub.add_parser("app", help="open the vidx app in your browser (serves until Ctrl-C)")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--model", help="the model clips started in the app run on, such as claude-opus-5-5 "
                                    "(default: your Claude Code or Codex setting)")
    v = sub.add_parser("review", help="open a rendered video in the vidx app (serves until Ctrl-C)")
    v.add_argument("video")
    v.add_argument("--port", type=int, default=0)
    fb = sub.add_parser("feedback", help="what changed in reviews of a rendered video since last asked")
    fb.add_argument("video")
    pr = sub.add_parser("profile", help="your preferences: setting defaults, rules and spellings")
    pr.add_argument("--purpose")
    rm = sub.add_parser("remember", help="add a rule to your preferences (it applies at once)")
    rm.add_argument("rule")
    rm.add_argument("--purpose")
    rm.add_argument("--replaces", nargs="+", default=(), metavar="ID", help="rules it merges or replaces")
    fo = sub.add_parser("forget", help="remove a preference by the id profile shows")
    fo.add_argument("item")
    sub.add_parser("mcp", help="serve the tools over MCP on stdio")
    a = p.parse_args()

    try:
        if a.cmd == "index":
            from .index import build, summary
            print(summary(build(a.video, a.names, a.cloud, progress)))
        elif a.cmd == "transcript":
            print(edit.transcript(edit.Index(a.video), a.start, a.end, a.words, limit=10 ** 9))
        elif a.cmd == "search":
            print(edit.search(edit.Index(a.video), a.query, a.top, a.context))
        elif a.cmd == "frames":
            from .media import frames
            Path(a.out).mkdir(parents=True, exist_ok=True)
            for t, jpeg in frames(a.video, a.times, a.width):
                path = Path(a.out) / f"{Path(a.video).stem}-{t:.2f}.jpg"
                path.write_bytes(jpeg)
                print(path)
        elif a.cmd == "plan":
            from . import feedback
            p = edit.plan(edit.Index(a.video), cut_list(a.cuts), a.target, not a.word)
            if not a.target and (why := feedback.too_long(a.purpose, p["length"])):
                p["problems"].append(why)
            print(edit.plan_report(p))
        elif a.cmd == "render":
            from .render import render, report
            print(report(render(edit.Index(a.video), cut_list(a.cuts), a.output, False if a.no_captions else None,
                                a.size, a.fit, a.focus, a.end_card, a.card_seconds, a.length, a.purpose)))
        elif a.cmd == "check":
            from .capcheck import report_text, run
            print(report_text(run(a.video, a.source, a.cloud, progress)))
        elif a.cmd in ("app", "review"):
            from .app import App, open_page
            page = App()
            if a.cmd == "app" and a.model:
                page.use_model(a.model)
            url = page.url(port=a.port) if a.cmd == "app" else page.clip_url(a.video, a.port)
            print(url, flush=True)
            open_page(url)
            print("serving the vidx app; Ctrl-C stops it", file=sys.stderr)
            try:
                threading.Event().wait()
            except KeyboardInterrupt:
                pass
        elif a.cmd in ("feedback", "profile", "remember", "forget"):
            from . import feedback
            if a.cmd == "feedback":
                print(feedback.feedback_text(a.video))
            elif a.cmd == "profile":
                print(feedback.profile_text(a.purpose))
            elif a.cmd == "remember":
                item = feedback.remember(a.rule, a.purpose, None, a.replaces, confirmed=True)
                print(f"remembered [{item['id']}] {feedback.describe(item)}")
            else:
                print(feedback.forget(a.item))
        else:
            from .server import serve
            serve()
    except (FileNotFoundError, LookupError, ValueError, RuntimeError) as e:
        sys.exit(f"vidx: {e}")
