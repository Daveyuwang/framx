# Three revisions of the Paris cut

One 14.5-second project, 1536 × 640 at 24 fps. The script applied the same three edit requests in order to two separate copies of the timeline. Each accepted proposal became the next baseline. Both arms ran the same checks. The full-render arm disabled stream reuse. The second arm enabled it. Three pairs ran locally, with the order reversed for the second pair.

| Edit | Protected stream | Full render | Reuse | Full proposal | Proposal with reuse |
| --- | --- | ---: | ---: | ---: | ---: |
| Remove the closing title | Mix | 3.32 s | 3.09 s | 4.14 s | 3.92 s |
| Remove the hiss | Picture | 3.23 s | 0.35 s | 4.03 s | 1.12 s |
| Reframe the final shot | Mix | 3.23 s | 3.08 s | 4.04 s | 3.87 s |
| Median three-edit total | | 9.78 s | 6.52 s | 12.21 s | 8.91 s |

Each column reports medians. Totals use the sum within each run. The proposal timer covers preparation of the comparison, rendering, verification and acceptance. It excludes the initial render, the deliberately bad attempt, human decisions and agent time. For the last edit only the framing changed. Both arms used the same fades throughout so the protected mix could be compared exactly.

In each second round the first attempt also restored the deleted title. The guard rejected it six times across the two arms. The movie stayed byte-identical after each rejection. The script then retried against that saved cut. SHA-256 digests of decoded video and stereo float PCM matched across arms for all nine accepted pairs. [Raw times and digests](rounds.json)

Separately, comparing the original and delivered Paris movies gave a 14.5 s review window per side. Two named highlights sampled 2.25 to 4.25 s for the sound and 12 to 14.5 s for the ending. Paired playback took 9 s. The full queue remained available. This measures excerpt duration, not time saved by a human reviewer.

## Scope and replay

These are local measurements on one project. The script supplied fixed timeline changes directly to the proposal handler. It made zero model or judge calls. The test isolates stream reuse and guard behaviour. It provides no estimate of model quality, token savings or creative preference. A picture edit still encodes the complete video stream.

Run `python eval/revision_rounds.py ORIGINAL.json FINAL.json` with the Paris timelines and their local source media. These media are outside the repository. The script expects the original closing overlay, the replacement audio list and the revised final shot. For an independent synthetic check that needs no project assets, run `python -m unittest tests.test_revision_workflow`.
