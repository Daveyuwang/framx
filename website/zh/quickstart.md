# 快速上手

在搭载 Apple 芯片的 Mac 上，可以先试剪样片、裁一段自己的素材，也可以把访谈交给 Codex 或 Claude Code 来剪。

## 安装并打开 framx {#install}

先装好 [uv](https://docs.astral.sh/uv/getting-started/installation/)、Python 3.12 或更高版本，以及 Xcode 命令行工具。缺少命令行工具时，在终端运行 `xcode-select --install`。

首次安装时，依次运行下面的命令。如果之前用 uv 从 PyPI 装过 framx，把第一行换成 `uv tool upgrade framx` 即可。

```bash
uv tool install framx
framx init
framx sample
```

`init` 会为本机已安装的智能体配置 framx。如果只想预览配置变更，先运行 `framx init --dry-run`。想在聊天里剪片，配置好后新开一次对话。如果列表里找不到智能体，请[检查连接](../agents/#connect)。

`framx sample` 把内置样片复制成当前目录下的 `Speaker.mp4`，需要 0.9.3 或更高版本。发布前，请将第一步换成[安装候选版本](https://github.com/Daveyuwang/framx/blob/main/docs/setup.md#try-the-current-checkout)。用 `framx doctor` 检查安装，用 `framx app` 打开编辑器。

## 直接在聊天里剪片 {#chat}

在当前目录里开一个新会话，试试用一句话剪样片。

> 用 Speaker.mp4 剪一段八秒的产品预告，保留原配乐，最后两秒打出“Mono M01”，存成 Teaser.mp4。

换成自己的素材时，把本地文件路径发给智能体，像平时一样说需求。如果希望明确指定工具，在 Codex 的请求前写上 `$framx`。

> 从 /Users/me/Movies/talk.mp4 里剪出开会的那条规则和实施结果。保留原速，控制在 15 秒内，加字幕，把成片给我。

接着说“左上角加一行小字「一条规则」，只在前两秒显示。保留声音和字幕，另存为 Rule.mp4。”

在同一台 Mac 上另开一个会话，发给智能体 Rule.mp4 的路径，试试“把「一条规则」改成「会议笔记」，给我[方形和竖屏各一版](../export/#versions)”。原素材、成片和本地编辑记录都还在原处时，就能找回可改的标题。也可以[全程用命令行](../commands/#direct)。

## 不登录也能试剪 {#local}

首次打开时点 **Edit sample**。在 **Shots** 里移动四个镜头，播放调整后的片子。剪自己的视频就选 **New clip → Choose a file… → Quick cut**。用 I 和 O 选起止点，用 S 分割，点 **Create cut** 保存可继续修改的成片。

剪访谈可以在 **Quick cut** 里点 **Select by text**，在本机转写或复用已有的转写。搜索一句原话，用 Enter 和 Shift+Enter 在原文中跳到下一处或上一处。点文字试听，点 **+** 保留。按住 Shift 再点另一句，可以选中间整段。用 **Play selection** 听顺序，点 **Use selection** 回到时间轴微调。开启字幕会同时保存 SRT 文件。点 **Copy for agent** 可以把当前选段交给你选的对话。

如果只想删掉一次口误，把 **Keep** 切换成 **Remove**，勾出说错的几句。点 **Play joins** 试听每个剪口前后，再用 **Remove selection** 把原片的其余部分按原顺序放回时间轴。之前的选段可以撤销恢复。

手头没有素材时，可以在输入框下方选择**动态标题**。输入标题，播放预览。[用时间线做同一段动态片头](../timeline/#motion)。

## 选一段有对白的素材 {#source}

先到 **Settings → Agents** 看一下工具权限。新安装默认沿用**智能体权限**，无人值守时会拦下需要批准的操作。选择**完全访问**后智能体可直接调用工具。升级会保留之前设置的权限。你还可以[指定模型和推理强度](../agents/#model)。

在首页或新建短片页选文件，写下剪辑要求。要改默认设置，展开**剪辑选项**，选择按说话内容来剪，时长选 **45 秒**，画幅选 **9:16**。手头没有素材也可以[从一个想法开始](../create/)。

## 说清楚哪几句值得留 {#brief}

假设你在剪一期播客，嘉宾聊到第一次创业。可以在 **What should the clip say?** 里这样写。

> 开头直接放嘉宾说“第一单只赚了三块钱”的那句。保留他算账的过程，去掉前面的自我介绍。加中文字幕，人名按片头写。

选好智能体，点 **Make the clip**。第一次转写要下载约 1.6 GB 的语音模型。下次剪同一份素材时，可以复用已有的索引。

## 找到成片 {#result}

在 **Library → Recent clips** 找到成片。点缩略图进入编辑器，点 **Review** 快速审片。成片默认保存在 `~/Movies/framx`。如果 **Checks** 里有提示，点时间码，再播放前后几秒。发现问题可以[自己改，或让智能体再剪一版](../review/)。
