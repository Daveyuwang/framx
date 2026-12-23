# 命令行与 MCP

自己在终端运行时用 framx 命令。让智能体操作时，用表里对应的 MCP 工具。时间统一用秒，MCP 调用里的文件路径要写成绝对路径。

## 不开界面直接剪 {#direct}

把示例中的时间换成自己素材的起止点。知道时间就可以跳过搜索。每次导出请换一个新文件名。

```bash
framx prepare-edit talk.mp4 --query 开会 --json
framx edit-video rule.mp4 --video talk.mp4 --cuts '[[6.84,19.11]]' \
  --max-duration 15 --captions --check full --sheet rule.jpg --json
framx prepare-edit rule.mp4 --json
```

继续改片时，把上次成片的路径传给 `--video`，时间按这条成片来算。请保留原始素材和本地编辑记录。要精确改时间线里的某个字段，再用 `--base` 和对应的 `--version` 字符串。

```bash
framx edit-video titled.mp4 --video rule.mp4 \
  --add-text '{"text":"一条规则","position":"top-left","end":2}' --sidecars none
framx edit-video revised.mp4 --video titled.mp4 \
  --replace-text '一条规则' '会议笔记' --sidecars none --json
```

最后一条命令要求可编辑文字中恰好有一处匹配。看 `text_change.path` 确认改动位置，再播放成片。`--max-duration` 限制时长，不会强行变速。`decoded` 表示解码和帧数检查通过。`ready` 表示完整检查没有待解决的问题。看到 `needs_review` 时，请先处理提示，再交付。[更多示例](https://github.com/Daveyuwang/framx/blob/main/docs/agent-workflow.md)

录音搜索优先找整句，找不到时才按关键词匹配。看 `best_match` 和 `match_type`，连同上下文一起判断。加 `--listen hit.wav` 能从最佳匹配前一秒开始试听。MCP 对应 `listen_from="match"`。转写漏了标点时，framx 会尝试按原声停顿拆开长段。

知道首尾两句原话时，可以用 `--quote-range "我们到达时" "收拾好行李"`，两句和中间内容都会保留。MCP 写成 `quotes={"from":"我们到达时","through":"收拾好行李"}`。保留开头、只改结尾时，省略 `from` 或使用 `--quote-range "" "收拾好行李"`。对已经剪好的视频，工具按播放顺序查找镜头原声和旁白，配乐在剪口处接着往下放。

同一句说了几遍时，从 `prepare_edit` 的结果里选对应的句子编号，从 1 开始。在 `edit_video` 里传入原片、版本号以及 `selection`，其中包含 `transcript` 标识和按播放顺序排列的 `sentences` 数组。命令行用 `--selection pick.json`。相邻句之间保留原来的停顿。长录音可以先省略查询词，按各段原文样例和偏移量找内容。改过转写后重新读取。

只删某一次口误时，先用 `framx prepare-edit INPUT --words --json` 找到原片里那一句或那个词的编号。把原片和版本号传给 `edit-video`，加上 `--remove '{"transcript":"<ID>","sentences":[2],"words":[32]}'`，把示例里的 ID 和编号换成刚才查到的值。已知时间段也可直接用 `--remove '[[2,4]]'`。按 `removed` 里的 `at` 在成片里试听剪口。需要字幕时加 `--captions`。

想把英文里的 um、uh 都剪掉，用 `--remove fillers`。转写里没写出来的也能找到，剪完每一处都会再听一遍，确认前后的词还完整。想先看清单，加 `--dry-run`。想顺便缩短长停顿，加 `--max-pause 0.5`。目前只支持英文。

只想消音、不动画面和时长，用 `--mute-parts '["big shot",[12.3,12.8]]'`。每次说到这几个词都会消音，12.3 到 12.8 秒也会消音。

想把人脸都模糊掉，用 `--hide-faces`。之后再剪、放大或换画幅，人脸也一直是模糊的。`--no-hide-faces` 可以恢复。只想模糊某个片段，用编辑器里的 [**Inspector → Blur**](../cut/#blur)。很小、很糊或侧过去的脸可能会漏掉，发布前请先看一遍成片。

屏幕上的地址、密钥，用 `--hide-areas '[{"box":[0.6,0.05,0.35,0.06],"start":3,"end":8}]'` 遮住。`box` 依次是左、上、宽、高占画面的比例，时间按这条视频的秒数算。在聊天里直接说位置和时间就行。

想让慢动作顺滑不卡顿，用 `--speed 0.5 --smooth`。原片缺少的画面由 framx 补上。动作很快的地方，请在成片里再看一眼。

想做观众能自己开关的字幕，用 `--subtitle-tracks '[{"source":"/work/en.srt","language":"en"},{"source":"/work/ja.srt","language":"ja"}]'`。画面和声音原样保留，之后再剪，字幕也会跟着走。想把字幕直接画在画面上，用 `--subtitles /work/en.srt`。

想改上一版，忘了放在哪？用 `framx app --inspect --query "Turn it up"` 或 `app(action="inspect", query="Turn it up")` 按片名、标题或原话找成片。先对照日期、画幅和版本号再改。也可以直接在 **Library** 里搜索，点击结果下的时间跳到对应画面。

要查看编辑器标注，把复制内容中的 `marks` 对象存成 `marks.json`。运行 `framx prepare-edit MOVIE --marks marks.json --sheet details.jpg --json`，核对指定帧、标记点和当时画面里的镜头、图层。版本有变化时请重新标注。

每份成片限制在 5 MB 以内时，给 `edit-video` 或 `deliver-versions` 加上 `--max-bytes 5000000`。保留分辨率和时长，按成片的实际字节数验收。查看 `media.bytes` 或 `versions[].bytes`，压缩后检查小字和运动细节。在编辑器里用 **Inspector → Export → Limit per video (MB)**。

## 双机位分屏，保留一路原声 {#panels}

先选两段一样长的画面，保留第二路原声。再让两边画面互换位置，给每边加两秒标签。声音编号从 0 开始，传 `null` 可以做成静音版。

```bash
framx edit-video Pair.mp4 --panels \
  '{"clips":[{"source":"Day.mp4","in":2,"out":8},{"source":"Night.mp4","in":12,"out":18}],"sound":1}' \
  --size 1920x540 --fps 30 --sidecars none
framx edit-video Swap.mp4 --video Pair.mp4 --panels '{"order":[1,0]}' --sidecars none
framx edit-video Labels.mp4 --video Swap.mp4 --add-text \
  '[{"panel":0,"position":"top-left","text":"NIGHT","end":2},{"panel":1,"position":"top-left","text":"DAY","end":2}]' \
  --sidecars none --sheet auto
```

`panel` 按当前画面位置编号，从左到右、从上到下，由 0 开始。以后再换位，标签会跟着画面走。分屏标签默认白字配半透明深色底，加上 `"background":"none"` 可去掉底色。查看返回的预览图，用 `same_audio_packets` 核实声音是否原样保留。调用 MCP 时给 `panels` 里的素材填绝对路径。

## 先从长视频里找原话 {#find}

把 `talk.mp4` 换成你的文件名。遇到容易听错的人名，可以在建索引时给出正确写法。找到对应段落后，按搜索结果调整起止时间，查看每个词落在哪一秒。

```bash
framx index talk.mp4 --names "陈晓宁"
framx search talk.mp4 "第一单"
framx transcript talk.mp4 --start 60 --end 85 --words
```

## 按原片时间剪两段 {#render}

每对数字分别是原片里的开始和结束时间，按成片播放顺序排列。下面的数字仅作示例。`plan` 会尽量把切点移到停顿处，请把实际返回的时间填进 `render`。

```bash
framx plan talk.mp4 '[[62.5, 80], [140.2, 151]]' --target 30
framx render talk.mp4 '[[62.31, 80.12], [140.05, 151.4]]' clip.mp4 --size 1080x1920 --focus follow
framx check clip.mp4
framx review clip.mp4
```

要混剪多个文件、加图层或配乐，可以直接写 [JSON 时间线](../timeline/)。

## 让智能体对照要求审片 {#self-review}

把最初的要求传给 `--brief`，无需再写修改意见。

```bash
framx self-review clip.mp4 --agent codex --out option.mp4 \
  --brief "剪一段安静的冬日片头，片名叫《初雪》。" --json
```

`--agent` 可选 `codex` 或 `claude`。[按原始要求审片](../review/#self-review)最多发送一次要求和抽帧。要指定改法，把 `--brief` 换成 `--goal`，这时会一并发送剪辑信息，最多调用两次。两者只能选一个，限 800 个字符。

`--out` 要填新文件名。只有 `proposed` 会另存可编辑的版本。没有 `candidate` 字段就继续用原片。

用 `framx mcp --self-review` 启动服务才会提供 `self_review` 工具。传入 `agent`，用绝对路径指定 `video` 和 `output`。获准分享抽帧后，设 `original_brief: true`，把最初的要求放进 `goal`。要传新的修改意见，省略这个开关。

## 命令与工具对照 {#tools}

要让智能体自己[查拍法](../create/#prompts)，用 `framx mcp --video-prompts` 启动服务。这样才会把只读工具 `video_prompts` 加入工具列表。如果客户端支持 MCP 提示词，也可以直接选择同名提示词，手动查一次，无需开启工具。

在表中第一列的命令前加 `framx`。想查具体参数，在命令末尾加 `--help`。

| 命令 | MCP 工具 | 用途 |
| --- | --- | --- |
| `prepare-edit` | `prepare_edit` | 查带时间的原话、镜头或已保存的时间线和版本号。 |
| `edit-video` | `edit_video` | 剪辑或修改后另存为新片，检查成片。 |
| `deliver-versions` | `deliver_versions` | 从同一版重做多个画幅，逐个对比声音。 |
| `media` | `media` | 查文件信息或浏览素材目录。 |
| `index` | `index_video` | 为对白和镜头建索引。 |
| `transcript` | `transcript` | 按句或按词查看带时间的文稿。 |
| `search` | `search` | 查找对白或画面中的文字。 |
| `shots` | `shots` | 浏览镜头缩略图。 |
| `frames` | `frames` | 按时间点截取画面。 |
| `music` | `music` | 识别节拍和乐段。 |
| `snap` | `snap` | 把切点对齐到节拍或停顿。 |
| `plan` | `plan_cuts` | 按目标时长调整剪辑方案。 |
| `fix-words` | `fix_words` | 改正转写中的错字。 |
| `video-prompts` | `video_prompts` | 查找拍法。MCP 工具需单独开启。 |
| `creative-tools` | `creative_tools` | 查找适合当前镜头的创作工具。 |
| `generate` | `generate` | 生成图片或视频片段。 |
| `narrate` | `narrate` | 用 Mac 的系统语音合成旁白。 |
| `render` | `render` | 按选段清单渲染成片。 |
| `timeline` | `render` | 按 JSON 时间线渲染成片。 |
| `check` | `check_video` | 检查成片的字幕和声音。 |
| `diff` | `diff_video` | 对比两版成片的画面和声音。 |
| `ask-to-accept` | `ask_to_accept` | 请用户确认是否保留检查发现的问题。 |
| `app` | `app` | 打开应用或查看当前状态。 |
| `self-review` | `self_review` | 对照创意要求审片，最多试改一处。MCP 工具需单独开启。 |
| `review` | `review` | 打开成片开始审片。 |
| `adopt` | `adopt` | 登记用其他工具修改的成片。 |
| `export` | `export` | 导出可编辑的工程。 |
| `settings` | `settings` | 查看或更改应用设置。 |
| `profile` | `profile` | 查看已保存的偏好。 |
| `feedback` | `feedback` | 查看审片时改了什么。 |
| `learn-rules` | `learn_rules` | 从审片记录中提取规则。 |
| `remember` | `remember` | 保存偏好。 |
| `forget` | `forget` | 删除已保存的偏好。 |

## 仅限命令行 {#local}

| 命令 | 用途 |
| --- | --- |
| `init` | 为智能体接入 framx。 |
| `doctor` | 检查安装和连接状态。 |
| `skill` | 查看或安装剪辑技能。 |
| `mcp` | 启动 MCP 服务。 |
| `inspect` | 查看音视频流和渲染记录。 |
| `reference` | 将成片设为参考样片。 |
| `lessons` | 查看多次剪辑中反复出现的问题。 |
| `usage` | 查看工具调用次数和耗时。 |

## 让智能体接着审片 {#automate}

先把两版成片存成不同文件。下面三条命令分别用于比较版本、读取已保存的片库状态、按用途查找可复用的规则。无需打开浏览器。

```bash
framx diff original.mp4 revised.mp4
framx app --page library --inspect
framx learn-rules --purpose "门店探访"
```

对应的 MCP 调用是 `diff_video`、带 `action="inspect"` 的 `app` 和 `learn_rules`。查找规则默认只预览。智能体要保存自己归纳的规则，需提供用途、规则内容和作为依据的审片记录 ID，并设置 `save=true`。[查看规则生效条件](../memory/#learn)。
