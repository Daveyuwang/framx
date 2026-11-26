# Review a clip in the app

The app shows a rendered clip as passages of words. The user takes a passage out, renders again to the same file, and sees what changed and what it cost. An agent later reads the same change with `feedback`.

## Sub-features

- `review-open` shows the clip's passages, each with a `Remove` button.
- `review-save` renders the changed clip to the same file.
- `review-log` lists the change under `What changed` with an edit cost, and `vidx feedback` reports it.

## How to get to it (user POV)

- Open the app, then a clip on the home page (`#/clip/<id>`).
- Run `vidx review <clip.mp4>` in a terminal.
- An agent calls the MCP tool `review` after a render.

## Driving it with a browser tool and vv

Preconditions: `vv doctor` passes, and [clip](clip.md) rendered `$D/clips/clip.mp4` with two passages. Set `E=$D/evidence/review; mkdir -p $E`.

- **Open.** Open the address `vv up` prints, then `#/clip/<id>` with the id from `vv api home` (`clips[0].id`). Two buttons named `Remove` and one named `Save and render` appear.
- **Edit.** Click the second `Remove`. Its name becomes `Restore`.
- **Save.** Find `Save and render` again and click it. After about 5 s a heading `What changed` appears, with two `dropped "…"` lines and `Edit cost 12`. Take a screenshot into `$E`.
- **Second view.** `vv x feedback $D/clips/clip.mp4 | tee $E/feedback.txt` starts `review e1 of clip.mp4` and lists the same two dropped sentences. `vv x media $D/clips/clip.mp4 | tee $E/media.txt` says about `4.70 s`, down from 9.53 s.

## Gotchas

- Open the full address with `?k=` once: it sets a cookie. A bare `http://127.0.0.1:PORT/` answers 403.
- The page redraws after each change, so a handle found before a click is stale. Find `Save and render` again after `Remove`.
- `feedback` shows a review once. A second call says `no new review`, so capture the first.
- Removing the only passage fails with "keep at least one clip".
