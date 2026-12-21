# 从想法做成片

没有现成视频，也可以先说清楚画面怎么变、镜头往哪儿走、最后停在哪儿。

## 写一段能拍出来的描述 {#idea}

点 **New clip → Start from a description**。以雨后的巴黎街景为例，写清楚镜头位置、画面变化和收尾方式。

> 雨刚停，镜头贴着街面往前看。对面的街道沿屋顶翻过来，直到遮住天空。机位先别动，最后切到水洼里的庭院倒影。

新场景默认 12 秒。画幅沿用已保存的偏好，没有偏好时用 16:9。想先商量拍法，就勾选 **Show me a plan before making anything**。

## 给标题或录音做动效 {#motion}

点 **New clip → Start from a description → Motion title**，填好主标题和第二行字。节目开场可以试试 **Marquee**，想让画面安静一些就选 **Ripple**。点 **Create clip** 在本机出片。

有录音时，选 **Wave → Add audio…**，选择文件后点 **Play with sound**，试听开头最多三秒。波形会随录音变化。取消勾选 **Move with the soundtrack**，就能保留原声，改用匀速波形。想只用开头一段，在 **Duration (s)** 里填秒数，最长 60 秒。

日后想改字，在 **Shots** 里选中片头，点 **Edit motion title**。也可以给智能体之前导出的 MP4 路径，让它只改日期。

## 先看看有哪些拍法 {#prompts}

在 **New clip** 里选 **Start from a description**，写下“雨后的城市街景，天刚黑，不要配乐”。展开 **Video Prompts**，最多会看到两种拍法。

1. 点标题切换拍法。每一条都附有出处，也会提醒你看片时留意哪些细节。
2. 想先排一排节奏，就勾选 **Include suggested timing**。开场、变化和收尾可以在同一个长镜头里完成。如果已经写了“最后一秒定格”这样的要求，系统识别后就不会另排时间。
3. **Copy prompt** 会把原文和拍法一起复制到剪贴板。想采用其中一点，把它写进描述框就可以。比如加一句“让车灯从水洼的倒影里扫过去”。

**Make the clip** 按描述框里的内容开工。点开建议、切换拍法或复制草稿，都不会替你改稿、增加出片数量或启动生成。建议还在加载时，也能直接开工。

### 在终端里查找

```bash
framx video-prompts "雨后的城市街景，天刚黑"
framx video-prompts "雨后的城市街景，天刚黑" --pick cyberpunk-city --length 8 --timing --prompt
```

第一条列出拍法和对应的 ID，第二条按 ID 取出一份带时间安排的草稿。想看出处和看片要点，查询时加 `--details`。要让智能体调用检索，见[命令速查](../commands/#tools)。

## 先看做法，再决定是否开工 {#method}

点 **Ask for a plan**。看方案时，先确认要用哪些工具、是否收费、第一版准备让你看什么。在 **Assistant** 里回复，离开页面后也能从 **Library → Waiting for your reply** 找回对话。

| 想做什么 | 怎么提要求 |
| --- | --- |
| 产品讲解 | 提供截图，指出哪一步要标注、哪句话配旁白。 |
| 立体场景 | 指定用 Blender 先出低分辨率预览，重点看运镜和比例。 |
| 生成新镜头 | 先[配置生成服务](../privacy/#generate)，说明预算和哪些图片可以上传。 |

## 看看本机能用什么 {#tools}

```bash
framx creative-tools "用 Blender 做一条从屋顶翻过来的巴黎街道"
framx doctor --creative
```

这些命令会列出可用工具和素材线索，查询时不会启动 Blender 或下载素材。软件装在自定义目录时，可用 `FRAMX_BLENDER` 或 `FRAMX_HYTHON` 指定程序路径。使用外部素材前，先核对授权范围。

## 怎么看预览 {#preview}

先看开头和结尾，再看动作最快的地方。如果屋檐突然跳了一下，告诉智能体是第几秒，哪一部分应该保持不动。修改后[对照两版画面](../review/#compare)，确认无误再采用。

可以用下面的 12 秒示意动画试试。拖动播放头，找到帆船经过太阳正下方的那一刻，再连起来播放，看看在哪里切镜头最自然。
