"""vidx as an MCP server over stdio."""
import functools
import subprocess
from pathlib import Path
from typing import Annotated, Literal

import anyio
from mcp.server.mcpserver import Context, Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import Field

from . import __version__, edit
from . import feedback as fb

INSTRUCTIONS = """vidx edits video files on this Mac by what is said in them. Times are seconds in the source video.
0. profile: the user's preferences from earlier reviews, for this video's purpose: setting defaults, the end card
   and the length they keep for that platform, rules and spellings. Follow them unless the user asks otherwise now.
1. index_video, once per file: Whisper transcribes it with word timing on this Mac (about a minute per 8 to 10
   minutes of video the first time; cached after). Pass names (people, products) to get their spelling right.
2. transcript and search: read what is said and when. frames: look at the picture at given times, to see who
   is on screen in a shot, where to keep the focus of a crop, and how a rendered video looks.
3. plan_cuts: give [start, end] pairs in output order. It moves every edge into the pause next to it, clear of
   the words' sound (Whisper's word times often end 0.1 to 0.3 s before the sound does), widens cuts to whole
   sentences, fits an optional target length inside the pauses, and lists problems.
4. render the cuts plan_cuts returned, with a purpose (who the video is for and where it goes). Captions come
   from the transcript and never run past their cut. It can crop to a new size around a focus point and close
   on a title card; with length, the card fills the cuts up to an exact total. Captions, size and fit you leave
   out come from the user's profile. It warns about edges that clip a word.
5. check_video on the result: OCR reads the burned-in captions and compares them with the sound.
6. review opens the result in the vidx app, where the user changes it word by word and renders it again. When they
   are done, feedback says what they changed and how to turn it into rules with remember: a rule from one review
   stays tentative until a review of another video supports it, or the user asks outright to remember it.
Always pass absolute paths."""

mcp = MCPServer("vidx", instructions=INSTRUCTIONS, version=__version__)
READ = ToolAnnotations(readOnlyHint=True)
Video = Annotated[str, Field(description="absolute path of the source video")]
Cuts = Annotated[list[list[float]], Field(description="[start, end] pairs in seconds of the source video, in output order")]


def progress(ctx: Context):
    return lambda frac, msg: anyio.from_thread.run(ctx.report_progress, round(100 * frac, 1), 100.0, msg)


def tool(**kw):
    """mcp.tool, with expected failures (a missing file, a video not indexed yet, bad input, ffmpeg
    errors) passed to the model as messages; the SDK shows other exceptions only as a bare error.
    Results go out as plain text: as structured output, a str came to the model JSON-escaped."""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except (OSError, LookupError, ValueError, RuntimeError, subprocess.SubprocessError) as e:
                raise ToolError(str(e)) from None
        return mcp.tool(structured_output=False, **kw)(wrapper)
    return deco


@tool(annotations=ToolAnnotations(idempotentHint=True))
def index_video(
    video: Video,
    ctx: Context,
    names: Annotated[list[str] | None, Field(description="names and terms that may be spoken, spelled as they "
                                                          "should appear in captions; replaces the earlier list")] = None,
    cloud: Annotated[bool | None, Field(description="send the short stretches the two local transcriptions disagree "
                                                    "on to the cloud listener the user set up (VIDX_CLOUD_* settings); "
                                                    "default: on when set up; false keeps everything on this Mac")] = None,
) -> str:
    """Transcribe a video on this Mac with word timing, find its shots and the quiet points between words.
    Required once per file before the other tools. Called again without names or cloud, it returns the
    existing index; with them, it redoes only the stages they change."""
    from .index import build, summary
    return summary(build(video, names, cloud, progress(ctx)))


@tool(annotations=READ)
def transcript(
    video: Video,
    start: Annotated[float | None, Field(description="from this time in seconds")] = None,
    end: Annotated[float | None, Field(description="to this time in seconds")] = None,
    words: Annotated[bool, Field(description="one word per line with Whisper's timing, and the span of its sound "
                                             "where that runs past Whisper's times")] = False,
) -> str:
    """What is said, as "[start-end] sentence" lines, with shot changes and pauses over 1.5 s. Words Whisper
    was unsure of are marked (?). A long transcript stops with the start time to continue from."""
    return edit.transcript(edit.Index(video), start, end, words)


@tool(annotations=READ)
def search(
    video: Video,
    query: Annotated[str, Field(description="keywords or an exact phrase")],
    top: int = 8,
    context: Annotated[int, Field(description="also show this many following sentences")] = 0,
) -> str:
    """Find the sentences that best match keywords or a phrase, with their times."""
    return edit.search(edit.Index(video), query, top, context)


@tool(annotations=READ)
def frames(
    video: Annotated[str, Field(description="absolute path of a video, a source or a rendered one")],
    times: Annotated[list[float], Field(description="1 to 12 times in seconds of that video")],
    width: Annotated[int, Field(description="width of each picture in pixels, 160 to 1280")] = 640,
) -> list[str | Image]:
    """Look at a video: one picture per time. Use it to see who is on screen in a shot (shot starts are in the
    transcript), where the speaker sits before cropping to a new size, and whether a rendered video's framing
    and captions look right."""
    from .media import frames as grab
    out = []
    for t, jpeg in grab(video, times, width):
        out += [f"{Path(video).name} at {t:.2f} s", Image(data=jpeg, format="jpeg")]
    return out


@tool(annotations=READ)
def plan_cuts(
    video: Video,
    cuts: Cuts,
    target: Annotated[float | None, Field(description="wanted total length of the cuts in seconds; an end card "
                                                       "adds its own seconds on top")] = None,
    whole_sentences: Annotated[bool, Field(description="widen every cut to whole sentences")] = True,
    purpose: Annotated[str | None, Field(description="who the video is for and where it goes; warns when the cuts "
                                                     "run over twice the length the user keeps for it")] = None,
) -> str:
    """Make a rough cut list safe to render: every edge moves into a pause, clear of the words' sound, cuts
    widen to whole sentences, and the total fits the target inside the pauses. Returns the cuts to render,
    what each one says, and the problems left (edges that clip a word, cuts inside sentences, overlaps,
    unsure words, wrong length, far longer than the user keeps for this purpose)."""
    p = edit.plan(edit.Index(video), cuts, target, whole_sentences)
    if not target and (why := fb.too_long(purpose, p["length"])):
        p["problems"].append(why)
    return edit.plan_report(p)


@tool()
def render(
    video: Video,
    cuts: Cuts,
    output: Annotated[str, Field(description="absolute path of the new .mp4 file")],
    captions: Annotated[bool | None, Field(description="burn in captions from the transcript; default: the user's "
                                                       "profile, else on")] = None,
    size: Annotated[str | None, Field(description='output size such as "1080x1920" for vertical video, or "source"; '
                                                  "default: the user's profile, else the source size")] = None,
    fit: Annotated[Literal["crop", "pad"] | None, Field(description="fill a new aspect ratio by cropping or by adding "
                                                                    "bars; default: the user's profile, else crop")] = None,
    focus: Annotated[list[float] | None, Field(description="with fit crop: the point to keep in frame, as [x, y] "
                                                           "fractions of the source picture, [0, 0] top left; "
                                                           "default the centre")] = None,
    end_card: Annotated[list[str] | None, Field(description="lines of a closing title card, such as a name and a "
                                                            "title; shown over the blurred last picture")] = None,
    card_seconds: Annotated[float, Field(description="how long the end card stays, 0.5 to 10 s; set by length "
                                                     "when that is given")] = 2.0,
    length: Annotated[float | None, Field(description="wanted total length in seconds, end card included: the card "
                                                       "lasts whatever the cuts leave, 1 to 3 s, and without a card "
                                                       "the cuts must already add up to it")] = None,
    purpose: Annotated[str | None, Field(description="who the video is for and where it goes, in a few words, such "
                                                     "as 'LinkedIn reel for managers'; picks the user's matching "
                                                     "preferences and is kept for review")] = None,
) -> str:
    """Render the cuts back to back into a new video with ffmpeg. Use the cuts plan_cuts returned. Captions
    come from the transcript and never run past their cut; an .srt copy is written next to the video.
    For a video of an exact length with an end card, pass length. Warns about cut edges that clip a word.
    It replaces an existing file only if vidx rendered it."""
    from .render import render as run, report
    return report(run(edit.Index(video), cuts, output, captions, size, fit, focus, end_card, card_seconds, length,
                      purpose))


@tool(annotations=READ)
def check_video(
    video: Annotated[str, Field(description="absolute path of a rendered video")],
    ctx: Context,
    source: Annotated[str | None, Field(description="the source video; known already for videos vidx rendered")] = None,
) -> str:
    """Compare the captions burned into a video with its sound: OCR reads the captions, Whisper hears the
    words. Reports caption words that differ from the speech, captions that stay on screen past a cut, and,
    for videos vidx rendered, cut edges that clip a word. Takes about a minute per minute of video."""
    from .capcheck import report_text, run
    return report_text(run(video, source, None, progress(ctx)))


APP = None  # the vidx app's server, started on first use


def the_app():
    global APP
    from .app import App
    APP = APP or App()
    return APP


@tool()
def app(
    model: Annotated[str | None, Field(description="your own model id, such as claude-opus-5-5 or gpt-6.2-sol: clips "
                                                   "the user starts in the app then run on it")] = None,
) -> str:
    """Open the vidx app in the user's browser: their clips and recordings, a form for a new clip that Claude
    Code or Codex then cuts while the user watches, the word-level editor and what vidx remembers. It works
    while this session runs."""
    from .app import open_page
    page = the_app()
    if model:
        page.use_model(model)
    url = page.url()
    return f"{'opened' if open_page(url) else 'open'} the vidx app: {url}\nIt works while this session runs."


@tool()
def review(video: Annotated[str, Field(description="absolute path of a video vidx rendered")]) -> str:
    """Open a rendered video in the vidx app in the user's browser. There the user moves cut edges word by
    word, drops, reorders or adds passages, fixes caption words, changes the shape, crop, captions, end card
    and length, and renders again to the same file. Call feedback when they are done."""
    from .app import open_page
    url = the_app().clip_url(video)
    opened = open_page(url)
    return (f"{'opened' if opened else 'open'} {Path(video).name} in the vidx app: {url}\n"
            "It works while this session runs. Ask the user to save their changes there and to tell you when "
            "they are done; then call feedback.")


@tool()
def feedback(video: Annotated[str, Field(description="absolute path of a video vidx rendered")]) -> str:
    """What the user changed in the vidx app since you last asked: passages dropped, added or trimmed,
    caption words corrected, settings changed, their note, the edit cost, and what they kept as preferences."""
    return fb.feedback_text(video)


@tool(annotations=READ)
def profile(
    purpose: Annotated[str | None, Field(description="who the video is for and where it goes, in a few words")] = None,
) -> str:
    """The user's preferences, kept on this Mac: setting defaults render applies, rules from their reviews
    and notes, and spellings index_video enforces. Read it before planning an edit."""
    return fb.profile_text(purpose)


@tool()
def remember(
    rule: Annotated[str, Field(description="one short sentence, such as 'Keep the audience laughter after a punchline'")],
    purpose: Annotated[str | None, Field(description="the kind of video it applies to; leave out for all videos")] = None,
    review: Annotated[str | None, Field(description="the review it comes from, such as e3, as feedback names it")] = None,
    replaces: Annotated[list[str] | None, Field(description="ids of rules this one merges or, in a conflict the user "
                                                            "settled, replaces; their support carries over")] = None,
    confirmed: Annotated[bool, Field(description="true only when the user asked you outright to remember it")] = False,
) -> str:
    """Store a rule about what to keep or cut, tone or pacing. One review's rule stays tentative until a review
    of another video supports it (pass that review and replaces=[the tentative rule's id]), or the user asks
    outright to remember it (confirmed). Picture settings, the end card and the length are learned without rules."""
    item = fb.remember(rule, purpose, review, replaces or (), confirmed)
    state = "applies now" if fb.active(item, {e["id"]: e["source"] for e in fb.edits()}) else \
        "tentative until a review of another video supports it"
    return f"remembered [{item['id']}] {fb.describe(item)}; {state}"


@tool()
def forget(item: Annotated[str, Field(description="the id profile lists, such as r3")]) -> str:
    """Remove a preference from the profile when the user asks."""
    return fb.forget(item)


def serve():
    mcp.run("stdio")
