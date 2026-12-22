# 导出工程

要发给人看，直接交付成片。对方还要接着剪，就把时间线导成工程，连同原素材一起交接。

## 一次导出多种尺寸 {#versions}

保存修改，打开 **Inspector → Export → Video versions**，选画幅和填充方式。打开 **Check framing**，切换尺寸、拖动播放头，按镜头调整取景、贴图和文字位置。应用修改后点 **Create versions**。离开后可以从 **Library** 回到正在进行的任务。取消时会保留已经完成的版本。逐一打开，检查人脸、字幕和图形的位置。

在聊天里，让智能体把成片路径、版本号、新文件夹和尺寸列表交给 `deliver_versions`。先用 `dry_run` 和 `preview_times` 指定最多三个时间点预览，按尺寸调整 `layouts`，正式导出时去掉预览参数。每个版本都从原始素材重新制作。核对声音对比结果，再打开 `Comparison.jpg`，每个尺寸都有三个实际画面可供对照。

## 工程存在哪儿 {#files}

打开已保存的成片，在编辑器里选 **Settings → Export project**。也可以进入成片所在目录，把下面的 `clip.mp4` 换成实际文件名再运行。

```bash
framx export clip.mp4
```

成片旁边会多出一个 `clip project/` 文件夹。工程里记录的是素材路径。别挪走原文件，换电脑时也要带上源素材。

## 按剪辑软件选格式 {#format}

| 文件 | 用途 |
| --- | --- |
| `clip.fcpxml` | 用于 Final Cut Pro 或达芬奇。保留裁切、叠加层位置、音量和淡入淡出。 |
| `clip.otio` | 用于 Premiere Pro 26 及以上版本或达芬奇，采用 OpenTimelineIO 格式。 |
| `clip.srt` | 有字幕时会导出，可以作为单独的字幕轨导入。 |
| `clip.en.srt` | 可开关的字幕每种语言一个文件，按语言命名。 |

如果文件夹里还有 `stills/` 和 `sequences/`，交接时一起保留。

## 导入后重点看什么 {#check}

先读导出说明，再对照成片看转场、叠字和跟随人物的画面。转场会变成交叉溶解，叠字会变成标记，跟随人物的裁切会变成居中裁切。最终响度处理只保留在成片里。

项目已在达芬奇中测试导入。Final Cut Pro 和 Premiere Pro 的原生导入效果还有待验证。
