"""The vidx skill: how an agent edits with vidx, kept once in the package (skills/vidx/SKILL.md) and written out for
each harness. Claude Code's and Codex's plugins carry their own copies, made here (tests check they match)."""
import os
import tempfile
from pathlib import Path

CANONICAL = Path(__file__).parent / "skills" / "vidx" / "SKILL.md"
INTRO = "Its tools come from vidx's MCP server (`vidx mcp`). If they are not loaded in this session yet, each tool is also a " \
        "`vidx` command in the shell (`vidx --help`), so you can start at once."
NO_REQUEST = ("**No request** (the user only asked for vidx): open the vidx app with the vidx `app` tool (or `vidx app`). Pass "
              "`model` as your own model id, which your system prompt names, so clips")
MISSING = ("If neither the vidx tools nor the `vidx` command exist, vidx is not installed: follow "
           "https://github.com/Daveyuwang/vidx/blob/main/AGENT_SETUP.md, which installs it, registers it with your harness "
           "(`vidx init`) and checks the setup (`vidx doctor`).")
PLUGIN_MISSING = ("If the vidx tools are missing, vidx is not installed: tell the user to run "
                  "`uv tool install git+https://github.com/Daveyuwang/vidx` and start a new session.")
DESCRIPTION_END = "edit of video files on this Mac."
HARNESSES = ("generic", "claude", "codex")


def text(harness: str = "generic") -> str:
    """The skill as a harness takes it: "generic" for any agent that reads SKILL.md files (Codex, OpenCode, DeepSeek
    Harness, Antigravity, ~/.agents/skills), "claude" and "codex" for vidx's own plugins, which start the server."""
    s = CANONICAL.read_text()
    if harness == "generic":
        return s
    if harness == "claude":
        rep = [(DESCRIPTION_END + "\n---", DESCRIPTION_END[:-1] + ", or types /vidx.\n"
                'argument-hint: "[the video you want, and from which files] (nothing opens the app)"\n---'),
               (INTRO, "Its tools come from the vidx server this plugin starts.\n\nThe request: $ARGUMENTS"),
               (NO_REQUEST, "**No request**: open the vidx app with the vidx `app` tool. Pass `model` as your own model id, "
                            "which your system prompt names (such as claude-opus-5-5), so clips"),
               ("**A request** (what video, from which files):", "**A request**:"), (MISSING, PLUGIN_MISSING)]
    elif harness == "codex":
        rep = [(DESCRIPTION_END + "\n---", DESCRIPTION_END[:-1] + ", or invokes the vidx skill.\n---"),
               (INTRO, "Its tools come from the vidx server this plugin starts."),
               (NO_REQUEST, "**No request** (the user only invoked this skill): open the vidx app with the vidx `app` tool. "
                            "Pass `model` as your own model id, which your system prompt names (such as gpt-6.2-sol), so clips"),
               (MISSING, PLUGIN_MISSING)]
    else:
        raise ValueError(f"harness: give one of {', '.join(HARNESSES)}, not {harness!r}")
    for a, b in rep:
        if a not in s:
            raise RuntimeError(f"the canonical skill no longer has {a[:50]!r}: update skill.text")
        s = s.replace(a, b, 1)
    return s


def install(folder, harness: str = "generic") -> Path:
    """Write the skill as <folder>/vidx/SKILL.md, replacing an older copy in one step. Returns its path."""
    target = Path(folder).expanduser() / "vidx" / "SKILL.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".SKILL.", suffix=".md")
    with os.fdopen(fd, "w") as f:
        f.write(text(harness))
    os.replace(tmp, target)
    return target
