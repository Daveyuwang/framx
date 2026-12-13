# JSON 时间线

用一个 JSON 文件写清楚镜头顺序、叠字和配乐。可以先做一张两秒钟的片头卡，确认渲染正常，再换成自己的素材。

## 不用素材，先出一张片头卡 {#first}

把下面的内容存成 `edit.json`。这个例子无需调用模型。

```json
{
  "size": "1280x720",
  "fps": 30,
  "captions": false,
  "video": [
    {
      "title": ["清晨第一班车"],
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

第一行只检查编排和时长。第二行生成 `card.mp4`，共 60 帧。通过 MCP 调用时，把这个 JSON 对象传给 `render` 的 `timeline` 参数。

## 分清原片时间和成片时间 {#time}

| 字段 | 从哪里开始计时 |
| --- | --- |
| `video[].in` 和 `out` | 从原素材开头算。各片段按数组顺序播放。 |
| `overlays[].start` 和 `end` | 从成片开头算，决定图层何时出现和消失。 |
| `audio[].in` | 从音频文件的哪一秒开始取。 |
| `audio[].start` | 把取出的声音放到成片的哪一秒。 |

比如成片第一个镜头从原片的第 62 秒开始，按原速播放。想让标题在原片第 63 秒的画面出现，`start` 就填 1。

## 截一段画面，加一行字 {#layers}

把文件路径换成一条至少 70 秒的本地视频。这里取原片的 8 秒，在成片第 1 至 3 秒显示站名。

```json
{
  "size": "1920x1080",
  "fps": 30,
  "captions": false,
  "video": [
    {"source": "/videos/talk.mp4", "in": 62, "out": 70}
  ],
  "overlays": [
    {"text": "首站：东门", "start": 1, "end": 3, "position": "top"}
  ]
}
```

## 说话时把音乐压低 {#audio}

把下面的 `audio` 字段加到与 `video` 同一级的位置。`under` 指定配乐比人声低多少分贝，`duck` 让配乐在有人说话时自动降低音量。结尾加一秒淡出，渲染后记得听一遍衔接处。

```json
{
  "audio": [
    {"source": "/music/bed.mp3", "under": 18, "duck": true, "fade_out": 1}
  ]
}
```
