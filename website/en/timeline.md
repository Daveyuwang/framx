# Timeline JSON

Describe a complete edit in one JSON file. Try a title card first, then add footage, overlays and sound.

## Render a two-second card {#first}

Save this as `edit.json`. It needs no media files or model calls.

```json
{
  "size": "1280x720",
  "fps": 30,
  "captions": false,
  "video": [
    {
      "title": ["The first light"],
      "duration": 2,
      "background": "#17354B"
    }
  ]
}
```

```bash
framx timeline edit.json card.mp4 --dry-run
framx timeline edit.json card.mp4
```

The first command reports the timing. The second writes 60 frames to `card.mp4`. For MCP, pass the JSON object as `timeline` to `render`.

## Create a motion title {#motion}

Replace the first item in `video` with this object. Use the same render command with a new output name. Pick a solid colour and keep the headline short.

```json
{
  "title": ["Sound in orbit"],
  "duration": 3,
  "background": "#111214",
  "motion": {"style": "orbit", "label": "MONO / 01", "accent": "#FF602D"}
}
```

Use `orbit` for turning rings, `wave` for a field of moving lines, or `stack` for rotating layers. The layout adapts to the output shape. Edit the title in **Shots**. Project export includes ProRes clips with the design settings in OTIO.

## Read the two clocks {#time}

| Field | Time base |
| --- | --- |
| `video[].in` and `out` | Seconds in the source file. Clips play in array order. |
| `overlays[].start` and `end` | Seconds from the beginning of the finished movie. |
| `audio[].in` | Where to start reading the audio file. |
| `audio[].start` | Where to place the sound in the movie. |

If a clip starts at source second 62 and plays first at normal speed, a label starting at output second 1 appears over source second 63.

## Add a shot and a label {#layers}

Replace the source path with a real recording at least 70 seconds long. This example takes eight seconds of footage and shows a label from seconds 1 to 3 of the result.

```json
{
  "size": "1920x1080",
  "fps": 30,
  "captions": false,
  "video": [
    {"source": "/videos/talk.mp4", "in": 62, "out": 70}
  ],
  "overlays": [
    {"text": "Morning session", "start": 1, "end": 3, "position": "top"}
  ]
}
```

To place a picture precisely, `region` selects a part of its source. The overlay’s `box` places it on the output. Both use `[left, top, width, height]` as fractions from the top left. A clip can also use `region`. Filters apply before this crop. Preview the result at the intended size.

## Mix speech and music {#audio}

Add an `audio` array at the top level. To keep music under speech, set `under` to the number of decibels below the voice and enable `duck`. Use fades at the ends and listen through the joins.

```json
{
  "audio": [
    {"source": "/music/bed.mp3", "under": 18, "duck": true, "fade_out": 1}
  ]
}
```
