# 快速上手

用一段讲座或访谈，剪出一条 45 秒的竖屏视频。你需要一台搭载 Apple 芯片的 Mac，以及已经登录的 Claude Code、Codex 等编程智能体。

## 安装并打开 framx {#install}

先装好 [uv](https://docs.astral.sh/uv/getting-started/installation/)、Python 3.12 或更高版本，以及 Xcode 命令行工具。缺少命令行工具时，在终端运行 `xcode-select --install`。

下面的命令安装 GitHub 主分支上的版本，与本文档一致。如果想用 PyPI 正式版，把第一行换成 `uv tool install framx` 即可。

```bash
uv tool install git+https://github.com/Daveyuwang/framx@main
framx init
framx doctor
framx app
```

`init` 会为本机已安装的智能体配置 framx。如果只想预览配置变更，先运行 `framx init --dry-run`。想在聊天里剪片，配置好后新开一次对话。如果列表里找不到智能体，请[检查连接](../agents/#connect)。

## 选一段有对白的素材 {#source}

先到 **Settings → Agents** 看一下工具权限。默认的 **Full access** 允许智能体直接调用工具。如果改为 **Agent permissions**，需要你批准的操作会被拦下。你还可以[指定模型和推理强度](../agents/#model)。

点 **New clip → Choose a file…** 导入视频。按说话内容来剪，选 **What is said**。时长选 **45 s**，画幅选 **9:16**。手头没有素材也可以[从一个想法开始](../create/)。

## 说清楚哪几句值得留 {#brief}

假设你在剪一期播客，嘉宾聊到第一次创业。可以在 **What should the clip say?** 里这样写。

> 开头直接放嘉宾说“第一单只赚了三块钱”的那句。保留他算账的过程，去掉前面的自我介绍。加中文字幕，人名按片头写。

选好智能体，点 **Make the clip**。第一次转写要下载约 1.6 GB 的语音模型。下次剪同一份素材时，可以复用已有的索引。

## 找到成片 {#result}

在 **Library → Recent clips** 找到成片。点缩略图进入编辑器，点 **Review** 快速审片。成片默认保存在 `~/Movies/framx`。如果 **Checks** 里有提示，点时间码，再播放前后几秒。发现问题可以[自己改，或让智能体再剪一版](../review/)。
