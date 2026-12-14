# CLI and MCP

Use the CLI in a terminal or call the corresponding MCP tool from your agent. Times are in seconds. MCP file paths must be absolute.

## Find a passage {#find}

Replace `talk.mp4` with a recording. Give the indexer important names to help with spelling. Adjust the transcript range to match a search result.

```bash
framx index talk.mp4 --names "Ada Lovelace"
framx search talk.mp4 "music"
framx transcript talk.mp4 --start 60 --end 85 --words
```

## Make a cut {#render}

Use source times from your transcript. Each pair contains a start and end. The following times are examples. `plan` suggests cuts in pauses, so copy the adjusted times into `render`.

```bash
framx plan talk.mp4 '[[62.5, 80], [140.2, 151]]' --target 30
framx render talk.mp4 '[[62.31, 80.12], [140.05, 151.4]]' clip.mp4 --size 1080x1920 --focus follow
framx check clip.mp4
framx review clip.mp4
```

For several files, graphics or a soundtrack, use a [JSON timeline](../timeline/).

## Review a film against a goal {#self-review}

Pass the initial request as `--brief`. No additional instruction is needed.

```bash
framx self-review clip.mp4 --agent codex --out option.mp4 \
  --brief "A quiet winter opener called Snowfall." --json
```

Choose `codex` or `claude`. [Review with the original brief](../review/#self-review) sends the brief and sample frames at most once. For a new direction, replace `--brief` with `--goal`. This can send edit details and frames in up to two calls. Use one option and at most 800 characters.

Use a fresh filename. Only `proposed` creates an editable copy. If there’s no `candidate`, keep the original.

Start `framx mcp --self-review` to expose `self_review`. Pass absolute paths for `video` and `output`. With permission to share frames, use `original_brief: true` with the initial request in `goal` and the selected `agent`. Omit the flag for a new direction.

## Match a command to a tool {#tools}

To let an agent [search for shot ideas](../create/#prompts), start the server with `framx mcp --video-prompts`. This adds the read-only `video_prompts` tool. In clients that support MCP prompts, you can also open the `video_prompts` prompt yourself without enabling the tool.

Prefix the first column with `framx`. Append `--help` to see options for a command.

| CLI | MCP | Purpose |
| --- | --- | --- |
| `media` | `media` | Inspect a file or list a folder’s media. |
| `index` | `index_video` | Index speech and shots. |
| `transcript` | `transcript` | Read timed sentences or words. |
| `search` | `search` | Find speech and on-screen text. |
| `shots` | `shots` | View a contact sheet. |
| `frames` | `frames` | Save frames at specific times. |
| `music` | `music` | Find beats and sections. |
| `snap` | `snap` | Align cuts to beats or pauses. |
| `plan` | `plan_cuts` | Adjust a cut list to fit a duration. |
| `fix-words` | `fix_words` | Correct the transcript. |
| `video-prompts` | `video_prompts` | Preview shot ideas. The MCP tool is optional. |
| `creative-tools` | `creative_tools` | Find tools for a shot. |
| `generate` | `generate` | Generate an image or a shot. |
| `narrate` | `narrate` | Record a voice-over with a Mac voice. |
| `render` | `render` | Render a cut list. |
| `timeline` | `render` | Render a JSON timeline. |
| `check` | `check_video` | Check captions and sound. |
| `diff` | `diff_video` | Compare picture and sound across two edits. |
| `ask-to-accept` | `ask_to_accept` | Request approval for a flagged issue. |
| `app` | `app` | Open the app or inspect its state. |
| `self-review` | `self_review` | Compare one visual revision. The MCP tool is optional. |
| `review` | `review` | Open a clip for review. |
| `adopt` | `adopt` | Register an external edit. |
| `export` | `export` | Export an editable project. |
| `settings` | `settings` | View or change app settings. |
| `profile` | `profile` | Read saved preferences. |
| `feedback` | `feedback` | See what changed during review. |
| `learn-rules` | `learn_rules` | Infer rules from reviews. |
| `remember` | `remember` | Save a preference. |
| `forget` | `forget` | Remove a saved preference. |

## CLI only {#local}

| Command | Purpose |
| --- | --- |
| `init` | Connect framx to your agents. |
| `doctor` | Check the installation and connections. |
| `skill` | Print or install the editing skill. |
| `mcp` | Start the MCP server. |
| `inspect` | Read stream details and render status. |
| `reference` | Save a finished clip as a reference. |
| `lessons` | See recurring issues across edits. |
| `usage` | Review tool calls and time spent. |

## Automate a review {#automate}

Keep the earlier movie at a separate path. Compare the files directly, then inspect saved app state without opening a browser.

```bash
framx diff original.mp4 revised.mp4
framx app --page library --inspect
framx learn-rules --purpose "Weekly product update"
```

The corresponding MCP calls are `diff_video`, `app` with `action="inspect"` and `learn_rules`. Rule discovery previews by default. To save an inference, supply the purpose, rule and supporting review IDs with `save=true`. [How evidence counts](../memory/#learn).
