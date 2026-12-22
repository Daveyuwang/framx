"""The framx skill: how an agent edits with framx, kept once in the package (skills/framx/SKILL.md and its
references/) and written out for each harness. Claude Code's, Codex's and Antigravity's plugins carry copies made
here (tests check they match)."""
import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).parent / "skills" / "framx"
CANONICAL = ROOT / "SKILL.md"
REFERENCES_DIR = ROOT / "references"
INTRO = "Use MCP (`framx mcp`). In a shell each tool is also a `framx` command (`framx --help`)."
TASK = "create-and-edit-video-with-framx"
TASK_FILE = ROOT.parent / TASK / "SKILL.md"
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
    Harness, Antigravity, ~/.agents/skills), "claude" and "codex" for those harnesses (with plugin=True for framx's
    bundled plugins that start the server, and plugin=False for standalone ~/.claude/skills installs)."""
    s = CANONICAL.read_text()
    if harness == "generic":
        return s
    if harness not in HARNESSES:
        raise ValueError(f"harness: give one of {', '.join(HARNESSES)}, not {harness!r}")
    header, body = s.split("\n---\n", 1)
    if harness == "claude":
        header += '\nargument-hint: "[the video you want and any files to use] (nothing opens the app)"'
    intro = ("Use the framx tools this plugin starts, or the framx CLI if a tool is unavailable." if plugin else INTRO)
    if harness == "claude":
        intro += "\n\nThe request is $ARGUMENTS"
    if INTRO not in body:
        raise RuntimeError("update skill.INTRO to match the canonical skill")
    return header + "\n---\n" + body.replace(INTRO, intro, 1)


def installation(harness: str = "generic", plugin: bool = True) -> dict[str, str]:
    """Keep the familiar command and a task-named entry for hosts that discover skills by name."""
    files = {f"framx/{rel}": text for rel, text in bundle(harness, plugin=plugin).items()}
    files[f"{TASK}/SKILL.md"] = TASK_FILE.read_text()
    return files


def _atomic_write(target: Path, content: str):
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.stem}.", suffix=target.suffix)
    with os.fdopen(fd, "w") as f:
        f.write(content)
    os.replace(tmp, target)


def install(folder, harness: str = "generic", plugin: bool = True) -> Path:
    """Install both entry points atomically per file. Return the canonical SKILL.md path."""
    base = Path(folder).expanduser()
    for rel, content in installation(harness, plugin=plugin).items():
        _atomic_write(base / rel, content)
    return base / "framx" / "SKILL.md"
