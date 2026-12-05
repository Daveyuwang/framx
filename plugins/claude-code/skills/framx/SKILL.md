---
name: framx
description: Edit video on this Mac with framx: cut a short clip from a long recording by what is said, put music under it, cut footage to the beat, join several files with titles, text and transitions, or open the framx app. Use when the user asks for a clip, reel, short, highlights, montage or edit of video files on this Mac, or types /framx.
argument-hint: "[the video you want, and from which files] (nothing opens the app)"
---

framx is an editing bench on this Mac. You are the editor: you decide what plays and why. framx shows you the material, renders exactly what you ask and measures the result. Its tools come from the framx server this plugin starts.

The request: $ARGUMENTS

**No request**: open the framx app with the framx `app` tool. Pass `model` as your own model id, which your system prompt names (such as claude-opus-5-5), so clips the user starts in the app run on the same model. Give the user the address it returns, and say the app works while this session runs.

**A request**: make the video yourself, in this session, with the framx tools:

1. **Read preferences first.** Call `profile` with the purpose: who the video is for and where it goes, such as "LinkedIn reel for managers". Follow what it says.
2. **Inspect the material.** Ask for paths the request does not give. Use `media` to inspect files or folders, and `index_video` on every video you will cut (pass `names` for people and products; `speech=false` for footage without talk). Read `transcript` and `search` for what is said and what each shot shows (Apple Vision tags and on-screen text; with the optional `visual` extra, also the shots that look like a description), `shots` for contact sheets, `frames` for a closer look, and `music` for tempo, beats, bars, sections and ending. You cannot watch or hear the files, so read them with these. If the edit needs material nobody gave you, see [references/material.md](references/material.md).
3. **Plan exactly.** For speech, `plan_cuts` moves cut edges into pauses and fits a target length. For cuts that follow music, set `"snap": "beats"` or `"bars"` on the timeline, or call `snap` for single times. To fit a song to a length, `music` with `length` returns phrase-whole ranges. For narration, call `narrate` and place the `.wav` under `audio` with `"role": "voice"`. Fix misheard words with `fix_words` before rendering captions; write `subtitles` for other-language dialogue.
4. **Render.** Call `render` with `purpose` to a new file next to the source or in `~/Movies/framx`: `video` and `cuts` for parts of one recording, or a `timeline` for multi-clip, stills, title cards, speed, transitions, overlays, waveforms and mixed audio. Supply numbered PNG or WebP graphics as a native `sequence` on the primary track or a media overlay. Use `dry_run` to verify timing. A full render encodes every frame, so after you change part of a long edit, render only that part first (`preview_frames: [start, end]` in output frames, to a fresh file) and inspect its frames and sound, then render and check the complete edit. For timeline fields, crops, splits, waveforms and backgrounds, see [references/timelines.md](references/timelines.md); for `caption_style`, custom `.ass` `caption_file` and `adopt`, see [references/captions.md](references/captions.md).
5. **Check before hand-over.** Call `check_video` on every rendered clip. It opens with `READY` or `NOT READY` and a numbered list of problems (captions, clipped words, flash frames, untranslated lines, music joins, subjects cut by the frame, a still picture under speech). Hand the video over only when it says `READY`; otherwise fix each problem and render again, or tell the user which one you leave and why. Inspect the result with `frames` or `shots` when visual framing matters.
6. **Review, learn and export.** Call `review` to open the clip in the framx app, then `feedback` when the user is done to read changes and update preferences with `remember` or `forget`. Call `export` to write `.fcpxml`, `.otio` and `.srt` for Final Cut Pro, DaVinci Resolve or Premiere Pro. See [references/review-memory.md](references/review-memory.md).

If the framx tools are missing, framx is not installed: tell the user to run `uv tool install framx` and start a new session.
