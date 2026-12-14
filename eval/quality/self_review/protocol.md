# Can one visual revision improve a finished cut?

The unit is a six-second edit. We test two questions separately.

1. **Primary, same brief.** Can the editor improve its own first cut without a new instruction?
2. **Follow-up, new direction.** Can it adapt the same first cut to a second creative goal? This is a repeated use of each movie. Do not add these decisions to the first group as independent films.

## First cuts

[cases.json](cases.json) fixes twelve bilingual briefs, second directions, aspect ratios and 36 source takes before authorship. The material comes from the public [0.9.0 motion illustration archive](../../results/0.9.0/trial.json). It reuses subjects, with different treatments. None of the assembly briefs or first cuts were in that experiment. The development examples use a speaker and a screen demo outside these subjects. Exclude them from scores.

Give Codex GPT-6.3 Astra at xhigh a sheet of the source takes and just the first brief. It chooses the sequence, segment from each take, rhythm, framing and title placement and timing, without seeing the second direction. No inserted defects, selection of the best attempt or human revision. Each film gets an identical quiet stereo bed. Reject a malformed first cut and count it as missing for every condition. Protect duration, resolution, cadence and audio. Every review starts from the same first export.

## Comparisons

- **Original** is the unmodified first export, the ordinary delivery path.
- **Plain** gives the same model the same images, information, edit controls and schema. A general instruction asks for its best one-change critique, with permission to keep. One turn. A strong single-call comparator.
- **Focused** changes only the critique instruction. It asks for specific evidence of a missed goal and competing strengths. One turn.
- **Checked** reuses the exact Focused response and render. Local safeguards can stop a candidate. Otherwise, a fresh context gets a randomly ordered visual comparison at up to six matched times and the goal. It does not see the edit or its defense. Only a preference for the candidate without risk at a changed frame allows a proposal. There is no automatic save.

For both single-turn comparisons report raw changes and the subset that passes the same local safeguards. Keep every proposal attempt, including rejected candidates. Log parse, validation, rendering and infrastructure failures separately. No retries of completed answers, invalid replies or timeouts. Resume only infrastructure failures without an answer. Do not score a fallback as a creative win or tie. No film, title or schedule changes after seeing trial outcomes.

## Independent scoring

Review every distinct candidate against its own original using fresh Claude Opus 5.5 sessions at high effort. The ballot shows only the applicable goal and decoded pictures in presentation order, sampled four times per second at a half-step offset. It has no file names, change data, diagnosis, tool access, previous session or sound. Repeat in reverse order. Require agreement on the winner or an explicit tie in both orders. Conflicts are unresolved. A missing vote is missing. Report any single adverse vote as well. Reuse results for identical pairs within the same goal. Calibrate on a separate clear reveal with one early spoiler in both orders, plus an identical pair. Do not claim an advantage if calibration fails.

Measure actual CLI tokens, including cached input once, and elapsed time per condition. Attribute second-turn cost only when called. Include setup and rendering in measured review time. Exclude original authorship and independent scoring from the incremental review cost and report them separately. One review uses at most one private candidate and two model calls on a combined 90-second inference budget. Aim for median review below 30 seconds and 24,000 total CLI tokens. Ordinary edits should add no review calls, frame sheets or prompt tokens.

The primary contrast is Checked against Original at the original brief. Require improvement on more than half of the twelve briefs, a two-sided exact sign test below 0.05 on decisive pairs, no agreed losses and no added delivery failures to claim a primary advantage. Report the same counts on the follow-up without a second confirmatory claim. A positive comparison with Original alone does not establish that the review design beats Plain. Reused source themes, shared model lineage with the first cut, sparse samples, a single judge family and nonrandom briefs limit inference. No population-level no-loss claim follows from this study.

## Scope

This tests reframing, order, pacing and title treatment on short, editable timelines. It cannot establish general gains in taste, audio editing, original footage generation or viewer retention. A technical pass does not imply a creative gain. User acceptance remains a separate decision.
