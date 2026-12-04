# Finding, Making and Generating Material

framx's tools sit alongside your other tools (web search, download, code, scripts, image/video/music tools). Use all of them when an edit needs footage, pictures, cards, music, sound effects or narration that the user did not supply.

## Saving and provenance (`.made.json`)

- Save every piece of material you find or make into a `material` folder next to the output video, then inspect it with `media` and `index_video` (`speech=false` for non-talking shots) like any source file.
- Prefer material whose licence allows the intended use, and tell the user where each piece came from and under what licence.
- Beside every file you create with code or download yourself, write a provenance record named `<file>.made.json` (for example `chart.png.made.json`):
  ```json
  {"how": "code", "ai_generated": false, "tool": "what made it", "source": "page URL if downloaded", "license": "its licence"}
  ```
  (`"how"` is `"code"` or `"download"`.)
- `media`, `check_video`, the framx app and `export` read these records, and `check_video` flags files in `material/` that have no `.made.json`.

## Optional `generate` tool

- When the user has set up a generator (`FRAMX_GEN_API_KEY`), the `generate` tool makes a picture or short video shot directly into the `material` folder and writes `<file>.made.json` itself.
- Every call counts against a per-folder and daily limit in pictures and seconds of video, drafts included.
- For video shots, start with a 480p `draft=true` look, inspect it with `shots`, and pass `from_draft=<task_id>` for the finished 1080p shot (or revise the prompt).
- Never pass a real person's face as the `image` first frame.
- Always state in your hand-over which material in the clip is AI-generated.
