"""framx init: register framx's MCP server and skill with the agent harnesses on this Mac, in each one's own config
format, so any of them can edit with framx. It never writes a secret's value: a harness passes keys from its own
environment by name, and ~/.config/framx/launch, when it exists, starts the server in place of framx and can set them.
A file it changes is copied first (<file>.before-framx-<time>). A registration of the user's own is left as it is; one
init wrote moves with framx (an absolute path to some framx or to ~/.config/framx/launch, then `mcp`). --dry-run shows what
it would do.

Formats, from each harness as installed on 2026-12-01: Claude Code (claude mcp add; skills in ~/.claude/skills), Codex
(~/.codex/config.toml [mcp_servers.framx]; ~/.agents/skills), OpenCode 2 (~/.config/opencode/opencode.json
mcp.servers.framx, or mcp.framx, which OpenCode 1 reads and OpenCode 2 still does; ~/.agents/skills), Antigravity (a plugin in
~/.gemini/config/plugins/framx with its own mcp_config.json and skill), DeepSeek Harness (an insert row in
~/.dsh/cordis.patch.yml, the layer every profile and the desktop app read, with toolCallTimeoutMs raised from its 60 s
default; ~/.agents/skills)."""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import yaml

from . import __version__, skill

HARNESSES = ("claude", "codex", "opencode", "antigravity", "dsh", "generic")
TIMEOUT = 1800  # seconds a tool call may take: indexing a long recording or checking a long clip takes minutes
MIN_TIMEOUT = 600  # below 10 minutes, indexing a long talk or checking a clip risks timing out
CODEX_APPS = ("/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex",
              "/Applications/Codex.app/Contents/Resources/codex")
OPENCODE_PATHS = ("~/.opencode/bin/opencode", "/opt/homebrew/bin/opencode", "/usr/local/bin/opencode")
SECRETS = ("FRAMX_CLOUD_API_KEY", "FRAMX_GEN_API_KEY", "FRAMX_VOICE_API_KEY")
OLD_ENV_NAMES = ["HOME", "PATH", "FRAMX_DATA", "FRAMX_CACHE", "FRAMX_NO_BROWSER", "FRAMX_CLOUD_BASE_URL", "FRAMX_CLOUD_API_KEY",
                 "FRAMX_CLOUD_MODEL", "FRAMX_CLOUD_EXTRA", "FRAMX_GEN_API_KEY", "FRAMX_GEN_BASE_URL", "FRAMX_GEN_IMAGE_MODEL",
                 "FRAMX_GEN_VIDEO_MODEL", "FRAMX_GEN_LIMIT", "FRAMX_GEN_EXTRA"]  # what init wrote for Codex up to 0.9.2
ENV_NAMES = [*OLD_ENV_NAMES, "HF_HUB_OFFLINE", "FRAMX_GEN_PROVIDER", "FRAMX_GEN_PROJECT", "FRAMX_GEN_REGION",
             "FRAMX_VOICE_PROVIDER", "FRAMX_VOICE_MODEL", "FRAMX_VOICE_API_KEY", "FRAMX_VOICE_ID", "FRAMX_PIPER_BIN",
             "FRAMX_USAGE_LOG", "FRAMX_DISABLED_TOOLS", "FRAMX_MCP_FULL"]


def home() -> Path:
    return Path.home()


def server_command() -> list[str]:
    """How a harness starts framx's MCP server: the user's ~/.config/framx/launch when it is there (their own build or
    settings), else this install's framx by its absolute path, which an app that starts servers with a short PATH
    still finds."""
    launch = home() / ".config" / "framx" / "launch"
    if launch.is_file() and os.access(launch, os.X_OK):
        return [str(launch), "mcp"]
    own = Path(sys.executable).with_name("framx")
    if own.exists():
        return [str(own), "mcp"]
    found = shutil.which("framx")
    return [found, "mcp"] if found else [sys.executable, "-m", "framx", "mcp"]


def shell_cli() -> tuple[str, str]:
    """Return the command for this installation and any PATH mismatch. Never run a different binary."""
    own = Path(sys.executable).with_name("framx")
    found = shutil.which("framx")
    if found and own.is_file():
        try:
            if own.samefile(found):
                return "framx", ""
        except OSError:
            pass
    cmd = shlex.quote(str(own)) if own.is_file() else shlex.join([sys.executable, "-m", "framx"])
    problem = f"PATH selects {found}, which may have different commands." if found else "No framx executable on PATH."
    return cmd, problem


def quoted(value) -> str:
    """A string or list as a TOML or YAML value: JSON's quoting with Unicode kept as it is (an escaped character beyond
    U+FFFF is a surrogate pair, which TOML rejects and PyYAML reads as two broken characters), except the characters
    one of the two forbids raw or reads as a line break, which go as \\uXXXX escapes both read."""
    return re.sub("[\x7f-\x9f\u2028\u2029\ufeff\ufffe\uffff\ud800-\udfff]", lambda m: f"\\u{ord(m[0]):04x}",
                  json.dumps(value, ensure_ascii=False))


def which(name: str, *more: str) -> str | None:
    found = shutil.which(name)
    return found or next((p for p in more if Path(p).exists()), None)


def detected() -> list[str]:
    """The harnesses installed for this user."""
    h = home()
    seen = {"claude": bool(which("claude")) or claude_home().is_dir(),
            "codex": bool(which("codex", *CODEX_APPS)) or codex_home().is_dir(),
            "opencode": bool(opencode_exe()) or opencode_home().is_dir(),
            "antigravity": Path("/Applications/Antigravity.app").exists() or bool(which("agy"))
            or (h / ".gemini" / "antigravity").is_dir() or (h / ".gemini" / "config").is_dir(),
            "dsh": bool(which("dsh")) or dsh_home().is_dir()}
    return [k for k, v in seen.items() if v]


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or home() / ".codex")


def claude_home() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or home() / ".claude")


def claude_json() -> Path:
    d = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(d) / ".claude.json" if d else home() / ".claude.json"


def opencode_exe() -> str | None:
    """OpenCode's command: on PATH, or where its installer and Homebrew put it (an app may start init with a short PATH)."""
    return which("opencode", *(str(Path(x).expanduser()) for x in OPENCODE_PATHS))


def opencode_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or home() / ".config") / "opencode"


def opencode_timeout_ms(cfg: dict, server: dict) -> int | None:
    """Effective OpenCode execution timeout in ms (per-server timeout.execution, integer timeout, or global mcp.timeout)."""
    t = server.get("timeout")
    if isinstance(t, (int, float)) and not isinstance(t, bool):
        return int(t)
    if isinstance(t, dict) and isinstance(t.get("execution"), (int, float)) and not isinstance(t.get("execution"), bool):
        return int(t["execution"])
    gt = (cfg.get("mcp") or {}).get("timeout") if isinstance(cfg.get("mcp"), dict) else None
    if isinstance(gt, dict) and isinstance(gt.get("execution"), (int, float)) and not isinstance(gt.get("execution"), bool):
        return int(gt["execution"])
    return None


def ours(command: list) -> bool:
    """A command framx init itself writes, which it may point elsewhere later: an absolute path to some framx, or
    ~/.config/framx/launch, with the argument mcp, or an absolute Python running -m framx mcp. A command of the user's own
    (a bare `framx mcp` found on PATH, a wrapper script) is left as it is."""
    command = [str(c) for c in command or []]
    if not command or not command[0].startswith("/"):
        return False
    if len(command) == 2 and command[1] == "mcp":
        return Path(command[0]).name == "framx" or Path(command[0]) == home() / ".config" / "framx" / "launch"
    return len(command) == 4 and command[1:] == ["-m", "framx", "mcp"]


def stale(p: "Plan", existing: list, cmd: list[str]) -> bool:
    """Whether an existing entry should run `cmd` instead: one init wrote that runs something else now (framx moved, or
    the user made a launch script since). The caller says so with moved() once it has changed it. A user's own command
    whose program is gone is reported, not changed."""
    existing = [str(c) for c in existing or []]
    if existing == cmd or (len(existing) == len(cmd) == 2 and existing[1] == cmd[1] and existing[0].startswith("/")
                           and Path(existing[0]).name == Path(cmd[0]).name == "framx" and _same(existing[0], cmd[0])):
        return False  # the same framx by a symlink
    if ours(existing):
        return True
    gone = [a for a in existing if a.startswith("/") and not Path(a).exists()]  # the program, or the script a shell runs
    if gone:
        p.status = "stale"
        p.notes.append(f"framx's entry runs {' '.join(existing)}, and {gone[0]} does not exist: point it at {' '.join(cmd)}")
    return False


def _same(a: str, b: str) -> bool:
    try:
        return os.path.realpath(a) == os.path.realpath(b)
    except (OSError, ValueError):  # a path with a NUL or a broken character
        return False


def moved(p: "Plan", existing: list, cmd: list[str]):
    p.status = "updated"
    p.notes.append(f"framx's entry ran {' '.join(str(c) for c in existing)}; it now runs {' '.join(cmd)}")


def dsh_home() -> Path:
    return Path(os.environ.get("DSH_HOME") or home() / ".dsh")


class Plan:
    """What init does to one harness, carried out unless it is a dry run."""

    def __init__(self, harness: str, dry: bool):
        self.harness, self.dry, self.status, self.changed, self.notes = harness, dry, "already", [], []

    def write(self, path: Path, text: str, mode: int = 0o644):
        """Write a file, copying the one it replaces first. Nothing happens when it already holds `text`. A symlinked
        config (dotfiles) is written where it points, and a replaced file keeps its permissions (Codex keeps its config
        0600); a new one gets `mode`."""
        if path.exists() and path.read_text() == text:
            return
        if self.dry:
            self.changed.append(str(path))
            return
        target = path.resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            shutil.copy2(target, path.with_name(f"{path.name}.before-framx-{time.strftime('%Y%m%d-%H%M%S')}"))
        tmp = target.with_name(f".{target.name}.framx-tmp")
        tmp.write_text(text)
        if target.exists():
            shutil.copymode(target, tmp)
        else:
            tmp.chmod(mode)
        os.replace(tmp, target)
        self.changed.append(str(path))

    def skill(self, folder: Path, harness: str = "generic", plugin: bool = True):
        for rel, content in skill.installation(harness, plugin=plugin).items():
            self.write(folder / rel, content)

    def result(self) -> dict:
        status = {"added": "would add", "updated": "would update"}.get(self.status, self.status) if self.dry else self.status
        return {"harness": self.harness, "status": status, "changed": self.changed, "notes": self.notes}


def claude(p: Plan, cmd: list[str]):
    settings = _json(claude_home() / "settings.json") or {}
    plugin = any(k.startswith("framx@") and v for k, v in (settings.get("enabledPlugins") or {}).items())
    server = ((_json(claude_json()) or {}).get("mcpServers") or {}).get("framx")
    exe = which("claude", "/opt/homebrew/bin/claude", str(home() / ".local" / "bin" / "claude"))
    add = ["mcp", "add", "--scope", "user", "framx", "--", *cmd]
    if plugin:  # the plugin starts the server itself and carries the skill
        p.notes.append("framx is already registered (the framx plugin)")
        return
    existing = [server.get("command"), *(server.get("args") or [])] if server else []
    if server:
        if not stale(p, existing, cmd):
            if p.status != "stale":
                p.notes.append("framx is already registered (user scope)")
            p.skill(claude_home() / "skills", "claude", plugin=False)
            return
        kept = sorted(k for k, v in server.items() if k not in ("type", "command", "args") and v)
        if kept or not exe:  # claude mcp add would drop its env (the user's keys); init never puts a key in a command
            p.status = "manual"
            p.notes.append(f"framx's entry runs {' '.join(map(str, existing))}: run `claude mcp remove --scope user framx`, "
                           f"then `claude {' '.join(add)}`" + (f", with your {' and '.join(kept)} again" if kept else "")
                           + ("" if exe else " (the claude command was not found)"))
            return
        if not p.dry:
            ok, err = _claude(exe, ["mcp", "remove", "--scope", "user", "framx"])
            if not ok:
                p.status = "failed"
                p.notes.append(f"`claude mcp remove` failed, so framx's entry still runs {' '.join(map(str, existing))}: {err}")
                return
            ok, err = _claude(exe, add)
            if not ok:  # put the old entry back rather than leave Claude Code without framx
                back, _ = _claude(exe, ["mcp", "add", "--scope", "user", "framx", "--", *map(str, existing)])
                p.status = "failed"
                p.notes.append(f"`claude mcp add` failed: {err}; " + (
                    f"the old entry is back, running {' '.join(map(str, existing))}" if back else
                    "putting the old entry back failed too, so Claude Code has no framx: run `claude " + " ".join(add) + "`"))
                return
        moved(p, existing, cmd)
        p.changed.append("claude mcp remove --scope user framx, then claude " + " ".join(add[:5]))
    elif not exe:
        p.status = "manual"
        p.notes.append("the claude command was not found: run `claude " + " ".join(add) + "`")
        return
    else:
        if not p.dry:
            ok, err = _claude(exe, add)
            if not ok:
                p.status = "failed"
                p.notes.append(f"`claude mcp add` failed: {err}")
                return
        p.status = "added"
        p.changed.append("claude " + " ".join(add[:5]))
    p.skill(claude_home() / "skills", "claude", plugin=False)
    p.notes.append("new Claude Code sessions have framx's tools and the /framx skill")


def _claude(exe: str, args: list[str]) -> tuple[bool, str]:
    try:
        r = subprocess.run([exe, *args], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"{type(e).__name__}: {e}"
    return r.returncode == 0, (r.stderr or r.stdout).strip()[:300]


CODEX_HEADER = re.compile(r'^\s*\[\s*"?mcp_servers"?\s*\.\s*"?framx"?\s*\]\s*(#.*)?$')


def _section(text: str) -> tuple[int, int] | None:
    """Where Codex's [mcp_servers.framx] table runs: from its header line (spaces, quotes or a comment allowed) to the
    next header, or the end."""
    lines = text.split("\n")
    lines = [ln + "\n" for ln in lines[:-1]] + ([lines[-1]] if lines[-1] else [])  # \n only: TOML's own line break
    at = next((i for i, ln in enumerate(lines) if CODEX_HEADER.match(ln)), None)
    if at is None:
        return None
    stop = next((i for i in range(at + 1, len(lines)) if lines[i].lstrip().startswith("[")), len(lines))
    return sum(map(len, lines[:at])), sum(map(len, lines[:stop]))


def _codex_plugin(cfg: dict, plugins: list[str]) -> tuple[bool, list[str]]:
    """Whether an enabled plugin has this framx's skills, and a note for each one whose copy differs. The plugin cache is
    Codex's to write, so the note names Codex's own command: a Git marketplace updates its plugins when it is upgraded, a
    local one when the plugin is added again."""
    want, current, notes = skill.installation("codex"), False, []
    exe = "codex" if shutil.which("codex") else shlex.quote(which("codex", *CODEX_APPS) or "codex")
    for key in plugins:
        market = key.partition("@")[2]
        if not re.fullmatch(r"[\w-][\w.-]*", market):
            continue
        copies = sorted((codex_home() / "plugins" / "cache" / market / "framx").glob("*/skills"))
        if any(_holds(c, want) for c in copies):
            current = True
        elif copies:
            source = ((cfg.get("marketplaces") or {}).get(market) or {}).get("source_type")
            update = f"marketplace upgrade {market}" if source == "git" else f"add {key}"
            notes.append(f"its instructions ({copies[-1].parent.name}) differ from this framx ({__version__}): "
                         f"run `{exe} plugin {update}`")
    return current, notes


def _holds(folder: Path, files: dict[str, str]) -> bool:
    """Whether a folder has every one of these files with the same text."""
    try:
        return all((folder / rel).read_text() == text for rel, text in files.items())
    except (OSError, UnicodeDecodeError):
        return False


def _codex_skills(p: Plan, plugin: bool = False):
    """Codex offers its model the shared skills beside a plugin's, so shared ones already there are kept up to date too."""
    shared = home() / ".agents" / "skills"
    if plugin and not any((shared / name).exists() for name in ("framx", skill.TASK)):
        p.notes.append(f"found {skill.TASK} in the plugin cache")
        return
    before = len(p.changed)
    p.skill(shared)
    if len(p.changed) != before:
        p.notes.append(f"{'refresh' if p.dry else 'refreshed'} the shared skills for chat editing, including {skill.TASK}")
    else:
        p.notes.append(f"found {skill.TASK} in the shared skills")


def codex(p: Plan, cmd: list[str]):
    path = codex_home() / "config.toml"
    text = path.read_text() if path.exists() else ""
    try:
        cfg = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        p.status = "manual"
        p.notes.append(f"{path} is not valid TOML ({e}); add [mcp_servers.framx] by hand")
        return
    plugins = [k for k, v in (cfg.get("plugins") or {}).items() if k.startswith("framx@") and (v or {}).get("enabled", True)]
    server = (cfg.get("mcp_servers") or {}).get("framx")
    q = quoted
    if plugins:
        current, behind = _codex_plugin(cfg, plugins)
        p.notes += ["framx is registered through the Codex plugin", *behind]
        _codex_skills(p, current)
        p.status = "updated" if p.changed else "manual" if behind else "already"
        return
    if server:
        existing = [server.get("command"), *(server.get("args") or [])]
        # Codex passes on only the variables named here. Add the later ones to the list that init itself wrote.
        named = text.replace(f"\nenv_vars = {q(OLD_ENV_NAMES)}\n", f"\nenv_vars = {q(ENV_NAMES)}\n") if ours(existing) else text
        if stale(p, existing, cmd):
            new = _codex_repoint(named, cmd)
            if new is None:  # a header init does not find, or args over several lines
                p.status = "manual"
                p.notes.append(f"framx's entry runs {' '.join(map(str, existing))}: set command = {q(cmd[0])} and "
                               f"args = {q(cmd[1:])} under [mcp_servers.framx] in {path}")
            else:
                p.write(path, new, 0o600)
                moved(p, existing, cmd)
        elif named != text:
            p.write(path, named, 0o600)
            p.status = "updated"
            p.notes.append(f"{'add' if p.dry else 'added'} the newer settings to env_vars, the list of what Codex passes on")
        elif p.status != "stale":
            p.notes.append("framx is already registered")
        if (t := short_timeout(server)) is not None:
            p.notes.append(f"its tool_timeout_sec is {t}: set it to {TIMEOUT} in {path}, since indexing and checks take "
                           "minutes")
        _codex_skills(p)
        return
    block = (f"\n[mcp_servers.framx]\ncommand = {q(cmd[0])}\nargs = {q(cmd[1:])}\nstartup_timeout_sec = 60\n"
             f"tool_timeout_sec = {TIMEOUT}\nenv_vars = {q(ENV_NAMES)}\n")
    new = text + ("" if not text or text.endswith("\n") else "\n") + block
    try:
        tomllib.loads(new)
    except tomllib.TOMLDecodeError:  # mcp_servers written inline: a table header cannot extend it
        p.status = "manual"
        p.notes.append(f"{path} sets mcp_servers inline, so init cannot add a table to it: add framx to it by hand:{block}")
        return
    p.status = "added"
    p.write(path, new, 0o600)
    _codex_skills(p)
    p.notes.append("New Codex sessions can use framx. Approval settings are unchanged. "
                   "For unattended runs, review which tools your Codex policy allows.")


def short_timeout(server: dict) -> str | None:
    """Codex's tool_timeout_sec for framx's entry, as said to the user, when it is under MIN_TIMEOUT s or not a number."""
    t = server.get("tool_timeout_sec", 60)
    if isinstance(t, (int, float)) and not isinstance(t, bool):
        return None if t >= MIN_TIMEOUT else f"{t:g} s"
    return f"{json.dumps(t, default=str)}, not a number of seconds"


def _codex_repoint(text: str, cmd: list[str]) -> str | None:
    """The config with framx's command and args swapped, or None when the swap does not parse back to exactly `cmd`."""
    span = _section(text)
    if not span:
        return None
    a, b = span
    key = lambda ln: ln.split("=")[0].strip().strip('"')
    body = "".join(f"command = {quoted(cmd[0])}\n" if key(ln) == "command" else
                   f"args = {quoted(cmd[1:])}\n" if key(ln) == "args" else ln
                   for ln in re.split("(?<=\n)", text[a:b]) if ln)
    new = text[:a] + body + text[b:]
    try:
        got = (tomllib.loads(new).get("mcp_servers") or {}).get("framx") or {}
    except tomllib.TOMLDecodeError:
        return None
    return new if [got.get("command"), *(got.get("args") or [])] == cmd else None


def opencode_major() -> int | None:
    """OpenCode's major version, from `opencode --version` ("opencode v2.2.5"), or None when it cannot tell."""
    exe = opencode_exe()
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"(\d+)\.\d+", out)
    return int(m.group(1)) if m else None


def _starts(entry) -> bool:
    """Whether an OpenCode server entry starts a server: a local one with a command, or a remote one with a URL."""
    return isinstance(entry, dict) and bool(entry.get("command") or entry.get("url") or entry.get("type") == "remote")


def _opencode_framx(cfg: dict) -> dict | None:
    """The framx entry that starts a server in an OpenCode config, in either layout, or None."""
    mcp = cfg.get("mcp") if isinstance(cfg.get("mcp"), dict) else {}
    nested = mcp.get("servers") if isinstance(mcp.get("servers"), dict) else {}
    return next((e for e in (nested.get("framx"), mcp.get("framx")) if _starts(e)), None)


def _jsonc(text: str) -> dict | None:
    """An object from JSON with // and /* */ comments and trailing commas, as OpenCode reads opencode.jsonc, or None."""
    text = text.removeprefix("\ufeff")
    out, i, n = [], 0, len(text)

    def gap(j):  # past spaces and comments
        while j < n:
            if text[j].isspace():
                j += 1
            elif text.startswith("//", j):
                k = text.find("\n", j)
                j = n if k < 0 else k
            elif text.startswith("/*", j):
                k = text.find("*/", j + 2)
                j = n if k < 0 else k + 2
            else:
                break
        return j
    while i < n:
        c = text[i]
        if c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1])
            i = j + 1
        elif text.startswith("//", i) or text.startswith("/*", i):
            i = gap(i)
        elif c == "," and gap(i + 1) < n and text[gap(i + 1)] in "}]":  # a trailing comma, a comment before the close too
            i += 1
        else:
            out.append(c)
            i += 1
    try:
        got = json.loads("".join(out))
    except ValueError:
        return None
    return got if isinstance(got, dict) else None


def _opencode_entry(cmd: list[str], old_style: bool) -> dict:
    timeout = TIMEOUT * 1000 if old_style else {"startup": 30000, "catalog": 30000, "execution": TIMEOUT * 1000}
    return {"type": "local", "command": cmd, "timeout": timeout}


def _note_opencode_timeout(p: Plan, cfg: dict, srv: dict, path: Path):
    t_ms = opencode_timeout_ms(cfg, srv)
    if t_ms is None or t_ms < MIN_TIMEOUT * 1000:
        cur = f"{t_ms // 1000} s" if t_ms is not None else "not set"
        p.notes.append(f"its execution timeout is {cur}: set timeout.execution to {TIMEOUT * 1000} in {path}")


def opencode(p: Plan, cmd: list[str]):
    folder = opencode_home()
    path = folder / "opencode.json"
    major = opencode_major()
    v1 = major is not None and major < 2  # OpenCode 0 and 1 keep servers directly under mcp
    default_entry = _opencode_entry(cmd, old_style=major is None or v1)
    jsonc = folder / "opencode.jsonc"
    if jsonc.exists():  # OpenCode reads opencode.jsonc after opencode.json: a framx there wins
        text = jsonc.read_text(errors="replace")
        other = _jsonc(text)
        theirs = _opencode_framx(other) if other is not None else None
        if other is None and "framx" in text:
            p.status = "manual"
            p.notes.append(f"init cannot read {jsonc}, which OpenCode reads after {path.name} and which names framx: "
                           "check that any framx entry there runs " + " ".join(cmd))
            p.skill(home() / ".agents" / "skills")
            return
        if theirs is not None:  # init does not rewrite a file that may hold comments
            existing = theirs.get("command")
            if stale(p, existing, cmd):
                p.status = "manual"
                p.notes.append(f"framx's entry in {jsonc}, which OpenCode reads after {path.name}, runs "
                               f"{' '.join(map(str, existing))}: set its command to {json.dumps(cmd)}")
            elif p.status != "stale":
                p.notes.append(f"framx is already registered (in {jsonc.name})")
            _note_opencode_timeout(p, other, theirs, jsonc)
            p.skill(home() / ".agents" / "skills")
            return
    if not path.exists() and jsonc.exists():
        p.status = "manual"
        p.notes.append(f"{folder / 'opencode.jsonc'} may hold comments, which init does not rewrite: add under "
                       + ("mcp.servers " if major is not None and not v1 else "mcp ") + json.dumps({"framx": default_entry}))
        return
    cfg = _json(path) if path.exists() else {}
    if cfg is None:
        p.status = "manual"
        p.notes.append(f"{path} is not plain JSON: add under " + ("mcp.servers " if major is not None and not v1 else "mcp ")
                       + json.dumps({"framx": default_entry}))
        return
    mcp = cfg.get("mcp")
    mcp = {} if mcp is None else mcp
    if not isinstance(mcp, dict):
        p.status = "manual"
        p.notes.append(f"mcp in {path} is not an object: add framx to it by hand: " + json.dumps({"framx": default_entry}))
        return
    nested = isinstance(mcp.get("servers"), dict) and "type" not in mcp["servers"]  # OpenCode 2's mcp.servers
    if nested and v1:
        p.status = "manual"  # an earlier framx init wrote OpenCode 2's layout for it
        p.notes.append(f"this OpenCode (before 2) reads servers directly under mcp, but {path} keeps them under "
                       "mcp.servers, which it does not read: move them up into mcp")
        return
    flat = isinstance(mcp.get("framx"), dict) and "type" in mcp["framx"]  # OpenCode 1's place, which OpenCode 2 reads too
    if nested and "framx" in mcp["servers"]:
        old_style = False
    elif flat or (mcp and not nested):
        old_style = True
    elif nested:
        old_style = False
    else:  # an empty mcp: the version says where
        old_style = major is None or v1
        if major is None:
            p.notes.append("OpenCode's version was not found, so framx goes directly under mcp, where OpenCode 1 reads "
                           "servers and OpenCode 2 still finds them")
    entry = _opencode_entry(cmd, old_style=old_style)
    servers = mcp if old_style else (mcp.get("servers") or {})
    existing = (servers.get("framx") or {}).get("command") if "framx" in servers else None
    if "framx" in servers and not _starts(servers["framx"]):  # a switch with no server behind it, or an empty entry
        p.status = "manual"
        p.notes.append(f"{path} has a framx entry with no command, which starts nothing; if it only switches a framx "
                       f"registered elsewhere, check that one, else set it to " + json.dumps(entry))
        p.skill(home() / ".agents" / "skills")
        return
    if "framx" in servers:
        srv = servers["framx"]
        if not stale(p, existing, cmd):
            if p.status != "stale":
                p.notes.append("framx is already registered")
            _note_opencode_timeout(p, cfg, srv, path)
            p.skill(home() / ".agents" / "skills")
            return
        servers = {**servers, "framx": {**srv, "command": cmd}}
    else:
        servers = {**servers, "framx": entry}
    cfg["mcp"] = servers if old_style else {**mcp, "servers": servers}
    p.write(path, json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
    if existing is None:
        p.status = "added"
    else:
        moved(p, existing, cmd)
        _note_opencode_timeout(p, cfg, servers["framx"], path)
    p.skill(home() / ".agents" / "skills")
    p.notes.append("OpenCode picks up the server and the skill without a restart")


def antigravity(p: Plan, cmd: list[str]):
    plugins = home() / ".gemini" / "config" / "plugins"
    folder = plugins / "framx"
    other = [d.name for d in plugins.glob("*") if d != folder and (_json(d / "plugin.json") or {}).get("name") == "framx"]
    if other:
        p.status = "manual"
        p.notes.append(f"another plugin in {plugins} is named framx ({', '.join(other)}): Antigravity keeps only one")
        return
    mine = (_json(folder / "plugin.json") or {}).get("name") == "framx"
    if folder.exists() and not mine:
        p.status = "manual"
        p.notes.append(f"{folder} exists and is not framx's plugin: move it, then run framx init again")
        return
    config = _json(folder / "mcp_config.json") or {}
    server = (config.get("mcpServers") or {}).get("framx")
    if mine and server:  # the user's own changes to it (an env block) stay; only a command init wrote is moved
        existing = [server.get("command"), *(server.get("args") or [])]
        if stale(p, existing, cmd):
            config["mcpServers"]["framx"] = {**server, "command": cmd[0], "args": cmd[1:]}
            p.write(folder / "mcp_config.json", json.dumps(config, indent=2) + "\n")
            moved(p, existing, cmd)
        elif p.status != "stale":
            p.notes.append("framx's plugin is already there")
        t_sec = server.get("timeoutSeconds")
        if not isinstance(t_sec, (int, float)) or isinstance(t_sec, bool) or t_sec < MIN_TIMEOUT:
            cur = f"{t_sec:g} s" if isinstance(t_sec, (int, float)) and not isinstance(t_sec, bool) else "the 180 s default"
            p.notes.append(f"its timeoutSeconds is {cur}: set timeoutSeconds to {TIMEOUT} in {folder / 'mcp_config.json'}")
        p.skill(folder / "skills")
        return
    manifest = {"name": "framx", "displayName": "framx",
                "description": "Edit video on this Mac: clips cut by what is said, music under them, montages to the beat, "
                               "checked before you post",
                "suggestedPrompts": ["Make a 40-second vertical clip of the strongest argument in this talk, with captions",
                                     "Cut these clips to the beat of this track", "Open the framx app"],
                "repository": "https://github.com/Daveyuwang/framx"}
    p.status = "added"
    p.write(folder / "plugin.json", json.dumps(manifest, indent=2) + "\n")
    p.write(folder / "mcp_config.json", json.dumps(
        {"mcpServers": {"framx": {"command": cmd[0], "args": cmd[1:], "timeoutSeconds": TIMEOUT}}}, indent=2) + "\n")
    p.skill(folder / "skills")
    p.notes.append("Antigravity finds the plugin without a restart; its tools appear as framx_framx. After upgrading framx, "
                   "restart the framx_framx server from Antigravity's MCP settings")


DSH_ENTRY = """- insert:
    - id: mcp-framx
      name: '@deepseek-ai/dsh-mcp-client'
      config:
        serverName: framx
        transport: stdio
        command: {command}
        args: {args}
        toolCallTimeoutMs: {ms}
"""


def _dsh_row(text: str) -> dict | None:
    """framx's row in a dsh patch file: the mapping whose id is mcp-framx, block or flow style, wherever it sits (a
    commented-out row does not count). Its command and args, whether its config sets toolCallTimeoutMs (and its
    numeric value in ms), the nodes that say where its values are in the text, and whether it is plain: the one such
    mapping, a row of an insert list. dsh applies a later entry with the same id over it, so a row that is not plain
    is not one init may edit. Raises yaml.YAMLError when the file is not YAML."""
    scalar = lambda n: _whole(n.value) if isinstance(n, yaml.ScalarNode) else None
    found, seen = [], set()

    def walk(node, under, depth=0):  # under: the key whose value holds this node
        if id(node) in seen or depth > 60:  # an alias is the same node again
            return
        seen.add(id(node))
        if isinstance(node, yaml.MappingNode):
            if any(scalar(k) == "id" and scalar(v) == "mcp-framx" for k, v in node.value):
                found.append((node, under == "insert"))
            for k, v in node.value:
                walk(v, scalar(k), depth + 1)
        elif isinstance(node, yaml.SequenceNode):
            for v in node.value:
                walk(v, under, depth + 1)
    root = yaml.compose(text)
    if root is not None:
        walk(root, None)
    if not found:
        return None
    row, in_insert = found[0]
    config = next((v for k, v in row.value if scalar(k) == "config" and isinstance(v, yaml.MappingNode)), None)
    nodes = {scalar(k): v for k, v in (config.value if config else [])}
    args = nodes.get("args")
    t_node = nodes.get("toolCallTimeoutMs")
    t_raw = scalar(t_node) if t_node is not None else None
    t_ms = int(t_raw.strip().replace("_", "")) if t_raw and re.fullmatch(r"[\d_]+", t_raw.strip()) else None
    return {"command": scalar(nodes["command"]) if "command" in nodes else None,
            "args": [scalar(a) for a in args.value] if isinstance(args, yaml.SequenceNode) else [],
            "timeout": "toolCallTimeoutMs" in nodes, "timeout_ms": t_ms, "nodes": nodes,
            "plain": len(found) == 1 and in_insert, "count": len(found)}


def _whole(s: str) -> str:
    """A string with the surrogate pairs PyYAML reads from \\ud83c\\udfac escapes joined back into characters."""
    try:
        return s.encode("utf-16", "surrogatepass").decode("utf-16")
    except UnicodeError:
        return s


def _dsh_repoint(text: str, row: dict, cmd: list[str]) -> str | None:
    """The file with only framx's command and args values replaced, or None when that does not read back as `cmd`."""
    spans = []
    for key, value in (("command", quoted(cmd[0])), ("args", quoted(cmd[1:]))):
        node = row["nodes"].get(key)
        if node is None:
            return None
        a, b = node.start_mark.index, node.end_mark.index
        if isinstance(node, yaml.SequenceNode) and not node.flow_style and node.value:
            b = node.value[-1].end_mark.index  # a block list's own end is where the next key starts, past any comments
        while b > a and text[b - 1] in " \t\r\n":
            b -= 1
        spans.append((a, b, value))
    new = text
    for a, b, value in sorted(spans, reverse=True):
        new = new[:a] + value + new[b:]
    try:
        got = _dsh_row(new)
    except yaml.YAMLError:
        return None
    return new if got and [got["command"], *got["args"]] == cmd else None


def dsh(p: Plan, cmd: list[str]):
    path = dsh_home() / "cordis.patch.yml"
    text = path.read_text() if path.exists() else ""
    entry = DSH_ENTRY.format(command=quoted(cmd[0]), args=quoted(cmd[1:]), ms=TIMEOUT * 1000)
    try:
        row = _dsh_row(text)
        root = yaml.compose(text)
    except yaml.YAMLError as e:
        p.status = "manual"
        p.notes.append(f"{path} is not YAML init can read ({str(e).splitlines()[0][:150]}): add this row by hand:\n{entry}")
        return
    if row and not row["plain"]:
        p.status = "manual"
        p.notes.append(f"{path} has {row['count']} entries with id mcp-framx, or one outside an insert list; dsh applies the "
                       f"last one for an id over the rows before it, so init leaves them as they are: check that the one "
                       f"dsh applies runs {' '.join(cmd)} with toolCallTimeoutMs: {TIMEOUT * 1000}")
        p.skill(home() / ".agents" / "skills")
        return
    if row:
        existing = [row["command"], *row["args"]]
        if row["command"] is None:
            p.status = "manual"
            p.notes.append(f"framx's row in {path} has no command: set command: {quoted(cmd[0])} and "
                           f"args: {quoted(cmd[1:])} in its config")
        elif stale(p, existing, cmd):
            new = _dsh_repoint(text, row, cmd)
            if new is None:
                p.status = "manual"
                p.notes.append(f"framx's entry runs {' '.join(map(str, existing))}: set its command to {quoted(cmd[0])} "
                               f"and args to {quoted(cmd[1:])} in {path}")
            else:
                p.write(path, new)
                moved(p, existing, cmd)
        elif p.status != "stale":
            p.notes.append("framx is already registered")
        t_ms = row["timeout_ms"]
        if not row["timeout"]:
            p.notes.append(f"its entry keeps dsh's 60 s tool timeout: add toolCallTimeoutMs: {TIMEOUT * 1000} to its config in {path}")
        elif t_ms is None or t_ms < MIN_TIMEOUT * 1000:
            cur = f"{t_ms // 1000} s" if t_ms is not None else "not a number"
            p.notes.append(f"its toolCallTimeoutMs is {cur}: set toolCallTimeoutMs: {TIMEOUT * 1000} in {path}")
        p.skill(home() / ".agents" / "skills")
        return
    if root is None:  # empty, or comments only: they stay
        new = text + ("" if not text or text.endswith("\n") else "\n") + entry
    elif isinstance(root, yaml.SequenceNode) and not root.value:  # []: only it goes
        before, after = text[:root.start_mark.index], text[root.end_mark.index:]
        if (not before or before.endswith("\n")) and after.startswith("\n"):  # its own line goes with it
            after = after[1:]
        rest = before + after
        new = rest + ("" if not rest.strip() or rest.endswith("\n") else "\n") + entry
    elif isinstance(root, yaml.SequenceNode) and not root.flow_style:  # a block list: one more row
        new = text + ("" if text.endswith("\n") else "\n") + entry
    else:
        new = None
    try:
        got = _dsh_row(new) if new else None
    except yaml.YAMLError:
        got = None
    if not got or [got["command"], *got["args"]] != cmd:
        p.status = "manual"
        p.notes.append(f"{path} is not a block list init can add to: add this row by hand:\n{entry}")
        return
    p.status = "added"
    p.write(path, new.lstrip("\n"))
    p.skill(home() / ".agents" / "skills")
    p.notes.append("every dsh profile and the desktop app load framx from their next session")
    if any(os.environ.get(k) for k in SECRETS):
        p.notes.append("dsh drops environment variables whose names contain KEY, so " + " and ".join(
            k for k in SECRETS if os.environ.get(k)) + " will not reach framx under dsh: set them in ~/.config/framx/launch")


def generic(p: Plan, cmd: list[str]):
    before = list(p.changed)
    p.skill(home() / ".agents" / "skills")
    p.status = "added" if p.changed != before else "already"
    p.notes.append("for another harness, register this MCP server and allow tool calls 1800 s: "
                   + json.dumps({"mcpServers": {"framx": {"command": cmd[0], "args": cmd[1:]}}}))


ADAPTERS = {"claude": claude, "codex": codex, "opencode": opencode, "antigravity": antigravity, "dsh": dsh, "generic": generic}


def run(harnesses: list[str] | None = None, dry_run: bool = False) -> dict:
    """Register framx with each named harness, or with every one installed (and the shared skill folder when none is)."""
    names = list(dict.fromkeys(harnesses or detected() or ["generic"]))
    bad = [n for n in names if n not in ADAPTERS]
    if bad:
        raise ValueError(f"harness: give {', '.join(HARNESSES)}, not {', '.join(bad)}")
    cmd = server_command()
    out = []
    for name in names:
        p = Plan(name, dry_run)
        try:
            ADAPTERS[name](p, cmd)
        except Exception as e:  # noqa: BLE001  one harness's odd config must not stop the others
            p.status = "failed"
            p.notes.append(f"{type(e).__name__}: {str(e)[:300]}")
        out.append(p.result())
    cli, warning = shell_cli()
    next_step = f"Run `{cli} doctor` to check this installation. Start a new chat to load its tools and skills."
    return {"command": cmd, "dry_run": dry_run, "harnesses": out,
            "next": f"{warning} {next_step}" if warning else next_step}


def report(r: dict) -> str:
    lines = [("would start" if r["dry_run"] else "starts") + f" framx's server with: {' '.join(r['command'])}"]
    for h in r["harnesses"]:
        lines.append(f"- {h['harness']}: {h['status']}" + (f" ({', '.join(h['changed'])})" if h["changed"] else ""))
        lines += [f"    {n}" for n in h["notes"]]
    return "\n".join(lines + [r["next"]])


def _json(path: Path) -> dict | None:
    """A JSON object from a file, {} when it is empty or missing, None when it is not plain JSON."""
    try:
        text = path.read_text()
    except OSError:
        return {}
    if not text.strip():
        return {}
    try:
        got = json.loads(text)
        return got if isinstance(got, dict) else None
    except ValueError:
        return None
