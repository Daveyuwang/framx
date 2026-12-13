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

在表中第一列的命令前加 `framx`。想查具体参数，在命令末尾加 `--help`。

| 命令 | MCP 工具 | 用途 |
| --- | --- | --- |
| `media` | `media` | 查文件信息或浏览素材目录。 |
| `index` | `index_video` | 为对白和镜头建索引。 |
| `transcript`、`search` | 同名 | 查原话或画面中的文字。 |
| `shots`、`frames` | 同名 | 看镜头缩略图或指定帧。 |
| `music`、`snap` | 同名 | 找节拍，对齐切点。 |
| `plan` | `plan_cuts` | 微调各段起止时间。 |
| `fix-words` | `fix_words` | 改正转写中的错字。 |
| `creative-tools` | `creative_tools` | 查能用哪些创作工具。 |
| `generate`、`narrate` | 同名 | 生成画面或旁白。 |
| `render`、`timeline` | `render` | 渲染成片。 |
| `check`、`diff` | `check_video`、`diff_video` | 检查一条成片或对比两版。 |
| `ask-to-accept` | `ask_to_accept` | 请用户确认能否保留某个特殊效果。 |
| `app`、`review` | 同名 | 打开应用或指定成片。 |
| `adopt`、`export` | 同名 | 登记外部修改，或导出工程。 |
| `settings`、`profile`、`feedback` | 同名 | 查看设置、偏好或审片记录。 |
| `learn-rules` | `learn_rules` | 从审片记录中提取规则，预览或保存。 |
| `remember`、`forget` | 同名 | 保存或移除偏好。 |

## 让智能体接着审片 {#automate}

先把两版成片存成不同文件。下面三条命令分别用于比较版本、读取已保存的片库状态、按用途查找可复用的规则。无需打开浏览器。

```bash
framx diff original.mp4 revised.mp4
framx app --page library --inspect
framx learn-rules --purpose "门店探访"
```

对应的 MCP 调用是 `diff_video`、带 `action="inspect"` 的 `app` 和 `learn_rules`。查找规则默认只预览。智能体要保存自己归纳的规则，需提供用途、规则内容和作为依据的审片记录 ID，并设置 `save=true`。[查看规则生效条件](../memory/#learn)。
