"""Shared vocabulary of the typed MCP handlers and the command line."""
from typing import Literal, get_args

Fit = Literal["auto", "crop", "pad", "blur", "cover", "contain"]
Check = Literal["auto", "media", "full"]
Sidecars = Literal["all", "srt", "none"]
Direction = Literal["reverse", "pingpong"]
MusicBed = Literal["start", "end"]
Mode = Literal["auto", "speech", "shots", "timeline"]

EDIT_OPTIONS = {"fit": Fit, "check": Check, "sidecars": Sidecars, "direction": Direction, "music_bed": MusicBed, "mode": Mode}
CORE = frozenset({"prepare_edit", "edit_video", "deliver_versions", "diff_video", "check_video", "frames",
                  "review", "app", "export", "remember"})
OPTIONAL = frozenset({"generate", "video_prompts", "self_review"})
COMMANDS = {"index_video": "index", "check_video": "check", "plan_cuts": "plan", "diff_video": "diff"}


def command(name: str) -> str:
    return COMMANDS.get(name, name.replace("_", "-"))


def valid_option(field, value):
    choices = get_args(EDIT_OPTIONS[field])
    if value is not None and value not in choices:
        raise ValueError(f"Choose {field} from {', '.join(choices)}.")
    return value
