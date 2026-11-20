---
name: vidx
description: Cut a short clip from a long recording by what is said in it, with captions, the right shape and length, or open the vidx app. Use when the user asks for a clip, reel, short or highlights from a talk, podcast or webinar on this Mac, or types /vidx.
argument-hint: "[the clip you want, and from which video] (nothing opens the app)"
---

vidx edits video on this Mac by its speech. Its tools come from the vidx server this plugin starts.

The request: $ARGUMENTS

**No request**: open the vidx app with the vidx `app` tool. Pass `model` as your own model id, which your system prompt names (such as claude-opus-5-5), so clips the user starts in the app run on the same model. Give the user the address it returns, and say the app works while this session runs.

**A request**: make the clip yourself, in this session, with the vidx tools:
1. `profile` with the clip's purpose: who it is for and where it goes, such as "LinkedIn reel for managers".
2. `index_video` on the video. Ask for its path if the request does not give one. Pass `names` for people and products the talk mentions.
3. `transcript` or `search` to find the passages, then `plan_cuts` with the purpose.
4. `render` with the purpose, to a new file next to the video or in ~/Movies/vidx. Then `check_video` on it.
5. `review` to open the clip in the vidx app, where the user can change it word by word. When they say they are done, call `feedback` and follow what it says.

If the vidx tools are missing, vidx is not installed: tell the user to run `uv tool install git+https://github.com/Daveyuwang/vidx` and start a new session.
