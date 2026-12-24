# 常见问题

先保留原素材和上次保存的成片，再按遇到的情况排查。

## 终端找不到 framx {#start}

安装后提示 `command not found`，先运行 `uv tool update-shell`，再重新打开终端。用下面两行确认版本和运行环境。

```bash
framx --version
framx doctor
```

如果提示缺少开发工具，运行 `xcode-select --install`。第一次给带对白的视频建索引时，还要预留约 1.6 GB 空间下载语音模型。

## 智能体没显示，或选了模型却跑不起来 {#agent}

先在对应工具的命令行里登录，运行 `framx init`，再开一次新对话。到 **Settings → Agents** 点 **Check again**，展开 **Connection details** 核对程序路径。如果账号用不了指定模型，先改回 **Auto**，新建任务再试。[查看接入步骤](../agents/)。

## 点了 Open in editor 没反应 {#browser}

点 **Open in browser**，或复制卡片里的地址，在同一台 Mac 的浏览器里打开。地址里带有会话密钥，请勿转发。页面过期时，运行 `framx app`，从 **Library** 重新打开。知道成片路径的话，也可以把下面的路径换成自己的文件，直接打开。

```bash
framx review "/成片目录/访谈精剪.mp4"
```

如果浏览器多开了一个标签页，没保存的修改在两边都能看到。选其中一个继续改就行。

## 为什么不能采用新版 {#blocked}

查看受保护的内容是否被改动，或检查结果是否无法确认。例如只想换片尾画面，音乐却跟着变了，就点 **Request a repair**，写明从第几秒开始听出差别。修好后再对照两版试听。[了解如何保留画面或声音](../review/#protect)。

## 导入工程后提示素材离线 {#offline}

确认源文件还在原来的位置，外接硬盘已经接好。检查时间线旁边的静帧和图片序列文件夹有没有一起复制。到剪辑软件里重新链接缺少的素材，再[对照成片检查](../export/#check)。
