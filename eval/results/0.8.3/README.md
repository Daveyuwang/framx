# Can Codex catch an unwanted change?

Codex got all 12 review decisions right with FFmpeg and Python. It also got all 12 right with an automatic framx report. Both located every fault. This small trial leaves no room to show an accuracy gain on these cases.

[Recorded answers, reports and input hashes](trial.json) | [Runner and prompts](../../review_bench.py) | [Earlier ablations](../0.7.0/README.md)

## Results

Each row covers two fresh sessions of six comparisons each. Times and token counts are totals for the two sessions.

| What Codex received | Correct | Faults located | Seconds | Input tokens | Cached input | Output tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| FFmpeg and Python | 12/12 | 6/6 | 100.22 | 247,974 | 200,960 | 3,720 |
| Same tools plus access to the framx CLI | 12/12 | 6/6 | 82.78 | 191,199 | 145,152 | 2,845 |
| Same base tools plus a framx report | 12/12 | 6/6 | 103.94 | 234,183 | 175,232 | 3,918 |

**Tool availability.** In both sessions with the CLI available, Codex wrote its own checks using Python and FFmpeg. The recorded shell commands contained zero calls to framx. The lower time in that row cannot be attributed to running framx.

**Automatic reports.** This follow-up ran after observing zero tool use. The runner supplied a verdict and timestamped changes from the framx comparator. Codex could verify or challenge them using the same base tools. The time includes 2.20 seconds of report preparation. Codex still ran independent checks. Gross input fell by 5.6%, while uncached input rose from 47,014 to 58,951 tokens. This gives no clear cost advantage.

**Local checks.** The comparator alone also got 12/12 decisions and 6/6 locations on these fixtures. Rebuilding the files and running the checks took 4.53 seconds locally, including 2.22 seconds for comparison. All 37 file hashes matched the original trial. The [larger test](../0.7.0/README.md) includes harder content, a false alarm and ambiguous alignment. Use the quick check for regressions.

## Method

The runner generates two sets of moving test patterns with seeded stereo noise. Each case has an original, a revision and a JSON edit request. The original lasts ten seconds at 384 × 216 and 24 fps. The picture uses lossless H.264 and the audio uses AAC. Each batch includes three correct revisions and three otherwise identical tasks with one injected change.

| Requested edit | Unintended change |
| --- | --- |
| Add a white box from 0.5 to 1.5 seconds | Replace one later frame with red. |
| Add the same box | Raise the audio level by 3 dB for one second. |
| Trim 1.25 seconds from the start | Mute 200 ms of the retained audio. |

The runner shuffles cases with seed 831 and keeps the answer key outside the input folder. Each fresh read-only Codex session receives the same files for its batch. It must inspect the media, self-review and return a decision for each ID. The baseline and CLI conditions ran in opposite orders across the two batches. The report condition ran last. Tool access was set by instructions and directory contents. All arms shared a Python environment. We checked the shell commands for actual tool use.

The CLI requested `gpt-6.3-astra` with `xhigh` reasoning and a 120-second limit per batch. These are requested settings. Each condition ran once per batch with no retries. Elapsed time includes CLI startup. Gross input includes cached tokens and CLI context. Wall time and token counts can vary between sessions.

The scorer checks answers against the injected changes. A correct answer accepts a clean revision or rejects a faulty one. Location requires a rejection, the correct track and an onset within 0.5 seconds on the revised clock. Missing answers and abstentions earn no credit. An accepted fault counts as an unsafe approval. No model grades another model.

The two batches share the same three fault types. This measures technical review of short synthetic revisions. It cannot establish which system produces a better creative edit.

## Reproduce

From the repository root, activate the framx environment. The first command checks the saved results. The next two lines create new files and exercise the installed comparator. All run locally.

```sh
python eval/review_bench.py
trial=$(mktemp -d)
python eval/review_bench.py "$trial"
```

For a live comparison, install the Codex CLI and sign in. These two optional commands use your Codex account for four and two sessions respectively. They keep local command logs in the trial folder. Each condition runs once per folder.

```sh
python eval/review_bench.py "$trial" --run-codex
python eval/review_bench.py "$trial" --run-report
```
