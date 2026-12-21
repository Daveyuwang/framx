"""framx doctor: whether framx works on this Mac and is set up in its agent harnesses. Each check says what it found
and, when it fails, the command or change that fixes it. A failed check means framx cannot work; a warning means a
part of it will not (the second listen on an older macOS) or a harness is not set up yet."""
import asyncio
import os
import platform
import subprocess
import sys
import time
import tomllib
from pathlib import Path

from . import __version__, init

MIN_TOOLS = 21


def check(name: str, ok: bool | None, detail: str, fix: str = "") -> dict:
    """ok True passes, False fails, None warns."""
    return {"name": name, "ok": ok, "detail": detail, "fix": fix}


def machine() -> list[dict]:
    mac, arm = sys.platform == "darwin", platform.machine() == "arm64"
    out = [check("platform", mac and arm, f"{platform.system()} {platform.machine()}",
                 "" if mac and arm else "framx runs on Macs with Apple silicon (its speech model runs on MLX)")]
    if mac:
        v = platform.mac_ver()[0]
        major = int(v.split(".")[0] or 0)
        out.append(check("macOS", True if major >= 26 else None, f"macOS {v}",
                         "" if major >= 26 else "the check's second listen with Apple's speech model needs macOS 26; "
                                                "without it, doubtful captions stay flagged unless a cloud listener is set"))
    out.append(check("python", sys.version_info >= (3, 12), f"Python {platform.python_version()} at {sys.executable}",
                     "" if sys.version_info >= (3, 12) else "reinstall with uv tool install, which brings Python 3.12"))
    try:
        from .media import ffmpeg
        ff = ffmpeg()
        r = subprocess.run([ff, "-version"], capture_output=True, text=True, timeout=20)
        out.append(check("ffmpeg", r.returncode == 0, (r.stdout.splitlines() or ["?"])[0][:60]))
    except Exception as e:  # noqa: BLE001  any failure here is the finding
        out.append(check("ffmpeg", False, str(e)[:200], "reinstall framx (its ffmpeg comes with imageio-ffmpeg)"))
    from .edit import cache_dir
    built = all((cache_dir() / "bin" / b).exists() for b in ("ocr", "tags"))
    try:  # /usr/bin/swiftc is a shim that exists without developer tools: ask xcrun for a real compiler
        r = subprocess.run(["xcrun", "--find", "swiftc"], capture_output=True, text=True, timeout=60)
        swiftc = r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        swiftc = ""
    out.append(check("swift", bool(swiftc or built), swiftc or ("helpers already built" if built else "no Swift compiler"),
                     "" if swiftc or built else "run xcode-select --install: the caption check and shot tags use Apple Vision "
                                                "through small Swift helpers built on first use"))
    return out


def folders() -> list[dict]:
    from .edit import cache_dir
    from .feedback import data_dir
    out = []
    for name, path in (("data", data_dir()), ("cache", cache_dir())):
        try:
            path.mkdir(parents=True, exist_ok=True)
            probe = path / f".doctor-{os.getpid()}"
            probe.write_text("ok")
            probe.unlink()
            out.append(check(f"{name} folder", True, str(path)))
        except OSError as e:
            out.append(check(f"{name} folder", False, f"{path}: {e}", f"make {path} writable, or point FRAMX_{name.upper()} elsewhere"))
    try:
        from huggingface_hub import snapshot_download
        from huggingface_hub.errors import LocalEntryNotFoundError

        from .index import ASR_MODEL
        try:
            snapshot_download(ASR_MODEL, local_files_only=True)
            out.append(check("speech model", True, f"{ASR_MODEL} is downloaded"))
        except LocalEntryNotFoundError:
            out.append(check("speech model", None, f"{ASR_MODEL} is not downloaded yet",
                             "the first index_video downloads it (about 1.6 GB); nothing to do"))
    except Exception as e:  # noqa: BLE001
        out.append(check("speech model", None, f"could not look: {str(e)[:150]}"))
    from . import visual
    if visual.available():  # the optional extra visual: search by what shots show
        try:
            ok = visual.model_path(download=False) is not None
            out.append(check("picture model", True if ok else None, f"{visual.MODEL} is "
                             + ("downloaded" if ok else "not downloaded yet"),
                             "" if ok else "the first index_video or search downloads it (about 1.5 GB); nothing to do"))
        except Exception as e:  # noqa: BLE001
            out.append(check("picture model", None, f"could not look: {str(e)[:150]}"))
    from . import cloud, generate
    for name, read in (("cloud listener", cloud.config), ("generator", generate.config)):
        try:
            cfg = read()
            launch = (Path.home() / ".config" / "framx" / "launch").exists()
            out.append(check(name, True, f"set up ({cfg['host']})" if cfg else "not set in this shell" + (
                "; ~/.config/framx/launch may set it for the server" if launch else " (optional)")))
        except ValueError as e:
            out.append(check(name, False, str(e), "fix the FRAMX_CLOUD_* or FRAMX_GEN_* setting it names"))
    return out


def handshake(cmd: list[str], seen: dict | None = None) -> dict:
    """Start the server the way a harness does and list its tools over MCP in both legacy (2025-11-25) and modern
    (2026-07-28) modes: the first bytes on its stdout must be JSON-RPC, and it must answer within a few seconds.
    `seen` receives the instructions the server sent, under "instructions"."""
    from mcp import Client
    from mcp.client.stdio import StdioServerParameters
    junk = []

    async def note(message):  # a line on stdout that is not JSON-RPC, which some harnesses drop the server for
        if isinstance(message, Exception):
            junk.append(message)

    async def probe(mode: str):
        t0 = time.time()
        params = StdioServerParameters(command=cmd[0], args=cmd[1:], env=dict(os.environ))
        async with Client(params, mode=mode, read_timeout_seconds=30, message_handler=note) as c:
            tools = (await c.list_tools()).tools
            ver = c.protocol_version
            if seen is not None:
                seen.setdefault("tool_names", {})[mode] = [t.name for t in tools]
                if c.instructions is not None:
                    seen.setdefault("instructions", c.instructions)
        return time.time() - t0, ver, [t.name for t in tools]

    async def go():
        t_leg, v_leg, names_leg = await probe("legacy")
        t_mod, v_mod, names_mod = await probe("2026-07-28")
        return t_leg, v_leg, names_leg, t_mod, v_mod, names_mod

    try:
        t_leg, v_leg, names_leg, t_mod, v_mod, names_mod = asyncio.run(asyncio.wait_for(go(), 60))
    except Exception as e:  # noqa: BLE001  a server that does not start or answer is the finding
        return check("MCP server", False, f"`{' '.join(cmd)}` did not answer over MCP: {type(e).__name__}: {str(e)[:200]}",
                     "run the command by hand to see its error; reinstall framx or fix ~/.config/framx/launch")
    if junk:
        return check("MCP server", False, f"`{' '.join(cmd)}` wrote something other than JSON-RPC on stdout "
                     f"({str(junk[0])[:150]}); Codex and others close such a server",
                     "make the command (or ~/.config/framx/launch and what it sources) print nothing on stdout; send "
                     "messages to stderr")
    from .mcp_tasks import disabled_tools
    expected = {"prepare_edit", "edit_video", "deliver_versions"} - disabled_tools()
    missing = expected - (set(names_leg) & set(names_mod))
    ok = not missing and len(names_leg) >= MIN_TOOLS and len(names_mod) >= MIN_TOOLS and max(t_leg, t_mod) < 15
    return check("MCP server", ok, f"`{' '.join(cmd)}` answered with {len(names_mod)} tools "
                 f"({v_leg} in {t_leg:.1f} s, {v_mod} in {t_mod:.1f} s)"
                 + (" (generate included)" if "generate" in names_mod else "")
                 + (" Missing " + ", ".join(sorted(missing)) if missing else
                    " Chat editing with prepare_edit and edit_video, plus deliver_versions." if len(expected) == 3 else ""),
                 "Check the server path and update framx to enable editing in chat." if missing else
                 "" if ok else "the server answered but with too few tools or too slowly: reinstall framx")


def harnesses() -> list[dict]:
    """Each installed harness: is framx registered there, and may its tool calls run long enough."""
    plan = init.run(init.detected(), dry_run=True) if init.detected() else {"harnesses": []}
    cli, mismatch = init.shell_cli()
    out = [check("shell CLI", None if mismatch else True, mismatch or "PATH points to this installation.",
                 f"Use {cli} for commands in this shell." if mismatch else "")]
    for h in plan["harnesses"]:
        name = h["harness"]
        install = f"{cli} init --harness {name}"
        if h["status"] == "would add":
            out.append(check(f"harness {name}", None, "installed, framx not registered", install))
        elif h["status"] == "would update" or (h["status"] == "already" and h["changed"]):
            out.append(check(f"harness {name}", None, "; ".join(h["notes"])[:300], install))
        elif h["status"] in ("manual", "failed", "stale"):
            out.append(check(f"harness {name}", None, "; ".join(h["notes"])[:300], "see the note"))
        else:
            out.append(check(f"harness {name}", True, "; ".join(h["notes"])[:300]))
    codex = init.codex_home() / "config.toml"
    if codex.exists():
        try:
            server = (tomllib.loads(codex.read_text()).get("mcp_servers") or {}).get("framx")
        except (tomllib.TOMLDecodeError, AttributeError):  # not TOML, or mcp_servers that is not a table
            server = None
        if isinstance(server, dict) and (t := init.short_timeout(server)) is not None:
            out.append(check("codex timeout", None, f"tool_timeout_sec is {t}",
                             f"set tool_timeout_sec = {init.TIMEOUT} under [mcp_servers.framx] in {codex}"))
    for oc_path in (init.opencode_home() / "opencode.jsonc", init.opencode_home() / "opencode.json"):
        if not oc_path.exists():
            continue
        cfg = init._jsonc(oc_path.read_text(errors="replace")) if oc_path.suffix == ".jsonc" else init._json(oc_path)
        srv = init._opencode_framx(cfg) if isinstance(cfg, dict) else None
        if srv is not None:
            t_ms = init.opencode_timeout_ms(cfg, srv)
            if t_ms is None or t_ms < init.MIN_TIMEOUT * 1000:
                cur = f"{t_ms // 1000} s" if t_ms is not None else "not set"
                out.append(check("opencode timeout", None, f"execution timeout is {cur}",
                                 f"set timeout.execution to {init.TIMEOUT * 1000} for framx in {oc_path}"))
            break
    ag_cfg_path = init.home() / ".gemini" / "config" / "plugins" / "framx" / "mcp_config.json"
    if ag_cfg_path.exists():
        ag_cfg = init._json(ag_cfg_path) or {}
        ag_srv = (ag_cfg.get("mcpServers") or {}).get("framx")
        if isinstance(ag_srv, dict):
            t_sec = ag_srv.get("timeoutSeconds")
            if not isinstance(t_sec, (int, float)) or isinstance(t_sec, bool) or t_sec < init.MIN_TIMEOUT:
                cur = f"{t_sec:g} s" if isinstance(t_sec, (int, float)) and not isinstance(t_sec, bool) else "default 180 s"
                out.append(check("antigravity timeout", None, f"timeoutSeconds is {cur}",
                                 f"set timeoutSeconds to {init.TIMEOUT} in {ag_cfg_path}"))
    patch = init.dsh_home() / "cordis.patch.yml"
    try:
        row = init._dsh_row(patch.read_text()) if patch.exists() else None
    except Exception:  # noqa: BLE001  not YAML, or nested past what it reads: init's own check says what to do
        row = None
    if row and row["plain"]:
        t_ms = row["timeout_ms"]
        if not row["timeout"] or t_ms is None or t_ms < init.MIN_TIMEOUT * 1000:
            cur = f"{t_ms // 1000} s" if t_ms is not None else ("dsh's 60 s default" if not row["timeout"] else "not a number")
            out.append(check("dsh timeout", None, f"toolCallTimeoutMs is {cur}",
                             f"set toolCallTimeoutMs: {init.TIMEOUT * 1000} in {patch}"))
        launch = init.home() / ".config" / "framx" / "launch"
        keys = [k for k in init.SECRETS if os.environ.get(k)]
        if keys and not (launch.is_file() and os.access(launch, os.X_OK)):
            out.append(check("dsh secrets", None, f"dsh strips {' and '.join(keys)} from MCP child processes",
                             "set them inside an executable ~/.config/framx/launch script and run framx init --harness dsh"))
    return out


def instructions(text: str | None = None) -> dict:
    """Claude Code keeps the first 4,096 characters of a server's instructions; the rest never reaches the agent.
    `text` is what the server sent in the handshake; without it, what a server started from this shell would send."""
    from .usage import CUT
    if text is None:
        try:
            from .server import mcp
            text = mcp.instructions or ""
        except Exception as e:  # noqa: BLE001  a server that does not load: the rest of the report still comes
            return check("instructions", None, f"could not read them: {type(e).__name__}: {str(e)[:150]}")
    n = len(text)
    return check("instructions", n <= CUT or None, f"framx's instructions are {n:,} characters" + (
        f", within the {CUT:,} Claude Code reads" if n <= CUT else f": Claude Code reads the first {CUT:,}, so the last "
        f"{n - CUT:,} never reach the agent"))


def run(live: bool = True, creative: bool = False) -> dict:
    checks = machine() + folders()
    cmd, seen = init.server_command(), {}
    if live:
        checks.append(handshake(cmd, seen))
    checks += harnesses() + [instructions(seen.get("instructions"))]
    result = {"ok": all(c["ok"] is not False for c in checks), "version": __version__, "command": cmd, "checks": checks,
              "next_actions": [c["fix"] for c in checks if c["ok"] is not True and c["fix"]]}
    if live and (names := seen.get("tool_names")):
        # A local handshake tests the configured launcher. Existing agent sessions can cache older lists.
        required = ["prepare_edit", "edit_video", "deliver_versions"]
        shared = set.intersection(*(set(v) for v in names.values()))
        result["chat_editing"] = {"available": [t for t in required if t in shared],
                                  "missing": [t for t in required if t not in shared],
                                  "scope": "local launcher", "session": "Start a new chat to refresh cached tools and skills."}
    if creative:
        from .creative import discover
        result["creative"] = discover()
    return result


def report(r: dict) -> str:
    mark = {True: "ok  ", False: "FAIL", None: "warn"}
    lines = [f"framx {r['version']}: " + ("ready" if r["ok"] else "NOT ready")]
    for c in r["checks"]:
        lines.append(f"{mark[c['ok']]} {c['name']}: {c['detail']}" + (f"\n       fix: {c['fix']}" if c["ok"] is not True and c["fix"] else ""))
    if chat := r.get("chat_editing"):
        lines.append("Checked the local launcher. " + chat["session"])
    if "creative" in r:
        from .creative import report as tools_report
        lines.extend(["Optional creative tools", tools_report(r["creative"])])
    return "\n".join(lines)
