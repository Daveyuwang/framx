# Design guidelines

[Project home](../README.md) | [Architecture](ARCHITECTURE.md) | [Editing guide](README.md)

framx has two interfaces: the local app (`framx app`) and the review card an agent shows in its chat. This page states the rules both follow, so a later change looks and behaves like the rest. Colours, sizes and timings are defined once, in the `:root` block of [`app.css`](../src/framx/ui/app.css). This page names them and says when to use them. A change that needs to break a rule changes the rule here in the same commit.

## Principles

1. **The words lead.** A spoken clip is shown as the words it plays, and changing the words changes the cut. Visual edits show **Assets** on the left and the selected clip in **Inspector**. Hide Assets to widen the picture.
2. **Show the agent's work.** The user sees what the agent chose, in plain steps with the time each took, in the same script and timeline they edit afterwards.
3. **Review is one step away, never in the way.** A finished clip plays first. **Inspector** waits beside **Assistant**, and **Checks** sits as a compact status pill in the panel header.
4. **Show what the agent learns.** Mark rules inferred from reviews and let the user inspect, pause or forget them. Only an explicit choice counts as user confirmation.
5. **Local first.** The interface says exactly what leaves the Mac.
6. **One job per surface.** Each screen and each card answers one question and has one primary action.

## Where things go

The editor adapts to the cut. Spoken edits use the three-column layout that transcript editors share: script on the left, picture in the centre, a side panel on the right and a timeline along the bottom. Use **Assets** in the same column as the transcript. On visual edits it is the only view on the left. Keep it collapsible on desktop and accessible beside Assistant on a phone. Each region has one kind of content.

| Region | Holds | Keep out |
| --- | --- | --- |
| Top bar | Where you are, undo and redo, the one action that commits | Settings and anything about the draft's timing |
| Assets and script | Source files, the spoken cut and transcript in separate tabs | Settings for the whole clip, or a duplicate list on silent edits |
| Stage | The picture, plus a notice when the picture is out of date | Controls |
| Timeline bar | Transport, draft state, Split, Snap, zoom and Fit. Show target length when set and clip count on spoken edits. | Destructive actions |
| Tracks | One track per kind of thing in the edit, and only the tracks the edit has | Empty tracks |
| Side panel | **Assistant** and **Inspector** tabs, plus a **Checks** status pill in the header | A third permanent tab without an everyday job |

- **A control sits beside the thing it changes.** The transport sits centred on the timeline bar. Visual edits without a conversation open in **Inspector**. A conversation opens in **Assistant**. Respect direct panel links. Selecting a visual clip on V1 opens **Inspector**. Keep playback on the thumbnail and put **Move earlier**, **Move later**, **Remove clip** and source details in **Clip actions** beside the filename. Keep **Restore** visible after removal.
- **One primary button per surface.** In the editor it is **Save and render**. While an agent waits and nothing is edited, it becomes **Done reviewing**. Every other button is a default or quiet button.
- **Keep related values in sync.** Overlay start and end fields show seconds. Position presets sit next to the numeric fields. Editing a coordinate updates the preset without interrupting typing. Picking a preset updates the fields and canvas together. Preserve keyboard focus through both changes.
- **Keep a title's look on one line.** **Colour**, **On a box** and **Bold** follow its size and position. Turning the box back on restores its own colour. Other box colours are a request to the agent.
- **New controls go into an existing region.** A new setting becomes a row in an **Inspector** section, or a new section when none fits.
- **Centre each page around its task.** The library uses up to 1180px. New clip pairs its composer with available sources in 1120px and stacks them at 900px. Use 760px for lists and 640px of content for the review card. Give the page a single heading.

### Entry points and selection

- Keep **Restore backup…** available on Home, even in an empty library. Someone moving an edit already has a project and needs no new brief. Give restore a quiet button and keep backup beside the other export choices in **Inspector**. Show the destination, files, size and any dependency on separate originals before confirmation. Cancel leaves the library untouched.
- Let a first-time visitor play real footage and open an editable copy. Use one composer here and in **New clip**. The first run needs a file, brief and submit. Keep length, count, shape, agent, review and editing mode behind **Edit options** with current values in its summary. Keep permissions and any frame sharing visible before submit. Use agent permissions by default and respect saved choices. Load agent availability separately so a disconnected login never blocks local edits or copying a request.
- Search **Library** by the words in saved exports. Keep the original cue time for sound. For visual matches open a frame displaying the text, even if the cue starts between frames. Retain the search on Back. Keep search terms out of the URL. Suppress stale text after file changes.
- **Quick cut** pairs a source player and trim handles with the ordered ranges. Keep numeric times, keyboard alternatives, undo and a preview of the assembled order. The primary action creates a new file.
- **Select by text** shows actual lines from the local transcript with source playback and a separate ordered selection. Show a hit in the surrounding transcript, with the matching text highlighted. Enter and Shift+Enter step between hits. Keep the search and selection when switching between them on a phone. Distinguish **Keep** from **Remove** in playback and handoff. Strike through excluded lines and make both edges audible with **Play joins**. Confirm before transcribing. Closing keeps the job available. Stopping it keeps existing material.
- **Subtitles** are written lines. A line on one shot follows that shot. Match words to the indexed speech of that shot. A cut takes those words out of the line and Undo restores them. Keep a rewrite by hand through saves and further edits. Keep them distinct from the speech track. From the ST track, focus the wording and seek to a frame showing the line. Preview the edited line with context, keep its request index through a timing change and offer undo. Put the first line under **Text and pictures** until there is a subtitle track. Tracks that a viewer switches on are not drawn on the frame. **Inspector → Subtitle tracks** lists their languages and line counts.
- **Motion title** uses rendered frames from the title’s own design. Keep one set of options for new and existing shots. Preview changes without adding clips to the library. On a new title, **Add audio…** opens the native picker. Show the filename, used duration and a way to remove it. For **Wave**, keep **Move with the soundtrack** across edits and preview against the draft mix. Audio starts on **Play with sound**. An edit goes into the normal undo history.
- **Shots** is an alternate view of the current timeline. Show actual saved frames and per-shot controls for playback, ordering, removal and **Ask**. Keep the playhead distinct from selection. Offer buttons alongside drag and drop. Keep the request text when its selection becomes stale.
- **Copy for agent** is an explicit clipboard action. Keep private paths and requests out of the URL. For revisions identify the saved version. Carry explicit library directory overrides to a new chat without sharing other environment variables. For source selections send the exact version and sentence numbers or adjusted times. Show a selectable fallback when clipboard access fails.
- **Earlier versions** in **Inspector** lists the saves of the open movie, the current one first. Each row closes its changes to a count and uses the same list as **Compare**. Read them only when the section opens.
- **Compare versions** is available for a saved, unchanged pair. Use the same controls as proposal review for playback. Keep acceptance and repair out of read-only review. Distinguish the measured change from the surrounding preview. The split slider needs a keyboard equivalent.
- **Video versions** belongs in **Inspector → Export**. In **Check framing**, render the current draft at the chosen time and keep changes local to one shape. Provide numerical controls alongside dragging. List the outputs, their audio verdicts and a way to open each. Let users cancel and return to active jobs from **Library**.
- After export, **Compare sizes** shows matching frames from the encoded movies. Identify the scope of each check and keep sampling hints distinct from reported problems. Clicking a picture opens only that version. A stale file or pending draft must never silently inherit the old selection. After a placement change, **Compare frames** returns to the same frame in both saves.

## Keep the resting state quiet

At rest a screen shows its content and one primary action. Controls appear when the user points at the thing they act on.

- **Row tools appear on hover, keyboard focus and selection.** Play from here, Move up, Move down and Remove keep their space while hidden, so nothing shifts when they fade in. Screens without hover show them always. A removed row keeps Restore visible.
- **An item's options show only while it is selected.** On spoken edits, a row shows its story beat and any non-default settings or warnings in its head line ("Sound lost its moment, Has alternative, Push in 1.3x, Fade 0.5 s, 1.5x, L-cut 0.5 s, 1 sound"), so no setting is invisible. Amber warnings appear first in that line so truncation never hides them, whereas current final linked shots and default settings stay quiet at rest. On touch screens without hover, the head-line notes sit on a second line below the row tools so warnings remain readable at 390px. On visual edits, show **Timing** and **Framing** for the selected clip above **Whole video**. Pair source start and end times, label the transition and speed, and show duration in the timing summary. Offer stabilization on moving footage, and **Smooth motion** on a slowed clip with too few pictures for every frame. When either changes, ask the editor to render before judging the motion. Show the LUT filename with the grade. Keep story beats, J-cuts and L-cuts, alternative takes, attached sounds, linked-shot marks and removed clips with their clip. The timeline and Inspector use the same numbers until save.
- **Inspector uses collapsible sections, and Checks sits as a header status pill.** Each **Inspector** section is a native `details` element. Closed, it shows its current value in one line ("9:16, cropped", "Push in 1.3x", "2 tracks", "None"), and the line updates as the user types. The app remembers which sections are open, keeps **End card** hidden on visual edits unless used, and names the project-export section **Export**. Per-clip camera moves live in **Framing** (labelled **Framing, clip N** when the script is visible). The controls include **Add camera move**, **Start** and **End** boxes with corner handles and ease-spaced path dots, `X`/`Y`/`Zoom`, **Swap**, **Move ease**, `Start`/`Land`, **Preview move**, **Remove move**. **Blur** follows **Framing**. It hides faces or areas of one clip, and **Apply to all clips** appears when the others differ. Draw areas on the recording's own picture, where they stay when the shot is cropped or zoomed, and show them in the player at once. Keep the saved picture on screen while the draft hides faces, because only a render finds them. An area can be small, so put its handles around the corners and leave its middle free to drag. Keep the picture unobstructed at rest. Place compact **Crop on canvas** and **Safe area** controls in the upper corner. Show handles on hover, selection or keyboard focus. In addition, **Format** pairs **Keep in frame** with keyboard nudging and numeric `X` and `Y` fields, and notes any clip whose own camera framing stays unchanged. When the user picks another shape, **Fill** shows what framx would use in chat, usually **Auto**, and the player and the save lay the video out the same way. A title or picture moved in that shape stays there and keeps its place in the saved one; **Sound** keeps **Show clip N** and **Keep at fixed time** on pinned tracks. A link that needs a control ("Show audio track 1", "Show clip 4", **Edit framing**) opens its section and focuses the control. **Checks** sits as a compact status pill in the side-panel header: quiet **Ready** with a green dot when passing, muted **Checks** when unchecked, or amber **N issues** when findings need attention; clicking toggles the Checks view and deep links (`#/clip/<id>/checks`) still open it directly. Use one **Assistant** field for questions, visual reviews and edits.
- **Frequency decides visibility.** A control used in most sessions is visible. One used sometimes lives in a section or on the selected row. A rare one, or one that is hard to express as a control, is a request to the agent in the composer.
- **A new visible control has to earn its place.** Before adding one to a resting state, name the control it outranks or replaces.
- **Nothing moves under the pointer.** Selection happens on click or keyboard focus, never on mousedown. A menu opens beside the thing clicked, after the layout has settled.
- **Edits happen in place.** A popover holds a short list of actions for one word or one item. A word muted there stays in the script with a line through it, and the selected clip lists each muted part as a button that gives the sound back. Leaving a clip asks nothing, because its unsaved changes are stored. The only confirmation dialog is the browser's own, for changes framx could not store.

## State and feedback

**New clip** offers a description alongside library videos under **Starting point**. A description requires a brief and hides speech and source-size controls. While a run waits for its first reply, show the conversation and composer without an empty timeline. Reopen it from **Waiting for your reply** on Home.

- **Video Prompts** sits below the description. Keep the summary at **Preview only**. Load ideas on demand. Select a title to change the preview. Keep **Include suggested timing** off unless chosen, and hide it when the brief sets the timing. **Copy prompt** copies a draft without changing the form. A slow, failed or closed preview must never block submission or change the number of clips.
- **Keep assets separate from the cut.** The native picker keeps files in place. A file drop copies bytes to the local Assets folder. Describe both before import. Only placement changes the movie. Provide direct **Insert**, **Overlay** and **Audio** buttons for touch and keyboard. Preview original media independently of the main player. Show a rendered motion clip like any other source.
- **Preview the active edit.** Play the saved movie until the first change. For ordinary cuts, switch to **Live draft** on the same playhead. Draw the latest words and pictures over the original sources. In a new shape, ask framx for the layout it would render and draw that. Ask for the framing of new shots and of another fill too, and for the caption lines when the speech moves. The chip reads **Fitting the new shape…** or **Framing the shots…** until the answer is there, and editing goes on meanwhile. Scrubbing, clip playback and the ruler share that clock. Shots begin on the movie’s frames, and a paused playhead shows the frame that the movie has there. Draw text in the size, rows, outline and box it has in the movie. Draw a transition and the look of a shot as the movie does. Start the next shot unseen, so that sound and picture go on through the cut. Keep timing and sound explicitly approximate. For unsupported sources and effects use **Saved video** and keep **Preview changes** available as the rendered proof. Never present old text or sound as a draft.
- **Work on the frame.** Drag a title, picture, crop window or subtitle. Corners resize the selected layer. Use arrow keys for position and plus or minus for size. Centre and margin lines appear while snapping. Alt bypasses them. Escape cancels the gesture. A release commits one undo step. Keep Inspector percentages and the selected track in sync. Place overlapping layers on separate tracks. On narrow screens keep the picture visible while the panel scrolls.
- **Keep guides out of the movie.** Start with **None**. **9:16 TikTok & Reels** and **9:16 Shorts** reserve space for controls and the description. They approximate a phone layout. **Title safe** leaves ten percent around the edge. Guides accept no clicks and never change an export.
- **The draft's state has one home.** The timeline shows unsaved changes and the estimated duration. Enable **Save and render**, **Preview changes** and **Discard** together. After a save, a return to an earlier version or a newer version from an agent, keep the playhead and the scroll. Store each change with the project within half a second. Reopening the version brings the changes back as one undo step and says when they were made. Mark the clip in **Library** and the version in **Earlier versions**. A page without unsaved changes shows the agent’s newer version when the user comes back to it. When an agent has gone on from the version with the changes, a notice above the picture offers to add the changes to its version as one undo step. Never add them unasked, and name what does not fit. If storing fails, say so at the first change. **Preview move** and **Compare in context** keep their range controls for detailed rendering.

- **Edit directly on the timeline.** Drag the edges of V1, T1, ST and free audio tracks to trim. A trim updates source time on media. Word cuts use complete words. A split or a held frame changes no picture. The second part goes on with the zoom or camera move, and the held frame looks as its shot does there. Moving a clip reorders V1. Titles, pictures, subtitles and effects that fit on one shot follow it. Trim them to the part that remains. When their part is cut out, name what left above the picture and offer **Restore item**. Restoring the shot also restores its items. A full-length logo runs to the new end. Items spanning shots, music, narration and what the user has timed by hand in this draft keep their output times. If one of these would start after the video ends, the top of **Inspector** names it and **Show item** opens its settings. The notice scrolls into view unless the user is typing in the panel. Saving and previews stop there. Unpin a connected sound before moving it independently. Keep drag feedback transient with duration and the snap guide. The other tracks hold still until the pointer is released. Release makes one undo step, with all that moved along. Escape cancels. Alt bypasses snapping. Scale the ruler to readable ticks and keep the time under the pointer fixed on Cmd or Ctrl + wheel. When a key or **Checks** moves the playhead out of view, scroll to it. Never scroll under the pointer.
- **Tracks show state without adding empty lanes.** V1 blocks display the clip's story beat, a stacked edge when an alternative exists, and a thin top stripe on non-final linked shots (dashed neutral for preview, solid amber for stale). A1 blocks draw J-cut and L-cut overhangs with a vertical cut tick, and visual-only framing edits keep A1 solid with its rendered waveform. When a shot or a sound is cut, trimmed or moved, its waveform moves along inside the dashed outline. Sound that the saved movie does not have stays blank until the next save. Connected sound blocks and overlay blocks work from both pointer and keyboard; a dashed vertical pin connector appears only while the sound or its owner clip is selected, whereas a lost cue stays reachable as an amber marker.
- **A button reports its own progress.** A button that starts work shows a spinner and the verb ("Rendering…") in place and stays disabled until the work ends. A toast then repeats the action in the past tense ("Rendered."). A failure says what went wrong and what to do next.
- **Agent state is explicit.** "Your agent is waiting" shows in the top bar only while an agent waits for this review. A save tells the agent, and the toast says so.
- **An empty state invites one action**, in a sentence ("Describe a change and an agent makes it, for example…").
- **Colour never carries a state alone.** Green (done, ready), amber (unsure, warning) and red (error) come with words or a mark.
- **Undo covers every edit in the draft**, typed fields included. Focus stays on the history buttons after an undo or a redo.

## Visual system

The app offers **System**, **Light** and **Dark** in Settings. System follows the Mac. In light mode, white panels sit on a neutral grey ground. Dark mode uses four levels of graphite. Use 1px hairlines to separate regions. Keep the video stage dark in both modes.

| Tokens | Use |
| --- | --- |
| `--bg` | The page, the top bar, panes and the timeline band |
| `--panel` | Panels, fields, track lanes and the selected row |
| `--raised` | Buttons, the selected tab, messages, menus and toasts |
| `--hover` | Hover fills |
| `--line`, `--line-strong` | Dividers between regions and rows, and the borders of controls |
| `--ink`, `--muted`, `--faint` | Primary text, secondary text and the quietest text |
| `--accent`, `--accent-hover`, `--accent-soft`, `--accent-line`, `--accent-text` | Selection, primary actions, focus, links and progress |
| `--on-accent` | Label on a primary action, dark on light in dark mode and light on dark in light mode |
| `--marker`, `--marker-text` | Warm orange for selected controls and the playhead, with a contrasting tone for timecodes and icons |
| `--video-track`, `--video-edge`, `--video-selected`, `--title-track` | Video clips, their leading edge and selection fill, and title cards |
| `--green`, `--green-text`, `--green-soft` | Sound tracks, done and ready |
| `--amber`, `--red` and their `-soft` fills | Unsure and warnings, errors |
| `--stage`, `--on-stage`, `--stage-muted` | Picture backing and legible player overlays in both themes |
| `--stage-marker` | Warm orange outline and corner handles for the active Start or End framing box over dark source footage |
| `--track-warn` | Solid amber top stripe on dark V1 blocks for stale or source-changed linked shots |
| `--scrim` | Dark translucent backing for Start and End framing tags and media labels over footage |
| `--r-group` | 14px corners for grouped preferences and the assistant composer |
| `--sun`, `--far`, `--near`, `--lake`, `--ridge` | Original day and night landscape artwork, scoped to each illustration |
| `--mini-accent`, `--mini-audio` | Track samples in the fixed appearance previews |

- **One accent.** Keep surfaces, labels and primary buttons neutral. Use warm orange sparingly for selection and playback. Pair it with an outline, shape or weight change.
- **Underline links in running text.** Clip names that open source reviews need the same cue. Keep navigation and card titles distinct through layout.
- **Keep stage controls legible.** Use light progress fills on a dark track in both themes. Outline the crop window against both bright and dark footage.
- **Explain processed sound at the control.** Keep speech cleanup under Sound when a voice bus is available. Point to Preview changes for the processed mix. The live draft plays source audio.
- **Keep caption styling with the text.** Offer one style selector beside speech or written subtitles. Word effects need timed words. Keep the original text, type size, position and translations editable. Animate the video content on its own clock, including during scrubbing.
- **Tracks keep their colours.** Use charcoal for video, a darker shade for title cards and grey for captions. Keep audio tracks green in both themes.
- **One shadow.** `--pop` belongs to layers that float over content: the word menu, toasts and the status chip. Panels, rows and buttons stay flat.
- **One typeface.** Inter, on whole-pixel sizes from 10 to 28px: 14px body, 13px labels, 15px script words. Memory and Settings use 15px body text, 16px rule titles and 13–14px secondary information. Every time, length and count uses tabular numerals (`.num`).
- **Radii follow size.** 4px for blocks on tracks and word highlights, 6px (`--r-sm`) for rows and options, 8px (`--r`) for controls, panels and menus.
- **Controls are 32px tall**, small ones 26px, row tools 22px.
- **Text contrast is at least 4.5:1** against its own background. `--faint` passes on `--bg`, `--panel` and `--raised` only. On `--hover` or `--accent-soft`, use `--ink` or `--accent-text`.
- **New values become tokens.** Add the token to `:root` and a line to this page. Do not write a new colour, radius or shadow at the point of use.

## Words

- **Name things by what the user sees**, never by how the code is built: "clip", "passage", "end card", "reference cut".
- **A button says what happens when it is pressed**: **Save and render**, **Export project**, **Use as reference**. The same words carry through the flow: **Export project** shows "Exporting…" while it works and "Exported" in its section's summary.
- **Sentence case, no exclamation marks.** An error states the fact and the fix and does not apologise.
- **"framx" is lowercase everywhere**, also at the start of a sentence. Interface controls use English. The shot ideas, timing notes and review prompts inside Video Prompts follow the language of the brief.
- **Separate compact facts with spacing** in tiles, card metadata and comparisons. `facts` in `ui/api.js` sets them out. Use commas in sentences and " / " between breadcrumb levels. Never use a middle dot in either language. `tests.test_studio_files` checks this.
- **Times have fixed formats**: "0:13" for a place in a source, "0:09.0" for a place in the clip, and "9.2 s" for a length, with a space before the unit.
- **Progress and file pickers end with the ellipsis character**: "Rendering…", "Choose a file…".
- **Use standalone icons for familiar controls** such as transport, focus view, undo and redo. Include the accessible name and a title with the shortcut where available.

## Motion

- State changes take 150 to 200ms on `--ease`.
- The live pick is the one authored sequence: while the agent plans, its passages light up one at a time and their clips grow on the video track.
- The spinner, the skeleton and the meter show progress.
- Expand and collapse disclosure rows over 200ms. Let the browser follow the content height and reverse direction on a second click. Use a short fade and 4px of travel for a newly selected panel. Keep repeated updates to the same panel still.
- With reduced motion enabled, switch panels immediately and show the whole live pick.
- Nothing animates for decoration: no motion on load, on scroll or on hovering content.

## Keyboard, touch and narrow screens

- **Everything works from the keyboard**, word-level editing included. Tab order follows reading order, and `:focus-visible` draws a 2px `--accent-text` outline.
- **Focus stays with the thing acted on.** After a move, focus returns to the row’s Move button or the clip’s **Clip actions** button. Removal puts focus on **Restore**. Escape closes a menu and returns focus to its trigger.
- **Native elements come first**: `button`, `select`, `details`, `input type=range`. ARIA roles are for patterns without a native element, such as the tabs.
- **Shortcuts mirror visible controls.** Space toggles playback. On a button or a section heading it presses that. Arrows step one second (one frame with Shift). Count seconds from the requested time, even when it falls inside a frame. Count frame steps on the movie’s frame grid. Move the playhead on every key. If the player is still seeking, show the latest requested frame as soon as it finishes. Use `[` and `]` for adjacent cuts and F for focus view. S splits at the playhead. Focus a track item and press comma or period for a one-frame start trim, adding Shift for the end. Use Alt + Left or Right to move the item. Delete removes the focused item and passes the focus to the one in its place. The last clip stays, and the page says why. After a click it removes the selected item, also when a button on the timeline was pressed since. A text field keeps the key to itself. Press M to mark a detail on the current saved frame. Reuse the paused picture, with an inline note and frame controls below it. Check the saved version at both open and attach. Escape restores the previous time. Keep unsent notes in the composer. Never transfer a note silently to a different version. Escape leaves focus view. Cmd+Z and Shift+Cmd+Z undo and redo. Cmd+S saves and renders. Cmd+Enter sends to the agent. While a row with a fitting alternative is selected, Control+Left and Control+Right switch takes in place. Arrow keys (with Shift for fine steps) nudge the active framing box and **Keep in frame**, and `+` and `-` step framing zoom.
- **Touch gets larger targets.** Coarse pointers get 32px row tools and 44px section headers, framing Start/End toggles, framing corner handles, and modal decision buttons. Keep vertical touch scrolling unblocked over a framing box that cannot pan, and apply scroll margins so sticky mobile tabs never clip a focused section header or control.
- **Three widths matter.** At 1100px the side columns narrow. At 900px the editor becomes one column: picture, timeline, a tab bar, then the chosen pane. At 560px some buttons keep their icon and drop their text, with the name kept for assistive technology.

## The review card

After a render the agent shows a card in its chat ([`review-card.html`](../src/framx/ui/review-card.html), an MCP App).

- **One clip per card.** It answers three questions in order: what was made (picture, name, purpose, length, shape), whether it is ready (checks passed, or how many issues there are and the first three with their times), and what to do next.
- **Two actions.** **Open in editor** is the primary one and **Done reviewing** ends the review. The card never edits. Editing happens in the app.
- **Speak the user’s language.** The language chosen in Settings goes first, then the chat’s, then the browser’s. The words come from `en.json` and `zh.json`, and problems read as they do under **Checks**.
- **Follow the host theme.** Use the host's surface, text, border, radius and font variables when available. Reverse the text and surface colours for the primary action. Keep the stage dark and mark the playhead in orange.
- **It fits a chat column from 320px.** Give the landscape picture the full width. A portrait picture stands beside its text.
- **No inner scrolling, tabs or nested cards.** What does not fit goes to the editor ("and 2 more in the editor").
- **Seek from the card.** Hover to preview. Click to pin a time or use the strip with arrow keys, Home and End. Enter opens at the selected time. A timed issue selects its own moment. Press it again or use Escape to clear the selection. Keep the fallback link and copy field in sync with the selection.
- **Confirm the destination.** Ask framx to open the saved clip in the default browser. A host without tool support can open a link instead. Only confirm success after the requested editor loads. Bound the wait, ignore late replies and offer **Open in browser**, **Copy** and a selectable address on failure or uncertainty. Keep unsaved work safe on repeat visits. If the host blocks tools, the picture can remain still and **Done reviewing** can send a message to the chat.
- **Keep the chat card self-contained.** Styles and script are inline. Request higher resolution samples through the app-only tool. Only the local library can decode the rendered movie directly for a sharp, frame-accurate preview. Use the app theme there.
- **It confirms in place.** After **Done reviewing** the button keeps focus and shows a tick, and a line says "Review sent back to your agent.", or "Passed to the chat. Continue there." in a host that takes the chat message.

## App settings

Use the same sidebar and content widths as Memory. Jump to **Appearance**, **Agents**, **Cloud services** or **Storage**. Keep the three appearance previews in one row. Pair the selection ring with a check mark. Use native radio keys and apply the change without reloading. Save the choice on this Mac so it survives port changes. Leave chat cards under host control.

Put the default agent and its permissions above readiness rows. Preserve permission choices on theme changes. Show access implications before the next run. Disclose versions, paths and setup details on demand. Keep a text label beside each status indicator. Show the model and reasoning effort in the closed row. On expansion replace that summary with two labelled native selectors and **Add model…**. Keep setup problems visible. Put the account, exact model ID, version and executable in **Connection details**. Confirm a save in the row. Failed saves restore the last saved choice and keep unfinished custom IDs. Status checks must leave the controls usable.

In **Cloud services**, show the configured models and only the limits each service uses. Separate local narration from paid speech. Explain what leaves the device, and keep credentials out of the page.

## Memory

Use a section list beside a single working area. At 900px and below, put navigation above the content. Lead with saved choices and keep metrics in Activity. The empty Saved view explains that the agent can learn from reviews and links to existing suggestions. **Add rule** opens the optional manual form. Cancel or Escape returns focus to the button. Never populate a real profile with sample preferences.

- **Prioritize the instruction.** Group related rows and keep the title above the purpose, source and evidence. Update result counts during filtering. Offer **Clear filters** when nothing matches.
- **Keep evidence close to each choice.** Expand the review count to inspect contributing edits. Link only to available clips. Keep a scope label beside each rule.
- **Separate an inference from a decision.** Distinguish suggested, confirmed, inferred and paused rules. Label active inferences **Learned by your agent** and show their supporting reviews. Require confirmation to forget an item. Keep dismissed suggestions recoverable while they still qualify.
- **Preview the actual brief.** The brief and the preview share a selector. A purpose change must not carry an inherited duration into another platform.
- **Protect concurrent edits.** If a rule or suggestion changed after the page loaded, show a recovery message instead of overwriting the newer change. Use a single write for a grouped default.

## Studio modules

Keep a ruler label and its unit on the same line, including the last tick. From about a minute on, the ruler counts minutes and seconds like the transport. When a following shot widens to keep subjects in frame, show the resulting bars in the Format summary. The stage and inspector use the same tracking window.

Keep the saved frame visible until the live source has decoded the requested instant. Show subtitle edits immediately on a temporary backing so the old and new words remain distinct. Hold the preceding source during later draft seeks.

Use native browser modules and local assets. The editor owns the session and undo history. Controllers share that one draft and release their listeners when the screen closes. Keep draft calculations independent of the DOM. The app serves an explicit file list. Keep each module below 800 lines and use `python -m unittest tests.test_studio_files` to check imports, routes and cycles.

## Making a change

Before:

1. Name the surface and the one job the change serves.
2. Find the existing pattern (row, section, popover, toast, notice) and use it. A new pattern needs a shipped product that uses it, tried by hand.
3. Place the control by the frequency rule.

After, in a running app (see the recipes in [`.claude/skills/verify-framx/features`](../.claude/skills/verify-framx/features/README.md)):

- At rest, the screen shows its content and one primary button, and nothing new competes with them.
- Every state the change touches is drawn: empty, loading, unsaved, saving, failed, agent waiting, removed, selected, playing.
- With the keyboard alone, the control can be reached and used, and focus lands where the next key press is useful.
- The app holds at 1440, 900 and 390px wide, and the card at 320 and 560px in light and dark.
- Reduced motion is honoured, and each new colour pair passes 4.5:1.
- Run `node --test tests/ui_draft.test.mjs` and `python -m unittest tests.test_app_http tests.test_mcp_protocol tests.test_revision_workflow`. With the project environment active, Chrome installed and Playwright available to Node, run `node tests/review_card.cjs` and `node tests/editor_browser.cjs`. Keep development captures local.
- Run `node tests/assets_browser.cjs`. Check picking, dropping and placing media, including a Unicode filename. Import alone must leave Save disabled. Reopen the saved tracks and inspect source paths.
- Run `node tests/stage_browser.cjs`. Measure the update on the second animation frame after input, with no render requests. Check title, picture, subtitle and crop controls, the saved mix and picture changes, and reopen the timeline in chat.
- Run `node tests/live_browser.cjs` to compare the live draft with the movie. Check photos, frame sequences, trims, held frames, zooms and transitions, and that the next shot already plays when a cut comes.
- Run `node tests/webkit_browser.cjs` to play a live draft and a comparison in WebKit, the engine of Safari, and to compare the draft’s photos, colors, transparency and blends with the movie. It needs Apple’s compiler and builds `tests/webkit.swift`, which opens the page in a window that stays off the screen.
- Run `node tests/timeline_browser.cjs` for pointer, touch, keyboard and undo paths on V1, ST, T1 and M1. Check a long cut, zoom with wheel and slider, split at a known frame, save and count frames independently.
- Run `node tests/start_browser.cjs`, `node tests/storyboard_browser.cjs` and `node tests/versions_browser.cjs` for first visit, Quick cut, handoff, Shots and export. Check real media, cancellation, reentry from Library and an independent read of the saved timeline. Follow the [headless recipe](../.claude/skills/verify-framx/features/headless.md) for the chat path.
- Run `node tests/version_review_browser.cjs` and `python -m unittest tests.test_version_review`. Open a report, title and subtitle from an export set, verify the selected layer and frame, copy the mark to a fresh CLI process and save one size. Check the unchanged siblings, before and after frames, drafts and stale links.
- Run `node tests/blur_browser.cjs` for blurred faces and areas. Check pointer, keyboard and number entry, the player before and after a save, and the pixels of the saved movie.
- Run `node tests/motion_title_browser.cjs` for new and existing motion titles, playback and saved text. Run `node tests/speech_browser.cjs` for transcript search, selection, ordering and captions. Set `FRAMX_TEST_TALK` to the verification talk for a local transcription with fresh data.
- Run `node tests/subtitles_browser.cjs` and `python -m unittest tests.test_subtitle_delivery`. Check timing, keyboard and touch navigation, overlap, an invalid interval, playback, undo, saved lines, the matching SRT and preservation of external edits.
- Run `node tests/library_browser.cjs` to open a saved frame by its text. Check keyboard and touch, delayed results, Back and a stale link.
- Run `node tests/project_backup_browser.cjs` and `python -m unittest tests.test_projects`. Check both Home states, a pending draft, preview and cancel, a folder conflict and continued editing in a fresh library. Test English and Chinese on desktop and at 390px.
- Run `node tests/frame_notes_browser.cjs` and `python -m unittest tests.test_frame_notes`. Check pointer and keyboard placement, fractional rates at a cut, handoff in both directions and changed files.
- Run `node tests/comparison_browser.cjs` for a saved pair in a new session. Check synchronized playback, switching and muting sound, paired frames, narrow-screen controls, stale files, audio stopping on close and absence of writes.
- For changes to New clip, run `node tests/first_edit_browser.cjs` and `node tests/video_prompts_browser.cjs` in the same environment. Check keyboard and touch selection, input composition, cancellation, clipboard fallback and identical submission with and without the preview.
- Write interface labels in `ui/en.json` and `ui/zh.json` under the same key. Use `tx` with positional arguments for project data. Keep paths, agent instructions, backend reports, titles and dialogue verbatim. When the page says something about the server's data, such as what a save changed, a preference it can keep or a problem a check found, send the data and word it in the page. `ui/edit-list.js` does this for changes and preferences and `ui/problems.js` for problems. A problem gets a title and a sentence on what to do. Agents get their own text, and where the page shows it, it is labelled and marked `lang="en"`. Use stable identifiers for focus and editing. Settings → Appearance → Language follows the browser by default. Switching languages reloads only the settings page.
- Leave `font-feature-settings` off the page as a whole. PingFang SC gives the same feature names other meanings, and `cv08` moves its commas to the middle of the line.
- Run `node tests/locale_browser.cjs` for two ports, unsaved text and English and Chinese overrides. It also fails when Memory, Checks or the editor shows English words in Chinese that are not names or units, and when Checks and the agent's report name a problem differently in English. Run the stage and timeline suites in both languages. Verify the same saved timeline, command parameters and protected tracks.
- For appearance and settings changes, run `node tests/appearance_browser.cjs`. Verify live system changes, persistence on a second port, keyboard and touch use, rapid choices, offline recovery and contrast in both modes.
- For memory changes, run `python -m unittest tests.test_memory tests.test_review_feedback tests.test_learning`, `node tests/memory_browser.cjs` and `python eval/memory_replay.py`. Check the empty view and populated lists with synthetic data.
- This page and the recipes change with the code when a rule or a control's name changes.

## References

- [Final Cut Pro transform controls](https://support.apple.com/en-lb/guide/final-cut-pro/verfc8a4713/mac) and [Premiere safe zones](https://helpx.adobe.com/premiere/desktop/get-started/source-and-program-monitor-adjustments/view-safe-zones-in-the-monitors.html) inform selection and framing. Platform interfaces vary as described by [TikTok](https://ads.tiktok.com/resources/help/article/tiktok-auction-in-feed-ads?lang=en) and [Google](https://support.google.com/google-ads/answer/13547298). Guide margins are local estimates.

- [Final Cut Pro snapping](https://support.apple.com/en-gb/guide/final-cut-pro/ver9f7888dc3/mac) and [timeline zoom](https://support.apple.com/en-mt/guide/final-cut-pro/ver4e2edcc/mac) informed the magnetic trim guides and Fit control. QuickTime Player's trim handles informed duration feedback and cancellation.

The patterns follow shipped products and platform guidance.

- [iMovie storyboards](https://support.apple.com/guide/imovie-iphone/fill-storyboard-placeholders-knaa1c37219e/3.0.4/ios/17.0) and [Descript’s visual reordering](https://help.descript.com/visuals/reorder) informed the shot strip and direct manipulation. [OpenMontage](https://github.com/openmontageinc/openmontage) informed the use of current project state for review.
- [Final Cut Pro caption editing](https://support.apple.com/guide/final-cut-pro/ver59c2001e3/mac) and [Premiere caption tracks](https://helpx.adobe.com/premiere/desktop/add-text-images/insert-captions/create-captions.html) informed the track and single-line editor.
- [Premiere text-based editing](https://helpx.adobe.com/premiere/desktop/edit-projects/edit-video-using-text-based-editing/overview-of-text-based-editing.html) and [Descript’s script search](https://help.descript.com/script-editing/search-in-script-tool) informed selection by sentence, auditioning and search in **Quick cut**.
- [Frame.io commenting](https://help.frame.io/en/articles/9105251-commenting-on-your-media) informed notes anchored to a frame. In framx, a point and its saved version travel with an editing request.
- [Premiere comparison view](https://helpx.adobe.com/sa_en/premiere/desktop/get-started/source-and-program-monitor-adjustments/compare-edits-to-clips-in-the-program-monitor.html) and [Frame.io comparison](https://help.frame.io/en/articles/9952618-comparison-viewer) informed the two-frame view and draggable split.
- The agent workflow takes cues from [ffmpeg-skill](https://github.com/kajisho5/ffmpeg-skill) for direct requests and output checks, [OpenMotion](https://github.com/nexu-io/openmotion) for separating direction from production, and [video-shotcraft](https://github.com/Vincentwei1021/video-shotcraft) for connecting picture, sound and verification per shot. These are design references. framx uses its own implementation.

- [Radix Accordion](https://www.radix-ui.com/primitives/docs/components/accordion) informed the disclosure motion. The app keeps native `details` and `summary` elements. The four agent marks come from [Lobe Icons](https://github.com/lobehub/lobe-icons/tree/master/packages/static-svg/icons) under the MIT license included in [the SVG sprite](../src/framx/ui/agents.svg).

- [Premiere’s Search panel](https://helpx.adobe.com/premiere/desktop/organize-media/file-organization/media-intelligence-and-search-panel.html) informed the timed results in Library. framx searches the saved edit and opens the matching output frame.
- The appearance choices follow the [macOS appearance previews](https://support.apple.com/guide/mac-help/mh15217/mac). [Uber Settings](https://mobbin.com/screens/39b5270b-994a-4e31-a711-f16f0de5f5e1) informed the grouping and secondary labels. [Revolut Appearance](https://mobbin.com/screens/75e5ed75-8729-4632-bdbc-b1b0cf05a623) informed the icon alignment and current values. The artwork is original.
- The Memory design uses search and correction patterns described in [ChatGPT’s memory guide](https://help.openai.com/en/articles/8590148-memory-in-chatgpt) and topic grouping and source links described in [Claude’s memory guide](https://support.claude.com/en/articles/11817273-using-claude-s-chat-search-and-memory-to-build-on-previous-context). These are documented interaction references.

- Script, picture and side panel: [Descript's editor](https://help.descript.com/descript-tour/the-editor-interface). Tools on the selection: [Descript's selection toolbar](https://help.descript.com/descript-tour/selection-toolbar).
- Inspector sections with a value in the header: [Final Cut Pro's inspector](https://support.apple.com/guide/final-cut-pro/work-with-built-in-effects-verfc8a4bdc/mac) and Apple's [disclosure controls](https://developer.apple.com/design/human-interface-guidelines/disclosure-controls).
- Camera framing moves: [Final Cut Pro's Ken Burns effect](https://support.apple.com/guide/final-cut-pro/verb8e5de9c/mac) (paired Start and End boxes with **Swap**) and [DaVinci Resolve's Dynamic Zoom](https://www.blackmagicdesign.com/products/davinciresolve/edit) (immediate default push-in).
- Alternative takes and synced sound: [Final Cut Pro's auditions](https://support.apple.com/guide/final-cut-pro/review-clips-in-auditions-verbbd34df0/mac) (single-slot take cycling and preview in context), [connected clips](https://support.apple.com/guide/final-cut-pro/connect-clips-ver7a77ef9e/mac) (selection-only dashed connector) and [split edits](https://support.apple.com/guide/final-cut-pro/create-split-edits-ver1632d82c/mac) (J-cut and L-cut audio overhangs on the clip).
- Linked shots: [Blender Studio's Expo Manager](https://projects.blender.org/studio/blender-studio-tools/raw/branch/main/docs/addons/expo-manager/edit.md) (thin top stripe for non-final strips, version and stage metadata in the inspector, and quiet final shots).
- Showing less at rest: Nielsen Norman Group on [progressive disclosure](https://www.nngroup.com/articles/progressive-disclosure/) and [accordions on desktop](https://www.nngroup.com/articles/accordions-on-desktop/).
- One primary action: Apple's [toolbars](https://developer.apple.com/design/human-interface-guidelines/toolbars) and Carbon's [button usage](https://carbondesignsystem.com/components/button/usage/).
- Paired playback of the same moment follows the [Frame.io comparison viewer](https://help.frame.io/en/articles/9952618-comparison-viewer).
- Transport on the timeline: DaVinci Resolve's [cut page](https://www.blackmagicdesign.com/products/davinciresolve/cut).
- The composer: AI Elements' [prompt input](https://elements.ai-sdk.dev/components/prompt-input).
- The review card: the [MCP Apps specification](https://github.com/modelcontextprotocol/ext-apps/blob/main/specification/2026-01-26/apps.mdx) and Claude's [design guidelines for MCP Apps](https://claude.com/docs/connectors/building/mcp-apps/design-guidelines.md).

## Proposed edit

The [Carbon checkbox](https://carbondesignsystem.com/components/checkbox/usage/) informs the one-time choice in **New clip**. Keep **Review the first cut against my brief** off initially. Label the recipient, shared material and call limit when selected. In **Assistant**, keep the original playable while the check runs and let **Compare cuts** open the existing proposal. This follows [Final Cut Pro auditions](https://support.apple.com/en-ph/guide/final-cut-pro/verbbd3587d/mac).

Keep one input and one **Send** action in **Assistant**. Preserve the request when switching panels. Before sending, show the selected agent and explain that a visual review can share sampled frames in up to two additional calls. The agent decides whether to answer, check the picture or propose an edit. A feedback-only review returns a timestamped observation. For a proposed visual change, show the observation and both frame timestamps. A skipped, blocked or declined change has no save action. Run `node tests/brief_review_browser.cjs` and `node tests/self_review_browser.cjs` for desktop, touch, keyboard, cancellation, reload, failure and comparison in both themes.

Put **Protect** beside the agent selector. Show active choices in the composer. A picture lock still allows feedback and sound edits. It prevents the visual reviewer from proposing a change. The proposal dialog owns the player and the single **Use this cut** action. Keep **Before** and **After** together. **Play A/B** plays both versions of each highlight in sequence. Keep **All changes** and **Full video** available for context. Show measured findings next to the summary. Block acceptance when a protection fails or cannot be verified. Keep preference approval separate. Preserve the prior proposal on a failed repair and undo history on discard.
