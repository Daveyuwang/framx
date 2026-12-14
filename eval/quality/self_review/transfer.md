# Additional checks after the first study

## Replay

A title move and a shot exchange triggered the same local rejection in both one-pass arms. The shot comparison was comparing different subjects at the same timestamp. A sparse second look also described a reordered action as missing. We added separate checks for lettering and reordered frames, while retaining the global clock, mix and minimum similarity requirements. A reordered pair with matching full-resolution frames gets a neutral explanation of that correspondence in the second look. We also removed unused tool descriptions from the review CLI.

Replay the 48 recorded first answers, re-render every candidate and require the original movie hashes. Reuse the second answers only where the prompt and picture hashes still match. Allow one new vote for each newly eligible or changed second look, at most four. Reuse the original independent ballots. This is a diagnostic on known cases. Do not replace the original study or use replay time to estimate latency.

## Portrait transfer

Can showing the exported picture improve an automatic portrait conversion? This separate, exploratory comparison uses existing motion illustrations, without a new note or an inserted error. It tests adaptation to a new frame, not a claim about general storytelling. Keep the original study's primary endpoint.

From the 0.9.0 archive take the successful exports for briefs 01 to 12 that were absent from the first study's 36 sources. Sort their names, shuffle with seed 9015, then take the first ten for the available call budget. Reuse the original bilingual briefs. Make one 540 by 960, 24 fps, six-second cut with the default framx framing and the shared stereo bed. Do not specify a crop, ideal answer, title, defect or desired framing change. Use the whole take and its first render. No new direction after the render.

Run Plain and Focused in random order, with the same model, effort, frames and available controls. Apply local checks to both. Apply the blind second look to Focused after the local checks. Use the same calibrated judge and reversed order as in the [original study](protocol.md) for all distinct new exports vs their original. Count keeps separately. Report losses, conflicts and technical failures as well as wins, and the total time and tokens for each arm. Keep every result. Do not pool with the previous questions or claim victory over Plain from separate counts against the original. At most 70 additional calls, plus the four allowed replay looks.
