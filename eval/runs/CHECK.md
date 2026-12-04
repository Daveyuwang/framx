# How well check_video tells a finished video from a broken one

2026-11-26, Apple M5. `check_video` is what decides whether an agent hands a video over: it opens with READY or NOT READY. Two tests measure it: one where the truth is known by construction, and one on real recordings.

## Known defects in made material

Script: [`eval/check_bench.py`](../check_bench.py). Results: [`check/results.json`](check/results.json).

Everything is made on the Mac: three English talks and one Mandarin talk read by system voices from fixed scripts, an English talk with one French sentence read by a French voice, a 120 BPM song in 4/4 and test-pattern footage. Each case renders a clip and leaves it clean or puts in one defect. "framx" defects come in through framx's own render, as an agent's mistake would; "after framx" defects come from another tool changing the file afterwards, so framx's render record no longer matches it and the check has only the file.

| Defect | Via | Cases | Caught before | Caught now |
|---|---|---|---|---|
| a cut ends inside a word | framx | 4 | 4 | 4 |
| a cut ends inside a word | after framx | 4 | 0 | 4 |
| a wrong caption word | framx | 4 | 4 | 4 |
| a wrong caption word | after framx | 4 | 3 | 4 |
| captions 1.2 s late | after framx | 4 | 0 | 4 |
| sound clipped (+18 dB) | after framx | 4 | 0 | 4 |
| 3 s of dead air | after framx | 4 | 0 | 4 |
| a French line without subtitles | framx | 1 | 0 | 1 |
| music starting off the bar | framx | 1 | 1 | 1 |
| **all defects** | | **30** | **12** | **30** |
| clean clips said READY | | 10 | 10 | 10 |

What changed to catch them:

- Without a record the check now tells the language from the file's own sound, so Mandarin captions are read in Mandarin.
- Captions are looked for up to 4 s from where they show; when they show more than 0.6 s off their words at the median, the check says by how much.
- The sound itself: three or more samples in a row at full scale, more than 20 times, is distortion; 2 s or more of digital silence inside the video is dead air; and for a file without a record, a voice that falls 30 dB within 10 ms has been cut mid-word.
- Told to transcribe English, Whisper sometimes writes a French line in French instead of leaving a gap. A sentence with letters English does not use, or few dictionary words, is now listened to again for its language; on a 55-minute talk that was 3 sentences and 1.9 s, with none tagged wrongly.

The thresholds were set on these same cases, so the real-recording test below is the check against overfitting.

### A picture that stands still

2026-12-01. `check_video` now also reports a voice over one unchanging card. The talks above were plain pictures, and would now be reported for that, so a square moves across their upper half, clear of the captions; three cases were added: the first English talk over its plain picture alone, six sentences with framx's captions, rendered by framx and remuxed by another tool, and the same edit with a waveform of the voice drawn over it. Run again, every case:

| Defect | Via | Cases | Caught |
|---|---|---|---|
| the thirty defects above | framx and after framx | 30 | 30 |
| a voice over one still card | framx | 1 | 1 |
| a voice over one still card | after framx | 1 | 1 |
| **all defects** | | **32** | **32** |
| clean clips said READY (one with a waveform over the card) | | 11 | 11 |

Mean check time 8.8 s.

How it decides, and where its thresholds came from: the picture is compared twice a second at 160 pixels across, leaving out the captions (the band a framx render drew them in, or every place OCR read a caption line in the agent's own captions or in a file framx did not render). A stretch stands still where no 4x4 block of the frame changes by a grey level on average, or where only a small part of it changes (under a tenth of the frame) for under 2 s, such as a label swapped on a card. A still stretch of 10 s that is over half the video is a problem; 3 s or more is measured. These numbers were set on 40 clips from four rounds of the agent benchmark ([`AGENTS.md`](AGENTS.md)): the four Mandarin readings an agent delivered as one card with changing captions stood still for 39 to 39.5 s of 40, one of them with a small chapter label swapped three times; a keynote with a small inset of its speaker, an audiogram with a thin waveform, talks, a panel and a montage never stood still for 3 s; end cards measured 2 to 8 s.

## Real recordings

Twelve clips cut from three recordings (a 14-minute TED talk, a 55-minute conference keynote and a 44-minute panel with people talking over each other), two passages each, planned by framx, captions from framx's transcript, then remuxed so the check has only the file. They are clean edits, so any NOT READY means the check found something in framx's own transcript.

Before the change below, 8 of 12 said NOT READY, all on "possibly wrong caption words": the transcript and the check's own transcription, both Whisper, disagreed, and nothing settled it unless a cloud listener was set up.

Now, when no cloud listener is set, each such caption is played to Apple's own speech model on the Mac (SpeechTranscriber, macOS 26; [`listen.swift`](../../src/framx/listen.swift)), a model from another family, in one call of about half a second. Its 14 verdicts:

| Verdict | Flags | What they were |
|---|---|---|
| caption wrong (NOT READY) | 6 | "well or in leisure time" for "well-earned leisure time" (TED's human transcript confirms); an extra "for" in "restore for the UI"; "twinkling" for "Twinkly"; "for" for "from my experience"; a line misheard in crosstalk; one missing "a", which is unsure |
| a name (reported, not blocking) | 1 | "Tim Urban", which Apple heard as "Timor" |
| caption fine | 6 | including "launching", which Apple spelled "lanching" (near spellings now count as heard) |
| OCR misread | 1 | "U mean" for "I mean" |

Now 3 of 12 say NOT READY, and each of the three holds a real caption error from framx's transcript. Both models missed one real error, "a lot my index" for "LlamaIndex": passing names to `index_video` is what fixes that. One of the three also reports a caption staying past a camera cut, which without framx's record the check cannot tell from a join.

## What this does not show

- The made material is cleaner than real speech, and the defects are ones I chose. Defects outside these classes are not measured.
- The real-recording test is 12 clips from 3 recordings, and only the TED talk has a human transcript to settle disputes.
- Captions that both Whisper and Apple's model get wrong pass.

## Agent runs through the app

2026-11-26. Four briefs, each run once through `framx app` on the subscription, on an isolated profile: a 14-minute TED talk to a 45-second vertical LinkedIn reel (Claude Code, and again with Codex), an 8-minute Mandarin reading from Wikimedia Commons (CC BY-SA 4.0) to a 40-second vertical clip (Claude Code), and skateboarding and boxing footage to a 20-second montage with no music given, so the agent had to find a track (Claude Code).

| Run | First check | Handed over | Minutes |
|---|---|---|---|
| TED, Claude Code | NOT READY, 3 subjects cut by the frame | READY after 2 more renders | 7.1 |
| TED, Codex | NOT READY, 2 subjects cut by the frame | READY after 1 more render | 7.2 |
| Mandarin, Claude Code | READY | READY | 3.9 |
| Montage, Claude Code | NOT READY, 1 subject cut by the frame | READY after 1 more render | 5.0 |

Every run handed over a video the check called READY, and in three of four the check sent the agent back first. The montage agent searched the web, downloaded "Upbeat Forever" by Kevin MacLeod from incompetech.com, read the licence page (CC BY 4.0) and credited it.

The runs found three faults, fixed since:

- The first Mandarin and montage runs used the user's framx plugin instead of the app's own server, so they wrote to the user's real profile and the plugin's cloud settings sent 245 s of audio for second listens. App runs now block the plugin's copy of the same tools.
- A word whose sound starts at a cut, but whose Whisper start falls just before it, was left out of the captions ("这种" captioned as "种"). Captions now place words by their sound. The check did not catch it: it compares the caption's words with the speech's, and a word missing at the start of a line could belong to the line before.
- In a clean install, a talk over a plain picture cropped to 1080x1920 was called NOT READY for a "subject cut by the frame": with no person in view, Vision's attention saliency returned a broad box that touched the edge. The frame check now looks at people and faces only. Cropping a still TED speaker so the edge runs through him is still caught; the same crop centred on him, and the plain picture, are READY.

Not yet known: whether the subject-cut flags in the first round were all real, since those renders were replaced as the agents fixed them.
