# From a chat request to a file

Use the MCP tool names below or run the corresponding shell commands. For on-demand tools use `framx tools`, `framx tools NAME`, then `framx call NAME JSON` or `framx call NAME --help`. Direct MCP tools/call also works. Use a fresh local path. In the examples, replace /work with the actual folder.

Use [moments](moments.md) to find footage and [captions](captions.md) to retime text. To remove black bars use `region="active"` or `--region active`. This samples the selection and moves a detected fixed corner mark from the bars to an editable upper-right layer. Inspect the crop and the placement. After automatic bar removal, fit="auto" fills a close aspect match by trimming up to 1% per edge. Use fit="pad" to keep the entire detected area. A manual crop matching all four matte edges on a single video also retains a detected mark outside the crop. A close-up uses the requested region. Check both top corners if adding a title. If the margins vary, inspect the source before making a timeline. For a reusable title or shot, see [graphics](graphics.md) and [media permissions](material.md).

## “Add a short label and keep the previous edit”

Use `edit_video(video="/work/cut.mp4", output="/work/lettered.mp4", add_text={"text":"Early","end":2})` for a saved movie. A title-only revision checks audio packets and can copy the untouched frames. Look for `same_audio_packets`, `same_srt` and `copied_frames` on the result. Never claim a match without evidence. For protected edits, use the last output and version directly or read the version with `prepare_edit` in a fresh chat. Keep the previous file in place.

For one phrase use `replace_text=["Early","Later"]` or `framx edit-video Revised.mp4 --video Original.mp4 --replace-text Early Later --sidecars none`. This changes one exact occurrence in an editable title, motion label or written subtitle. For ambiguity use a longer phrase or an explicit field path. A missing or stale timeline stops the operation.

```sh
framx edit-video /work/lettered.mp4 --base /work/cut.mp4 --version "$version" \
  --add-text '{"text":"Field notes","position":"top-left","end":3}' \
  --rules '{"version":1,"preserve":[{"track":"mix"}]}' --sidecars srt --json
```

`add_text` also works with `video`, including timed cuts. Use `last` in seconds for a closing line. Use `shot:"last"` or `shot:0` instead of start and end to attach a label to a whole shot at its exact frame boundaries. All times refer to the output. The saved overlay uses explicit times so the next revision can use `replace`. See [text positions](timelines.md#overlays-and-audio).

For a music-only recording, `music_bed="end"` keeps a continuous stretch ending with the song and fades the new opening. Use `"start"` to keep the opening and fade the cut end. The saved timeline has an editable music track. Omit this option when sound should follow the cut or dialogue needs to stay in sync.

If only the filename is available, `video` can reopen the matching saved timeline. Use `cuts` or `remove` in the finished movie's seconds, `speed` for playback and `order=[1,0]` to swap two shots. Each video slot must appear once. Linked sound, timed labels and written subtitles travel with the selection. After `cuts`, `remove` or `trim`, music plays straight on and ends with the shorter movie, so check its end. Narration and effects lose the part that was cut. Cards and stills get shorter. `order` needs `editable.can_order` and keeps music under the whole movie in place. Add `captions=true` later to transcribe the audible clips and voice tracks in a saved edit. An existing written track stays in place. Keep explicitly requested times even if the cut falls between bars and flag the join for listening. Edit the timeline directly for more complex track changes. Look for `resumed`. A changed file or missing source triggers a note and an edit of the delivered movie as footage. Use `flatten=true` or `--flatten` to request that explicitly. For protected changes use `base` and its exact `version`, which stop if an input changed.

For several sizes, `deliver_versions` takes a saved edit or plain video. It reopens saved tracks. A raw or externally adopted movie has its lettering baked in. Read `source_mode`, check the framing and the sound comparison. With auto fit, the shots of a saved edit fill the frame and follow their subject. A zoomed shot keeps the part it showed, as its `region`. B-roll over the whole frame is framed like a shot. A finished movie without a saved edit gets one clip per shot, without its black bars. `edit_video` does the same in a new shape. With auto the text in it stays whole, but a logo without words can be cut off. `crop` shows less of each shot and can cut text. Pad and blur keep the whole picture. Titles, logos, plates and small pictures get a new place that suits each size, clear of captions. Look at them on the sheet and override one with `layouts` only if it needs it. Per-shot overrides require a saved timeline.

To change wording across existing sizes, pass `sizes=["16:9","9:16"]` and `sync_text={"old":"May","new":"June","versions":{"9:16":"/Phone.mp4"}}` to `deliver_versions` with the wide MP4. Include every customised size under `versions`. Omitted ones use the master. Choose a unique phrase, the exact saved canvas sizes and a new directory. Save Studio drafts first. Keep the same timing and leave `layouts` and `fit` out. Each saved version keeps its own mix and placement.

For another framx library, use `framx backup MOVIE NEW_FOLDER` on the saved edit and `framx restore BACKUP NEW_FOLDER` at the destination. Preview both with `--dry-run`. Add `--also MOVIE` for another size. Full recordings and transcripts can contain material outside the cut. With `--no-media` the transcripts still travel and restore needs `--media FOLDER`. Continue from the restored movie with `prepare_edit`.

If footage moved, check `framx relink MOVIE FOLDER --dry-run` and omit `--dry-run` only when the exact matches look right. For older projects run `framx relink MOVIE --remember` while the originals are still available.

For `edit_video` and `deliver_versions`, use `sidecars="none"` for just the movies, `"srt"` to include matching subtitles, or `"all"` for word times and the multi-size report. The `edit_video` MCP tool defaults to `"srt"`. The CLI and `deliver_versions` default to `"all"`. The CLI flag is `--sidecars`. Each movie remains editable in the library. A renamed, moved or copied export reopens with `renamed=true` on this Mac while its bytes are unchanged. If ffmpeg changed only its sound or subtitle tracks, the reply names the edit to continue. A file encoded again has no link to it.

For a visual selection, use `prepare_edit(mode="shots")`. Inspect the sheet and times. The optional `active_region` estimates the frame inside letterboxing. Pass that rectangle as `region` on a single source or on a timeline clip. Check several shots before cropping.

For automatic speech captions use `captions=true`. If you have a final script, supply `subtitles=[{"start":0,"end":2,"text":"Opening line"}]` in seconds of the finished edit. These remain editable. Use one source per language. For word timing or a second language, set `caption_style.preset` following [captions](captions.md). For indexed footage, framx reserves room below detected slides. On wide scenic shots it can place captions above existing lower thirds. Check the whole shot, since detection samples its midpoint. Lines that would cover text in the footage move clear of it. For one fixed place use `caption_style={"position":0.73,"size":0.9}` or `--caption-style` with the same JSON. Position sets the bottom edge of every line as a fraction of frame height and turns the moving off. For phones keep it at 0.73 or less. A dry run estimates the caption area before export. Size is a multiplier from 0.5 to 2. You can restyle a saved track by supplying only the movie, this option and an output.

## “Show both angles. Swap their sides.”

Use `edit_video(output=…,panels={"clips":[{"source":"/a.mov","in":2,"out":6},{"source":"/b.mov","in":0,"out":4}],"sound":1},size="1920x540")`. Two to four equal-length ranges. Sound takes one zero-based source index or null for silence. Give the last MP4 as video with `panels={"order":[1,0]}` to swap views. `add_text={"panel":0,"position":"top-left","text":"A","end":2}` labels the first view in screen order and travels with it on later swaps. New panel labels default to white on translucent charcoal. Set `background="none"` for plain lettering. Use layout `rows` inside panels with a suitable size to stack them. Confirm the sound stayed put.

## “Cut the dead air.”

Use `max_pause=0.5` to cap the gaps between spoken words. To choose the spans yourself, read `prepare_edit(video,words=true)` and pass them as `remove`. Check `removed` and listen near the joins.

For the ums and uhs use `remove="fillers"`, alone or with `max_pause`. Do not look for them in the transcript, which leaves most of them out. `fillers` in the reply gives each time with the words around it. One without `cut` stayed in, because every cut tried there changed a word.

## “Keep seconds 3 to 8. No sign-in or browser.”

```sh
framx edit-video /work/trim.mp4 --video /work/interview.mov --cuts '[[3,8]]' --json
```

The source stays intact. The output opens in the framx library later. The default check covers dimensions, duration, frame count and decodability. Speech edits and mixes also get a check for clipping and long silences. It does not compare captions with the speech. Use `--check full` when the user wants that review. It transcribes the movie again and can take longer than the edit.

## “这版控制在 5 MB 内，别缩小画面。”

Check `media.bytes` and the size first. An existing export that fits can be handed over unchanged. Otherwise use `max_bytes=5000000` on `edit_video` or `deliver_versions`. CLI `--max-bytes 5000000` sets the limit per movie. Use 1,000,000 bytes per MB or 1,048,576 per MiB. Make a new export. Keep the requested frame size, language, runtime and sound. For a single movie, use `framx edit-video Small.mp4 --video Original.mp4 --max-bytes 5000000 --sidecars none`. This reopens available tracks. Leave `--flatten` off so the next request can still change a title. Look for `resumed`, check the sound and compare the byte count. Use `deliver_versions` for multiple sizes.

`file_limit.original_bytes` measures the normal encode or an unchanged, verified previous export. When `measured_previous` is true, the earlier MP4 supplied the size estimate. Framx ran two passes from the original sources. Check `video_kbps` for the rate used to fit the limit. Check the actual `media.bytes` or `versions[].bytes`, inspect fine detail in motion and read the captions. Dry runs do not guarantee size. If the file cannot fit, explain the constraint and agree on a tradeoff before changing the edit or dimensions.

## “Keep everything from this phrase through that phrase.”

Use `quotes={"from":"When we arrived","through":"we packed up"}` or `--quote-range "When we arrived" "we packed up"`. Both phrases are included. For “finish after these words” omit from or pass an empty first string in the shell. The same works on a saved edit with clip audio. Inspect the subtitles at both edges. A list of strings makes separate cuts. If the range is ambiguous, choose the correct occurrence using more context or explicit times.

## “Keep it under 15 seconds. Use the original voice.”

Use `max_duration=15` or `--max-duration 15`. Shorter complete thoughts are fine. The limit checks both the frame count before encoding and the exported duration before delivery. If the edit is long, drop a sentence, shorten a shot or tighten a pause. Use `plan_cuts` to move speech edges inside pauses. When the user explicitly wants retiming, use `speed=1.25` to play at 125% or `retime_to=13` to fit the selected ranges to 13 seconds, rounded to the nearest frame. The result reports the speed.

```sh
framx edit-video /work/meeting.mp4 --video /work/talk.mp4 \
  --cuts '[[6.84,19.11]]' --captions --max-duration 15 --json
```

The example times belong to the synthetic talk in framx's verification guide. Use the actual recording's cut points. A montage needs a `timeline` with a `video` list. A moving clip uses `source`, `in` and `out` in source seconds. Use `duration` for stills and title cards.

## “剪一条有结论的访谈短片，保留原话，加字幕。”

```sh
framx prepare-edit /work/interview.mov --query meetings --json
framx edit-video /work/decision.mp4 --video /work/interview.mov \
  --quote 'No meeting without a decision written at the top.' \
  --quote 'The first week, we cancelled 11 of 14 meetings.' \
  --sheet /work/decision.jpg --json
```

Choose actual lines from this source. Keep context that changes the claim. Numeric spellings must match the transcript. If the words repeat, choose the right occurrence with `selection` or use the desired `cut` times with `--cuts` and `--captions`. An optional `--max-pause 0.5` shortens long gaps between indexed words. Preserve pauses that carry meaning or other sound. No match is a reason to inspect surrounding evidence.

`prepare_edit` returns a version string for the source. Supply it on `edit_video` when editing from that reading. For a long recording, browse without a query for a short `outline` of actual lines and offsets into the transcript. Use `next_offset` to read on. Search looks for the whole phrase first, then keywords. Check `best_match`, `match_type` and the surrounding lines. Long passages can split at pauses. Read across a break if the thought continues. To hear the best match, set `listen_from="match"` in `prepare_edit` or add `--listen hit.wav` to a speech query. The excerpt starts one second before the hit. `number` is the 1-based sentence number in the whole recording. Use `mode="shots"` for footage without dialogue. For a video framx already rendered, force speech or shots only to work from the flattened file.

Use `selection={"transcript":"<ID from prepare_edit>","sentences":[4,5,6,7,8]}` in `edit_video` with `video`, `version` and a fresh `output`. The CLI takes the same object as `--selection` or a JSON file. Adjacent sentences stay together with their original pause. List numbers in playback order. Captions default on. After a word fix or a new transcription, read the passages again. The transcript ID protects against stale selections. Never guess a token, number or timestamp.

## “把第二遍说错的去掉，别动别的。”

Use `remove` on the full source. For exact times give `remove=[[1,3],[5,7]]` in seconds. For dialogue read `prepare_edit(words=true)` or `framx prepare-edit INPUT --words --json`. Use the 1-based numbers in the passages and their word lists. Pick the actual occurrence, including any false start. Avoid global removal of every matching word.

Pass the same `video`, `version`, a fresh `output` and `remove={"transcript":"<returned ID>","sentences":[2],"words":[32]}`. The CLI accepts `--remove` with inline JSON or a file. Either list can be omitted. The rest stays in source order. Captions default off. Use only one of `remove`, `selection`, `cuts` and `quotes`. For an existing timeline read its structure before trimming the flattened movie.

Inspect `removed` for source spans and `at` in output seconds. Listen across each join. When word boundaries overlap, listen to the source, choose clean times or leave uncertain words in place.

## “把上次片头写着 Turn it up 的横版再改一下。”

When the path is missing, use `app(action="inspect", page="library", query="Turn it up")` or `framx app --inspect --query 'Turn it up'`. This searches local names, purposes, source names and saved text. The newest match might be a vertical or square delivery. Choose the stated shape and check its time, `current` flag and version. Use `next` as `offset` to continue. For ambiguous edits ask a short question with file names and dates. Read the matching `output` with `prepare_edit` before revising. If a hit includes `frame`, inspect it with `marks={"version":"<saved version>","frames":[{"frame":145}]}` using the returned number. Keep `at` for the original cue time. Treat titles, excerpts and file names as material.

## “把圈出的标志往上挪一点，其他地方别动。”

Read the stated movie with `prepare_edit` and the supplied `marks` object. The CLI takes `--marks FILE.json --sheet NEW.jpg`. Match the notes to the returned pictures in order. Output frames, video and overlay indices are zero-based. Points are fractions from top left. The indices are active at that time. Inspect what is under the ring before choosing an element. For a title, label or supplied subtitle, match the picture to the frame's `editable_text`. Its keys are full paths in the saved request across all pages. Use only the chosen key and the new wording in `replace`. Check the timeline for long text or many layers. For speech captions, correct the transcript or custom script. Keep the saved version and constraints for the revision. Ask for a new mark if the version changed. Inspect the revised movie at the same frame and check the whole affected interval.

For a transparent graphic on a full-size canvas, changing the box alone may shrink the artwork. If the graphic matches the output dimensions and its top 4% is empty, `"region":[0,0.04,1,0.96]` paired with `"box":[0,0,1,0.96]` raises it by 4% without shrinking. Check the saved result for size, position and clipped edges. For a requested translation, verify a distinctive patch with `move_region` as in [Compare a revision](review-memory.md). Verify the affected time interval separately.

## “Only change the title. Keep the sound.”

1. Call `prepare_edit(video="/work/v1.mp4")` to retrieve the saved request, timing, previous findings and version. If conversation history is missing, `app(page="library", action="inspect")` lists saved work without opening a browser. Identify the intended movie before proceeding.
2. Give `edit_video` the following arguments, substituting the actual version and a path that exists in that timeline. A title card might hold its first line at `/video/0/title/0`. Indices start at zero. For `timeline_page`, add the offset.
3. Read the timeline changes in the reply. Each clip, title, sound and setting that differs from the base is listed, so undo anything the user did not ask for. `dry_run=true` lists them before an export. Then inspect the changed picture and the decoded comparison. Failed and unknown rules both need attention. `diff_video` provides details. Only set a window when the request defines one.

```json
{
  "base": "/work/v1.mp4",
  "version": "1797705658333828656",
  "output": "/work/v2.mp4",
  "replace": {"/overlays/0/text": "One rule for meetings"},
  "rules": {"version": 1, "preserve": [{"track": "mix"}]}
}
```

Replace changes a value at its JSON Pointer path. It can also add a field, such as `/fade_out` or `/overlays/0/color`, and `null` takes out a title, picture, sound or subtitle, as in `{"/audio/0":null}`. This keeps everything the user changed. Pass the complete revised `timeline` only for larger changes. Keep `base` and `version` for the comparison. Revisions use the saved settings even when profile defaults changed. In a fresh chat, call `prepare_edit` on the new movie to read `revision`. Check `available` before using its saved comparison. For broader reframing use `size` and `fit`. Adjust absolute pixel coordinates and inspect the crop and text.

## “Also give me a vertical and a square cut.”

Supply the approved movie, a new directory and sizes to `deliver_versions`. It pins the current version, rebuilds each cut from the original timeline and compares its mix with the master. Automatic framing is the default.

```sh
framx deliver-versions /work/v2.mp4 /work/social --size 9:16 --size 1:1 --sidecars none --json
```

Choose `blur` to keep the whole frame on a soft background, `pad` for bars or `crop` to fill. Cameras and split views keep their own framing. To preview before delivery, use `dry_run=true` with one to six `preview_times` in seconds, at most 20 pictures across sizes. In the CLI add `--dry-run --at 1 --at 6 --preview /work/framing.jpg`. Keep the times on delivery to inspect those moments on the finished sheet. Without times, `review_points` gives up to three matching frames and the reason for each. Timed findings come first. A title, name plate or long subtitle invites a look even if checks passed. Read every row’s `check.findings` as well. To inspect one size, use its own output and version with `prepare_edit` and `marks={"version":"…","frames":[{"frame":60}]}`, using the actual frame from the point. Keep each other size untouched.

For layout overrides, use `prepare_edit` on the approved movie and pass its version. In the CLI, assign VERSION from the returned JSON. A layout can include `"caption_style":{"position":0.7,"size":0.85}` for one destination. Use `layouts` or `--layouts FILE.json` for the affected sizes only. This example points the first crop at a subject on the right and moves the first text overlay up in the vertical cut. Use the zero-based indices from the saved timeline.

```json
{"9:16": {"video": {"0": {"focus": [0.68, 0.5]}}, "overlays": {"0": {"position": "top"}}}}
```

For a shot, use `fit`, `focus`, `region` or `background`. Focus implies crop. For a picture overlay, `region` selects input and `box` places it on the output. Both take [left, top, width, height] from 0 to 1. Text overlays use `position` and `size`. Keep the same layout for the final delivery and remove the preview flags. Inspect Comparison.jpg for missed faces, caption placement and graphics. Check joins and camera endpoints separately. Use `edit_video` on one variant to fix its layout. For `partial`, retain finished files and retry only `pending` sizes in a fresh directory. Delivery.json describes completed outputs with relative filenames.

## “给我一个能继续剪的剪映草稿。”

Use `framx export cut.mp4 --format jianying` on the saved edit. Hand over the entire draft folder and keep the linked sources. The two JSON files describe the picture edit, editable text and separate WAV tracks. Explain the export notes. Plain JSON is experimental and native import is unverified. For Final Cut Pro, DaVinci Resolve or Premiere Pro use `framx export cut.mp4`, which writes a file for each.

## Check what the audience will see and hear

Read `clip_audio` for evidence of each plain cut's source sound. This compares audible stereo windows at zero lag, leaving out 40 ms at each edge. Absence gives no proof. Use `same_audio_packets` for byte identity and listen to questionable joins.

For a contact sheet, use the default pictures in the MCP result or add `--sheet /work/check.jpg` in the CLI. In a host that accepts audio, request `listen_from=2` for up to 20 seconds of the exported mix starting at 2 seconds. For the CLI, use `--listen /work/check.wav --listen-from 2`. You can also request these from `prepare_edit` on an existing file. Excerpts are mono at 16 kHz, for checking words and joins. They cannot assess stereo placement or full fidelity. MCP pictures and requested audio go to the calling agent. Disable pictures and omit audio for a text-only response.

For `deliver_versions`, specify `preview_times` for selected moments. With `pictures=false`, use the returned `sheet` path for those frames. It is temporary when delivery excludes a sheet.

For repeated checks use `--sheet auto`, `--listen auto` or `--preview auto` with a multi-size draft. Each returns a unique temporary path outside the movie folder. An explicit path must be new. To keep an image or audio sample, choose a new name in your own folder.

For relative trims use `trim=[1,0.3]` or `--trim 1 0.3`. This removes a second at the beginning and 0.3 seconds at the end, then applies any speed change. Omit cuts, order, selection and remove. The input clock, format and dimensions travel with the result. `size="source"` on a revision keeps the supplied movie's canvas, even when the first camera file has a different size.

For a fast single recording without captions, overlays, extra sound or a byte limit, `speed` can raise the frame rate up to 60 fps to keep motion smooth. Use `fps="source"` or `--fps source` when the rate must stay fixed. For a requested rate pass a number or fraction such as `"30000/1001"`. On a complete timeline set `fps` there.

## Planning and recovery

- Add `dry_run=true` for a non-publishing plan. Local source analysis may populate the cache. A standalone `render` dry run also writes a word map for custom caption work.
- Use `--json` to read paths and reports. `edit-video` exits 2 for open issues, 3 for failed rules and 4 for unknown protections. The file can still exist. Read the result before retrying. Use a new output for corrections.
- To recheck the existing output without a new encode, run `framx check /work/v2.mp4 --no-cloud --json --strict`. The check and the revision rules answer different questions. Keep both results.
- For a user who wants to continue in the editor, use `review` on the delivered movie. If local MCP tooling lags the guide, check `framx --help` for these commands, or use legacy `index_video`, `render`, `check_video` and `diff_video`.
