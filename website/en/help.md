# Troubleshooting

Start with the symptom you see. Keep the original footage and the latest saved cut while you check the problem.

## framx won’t start {#start}

If the shell reports `command not found` after installation, run `uv tool update-shell`, then open a new terminal. Check the version and local dependencies.

```bash
framx --version
framx doctor
```

If the developer tools are missing, run `xcode-select --install`. The first speech index needs room for a model of about 1.6 GB.

## The agent is missing {#agent}

Sign in through the agent’s CLI, run `framx init` and open a new conversation. Choose **Check again** in **Settings → Agents**. Verify the path in **Connection details**. If the model is unavailable, try **Auto** in a new run. [Agent setup](../agents/).

## Open in editor does nothing {#browser}

Choose **Open in browser** or copy the address into a browser on the same Mac. Keep the link private. It contains a session key. If the session expired, run `framx app` and reopen the clip in **Library**. To open a render directly, replace the path below with your file.

```bash
framx review "/path/to/clip.mp4"
```

If the browser opens a second tab, it shows the same unsaved changes. Continue in one of them.

## A revision can’t be accepted {#blocked}

Look for a failed or unverified protection. If the mix changed during a picture edit, use **Request a repair** and name the first moment that sounds different. Compare the repaired version before accepting. [How protections work](../review/#protect).

## A clip is offline after export {#offline}

Check the original file paths, including external drives. Keep the project’s stills and image sequences beside the timeline. Relink missing media in your editor, then [check the import](../export/#check).
