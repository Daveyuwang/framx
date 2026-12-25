# JSON 时间线

一个文件写清楚整条片子。先做一张标题卡，再加画面、文字和声音。

## 渲染一张标题卡 {#first}

存成 `edit.json`，不需要任何素材。

```json
{
  "size": "1280x720",
  "fps": 30,
  "video": [
    {"title": ["清晨第一班车"], "duration": 2, "background": "#17354B"}
  ]
}
```

```bash
framx timeline edit.json card.mp4 --dry-run
framx timeline edit.json card.mp4
```

加 `--dry-run` 会告诉你什么时候播什么，第二条才写出成片。在 MCP 里，把同一个对象作为 `timeline` 传给 `edit_video`。

## 让标题动起来 {#motion}

把它放进 `video`，换掉原来那一项。

```json
{
  "title": ["声音的轨迹"],
  "duration": 3,
  "background": "#111214",
  "motion": {"style": "orbit", "label": "MONO / 01", "accent": "#FF602D"}
}
```

`orbit` 是转动的环，`wave` 是起伏的线，`stack` 是层层转动的平面。排版会适应画幅，文字以后还能在 Studio 里改。

## 分清两个时钟 {#time}

| 字段 | 从哪里算起 |
| --- | --- |
| `video[].in` 和 `out` | 素材文件的开头 |
| `audio[].in` | 声音文件的开头 |
| `overlays[].start` 和 `end` | 成片的开头 |
| `audio[].start` | 成片的开头 |

第一个片段从素材第 62 秒开始时，`"start": 1` 的文字会出现在素材第 63 秒的画面上。

## 加一个镜头和一行字 {#layers}

```json
{
  "size": "1920x1080",
  "fps": 30,
  "video": [
    {"source": "/videos/talk.mp4", "in": 62, "out": 70}
  ],
  "overlays": [
    {"text": "首站：东门", "start": 1, "end": 3, "position": "top"}
  ]
}
```

`region` 选取画面的一部分，`box` 决定图层放在成片的哪里。两者都是左、上、宽、高的比例，从左上角算起。

## 人声下面放配乐 {#audio}

在 `video` 旁边加上 `audio`。

```json
{
  "audio": [
    {"source": "/music/bed.mp3", "under": 18, "duck": true, "fade_out": 1}
  ]
}
```

`under` 让配乐比人声低这么多分贝，`duck` 让它在没人说话时升上来。

运镜、J 切和 L 切、字幕、图片序列等，见[全部字段](https://github.com/Daveyuwang/framx/blob/main/docs/timelines.md)。
