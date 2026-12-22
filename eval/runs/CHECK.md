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

How it decides, and where its thresholds came from: the picture is compared twice a second at 160 pixels across, leaving out the captions (the band a framx render drew them in, or every place OCR read a caption line in the agent's own captions or in a file framx did not render). A stretch stands still where no 4x4 block of the frame changes by a grey level on average, or where only a small part of it changes (under a tenth of the frame) for under 2 s, such as a label swapped on a card. A still stretch of 10 s that is over half the video is a problem; 3 s or more is measured. These numbers were set on 40 clips from four rounds of the agent benchmark ([`EDITING.md`](EDITING.md)): the four Mandarin readings an agent delivered as one card with changing captions stood still for 39 to 39.5 s of 40, one of them with a small chapter label swapped three times; a keynote with a small inset of its speaker, an audiogram with a thin waveform, talks, a panel and a montage never stood still for 3 s; end cards measured 2 to 8 s.

### Frames, transparency and what a viewer may trip over

2026-12-04. `check_video` now also decodes every frame of the picture once, at 160 pixels across, with each frame's time. Two new problems make a video NOT READY, and only on the evidence of framx's render record:

- **Frames missing.** The file holds fewer frames than framx rendered. A change made after the render can cut the end short or drop frames and still pass `adopt`, which lets the length differ by up to 0.15 s. The check says how many frames are missing and where: a gap in the frames' times, or the end. A file with more frames than the render made is measured, not refused.
- **A transparent region drawn opaque.** After an adopted change, the file must still show the picture under an overlay wherever the overlay's picture is transparent. For each overlay with transparency, three of its frames (just after it starts, its middle and just before it ends) are drawn again through framx's lossless range preview. The overlay is also drawn alone over black and made opaque: mid grey where its picture is transparent, after its own filters, so a glow counts as drawn. In blocks of 4x4 pixels, the rest of the picture is matched to the redrawn frame by a least-squares colour mapping, so a grade passes. The transparent part counts as drawn opaque when half its blocks differ by more than 12 levels and it differs, on average, 3 times as much as the rest of the picture. The check skips the comparison, and says so, when the timeline's filters apply to the whole picture or when a file the timeline draws has changed since the render.

Six more things are measured. Each is reported with where it is, and none makes a video NOT READY:

| Measurement | How |
|---|---|
| a single colour | 0.5 s or more where 99.5% of the frame, leaving out the captions, is within 8 levels of its median colour, with no colour clip, title card, fade or fade-through-black transition there |
| exposure or tint jumps at cuts | over the frames 0.5 s either side of a cut between two pictures, past any transition, the mean luma ([`motion.exposure`](../../src/framx/motion.py), black 0 and white 1) changes by 0.2 or more, or the mean colour offset by 0.05 or more |
| flicker | the mean luma goes up and down in turn by 4 levels or more, 8 times in a row |
| text contrast | the WCAG contrast of a text overlay against the picture around its letters, in its middle frame drawn again without the text. Each point of the picture takes the better of the text's colour and the black outline framx draws around unboxed text, since WCAG counts a narrow border as part of the letter. The worst tenth is reported, and below 3:1 is marked too low. Text with its own background is left out |
| text in AI-generated pictures | OCR reads, twice a second, the clips and overlays whose `.made.json` says AI-generated; lines framx drew are left out, and a line read twice or more is listed for review |
| an opaque overlay on a flat ground | a picture overlay with no transparency, drawn with no blend mode or key filter, whose border is one flat colour around a picture that is not: it may have lost its alpha |

The new cases are 6 s of the test-pattern footage (1280x720, 30 frames a second). The two problems are planted by changing the rendered file and calling `adopt`, as an agent's last-resort fix would; their controls are clean changes adopted the same way:

| Case | Change adopted after the render | Result | Picture checks |
|---|---|---|---|
| end cut short | the file trimmed to 5.87 s | NOT READY: 177 of 180 frames, missing at 5.90-6.00 s | 0.15 s |
| frames dropped | frames 90 to 93 removed | NOT READY: 176 of 180 frames, missing at 3.00-3.13 s | 0.15 s |
| badge flattened | the file replaced by a render with a copy of the badge, a PNG with transparency, that is black where the badge is clear | NOT READY: drawn opaque, black, at 1.40, 3.00 and 4.57 s | 1.58 s |
| moving badge flattened | the same, with the badge moving | NOT READY, the same | 1.68 s |
| re-encoded | encoded again, smaller (CRF 30) | READY | 0.14 s |
| badge, re-encoded | the same, with the badge | READY | 1.34 s |
| badge, graded | a warm grade: contrast, saturation, gamma and colour balance | READY | 1.41 s |
| moving badge, graded | the same grade, with the badge moving | READY | 1.61 s |

Where the badge is transparent, the clean changes left the file within 1.6, 3.4 and 5.4 levels of the render drawn again, on average over that part, and the rest of the picture within 2.7. The flattened files differed there by 125 and 150. The threshold of 12 levels lies between them. The badge in these cases is a PNG. In a separate run, flattening the same badge as a ProRes 4444 clip, whose alpha ffmpeg decodes at 12 bits, and as a VP9 WebM clip with alpha was caught too, and a smaller re-encode of each passed, within 1.5 levels.

Each measurement has a planted case. It counts as found when the measurement names a span containing the planted one, give or take 0.15 s at each end:

| Planted | Reported | Picture checks |
|---|---|---|
| 1 s of black in the footage at 2-3 s | a single colour: black for 1.0 s at 2.00-3.00 s | 0.11 s |
| a cut at 3 s to the same footage brightened | an exposure jump at 3.00 s (2.50-3.50 s): brighter, mean luma 0.50 to 0.82 | 0.11 s |
| every other frame brightened at 2-4 s | flicker at 2.00-4.03 s, 60 changes of 12 levels on average | 0.13 s |
| white "Summer sale" at half opacity over a washed-out picture, 1-5 s | contrast 1.8:1 at 1.00-5.00 s, too low | 0.32 s |
| dark grey "Night shift" over a darkened picture, 1-5 s | contrast 2.0:1 at 1.00-5.00 s, too low | 0.35 s |
| a clip whose `.made.json` says AI-generated, lettered "OPEN 24 HUORS", at 0-4 s | 'OPEN 24 HUORS' at 0.00-4.00 s | 1.00 s |
| a logo saved on a white ground, as an overlay at 1-5 s | overlay 1 at 1.00-5.00 s sits on a flat white ground | 0.15 s |

Eight clean controls are rendered by framx. All are READY:

| Control | Measured | Picture checks |
|---|---|---|
| a freeze frame | nothing | 0.11 s |
| a black title card | nothing | 0.11 s |
| a hard lighting change at a cut | an exposure jump at 3.00 s: darker, mean luma 0.50 to 0.13 | 0.11 s |
| a graphic flashing in a corner, three frames on and three off | nothing | 0.19 s |
| a full-frame opaque overlay | nothing | 0.19 s |
| white text at the top edge, over the colour bars | contrast 8.4:1 | 0.28 s |
| white text over the washed-out picture, at full opacity | contrast 12.0:1 | 0.36 s |
| a small handle at 40% opacity in a corner, faint on purpose as a watermark often is | contrast 1.6:1, too low | 0.35 s |

The 43 earlier cases give the same verdicts and name the same problems as before: 32 of 32 defects caught, 11 of 11 clean clips READY. In 8 of them the caption or sound message places its problem up to 0.1 s differently, splits a caption line differently or counts slightly differently (494 clipped stretches against 514); the picture checks do not write those messages. They gained measurements only where the picture shows something: the four dead-air cases, whose 3 s gap is black, report black for 3.0 s and a tint change of 0.05 at each edge of it, and the two still-card cases report the card as one colour for 15.5 s. In all, the check caught 36 of 36 planted problems, passed all 23 clean clips and placed each of the 7 measured plants.

**Contrast stays a measurement.** The planted cases measure 1.8 and 2.0:1, and the watermark control 1.6:1. The check cannot tell text that is faint on purpose from text that is faint by mistake, so no threshold refuses the planted cases and passes the watermark. Without the watermark, 3:1 would separate the planted cases from every other control and held-out title, the lowest of which measures 4.6:1. Counting framx's outline matters for light text: by the text's colour alone, the white text over the washed-out picture measured 1.1:1 and the text at the edge 1.2:1, though both are plainly readable.

**Held out.** Ten clips that agents delivered in two earlier test runs were checked as clean clips, each with framx's records of it where framx made it. No threshold was set on them. There were two briefs: an 18-second short from a TED talk with an AI-generated radio still and AI-generated dance footage, and a 12-second motion graphic made with code. Each was edited without framx and with framx, and in the second run also with framx 0.3.0.

| Clip | Verdict | Picture measurements | Picture checks |
|---|---|---|---|
| dance, run 1, without framx | READY | a tint change of 0.08 at a cut | 0.30 s |
| dance, run 1, framx | READY | a tint change of 0.07 at a cut; title contrast 4.6:1; 3 marks read in the radio picture | 2.72 s |
| motion graphic, run 1, without framx | READY | nothing | 0.16 s |
| motion graphic, run 1, framx | READY | nothing | 0.15 s |
| dance, run 2, without framx | NOT READY: wrong caption words | tint changes of 0.07 at two cuts | 0.27 s |
| dance, run 2, framx | READY | a tint change of 0.06 at a cut; title contrast 13.7 and 5.5:1; 7 marks read in the radio picture | 3.89 s |
| dance, run 2, framx 0.3.0 | READY | a tint change of 0.08 at a cut, and a cut from a dark shot to a brighter one (mean luma 0.13 to 0.38); 6 marks read in the radio picture | 3.13 s |
| motion graphic, run 2, without framx | READY | nothing | 0.32 s |
| motion graphic, run 2, framx | READY | nothing | 0.15 s |
| motion graphic, run 2, framx 0.3.0 | READY | nothing | 0.15 s |

Neither new problem came up. The one NOT READY verdict comes from the caption check that was already there. That check also made the first dance edit without framx NOT READY until it stopped comparing a caption's words with words the caption before it shows: it had paired the first word of "And the minute they left the room," with "his desk", the last words of the caption before. Neither Whisper nor Apple's speech model hears that "And", but the check reports words a caption shows in place of the speech, not words it adds. The marks in the radio picture are its dial numbers and a few letter-like shapes that OCR read as "BD", "BO", "TID" or "lID", listed for review as intended. The titles' contrast was measured again after the measurement began counting framx's outline, a change made for the bench's own text cases.

**Check time.** On the 43 earlier cases the picture checks took 0.17 s on average and 0.30 s at most; the whole check took 8.6 s on average, against 8.8 s in the run before this change. Most of the added time goes to drawing frames again: 1.3 to 1.7 s to compare an overlay's transparency, about 0.3 s for text contrast, and about 1 s to read text in an AI-generated picture. On the three held-out dance edits whose framx records name AI-generated pictures, the picture checks took 2.7 to 3.9 s. Each clip's time is in [`check/results.json`](check/results.json) as `picture_s`.

### Sound stopped while it is still loud

2026-12-05. Without framx's record the check cannot see the cuts, so it looks for sound that stops abruptly: a fall of 30 dB within 10 ms, from no more than 12 dB below the voice's median level. Until this change each such stop was reported as speech cut inside a word. In the 0.4.0 release evaluation ([`EDITING.md`](EDITING.md)) that flagged seven cuts in clips of one TED talk. Measured on the talk, with each word's sound placed by framx's index, none of the seven falls inside a word (each cut's numbers are under `cuts_flagged_mid_word` in [`agents/release-0.4.0.json`](agents/release-0.4.0.json)). Four of them, at three cuts, stop on quiet sound: 14 to 22 dB below the loudest 10 ms of the word before and at most 6 dB above the quietest 10 ms of the pause after it, yet within 12 dB of the voice's median level, where the rule counted sound as voice. The other three stop on louder sound that framx's timing gives to no word. Nobody listened to tell what it is.

Each stop is now judged by the sound just before it. Its last 20 ms, which reach past the few milliseconds of fade a renderer puts at a join, are compared with the loudest 5 ms of the half second before (the fall) and with the quietest 10 ms of the 185 ms before those 20 ms (the rise). A stop that has fallen 12 dB or more and risen 6 dB or less ends a tail that has faded, and passes. Any other is reported as sound stopped while it is still loud, with how far it fell or rose. The message no longer says a word was cut, which the sound alone cannot show.

| Clip | Stop | What the talk has there | Fall (dB) | Rise (dB) | Now |
|---|---|---|---|---|---|
| ted-linkedin-framx | 3.15 s | 30 ms after the sound of "chance." ends | 14.3 | 1.3 | passes |
| ted-linkedin-framx-r2 and ted-linkedin-v0.3.0 | 6.08 s | 83 ms after "go." | 18.4 | 1.8 | passes |
| hybrid-drawing-v0.3.0-r2 | 5.51 s | the end of the sound of "lesson." | 14.0 | 4.0 | passes |
| hybrid-drawing-bare-r3 | 4.15 s | 75 ms after "drawing,", in a 0.22 s gap that never drops below -21.5 dBFS, faded out by the agent over 30 ms | 8.0 | 2.8 | flagged |
| hybrid-drawing-v0.3.0-r3 | 5.55 s | 60 ms after "lesson.", on sound 13.6 dB above the pause's quietest 10 ms | 3.8 | 15.2 | flagged |
| ted-linkedin-v0.3.0-r3 | 24.93 s | 134 ms after "mistakes.", on sound 17.8 dB above the pause's quietest 10 ms | 11.6 | 14.8 | flagged |

The thresholds were set on these seven stops and on the stops in the benchmark's planted cases; the nearest of the seven lies 2 dB from a threshold. They were then tried on cuts made at known places in the TED talk. For 425 words drawn at random, each with at least 80 ms of sound, there were four cuts inside the word's sound, up to six from the end of its sound to 250 ms after it (at least 30 ms before the next word), and two in the next word, each with no fade, a 5 ms fade and a 30 ms fade before digital silence. The old rule flagged 79% of the cuts inside a word and 12% of those after a word whose sound had faded (its last 10 ms at least 15 dB below the word and within 6 dB of the pause's quietest); the new rule flags 74% and 4%. It passes some cuts inside a word whose sound has already fallen, as at a closing consonant, and still flags some cuts just after a word, whose last 20 ms reach back into it. On the benchmark's own talks, read with no room, the two rules hardly differ: 68% of the cuts inside a word flagged by both, and 2% against 1% of those after a faded word.

Run again with this change, every case keeps its verdict and the kinds of problem it reports: all 36 planted defects NOT READY, all 23 clean clips READY, the 7 measured plants placed, and the ten held-out clips as before. The nine stops that 0.4.0 called a cut inside a word are reported at the same times as loud stops: the four cuts inside a word after framx (three by a rise of 9 to 26 dB, one within 1 dB of its peak), the four places where dead air was put into the speech (a rise of 14 to 25 dB) and one in the Mandarin case with clipped sound (a rise of 11 dB). The check took 6.9 s on average over the 76 cases, against 7.8 s in the run before.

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
- Each planted picture case shows its defect plainly, in one test-pattern clip. Subtler defects, and other kinds, are not measured.
- Frames missing and the transparency comparison need framx's render record, so they cover framx's renders and the changes adopted after them, not files framx did not render. The comparison looks at three frames of each overlay, so a change confined to other frames passes.
- Text contrast assumes framx's own outline, black and 6% of the type size, and reads one frame per overlay. Over a picture that changes, the text may read better or worse at other times.
- Text in AI-generated pictures is read only where framx's record names the picture, so the dance edits made without framx were not read. OCR misses stylised lettering and reads some marks as letters, and a line read only once is not listed.
- Tint changes at cuts between different sources are common in montages, as the held-out dance edits show. They are reported for a look, not as problems.
- In a file framx did not render, a cut is judged by its sound alone, and its thresholds rest on seven real stops from one talk. A cut inside a word whose sound has already fallen 12 dB passes, and a stop under music or noise that has not faded is reported.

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
