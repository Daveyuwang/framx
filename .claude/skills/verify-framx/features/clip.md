# Cut a clip from a talk

framx transcribes a talk with word timing, finds sentences by keyword, moves cuts into the pauses, renders them with burned-in captions and says whether the result is ready to hand over.

## Sub-features

- `clip-index` transcribes the video and finds its shots.
- `clip-search` finds sentences by keyword, with their times.
- `clip-plan` snaps cuts to whole sentences and quiet points.
- `clip-render` writes the clip and an `.srt` next to it.
- `clip-check` opens with `READY` or `NOT READY` and lists the problems.

## How to get to it (user POV)

- Run `framx index`, `search`, `plan`, `render` and `check` in a terminal.
- An agent calls the MCP tools `index_video`, `search`, `plan_cuts`, `render` and `check_video`. [agent-run](agent-run.md) drives this entry.

## Driving it with vv x

Preconditions: `vv doctor` passes. Set `T=$D/sample/talk.mp4; E=$D/evidence/clip; mkdir -p $E`.

- **Index.** `vv x index $T`. It prints `13 sentences` and `cloud check off: everything stayed on this Mac`.
- **Search.** `vv x search $T meetings --context 1`. Two hits, each followed by a `+1` line. Note each hit's start and its `+1` line's end.
- **Plan.** `CUTS="$(vv x plan $T '[[7,11.3],[14.4,18.9]]' | tee $E/plan.txt | sed -n 's/^cuts: //p')"`, with the times you noted. `plan.txt` lists two passages and ends `problems: none`.
- **Render.** `vv x render $T "$CUTS" $D/clips/clip.mp4 | tee $E/render.txt`. The first line says `2 clips` and `caption lines burned in`.
- **Check.** `vv x check $D/clips/clip.mp4 | tee $E/check.txt`. The first line is `READY: no problems found`.
- **Proof.** `vv x frames $D/clips/clip.mp4 2 --out $E; cp $D/clips/clip.mp4 $D/clips/clip.srt $E/`. The frame shows the caption that `clip.srt` has at 2 s.

## Gotchas

- Render the cuts `plan` printed, not the times you typed. Raw sentence times clip the last word, and `check` then says `NOT READY`.
- Times shift a little with the Mac's voice. Take them from `search`, not from this file.
- `render` refuses to replace a file it did not render, so render into `$D/clips/`, never into `evidence/`.
- Progress goes to stderr; `tee` keeps only the report.
