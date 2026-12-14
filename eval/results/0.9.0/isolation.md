# Video Prompts in 0.9.0

**Search on request. Keep production independent.** In the app, opening a preview, choosing an idea, changing its timing and copying a draft all leave the clip request unchanged. The median search reply fell from **189 to 34.5 tokens** compared with the earlier preview, a drop of **81.7%**. Ordinary app edits use the same tool schemas and instructions as 0.8.3.

[Measurements](isolation.json) | [Query results and misses](retrieval.json) | [Creative ablation](README.md) | [Reproduce](../../quality/README.md#verify-the-local-search-and-delivery-path)

We compared the 0.9.0 candidate [`dab0731`](https://github.com/Daveyuwang/framx/commit/dab0731ca337bc21c84ec8e5532f1eb53bb5fc9f) with two baselines. **0.8.3** [`a171e74`](https://github.com/Daveyuwang/framx/commit/a171e74580aacfa0e3542e5d4cda1f1fbcd225d7) supplies the production baseline. The **earlier preview** [`d48d95f`](https://github.com/Daveyuwang/framx/commit/d48d95f310ea29fc2bb9180bd9dcbf8b87b55be0) supplies the search baseline because 0.8.3 had no indexed search.

## What goes to the agent

| Compared with 0.8.3 | Identical |
| --- | ---: |
| First messages | **81/81** |
| Follow-up messages | **81/81** |
| Creative tool reports | **32/32** |
| Original author inputs for the creative study | **15/15** |
| MCP tool lists and instructions across three configurations | **3/3** |

We used [15 scene briefs](../../quality/study.py) and [17 editing tasks](../../agent_bench.py). Each ran as a single request and a two-output request with a confirmed preference. The 17 tasks without input footage also ran in planning mode. The test compared the actual strings before and after previewing ideas. It did not start an agent.

We also tested **422 inputs** across four modes. The set combines 120 constructed requests, 148 source titles and descriptions, and all 154 English and Chinese titles in the local library. For each input, we checked the tool report, the first message and a follow-up for a new shot, a proposal, two takes with a saved preference and a recording. These are checks of what goes to the agent. Some titles overlap with other rows.

- **422/422** inputs produced identical messages and reports before and after previewing a suggestion.
- **413/422** matched 0.8.3 in every mode. For the [nine differences](retrieval.json), three requests declined suggestions and six asked only for an edit. All nine matched 0.8.3 exactly when we switched off its built-in examples for those rows. No recording request changed.

The app keeps its three earlier examples available. A request to skip examples, a supplied reference or an existing edit can suppress a suggestion. The new index never runs during ordinary tool discovery.

| App context | 0.8.3 | Earlier preview | Candidate |
| --- | ---: | ---: | ---: |
| Tools | 24 | 25 | **24** |
| Tool schemas, tokens | 9,066 | 9,345 | **9,066** |
| Server instructions, tokens | 733 | 738 | **733** |
| Main skill, tokens | 1,892 | 1,978 | **1,892** |
| Material guide, tokens | 1,128 | 1,350 | **1,128** |

These are separate payload sizes. A client decides what reaches the model. We counted compact tool JSON and text with `o200k_base`. The material guide loads on demand. The interactive server kept 27 tools. The app server with a generator configured kept 25. We listed its tools with a dummy setting and never called the generator.

Interactive clients can list a new user-invoked MCP prompt. Its listing is separate from the tool schemas above. The app starts a noninteractive server without that prompt. Enabling `framx mcp --video-prompts` adds a tool and its schema to that server.

## What arrived in the exported files

**17 of 17 valid timelines produced identical decoded picture and sound across both versions.** Each build re-exported the same 14 completed originals from the creative study and rendered three synthetic timelines. The synthetic cases cover source audio, a vertical recut and a title with a music fade. We added a fourth timeline with the music cut between bars as a fault control.

| Comparison | Result |
| --- | ---: |
| Original films that passed delivery checks in both builds | **14/14** |
| Synthetic edits that passed in both builds | **3/3** |
| Faults flagged in both builds | **1/1** |
| Decoded RGB frames with identical sequence hashes | **2,304/2,304** |
| Stereo sample frames with identical PCM hashes | **4,608,000/4,608,000** |

Both builds flagged the same bad join. The media counts include that control. Each output had the expected frame count, duration and frame rate. The 14 original illustrations were silent. Each export of those clips had a silent audio track. Sound comparisons on the four synthetic timelines covered 576,000 stereo sample frames with nonzero audio.

The [original creative comparison](README.md#creative-preference-on-complete-pairs) recorded **2 wins, 3 losses and 6 unresolved pairs** for adding a shot idea and timing. One other original timed out. We retained that failure. The replay checks identical inputs and fixed-material exports. It supplies no new creative votes and cannot guarantee that a fresh model draw or a manually rewritten brief will equal the original.

## What the search finds

| Constructed requests | Earlier preview | Before follow-up fixes | Candidate |
| --- | ---: | ---: | ---: |
| [Original](../../quality/lookup.txt), first accepted ID | 24/24 | 24/24 | 24/24 |
| Original, correctly skipped | 16/16 | 16/16 | 16/16 |
| [Stress](../../quality/stress.txt), first accepted ID | 15/20 | 20/20 | **20/20** |
| Stress, correctly skipped | 8/20 | 20/20 | **20/20** |
| [Follow-up](../../quality/transfer.txt), first accepted ID | 15/20 | 19/20 | **20/20** |
| Follow-up, correctly skipped | 14/20 | 17/20 | **20/20** |

The follow-up set first ran against [`994e11c`](https://github.com/Daveyuwang/framx/commit/994e11c087a9f1af862b2f4c38ba2af2d2c43cbb). It exposed a missed basketball shot, a request for no examples, a Chinese exclusion at the end of a sentence and a request to shorten an existing shot. All three sets are now regression tests. We knew the catalogue when writing them. The final scores cannot estimate accuracy on new users’ requests.

For a different check, we searched with titles and complete descriptions from the [pinned sources](../../../src/framx/prompts/sources.json). A hit required retrieving the source entry’s own ID. A different usable shot still counted as a miss.

| Source recovery | Earlier first | Candidate first | Earlier top two | Candidate top two |
| --- | ---: | ---: | ---: | ---: |
| Film titles, English and Chinese | 41/44 | **41/44** | 43/44 | **43/44** |
| Ad titles | 28/52 | **39/52** | 31/52 | **40/52** |
| Complete ad descriptions | 24/52 | **33/52** | 31/52 | **38/52** |

No row that previously passed became a miss on the same measure. **14 of 52** full descriptions still missed their own entry in both slots. The library was built from these sources and refined against these diagnostics. The test measures recovery of known sources. Only the separate blind study assessed creative preference.

## How long it takes

**Ordinary production.** Warm time in milliseconds to assemble one initial message, excluding the agent and renderer. Ten passes through the same cases.

| Starting point | Samples per build | 0.8.3 median | Candidate median | 0.8.3 p95 | Candidate p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Recording | 300 | 0.0312 | 0.0318 | 0.0419 | 0.0384 |
| Description | 510 | 0.1437 | 0.1390 | 0.2107 | 0.1756 |

The recording median rose by 0.6 microseconds. The description median fell by 4.7 microseconds. These small differences vary across runs. We measured preparation time only, so the data cannot establish a speed change for a complete editing session.

**Requested searches.** Times below are milliseconds. A fresh interpreter measured the import and first lookup. The CLI row also includes starting Python and parsing arguments. The HTTP row measured local round trips with the 24 original positive queries and the saved shape default.

| Operation | Samples per build | Preview median | Candidate median | Preview p95 | Candidate p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| First lookup | 20 | 19.76 | 14.28 | 20.32 | 14.49 |
| Warm lookup | 1,000 | 0.1081 | 0.0316 | 0.2991 | 0.0586 |
| CLI process | 20 | 42.80 | 37.29 | 43.79 | 37.64 |
| Local HTTP | 480 | 0.5280 | 0.3019 | 0.6874 | 0.3669 |
| Open panel | 6 | 5.20 | 4.40 | 6.70 | 5.90 |
| Replace description | 24 | 226.85 | 95.05 | 227.50 | 96.40 |

Chrome measured the time from each event to a populated panel on a warm server, with reduced motion. Replacing the whole description includes an input delay of 90 ms, down from 220 ms. Individual keystrokes keep the 220 ms pause. In each of six tabs, typing `street at dusk` at 120 ms per key produced one request in both builds. None of the six new tabs fetched the preview module or queried the index before opening. The earlier preview fetched the module in all six. Opening the panel is a small sample.

| Response size | Earlier preview | Candidate |
| --- | ---: | ---: |
| Median lookup reply, tokens | 189 | **34.5** |
| Median HTTP body, bytes | 2,583.5 | **1,282.0** |
| HTTP body for a 14,872-character request, bytes | 62,022 | **1,386** |
| CLI JSON for the same request, bytes | 31,171 | **1,002** |

Reply tokens measure the tool’s returned text on 24 successful searches. Search now returns IDs and ideas first. Ask for a source, visual check, timing or full draft when needed. The HTTP response includes details for both choices so switching takes no additional request. Token counts describe text size. They do not measure billing or model latency.

These are descriptive measurements on one Apple M5 Mac running macOS 26.6.2, Python 3.12.16, MCP 2.3.0 and tiktoken 0.14.0. The 95th percentile uses nearest rank. Paths and runtime versions can affect the counts. This replay ran local export checks. It never requested another creative judgment or paid generation.
