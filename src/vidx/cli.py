"""The vidx command line: the MCP tools as commands, plus `vidx mcp` to serve them."""
import argparse
import json
import sys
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
    pl = sub.add_parser("plan", help="snap a cut list to quiet points and whole sentences, fit a length, check it")
    pl.add_argument("video")
    pl.add_argument("cuts", help="JSON list of [start, end] pairs in output order, or a file holding one")
    pl.add_argument("--target", type=float)
    pl.add_argument("--word", action="store_true", help="snap to word gaps only, not whole sentences")
    r = sub.add_parser("render", help="render a cut list with captions")
    r.add_argument("video")
    r.add_argument("cuts")
    r.add_argument("output")
    r.add_argument("--no-captions", action="store_true")
    r.add_argument("--size", help="such as 1080x1920")
    r.add_argument("--fit", choices=["crop", "pad"], default="crop")
    c = sub.add_parser("check", help="compare a video's burned-in captions with its sound")
    c.add_argument("video")
    c.add_argument("--source", help="the source video, if vidx did not render this one")
    c.add_argument("--cloud", action=argparse.BooleanOptionalAction, default=None)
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
        elif a.cmd == "plan":
            print(edit.plan_report(edit.plan(edit.Index(a.video), cut_list(a.cuts), a.target, not a.word)))
        elif a.cmd == "render":
            from .render import render, report
            print(report(render(edit.Index(a.video), cut_list(a.cuts), a.output, not a.no_captions, a.size, a.fit)))
        elif a.cmd == "check":
            from .capcheck import report_text, run
            print(report_text(run(a.video, a.source, a.cloud, progress)))
        else:
            from .server import serve
            serve()
    except (FileNotFoundError, LookupError, ValueError, RuntimeError) as e:
        sys.exit(f"vidx: {e}")
