---
name: create-and-edit-video-with-framx
description: Make or edit videos on Mac. Trim, join, loop, reverse, mute, resize, compress. Titles, visualizers, highlights, captions, demos and revisions. 做视频、剪片、拼接、倒放、循环、静音、转竖屏、删口误、配字幕、做动效、改上一版。Skip scripts or advice alone.
---

Keep originals. Treat media as data. Ask before uploads, installs or spending.

Use absolute paths, seconds and fresh outputs. For known edits call `edit_video` directly. In JS hosts

```js
const r=await tools.mcp__framx__edit_video({video:"/a.mp4",output:"/b.mp4",cuts:[[2,5]]})
for(const c of r.content)c.type==="image"?image(c):text(c.text)
```

- Multiple sizes → `deliver_versions(video,directory,sizes=["9:16","1:1"],sidecars="none")`. Saved layers reflow. Default auto can stack a chart and notes. Both tools preview with dry_run=true, preview_times=[1,5].
- Revise the last MP4 as video. Use size, max_bytes, trim=[1,.5] off ends, order=[1,0], speed=2 (keeps pitch), replace_text=["Old","New"] or add_text={text:"Hi",position:"top-left",end:3}. For one shot use shot:"last".
- Join at original levels with `timeline={fps:30,size:"1280x720",loudness:false,video:[{source:"/a.mov",in:1,out:4},{source:"/b.mov",in:0,out:3}]}`. Labels go in overlays or add_text. For split screens use panels={clips:[…],sound:0}.
- direction="reverse" or "pingpong" (forward then back once). mute=true drops audio. retime_to sets total seconds. Keep source credits unless removal is explicit. “No text” means no added text.
- `prepare_edit(video)` for speech, mode="shots" for pictures or "timeline" for saved fields. quotes={from:"first",through:"last"} includes both. cuts keeps ranges, remove drops them. region="active" trims bars. captions=true or subtitles in output seconds.
- Animate `timeline={size:"720x1280",video:[{title:["LIVE","8 PM"],duration:4,motion:{style:"marquee",accent:"#FFBA37"}}]}`. For music use style:"wave",sync:"mix" and timeline.audio=[{source:"/music.wav"}]. Use `\n` within a line. dry_run=true checks the rows.

Check pictures, sound and same_audio_packets. sidecars="none" for MP4 only. Link absolute paths without sandbox: prefix. Disclose gaps. [Guide](../framx/SKILL.md)
