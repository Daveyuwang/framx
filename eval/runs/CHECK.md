# How well check_video tells a finished video from a broken one

2026-11-26, Apple M5. `check_video` is what decides whether an agent hands a video over: it opens with READY or NOT READY. Two tests measure it: one where the truth is known by construction, and one on real recordings.

## Known defects in made material

Script: [`eval/check_bench.py`](../check_bench.py). Results: [`check/results.json`](check/results.json).

Everything is made on the Mac: three English talks and one Mandarin talk read by system voices from fixed scripts, an English talk with one French sentence read by a French voice, a 120 BPM song in 4/4 and test-pattern footage. Each case renders a clip and leaves it clean or puts in one defect. "vidx" defects come in through vidx's own render, as an agent's mistake would; "after vidx" defects come from another tool changing the file afterwards, so vidx's render record no longer matches it and the check has only the file.

| Defect | Via | Cases | Caught before | Caught now |
|---|---|---|---|---|
| a cut ends inside a word | vidx | 4 | 4 | 4 |
| a cut ends inside a word | after vidx | 4 | 0 | 4 |
| a wrong caption word | vidx | 4 | 4 | 4 |
| a wrong caption word | after vidx | 4 | 3 | 4 |
| captions 1.2 s late | after vidx | 4 | 0 | 4 |
| sound clipped (+18 dB) | after vidx | 4 | 0 | 4 |
| 3 s of dead air | after vidx | 4 | 0 | 4 |
| a French line without subtitles | vidx | 1 | 0 | 1 |
| music starting off the bar | vidx | 1 | 1 | 1 |
| **all defects** | | **30** | **12** | **30** |
| clean clips said READY | | 10 | 10 | 10 |

What changed to catch them:

- Without a record the check now tells the language from the file's own sound, so Mandarin captions are read in Mandarin.
- Captions are looked for up to 4 s from where they show; when they show more than 0.6 s off their words at the median, the check says by how much.
- The sound itself: three or more samples in a row at full scale, more than 20 times, is distortion; 2 s or more of digital silence inside the video is dead air; and for a file without a record, a voice that falls 30 dB within 10 ms has been cut mid-word.
- Told to transcribe English, Whisper sometimes writes a French line in French instead of leaving a gap. A sentence with letters English does not use, or few dictionary words, is now listened to again for its language; on a 55-minute talk that was 3 sentences and 1.9 s, with none tagged wrongly.

The thresholds were set on these same cases, so the real-recording test below is the check against overfitting.

## Real recordings

Twelve clips cut from three recordings (a 14-minute TED talk, a 55-minute conference keynote and a 44-minute panel with people talking over each other), two passages each, planned by vidx, captions from vidx's transcript, then remuxed so the check has only the file. They are clean edits, so any NOT READY means the check found something in vidx's own transcript.

Before the change below, 8 of 12 said NOT READY, all on "possibly wrong caption words": the transcript and the check's own transcription, both Whisper, disagreed, and nothing settled it unless a cloud listener was set up.

Now, when no cloud listener is set, each such caption is played to Apple's own speech model on the Mac (SpeechTranscriber, macOS 26; [`listen.swift`](../../src/vidx/listen.swift)), a model from another family, in one call of about half a second. Its 14 verdicts:

| Verdict | Flags | What they were |
|---|---|---|
| caption wrong (NOT READY) | 6 | "well or in leisure time" for "well-earned leisure time" (TED's human transcript confirms); an extra "for" in "restore for the UI"; "twinkling" for "Twinkly"; "for" for "from my experience"; a line misheard in crosstalk; one missing "a", which is unsure |
| a name (reported, not blocking) | 1 | "Tim Urban", which Apple heard as "Timor" |
| caption fine | 6 | including "launching", which Apple spelled "lanching" (near spellings now count as heard) |
| OCR misread | 1 | "U mean" for "I mean" |

Now 3 of 12 say NOT READY, and each of the three holds a real caption error from vidx's transcript. Both models missed one real error, "a lot my index" for "LlamaIndex": passing names to `index_video` is what fixes that. One of the three also reports a caption staying past a camera cut, which without vidx's record the check cannot tell from a join.

## What this does not show

- The made material is cleaner than real speech, and the defects are ones I chose. Defects outside these classes are not measured.
- The real-recording test is 12 clips from 3 recordings, and only the TED talk has a human transcript to settle disputes.
- Captions that both Whisper and Apple's model get wrong pass.
