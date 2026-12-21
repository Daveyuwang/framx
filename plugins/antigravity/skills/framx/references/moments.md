# Choosing a Moment

`search` with `ranges` 1 to 3 (`--ranges N` in the shell) finds the part of the footage worth cutting. It returns up to that many distinct source ranges for a query, best first, and one contact sheet with a row per range: its opening, decisive and ending pictures. Use it when you know what you want to show, such as an action, a reaction or a short line, and need to know where it happens and how much of it to take. Use ordinary search (`ranges` 0) to read the matching sentences and shots with their context, as when you cut a longer passage of speech with `plan_cuts`.

## What a candidate says

- **The range:** its source times and length, and what found it: the words that matched, Vision labels or text on screen, the picture model, or its action alone when nothing matched. A range that takes all of its shot says so.
- **Inside the shot:** how much footage of the same shot is left before and after the range. These are its handles. The line notes a shot end that is a cut the index missed.
- **Decisive:** the decisive time, the moment that best shows the query, and what chose it.
  - For a sentence that matched, the words decide. The range holds the sentence, or only the words that matched when the sentence is too long for a 10 s range, and the action while they are said when both fit. It opens and ends in the pauses around the words it holds and never takes words of another sentence. The decisive time is the centre of that action, or else where the matching words start.
  - For other matches, the action decides, helped by the picture model when the `visual` extra is installed. The range runs from where the motion rises to where it settles, with 0.7 s on each side, 2 to 10 s long. A shot with no action gives its middle 3 s. A shot over 20 s can give other moments of itself, each 10 s or more from the others.
- **Camera:** still, steady or shaky; a pan or tilt with its direction and speed when it holds one way for most of the range; a zoom in or out, with how much larger or smaller the picture ends. The same line says where the action rises and settles or peaks, or that there is none.
- **Speech:** the seconds of speech inside the range and the sentences it holds. A partial sentence names the first and last of its words inside the range. An edge that would cut into a word moves into the pause beside it, and an edge that still cuts one names the word, where it sounds, and the times that keep it or drop it. A video indexed with speech off says so.
- **Similar:** other takes of the same moment, each with its range and decisive time.
- **Clip:** a timeline clip with the absolute source path, `in` and `out`, ready to paste.

## What the measurements miss

framx measures motion at up to 15 frames a second in a picture 320 pixels wide, so its times are good to about 0.1 s.

- A hard cut the index missed is found, and the range stays on one side of it. A dissolve or a fade is not a hard cut, so a range can cross one.
- A camera that moves forward or back reads as a zoom in or out. During a zoom or such a move, the whole picture reads as action, so the range and its decisive time can follow the camera instead of the subject.
- Vision labels and text on screen belong to a whole shot, not a moment. A shot found by its labels takes its range from its strongest action, which need not show what the label names.

## With the `visual` extra

Without the optional `visual` extra, search finds moments only by what is said, Vision labels and text on screen. A query that matches none of them finds nothing in a folder. In one video, the reply offers its strongest action instead, as its first line says; like `shots`, search waits for the measurement `index_video` leaves running. The extra adds the picture model:

- It finds the shots that look like the query, and the reply gives its score.
- For a match that no sentence found, it scores two pictures a second up to 10 s on each side of the match. The decisive time becomes the picture that looks most like the query during the strongest action, or, when no action shows such a picture, the picture closest to the query. The range also takes the pictures next to it that look like the query.
- Its scores are small numbers, about 0.05 to 0.2. They rank pictures for one query and are not a probability. A candidate that only the picture model found is marked a weak match when its best score is under 0.10 or under half of the best candidate's, and in a folder it comes after the others.
- In a folder, it reads the videos it has not read yet when they have up to 300 keyframes in all. Otherwise the first line names the videos it left out: run `index_video` on them.

## Check the decisive picture

The decisive time is a clue. The contact sheet's pictures are small, 320 pixels wide for landscape footage, so check the moment with `frames` before you cut: give it the decisive time, a time about a second on each side of it, and the opening and ending. If the decisive picture is not the moment, look at more times inside the range and in its handles, then move `in` and `out`. If the action runs past either end of the range, extend that end into its handle when the edit has room.

## False matches

A spoken word can match while the picture shows something else, and the picture model can rank a shot that only resembles the query. A weak match has a low picture score, and the strongest action that stands in when nothing matched has no tie to the query at all. Drop a candidate whose decisive picture shows the wrong subject rather than trimming it. Search again with other words, or look over the footage with `shots`.

## Repeated takes

A candidate lists up to two similar takes under it: the same line said again, the same moment of a shot or, with the picture model, the same kind of shot in another place. The contact sheet does not show them, so look at each take's decisive picture with `frames` before you choose, and read its words with `transcript` over its range when the line matters. Prefer the take whose decisive picture is clearest and whose edges cut no word. Two different lines are always separate candidates, and so are two moments of one long shot.

## Holds

`hold: true` (`--hold`) returns instead the steadiest 3 to 6 s stretch of each shot that matches: the least action and camera motion, zooms included. Its ends leave out action, as when a subject walks out, so a hold can be shorter where little of the shot is still. Use it for a quiet picture under narration, a title or a pause between beats, and check the frames near its edges for anything that moves into the frame. The picture model does not score a hold's pictures, so its score is that of the shot's keyframe.

## Putting a candidate on the timeline

Paste the clip into the timeline's `video` list as it is, or give its `in` and `out` as a cut with `video` and `cuts`. The clip plays its own sound, so add `"mute": true` for a picture under narration or music. Adjust `in` and `out` for the edit's rhythm, and keep the decisive time inside the clip. A range found by its words opens and ends in pauses. Moving an edge of a range with speech can cut into a word, so run `plan_cuts` on the new edges. `check_video` checks the cuts in the render.

From the shell, `framx search VIDEO QUERY --ranges N` saves the contact sheet in the current folder, or in `--out DIR`, and `--json` prints the candidates as data.

## Trimming with handles

Use the handles from the "Inside the shot" line to start earlier on the setup, to end later as the action settles, or to give a transition its frames. A transition blends the last frames of one clip with the first frames of the next for its duration, so extend each edge that has one by up to that duration to keep the range clear of the blend. A beat snap (`"snap": "beats"` or `"bars"`) moves each cut by up to half a beat, so leave at least that much handle at each edge.

Stay inside the shot, and keep `in` and `out` at least 0.1 s from its start and end, where a frame of the shot before or after can sit. `check_video` flags a few frames of another shot only at a cut the index found, so keep clear of a cut the index missed yourself. For a range found by its words, framx looks for missed cuts only up to 5 s from the sentence: look at the far end of a longer handle with `frames` before you use it.
