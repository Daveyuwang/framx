# Check a first cut against its original brief

[Results](../../results/0.9.2/README.md) | [Study design](protocol.md) | [36 requests](test.json) | [Footage and checksums](sources.json)

Run these commands from a full checkout with the framx environment active. Choose the shortest check that answers your question.

## Verify the numbers offline

No footage or agent is needed. The first command checks the original files' recorded identities, the two orders of each visual comparison, the decisions, delivery checks and cost totals. The second checks the separate run on 12 cuts from 0.9.1.

```bash
python -m eval.quality.original_brief.score
python -m eval.quality.original_brief.archive
python -m unittest tests.test_original_brief_bench
```

A recount cannot verify what happened on a model provider's servers.

## Watch the delivered cuts

The first command downloads only the [Yellowstone takes](https://www.nps.gov/yell/learn/photosmultimedia/videolibrary.htm) needed for proposed edits. It replays the archived decisions locally without calling a model. It stops if a checksum differs. Use the recorded version of framx and matching encoder and font versions.

```bash
out="$(mktemp -d)"
python -m eval.quality.original_brief.watch "$out/cuts" "$out/compare.html" --rebuild "$out/sources" --preview
open "$out/compare.html"
```

To vote without labels, generate a separate page per viewer. Both movies play in sync with sound off. The page saves choices to a local file after every pair has a vote. No choices leave the browser automatically.

```bash
python -m eval.quality.original_brief.watch "$out/cuts" "$out/blind.html"
open "$out/blind.html"
# After saving a viewer's completed ballot
python -m eval.quality.tally /path/to/ballot.json
```

The tally checks the order and file identities and rejects duplicate seeds. Only changed cuts appear. Keep viewer votes separate from the model results.

## Run a fresh study

**These commands send sampled images and briefs to signed-in agents and use their quotas.** Use Python 3.12 on Apple silicon, the full repository with tag `v0.9.1`, Codex and Claude Code. Keep the study directory separate from your editing projects. The film builder downloads public footage and verifies the source files. Judge calibration needs the original `14-full.mp4` from the [0.9.0 motion study](../../results/0.9.0/README.md). Without `--assets` it attempts a local redraw and stops if it differs.

```bash
out="$(mktemp -d)"
study="$out/test"
python -m eval.quality.original_brief.films "$study" test "$out/sources" --download
python -m eval.quality.original_brief.ballots "$study" test --calibrate --assets /path/to/0.9.0/exports
python -m eval.quality.original_brief.run "$study" test
python -m eval.quality.original_brief.ballots "$study" test --judge
python -m eval.quality.original_brief.delivery "$study" test
python -m eval.quality.original_brief.score "$study" --save
```

Inspect `scores.json` alongside `records.json` and `delivery.json`. The last two commands above work offline. To measure a repeated request in the same process, run `python -m eval.quality.original_brief.repeat "$study"` after delivery replay. It restores each recorded vote once and fails if the identical repeat attempts to call the model.

For a separate check on the 12 archived three-shot edits, supply the original 36 motion graphics. This command uses the agents again. It verifies the original first-cut hashes and excludes all follow-up directions.

```bash
python -m eval.quality.original_brief.archive "$out/archive" --assets /path/to/0.9.0/exports --review --judge "$study/calibration.json"
```

The [development set](../../results/0.9.2/dev/README.md) used different takes. Its results stay separate from both checks.
