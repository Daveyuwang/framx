# Captions, Custom Subtitle Scripts and Adopt

## Built-in captions

- Captions come from the transcripts of indexed clips and `"role": "voice"` audio tracks, in the video's detected main language.
- Fix misheard words with `fix_words` before rendering so captions, transcript and search stay aligned.
- Lines the transcript marks as another language receive no automatic captions: add `"subtitles": [{"start": s, "end": s, "text": "..."}]` in output seconds.
- By default, captions are styled for phone viewing (heavy white type, outline and soft shadow, spoken word highlighted in yellow, placed clear of TikTok/Reels/Shorts UI in 9:16).
- When a clip makes a clear point, pass the few short phrases that carry it in `caption_style.keywords` so those phrases highlight in place of the spoken word.
- `caption_style.font` accepts any font installed on the Mac.

## Custom `.ass` captions (`caption_file`)

- For styles `caption_style` cannot draw (such as word-by-word karaoke or bilingual subtitles), write an `.ass` script with `PlayResX` and `PlayResY` matching the output size and pass it as `caption_file`.
- Base timestamps on the `.words.json` file that `render` and `dry_run` write next to the output (`clip.words.json` for `clip.mp4`: every word's time in output seconds and how framx groups cues).
- Give lines that caption the speech the style `Caption`: `check_video` reads and compares them with the speech. Fix wrong words in your `.ass` file rather than with `fix_words`. Lines in other styles are drawn without being compared.

## Post-render changes (`adopt`)

- Put custom cards, grades, filters, overlays and captions into the timeline whenever possible so `render`, `check_video` and the framx app preserve them.
- Modify a rendered file in place outside framx only as a last resort, then call `adopt` with a short description of what you changed (keeping the same dimensions and duration). Remember that a later render starts again from the timeline without that post-render change. `check_video` then reports frames the change dropped and overlay areas it made opaque where they were transparent.
