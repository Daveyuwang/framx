# Changelog

## Unreleased

**Workflow**
- `export` (also `vidx export` and **Export project** in the editor) writes a clip's edit as an .fcpxml for Final Cut Pro and DaVinci Resolve and an .otio for Premiere Pro and Resolve, with the captions as an .srt. Clips point at the original files; what an editing app cannot take as vidx drew it comes as stills and markers, and the export lists it.
- The app makes up to five candidate clips from one brief, each from a different part of the video, and the editor switches between them.
- The editor puts a picture over the video at the playhead, holds the frame at the playhead, and adds a clip or picture from another file. A picture the agent put over the video can be retimed, moved to a preset place or removed.
- Render records keep each sound track's level against its own file.
- A frame held at the last frame of its file, and so a blurred end card after a clip that plays to the end of its file, no longer drops out of the render: a held frame is the frame on screen at its time.

**Captions**
- A new default look, from the agent benchmark's visual reviews: Arial Black in white with an outline and a soft shadow, at most two even rows per caption, and the word being spoken in yellow. Chinese and Japanese captions use PingFang and colour no word. Square and wide frames get larger captions placed higher, clear of a player's controls.
- Rows break at a comma or a breath rather than after a word such as "the", "and" or "every", or a number that counts the next word ("11 | hours"), never inside a key phrase, and reluctantly between two capitalised words. A row holds as many characters as the font, size and frame width allow, and vidx breaks the rows itself, so a larger size no longer leaves libass to wrap them at random; a single word too wide for the row is drawn smaller instead of running off the frame. Korean counts as wide as Chinese.
- `caption_style` takes `keywords` (phrases coloured in place of the spoken word), `highlight` (their colour, or `false`), `color`, `font` (a list that renders the same on every Mac), and `area` (the span of the width to centre the captions in). `size` is now a scale against the default for the frame, 1 being the default; a size from before, a fraction of the frame's height, keeps its ratio to the earlier default (within 0.5 to 2), so it draws larger along with the new default. A key set to null goes back to vidx's default, also over the user's profile.
- The simple `render` (video and cuts) takes `caption_style` too, and a kept caption look fills in only the keys the agent leaves out.
- A box behind the captions is one box around both rows.
- The `render` tool no longer tells the agent to leave the caption look alone. `render` and `check_video` report captions placed under a phone app's buttons in a 9:16 frame and text overlays that cover the captions; a text overlay at "bottom" moves up above the captions instead. Two rows placed near the top, or a subtitle that wraps to more, move down far enough to keep the first row in the frame.
- The app's caption sizes are relative to the default, and it can turn the word colour off.
- `check_video` reads captions from where the render drew them, so captions moved up or made larger are still checked, and says NOT READY when it can read none of a render's captions, where before it passed with "checked 0 caption lines". It does not ask this of captions in a script Apple Vision cannot read (such as Hindi or Greek), captions under a title card, or a file rendered before this version, and it judges caption placement only in files rendered with it.
- The word colour leaves Hindi and Thai vowel signs with their letters, and the letter spacing that keeps heavy Latin type apart is left out for Arabic, Hebrew, Hindi, Thai and other scripts whose letters join, so they draw as before. A key word matches whole words only ("well" no longer colours "we'll"; in Chinese captions, a whole word).
- A kept caption look leaves out key words and the caption area, which belong to one video, and an app proposal that changes one caption key keeps the others.

**Check**
- A caption word given to `index_video` as a name is no longer accepted without listening: it gets the second listen like any flagged word, and is set apart as a name only when it looks like one (CamelCase, or not a dictionary word) and that listen hears something close. In the agent benchmark, an agent had passed the wrong caption words as names to turn NOT READY into READY without a new render; on a clip of a real talk with "streams" captioned for "dreams" and "streams" passed as a name, the check now reports the wrong word, where before it reported nothing.
- When flagged caption lines get no second listen, because the Mac runs macOS before 26 (Apple's speech model needs 26), the language's model is not installed or the helper fails, and no cloud listener is set up, `check_video`, `vidx check` and the app say so and why, where before those lines were left flagged with no reason given.

**HDR footage**
- HDR video (HLG, as iPhones film by default, and PQ) is converted to SDR BT.709 in renders, frames and contact sheets, and in the pictures Apple Vision reads for shot tags and following the subject. Before, it came out grey and washed out, and a render kept the HLG tags on an 8-bit file. The conversion follows Apple's own. `media` says when a file is HDR.

**Framing**
- The framing check tells a clip with a fixed focus to move it toward the cut side first, then to follow the subject, and a clip that already follows to be split where the subject moves with each part framed on its own; a blurred fill is last. The render note on a follow crop that had to widen no longer suggests a fixed focus for the whole clip. A part of a split clip that still cuts its subject can still be told to follow, which widens again.
- A crop wider than its source, such as 4:3 footage filled to 16:9, is checked for a face cut off at the top or bottom, and told to move its focus up or down. The faces are found in the source, where they are whole, and the crop's rows say how much of each the frame keeps; on the rendered frame Vision boxes a face whose eyes are cut off as if it were whole. On a 4:3 TED talk filled to 16:9, a fifth of the face separated the framings with the eyes cut off (0.27 of the face or more) from close-ups that only trim the forehead (0.12 or less).
- In a clip shorter than two seconds the framing check looks four times over the clip and reports a cut seen in two looks in a row, which is half the clip. Before, a cut had to last a full second inside one clip, so a face cut in a clip under a second never counted, and one in a clip of one to two seconds counted only when it lasted most of the clip.

## 0.2.0 (2026-11-30)

The first version meant for other people to use. 0.1.0 cut clips by speech; 0.2.0 is an editing bench with an app, a timeline engine, a release check and a memory of the user's edits.

**Editing**
- One JSON timeline for the whole edit: clips from several files, stills, title cards, speed, transitions, overlays, text, music and other sound with ducking under voices, subtitles, loudness.
- Cut edges kept clear of each word's sound, an end card, and crop focus.
- Music analysis: tempo, beats, 3/4 or 4/4 bars, song parts and which come back, and how to play a track in a given length with its phrases whole. Cuts snap to the beat or the bar.
- Crops that follow the subject with Apple Vision, widening over a blurred fill when the action is too wide.
- Narration with a voice on the Mac; `fix_words` for transcript errors; caption looks.
- Speech in Chinese, Japanese and other languages, and other-language lines found inside an English talk.
- Shots tagged by Apple Vision (scene labels, text on screen, people and faces), searchable.

**Checking**
- `check_video` opens with READY or NOT READY: caption words against the speech with a second listen from Apple's speech model, captions past a cut or out of time, speech cut mid-word, distortion, dead air, people cut by the edge of a clip cropped from a wider picture, music joined off the bar, untranslated lines.
- `vidx lessons`: kinds of problems agents keep leaving across videos.

**App and agents**
- `vidx app`: a local web app that runs the user's own Claude Code or Codex, with its own sign-in, shows the agent's steps live, and opens the result in a word-level, multi-track editor with draft preview, agent proposals, undo and redo, and a review of the check's findings.
- Plugins for Claude Code and Codex.

**Memory**
- Typed defaults per platform (size, fit, captions and their look, end card, music level, length), rules that need a second video before they apply, one question per platform about what clips should keep, pinned reference cuts and revision examples with the user's reason. Everything kept can be seen and forgotten.

**Fixed after an agent benchmark**
- `check_video` no longer calls a close-up NOT READY because the shoulders touch the frame's edge: a face cut by the edge still counts, and so does a body cut with the face beside the edge. One agent re-rendered a well-framed close-up four times and still handed it over NOT READY.
- Clips that pick up the same file where the one before stopped, as when a passage is split to frame each part, are mixed as one stretch of sound. The seam is no longer reported as a cut inside a word, and a word across it keeps its caption.
- Chinese and Japanese captions break between the words that Apple's NaturalLanguage tokenizer finds, instead of by width alone, and a Japanese particle stays with the word before it.
- In a 9:16 frame, default captions sit above the bottom quarter and in from the right edge, where TikTok, Reels and Shorts draw the account, description and buttons, and the render tool no longer suggests a box behind them.
- The caption check reads captions under a text overlay. Before, every frame under an overlay in the caption band was left out, so a name tag kept up for a whole clip turned the check off.
- A clip's own `filters` apply to its picture before it is fitted to the frame. A crop there, in the source's pixels, made the whole render fail.

**Also fixed**
- Saving an edit in the app no longer fails when the words the user leaves out cannot fill the length the clip came with: the clip follows the edit, and a length the user sets in the same save still holds.

**Speed**
- Whisper large-v3-turbo at 8 bit with each window encoded once: on a 14-minute talk, indexing took 34% less time and 30% less memory than the same model at 16 bit through stock mlx-whisper, with nearly the same word error rate (5.28% against 5.22% on the longer test talk).

**Evaluation**
- Benchmarks for speech recognition, the release check and Claude Code with and without vidx, in [`eval/runs`](eval/runs), and a simulated user for the memory loop, in [`eval/simusers.py`](eval/simusers.py).

## 0.1.0 (2026-11-19)

Cut a clip from a long recording by what is said: a local word-timed index, cuts placed in the quiet points between words, captions, and a check of the burned-in captions against the speech, as an MCP server and a CLI.
