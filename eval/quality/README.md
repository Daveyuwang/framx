# Reproduce the visual comparisons

[Results](../results/0.9.0/README.md) | [New shots](protocol.md) | [Controls and selection](addendum.md) | [Archived edits](archive.md)

Use a full checkout with the framx Python environment active. The replays below do not start an agent or call a generator.

| Command | What it measures |
| --- | --- |
| `python -m eval.quality.lookup --time` | Local retrieval with and without descriptive context. Add `--details` to see every expected and returned ID. |
| `python -m eval.quality.score` | Recount the Video Prompts comparisons, including deliveries and controls. |
| `python -m eval.quality.editorial` | Recount the earlier paired edits by individual render and by original brief. |

A replay checks consistency against the published records. It cannot authenticate a remote model, restore an unrecorded attempt or recover human judgments.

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

The [earlier benchmark](../runs/AGENTS.md#framx-040-against-030-and-the-bare-agent) used speech, screen captures, sports and generated material. The public archive contains decisions and fingerprints. The original video files and transcripts stay out of the repository.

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
