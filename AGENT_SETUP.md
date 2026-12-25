# Set up framx (for an AI agent)

You are setting up framx, a video editor for agents on a Mac. Run each step yourself, in order. Each one is safe to run again.

## 1. Check the machine

```bash
uname -sm
command -v uv
```

`uname -sm` must print `Darwin arm64`. If it prints anything else, stop and tell the user that framx needs a Mac with Apple silicon. If `uv` is missing, install it with `curl -LsSf https://astral.sh/uv/install.sh | sh` and use `~/.local/bin/uv` until a new shell has it on PATH.

## 2. Install

```bash
uv tool install framx
framx --version
```

If framx is already installed from PyPI, run `uv tool upgrade framx` instead. If the shell cannot find `framx`, use `~/.local/bin/framx` in the steps below.

## 3. Connect it to your harness

```bash
framx init --json
```

This registers the MCP server and two skills with every harness it finds: Claude Code, Codex, OpenCode, Antigravity and DeepSeek Harness (`dsh`). To set up only yours, add `--harness claude`, `codex`, `opencode`, `antigravity` or `dsh`. For any other harness, `framx init --harness generic --json` writes the skills to `~/.agents/skills` and prints the server entry to add. Give it a tool timeout of at least 1800 seconds.

- `--dry-run` shows what would change. Every file is copied to `<file>.before-framx-<time>` before a change, and API keys are never written.
- A registration that the user made stays as it is. One that `init` wrote is pointed at the current framx.
- In Claude Code, an entry with its own `env` gets a note instead of a change, because `claude mcp add` would drop the `env`.

## 4. Verify

```bash
framx doctor --json
```

`"ok": true` means framx works. For each check with `"ok": false`, do what its `fix` says and run the command again. `"ok": null` is a warning about an optional part.

## 5. Start editing

- OpenCode and Antigravity load framx at once. In Claude Code, Codex and DeepSeek Harness it loads in the next session, so tell the user.
- Until then, use the same tools from the shell, such as `framx prepare-edit` and `framx edit-video`. Read `framx skill` first. `framx skill --list` names the detailed guides, and `framx skill --ref NAME` prints one.
- For known times or exact words, start with `edit_video`. To choose material, call `prepare_edit` first. Pass a saved movie back as `video` to revise it, and use `deliver_versions` for several sizes. [Every kind of edit](docs/agent-workflow.md)
- Give the user a link to each file. Say what was checked, and tell `decoded` (the file plays) from `ready` (the full check found nothing).
- Keep the app closed unless the user asks for it. `framx review VIDEO` opens a movie there, and the user chooses **Done reviewing** when they finish.
- Over MCP, the skills are also resources under `skill://framx/`, and the user’s preferences are at `framx://profile`.
- In a source checkout, put `uv run` before each command if the installed version is older.

## Optional

- **Services.** A cloud listener, an image generator and other voices need keys. [How to set them](docs/setup.md#optional-services). Keep keys in the environment your harness starts from, or in an executable `~/.config/framx/launch` that sets them and runs framx. DeepSeek Harness drops variables whose names contain KEY, so it needs the launch file.
- **HTTP.** `framx mcp` uses stdio. `framx mcp --http` serves `127.0.0.1:8765/mcp` with the bearer token in `~/.config/framx/http-token`.
