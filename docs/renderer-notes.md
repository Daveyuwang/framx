# Renderer notes

These notes describe how framx composites transparent media, reads numbered frame sequences and renders frame-range previews. They also record the measurements and agent runs that tested these paths. In the agent runs, v0.3.0 means the v0.3.0 release, made before the package was renamed to framx.

## Rendering

The renderer uses the bundled FFmpeg's filter graph, rational frame times and a 48 kHz stereo mix. It decodes a VP8 or VP9 input with libvpx when the input's video stream declares alpha. Overlays, clips and held frames keep transparent and partially transparent pixels. A still picture whose alpha channel is opaque all over counts as opaque. Every `overlay` filter names its layer's colours as straight. Left to guess, FFmpeg 9 takes them as premultiplied when another picture in the graph is, and draws the layer 16 levels too dark. A media overlay's filters run before the result is fitted into its box. Audio effects run on the retimed and looped track, so a fade or delay continues through a loop seam.

A camera move over a photo starts from one picture that is already scaled, coloured and cut to the area that the camera reaches. When the file stores one colour for four pixels, the colour stays at that size and lies on every second pixel, where `perspective` expects it. The picture goes through 4:4:4 on the way. FFmpeg 9 ignores the position of the colour when it converts RGB straight to 4:2:0, and on Apple silicon it can crash there at an odd height.

Footage whose pixels are not square is scaled as it is read, and the rest of framx works with that size. As in browsers, one side grows and the other stays, so 720×480 with 40:33 pixels becomes 872×480. [HTML standard on anamorphic video](https://html.spec.whatwg.org/multipage/media.html#concept-video-intrinsic-width) The `filters` of a clip or an overlay still run on the picture as the file stores it. This keeps crops and corrections that an earlier edit wrote in pixels.

Media overlays default to `normal`. For `multiply`, `screen` and `add`, the renderer converts HDR to SDR before blending and computes each channel in display-referred, non-linear SDR RGB. Let `D` be the opaque backdrop and `S` the straight source colour, each scaled from 0 to 1. Multiply gives `B = D × S`. Screen gives `B = 1 − (1 − D) × (1 − S)`. Add gives `B = min(1, D + S)` per channel. The output is `D + A × (B − D)`, where `A` is source alpha × overlay opacity × fade. Each layer sees the layers already drawn below it. [W3C compositing equations](https://www.w3.org/TR/compositing-1/#blending)

The blend path premultiplies straight source colour at 16-bit precision for resizing, then restores straight colour for the blend. It applies the matte at full chroma resolution before subsampling to the 4:2:0 output. Regression tests compare decoded pixels with the equations over light and dark backgrounds. They also change the hidden colour of transparent pixels before resizing, exercise HLG VP9 alpha and compare a range preview with the corresponding full-render frames. FCPXML carries the native blend mode and opacity, including mode 8 for Add. OTIO stores the mode in the clip’s `metadata.framx.blend` field for importers that use it. [Apple FCPXML blend adjustment](https://developer.apple.com/documentation/professional-video-applications/adjust-blend)

A two-second CLI export handed an Add layer from a numbered PNG sequence to an alpha video at frame 10. The final frame of the sequence and the first frame of the video had identical RGB values at the transparent, half-covered and opaque swatches. The FCPXML passed the version 1.9 DTD with mode 8 on both layers. OpenTimelineIO 0.18.1 reopened both clips with their mode, opacity and frame ranges intact. Import into Final Cut Pro is not verified.

The renderer reads numbered PNG and WebP files through FFmpeg's `image2` demuxer. Each sequence declares its number pattern, first number, frame count and rational source rate. The normalizer checks every declared frame's dimensions and pixel format. Preview, full render and project export use the same ordering. A nine-frame PNG and WebP probe at 30000/1001 fps read frame 5 exactly with `-start_number 5 -start_number_range 1`. Removing frame 4 made FFmpeg return success after just four frames in both formats. framx therefore checks that every declared frame exists before encoding and counts the frames FFmpeg delivers. The timeline records the identity of every frame file, and a render or export fails if a frame changed after the timeline was prepared. [FFmpeg image2 documentation](https://ffmpeg.org/ffmpeg-formats.html#image2-1)

On an Apple M5 with 24 GiB of memory and bundled FFmpeg 9.0, the following paths decoded the same 60 synthetic RGBA graphics frames at 1280×720 and 30 fps. The test compares all decoded alpha samples and the RGB values of visible pixels with the original arrays. Each timed render composites the source over navy and encodes with the same libx264 settings. Render time is the median of three runs in rotating order. Creating the 327,223 bytes of input PNGs is common to every path. The timings illustrate this two-second, flat-colour workload under shared machine load. [Reproduction script](../eval/sequence_bench.py)

| Input | Prepare once (s) | Extra bytes | Render (s) | Max alpha error (0–255) | Max visible RGB error (0–255) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Direct PNG sequence | 0 | 0 | 0.225 | 0 | 0 |
| Lossless WebP sequence prepared from PNG | 1.389 | 43,690 | 0.197 | 0 | 0 |
| FFV1 intra, BGRA | 0.342 | 214,051 | 0.236 | 0 | 0 |
| ProRes 4444 | 1.222 | 4,294,867 | 0.259 | 1 | 2 |
| H.264, YUV 4:2:0 | 0.212 | 14,368 | 0.202 | 255 | 94 |

Both PNG and lossless WebP preserved every visible colour channel and alpha sample in this fixture, so framx reads whichever sequence the author supplies directly. Project export packages ProRes 4444 MOV media at the source frame rate for FCPXML and OTIO. AVFoundation on the development Mac decoded ProRes 4444 with alpha. It reported a missing decoder for QuickTime Animation and for PNG-in-MOV. The PNG or WebP sequence remains the pixel-exact source. H.264 remains suitable for opaque delivery.

## Range previews

A range preview renders output frames `[start, end)` on the full timeline's clock, so overlay animation, subtitle events, clip transitions and looping audio keep their timing. A range that starts inside a dissolve includes both of its sources. The preview builds a graph for the contributing spans only. It seeks numbered frames directly and uses source timestamps and preroll for a forward, normal-speed video clip. Reverse playback, tracking, arbitrary filters and animated crops can need earlier frames.

Whole-program loudness, ducking history and stateful FFmpeg filters can depend on samples outside the range, so the audio path mixes the whole timeline on a cache miss. A sound edit receives the full mix before slicing. Picture-only edits can reuse cached float PCM for audio tracks without custom filters. The shared preview cache retains up to 1 GiB of recently used mixes. A larger mix lasts for its preview. Active previews keep their own file references when another preview evicts a mix.

MP4 previews play in the native review app. FFmpeg can read the lossless H.264 MOV previews for exact comparisons of the rendered 4:2:0 pixels and float PCM. AVFoundation on the development Mac could not decode that lossless H.264 profile. Tests compare the samples and frames through a dissolve, subtitles, waveform, loop and final one-frame range.

A ten-minute edit of the 960×720 AV1 TED source used a 320×240 output at 30 fps, a muted source and a revised text overlay near the end. Rendering all 18,000 output frames took 119.76 s. Previewing frames 17,940 to 18,000 took 2.44 s. FFmpeg reported 35,462,006 compressed video packet bytes and 18,005 frames decoded for the full edit, versus 595,259 bytes and 223 frames for the preview, including timestamp probes. All 60 decoded output frames matched byte for byte. This was one run on the shared development Mac under load. [Reproduction script](../eval/range_bench.py)

## Saves that encode only the change

A 2-minute, 1080p, 30 fps edit of a real talk has 12 shots, 40 written subtitles and 4 titles. Changing the words of one title changes 90 of its 3,600 frames. The nearest keyframes are 500 frames apart, so framx encodes 500 and copies 3,100. On an Apple M5 the save took 3.4 s. Encoding the whole movie took 19.3 s.

A 5-minute, 720p, 30 fps cut of one take has 89 burned-in caption lines and 2 titles. Each edit in this table starts from the one above it. The times are for `edit_video` with its comparison and check on the same Mac. Before this change, framx copied frames only up to the cut and from the next shot on.

| Edit | Frames encoded | Time | Frames encoded before | Time before |
| --- | ---: | ---: | ---: | ---: |
| Cut a 3.5 s sentence | 467 of 8,894 | 9.8 s | 6,217 | 24.8 s |
| Take 2.4 s off the start | 501 of 8,821 | 10.0 s | 3,571 | 18.8 s |
| Cut two passages | 1,015 of 8,586 | 11.5 s | 6,086 | 24.8 s |

*Paris after rain* is a 14.5-second film of four shots, 1536 × 640 at 24 fps. We ran the script behind the [0.8.0 test](../eval/results/0.8.0/README.md) again with 0.11.0 on an Apple M5, three times. The test added the closing title and the hiss. A full render took a median 2.38 s. Removing the hiss with the picture protected took 0.23 s, or 0.82 s with the comparison, and the decoded picture stayed identical. All six proposals that also brought back the deleted title were rejected.

## Findings from the first briefs

The December 3 pilot used Claude Sonnet 5.5 at xhigh effort with the historical runner from commit `87deb0c`. The runs shared the historical runner's writable Python environment. One arm installed Pillow in it. Subsequent runs now give each arm a private environment from the same dependency pins.

All four agents delivered a 1280×720 file. Each output was remuxed and checked without its edit record. The hybrid bare run drew a caption between 6.20 and 7.80 seconds that the checker flagged against the speech. This table counts checker findings. The pilot did not include a blind audiovisual judge.

| Brief | Arm | Wall time (s) | Decoded frames | Duration (s) | Integrated LUFS | File-only findings |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Kinetic data | Bare | 694.5 | 360 | 12.0 | −16.0 | 0 |
| Kinetic data | v0.3.0 | 591.7 | 360 | 12.0 | −16.1 | 0 |
| Hybrid dance | Bare | 897.8 | 540 | 18.0 | −16.0 | 1 |
| Hybrid dance | v0.3.0 | 503.6 | 540 | 18.0 | −15.5 | 0 |

- **Kinetic graphic.** The v0.3.0 agent encoded all 360 graphics frames into a silent video, then repeated the full encode to adjust sound synchronization and fix overlapping text. It made three full timeline renders plus a dry run.
- **Hybrid short.** The v0.3.0 edit put the real speaker, a generated radio still and generated dance footage on the timeline. To make the music sound like a radio, the agent separately rendered a WAV with high-pass, low-pass, compression and gain. Replaying the final edit with the original song and that filter chain on the track eliminated the intermediate WAV. All 540 decoded picture frames matched the historical edit. Both mixes measured −15.5 LUFS over 18 seconds. The decoded audio differed by 0.0063 RMS on a full-scale float scale. The original filtered the complete song before trimming and encoding the WAV.

## Three-arm pilot with native sequences

Claude Sonnet 5.5 at xhigh effort completed each brief once with bare tools, v0.3.0 and candidate `6bb3041`. Each run had a private Python environment. All arms received the same brief and source material. The runner allowed three concurrent edits on one Mac. Tests and the long-video measurement also used the machine, so elapsed time includes contention. [Benchmark runner](../eval/agent_bench.py)

| Brief | Arm | Wall time (s) | Full renders | Decoded frames | LUFS | File-only findings | Input / output tokens (k) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Kinetic data | Bare | 579.2 | 4 | 720 | −16.3 | 0 | 2,696 / 66 |
| Kinetic data | v0.3.0 | 785.0 | 4 | 360 | −17.1 | 0 | 4,531 / 87 |
| Kinetic data | Candidate | 790.1 | 5 | 360 | −16.0 | 0 | 4,400 / 84 |
| Hybrid dance | Bare | 1,296.9 | 3 | 540 | −15.7 | 1 | 8,092 / 136 |
| Hybrid dance | v0.3.0 | 658.3 | 3 | 540 | −14.2 | 0 | 1,602 / 58 |
| Hybrid dance | Candidate | 833.9 | 4 | 540 | −14.3 | 0 | 3,887 / 76 |

All six files decoded at 1280×720 and ran for the requested 12 or 18 seconds. Full renders count completed whole-timeline encodes, including drafts. The bare counts come from the shell transcripts. The tool-arm counts come from MCP render calls and their returned outputs. Source asset generation, contact sheets, dry runs and audio-only passes are excluded. Input tokens include cache reads and writes.

All three graphics showed one departure under the old schedule and three under the new one. The candidate used its numbered PNGs directly. It regenerated all 360 source frames for three revisions and made five full timeline renders. It used zero range previews on either brief. The editing skill now has a step for previewing a local change. That step and the later VFR seek optimization postdate the pilot.

All three hybrid edits showed the speaker, radio and dancing feet. File-only QC flagged the bare edit’s opening caption at 0.10–1.00 s. It displayed “As” where both speech recognizers heard “after”. The two tool-assisted edits passed. The spoken-content judge compared each pair twice with the order reversed. It preferred v0.3.0 to both alternatives in both orders, citing the school’s concern as context for the dance. Its votes split between bare and candidate. The judge received transcripts. Visual assessment used sampled final frames, and the supplied generated assets were reused in every arm.

## Ten-minute closing caption edit

One Claude Sonnet 5.5 agent at xhigh effort used candidate `5a7500f` in a private environment. Its brief was to change “First draft” to “Revised ending”, preserve the rest of the edit and deliver the timeline and MP4. The muted, 30 fps project was ten minutes long. The brief left the render order open. The loaded framx skill instructed the agent to preview a local change before delivery.

| First corrected picture returned | Full delivery render finished | Total wall time | Full renders | Range previews | Dry runs |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 80.635 s | 77.780 s | 200.325 s | 1 | 0 | 1 |

The agent inspected the ending after encoding the delivery. It saved exactly the requested text change. An independent full render from the original timeline with that one substitution matched all 60 decoded delivery frames from 598 to 600 seconds byte for byte. A separate lossless preview of that interval matched the previous lossless full-render reference. QC flagged three still spans in the source footage. The run measured time to first inspection for this edit. A comparison of preview-first and full-render-first workflows needs both timings on the same brief.

## Paired ending-edit experiment

Two fresh Claude Sonnet 5.5 sessions at xhigh effort used commit `eadbc53` for the same ten-minute caption edit. Both briefs asked the agent to inspect an image of the corrected caption. The shared framx skill already instructed both agents to preview a local change before rendering the full edit. The second brief repeated that instruction explicitly. The runner supplied each brief as the user message and inserted it into the appended system prompt, so the second agent received the extra reminder twice.

Randomization placed the standard brief first. The sessions ran serially on the same Mac with separate edit folders, Python environments and framx caches. The runner read the source once before starting each clock.

| Brief | First corrected image (s) | Full render returned (s) | Total wall time (s) | Full renders | Range previews | Dry runs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Standard | 79.748 | 77.344 | 209.379 | 1 | 0 | 1 |
| Extra preview reminder | 20.034 | 81.101 | 224.746 | 1 | 1 | 0 |

The first-image clock stopped when a tool returned an image showing “Revised ending”. The agent with the standard brief inspected the completed delivery at 599 s. The agent with the extra reminder inspected frames [17940, 18000) before starting its delivery render. Both timelines changed only the requested string. All 18,000 decoded video frames and the full silent PCM track of each delivery matched a fresh reference rendered from the original timeline with that substitution.

In this pair, the agent with the extra reminder saw the revision 59.714 s earlier and finished 15.367 s later. The standard run retried QC on the delivery file alone. The reminder run indexed the source and repeated QC with it. Each brief ran once, and the agents chose different QC steps, so the timings describe these two sessions only.

## Comparing two deliveries

`framx diff` works on decoded pictures and sound, so it needs no index or render record.

- **Picture.** Frames are compared on a grid of RGB tiles. A picture that must stay fails on a visible change. Decoded checksums that differ without a visible change give `unknown`.
- **Sound.** The stereo mix is compared in blocks of 20 ms. With AAC on the same clock, a weak isolated difference needs a change beside it on the same channel, or a clean change of gain. After a trim moves the AAC frames, or when another encoder made one of the files, small differences need support over 200 ms. A large change counts in a single block. A steady delay of up to half a second is reported on its own, and so is a new level of the whole mix.
- **Moved details.** `move_region` uses [OpenCV template matching](https://docs.opencv.org/4.x/df/dfb/group__imgproc__object.html) on grayscale frames. The patch needs 12 pixels on each side and a standard deviation of 6. A correlation below 0.96, or a second peak within 0.05 outside two pixels, gives `unknown`. A move of at least one pixel never passes with no shift. One call takes up to eight checks, on movies of the same size and constant frame rate.
- **Highlights.** The report picks up to three changes and shows at most 2.5 seconds of each side. Hints in `--focus topics.json` choose them, as in `[{"track":"mix","at":3.25,"label":"Room sound"}]`.
- **Reuse.** When framx renders again, it can copy the stream that did not change. It checks the digest of the earlier file and the identity of every source first. Adopted files, drafts and old records without a digest are encoded again.

## DaVinci Resolve import

DaVinci Resolve 21.2.1 (free, macOS) imported two FCPXML 1.9 and two OTIO timelines from framx. The larger edit was 640 × 480 at 30 fps. Both imports produced a 233-frame timeline. Ten frames from Resolve’s H.264 exports were compared with the same frames of the framx render. A and B below are numbers burned into the two source videos. These renders used the 0.4.3 exports with the SRT kept separate.

| Output frame | framx render | Resolve FCPXML | Resolve OTIO |
|---:|---|---|---|
| 0 | A 30, padded | A 30, centered 12 px higher | A 30, same offset |
| 15 | A 45, kite, subtitle | A 45, kite 40 px right of its box, narration picture visible in the bars | A 45, large centered kite |
| 38 | A 68, kite, subtitle | A 68, kite darker than the reference | A 68, large centered kite |
| 75 | A 105, voice over music | A 105, narration picture in the bars | A 105, black bars |
| 82 | A 112 and B 66 dissolve | Both source numbers present, framing differs | Dissolve present, with the source labels overlapping |
| 90 | B 78, sequence frame 0 | B 78, sequence starts, crop leaves exposed edges | B 78, fitted picture, large overlay |
| 106 | B 102, sequence frame 16 | B 102, overlay advances | B 102, large overlay advances |
| 145 | B 161, music after speech | B 160, exposed edges | B 160, fitted picture |
| 168 | Held A 150 fills the frame | A 150 with bars | A 150 with bars |
| 208 | Title still | Title matches | Title matches |

The FCPXML mix kept the voice and the music duck. Matching the source waveforms against the decoded mix gave a music gain of −5.3 dB at 0.90–1.25 s and +6.7 dB at 6.70–7.15 s. OTIO played both tracks at approximately 0 dB in those windows. The render also includes framx’s final loudness pass.

Resolve imported the separate SRT as one editable subtitle on each 30 fps reference timeline. Both caption inspectors showed “What these things have in common” from 00:00:00:15 to 00:00:02:12, matching the SRT’s 0.500 s start and 2.400 s end. In both viewers the caption appeared on frame 15 and disappeared on frame 72.

A second native FCPXML render used an audio element for narration taken from a video and an explicit scale on a fitted picture. The narration picture disappeared and the focused crop and held frame filled the canvas. The waveform comparison recovered the same voice and music gains as in the first FCPXML render. The one-frame retiming difference and the overlay blend differences remain visible in the native comparison.

The 0.4.4 FCPXML export expresses the caption offset as a percentage of the fitted picture height. In the 640 × 480 edit, the 360-row picture occupied rows 72 through 431 in both the framx and Resolve renders on all 78 frames before the dissolve. The 0.4.3 Resolve render placed it on rows 60 through 419. A second native import matched the same edges with 320 × 180 and 1280 × 720 source clips.

Resolve and Final Cut Pro read the position of a picture in different units. Both fit the picture to the frame and scale it around its middle. [Final Cut Pro](https://developer.apple.com/documentation/professional-video-applications/adjust-transform) moves it by hundredths of the frame’s height in both directions. Resolve then takes only the share of that distance that its fitted picture has of the frame’s width, or height. The Resolve renders of the 640 × 480 edit fit this rule. The padded picture needs −3.33 to move 12 px, and the focused crop is 1.5 px off. The square kite, whose fitted picture is 480 px wide, belongs in columns 127 to 199 and appeared in columns 168 to 239. A picture with the frame’s shape sits in the same place in both apps, which had hidden the difference.

Exports now contain one FCPXML file for each app. A test lays the source pictures by each rule and compares them with the movie’s own frames, for crops that follow a subject, push-ins, cameras, padded pictures and overlays. In 209 random edits with sides of 360 to 640 px, all 5,160 compared pictures were within 4 px of their place. The renderer crops at even pixels, and a push-in enlarges that step. On 24 December 2026, 118 project files from 59 edits were also checked with `xmllint` against Apple’s definition of FCPXML 1.9, and all are valid. They hold 2,228 keyframes for following crops, push-ins, cameras and overlays that move, with retimed clips, dissolves, split edits and sound levels. The keyframes and the new Resolve file have not been opened in an editor yet.

The smaller edit used a gray PNG over two stills, with Multiply for the first second and Screen for the second. Its native size was 320 × 180 at 10 fps. All three original files were present. Resolve’s FCPXML render showed Media Offline in both halves. The OTIO render showed flat gray across the join, obscuring the title. With the importer defaults, the Quick Exports were 256 × 256, at 10 fps for FCPXML and 30 fps for OTIO. The cause of the offline stills is unresolved.
