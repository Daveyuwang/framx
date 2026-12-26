# Editing from chat

Start with `edit_video` for known edits. Absolute paths, seconds and a new output. It probes, saves the edit, decodes the movie and returns pictures. Use `sidecars="none"` for MP4 alone or `"srt"` for subtitles too.

Both edit and multi-size delivery take `preview_times=[0,2]` for up to six output times. Set `dry_run=true` for a draft sheet without delivery. For optional tools see `framx tools`, then `framx call NAME --help`.

## One source or a previous MP4

Pass it as `video`. A saved file reopens its tracks, including what the user has changed in the app. If the reply lists changes the user has not saved yet, add `unsaved=true` to build on them. Use it for every follow-up instead of writing the timeline out again. Check `earlier_studio_edits` for changes made by hand in a previous version. If a full timeline would undo a saved change, use the latest MP4 and change only the requested fields.

| Task | Arguments |
| --- | --- |
| Trim a source | `cuts=[[2,5],[8,10]]` keeps these ranges. `remove=[[5,8]]` drops an interval. |
| Cut every um and uh | `remove="fillers"` finds those the transcript leaves out too and listens to each cut. Add `max_pause=0.5` for the dead air, or ranges as in `remove=["fillers",[5,8]]`. `dry_run=true` lists the cuts for the user first. English only. “Like” and “you know” stay. |
| Find words or pictures | Call `prepare_edit(video,query="…")` or `prepare_edit(video,mode="shots")` first. |
| Cut like another film | Read that film with `prepare_edit(film,mode="shots")`, then follow [its rhythm](directing.md#follow-a-film-the-user-likes). |
| One continuous speech excerpt | `quotes={from:"first words",through:"last words"}`. Omit either key to keep that end. A list selects separate quotes. |
| Captions | `captions=true` or `subtitles=[{start:0,end:2,text:"Hi"}]` in output time. They keep clear of text in the footage. `caption_style.position` turns that off and fixes every line, at 0.73 or less for phones. |
| Move a title with a shot | `add_text={text:"Now",position:"top-right",shot:"last"}`. Or use start and end. `order=[1,0]` swaps two shots. |
| Save a copy | Use just `video` and a new `output`. This reopens saved layers and can copy an unchanged MP4 byte for byte. Keep the returned name, since moving the file can separate it from its record. |
| Add layers | `overlays={"image":"/badge.png","box":[0.74,0.06,0.18,0.18],"fade":[0.4,0]}` or `audio={"source":"/track.wav","fade_out":1}`. These append to an existing edit. Add `mute=true` to hear only the new sound. |
| Change one line | `replace_text=["Old","New"]` for editable text. For a patch use `base`, `version` and `replace={"/video/0/out":4,"/fade_out":1,"/overlays/1":null}`. It adds fields, and `null` takes an item out. |
| Resize | `size="4:5",fit="auto"`. For several sizes use `deliver_versions(video,directory,sizes=["9:16","1:1"],sidecars="none")`. Auto fills the frame around people and keeps titles, slides and products whole. It is the default for a file without an edit, which it frames shot by shot. Titles, logos and name plates are placed anew at a readable size, so leave their boxes out. It can stack a chart and notes. Pad and blur preserve the original layout. |
| Compress | Add only `max_bytes`. Check actual bytes and detail. |
| Reverse or loop | `direction="reverse"` plays backward. `"pingpong"` goes forward then back once. Add `mute=true` for no audio stream or `retime_to=6` for six seconds total. Preserve source credits. |
| Change format | `codec="hevc"` or `"h264"`. `codec="copy"` keeps the original packets of a constant-rate H.264 MP4. Use it for a sound-only change, or to trim one range without quality loss, e.g. `cuts=[[2,8]]`. A range must start on a keyframe. If it does not, the reply names the nearest times. |
| Subtitle files | `subtitle_tracks=[{"source":"/en.srt","language":"en"}]` adds tracks viewers switch on. `subtitles="/en.srt"` draws the lines on the picture. Times are those of `video`. |
| Mute words or a moment | `mute=["big shot",[12.3,12.8]]` silences the words each time they are said, and those seconds of `video`. Picture, timing and music stay. Later cuts keep it. Undo with `replace={"/video/0/mute_at":null}`. |
| Blur faces or an area | `hide="faces"` blurs every face, also in later cuts, sizes and added shots. `hide=[{"box":[0.6,0.05,0.35,0.06],"start":3,"end":8}]` adds an area of the frame you see, in seconds of the video you give. Check it with `preview_times`. `[]` shows everything again. To move or remove one area use `replace` on `/video/0/hide`, in fractions of the recording's own picture and its seconds. Tell the user which shots had no face, and look at each moment `check` lists. The recording and exported projects still show the originals. |
| Set volume | `loudness=-16` targets LUFS. Use `false` to keep levels. |
| Shorten | `trim=[1,.3]` off the ends. `speed=2` doubles speed with pitch preserved. |
| Slow motion | `speed=0.5,smooth=true` draws the pictures that slowed footage lacks, so it moves in every frame. Look at fast movement in the result. `smooth=false` removes it. |

## Multiple inputs

Omit video. Use `timeline` for cuts and sound. To hear only the added music, mute each shot.

```json
{"size":"1280x720","fps":30,"loudness":false,
 "video":[{"source":"/a.mov","in":1,"out":4,"mute":true},{"source":"/b.mov","in":3,"out":5,"mute":true}],
 "audio":[{"source":"/music.wav","role":"music"}]}
```

- To cover part of a shot without changing the sound, add `overlays=[{source:"/b.mov",in:1,start:2,end:4,mute:true,box:[0,0,1,1]}]` to the timeline.
- For a slide beside a speaker use `panels={clips:[{image:"/slide.png"},{source:"/talk.mov",in:0,out:4}],sound:1}`. Two views stack in square or tall versions. Set `layout:"rows"` or `"columns"` to keep the arrangement fixed.
- For equal views use `panels={clips:[{source:"/a.mov",in:1,out:4},{source:"/b.mov",in:0,out:3}],sound:0}` instead of timeline. Later pass the movie and `panels={order:[1,0]}` to swap views or set `panel:0` in add_text to label the current first view.
- For an animated title, see [graphics](graphics.md). Use `\n` within a line for a hard break. Check `motion_layout` with `dry_run=true`. A saved title reflows when resized.

Check frames, timing, sound evidence and warnings. For unchanged media look for `same_audio_packets`, `same_srt` and `copied_frames`. Preserve sources and existing cuts. Link the delivered files. [Examples and recovery](headless.md) · [Timeline options](timelines.md)
