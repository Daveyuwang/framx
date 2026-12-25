# Captions, Custom Subtitle Scripts and Adopt

## Built-in captions

- Captions come from the speech in clips and `"role": "voice"` audio tracks, in the video's detected main language. When neither says a word, they follow a talk that plays on screen, in a split screen or an overlay with its own sound.
- Fix misheard words with `fix_words` before rendering so captions, transcript and search stay aligned.
- For translated dialogue or written instructions, add `"subtitles": [{"start": s, "end": e, "text": "..."}]` in output seconds. Check that they still line up after a trim. They stay on screen with `captions: false` and are editable on the ST track.
- For lines in a file, pass its `.srt`, `.vtt` or `.ass` path as `subtitles`. The times are those of the given `video`, also when the same call cuts it.
- For subtitles that viewers switch on, use `subtitle_tracks=[{"source":"/en.srt","language":"en"},{"source":"/ja.srt","language":"ja"}]`. Do not mux them with ffmpeg, which ends the editable timeline. The tracks follow later cuts by themselves. `"default":true` shows one from the start, `"source":"speech"` writes what framx hears, the same language replaces a track and `[]` removes them all. Picture and sound are copied. The reply counts the lines and says how many lie outside the cut.
- The default check reads each supplied line in the exported picture and gives the time of any it cannot read. Inspect those frames. Verify wording and translations yourself, even when every line matches. Only a full check compares speech captions with the sound.
- In `edit_video`, `captions` in the result counts all delivered lines. `speech_captions` counts speech cues, including ASS lines styled Caption. The SRT contains both speech cues and supplied lines in time order. Keep any SRT the user has edited and choose a fresh output name.
- Leave the line breaks to framx. Captions break at pauses and between phrases, and English ones keep a noun with its article and a verb with its pronoun. Write the lines yourself only when the user gives the wording.
- By default, captions are styled for phone viewing (heavy white type, outline and soft shadow, spoken word highlighted in yellow, placed clear of TikTok/Reels/Shorts UI in 9:16 and between the pictures of a tall split screen).
- Lines that would cover text in the footage, such as a name plate, a score or burned-in subtitles, move clear of it, and the notes give the times. Leave `caption_style.position` out to keep this. A position holds for every line, so set one only when the user asks for a fixed place.
- When a clip makes a clear point, pass the few short phrases that carry it in `caption_style.keywords` so those phrases highlight in place of the spoken word.
- `caption_style.font` accepts any font installed on the Mac.
- Set `caption_style.preset` to `clean`, `bold-box`, `karaoke-highlight`, `word-pop` or `bilingual-stack`. For the last one, put the translation in `subtitles` below speech captions, or supply both languages with a line break. Verify the translation.
- For TikTok, Reels and Shorts `karaoke-highlight` with `size` 1.3 reads best: the phrase stays and the spoken word is marked. `word-pop` shows one word at a time.
- `karaoke-highlight` and `word-pop` follow the speech. They also play on lines the user supplies, such as an SRT: pass the lines in `subtitles` with the preset and leave `captions` off. Keep the user's wording and times. framx starts each word when it is said and spreads a translation or an unheard line over its own time.
- To import the same output clock from a previous cut, add `words_file` to the style with its absolute `.words.json` path. Pick another output stem. Reopen the saved movie to change the preset or correct one imported word with `replace_text`.

## Custom `.ass` captions (`caption_file`)

- For other effects (such as text following a moving speaker), write an `.ass` script with `PlayResX` and `PlayResY` matching the output size and pass it as `caption_file`.
- Base timestamps on the `.words.json` file that `render` and `dry_run` write next to the output (`clip.words.json` for `clip.mp4`: every word's time in output seconds and how framx groups cues).
- Give lines that caption the speech the style `Caption`: `check_video` reads and compares them with the speech. Fix wrong words in your `.ass` file rather than with `fix_words`. Lines in other styles are drawn without being compared.

## Post-render changes (`adopt`)

- Put custom cards, grades, filters, overlays and captions into the timeline whenever possible so `render`, `check_video` and the framx app preserve them.
- Modify a rendered file in place outside framx only as a last resort, then call `adopt` with a short description of what you changed (keeping the same dimensions and duration). Remember that a later render starts again from the timeline without that post-render change. `check_video` then reports frames the change dropped and overlay areas it made opaque where they were transparent.
