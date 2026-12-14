# 命令行与 MCP

自己在终端运行时用 framx 命令。让智能体操作时，用表里对应的 MCP 工具。时间统一用秒，MCP 调用里的文件路径要写成绝对路径。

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

## 命令与工具对照 {#tools}

要让智能体自己[查拍法](../create/#prompts)，用 `framx mcp --video-prompts` 启动服务。这样才会把只读工具 `video_prompts` 加入工具列表。如果客户端支持 MCP 提示词，也可以直接选择同名提示词，手动查一次，无需开启工具。

在表中第一列的命令前加 `framx`。想查具体参数，在命令末尾加 `--help`。

| 命令 | MCP 工具 | 用途 |
| --- | --- | --- |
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
