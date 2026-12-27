# Continuing after a person's cut

**No difference found.** Claude Code kept every cut that a person had made, with framx 0.14.0 and without it. framx took longer at the median and won one of three blind reviews. Three videos are a pilot, so this page supports no claim for either side.

| | Claude Code alone | With framx 0.14.0 |
| --- | ---: | ---: |
| Cuts by hand still in place | 18 of 18 | 18 of 18 |
| Turns that delivered | 12 of 12 | 12 of 12 |
| Four turns for one video, median | 17.4 min | 20.5 min |
| Pairs that a blind model reviewer preferred, of 3 | 2 | 1 |

[Every turn, check and review](handoff.json)

## What each video went through

| Step | Who | What |
| --- | --- | --- |
| 1 | Agent | Cuts three named passages of a talk, with a title and captions |
| 2 | Person | Takes a sentence out of the second passage |
| 3 | Agent | Changes the title only |
| 4 | Agent | Makes a vertical version |
| 5 | Person | Takes the third passage off both files |
| 6 | Agent | Corrects one word in the captions of both files |

Each agent turn was a new session in the same folder. The prompts were the same in both arms and never named framx. They did say that FFmpeg and Whisper were available. The person was a script. It cut in Studio when the movie had a framx edit, and cut the MP4 itself when it had none. The prompts after a cut told the agent that the user had trimmed the file.

## What happened

| Video | Claude Code alone | With framx | Turns that rendered with framx |
| --- | ---: | ---: | ---: |
| Water sampling | 26.8 min | 23.0 min | 0 of 4 |
| Intern interview | 17.4 min | 20.5 min | 0 of 4 |
| Rice University speech | 11.0 min | 6.7 min | 4 of 4 |

- **An MP4 was enough to keep the cuts.** The agents matched the trimmed movie to the original recording, found where it had been cut, and encoded only the seconds around the change.
- **framx was often not used for the cut.** The agent loaded framx's skill in all 12 turns, but in two videos it made the first movie with FFmpeg. Those movies had no saved edit for later turns to open. The mention of FFmpeg in the prompt may have contributed. We did not test that.
- **One video was made with framx throughout, and it was faster.** Its three revisions took 279 seconds against 506. One video cannot show whether that would happen again.
- **A caption outlived its words.** In that video, the cut in Studio removed “ask, why climb the highest” from the sound. The agent had written that subtitle line itself, and the full line stayed on screen. The agent reported it and left it alone. Claude Code alone dropped the words when it made the vertical version. Studio takes such words out of the line in the code after 0.14.0. We did not run the comparison again.

## Method

- **Setup.** Claude Code 2.1.358 with Opus 5.6 at xhigh effort. The framx arm had the released 0.14.0 package, its MCP server and the plugin's skills. Only the plugin's launcher was replaced, to keep the edits in a separate library. Neither arm read the owner's personal instructions. One conversation ran at a time, in random order of arms.
- **Rules.** The tasks, measures and stopping rule were written down before the first run, in a file that was not public. Equal numbers of kept cuts meant no larger study. No run was repeated or left out.
- **Place of the cut.** In Studio the script stopped about half a second early, so the framx side lost “ask,” and kept “mountain?”. The words that the check looks for were gone on both sides.
- **Kept cuts.** Six checks per video and arm look for the removed words in the sound of each later file. A passage that was present matched the recording at 0.80 or more, and a removed one at 0.29 or less. The limit was 0.5.
- **Review.** Opus 5.6 compared frames of both final versions without knowing the arms, in both orders. It agreed with itself on all three pairs. It could not hear the sound, and it is the model that made the movies.

One thing changed after the first video. An agent had overwritten an unrelated file in `/tmp`, so the later prompts asked both arms to keep temporary files in a folder of their own. In the first video both arms had used the same temporary folder, one after the other.

**Limits.** Each video ran once per arm. All three recordings had appeared in framx's development or demos. Cutting is the only kind of change the person made, because a plain MP4 allows little else.

**Footage.** [Water sampling](https://www.usgs.gov/media/videos/usgs-road-measuring-water-quality-plumtree) and the [interview](https://www.usgs.gov/media/videos/center-stage-video-series-alexander-bissell-ad) are from the U.S. Geological Survey. The [speech at Rice University](https://commons.wikimedia.org/wiki/File:President_Kennedy%27s_Speech_at_Rice_University.ogv) is NASA footage in the public domain.
