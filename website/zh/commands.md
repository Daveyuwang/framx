# 命令行与 MCP

在终端里直接用 framx，或者查智能体调用的是哪个工具。时间都以秒计。

## 在终端里剪 {#direct}

每次都用新的文件名。下面先找到一段话，剪出来加字幕，再加标题，最后改标题。

```bash
framx prepare-edit talk.mp4 --query 开会
framx edit-video rule.mp4 --video talk.mp4 --captions \
  --cuts '[[6.84,19.11]]'
framx edit-video titled.mp4 --video rule.mp4 \
  --add-text '{"text":"一条规则","position":"top-left","end":2}'
framx edit-video final.mp4 --video titled.mp4 \
  --replace-text '一条规则' '会议笔记'
```

`--video` 是 framx 做的成片时，会打开保存的工程。这时的秒数按这条成片算，没提到的都不变。原始素材请留在原处。

## 最常用的选项 {#options}

接在 `framx edit-video 输出 --video 输入` 后面。

| 想做什么 | 加上 |
| --- | --- |
| 保留两句话和中间的内容 | `--quote-range "我们到达时" "收拾好行李"` |
| 剪掉几秒 | `--remove '[[2,4]]'` |
| 剪掉所有 um 和 uh | `--remove fillers` |
| 缩短长停顿 | `--max-pause 0.5` |
| 给几个词或一小段消音 | `--mute-parts '["big shot",[12.3,12.8]]'` |
| 模糊所有人脸 | `--hide-faces` |
| 遮住一块区域 | `--hide-areas '[{"box":[0.6,0.05,0.35,0.06],"start":3,"end":8}]'` |
| 顺滑慢放 | `--speed 0.5 --smooth` |
| 在人声下面加配乐 | `--audio '{"source":"/work/song.wav","role":"music","under":18}'` |
| 逐字高亮 | `--captions --caption-style '{"preset":"karaoke-highlight","size":1.3}'` |
| 加观众能开关的字幕 | `--subtitle-tracks '[{"source":"/work/en.srt","language":"en"}]'` |
| 把字幕画在画面上 | `--subtitles /work/en.srt` |
| 换画幅 | `--size 9:16` |
| 限制时长或大小 | `--max-duration 15` 或 `--max-bytes 5000000` |
| 先看再导出 | `--dry-run --at 0 --at 2 --sheet preview.jpg` |

`box` 依次是左、上、宽、高，都是占画面的比例。MCP 里的名称用下划线，比如 `--mute-parts` 对应 `mute`，两个模糊选项对应 `hide`。[每种剪法和对应的 MCP 写法](https://github.com/Daveyuwang/framx/blob/main/docs/agent-workflow.md)

## 看懂结果 {#result}

| 状态 | 含义 |
| --- | --- |
| `planned` | 只做了计划，没有导出。 |
| `decoded` | 文件能播放，帧数完整。发出去之前请完整看一遍、听一遍。 |
| `ready` | 完整检查（`--check full`）没有发现待处理的问题。 |
| `needs_review` | 有地方需要看一下，成片可能已经存在。 |

## 同一句说了两遍 {#find}

按编号来选。

```bash
framx prepare-edit talk.mp4 --words --json
framx edit-video shorter.mp4 --video talk.mp4 --version VERSION \
  --remove '{"transcript":"ID","sentences":[2],"words":[32]}'
```

第一条命令列出带编号的句子和词，还有第二条要用的版本号和文稿 ID。`--selection` 用句子编号，作用是保留这些句子。

建索引前先给出人名，转写就不会写错。

```bash
framx index talk.mp4 --names "陈晓宁"
```

## 两个画面并排 {#panels}

```bash
framx edit-video Pair.mp4 --size 1920x540 --panels \
  '{"clips":[{"source":"Day.mp4","in":2,"out":8},
    {"source":"Night.mp4","in":12,"out":18}],"sound":1}'
framx edit-video Swap.mp4 --video Pair.mp4 --panels '{"order":[1,0]}'
```

两段要一样长。`sound` 是用哪一路的声音，从 0 数起，`null` 表示静音。换位置之后声音不变，标签跟着画面走。

## 对比和保护 {#automate}

```bash
framx diff original.mp4 revised.mp4
framx diff original.mp4 revised.mp4 \
  --rules '{"version":1,"preserve":[{"track":"mix"}]}'
```

第一条列出画面和声音哪里变了。第二条在声音有变化时报失败。`edit-video` 配合 `--base` 和 `--version`，也能用同样的 `--rules`。[全部规则](https://github.com/Daveyuwang/framx/blob/main/docs/tools.md#compare-two-deliveries)

## 再要一次意见 {#self-review}

```bash
framx self-review clip.mp4 --agent codex --out option.mp4 \
  --brief "剪一段安静的冬日片头，片名叫《初雪》。"
```

它会把你的要求和几帧画面发给指定的智能体，占用它的额度。只有结果是 `proposed` 时才会写出新片子。把 `--brief` 换成 `--goal`，可以指定要改什么。

## 查工具 {#tools}

在命令前加 `framx`，在后面加 `--help` 看选项。智能体一开始只看到最常用的几个，其余的可以按名称调用。`framx tools` 会全部列出来。

| 命令 | MCP 工具 | 用途 |
| --- | --- | --- |
| `prepare-edit` | `prepare_edit` | 查原话、镜头或保存的工程。 |
| `edit-video` | `edit_video` | 剪一条片子，或修改它。 |
| `deliver-versions` | `deliver_versions` | 同一条片子出多个尺寸。 |
| `diff` | `diff_video` | 对比两条片子的画面和声音。 |
| `check` | `check_video` | 检查字幕、画面和声音。 |
| `frames` | `frames` | 按时间截取画面。 |
| `review` | `review` | 打开一条片子来审。 |
| `app` | `app` | 打开应用，或搜索素材库。 |
| `media` | `media` | 查文件信息，或列出文件夹。 |
| `index` | `index_video` | 转写视频，找出镜头。 |
| `transcript` | `transcript` | 按句或按词看带时间的文稿。 |
| `search` | `search` | 搜索对白、镜头和画面里的字。 |
| `shots` | `shots` | 生成镜头缩略图。 |
| `music` | `music` | 找节拍、小节和乐段。 |
| `snap` | `snap` | 把时间对齐到节拍或停顿。 |
| `plan` | `plan_cuts` | 把切点移到停顿处，凑合时长。 |
| `fix-words` | `fix_words` | 改正转写。 |
| `render` | `render` | 按片段清单渲染。 |
| `timeline` | `render` | 按 JSON 时间线渲染。 |
| `narrate` | `narrate` | 合成旁白。 |
| `generate` | `generate` | 生成图片或镜头。 |
| `creative-tools` | `creative_tools` | 查找适合这个镜头的工具。 |
| `video-prompts` | `video_prompts` | 查拍法。MCP 工具要用 `framx mcp --video-prompts` 开启。 |
| `self-review` | `self_review` | 试改一处画面。MCP 工具要用 `framx mcp --self-review` 开启。 |
| `export` | `export` | 导出给其他剪辑软件的工程。 |
| `backup` | `backup` | 把保存过的 framx 工程和原始素材备份到新文件夹。 |
| `restore` | `restore` | 从备份恢复一份能在当前库里续剪的副本。 |
| `adopt` | `adopt` | 保留用其他程序做的修改。 |
| `ask-to-accept` | `ask_to_accept` | 请用户接受一条检查结果。 |
| `settings` | `settings` | 查看或更改应用设置。 |
| `profile` | `profile` | 查看保存的偏好。 |
| `feedback` | `feedback` | 看审片时改了什么。 |
| `learn-rules` | `learn_rules` | 从过去的审片里找规则。 |
| `remember` | `remember` | 保存一条偏好。 |
| `forget` | `forget` | 删除一条偏好。 |

## 只在终端里用 {#local}

| 命令 | 用途 |
| --- | --- |
| `init` | 把 framx 接到智能体。 |
| `doctor` | 检查安装。 |
| `sample` | 复制练习用的样片。 |
| `skill` | 查看或安装剪辑说明。 |
| `tools` | 列出全部 MCP 工具。 |
| `call` | 在终端里调用 MCP 工具。 |
| `mcp` | 启动 MCP 服务。 |
| `inspect` | 查看成片的音视频流和工程记录。 |
| `reference` | 把成片存为样片。 |
| `lessons` | 看哪些问题反复出现。 |
| `usage` | 看工具调用花了多久。 |
