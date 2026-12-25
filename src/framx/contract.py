"""Shared vocabulary of the typed MCP handlers and the command line."""
from difflib import get_close_matches
from typing import Literal, get_args

Fit = Literal["auto", "crop", "pad", "blur", "cover", "contain"]
Check = Literal["auto", "media", "full"]
Sidecars = Literal["all", "srt", "none"]
Direction = Literal["reverse", "pingpong"]
Codec = Literal["h264", "hevc", "h265", "copy"]
MusicBed = Literal["start", "end"]
Mode = Literal["auto", "speech", "shots", "timeline"]

EDIT_OPTIONS = {"fit": Fit, "check": Check, "sidecars": Sidecars, "direction": Direction, "music_bed": MusicBed, "mode": Mode, "codec": Codec}
CORE = frozenset({"prepare_edit", "edit_video", "deliver_versions", "diff_video", "check_video", "frames",
                  "review", "app", "export", "remember"})
# Keep the shared contract for export and memory, even when an agent only looks them up on demand.
CHAT = CORE - {"export", "remember"}
OPTIONAL = frozenset({"generate", "video_prompts", "self_review"})
# Accepted by name, but not in the definitions every agent session loads. Agents edit as well or better without them.
# A reply names `unsaved` when the user has changes to build on, and `flatten` when an edit cannot be opened again. Agents that saw
# `flatten` took it for a way to leave the movie alone, and lost the edit.
UNLISTED = {"edit_video": frozenset({"remove_silence", "stabilize", "look", "voice_clean", "unsaved", "flatten"})}
COMMANDS = {"index_video": "index", "check_video": "check", "plan_cuts": "plan", "diff_video": "diff"}


def command(name: str) -> str:
    return COMMANDS.get(name, name.replace("_", "-"))


def suggestion(value, choices):
    matches = get_close_matches(str(value), sorted(choices), n=1, cutoff=.6)
    return f"Did you mean {matches[0]}?" if matches else ""


def argument_error(name, unknown, fields):
    key = unknown[0]
    advice = {
        "overwrite": "Choose a fresh output path. Existing files stay untouched.",
        "start": "Keep a time range with cuts=[[start,end]].",
        "end": "Keep a time range with cuts=[[start,end]].",
        "duration": "Set retime_to for a new playing time or cuts for an excerpt.",
        "text": 'Add a label with add_text={"text":"Title","end":2}.',
        "path": "Use video for the source and output for the new file.",
        "fillers": 'Drop each um and uh with remove="fillers".',
    }.get("fillers" if "filler" in key else key) if name == "edit_video" else None
    if not advice and "timeline" in fields:
        from .timeline import EDIT_FIELDS
        if key in EDIT_FIELDS:
            advice = f"Put {key} inside timeline" + (f', or set it on a saved movie with replace={{"/{key}": ...}} and version.' if "replace" in fields else ".")
    hint = advice or suggestion(key, fields) or f"See framx tools {name}."
    return f"{name} has no argument {', '.join(unknown)}. {hint} No work started."


def inside_timeline(arguments, unknown):
    """The arguments with those that belong to the timeline moved into it, or None when that does not settle all of them."""
    from .timeline import EDIT_FIELDS
    plan = arguments.get("timeline")
    if isinstance(plan, dict) and set(unknown) <= EDIT_FIELDS - plan.keys():
        return {**{k: v for k, v in arguments.items() if k not in unknown}, "timeline": {**plan, **{k: arguments[k] for k in unknown}}}


def valid_option(field, value):
    if (field, value) == ("mode", "transcript"):
        return "speech"
    choices = get_args(EDIT_OPTIONS[field])
    if value is not None and value not in choices:
        hint = suggestion(value, choices)
        raise ValueError(f"Choose {field} from {', '.join(choices)}. {hint}".rstrip())
    return value
