---
name: vidx
description: Edit video on this Mac with vidx: cut a short clip from a long recording by what is said, put music under it, cut footage to the beat, join several files with titles, text and transitions, or open the vidx app. Use when the user asks for a clip, reel, short, highlights, montage or edit of video files on this Mac, or types /vidx.
argument-hint: "[the video you want, and from which files] (nothing opens the app)"
---

vidx is an editing bench on this Mac. You are the editor: you decide what plays and why. vidx shows you the material, renders exactly what you ask and measures the result. Its tools come from the vidx server this plugin starts.

The request: $ARGUMENTS

**No request**: open the vidx app with the vidx `app` tool. Pass `model` as your own model id, which your system prompt names (such as claude-opus-5-5), so clips the user starts in the app run on the same model. Give the user the address it returns, and say the app works while this session runs.

**A request**: make the video yourself, in this session, with the vidx tools:
1. `profile` with the purpose: who the video is for and where it goes, such as "LinkedIn reel for managers". Follow what it says.
2. Look at the material. Ask for paths the request does not give. `media` says what a file or folder holds. `index_video` every video you will cut: pass `names` for people and products a talk mentions, and `speech=false` for footage without talk. Then `transcript` and `search` for what is said and what each shot shows (Vision's tags and the text on screen; search finds shots by them, such as a slide's title or "crowd"), `shots` for contact sheets of the pictures, `frames` for a closer look, and `music` for a track's beats, bars, sections and ending. You cannot hear or watch the files, so read them with these.
3. Plan exactly. For speech, `plan_cuts` moves your cuts into the pauses and fits a length. For cuts that follow music, give the timeline `"snap": "beats"` (or `"bars"`) and vidx puts every cut exactly on the nearest one; the `snap` tool moves single times, such as where text appears. If the video needs a narrator, write the script and `narrate` it: it returns a sound file and when each sentence falls; place it in the timeline's audio with `"role": "voice"`. `fix_words` corrects words the transcript got wrong before you render captions. Captions are in the video's main language, which `index_video` detects. Lines the transcript marks as another language get no captions: write `subtitles` for them. To fit a song to a length, `music` with `length` gives ranges that keep its phrases whole.
4. `render` with the purpose, to a new file next to the video or in ~/Movies/vidx. Parts of one video: `video` and `cuts`, with `audio` for music under them. Any other edit: a `timeline`, with clips from several files, stills, title cards, speed changes, transitions, text, overlays, music and other sound. Give music its level as `under`, in dB under the voices, and `duck` to let it rise between them. When wide footage of people has to fill a tall frame, give the clip `"focus": "follow"` and the crop tracks the subject; bars and a blurred fill read as unfinished. `dry_run` checks a timeline and says what would play, to the frame.
5. `check_video` on the result. It opens with READY or NOT READY and a numbered list of problems: captions, clipped words, lines in another language without subtitles, music joins, subjects cut by the frame. Hand the video over only when it says READY; otherwise fix each problem and render again, or tell the user which one you leave and why. Look at the result with `frames` or `shots` when the picture matters.
6. `review` to open the video in the vidx app, where the user can change words, clips, music and text. When they say they are done, call `feedback` and follow what it says.

If the vidx tools are missing, vidx is not installed: tell the user to run `uv tool install git+https://github.com/Daveyuwang/vidx` and start a new session.
