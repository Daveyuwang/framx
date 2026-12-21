# 连接智能体

framx 会调用 Mac 上的 Claude Code、Codex、OpenCode 或 DeepSeek Harness。先在终端里打开你要用的工具，确认已经登录。

## 接好后怎么确认 {#connect}

以 Codex 为例，先预览配置变更，再接入并检查。

```bash
framx init --dry-run
framx init --harness codex
framx doctor
```

只接入一个工具时，把 `codex` 换成 `claude`、`opencode` 或 `dsh` 即可。要配置本机检测到的所有客户端，直接运行 `framx init`。配置后新开一次对话。

在聊天里可以直接说想怎么剪。Codex 能发现 `create-and-edit-video-with-framx` 这个技能，是否自动选用取决于宿主。要明确指定，输入 `$framx`。如果旧会话缺少工具，运行 `framx doctor --json`，查看 `chat_editing` 里的本机启动器检查结果，再新开一次对话。

在 **Settings → Agents** 点 **Check again**。展开对应条目，再点 **Connection details**，核对登录账号、程序路径和模型 ID。其他 MCP 客户端可以用 `framx init --harness generic --json` 查看所需配置。

## 换模型，调推理强度 {#model}

1. 在 **Settings → Agents** 的 **Agent status** 下，点开你要用的智能体。
2. 在 **Model** 中选模型。新模型还没列出来时，点 **Add model…**，粘贴完整 ID，再点 **Add and use**。OpenCode 使用 `提供商/模型` 的格式。
3. 在 **Reasoning effort** 里选推理强度。Claude Code 和 Codex 默认用 `xhigh`。选 **Auto** 则交给智能体决定。

模型也有 **Auto**。它优先沿用打开 framx 的那次会话所用的模型，其次读取智能体自己的配置。改动只对新任务生效，已有对话仍用原来的设置。启动任务时，服务商会检查账号能否使用该模型。

## 从终端查看或重设 {#settings}

第一行列出可选项。第二行会把 Codex 新任务的模型和推理强度都改回自动选择。

```bash
framx settings --agent codex --choices
framx settings --agent codex --model auto --effort auto
```

也可以在发起任务的对话里让智能体通过 `settings` 工具修改。正在剪片的任务不能自行更改这些设置。

## 控制工具权限 {#access}

**Tool access** 默认是 **Full access**。无人值守时，智能体可以直接运行终端命令、下载文件和使用已连接的工具。选 **Agent permissions** 后，沿用智能体自己的权限设置。无人值守时，需要批准的操作会被拦下。处理未公开的素材前，先了解[哪些内容可能发到云端](../privacy/)。
