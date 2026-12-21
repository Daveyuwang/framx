# Reproducing the three-turn comparison

The [decision rule](protocol.md), prompts and test inputs were frozen before the first primary run. Four [additional briefs](holdout.md) were frozen after two development rounds. Three [follow-up briefs](additional.md) were specified after the fourth primary round. The [three combinations](mixed.md) were written after freezing the build for rounds nine and ten. The [three requests without filenames](casual.md) followed on the build tested in rounds 13 and 14. Each public JSON file contains a wheel hash and the actual order for each pair. The wheel filename alone cannot distinguish these builds.

## Compare the results offline

Build a local Chinese-language report from the records in this repository. Choose a new folder. Open its `index.html` directly. Switch between elapsed time, input, output, cached and uncached tokens in the chart. The links beneath the summary compare other runs built from the same wheel. Select a case to read the three requests, notes and measurements. No network connection or Codex session is needed.

```sh
python -m eval.codex_rounds.viewer eval/runs/chat-review
```

For an offline screening, include the matching movies and subtitles. The public records contain checks and captions. The trial recordings stay on the evaluation machine. Use a separate movie directory with `<first 18 SHA-256 characters>/movie.mp4` and a sibling `movie.srt` where applicable. Each film is copied to the new folder and checked by its full digest.

```sh
python -m eval.codex_rounds.viewer eval/runs/screening eval/codex_rounds/results/round-4.json --movies "$MOVIES"
```

Use 盲看 to hide identities and reviewer notes. You can change the audible side, jump to a cue and choose either cut, both or neither. The results view (逐轮数据) lets you save your choices before closing or refreshing the page. These personal choices have no effect on the predeclared grades.

## Recompute published results

From the repository root with Python 3.12, run these commands offline.

```sh
python -m eval.codex_rounds.score eval/codex_rounds/results/*.json
python -m eval.codex_rounds.score --orders eval/codex_rounds/results/round-8.json eval/codex_rounds/results/confirm.json
python -m eval.codex_rounds.score --orders eval/codex_rounds/results/round-13.json eval/codex_rounds/results/round-14.json
python -m eval.codex_rounds.score --orders eval/codex_rounds/results/round-15.json eval/codex_rounds/results/round-16.json
python -m eval.codex_rounds.score --orders eval/codex_rounds/results/round-17.json eval/codex_rounds/results/round-18.json
python -m eval.codex_rounds.turns eval/codex_rounds/results/*.json > turns.csv
python -m eval.codex_rounds.turns --handoff eval/codex_rounds/lineage.json eval/codex_rounds/results/*.json
python -m eval.codex_rounds.dialogue eval/codex_rounds/results/*.json
python -m unittest tests.test_codex_rounds
python -m eval.codex_rounds.run schedule primary
python -m eval.codex_rounds.run schedule holdout
python -m eval.codex_rounds.run schedule recheck
python -m eval.codex_rounds.run schedule additional
python -m eval.codex_rounds.run schedule repeat
python -m eval.codex_rounds.run schedule reverse
python -m eval.codex_rounds.run schedule follow
python -m eval.codex_rounds.run schedule checked
python -m eval.codex_rounds.run schedule mixed
python -m eval.codex_rounds.run schedule remixed
python -m eval.codex_rounds.run schedule casual
python -m eval.codex_rounds.run schedule casual-recheck
```

The [candidate checks](release.md) run the schedules `reverse`, `primary`, `follow` and `checked` in that order. The last two schedules reuse the earlier prompts in the opposite starting order. The [mixed tasks](mixed.md) then use the same build on three new combinations of these sources. Use the ride timing file for both Mandarin cases.

For the [handoff tests](handoff.md) the five schedules are `reverse`, `primary`, `remixed`, `additional` and `recheck`, in that order on one new wheel. In the viewer, use **逐轮数据 → 按任务对照** to see the first edit, either revision or the sum of both revisions for each pair. Click a task to inspect the corresponding request. For a combined row the link opens the first request in that group.

For [rounds 13 and 14](chat.md), use `reverse`, `primary` and then `casual`. The [last three conversations](casual.md) never specify a filename. Preserve each workspace between messages and identify new visible MP4s by comparing file snapshots. Use the same Mandarin timing file for meetup. For loop, compare the center picture in both directions with the selected two seconds at 30 Hz. Report endpoint offsets, timing error and symmetry separately from the visual inspection. Starting after the transfers block, the sound check retries near-silent or numerically inconsistent matches using double precision. Earlier JSON reports keep the original readings.

The [rechecks after adding playback direction](recovery.md) use `casual-recheck`, `casual`, `reverse` and `primary`. Keep each pair’s order and wheel identity. Reuse the same unlabelled inputs, prompts and grading rules.

The [packaged editor check](last-check.md) uses `casual-recheck`, `primary` and `reverse`. The loop, the voice edit and the waiting screen remain separate from the six-case comparisons. For a silent loop check for the absence of a sound stream as well as silence. Record any visible change to credits independently.

The `--orders` check requires the same wheel and two different primary runs in opposite orders. Its `both_pass` field requires each run to pass separately. `lower_both` lists only tasks delivered in all twelve turns across both runs and arms. A listed metric was strictly lower in each run for that stage. Change the paths to examine other paired rounds.

The first command checks internal consistency, objective delivery gates, totals, task ratios and the decision. It cannot verify a human observation or re-create an original CLI event from a summary. The CSV lists every measured request, which arm ran first, timing, invocation counts, tokens, integrity checks and whether the movie still has an editable record. For revisions that should keep the full mix, `keep_soundtrack` is true. The `same_encoded_audio` flag compares the first audio stream’s packet payloads to the preceding movie. An empty cell indicates no such comparison or missing evidence. A two-size request requires both files. Re-encoding may change the bytes with no audible difference. These fields help inspect preservation and never affect the grade.

The handoff command counts distinct requests at each stage. It separates tool use, invoking an exporter, retaining all records, and delivering all files with original tracks. `direct_all_three` requires the last condition on all three requests. The dialogue command compares the Mandarin captions with the script. It uses the [utterance lengths](utterances.json) of this recording and the audio offsets in each report. If regenerating the narration, use the lengths from the new reference instead. The schedule command prints the order without running a model. Use `reverse` to swap the arm that starts each pair, or `repeat` to schedule five independent field pairs.

## Recreate the media

Use the original MP4 downloads from USGS. The source pages identify the rights and contributors. Store inputs outside both projects. [inputs.sha256](inputs.sha256) lists the exact cuts used here. If the agency replaces a download, record the difference. For each matched pair, use identical bytes.

| Local name | Source and preparation |
| --- | --- |
| Park.mp4 | [Yellowstone Volcano Update, February 2024](https://www.usgs.gov/media/videos/whisper-or-roar-no-more-secrets-yellowstone-volcano-update-feb-2024). Extract from 43 s as below. |
| Coast.mp4 | [Sea Otter B-Roll](https://www.usgs.gov/media/videos/sea-otter-b-roll). Original. |
| Day.mp4 | [Kīlauea episode 43](https://www.usgs.gov/media/videos/march-10-2026-video-kilauea-episode-43-lava-fountaining). Original. |
| Night.mp4 | [Fissure 8](https://www.usgs.gov/media/videos/kilauea-volcano-fissure-8-lava-fountaining). Original. |
| Ride.mp4 | [Original Mandarin dialogue and generated footage](ride.py). The reference contains separate speech timings, which the agents never receive. |
| Snow.mp4 | [Maine Cooperative Snow Survey](https://www.usgs.gov/media/videos/maine-cooperative-snow-survey). Extract from 12 s as below. |
| Update.mp4 | Same Yellowstone source as Park.mp4. Extract a later section starting at 249 s. |
| Signal.wav | [Original synthesized stereo track](radio_sound.py) generated locally. |
| Aerial.mp4 | [California Coastal Surveys](https://www.usgs.gov/media/videos/california-coastal-surveys-b-roll-aerial-footage). Original. |

With the two originals saved as geyser.mp4 and snow-original.mp4 and the other four files already in sources, use the following commands on a Mac.

```sh
ffmpeg -nostdin -loglevel error -n -ss 43 -i geyser.mp4 -t 92 -vf scale=1280:720 \
  -c:v libx264 -preset veryfast -crf 18 -pix_fmt yuv420p -c:a aac -b:a 160k sources/Park.mp4
ffmpeg -nostdin -loglevel error -n -ss 12 -i snow-original.mp4 -t 88 -vf scale=960:540 \
  -c:v libx264 -crf 18 -preset veryfast -c:a aac -b:a 160k sources/Snow.mp4
ffmpeg -nostdin -loglevel error -n -ss 249 -i geyser.mp4 -t 51 -vf scale=1280:720 \
  -c:v libx264 -preset veryfast -crf 18 -pix_fmt yuv420p -c:a aac -b:a 160k sources/Update.mp4
python -m eval.codex_rounds.radio_sound sources/Signal.wav
python -m eval.codex_rounds.ride sources/Ride.mp4 ride.json
```

The SHA-256 of geyser.mp4 was `2ed3d127803e6998ad8a6d78f89fabcf5ea5e1d48625ce1426422ad11f0d23c6`. The original Maine file was `5671e1996d3906a1e18043d6ef3a8824fdd1d0ba122b5c23c2616c89a6b52b69`. Voice versions and encoder builds can change the bytes of generated footage.

## Prepare two equivalent environments

The measurements used an Apple M5, macOS 26.6.2, Codex CLI 0.179.0-alpha.5.1, gpt-6.3-astra at medium reasoning effort and a signed-in subscription. Both arms had FFmpeg 9.0, FFprobe n4.4.1, Python 3.12.16, NumPy 2.5.5, Pillow 13.0.0, OpenCV 5.1.0.95, MLX 0.33.0 and mlx-whisper 0.4.3. Both had local weights for mlx-community/whisper-large-v3-turbo. The same `whisper` and `mlx_whisper` shims invoked the MLX CLI with this default model and normalized underscores in option names. MLX inference ran on the Mac. Only the treatment could use framx.

1. Use disposable, independently authenticated Codex environments. Give each a new project, a fresh home at `$BASE/home` and `CODEX_HOME=$HOME/.codex`. Do not reuse a personal Codex home. Keep settings, keys, unrelated files, the repository, other runs and audit data away from the agent. Put raw evidence on a private volume. The runner never provisions authentication.
2. Put the matching tools and weights in each environment. Turn off model downloads, web search, plugins and connected apps. Use English UTF-8 and a clean shell. Neither project has an AGENTS file. Start with no session history, no analysis cache, no transcripts and no compiled framx helpers. Install just the candidate wheel in the treatment and run `framx init --harness codex` there. The first launch, Swift helper builds and any model conversion after that point count towards elapsed time.
3. Provide a trusted, absolute path to an isolated Codex launcher. Keep the same file, network, timeout and accelerator permissions in both arms. The measured runs used an outer macOS sandbox for both arms to allow Metal. That profile restricted writes to each temporary environment, device paths and OS scratch directories and denied access to the repository, personal directories and captured trial logs. The inner CLI left enforcement to that outer boundary. The public runner leaves sandbox policy to the provisioned host. It never disables isolation. Check that the agent can run MLX and FFmpeg on the chosen host before measuring.
4. Use the same sign-in tier, clock and reasoning setting throughout. Keep the Mac awake. Run one conversation at a time. A fresh prompt history does not reset shared prompt caches, server load, hardware state or the filesystem cache. Alternating order reduces some of these effects.

## Capture and audit a run

`capture` starts **three live Codex requests**. Run it inside the pre-provisioned environment, with the controller outside the agent's accessible project. The arm argument labels the environment you prepared. It does not install any software or tell the agent what arm it is in. The example starts the first unassisted conversation. Use a fresh base and evidence directory for every arm. The controller creates `$BASE/Movies` and the evidence directory.

```sh
python -m eval.codex_rounds.run capture field alone \
  --base "$BASE" --sources "$INPUTS" --dest "$EVIDENCE" --cli "$LAUNCHER"
python -m eval.codex_rounds.audit field "$EVIDENCE" "$INPUTS" "$REPORT"
```

Use `--ride ride.json` on the audit command for the Mandarin case. For a counters-only audit omit the media checks with `--counters-only`. Keep the projects available in their original locations through the audit. Old logs, authentication, absolute paths and conversation text are private. Review any new report before sharing it.

The capture command follows the [noninteractive Codex workflow](https://developers.openai.com/codex/noninteractive/). It pipes the original message on stdin, waits for the CLI to exit and snapshots generated media after every turn. The second call resumes the first thread ID. The third starts fresh in the same folder. If an environment loses power or the clock jumps, keep the trace, report the interruption and repeat the entire matched pair. An agent or tool failure is an outcome. Keep its time and failed work.

With private trial folders named `{run}-{case}-{edition}/{turn}` under `$TRIALS`, the following command checks each event stream against the report's call counts and computes the [tool audit](actions.json). Use `plain` as the edition for the unaided runs.

```sh
python -m eval.codex_rounds.actions "$TRIALS" eval/codex_rounds/results/*.json > actions.json
```

To check which parts of the wait changed, use the [timing breakdown](latency.json). For each pair and arm the three rows follow the prompt order. `tool_seconds` is the union of the intervals from a logged tool call to its matching result. Concurrent calls count once here. In the original reports `tool_s` is the sum before resolving overlaps. `other_seconds` includes startup, network delays, model responses and shutdown. It cannot be attributed to inference alone. `usage_events` counts input-bearing token usage events. `first_input` and `first_uncached` refer to the first such event in each turn. In a resumed session this can include the conversation so far.

```sh
python -m eval.codex_rounds.latency "$TRIALS" eval/codex_rounds/results/*.json > latency.json
```

To recalculate [source fidelity](fidelity.json), keep private copies of the audited movies under `$MOVIES/<first 18 SHA-256 characters>/movie.mp4`. Each copy's full hash is checked. On the two normal-speed night trims, RMS uses both channels at 48 kHz in the requested interval, excluding 200 ms from each end. This measures level change separately from timing, noise or pitch.

```sh
python -m eval.codex_rounds.fidelity "$INPUTS" "$MOVIES" eval/codex_rounds/results/*.json
```

To reproduce the [title timing checks](lettering.json), use the same movie directory. Each full SHA-256 identifies a single copy. The procedure subtracts a reference without the title from one with it and looks for the same bright edges in each frame. It maps candidate spans to display timestamps, including variable frame lengths. A null value means there was too little contrast. A moving pattern, a long fade or lettering in another corner can mislead the check. Always inspect the picture near the detected boundaries.

```sh
python -m eval.codex_rounds.lettering "$MOVIES" eval/codex_rounds/results/*.json > lettering.json
```

## Check a slow animation

The [four-task regression](README.md#four-previously-seen-requests-reverse-order) includes a false negative. The original invitation gate checks adjacent grayscale samples at 10 Hz. The following diagnostic compares the same frames a second apart. Run it from the repository root against the archived media. Use the pictures to judge what moved. A brightness change alone cannot establish whether the animation followed the brief.

```sh
python - "$MOVIES" <<'PY'
import sys
from pathlib import Path
from eval.codex_rounds.evidence import HERE, read, sha
from eval.codex_rounds.measure import samples
pair = next(p for p in read(HERE / "results/recheck.json")["pairs"] if p["case"] == "invite")
for arm in ("alone", "framx"):
    for row in pair[arm]["turns"]:
        movie, = row["movies"]
        folder = Path(sys.argv[1]) / movie["sha256"][:18]
        path, = (p for p in folder.glob("*.mp4") if sha(p) == movie["sha256"])
        frames = samples(path).astype(int)
        for stride in (1, 10):
            delta = abs(frames[stride:] - frames[:-stride]).mean((1, 2))
            print(arm, row["turn"], stride / 10, round(delta.mean(), 3), round(delta.max(), 3),
                  int((delta > 1).sum()), len(delta))
PY
```

## Check timing and the source credit

Starting with the playback rechecks, two extra observations appear in each relevant MP4 record. They do not change the decision. `notes` measures motion over the whole picture at 30 Hz. At each half-second onset in [Signal.wav](radio_sound.py) after the first note, compare the mean absolute grayscale change of five frames before it with five starting on it. There are twelve such windows. A higher count can reflect any synchronized activity, including a cut. Watch the graphics and listen to the stereo file before judging.

For the eruption loop, `round_trip` measures source position in the central band. `credit` measures the lower-left USGS region separately. It compares each 30 Hz sample with the median source patch from seconds 8 to 10, scaled to the same size. Check the frame at `worst_s`. A shifted picture, compression and an obscured credit can all increase the error. Neither observation substitutes for looking at the actual mark.

## Judge the actual movies

Have a coordinator assign X and Y randomly per pair before inspecting any agent output. Keep the assignment for the three turns. Look at the same instants, edited boundaries, final frames and caption positions. Compare dialogue, effect of cuts, title timing and any audio changes to the request. Record the visual observations under X and Y before inspecting tool use or timing. The reported visual notes are one reviewer's observations. A recognizable style can reveal the tool even when its name is hidden.

`audit.py` checks raw per-request usage, actual model and effort, conversation boundaries, clock continuity, media hashes, revisions and prior-file preservation. It decodes each output, checks geometry and captions, and calculates source matches and cross-version changes appropriate to the case. `measure.py` uses independent FFmpeg and OpenCV analysis. Very low-correlation samples, static shots and reframed footage need manual review. The source of truth for the decision is the [rubric](protocol.md). Audio packet identity, OCR, pixel differences and cue counts individually cannot establish editorial quality.

For a new pair, add `mask` and a three-entry `visual` list to each audited arm. Combine the two arms under `alone` and `framx` with `case`, `run` and `first`. Pass the pair and an X/Y dictionary of three failure reasons per arm to `score.grade`, using an empty string for an accepted turn. The objective gates reject a pass when a required file is missing or its technical checks fail. Run `score.summarize(pairs, confirm=True)` only for a full primary suite. Additional tasks and repeats stay separate.
