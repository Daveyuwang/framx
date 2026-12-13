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

## Match a command to a tool {#tools}

Prefix the first column with `framx`. Append `--help` to see options for a command.

| CLI | MCP | Purpose |
| --- | --- | --- |
| `media` | `media` | Inspect a file or directory. |
| `index` | `index_video` | Build a word and shot index. |
| `transcript`, `search` | Same names | Find speech or text in the picture. |
| `shots`, `frames` | Same names | Inspect a contact sheet or selected frames. |
| `music`, `snap` | Same names | Find beats and align cuts. |
| `plan` | `plan_cuts` | Adjust a cut list. |
| `fix-words` | `fix_words` | Correct the indexed transcript. |
| `creative-tools` | `creative_tools` | Find creation tools. |
| `generate`, `narrate` | Same names | Make shots or voice-overs. |
| `render`, `timeline` | `render` | Write the movie. |
| `check`, `diff` | `check_video`, `diff_video` | Check one movie or compare two. |
| `ask-to-accept` | `ask_to_accept` | Ask the user to review an exception. |
| `app`, `review` | Same names | Open the app or a clip. |
| `adopt`, `export` | Same names | Register an external edit or export a project. |
| `settings`, `profile`, `feedback` | Same names | Inspect settings, preferences or reviews. |
| `learn-rules` | `learn_rules` | Preview or save a rule from reviews. |
| `remember`, `forget` | Same names | Save or remove a preference. |

## Automate a review {#automate}

Keep the earlier movie at a separate path. Compare the files directly, then inspect saved app state without opening a browser.

```bash
framx diff original.mp4 revised.mp4
framx app --page library --inspect
framx learn-rules --purpose "Weekly product update"
```

The corresponding MCP calls are `diff_video`, `app` with `action="inspect"` and `learn_rules`. Rule discovery previews by default. To save an inference, supply the purpose, rule and supporting review IDs with `save=true`. [How evidence counts](../memory/#learn).
