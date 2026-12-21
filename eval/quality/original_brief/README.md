# Check a first cut against its original brief

[0.9.3 pilot](../../results/0.9.3/README.md) | [Pilot design](ridge.md) | [0.9.2 results](../../results/0.9.2/README.md) | [Grand Canyon design](canyon.md) | [Yellowstone design](protocol.md)

The [camera movement results](../../results/0.9.3/camera/README.md) cover the [agent edits](camera.md) and the [full-frame diagnostic](neutral.md). Run these commands from a full checkout with the framx environment active.

## Verify the numbers offline

These commands verify recorded file identities, reversed votes, delivery checks and costs without accessing footage or an agent.

```bash
python -m eval.quality.original_brief.score eval/results/0.9.3/camera
python -m eval.quality.original_brief.score eval/results/0.9.3/camera/neutral
python -m eval.quality.original_brief.score eval/results/0.9.3
python -m eval.quality.original_brief.score eval/results/0.9.2/canyon
python -m eval.quality.original_brief.recheck
python -m eval.quality.original_brief.score
python -m eval.quality.original_brief.archive
python -m unittest tests.test_original_brief_bench
```

A recount cannot verify what happened on a model provider's servers.

## Watch the delivered cuts

The first command downloads only the [Grand Canyon takes](https://www.nps.gov/grca/learn/photosmultimedia/b-roll_hd_index.htm) needed for proposed edits. It replays the archived decisions locally without calling a model. It stops if a checksum differs. Use the recorded version of framx and matching encoder and font versions.

```bash
out="$(mktemp -d)"
python -m eval.quality.original_brief.watch "$out/cuts" "$out/compare.html" --ridge --rebuild "$out/sources" --preview
open "$out/compare.html"
```

For the camera comparisons, replace `--ridge` with `--camera` or `--neutral` in both playback commands. Choose a fresh directory per study. The original file matches 0.9.2 for every pair in these two studies. After rebuilding, measure the full motion of each changed pair with the corresponding records.

```bash
records=eval/results/0.9.3/camera  # append /neutral for the full-frame diagnostic
python -m eval.quality.original_brief.movement "$out/cuts" --records "$records/records.json"
diff "$records/movement.json" "$out/cuts/movement.json"
```

To vote without labels, generate a separate page per viewer. Both movies play in sync with sound off. The page saves choices to a local file after every pair has a vote. No choices leave the browser automatically.

```bash
python -m eval.quality.original_brief.watch "$out/cuts" "$out/blind.html" --ridge
open "$out/blind.html"
# After saving a viewer's completed ballot
python -m eval.quality.tally /path/to/ballot.json
```

The tally checks the order and file identities and rejects duplicate seeds. Only changed cuts appear. Keep viewer votes separate from the model results. To play the 0.9.2 cuts that passed the title safeguard, replace `--ridge` with `--current` in both commands and choose a new work directory.

To replay the later title safeguard on all 36 first cuts, including unchanged ones, use a new directory. This downloads all sources if needed. Each model answer comes from the study. Any different proposed file fails the check.

```bash
python -m eval.quality.original_brief.films "$out/all" canyon "$out/sources" --download \
  --replay eval/results/0.9.2/canyon/records.json
python -m eval.quality.original_brief.recheck "$out/all"
```

For the 13 pairs from the original Grand Canyon test, use the [archived code and records at 8758e6a](https://github.com/Daveyuwang/framx/tree/8758e6a8ef1695afd6895bfa02652a2c2272d299) with `--canyon` in place of `--current`. The later safeguard leaves 12 pairs.

For the first study, use the [archived code at b3acbc9](https://github.com/Daveyuwang/framx/tree/b3acbc9842c44db5252e029b7d6c636506bf7192) in a separate checkout. Omit `--current` for its player. Use `test` for its split and a new work directory. Playback needs the same renderer and fonts as the original run.

## Run a fresh study

**These commands send sampled images and briefs to signed-in agents and use their quotas.** Use Python 3.12 on Apple silicon, the full repository with tag `v0.9.2`, Codex and Claude Code. Keep the study directory separate from your editing projects. The film builder downloads public footage and verifies the source files. Judge calibration needs the original `14-full.mp4` from the [0.9.0 motion study](../../results/0.9.0/README.md). Without `--assets` it attempts a local redraw and stops if it differs.

```bash
out="$(mktemp -d)"
split=ridge
study="$out/$split"
python -m eval.quality.original_brief.ballots "$study" "$split" --calibrate --assets /path/to/0.9.0/exports
python -m eval.quality.original_brief.films "$study" "$split" "$out/sources" --download
python -m eval.quality.original_brief.run "$study" "$split"
python -m eval.quality.original_brief.ballots "$study" "$split" --judge
python -m eval.quality.original_brief.delivery "$study" "$split"
python -m eval.quality.original_brief.score "$study" --save
```

Inspect `scores.json` alongside `records.json` and `delivery.json`. The last two commands above work offline. The pilot records a first-cut timeout as missing and continues. Repeating a command keeps completed answers.

Use `split=camera` for new agent edits. Use `split=neutral` for full-frame cuts with the archived start times in [neutral.json](neutral.json). A new author may choose different trims. Run each split in a separate directory.

For the earlier design, use the archived checkout described above with tag `v0.9.1` available and set `split=canyon`. For that study, run `python -m eval.quality.original_brief.repeat "$study"` after delivery replay to measure a repeated request in the same process. It restores each recorded vote once and fails if the identical repeat attempts to call the model.

For a separate check on the 12 archived three-shot edits, supply the original 36 motion graphics. This command uses the agents again. It verifies the original first-cut hashes and excludes all follow-up directions.

```bash
python -m eval.quality.original_brief.archive "$out/archive" --assets /path/to/0.9.0/exports --review --judge "$study/calibration.json"
```

The [development set](../../results/0.9.2/dev/README.md) used different takes. Its results stay separate from both checks.
