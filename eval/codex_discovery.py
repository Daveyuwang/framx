"""Check local skill discovery or audit first uses from recorded Codex CLI conversations."""

import asyncio
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from framx import skill

REPO = Path(__file__).resolve().parents[1]
TOOLS = {"prepare_edit", "edit_video", "deliver_versions"}


# A help lookup or profile read is context. It cannot by itself demonstrate a usable edit request.
LOOKUPS = frozenset({"creative_tools", "profile", "help", "doctor", "tools", "init", "version", "skill", "usage",
                     "reference", "settings", "learn_rules"})
SHELL = re.compile(r"""(?:^|[\s/|;&('"$])framx['"]?\s+([a-z][a-z_-]+)\b([^\n;&|]*)""")
SHELL_ERROR = re.compile(r'^(?:framx(?: [\w-]+)?: (?:error: )?|Error executing tool|usage: framx)|'
                         r'"(?:isError|is_error)"\s*:\s*true', re.I | re.M)


def first_call(events):
    """Return first substantive invocation including failures, without returning private inputs.

    Match initiation order when tools overlap. A successful shell pipeline
    cannot erase a rejected tool. No tool, interrupted calls and ambiguous
    nonzero shell exits are misses. This measures invocation, not film quality.
    """
    order, items = [], {}
    for event in events:
        if event.get("type") not in ("item.started", "item.completed"):
            continue
        item = event.get("item") or {}
        if item.get("type") not in ("command_execution", "mcp_tool_call"):
            continue
        key = item.get("id", len(order))
        if key not in items:
            order.append(key)
        items[key] = (item, event["type"] == "item.completed")
    reads = False
    for key in order:
        item, done = items[key]
        if item["type"] == "mcp_tool_call":
            if item.get("server") != "framx":
                continue
            name = item.get("tool", "")
            if name in LOOKUPS:
                continue
            result = item.get("result") or {}
            rejected = bool(item.get("error") or result.get("isError") or result.get("is_error")
                            or item.get("status") in ("failed", "cancelled", "in_progress"))
            return dict(id=key, tool=name, via="mcp", read=reads, accepted=done and not rejected)
        text = item.get("command") or ""
        help_requested = False
        for match in SHELL.finditer(text):
            prefix = re.split(r"[;|&\n]", text[:match.start()])[-1].rstrip()
            if re.search(r"(?:^|[\s'\"])(?:which|whereis|type|command -v|echo)\b[^;|&]*$", prefix):
                continue
            name, options = match.groups()
            if name == "call":
                words = options.strip().split(maxsplit=1)
                if not words:
                    continue
                name = words[0]
            name = name.replace("-", "_")
            if re.search(r"(?:^|\s)(?:-h|--help)\b", options):
                help_requested = True
                continue
            if name in LOOKUPS:
                continue
            output = item.get("aggregated_output") or ""
            if help_requested and '{"_meta":' in output:
                # An earlier --help and a successful call can share one shell invocation.
                output = re.sub(r"^usage: framx[^\n]*", "", output, flags=re.M)
            failed = bool(item.get("exit_code") != 0 or SHELL_ERROR.search(output))
            return dict(id=key, tool=name, via="cli", read=reads, accepted=done and not failed)
        if "create-and-edit-video-with-framx" in text and "SKILL.md" in text and item.get("exit_code") == 0:
            reads = True
    return dict(id=None, tool=None, via=None, read=reads, accepted=False)


def audit_first_calls(root):
    """One fresh record per prompt. Usage is the complete turn including follow-up work."""
    rows = []
    for path in sorted(root.rglob("events.jsonl")):
        summary = json.loads((path.parent / "summary.json").read_text())
        usage = summary.get("usage") or {}
        total, cached = usage.get("input_tokens"), usage.get("cached_input_tokens")
        output = usage.get("output_tokens")
        if any(type(n) is not int or n < 0 for n in (total, cached, output)) or cached > total:
            raise ValueError(f"Missing or inconsistent token data for {path.parent.name}")
        with path.open() as stream:
            first = first_call(json.loads(line) for line in stream)
        rows.append({**first, "case": str(path.parent.relative_to(root)), "input": total, "cached": cached,
                     "uncached": total-cached, "output": output})
    if not rows:
        raise ValueError("No CLI runs found")
    return {"rows": rows, "attempted": len(rows), "accepted": sum(x["accepted"] for x in rows),
            "tokens": {k: sum(x[k] for x in rows) for k in ("input", "cached", "uncached", "output")}}


async def inspect_session(folder, via_init):
    codex = shutil.which("codex")
    if not codex:
        raise RuntimeError("Install the Codex CLI to run this check.")
    project = folder / "test project"
    (project / ".git").mkdir(parents=True)
    home = folder / "home"
    config = home / ".codex/config.toml"
    config.parent.mkdir(parents=True)
    env = {"HOME": str(home), "CODEX_HOME": str(config.parent), "PATH": os.environ["PATH"],
           "TMPDIR": str(folder) + "/", "FRAMX_CACHE": str(folder / "cache"), "FRAMX_DATA": str(folder / "data"),
           "FRAMX_NO_BROWSER": "1", "HF_HUB_OFFLINE": "1", "GIT_ALLOW_PROTOCOL": "file"}
    # Only exercise standalone task discovery and MCP. Don't let plugin refreshes clone repositories
    # into the disposable home while the test is exiting.
    config.write_text(f'[projects.{json.dumps(str(project), ensure_ascii=False)}]\ntrust_level = "trusted"\n'
                      '[features]\nplugins = false\nremote_plugin = false\napps = false\n')
    if via_init:
        subprocess.run([sys.executable, "-m", "framx", "init", "--harness", "codex"], cwd=project, env=env,
                       check=True, capture_output=True, timeout=30)
    else:
        # Mirror the checkout entries without importing any personal configuration.
        repo_skills = project / ".agents/skills"
        repo_skills.mkdir(parents=True)
        for name in ("framx", skill.TASK):
            (repo_skills / name).symlink_to((REPO / ".agents/skills" / name).resolve(strict=True))
        with config.open("a") as f:
            f.write(f'\n[mcp_servers.framx]\ncommand = {json.dumps(sys.executable)}\nargs = ["-m","framx","mcp"]\n')

    process = await asyncio.create_subprocess_exec(
        codex, "app-server", "--listen", "stdio://", cwd=project, env=env,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, limit=4 * 1024 * 1024,
    )

    async def send(method, params, seq=None):
        request = {"method": method, "params": params}
        if seq is not None:
            request["id"] = seq
        process.stdin.write(json.dumps(request).encode() + b"\n")
        await process.stdin.drain()
        if seq is None:
            return
        while line := await process.stdout.readline():
            reply = json.loads(line)
            if reply.get("id") == seq:
                if "error" in reply:
                    raise RuntimeError(reply["error"])
                return reply["result"]
        raise RuntimeError(f"Codex closed before answering {method}")

    try:
        await send("initialize", {"clientInfo": {"name": "framx_discovery", "title": "framx", "version": "1.0"}}, 1)
        await send("initialized", {})
        listing = await send("skills/list", {"cwds": [str(project)], "forceReload": True}, 2)
        row = listing["data"][0]
        scope = "user" if via_init else "repo"
        found = {s["name"] for s in row["skills"] if s["scope"] == scope and s["enabled"]}
        required = {skill.TASK, "framx"}
        if row["errors"] or not required <= found:
            raise RuntimeError(f"Missing skills in {scope} scope {sorted(required - found)}. {row['errors']}")
        states = await send("mcpServerStatus/list", {"detail": "full"}, 3)
        tools = next((set(item["tools"]) for item in states["data"] if item["name"] == "framx"), set())
        if not TOOLS <= tools:
            raise RuntimeError(f"Missing tools {sorted(TOOLS - tools)}")
        return {"scope": scope, "skills": sorted(required), "tools": sorted(TOOLS), "tool_count": len(tools)}
    finally:
        process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), 4)
        except TimeoutError:
            process.kill()
            await process.wait()


async def main():
    for via_init in (False, True):
        with tempfile.TemporaryDirectory(prefix="framx-discovery-") as temp:
            result = await asyncio.wait_for(inspect_session(Path(temp).resolve(), via_init), 60)
            print(json.dumps(result))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--first-calls":
        print(json.dumps(audit_first_calls(Path(sys.argv[2])), ensure_ascii=False, indent=2))
    elif len(sys.argv) == 1:
        asyncio.run(main())
    else:
        raise SystemExit("Usage: python -m eval.codex_discovery [--first-calls FOLDER]")
