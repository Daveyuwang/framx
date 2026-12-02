"""vidx doctor: whether vidx works on this Mac and is set up in its agent harnesses. Each check says what it found
and, when it fails, the command or change that fixes it. A failed check means vidx cannot work; a warning means a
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

MIN_TOOLS = 21  # 22 with the generator


def check(name: str, ok: bool | None, detail: str, fix: str = "") -> dict:
    """ok True passes, False fails, None warns."""
    return {"name": name, "ok": ok, "detail": detail, "fix": fix}


def machine() -> list[dict]:
    mac, arm = sys.platform == "darwin", platform.machine() == "arm64"
    out = [check("platform", mac and arm, f"{platform.system()} {platform.machine()}",
                 "" if mac and arm else "vidx runs on Macs with Apple silicon (its speech model runs on MLX)")]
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
        out.append(check("ffmpeg", False, str(e)[:200], "reinstall vidx (its ffmpeg comes with imageio-ffmpeg)"))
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
            out.append(check(f"{name} folder", False, f"{path}: {e}", f"make {path} writable, or point VIDX_{name.upper()} elsewhere"))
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
    from . import cloud, generate
    for name, read in (("cloud listener", cloud.config), ("generator", generate.config)):
        try:
            cfg = read()
            launch = (Path.home() / ".config" / "vidx" / "launch").exists()
            out.append(check(name, True, f"set up ({cfg['host']})" if cfg else "not set in this shell" + (
                "; ~/.config/vidx/launch may set it for the server" if launch else " (optional)")))
        except ValueError as e:
            out.append(check(name, False, str(e), "fix the VIDX_CLOUD_* or VIDX_GEN_* setting it names"))
    return out


def handshake(cmd: list[str]) -> dict:
    """Start the server the way a harness does and list its tools over MCP: the first bytes on its stdout must be
    JSON-RPC, and it must answer within a few seconds."""
    from mcp import Client
    from mcp.client.stdio import StdioServerParameters
    junk = []

    async def note(message):  # a line on stdout that is not JSON-RPC, which some harnesses drop the server for
        if isinstance(message, Exception):
            junk.append(message)

    async def go():
        t0 = time.time()
        params = StdioServerParameters(command=cmd[0], args=cmd[1:], env=dict(os.environ))
        async with Client(params, mode="legacy", read_timeout_seconds=30, message_handler=note) as c:
            tools = (await c.list_tools()).tools
        return time.time() - t0, [t.name for t in tools]
    try:
        secs, names = asyncio.run(asyncio.wait_for(go(), 60))
    except Exception as e:  # noqa: BLE001  a server that does not start or answer is the finding
        return check("MCP server", False, f"`{' '.join(cmd)}` did not answer over MCP: {type(e).__name__}: {str(e)[:200]}",
                     "run the command by hand to see its error; reinstall vidx or fix ~/.config/vidx/launch")
    if junk:
        return check("MCP server", False, f"`{' '.join(cmd)}` wrote something other than JSON-RPC on stdout "
                     f"({str(junk[0])[:150]}); Codex and others close such a server",
                     "make the command (or ~/.config/vidx/launch and what it sources) print nothing on stdout; send "
                     "messages to stderr")
    ok = len(names) >= MIN_TOOLS and secs < 15
    return check("MCP server", ok, f"`{' '.join(cmd)}` answered with {len(names)} tools in {secs:.1f} s"
                 + (" (generate included)" if "generate" in names else ""),
                 "" if ok else "the server answered but with too few tools or too slowly: reinstall vidx")


def harnesses() -> list[dict]:
    """Each installed harness: is vidx registered there, and may its tool calls run long enough."""
    plan = init.run(init.detected(), dry_run=True) if init.detected() else {"harnesses": []}
    out = []
    for h in plan["harnesses"]:
        name = h["harness"]
        if h["status"] == "would add":
            out.append(check(f"harness {name}", None, "installed, vidx not registered", f"vidx init --harness {name}"))
        elif h["status"] == "would update":
            out.append(check(f"harness {name}", None, "; ".join(h["notes"])[:300], f"vidx init --harness {name}"))
        elif h["status"] in ("manual", "failed", "stale"):
            out.append(check(f"harness {name}", None, "; ".join(h["notes"])[:300], "see the note"))
        else:
            out.append(check(f"harness {name}", True, "; ".join(h["notes"])[:300]))
    codex = init.codex_home() / "config.toml"
    if codex.exists():
        try:
            server = (tomllib.loads(codex.read_text()).get("mcp_servers") or {}).get("vidx")
        except tomllib.TOMLDecodeError:
            server = None
        if server and (server.get("tool_timeout_sec") or 60) < 600:
            out.append(check("codex timeout", None, f"tool_timeout_sec is {server.get('tool_timeout_sec') or 60} s",
                             f"set tool_timeout_sec = {init.TIMEOUT} under [mcp_servers.vidx] in {codex}"))
    patch = init.dsh_home() / "cordis.patch.yml"
    if patch.exists() and "id: mcp-vidx" in (text := patch.read_text()) and "toolCallTimeoutMs" not in text.split("id: mcp-vidx", 1)[1][:600]:
        out.append(check("dsh timeout", None, "vidx's entry keeps dsh's 60 s tool timeout",
                         f"add toolCallTimeoutMs: {init.TIMEOUT * 1000} to its config in {patch}"))
    return out


def run(live: bool = True) -> dict:
    checks = machine() + folders()
    cmd = init.server_command()
    if live:
        checks.append(handshake(cmd))
    checks += harnesses()
    return {"ok": all(c["ok"] is not False for c in checks), "version": __version__, "command": cmd, "checks": checks,
            "next_actions": [c["fix"] for c in checks if c["ok"] is not True and c["fix"]]}


def report(r: dict) -> str:
    mark = {True: "ok  ", False: "FAIL", None: "warn"}
    lines = [f"vidx {r['version']}: " + ("ready" if r["ok"] else "NOT ready")]
    for c in r["checks"]:
        lines.append(f"{mark[c['ok']]} {c['name']}: {c['detail']}" + (f"\n       fix: {c['fix']}" if c["ok"] is not True and c["fix"] else ""))
    return "\n".join(lines)
