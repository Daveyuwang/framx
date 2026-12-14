# Development check

These 12 films informed the local filters. They do not contribute to the 36-film test. The [protocol](../../../quality/original_brief/protocol.md) names the sources and the comparison rules.

| Review | Wins | Losses | Ties | Split votes | Kept |
| --- | ---: | ---: | ---: | ---: | ---: |
| Single critique | 3 | 1 | 1 | 2 | 5 |
| 0.9.1 | 1 | 0 | 0 | 1 | 10 |
| Local alternative | 2 | 2 | 1 | 2 | 5 |
| Generic selection and vote | 2 | 0 | 0 | 0 | 10 |
| Original brief and vote | 3 | 0 | 0 | 0 | 9 |

A push cut into the squid's fins. A late title weakened an underwater postcard. Both local alternatives lost in both orders. The original-brief vote declined both. The three wins were two changes to title timing and one change to title position.

The [filter replay](filter-replay.json) applies the revised selection to the same cuts and recorded choices. It removes two model calls out of eight. All three winning MP4s stay byte-identical. Replay times do not measure live model performance.

The development run used one set of render records. The older encoder could not reuse its audio from another version's record. For test, each version renders the starting movie before timing begins. Both files must have the same SHA-256, and the scorer checks mix reuse.

Run `python -m eval.quality.original_brief.score eval/results/0.9.2/dev` to verify the [scores](scores.json) from the [decisions and votes](records.json) and [delivery checks](delivery.json). The development run made 92 model calls including authorship, calibration and judging.

Development footage courtesy of the [National Park Service, Yellowstone](https://www.nps.gov/yell/learn/photosmultimedia/videolibrary.htm) and [NOAA Ocean Exploration, Windows to the Deep 2021](https://oceanexplorer.noaa.gov/expedition-ex2107-media-resources/).
