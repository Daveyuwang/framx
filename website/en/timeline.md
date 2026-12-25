# Timeline JSON

A timeline describes a whole edit in one file. Start with a title card, then add footage, labels and sound.

## Render a card {#first}

Save this as `edit.json`. It needs no footage.

```json
{
  "size": "1280x720",
  "fps": 30,
  "video": [
    {"title": ["The first light"], "duration": 2, "background": "#17354B"}
  ]
}
```

```bash
framx timeline edit.json card.mp4 --dry-run
framx timeline edit.json card.mp4
```

The dry run shows what will play when. The second command writes the movie. In MCP, pass the same object as `timeline` to `edit_video`.

## Set the title in motion {#motion}

Use this as the item in `video`.

```json
{
  "title": ["Sound in orbit"],
  "duration": 3,
  "background": "#111214",
  "motion": {"style": "orbit", "label": "MONO / 01", "accent": "#FF602D"}
}
```

`orbit` turns rings, `wave` moves a field of lines and `stack` rotates layers. The layout adapts to the shape of the video, and the words stay editable in Studio.

## Mind the two clocks {#time}

| Field | Counts from |
| --- | --- |
| `video[].in` and `out` | The start of the source file |
| `audio[].in` | The start of the sound file |
| `overlays[].start` and `end` | The start of the finished movie |
| `audio[].start` | The start of the finished movie |

If the first clip starts at source second 62, a label with `"start": 1` appears over source second 63.

## Add a shot and a label {#layers}

```json
{
  "size": "1920x1080",
  "fps": 30,
  "video": [
    {"source": "/videos/talk.mp4", "in": 62, "out": 70}
  ],
  "overlays": [
    {"text": "Morning session", "start": 1, "end": 3, "position": "top"}
  ]
}
```

`region` chooses a part of a picture, and `box` places a layer in the movie. Both are left, top, width and height as fractions, from the top left.

## Put music under the voice {#audio}

Add `audio` beside `video`.

```json
{
  "audio": [
    {"source": "/music/bed.mp3", "under": 18, "duck": true, "fade_out": 1}
  ]
}
```

`under` keeps the music that many decibels below the voice. `duck` lets it rise when nobody speaks.

[Every field](https://github.com/Daveyuwang/framx/blob/main/docs/timelines.md) covers camera moves, J and L cuts, captions, image sequences and more.
