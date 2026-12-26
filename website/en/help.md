# Troubleshooting

Find the symptom. Your footage and saved cuts stay safe while you look.

## The shell cannot find framx {#start}

Run `uv tool update-shell` and open a new terminal. Then check the installation.

```bash
framx --version
framx doctor
```

`framx doctor` names what is missing and how to fix it. If it asks for developer tools, run `xcode-select --install`.

## The agent is missing or cannot start {#agent}

1. Sign in through the agent’s own command line.
2. Run `framx init` and start a new chat.
3. In the app, open **Settings → Agents** and choose **Check again**.

If a model is unavailable, set it to **Auto**. [Connect an agent](../agents/)

## Codex still follows old instructions {#update}

Codex reads the instructions from two places. After an update, `framx init` refreshes one and prints the command for the other, if it is needed. Start a new chat afterwards.

## Open in editor does nothing {#browser}

Choose **Open in browser**, or copy the address into a browser on the same Mac. The address holds a private key, so do not share it. If it has expired, open the movie again.

```bash
framx review "/path/to/clip.mp4"
```

Two tabs with the same cut show the same unsaved changes. Continue in either one.

## A change cannot be accepted {#blocked}

Something you protected has changed, or framx could not tell. Choose **Request a repair** and name the first moment that sounds or looks different. [Protect what is right](../review/#protect)

## The other Mac opens my movie without its timeline {#restore}

On the original Mac, [back up the saved edit](../export/#backup). Copy the entire folder and choose **Restore backup…** on Home. An MP4 by itself cannot bring the saved edit into an empty library.

## I moved my original files {#relink}

On the Mac with the saved edit, give framx the finished movie and the new folder. Preview the matches, then reconnect the files and reopen the movie in Studio.

```bash
framx relink "Talk cut.mp4" "/Volumes/Work/Recordings" --dry-run
framx relink "Talk cut.mp4" "/Volumes/Work/Recordings"
```

framx checks the file contents, even if the names changed. It searches subfolders and updates the edit only when each missing file has one exact match. If several copies match, choose a narrower folder. The movie stays untouched.

For an older edit without fingerprints, put the originals back, check they're the right files and run `framx relink "Talk cut.mp4" --remember` before moving them.

## A clip is offline after export {#offline}

The project points to your original files. Reconnect the drive or move the files back, then relink them in your editor.
