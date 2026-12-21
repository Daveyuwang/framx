"""Verify actual skill discovery and MCP tools in fresh Codex sessions without sending a model request."""

import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from framx import skill

REPO = Path(__file__).resolve().parents[1]
TOOLS = {"prepare_edit", "edit_video", "deliver_versions"}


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
    asyncio.run(main())
