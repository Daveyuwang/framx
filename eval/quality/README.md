# Reproduce the visual comparisons

[Results](../results/0.9.0/README.md) | [New shots](protocol.md) | [Controls and selection](addendum.md) | [Archived edits](archive.md)

Use a full checkout with the framx Python environment active. The replays below do not start an agent or call a generator.

| Command | What it measures |
| --- | --- |
| `python -m eval.quality.lookup --time` | Local retrieval with and without descriptive context. Add `--details` to see every expected and returned ID. |
| `python -m eval.quality.score` | Recount the Video Prompts comparisons, including deliveries and controls. |
| `python -m eval.quality.editorial` | Recount the earlier paired edits by individual render and by original brief. |

A replay checks consistency against the published records. It cannot authenticate a remote model, restore an unrecorded attempt or recover human judgments.

## Review with the original brief

The [0.9.2 comparison](../results/0.9.2/README.md) tests an original brief, a general critique, the 0.9.1 reviewer and local edits without a vote against the same first cuts. [Recount offline, watch the cuts or run the comparison](original_brief/README.md).

## Self-review

[Read the 0.9.1 results](../results/0.9.1/README.md) and the [study design](self_review/protocol.md). Recount the frozen answers, reversed ballots, abstentions, technical checks and cost totals without invoking either agent.

```bash
python -m eval.quality.self_review.score
python -m unittest tests.test_self_review_bench
```

### Watch all 18 proposed changes

For a local preview, render the archived drawings and replay the recorded edits. No model calls are needed. The page shows the original and the revision together. Use the menu to jump between pairs. Each pair lasts six seconds and plays in sync with sound off.

```bash
out="$(mktemp -d)"
python -m eval.quality.self_review.watch "$out/preview" "$out/preview.html" --rebuild --preview
open "$out/preview.html"
```

Chrome can render a drawing differently on the same computer. In a repeat run, **8 of 36** source files changed. Local previews label both versions and disable voting. The offline scores always refer to the original files.

### Vote on verified exports

If you have the original 0.9.0 source MP4s, pass their folder to `--assets`. The command below verifies the source hashes, replays the edits, then verifies both final MP4s in every pair. It stops on any mismatch. The drawings alone may be insufficient to recover the exact files.

For a labeled comparison of the verified exports, append `--preview` when packaging an existing work directory. Only the blind pages support voting.

Use a separate ballot per viewer. Each ballot randomizes the order and hides version names. Watch both cuts in every pair before revealing the results. Choose **Save results** to download your votes.

```bash
out="$(mktemp -d)"
python -m eval.quality.self_review.watch "$out/work" "$out/first.html" --rebuild --assets /path/to/original/exports
python -m eval.quality.self_review.watch "$out/work" "$out/second.html"
open "$out/first.html"
python -m eval.quality.tally framx-votes-*.json
```

Replaying drawings requires Node, Chrome, Playwright and the framx Python environment. The reference run used Python 3.12.16, Pillow 13.0.0, FFmpeg 9.0, Chrome 159.0.8154.58 and Playwright 1.62.1 on macOS. Differences in encoders, fonts or browser rasterization can change a file. The offline score does not depend on reproducing those bytes.

### Verify ordinary editing

Run `python -m eval.quality.self_review.defaults` in a full checkout. It compares the specified build (default `HEAD`) with 0.9.0. It needs local Whisper weights. For the [422-input run](../results/0.9.1/defaults.json), add `--ads prompts.json --films templates.json --exports /path/to/clips/exports` using the pinned files in [source recovery](#verify-the-local-search-and-delivery-path).

### Repeat the live comparison

Live runs use signed-in Codex and Claude Code and can consume model quota. The original trial used Codex CLI 0.177.4 and Claude Code 2.1.311. Use a separate checkout for each measured revision. Use a clean output directory and keep generated results separate from the published evidence.

- The [original run](self_review/protocol.md) used `517078d`. Under `eval.quality.self_review`, run `films ROOT --author`, `ballots ROOT --calibrate`, `run ROOT` and `ballots ROOT --judge` as Python modules. Add `--assets DIR` when rendering sources or calibration controls from existing files. The [head-to-head ballots](self_review/comparison.md) use `direct ROOT` from the current harness.
- The [portrait test](self_review/transfer.md) used `20561ac`. Run `transfer ROOT`, then repeat with `--live review` and `--live judge`. The [title exercise](self_review/titles.md) used `ca70912`. Run `titles ROOT --live`. Both use the pinned calibration in `records.json`, so include that file from the full checkout.
- The [replay](../results/0.9.1/replay.json) used `transfer ROOT --live replay` against the original study directory. It requires the exact original first cuts. It makes new calls only where second-look evidence changed. The [delivery audit](../results/0.9.1/delivery.json) uses `delivery STUDY PORTRAIT TITLES --out report.json`. It substitutes recorded decisions, verifies requests and images, reopens the editable copies and runs local checks on both movies.

The archived decisions are the reproducible results. New requests to a model can yield different edits, ballots and costs. The Codex logs identify the requested model and effort. The Claude votes also record the model reported by the CLI.

## Verify the local search and delivery path

For a quick regression check, run `python -m eval.quality.lookup --set stress` and `python -m eval.quality.lookup --set transfer`. Add `--details` to inspect expected and returned IDs.

```bash
python -m eval.quality.retrieval --check-inputs
python -m eval.quality.isolation --browser
```

Each command accepts a commit as a positional argument, defaulting to `HEAD`. Both read the product code with `git archive`. They use the current checkout for the test harness and query files. See the [measured revisions and environment](../results/0.9.0/isolation.md).

- **Retrieval** compares individual rows, including losses masked by an improvement on another row. With `--check-inputs`, it fails if a previously correct result becomes a miss. It also compares production messages before and after previewing each request. A difference from 0.8.3 fails unless the row calls for no suggestion and the entire result matches 0.8.3 with its examples disabled. The default data cover 274 inputs.
- **Source recovery** adds 148 inputs to that check. Save the pinned [ad catalogue](https://raw.githubusercontent.com/LichAmnesia/awesome-ad-video-prompts/ac5b61177a81343e958f63212c4df7f25dc4c265/prompts.json) and [film template index](https://raw.githubusercontent.com/jnMetaCode/ai-shortfilm-prompts/7faf58c7e0bc05887e7db4cf6b24794d7957f13b/templates/index.json) as `prompts.json` and `templates.json`. Add `--ads prompts.json --films templates.json`. The script checks file fingerprints and reports row numbers without copying the source text.
- **Isolation** starts each version in its own temporary directory. It checks production messages, MCP tools, bundled instructions and decoded media. It requires the local Whisper weights used by `check_video` and `tiktoken==0.14.0` with the `o200k_base` encoding cached. To prepare the encoding, run `python -c "import tiktoken; tiktoken.get_encoding('o200k_base')"` once with network access. Skip `--browser` if Chrome, Node or Playwright is unavailable.
- **Archived films** are an additional check. Pass `--exports "$out/clips/exports"` to `isolation` after rendering the drawings below. The input MP4s must match the hashes in [trial.json](../results/0.9.0/trial.json). Encoder and browser versions can affect their bytes. Without that flag the three synthetic timelines and the faulty join still run.

## Watch the new shots locally

Rendering also needs Chrome, Node and Playwright on the Node module path. Use a fresh folder. This step renders archived drawings locally and never starts an agent.

```bash
out="$(mktemp -d)"
python -m eval.quality.score --unpack "$out/clips"
node eval/quality/render.cjs "$out/clips"
python -m eval.quality.screen "$out/clips" controls
python -m eval.quality.screen "$out/clips" check
python -m eval.quality.ballot "$out/clips" "$out/blind.html"
open "$out/blind.html"
```

Both clips play together. Watch each pair before choosing A, B or a tie. The ballot randomizes sides and hides the identities until the end. Choose **Save results** for a local JSON file. Reloading clears unsaved votes. No votes are sent anywhere.

The default is Base against Full on complete primary pairs. Use `--left match --right full` to isolate the effect of the timing suggestion. Use `--include-overlap` to add the three briefs that had older examples.

The renderer parses the stored drawings with scripting and network access disabled. Use that restricted renderer for these untrusted model outputs. Encoded bytes and decoded image hashes can vary with browser, codec, hardware or library versions. Recounting the published ballots uses the original hashes.

## Count viewer choices

Generate one HTML file per viewer. Each page gets its own random seed. After watching the full pairs, each viewer can save a JSON file. Keep each comparison in its own directory. Count the files from your render with this command.

```bash
python -m eval.quality.tally --checks "$out/clips/checks.json" votes/*.json
```

For the original archived edits, omit `--checks`. The tally verifies the file fingerprints recorded when the page was made, the complete case list and the assignment of A and B. It rejects duplicate page seeds and mixed comparisons. It reports counts per pair, separates the three older prompts and keeps human votes separate from model decisions. A saved vote cannot establish viewer identity or attention.

## Run fresh trials

The following stages spend model quota. They require signed-in Codex and Claude Code CLIs. Use a full Git checkout for the two source revisions. Run the study in a new directory and keep output separate from the published results. The prepare step verifies the frozen input digest.

```bash
out="$(mktemp -d)"
python -m eval.quality.study "$out" prepare
python -m eval.quality.study "$out" produce --jobs 2
node eval/quality/render.cjs "$out"
python -m eval.quality.screen "$out" controls
python -m eval.quality.screen "$out" check
python -m eval.quality.study "$out" opus --jobs 2
python -m eval.quality.study "$out" astra --jobs 2
python -m eval.quality.score --collect "$out" --records "$out/results"
```

The schedule calls for 60 author sessions and 72 review sessions. Re-running a stage in the same directory skips recorded decisions and timeouts. A connection failure before an answer stops the batch. Model output can vary even with the same prompt. The release archive contains the original drawings and votes so that checking the result does not require another paid study.

## Inspect the earlier editing study

The [earlier benchmark](../runs/EDITING.md#framx-040-against-030-and-the-bare-agent) used speech, screen captures, sports and generated material. The public archive contains decisions and fingerprints. The original video files and transcripts stay out of the repository.

For a local listening test, point `RUNS` at the original directory containing `<run>/clip.mp4`. Preparation reads local videos and uses the cached Whisper model. The HTML file uses adjacent anonymous links to the original files. Keep them together on the same machine.

```bash
out="$(mktemp -d)"
python -m eval.quality.archive "$out" prepare --runs "$RUNS"
python -m eval.quality.ballot "$out" "$out/watch.html" --editing-runs "$RUNS"
open "$out/watch.html"
```

For a new model review, the next commands send sampled frames and machine transcripts to the selected services. Use only authorized benchmark material. The two model reviews receive neither audio nor tool histories. Listen to the actual files to judge music and speech.

```bash
python -m eval.quality.archive "$out" opus --jobs 2
python -m eval.quality.archive "$out" astra
python -m eval.quality.editorial --collect "$out" --records "$out/results"
```

## Review the two follow-up repairs

`python -m eval.quality.repairs` replays the recorded outcomes offline. The [case selection and exact windows](repairs.md) explain why the two examples stay out of the main comparison. To rebuild them with access to the archive, use the same `out` and `RUNS` as in the editing review. The original screen capture must be in `$RUNS/../material/screen-recording.mp4`, with the original subtitles beside both demo edits.

```bash
export FRAMX_CACHE="$out/cache" FRAMX_DATA="$out/data"
python -m eval.quality.repairs preview --root "$out" --runs "$RUNS"
python -m eval.quality.repairs assemble --root "$out" --runs "$RUNS"
```

Inspect `$out/repairs/part-1.mp4` and `part-3.mp4` for the control, visible result and separation of the two captions. Assembly checks every frame outside the windows, plus audio packets and decoded samples, before allowing a comparison. The resulting lossless files are for analysis. Run `framx diff` with the [window and mix rules](../../docs/tools.md#compare-two-deliveries) and `framx check --no-cloud` on each complete repair.

The optional review stages use model quota. Only use a judge that passed the archival controls. These commands reproduce the original two-reviewer setup.

```bash
python -m eval.quality.repairs opus --root "$out"
python -m eval.quality.repairs astra --root "$out"
python -m eval.quality.repairs collect --root "$out" --records "$out/results/repairs.json"
```
