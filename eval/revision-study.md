# Local revision pilot

Protocol fixed against product commit `74b6f87` before scoring. Test a narrow question. Can an editor reject a revision that also changes something outside the request, and where should the reviewer look first?

## Offline comparison

Use seed 731. Take the first ten seconds of each of the three [development edits](showcase/README.md) and three fresh FFmpeg sources (moving test patterns and static bars with seeded noise). Scale all to 384 × 216 at 24 fps. Use lossless H.264 pictures and AAC stereo at 192 kb/s. Each source has three matched pairs of revisions. A clean revision and its faulty twin go through the same encoding path.

1. Add an early rectangular overlay. Its twin adds a late 3 dB gain for one second.
2. Add the same overlay. Its twin replaces a late frame.
3. Remove the first 1.25 s and preserve the retained mix. Its twin mutes 200 ms later in the retained section.

Place the faults at seeded random frames in the second half. Shuffle the 36 candidates under opaque IDs. Record labels separately before running any comparison. The harness passes only the deliveries and user rules to the comparator. The static trim tests whether a system will abstain when picture alignment is ambiguous.

Use full sequential playback as the time reference. The lightweight baseline samples pictures twice a second and compares stereo block RMS levels every half second. Give it the requested head offset. Flag picture differences above 32 on a reduced grayscale grid and level differences above 1 dB outside silence. Evaluate the same permitted interval. Run framx and remove each of the following individually.

- AAC corroboration, retaining raw 20 ms tests.
- Automatic trim alignment, comparing from time zero.
- The picture change window, retaining mix protection.
- Priority order, keeping the same excerpts in chronological order.

A localised hit needs a failed verdict and evidence on the right track within 0.5 s of the injected onset, with a reported interval no longer than two seconds. Report misses, clean failures and unknowns separately. Never count an unknown as a pass. Compare time to the first faulty frame at 1× on the same localised hits under both queue orders, using the candidate side. Charge a full watch for an unreachable event. This excludes decoding, seeking and human decision time. Report local processing separately. No tuning on the results.

## Codex decision pilot

Use one ephemeral, read-only Codex session per condition, GPT-6.3 Astra at xhigh. All three conditions receive the same anonymous small set of revision decisions from the development edits, plus the same shot menus for three short creative edits. No file access, tool calls, follow-up questions or outside judge. The only inputs are written briefs and local measurements. No footage or private paths are sent.

1. Sampled measurements only.
2. Add the framx comparison summary and verified local tool inventory, without shot examples.
3. Add one optional local example with a visual check per creative brief.

Request a final decision after self-review. Count correct accept/reject decisions, abstentions and unsafe approvals. Validate unique shot choices, duration and successful rendering with one common renderer. Preserve the outputs for viewing without arm labels. These tasks measure decisions given evidence. They do not measure independent end-to-end editing skill. A single run per condition cannot establish aesthetic preference, statistical significance or human review speed. Log blocked or malformed responses. Retry only a transport failure, once. No paid judge or model fallback.

## Replay

Read the [results and limitations](results/0.7.0/README.md). The report command uses the checked-in scores and does not launch Codex.

```sh
.venv/bin/python eval/revision_bench.py report eval/results/0.7.0
```

For a fresh run, first rebuild the three [showcase edits](showcase/README.md), then run the following from the repository root. Keep the trial outside Git. The supplementary pass changes the FFmpeg baseline to examine every frame. It was added after the main trial to test whether sparse sampling explained the difference. Omit it to run just the original protocol.

```sh
D=$(mktemp -d)
for step in prepare run supplement score report; do
  .venv/bin/python eval/revision_bench.py "$step" "$D" || break
done
```

The optional model test uses a signed-in Codex CLI and consumes quota. Inspect the generated local measurement tables before running it. The first command sends the written tasks and observations to the selected model. The second command uses only local files and renders anonymised silent assemblies under `showcase/milestone-2/pilot`. Keep the source files from the showcase build available.

```sh
.venv/bin/python eval/decision_pilot.py ask "$D"
.venv/bin/python eval/decision_pilot.py score "$D"
```
