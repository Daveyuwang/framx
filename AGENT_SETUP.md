# Set up vidx (for an AI agent)

You are setting up vidx, an editing bench for agents on a Mac: you edit video with its tools, and it shows you the material, renders exactly what you ask and checks the result. Run each step yourself, in order. Each one is safe to run again.

## 1. Check the machine

```bash
uname -sm
command -v uv
```

`uname -sm` must print `Darwin arm64`: vidx needs a Mac with Apple silicon. If it prints anything else, stop and tell the user. If `command -v uv` prints nothing, install uv with `curl -LsSf https://astral.sh/uv/install.sh | sh` and use `~/.local/bin/uv` until a new shell has it on PATH.

## 2. Install

```bash
uv tool install git+https://github.com/Daveyuwang/vidx
vidx --version
```

If vidx is already installed, run `uv tool upgrade vidx` instead. If `vidx` is not found afterwards, use `~/.local/bin/vidx` for the rest of these steps.

## 3. Register it with your harness

```bash
vidx init --json
```

This registers vidx's MCP server and its skill with every agent harness installed for this user: Claude Code, Codex, OpenCode, Antigravity and DeepSeek Harness (`dsh`), each in its own config format and with a tool timeout long enough for indexing. To set up only yours, add `--harness claude`, `codex`, `opencode`, `antigravity` or `dsh`. For any other harness, run `vidx init --harness generic --json`: it puts the skill in `~/.agents/skills/vidx` and prints the server entry (a command and its arguments) to add to your harness's MCP configuration, with a tool-call timeout of 1800 s or more.

`vidx init` leaves a vidx registration you made yourself as it is: a bare `vidx mcp`, a wrapper script, or any other command. An entry that runs `mcp` with an absolute path to a vidx or with `~/.config/vidx/launch`, or `-m vidx mcp` with an absolute Python, counts as one init wrote: init points it at the current vidx when vidx moves or when you add the launch script, and keeps the rest of the entry. In Claude Code such an entry with its own env gets a note instead, since `claude mcp add` would drop the env. It copies any file before changing it (`<file>.before-vidx-<time>`) and never writes API keys into a config file. `--dry-run` shows what it would change.

## 4. Verify

```bash
vidx doctor --json
```

`"ok": true` means vidx works here. For each check with `"ok": false`, do what its `fix` says, then run `vidx doctor --json` again. A check with `"ok": null` is a warning: an optional part, or a harness that is installed but not set up yet.

## 5. Start editing

- OpenCode and Antigravity load vidx at once. Claude Code, Codex and DeepSeek Harness load it in the next session: tell the user.
- If vidx's tools are not in your tool list yet, do not wait for a new session. Read `vidx skill` (and `vidx skill --list` / `vidx skill --ref <name>` for detailed references), which says how to edit with vidx, and use the same tools as shell commands (`vidx --help`): `vidx media`, `vidx index`, `vidx transcript`, `vidx search`, `vidx plan`, `vidx render` or `vidx timeline`, and `vidx check`. Hand a video over only when `vidx check` says READY, or after telling the user which problem you leave and why.
- Once connected over MCP, the same skill and references are also exposed as MCP resources under `skill://vidx/` (and via `skills/list` / `skills/get`), and learned user preferences are readable at `vidx://profile`.
- `vidx review VIDEO` opens a rendered video in the vidx app, where the user can change words, clips and music, and click **Done reviewing** when finished.

## Optional

- **Cloud listener and generator:** A cloud listener (a second opinion on words the local transcriptions disagree on) and a generator (pictures and short shots for material the edit needs) are turned on with environment variables; see the README. Keep their keys in the environment your harness starts from, or in an executable `~/.config/vidx/launch` that sets them and runs vidx, which `vidx init` then registers in place of vidx. DeepSeek Harness drops variables whose names contain KEY, so under it use `~/.config/vidx/launch`.
- **Streamable HTTP transport:** `vidx mcp` uses stdio by default. For harnesses that connect over localhost HTTP, run `vidx mcp --http` (binds `127.0.0.1:8765/mcp` with a Bearer token stored mode `0600` in `~/.config/vidx/http-token`).
