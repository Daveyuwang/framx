# 连接智能体

framx 支持 Claude Code、Codex、OpenCode、Antigravity 和 DeepSeek Harness。先在智能体自己的应用或命令行里登录。

## 接入并检查 {#connect}

```bash
framx init
framx doctor
```

`framx init` 会接入它找到的每个智能体。只接一个，就加 `--harness codex`，也可以是 `claude`、`opencode`、`antigravity` 或 `dsh`。其他 MCP 客户端用 `framx init --harness generic --json`，它会给出要添加的配置。

接好后新开一个对话。照平时的说法提需求就行，在 Codex 里也可以用 `$framx` 开头来指定。

工具没出现时，`framx doctor` 会告诉你怎么修。在应用里打开**设置 → 智能体**，点**再次检查**，展开**连接详情**，可以看到正在用的账号和程序。

## 选模型和推理强度 {#model}

这里的设置只管从应用里启动的任务。聊天窗口用它自己的模型。

1. 打开**设置 → 智能体**，展开一个智能体。
2. 选**模型**。列表里没有，就点**添加模型…**，填完整 ID。OpenCode 的格式是 `提供商/模型`。
3. 选**推理强度**。Claude Code 和 Codex 默认是 `xhigh`。

**自动**会先沿用打开应用的那个对话所用的模型，其次用智能体自己的设置。改动只对新任务生效。

## 在终端里设置 {#settings}

```bash
framx settings --agent codex --choices
framx settings --agent codex --model auto --effort auto
```

第一行列出可选项，第二行改回自动。

## 决定智能体能做什么 {#access}

**工具权限**选**智能体权限**，就沿用智能体自己的规则。应用里的任务没有人可以询问，需要批准的步骤会被拦下。选**完全访问**，任务就能直接使用终端、下载和已连接的工具。

处理没公开的素材之前，先看看[哪些内容会离开这台 Mac](../privacy/)。
