# Architecture

[Project home](../README.md) · [Timeline reference](timelines.md) · [Benchmarks](../eval/README.md)

The agent chooses the passages, shots and music. framx gives it a searchable index of the source files, renders the timeline it writes, and measures the finished video. A review can change the current cut and supply preferences for the next one.

```mermaid
flowchart LR
    S[Source files] --> I[Index]
    I --> A[Editing agent]
    A --> T[JSON timeline]
    T --> R[Render]
    R --> C{Check}
    C -->|Findings| A
    C -->|Ready| V[Human review]
    V -->|Edits| T
    V -->|Saved preferences| A
```

## Continue an edit across interfaces

[Chat and terminal](agent-workflow.md) use the same calls. `headless.py` selects source ranges or reads an existing request. It keeps the movie version as a string, checks the source identities and applies replacements to the saved request. The editor’s **Shots** and **Timeline** share one draft and one undo history. A clipboard handoff identifies the saved movie and version without embedding session keys.

`delivery.py` renders to a private staging folder, decodes the streams, verifies the frame count and publishes to fresh files. The saved record points back to the original sources. A full check records editorial findings separately. A plan uses a private record so a dry run leaves the user’s delivery directory untouched. `local_cut.py` shares this path for sample and range edits.

`recut.py` turns a cut, new order or new speed on a finished movie into a new timeline from the original sources. It works on the saved request and its normalized form, writes no files and refuses what a timeline cannot express. `headless.py` then falls back to the delivered file and says why. Pictures can only move by whole frames, so titles, pictures and written lines move by as many frames as the shot under them. Studio saves and chat cuts split a camera move with the same `timeline.camera_piece`.

`timeline_diff.py` compares two saved requests item by item. It matches clips, titles and sounds by what they show or play, and uses the normalized timelines to ignore a value that is only written differently. It reads and writes no files. `delivery.py` puts its rows in the reply and in the record. `review.py` logs those of each save in Studio, for **What changed** on the page and for the agent's `feedback`.

`subtitle_tracks.py` reads subtitle files and keeps the tracks a viewer switches on. Each track holds its lines as written and a note of which shots, narration and cards played at those times. Every normalization compares that note with the current cut and works out where the lines play now, so a cut, a trim in Studio, a revert and a rewritten timeline need no code of their own. A line belongs to the narration it is said with, else to the shot that speaks, else to the picture. The renderer adds the tracks to the finished file without touching the other streams, turns off the one ffmpeg would show and reads each track back.

`hand_edits.py` finds changes saved in the app that a new edit would lose. An agent often exports to a new file from the timeline it remembers. The module looks for saved movies cut from the same footage, rebuilds their earlier versions from the record’s history and reports each change that the new edit still has the old way. It stores nothing and never blocks an export.

`drafts.py` keeps changes made in Studio before they are saved. `kept-draft.js` sends only what differs from the saved version. Each draft is filed under the timeline it started from, so it opens again with that version, also after someone goes back to it. An agent learns that a draft exists and when it was last edited. When it makes the next version, there or in a new file, `drafts.py` finds the changes that version lacks, `timeline_diff.places` says what each item became, and `carry-draft.js` lays the changes over it in the page.

`live-layout.js` shows a draft in a shape that its saved edit does not have. `review.layout` plans it with the code that a save uses, then answers with the part of each shot in view, the place of each layer and the look of the captions. The page draws from the answer and stores none of it, except where the user moves a layer. A save plans again from the draft. A newer draft ends the planning of the one before.

`origin.py` names the edit behind a file that is used as footage. A new timeline can play a finished movie, or ffmpeg can replace its sound and copy the picture. The packets of a copied picture keep their SHA-256, so the module compares it with the saved movies of the same size and length. It reads the packets without decoding them and stores nothing.

`saved_comparison.py` stores the previous movie’s identity, those timeline differences, playback windows, rule results and coverage with the local record for a new revision. It verifies both movies before returning the comparison. The editor binds its byte-range requests to the checked file identities and reuses the proposal player in read-only mode.

`passages.py` numbers sentences against the whole source. Search changes which numbers are visible. A transcript ID combines the source identity, words with fixes and sentence boundaries. Selecting sentences in chat or in Quick cut uses the same guarded times. Consecutive numbers form one continuous source range.

`phrasing.py` uses the local audio level to subdivide long passages where the recognizer missed punctuation. It accepts a pause only between adjacent word midpoints, preserves word timestamps and correction keys, and adjusts the sound edges used for cutting. The caption builder respects these boundaries unless they split a word or keyword. Opening older long transcripts for editing can run this pass once under the index lock, without another transcription. An updated transcript ID invalidates stale selections.

`fillers.py` finds “um” and “uh”. Whisper leaves most of them out and stretches the words beside them over the gap, but it writes them down when its prompt holds a few. The module listens again with such a prompt, and once more to words that last too long to be one word. It aligns this text with the transcript and measures each sound outward from its steadiest vowel. It then plays every cut to Whisper and compares the words on both sides. The list is kept with the index, where it also corrects the edges of the words beside each sound for cuts, captions and checks. Text, numbering and word times stay as they are, so corrections and transcript IDs remain valid.

`kinetic.py` draws motion titles on the timeline clock. The editor preview and partial renders carry the same local frame offset. A wave with `sync="mix"` reads the stereo mix on the global output clock. Analysis uses a finite history before each frame. A seek can therefore recover the same frequency levels without drawing earlier pictures. The app accepts a fresh soundtrack through a picker handle that expires when the file changes or the app closes. Export writes ProRes media for the moving picture, title markers and the design metadata in OTIO.

`framing.py` applies per-size framing to a copy of the saved request. `auto_frame.py` decides where a crop can fill the frame, for shots and for B-roll over them. `layers.py` finds a place in the new frame for titles, logos and small pictures. `film.py` prepares a finished movie that has no edit. It finds the cuts, dissolves, fades and black bars in one decode at a very small size, gives each shot a clip and has `screen_text.py` read the text in the picture. The edit keeps where that text stands beside the path of each crop, so a crop leaves it whole in every later size. An optional proof sheet renders individual frames on the original clock. `versions.py` preflights all sizes against the saved frame count, renders each from the same request, compares the mix and reports partial results. The app tracks one export per master and local transcript jobs in `app_jobs.py`. A tab can rejoin while the local server runs. Completed movies survive a restart, in-flight progress does not.

## Index the source

**Speech.** Whisper large-v3-turbo runs on the Apple silicon GPU through MLX. framx cuts audio into roughly 60-second chunks at quiet points and decodes without conditioning on earlier text. This avoids repeated-phrase loops observed on the project’s test talks. The 8-bit model reuses the audio encoding for decoding and alignment. Batching eight windows saved 12% in one test but needed 900 MB more memory. [Precision and speed measurements](../eval/runs/ASR.md)

**Word boundaries.** Whisper’s end time can precede the end of the sound. On three talks, the median gap was 0.09–0.17 seconds. framx measures where each word’s sound starts and ends and stores the quietest 10 ms point between words. The cut planner uses those points to trim a pause without cutting a final syllable.

**Languages.** Three 30-second samples establish the main language. An explicit `language` overrides detection. Chinese and Japanese captions use character timings and Apple’s NaturalLanguage word breaks. Dialogue detected in another language appears separately in the transcript so the agent can subtitle it. Cloud verification during indexing and supplied name spellings are English-only. The pipeline has no speaker labels. Accuracy measurements cover two English talks and a synthetic Mandarin reading. Japanese coverage comes from unit tests.

**Shots.** PySceneDetect finds shot boundaries on the CPU while the GPU transcribes. Grayscale footage uses brightness changes to detect cuts. Apple Vision tags each shot’s midpoint with scene labels, visible text, people and faces. An agent can find the slide that names a product or inspect a contact sheet before choosing B-roll. One decoding pass also measures each shot: camera pan and shake from dense optical flow, sharpness ranked against the video’s other shots, and exposure. The shot list states these in words, for choices a contact sheet cannot settle. With the optional `visual` extra, indexing also turns a few frames of each shot into vectors with Google's SigLIP 2, run with MLX on this Mac, so `search` can rank shots by a description in English or Chinese, in one video or across a folder.

**Music.** Spectral flux, tempo estimation and bass and chord changes locate beats and likely downbeats. Bar comparisons in harmony, timbre and level identify sections that recur. The tracker supports 3/4 and 4/4. Tests cover four released tracks and three synthetic tracks. Section and chorus estimates have synthetic ground truth only.

## Render the timeline

The picture and sound share one output clock. Each clip ends on the frame nearest its cumulative end time, preventing rounding from building up over many cuts. FFmpeg composites the picture, and framx mixes at 48 kHz starting on the matching sample. `mute_at` keeps silent parts in seconds of the recording, so a cut or a speed change takes them along. `timeline.silenced` gives their times in the movie to the checks, which then expect the silence. Adjacent clips that continue the same source passage play as one stretch of audio.

| Part | Implementation |
| --- | --- |
| Framing | A fixed crop uses the agent’s focus point. A following crop fills the frame around the one or two people a shot is about, or around what draws the eye in a crowd or a view, moves smoothly inside a shot and jumps with the first picture of the next one. It widens when it would cut those people, or a title or caption in the footage. Slides and screen recordings stay whole. The full check holds the crop to the same rule. The edit keeps the path in seconds of the recording, so later versions, previews and checks draw the same crop. Other footage, a longer stretch or another frame shape is tracked again. The Apple Vision helper (`look.swift`) stays open for half a minute after a shot, so a film with many shots starts it only a few times. |
| Blurred faces and areas | Apple Vision looks at ten pictures a second (`faces.swift`), and closer, in overlapping parts, where small faces show. `hide.py` links the faces from look to look inside a shot, covers gaps of up to a second and keeps what it found for every five seconds of a file. The blur is laid over the footage's own picture before anything crops, scales or grades it, and its strength follows the size of the face. A mask on every plane leaves the values outside it untouched. When a chat points at a place in the finished movie, `footage.py` finds which part of which file shows there. Studio lays areas over its live picture and shows the rendered movie where faces are hidden. |
| Slow motion | `smooth.py` lists when each picture of the footage is due and works out which two each frame lies between. `between.swift` draws the new ones with Apple’s frame rate conversion, and FFmpeg does it where that is missing. The result is a movie with one picture for each frame of the shot. The renderer reads it in place of the recording, so crops, colors and hidden areas work as on any other shot. |
| Captions | `spoken_words.py` lists the words a timeline plays, with their times. `captioning.py` makes cues of up to two rows from them, broken at pauses and phrase boundaries. Rows are measured with the selected font. Cues end with their clip. Custom ASS scripts can use the rendered word timings. |
| Captions and text in the footage | `screen_text.py` compares two small pictures a second and picks the moments where something new stands still. Apple Vision reads those (`titles.swift`), and framx keeps the result for every two seconds of a file. It first watches only the rows where captions go, and reads the whole picture where text shows there. It works out where each line of text shows in the finished frame. Captions that would cover it go, together with their neighbours, to the place that covers the least text and the smallest part of a face. The record of the render keeps these places. |
| Graphics | Numbered PNG or WebP frames play as clips or overlays with their alpha, read at their declared rate and brought to the output rate. An overlay can move along an eased path, loop, change speed or draw above the captions. Blend modes and pictures with alpha are composited at full chroma resolution before the 4:2:0 output. |
| Color | HLG and PQ inputs are converted to SDR BT.709 for rendering, thumbnails and Vision analysis. The conversion was compared with Apple’s on HDR test material derived from SDR footage. Native iPhone HDR captures and HDR output are outside that coverage. Each clip, card and picture is converted to BT.709 video levels before it is joined to the next, so a range has the same colors as the whole cut. The export names these colors, so players do not have to guess them. A source that does not name its colors is read as players read it: BT.709, or BT.601 for SD. JPEG stills are converted to BT.601, which every image viewer assumes. |
| Sound | framx measures loudness using EBU R 128, sets music a chosen number of decibels under speech and ducks it as requested. A look-ahead limiter reduces peaks. The render report gives the shortfall when peak limiting prevents reaching the target loudness. For timing, J and L cuts shift clip audio edges with a 5 ms crossfade, whereas pinned cues resolve from source moments after clip placement and beat snapping at sample precision while music and unpinned narration stay on the output clock. |

`dry_run` reports the computed frame counts before encoding. A range preview uses the output timeline’s clocks for captions, overlays and audio. Each render record keeps digests of what each clip, overlay and line of text draws over its span of output frames, so the next render or dry run to that file names the frames that may differ. [Timeline examples](timelines.md) · [Frame comparisons and benchmarks](renderer-notes.md)

A save copies the frames that stay the same. `partial.py` digests what covers each frame relative to its shot, so a shot that a trim has moved still matches. An ordinary shot counts from the first picture of its recording, so the rest of a long take matches after a cut in the middle. `media.shown` works out which picture of a recording FFmpeg puts on each frame, and `captioning.on_frames` places captions on those pictures. It takes the matching stretches from the earlier movie between two keyframes, encodes the others as range renders and joins them. The new file is kept only if every packet and stream header in it is the expected one. Otherwise the whole movie is encoded. The digests cover the output size and rate, the framx version, the FFmpeg build and every source file, so a change to any of them encodes everything too. After an update, `render.unedited` compares the two timelines themselves. A picture or a mix that the edit leaves alone is copied whole.

FFmpeg opens every shot of an encode at the start and holds up to 25 pictures of each. An edit with more than about 24 shots in 1080p, or 6 in 4K, is therefore encoded in parts that end at straight cuts, and `partial.py` joins them in the same way. A video filter over the whole timeline, a waveform, `max_bytes` and a chosen `codec` still need a single encode.

## Compare two deliveries

`revision.py` decodes each delivery with the bundled FFmpeg. It reads presentation times and frame checksums, builds a 96 by 54 RGB grid for every frame, measures edges in a central patch up to 256 pixels square and compares 48 kHz stereo in 20 ms blocks. The grids and sound use temporary memory-mapped files. Movies of one length share a clock. When the length changed between two framx movies, `timeline_diff.aligned` reads from their timelines which stretches show the same moments. `revision.py` compares the pictures and the sound of each stretch at its new place and lists the rest as cut, added or replaced. The timelines only say where to look. The verdict comes from the decoded files. Without two current records it accepts a distinctive head or tail edit. A visual delay estimate never shifts the audio to match.

An edit in chat copies most of its frames from the movie before it. `partial.unchanged` reads the encoded packets of both files and finds the keyframe groups that are the same byte for byte. They decode to the same pictures, so `revision.py` decodes only the other groups, and the subtitle check reads only the lines on them. A line that was not found before is read again. The sound is always decoded in full. A comparison of two files that you name decodes everything.

`frame_notes.py` resolves frame numbers and points against a saved version. The UI, CLI and MCP use the same output clock. `media.output_frame` decodes the requested tick. `displacement.py` uses matching native grayscale pixels to check a requested translation of a distinctive region on the same clock. Each selected frame is decoded once per movie. Ambiguous matches remain inconclusive.

`verify.py` validates explicit revision rules and evaluates them against the observations. An uncertain alignment preserves the entire review window. A matching record alone cannot verify decoded output. The CLI and MCP use the same report. The app pairs excerpts on both clocks and gives priority to sustained violations. A proposal pins the saved version, draft, material, constraints and delivered files. A repair reuses the original comparison base. Acceptance rechecks identities under the app lock and rolls back the movie, subtitles, word timings and history on a write failure. The technical check remains separate.

## Visual self-review

The Assistant sends one request with the saved version or draft. The normal proposal turn can answer a question, return an edit, or request a frame check with the selected agent. The server offers frame checks only to supported agents on eligible cuts when the client allows them. A feedback request returns a timestamped observation without staging a change. A picture lock permits feedback and blocks visual changes. The server takes the goal from the request or the recorded brief.

A frame check uses the same private proposal workspace as an edit. `review_frames.py` samples the saved MP4 or an exact draft render by frame number. `self_review.py` offers a short list of edits tied to those samples. Only validated values reach the timeline. `review_agent.py` runs the selected vision CLI in a separate temporary directory with one JPEG and no framx tools. Neither the original production prompt nor the default MCP tool list includes this workflow.

For the original brief, `review_intent.py` screens a short, simple timeline locally. `review_preview.py` uses the export graph to sample alternatives without encoding them. One blind vote includes the original. A vote must cite a visible difference and report no risk. The in-memory cache binds decisions to the input versions, draft, brief, agent, effort, rules, options and sampled pictures. A final export must match the voted preview. The first-cut checkbox authorizes only the original run’s designated output. Reopening a run only reads events.

A named short title can get more reading space. The reviewer measures the glyphs on the actual export clock. For a verified title-only change, the encoder can composite the two title regions from the clean render over the first cut. It copies the original mix and encodes the picture once. It never patches an earlier patch. The offer must preserve at least 0.99 native SSIM on every frame outside the text rectangles. On a narrow crop, sustained motion near one side can justify shifting the crop while keeping the zoom.

The [authored-cut experiment](../eval/results/0.9.3/README.md) is off by default. With `FRAMX_REVIEW_ALTERNATIVES=1`, an empty first search lets the reviewer check one or two normal-speed shots. It can shorten a named title at one edge, cut earlier to give the ending more time, or show more of a cropped shot. The cut keeps both source ranges. Widening keeps the crop anchor. A request to show scale can justify a full view with a blurred surround in portrait. These choices use the same preview, vote and export checks. A rejected preview or vote ends the review.

With `FRAMX_REVIEW_ALTERNATIVES=camera`, the [camera experiment](../eval/results/0.9.3/camera/README.md) checks the direction of a requested pan or tilt against optical flow across 17 local samples. It can shift the opening crop along the same path when the final crop stays fixed. The last preview must stay within four RGB levels on average. The vote sees five matched moments and must cite a visible change in the first half. The usual export checks still apply.

For a new direction, one call can stop at the current cut or request a change. A second, independent session sees the two renders in random order and must prefer the candidate at a changed frame without reporting a risk.

Both routes check frame times, decoded audio, the changed span and delivery findings. If removing a title changes local detail, framx checks the surrounding picture separately. For an unobstructed swap of muted shots it matches each moved frame to the original. The app requires explicit acceptance. The CLI and opt-in MCP tool write only to a fresh destination.

## Check the rendered file

Apple Vision reads the visible captions, and Whisper transcribes the render’s own audio. For a native edit with only explicitly labelled music, silent picture sources and captions off, the checker can skip speech recognition. It reports the omission and still checks the picture and mix. If their words differ, a second speech model listens to the disputed line. framx uses the configured cloud listener or Apple’s SpeechTranscriber on macOS 26. Without a second listener, disputed lines stay flagged. A supplied name gets the same second listen.

The check also looks for captions that outlast a cut, unreadable captions, bad timing, words cut short, distortion, dead air, still pictures under speech, untranslated lines and framing errors. A cut inside a word counts only when the piece it takes away can be heard: more than 20 dB under the speech around it, or below −50 dB, is a pause that the transcript gave to the word. Against the render record, it counts the frames the file lacks and, after an adopted change, redraws frames through the lossless range preview to find overlay areas drawn opaque where they were transparent. One decode of every frame at 160 pixels across also measures stretches of a single colour, exposure and tint jumps at cuts, and flicker. Further measurements give the WCAG contrast of text overlays, text read inside AI-generated pictures and opaque overlays on a flat ground. Measurements never hold a video back. For a crop that trims the top or bottom of a face, it can inspect the uncropped source to measure how much the output kept. The result includes the findings an agent needs to revise the timeline. [Check evaluation and known misses](../eval/runs/CHECK.md)

## Learn from review

The review log records which words, clips, captions and settings changed. Preferences are grouped by purpose, usually a platform. Explicit defaults can take effect after one review. An inferred rule needs a second video or user confirmation. A saved reference cut carries the user’s reason for keeping it. Checks also record recurring types of unresolved findings as lessons. [Review workflow](README.md#keep-preferences-for-later-edits) · [Memory evaluation](../eval/README.md#review-memory)

## Runtime and source map

The local browser app, CLI and MCP server call the same editing code. MCP supports stdio and loopback Streamable HTTP. Transcription, rendering and checks run on the Mac. Agent tool results go to the agent’s model provider. The optional cloud listener receives short audio stretches and spelling hints. The optional generator receives a prompt and any input pictures supplied for that request. [Integration settings](setup.md#optional-services)

| Area | Source |
| --- | --- |
| Indexing, shots and speech cuts | [index.py](../src/framx/index.py), [motion.py](../src/framx/motion.py), [visual.py](../src/framx/visual.py), [edit.py](../src/framx/edit.py), [fillers.py](../src/framx/fillers.py) |
| Ranges worth cutting, for search | [moments.py](../src/framx/moments.py) |
| Timeline, compositing and sound | [timeline.py](../src/framx/timeline.py), [sequence.py](../src/framx/sequence.py), [render.py](../src/framx/render.py), [partial.py](../src/framx/partial.py), [sound.py](../src/framx/sound.py) |
| Captions and titles | [spoken_words.py](../src/framx/spoken_words.py), [captioning.py](../src/framx/captioning.py), [caption_presets.py](../src/framx/caption_presets.py), [screen_text.py](../src/framx/screen_text.py) |
| Material records and linked shots | [records.py](../src/framx/records.py) |
| Checks and preferences | [timeline_checks.py](../src/framx/timeline_checks.py), [capcheck.py](../src/framx/capcheck.py), [feedback.py](../src/framx/feedback.py), [lessons.py](../src/framx/lessons.py) |
| Folders, the shared lock and JSON files | [storage.py](../src/framx/storage.py) |
| Agent and terminal interfaces | [server.py](../src/framx/server.py), [cli.py](../src/framx/cli.py), [init.py](../src/framx/init.py), [doctor.py](../src/framx/doctor.py) |
| App, agent runs and review | [app.py](../src/framx/app.py), [runs.py](../src/framx/runs.py), [review.py](../src/framx/review.py), [browser UI](../src/framx/ui/) |
| Export and optional services | [export.py](../src/framx/export.py), [cloud.py](../src/framx/cloud.py), [generate.py](../src/framx/generate.py) |
