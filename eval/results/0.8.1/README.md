# Memory decision replay

A deterministic regression check on eight constructed histories compares [0.8.0](https://github.com/Daveyuwang/framx/commit/5d53d02c41f6a8ee3b913e265fc092fb5bccebf8) with 0.8.1. Both ran the [same code](../../memory_replay.py) for logging inputs and checking results. Each case uses a new temporary profile. No user files, model responses or remote services are involved.

A pass means both the proposed fill options and proposed length match the expected decision. The cases target known failure modes. They do not estimate real-world success rates, editing quality or model performance.

| History | 0.8.0 | 0.8.1 |
| --- | --- | --- |
| One source saved six times | Pass | Pass |
| Two sources agree | Pass | Pass |
| Six saves of a 12 s edit and one of a 32 s edit | 12 s | 22 s |
| One of two sources reverses its fill choice | Kept recommending blur | No fill suggestion |
| Two sources on each side | Both fills | No fill suggestion |
| Three sources against two | Both fills | Only the majority choice |
| Two different platforms | Pass | Pass |
| One shortened cut later gets longer | Kept recommending 22 s | No length suggestion |
| Cases matching both expectations | 3 of 8 | 8 of 8 |

[0.8.0 output](baseline.json) · [0.8.1 output](current.json)

Run from the project root in the framx Python environment. The baseline uses the prior source tree and the current replay script.

```sh
prior=$(mktemp -d)
git archive 5d53d02 src/framx | tar -x -C "$prior"
PYTHONPATH="$prior/src" python eval/memory_replay.py
PYTHONPATH="$PWD/src" python eval/memory_replay.py
```

The replay identifies a source by its recorded path or, for edits without a source, the output path. Renamed or duplicated files can still count separately. A later explicit change supersedes an earlier one. An unrelated save does not reset the evidence. The fill decision requires a strict majority among sources that changed the setting, with at least two matching sources. The duration suggestion uses the median of the most recent qualifying shortening per source. A subsequent increase withdraws that source from the shortening count.
