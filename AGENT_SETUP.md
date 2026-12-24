# Set up framx (for an AI agent)

You are setting up framx, an editing bench for agents on a Mac: you edit video with its tools, and it shows you the material, renders exactly what you ask and checks the result. Run each step yourself, in order. Each one is safe to run again.

## 1. Check the machine

```bash
uname -sm
command -v uv
```

`uname -sm` must print `Darwin arm64`: framx needs a Mac with Apple silicon. If it prints anything else, stop and tell the user. If `command -v uv` prints nothing, install uv with `curl -LsSf https://astral.sh/uv/install.sh | sh` and use `~/.local/bin/uv` until a new shell has it on PATH.

## 2. Install

```bash
uv tool install framx
framx --version
```

For an existing PyPI installation, use `uv tool upgrade framx` in place of the first command. If `framx` is not found afterwards, use `~/.local/bin/framx` for the rest of these steps.

## 3. Register it with your harness

```bash
framx init --json
```

This registers framx's MCP server and its two skills with every agent harness installed for this user: Claude Code, Codex, OpenCode, Antigravity and DeepSeek Harness (`dsh`), each in its own config format and with a tool timeout long enough for indexing. To set up only yours, add `--harness claude`, `codex`, `opencode`, `antigravity` or `dsh`. For any other harness, run `framx init --harness generic --json`: it writes `framx` and `create-and-edit-video-with-framx` under `~/.agents/skills` and prints the server entry (a command and its arguments) to add to your harness's MCP configuration, with a tool-call timeout of 1800 s or more.

`framx init` leaves a framx registration you made yourself as it is: a bare `framx mcp`, a wrapper script, or any other command. An entry that runs `mcp` with an absolute path to a framx or with `~/.config/framx/launch`, or `-m framx mcp` with an absolute Python, counts as one init wrote: init points it at the current framx when framx moves or when you add the launch script, and keeps the rest of the entry. In Codex it also adds new settings to `env_vars`, unless you changed that list. In Claude Code such an entry with its own env gets a note instead, since `claude mcp add` would drop the env. It copies any file before changing it (`<file>.before-framx-<time>`) and never writes API keys into a config file. `--dry-run` shows what it would change.

## 4. Verify

```bash
framx doctor --json
```

`"ok": true` means framx works here. For each check with `"ok": false`, do what its `fix` says, then run `framx doctor --json` again. A check with `"ok": null` is a warning: an optional part, or a harness that is installed but not set up yet.

## 5. Start editing

- OpenCode and Antigravity load framx at once. Claude Code, Codex and DeepSeek Harness load it in the next session: tell the user.
- Accept a normal video request in this conversation. The task-named skill helps the host find framx. The user can also invoke `$framx` explicitly in Codex. Keep the app closed unless requested.
- For known times or exact dialogue, start with `edit_video`. For selection, call `prepare_edit` first. Use the same pair on a saved movie for revisions, or `deliver_versions` for several sizes. Check each result and give file links. [Workflow and CLI examples](docs/agent-workflow.md)
- In a framx source checkout, prefix commands with `uv run` if your installed version is older. If framx's tools are not in your tool list yet, do not wait for a new session. Read `framx skill` (and `framx skill --list` / `framx skill --ref <name>` for detailed references), which says how to edit with framx, and use the same tools as shell commands (`framx --help`): `framx prepare-edit`, `framx edit-video`, `framx deliver-versions`, `framx media`, `framx index`, `framx transcript`, `framx search`, `framx plan`, `framx render` or `framx timeline`, and `framx check`. Distinguish `decoded` from `ready`. Report any unchecked details or unresolved issues.
- Once connected over MCP, the same skill and references are also exposed as MCP resources under `skill://framx/` (and via `skills/list` / `skills/get`), and learned user preferences are readable at `framx://profile`.
- `framx review VIDEO` opens a rendered video in the framx app, where the user can change words, clips and music, and click **Done reviewing** when finished.

## Optional

- **Cloud listener and generator:** A cloud listener (a second opinion on words the local transcriptions disagree on) and a generator (pictures and short shots for material the edit needs) use environment variables documented in the [optional services guide](https://github.com/Daveyuwang/framx/blob/main/docs/setup.md#optional-services). Keep their keys in the environment your harness starts from, or in an executable `~/.config/framx/launch` that sets them and runs framx, which `framx init` then registers in place of framx. DeepSeek Harness drops variables whose names contain KEY, so under it use `~/.config/framx/launch`.
- **Streamable HTTP transport:** `framx mcp` uses stdio by default. For harnesses that connect over localhost HTTP, run `framx mcp --http` (binds `127.0.0.1:8765/mcp` with a Bearer token stored mode `0600` in `~/.config/framx/http-token`).
