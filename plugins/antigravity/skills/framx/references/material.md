# Finding, Making and Generating Material

framx's tools sit alongside your other tools (web search, download, code, scripts, image/video/music tools). Use all of them when an edit needs footage, pictures, cards, music, sound effects or narration that the user did not supply.

## Saving and provenance (`.made.json`)

- Save every piece of material you find or make into a `material` folder next to the output video, then inspect it with `media` and `index_video` (`speech=false` for non-talking shots) like any source file.
- Prefer material whose licence allows the intended use, and tell the user where each piece came from and under what licence.
- Beside every file you create with code or download yourself, write a provenance record named `<file>.made.json` (for example `chart.png.made.json`):
  ```json
  {"how": "code", "ai_generated": false, "tool": "what made it", "source": "page URL if downloaded", "license": "its licence"}
  ```
  (`"how"` is `"code"` or `"download"`.) A numbered frame sequence takes one record named after its pattern, such as `chart-%04d.png.made.json`.
- `media`, `check_video`, the framx app and `export` read these records, and `check_video` flags files in `material/` that have no `.made.json`. It also lists text it reads inside AI-generated pictures, since generated lettering is often misspelt or made up.

## Optional `generate` tool

- When the user has set up a generator (`FRAMX_GEN_API_KEY`), the `generate` tool makes a picture or short video shot directly into the `material` folder and writes `<file>.made.json` itself. The record lists each input picture with its role and says whether a shot has sound.
- Every call counts against a per-folder and daily limit in pictures and seconds of video, drafts included. A request the model cannot take is refused before anything is counted, and the message says what the model takes.
- To keep generated material consistent, make one picture first and build on it. `references` keeps a subject or look (a character, an object, a style) in a picture or a shot. For a shot, `image` sets the first frame and `last_image` the last; a shot takes references or frames, not both.
- A shot is silent unless you pass `audio=true` for sound made with it (voices, effects, music).
- For video shots, start with a 480p `draft=true` look, inspect it with `shots`, and pass `from_draft=<task_id>` for the finished 1080p shot (or revise the prompt). Drafts are made without sound, so ask for a shot with sound directly.
- A shot request that got no reply stays counted, since the provider may be making it. framx then sends no other shot for that folder until it finds the task in the provider's list, or ten minutes pass with none. Pass `task="pending"` to look now, and `task=<id>` to pick one when it names several.
- Never pass a picture of a real person's face as `image`, `last_image` or a reference.
- Always state in your hand-over which material in the clip is AI-generated.
