# 快速上手

用样片或自己的视频，几分钟剪出第一条。

## 安装 framx {#install}

需要一台 Apple 芯片的 Mac、[uv](https://docs.astral.sh/uv/getting-started/installation/) 和 Xcode 命令行工具。没装命令行工具，先运行 `xcode-select --install`。然后在终端里进入一个空文件夹。

```bash
uv tool install framx
framx init
framx sample
```

- `framx init` 把 framx 接到这台 Mac 上的智能体。加 `--dry-run` 可以先看它会改什么。
- `framx sample` 把一段 12 秒的产品视频复制成 `Speaker.mp4`。

以后更新，先运行 `uv tool upgrade framx`，再运行一次 `framx init`，让智能体读到新的说明。

## 在对话里要一条片子 {#chat}

在同一个文件夹里新开一个对话。之前就开着的对话里还没有 framx。

> 用 Speaker.mp4 剪一段八秒的产品预告，保留原配乐，最后两秒打出“Mono M01”，存成 Teaser.mp4。

然后只改一处，在这个对话或新对话里说都行。

> 把 Teaser.mp4 结尾的字改成“带着走”，别的都不动。

framx 会打开保存的工程，镜头和声音都保持原样。原始素材请留在原处。

剪自己的素材时，给出文件路径，说清楚留什么、多长。

> 从 /Users/me/Movies/talk.mp4 里剪出开会的那条规则和证明它的例子。15 秒以内，保留原速，加字幕。

如果 Codex 没有自动用 framx，在请求开头写上 `$framx`。工具没出现，请[检查连接](../agents/#connect)。

## 不用智能体，先试一试 {#local}

运行 `framx app`，点**编辑示例**。换一换四个镜头的顺序，改一下标题，再保存。原来的样片不会变。

想剪自己的视频，点**新建短片**，选好文件，打开**快剪**，[按时间或按句子来剪](../cut/#quick)。

## 让应用替你调用智能体 {#app}

1. 在**新建短片**里选文件，写下要保留什么。想好了第一句，就写出来。
2. 打开**剪辑选项**，设定时长、画幅和智能体。
3. 点**制作短片**。第一次处理带对白的素材，会下载约 1.6 GB 的语音模型。

> 开头直接放嘉宾说“第一单只赚了三块钱”的那句。保留他算账的过程，去掉前面的自我介绍，加字幕。

成片会出现在**素材库**，文件在 `~/Movies/framx`。第一次运行之前，先看一眼[工具权限](../agents/#access)。
