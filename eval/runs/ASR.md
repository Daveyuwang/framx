# Speech recognition on the Mac: precision, speed and memory

2026-11-20, Apple M5 (10 cores, 24 GB), nothing else on the GPU. Script: [`eval/asr_bench.py`](../asr_bench.py). Numbers: [`asr/summary.json`](asr/summary.json).

Two TED talks with TED's human transcripts as the reference: a 14-minute and a 20-minute talk, 34 minutes of audio in all. Each run transcribes a talk the way `index_video` does: the same chunks at quiet points, greedy decoding without the previous text, word timestamps. Word error rate is counted over the stretch both transcripts cover, with framx's own word tokens; stage marks such as (Laughter) are dropped from the reference. The transcripts themselves are not part of framx.

## Whisper large-v3-turbo at four precisions

Weights quantized with MLX, groups of 64, the embedding and every linear layer.

| Bits | Weights | Peak memory | Speed (x real time) | WER, 14 min / 20 min | Words whose time moves over 50 ms vs 16 bit |
|---|---|---|---|---|---|
| 16 | 1539 MB | 2091 MB | 22.2x | 3.40% / 5.22% | |
| 8 | 824 MB | 1471 MB | 23.5x | 3.40% / 5.28% | 0.4% / 0.4% |
| 6 | 633 MB | 1280 MB | 23.5x | 3.35% / 5.41% | 1.5% / 1.0% |
| 4 | 442 MB | 1089 MB | 24.6x | 3.35% / 5.41% | 2.4% / 4.9% |

- Quantization barely changes speed: the work is the audio encoder's arithmetic, not reading weights.
- 8 bit keeps the accuracy and the word times of 16 bit and cuts the weights by 46% and the peak memory by 30%. framx uses 8 bit.
- 4 bit keeps the word error rate but moves more word times. framx cuts in the pauses next to words, so moved times mean moved cuts; 4 bit is the choice only when memory is short.

## Encoding each window once

mlx-whisper encodes every 30-second window twice: once to decode the words and once again to align them in time. The encoder is most of the work: in a profile of the 14-minute talk it took 26 of 40 seconds, half of it in the second encoding. framx keeps the last encoding and reuses it when the same window is aligned.

| | Compute, 14 min / 20 min | Speed |
|---|---|---|
| 16 bit, as before | 36.9 s / 55.4 s | 22.2x |
| 16 bit, encoding reused | 27.4 s / 41.8 s | 29.6x |
| 8 bit, encoding reused | | 31.7x |

The transcripts with the encoding reused are identical to the ones without, word for word and to the millisecond.

## The whole index

`index_video` on the 14-minute talk, fresh cache, cloud check off: 55.8 s and 2091 MB peak before; 36.9 s and 1470 MB after (8 bit, encoding reused, the quantized model saved once and then loaded small). The first build after installing also quantizes the model, which takes a few seconds and briefly needs the 16-bit weights.

## macOS's own speech model

macOS 26 ships an on-device transcriber (`SpeechTranscriber`), already installed, with word times.

| | Speed | WER, 14 min / 20 min | Word times vs Whisper (median / p90) |
|---|---|---|---|
| Whisper large-v3-turbo, 8 bit | 31.7x | 3.40% / 5.28% | |
| macOS SpeechTranscriber | 92x / 98x | 3.97% / 8.69% | 120 / 310 ms apart |

It is three times faster and needs nothing downloaded, but on the longer talk it makes two thirds more errors, and its word times differ from Whisper's by a tenth of a second at the median. framx keeps Whisper for the transcript and uses the system model as the second listener in `check_video`, on captions that OCR and Whisper disagree about ([CHECK.md](CHECK.md)).

## Where the time goes on a long video, and batching

2026-11-21. `index_video` on a 55-minute conference talk, cold cache, cloud check off: 112 s in all (30x real time). Reading the sound took 4 s, telling the language 2 s, transcription 100 s, the other-language sample 6 s; shot detection runs on the CPU at the same time and finished first.

In five minutes of that talk, transcription took 8.5 s: the encoder 4.5 s, the token loop about 3.2 s, word timing 0.8 s. The encoder is bound by arithmetic: one 30 s window takes 0.29 s at 8-bit weights and 0.28 s at 16-bit, about 6.5 TFLOPS, while a plain fp16 matrix product of the same shape reaches 9.6 to 11 TFLOPS on this GPU. mlx_whisper also encodes some audio twice, since each window starts again from the last finished word.

A batched transcription was tried and not kept: windows of up to 29.5 s ending at quiet points, eight decoded at once, words timed against the batch's own encoding, and tails decoded again where the model stopped early. On the 20-minute TED talk:

| | Compute | Peak memory | WER |
|---|---|---|---|
| mlx_whisper, 60 s chunks (framx now) | 33.7 s | 1471 MB | 5.28% |
| the same windows, one at a time | 33.6 s | 1472 MB | 5.54% |
| batch of 4 | 30.1 s | 2342 MB | 5.54% |
| batch of 8 | 29.7 s | 2356 MB | 5.54% |

Fuller windows alone save nothing, and batching saves 12% for 900 MB more memory. Moving the window edges moves the word error rate by 0.1 to 0.6 points on its own (mlx_whisper on the new windows: 4.01% and 5.35% on the two talks, against 3.40% and 5.28%), so the batched transcript is no worse beyond that noise, but the gain does not pay for the memory and the extra decoding code. Transcription here is close to what this model can do on this GPU without new kernels.
