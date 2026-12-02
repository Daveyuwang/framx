"""vidx init: register vidx's MCP server and skill with the agent harnesses on this Mac, in each one's own config
format, so any of them can edit with vidx. It never writes a secret's value: a harness passes keys from its own
environment by name, and ~/.config/vidx/launch, when it exists, starts the server in place of vidx and can set them.
A file it changes is copied first (<file>.before-vidx-<time>), a registration already there is left as it is, and
--dry-run shows what it would do.

Formats, from each harness as installed on 2026-12-01: Claude Code (claude mcp add; skills in ~/.claude/skills), Codex
(~/.codex/config.toml [mcp_servers.vidx]; ~/.agents/skills), OpenCode 2 (~/.config/opencode/opencode.json
mcp.servers.vidx; ~/.agents/skills), Antigravity (a plugin in ~/.gemini/config/plugins/vidx with its own
mcp_config.json and skill), DeepSeek Harness (an insert row in ~/.dsh/cordis.patch.yml, the layer every profile and
the desktop app read, with toolCallTimeoutMs raised from its 60 s default; ~/.agents/skills)."""
import json
import os
import shutil
import subprocess
import sys
import time
import tomllib
from pathlib import Path

from . import skill

HARNESSES = ("claude", "codex", "opencode", "antigravity", "dsh", "generic")
TIMEOUT = 1800  # seconds a tool call may take: indexing a long recording or checking a long clip takes minutes
CODEX_APPS = ("/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex",
              "/Applications/Codex.app/Contents/Resources/codex")
SECRETS = ("VIDX_CLOUD_API_KEY", "VIDX_GEN_API_KEY")
ENV_NAMES = ["HOME", "PATH", "VIDX_DATA", "VIDX_CACHE", "VIDX_NO_BROWSER", "VIDX_CLOUD_BASE_URL", "VIDX_CLOUD_API_KEY",
             "VIDX_CLOUD_MODEL", "VIDX_CLOUD_EXTRA", "VIDX_GEN_API_KEY", "VIDX_GEN_BASE_URL", "VIDX_GEN_IMAGE_MODEL",
             "VIDX_GEN_VIDEO_MODEL", "VIDX_GEN_LIMIT", "VIDX_GEN_EXTRA"]


def home() -> Path:
    return Path.home()


def server_command() -> list[str]:
    """How a harness starts vidx's MCP server: the user's ~/.config/vidx/launch when it is there (their own build or
    settings), else this install's vidx by its absolute path, which an app that starts servers with a short PATH
    still finds."""
    launch = home() / ".config" / "vidx" / "launch"
    if launch.is_file() and os.access(launch, os.X_OK):
        return [str(launch), "mcp"]
    own = Path(sys.executable).with_name("vidx")
    if own.exists():
        return [str(own), "mcp"]
    found = shutil.which("vidx")
    return [found, "mcp"] if found else [sys.executable, "-m", "vidx", "mcp"]


def which(name: str, *more: str) -> str | None:
    found = shutil.which(name)
    return found or next((p for p in more if Path(p).exists()), None)


def detected() -> list[str]:
    """The harnesses installed for this user."""
    h = home()
    seen = {"claude": bool(which("claude")) or claude_home().is_dir(),
            "codex": bool(which("codex", *CODEX_APPS)) or codex_home().is_dir(),
            "opencode": bool(which("opencode")) or opencode_home().is_dir(),
            "antigravity": Path("/Applications/Antigravity.app").exists() or (h / ".gemini" / "antigravity").is_dir(),
            "dsh": bool(which("dsh")) or dsh_home().is_dir()}
    return [k for k, v in seen.items() if v]


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or home() / ".codex")


def claude_home() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or home() / ".claude")


def claude_json() -> Path:
    d = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(d) / ".claude.json" if d else home() / ".claude.json"


def opencode_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or home() / ".config") / "opencode"


def ours(command: list) -> bool:
    """A command vidx init itself writes, which it may point elsewhere later: some vidx, or the launch script, with
    the argument mcp. A command of the user's own (a wrapper script) is left as it is."""
    command = [str(c) for c in command or []]
    return (len(command) == 2 and command[1] == "mcp" and Path(command[0]).name in ("vidx", "launch")) \
        or command[-3:] == ["-m", "vidx", "mcp"]


def stale(p: "Plan", existing: list, cmd: list[str]) -> bool:
    """Whether an existing entry should run `cmd` instead: one init wrote that runs something else now (vidx moved, or
    the user made a launch script since). A user's own command whose program is gone is reported, not changed."""
    existing = [str(c) for c in existing or []]
    if existing == cmd:
        return False
    if ours(existing):
        p.notes.append(f"vidx's entry ran {' '.join(existing)}; it now runs {' '.join(cmd)}")
        return True
    gone = [a for a in existing if a.startswith("/") and not Path(a).exists()]  # the program, or the script a shell runs
    if gone:
        p.status = "stale"
        p.notes.append(f"vidx's entry runs {' '.join(existing)}, and {gone[0]} does not exist: point it at {' '.join(cmd)}")
    return False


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
        self.changed.append(str(path))
        if self.dry:
            return
        target = path.resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            shutil.copy2(target, path.with_name(f"{path.name}.before-vidx-{time.strftime('%Y%m%d-%H%M%S')}"))
        tmp = target.with_name(f".{target.name}.vidx-tmp")
        tmp.write_text(text)
        if target.exists():
            shutil.copymode(target, tmp)
        else:
            tmp.chmod(mode)
        os.replace(tmp, target)

    def skill(self, folder: Path, harness: str = "generic"):
        self.write(folder / "vidx" / "SKILL.md", skill.text(harness))

    def result(self) -> dict:
        status = {"added": "would add", "updated": "would update"}.get(self.status, self.status) if self.dry else self.status
        return {"harness": self.harness, "status": status, "changed": self.changed, "notes": self.notes}


def claude(p: Plan, cmd: list[str]):
    settings = _json(claude_home() / "settings.json") or {}
    plugin = any(k.startswith("vidx@") and v for k, v in (settings.get("enabledPlugins") or {}).items())
    server = ((_json(claude_json()) or {}).get("mcpServers") or {}).get("vidx")
    exe = which("claude", "/opt/homebrew/bin/claude", str(home() / ".local" / "bin" / "claude"))
    add = ["mcp", "add", "--scope", "user", "vidx", "--", *cmd]
    if plugin:  # the plugin starts the server itself and carries the skill
        p.notes.append("vidx is already registered (the vidx plugin)")
        return
    if server:
        existing = [server.get("command"), *(server.get("args") or [])]
        if not stale(p, existing, cmd):
            p.notes.append("vidx is already registered (user scope)")
            p.skill(claude_home() / "skills")
            return
        if not exe:
            p.status = "manual"
            p.notes.append("the claude command was not found: run `claude mcp remove --scope user vidx`, then `claude "
                           + " ".join(add) + "`")
            return
        p.status = "updated"
        p.changed.append("claude mcp remove --scope user vidx, then claude " + " ".join(add[:5]))
        if not p.dry:
            subprocess.run([exe, "mcp", "remove", "--scope", "user", "vidx"], capture_output=True, text=True, timeout=60)
    elif not exe:
        p.status = "manual"
        p.notes.append("the claude command was not found: run `claude " + " ".join(add) + "`")
        return
    else:
        p.status = "added"
        p.changed.append("claude " + " ".join(add[:5]))
    if not p.dry:
        r = subprocess.run([exe, *add], capture_output=True, text=True, timeout=60)
        if r.returncode:
            p.status = "failed"
            p.notes.append(f"`claude mcp add` failed: {(r.stderr or r.stdout).strip()[:300]}")
            return
    p.skill(claude_home() / "skills")
    p.notes.append("new Claude Code sessions have vidx's tools and the /vidx skill")


def _section(text: str, header: str) -> tuple[int, int] | None:
    """Where a TOML table runs: from its header line to the next header, or the end."""
    lines = text.splitlines(keepends=True)
    at = next((i for i, ln in enumerate(lines) if ln.strip() == header), None)
    if at is None:
        return None
    stop = next((i for i in range(at + 1, len(lines)) if lines[i].lstrip().startswith("[")), len(lines))
    return sum(map(len, lines[:at])), sum(map(len, lines[:stop]))


def codex(p: Plan, cmd: list[str]):
    path = codex_home() / "config.toml"
    text = path.read_text() if path.exists() else ""
    try:
        cfg = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        p.status = "manual"
        p.notes.append(f"{path} is not valid TOML ({e}); add [mcp_servers.vidx] by hand")
        return
    plugin = any(k.startswith("vidx@") and (v or {}).get("enabled", True) for k, v in (cfg.get("plugins") or {}).items())
    server = (cfg.get("mcp_servers") or {}).get("vidx")
    q = json.dumps
    if plugin:
        p.notes.append("vidx is already registered (the vidx plugin)")
        return
    if server:
        span = _section(text, "[mcp_servers.vidx]")
        if stale(p, [server.get("command"), *(server.get("args") or [])], cmd) and span:
            a, b = span
            body = "".join(f"command = {q(cmd[0])}\n" if ln.split("=")[0].strip() == "command" else
                           f"args = {q(cmd[1:])}\n" if ln.split("=")[0].strip() == "args" else ln
                           for ln in text[a:b].splitlines(keepends=True))
            new = text[:a] + body + text[b:]
            got = (tomllib.loads(new).get("mcp_servers") or {}).get("vidx") or {}
            if [got.get("command"), *(got.get("args") or [])] == cmd:
                p.status = "updated"
                p.write(path, new, 0o600)
            else:
                p.status = "manual"
                p.notes.append(f"set command = {q(cmd[0])} and args = {q(cmd[1:])} under [mcp_servers.vidx] in {path}")
        elif p.status != "stale":
            p.notes.append("vidx is already registered")
        if (server.get("tool_timeout_sec") or 60) < 600:
            p.notes.append(f"its tool_timeout_sec is {server.get('tool_timeout_sec') or 60} s: set it to {TIMEOUT} in {path}, "
                           "since indexing and checks take minutes")
        p.skill(home() / ".agents" / "skills")
        return
    block = (f"\n[mcp_servers.vidx]\ncommand = {q(cmd[0])}\nargs = {q(cmd[1:])}\nstartup_timeout_sec = 60\n"
             f"tool_timeout_sec = {TIMEOUT}\nenv_vars = {q(ENV_NAMES)}\n")
    new = text + ("" if not text or text.endswith("\n") else "\n") + block
    try:
        tomllib.loads(new)
    except tomllib.TOMLDecodeError:  # mcp_servers written inline: a table header cannot extend it
        p.status = "manual"
        p.notes.append(f"{path} sets mcp_servers inline, so init cannot add a table to it: add vidx to it by hand:{block}")
        return
    p.status = "added"
    p.write(path, new, 0o600)
    p.skill(home() / ".agents" / "skills")
    p.notes.append("new Codex sessions have vidx's tools; Codex asks before each call unless you add "
                   'default_tools_approval_mode = "approve" to [mcp_servers.vidx]')


def opencode(p: Plan, cmd: list[str]):
    folder = opencode_home()
    path = folder / "opencode.json"
    entry = {"type": "local", "command": cmd}
    if not path.exists() and (folder / "opencode.jsonc").exists():
        p.status = "manual"
        p.notes.append(f"{folder / 'opencode.jsonc'} may hold comments, which init does not rewrite: add under mcp.servers "
                       + json.dumps({"vidx": entry}))
        return
    cfg = _json(path) if path.exists() else {}
    if cfg is None:
        p.status = "manual"
        p.notes.append(f"{path} is not plain JSON: add under mcp.servers " + json.dumps({"vidx": entry}))
        return
    mcp = cfg.get("mcp") or {}
    old_style = bool(mcp) and "servers" not in mcp and all(isinstance(v, dict) and "type" in v for v in mcp.values())
    servers = mcp if old_style else (mcp.get("servers") or {})  # OpenCode 1 kept servers directly under mcp
    if "vidx" in servers:
        if stale(p, (servers["vidx"] or {}).get("command"), cmd):
            servers = {**servers, "vidx": {**servers["vidx"], "command": cmd}}
            p.status = "updated"
        else:
            if p.status != "stale":
                p.notes.append("vidx is already registered")
            p.skill(home() / ".agents" / "skills")
            return
    else:
        servers = {**servers, "vidx": entry}
        p.status = "added"
    cfg["mcp"] = servers if old_style else {**mcp, "servers": servers}
    p.write(path, json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
    p.skill(home() / ".agents" / "skills")
    p.notes.append("OpenCode picks up the server and the skill without a restart")


def antigravity(p: Plan, cmd: list[str]):
    plugins = home() / ".gemini" / "config" / "plugins"
    folder = plugins / "vidx"
    other = [d.name for d in plugins.glob("*") if d != folder and (_json(d / "plugin.json") or {}).get("name") == "vidx"]
    if other:
        p.status = "manual"
        p.notes.append(f"another plugin in {plugins} is named vidx ({', '.join(other)}): Antigravity keeps only one")
        return
    mine = (_json(folder / "plugin.json") or {}).get("name") == "vidx"
    if folder.exists() and not mine:
        p.status = "manual"
        p.notes.append(f"{folder} exists and is not vidx's plugin: move it, then run vidx init again")
        return
    config = _json(folder / "mcp_config.json") or {}
    server = (config.get("mcpServers") or {}).get("vidx")
    if mine and server:  # the user's own changes to it (an env block) stay; only a command init wrote is moved
        if stale(p, [server.get("command"), *(server.get("args") or [])], cmd):
            config["mcpServers"]["vidx"] = {**server, "command": cmd[0], "args": cmd[1:]}
            p.status = "updated"
            p.write(folder / "mcp_config.json", json.dumps(config, indent=2) + "\n")
        elif p.status != "stale":
            p.notes.append("vidx's plugin is already there")
        p.skill(folder / "skills")
        return
    manifest = {"name": "vidx", "displayName": "vidx",
                "description": "Edit video on this Mac: clips cut by what is said, music under them, montages to the beat, "
                               "checked before you post",
                "suggestedPrompts": ["Make a 40-second vertical clip of the strongest argument in this talk, with captions",
                                     "Cut these clips to the beat of this track", "Open the vidx app"],
                "repository": "https://github.com/Daveyuwang/vidx"}
    p.status = "added"
    p.write(folder / "plugin.json", json.dumps(manifest, indent=2) + "\n")
    p.write(folder / "mcp_config.json", json.dumps(
        {"mcpServers": {"vidx": {"command": cmd[0], "args": cmd[1:], "timeoutSeconds": TIMEOUT}}}, indent=2) + "\n")
    p.skill(folder / "skills")
    p.notes.append("Antigravity finds the plugin without a restart; its tools appear as vidx_vidx. After upgrading vidx, "
                   "restart the vidx_vidx server from Antigravity's MCP settings")


DSH_ENTRY = """- insert:
    - id: mcp-vidx
      name: '@deepseek-ai/dsh-mcp-client'
      config:
        serverName: vidx
        transport: stdio
        command: {command}
        args: {args}
        toolCallTimeoutMs: {ms}
"""


def _dsh_block(text: str) -> tuple[int, int] | None:
    """Where vidx's row runs in a dsh patch file: from its id to the next top-level row."""
    at = text.find("id: mcp-vidx")
    if at < 0:
        return None
    nxt = text.find("\n- ", at)
    return at, len(text) if nxt < 0 else nxt + 1


def dsh(p: Plan, cmd: list[str]):
    path = dsh_home() / "cordis.patch.yml"
    text = path.read_text() if path.exists() else ""
    block = _dsh_block(text)
    if block:
        a, b = block
        lines = text[a:b].splitlines(keepends=True)
        get = lambda key: next((ln.split(":", 1)[1].strip() for ln in lines if ln.strip().startswith(key + ":")), None)
        try:
            existing = [json.loads(get("command")), *json.loads((get("args") or "[]").replace("'", '"'))]
        except (TypeError, ValueError):
            existing = [get("command") or ""]
        if stale(p, existing, cmd):
            swap = lambda ln: (ln[:len(ln) - len(ln.lstrip())] + f"command: {json.dumps(cmd[0])}\n" if ln.strip().startswith("command:")
                               else ln[:len(ln) - len(ln.lstrip())] + f"args: {json.dumps(cmd[1:])}\n" if ln.strip().startswith("args:")
                               else ln)
            p.status = "updated"
            p.write(path, text[:a] + "".join(map(swap, lines)) + text[b:])
        elif p.status != "stale":
            p.notes.append("vidx is already registered")
        if "toolCallTimeoutMs" not in text[a:b]:
            p.notes.append(f"its entry keeps dsh's 60 s tool timeout: add toolCallTimeoutMs: {TIMEOUT * 1000} to its config in {path}")
        p.skill(home() / ".agents" / "skills")
        return
    entry = DSH_ENTRY.format(command=json.dumps(cmd[0]), args=json.dumps(cmd[1:]), ms=TIMEOUT * 1000)
    body = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    if not body or [ln.strip() for ln in body] == ["[]"]:
        new = "\n".join(ln for ln in text.splitlines() if ln.lstrip().startswith("#")) + ("\n" if text.strip() else "") + entry
    elif body[0].startswith("- "):  # a block list: one more row
        new = text + ("" if text.endswith("\n") else "\n") + entry
    else:
        p.status = "manual"
        p.notes.append(f"{path} is not a block list init can add to: add this row by hand:\n{entry}")
        return
    p.status = "added"
    p.write(path, new.lstrip("\n"))
    p.skill(home() / ".agents" / "skills")
    p.notes.append("every dsh profile and the desktop app load vidx from their next session")
    if any(os.environ.get(k) for k in SECRETS):
        p.notes.append("dsh drops environment variables whose names contain KEY, so " + " and ".join(
            k for k in SECRETS if os.environ.get(k)) + " will not reach vidx under dsh: set them in ~/.config/vidx/launch")


def generic(p: Plan, cmd: list[str]):
    before = list(p.changed)
    p.skill(home() / ".agents" / "skills")
    p.status = "added" if p.changed != before else "already"
    p.notes.append("for another harness, register this MCP server and allow tool calls 1800 s: "
                   + json.dumps({"mcpServers": {"vidx": {"command": cmd[0], "args": cmd[1:]}}}))


ADAPTERS = {"claude": claude, "codex": codex, "opencode": opencode, "antigravity": antigravity, "dsh": dsh, "generic": generic}


def run(harnesses: list[str] | None = None, dry_run: bool = False) -> dict:
    """Register vidx with each named harness, or with every one installed (and the shared skill folder when none is)."""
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
        except (OSError, subprocess.SubprocessError) as e:
            p.status = "failed"
            p.notes.append(f"{type(e).__name__}: {e}")
        out.append(p.result())
    return {"command": cmd, "dry_run": dry_run, "harnesses": out,
            "next": "run `vidx doctor` to check the setup; harnesses that load servers per session see vidx in a new one"}


def report(r: dict) -> str:
    lines = [("would start" if r["dry_run"] else "starts") + f" vidx's server with: {' '.join(r['command'])}"]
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
