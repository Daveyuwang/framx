"""The vidx skill: how an agent edits with vidx, kept once in the package (skills/vidx/SKILL.md and its
references/) and written out for each harness. Claude Code's, Codex's and Antigravity's plugins carry copies made
here (tests check they match)."""
import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).parent / "skills" / "vidx"
CANONICAL = ROOT / "SKILL.md"
REFERENCES_DIR = ROOT / "references"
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


def references() -> dict[str, Path]:
    """Reference markdown files bundled beside SKILL.md, keyed by stem (such as 'timelines')."""
    if not REFERENCES_DIR.is_dir():
        return {}
    return {p.stem: p for p in sorted(REFERENCES_DIR.glob("*.md"))}


def reference(name: str) -> str:
    """Read one bundled reference file by stem or filename (such as 'timelines' or 'timelines.md')."""
    key = name[:-3] if name.endswith(".md") else name
    refs = references()
    if key not in refs:
        raise LookupError(f"no skill reference {name!r}: choose one of {', '.join(refs) or 'none'}")
    return refs[key].read_text()


def bundle(harness: str = "generic", plugin: bool = True) -> dict[str, str]:
    """Every file in the skill bundle as {relative_path: text}, SKILL.md first."""
    out = {"SKILL.md": text(harness, plugin=plugin)}
    for p in sorted(REFERENCES_DIR.glob("*.md")) if REFERENCES_DIR.is_dir() else ():
        out[f"references/{p.name}"] = p.read_text()
    return out


def frontmatter(content: str | None = None) -> dict[str, str]:
    """Parse the simple YAML frontmatter key: value header of SKILL.md."""
    raw = content if content is not None else text()
    lines = raw.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    out: dict[str, str] = {}
    for ln in lines[1:]:
        if ln.strip() == "---":
            break
        if ":" in ln:
            k, v = ln.split(":", 1)
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
                v = v[1:-1]
            out[k.strip()] = v
    return out


def text(harness: str = "generic", plugin: bool = True) -> str:
    """The skill as a harness takes it: "generic" for any agent that reads SKILL.md files (Codex, OpenCode, DeepSeek
    Harness, Antigravity, ~/.agents/skills), "claude" and "codex" for those harnesses (with plugin=True for vidx's
    bundled plugins that start the server, and plugin=False for standalone ~/.claude/skills installs)."""
    s = CANONICAL.read_text()
    if harness == "generic":
        return s
    if harness == "claude":
        rep = [(DESCRIPTION_END + "\n---", DESCRIPTION_END[:-1] + ", or types /vidx.\n"
                'argument-hint: "[the video you want, and from which files] (nothing opens the app)"\n---')]
        if plugin:
            rep += [(INTRO, "Its tools come from the vidx server this plugin starts.\n\nThe request: $ARGUMENTS"),
                    (NO_REQUEST, "**No request**: open the vidx app with the vidx `app` tool. Pass `model` as your own model id, "
                                 "which your system prompt names (such as claude-opus-5-5), so clips"),
                    ("**A request** (what video, from which files):", "**A request**:"), (MISSING, PLUGIN_MISSING)]
        else:
            rep += [(INTRO, INTRO + "\n\nThe request: $ARGUMENTS")]
    elif harness == "codex":
        rep = [(DESCRIPTION_END + "\n---", DESCRIPTION_END[:-1] + ", or invokes the vidx skill.\n---")]
        if plugin:
            rep += [(INTRO, "Its tools come from the vidx server this plugin starts."),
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


def _atomic_write(target: Path, content: str):
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.stem}.", suffix=target.suffix)
    with os.fdopen(fd, "w") as f:
        f.write(content)
    os.replace(tmp, target)


def install(folder, harness: str = "generic", plugin: bool = True) -> Path:
    """Write SKILL.md and its references/ under <folder>/vidx/, replacing older copies atomically. Returns SKILL.md."""
    base = Path(folder).expanduser() / "vidx"
    for rel, content in bundle(harness, plugin=plugin).items():
        _atomic_write(base / rel, content)
    return base / "SKILL.md"
