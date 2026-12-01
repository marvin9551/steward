# Steward

> 一个可以完整读完、可审计的个人 Agent。

[English](README.md) | 简体中文

Steward 是一个自托管的个人助理：连接任意 OpenAI 兼容模型，在你指定的工作目录里读写文件，在你批准后执行 shell 命令，并把每一轮对话存进本地 SQLite。

它同时也是一个**参考实现**。整个 harness 约 1,100 行 Python（含注释与文档字符串），主循环运行时只依赖一个第三方包（`httpx`）；可选的网页界面再加 FastAPI 与 uvicorn。核心细节没有被框架藏起来——工具调用怎么流式拼装、历史怎么裁剪、什么命令需要审批——每一处都可见、可改。

名字是有意的：steward 是替人打理事务的管家。它被授予访问权限，被期望待在自己的职责范围内，并且应当能解释自己做过什么。

## 状态

`0.1.0` —— 一个完整的单用户闭环：流式对话、工具调用、持久会话、权限、CLI 与本地网页界面。后续规划见 [docs/zh/roadmap.md](docs/zh/roadmap.md)。

## 快速开始

需要 Python 3.11+。

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[web]"      # 只用终端的话去掉 [web]

cp config.example.toml config.toml
# 编辑 config.toml：设置 base_url / model 和 key
# （或者 export STEWARD_API_KEY=...）

steward web        # 浏览器界面 http://127.0.0.1:8765
# 或者
steward            # 同一个循环的终端版本
```

首次运行会创建 `~/.steward/`（数据库）和 `~/.steward/workspace/`（文件工具唯一能访问的目录）。可以试试：

```text
you › 在这个目录建一个 notes.md，写三条今天的待办
```

## 命令

```bash
steward                          # 开始对话
steward web                      # 启动网页界面（自动打开浏览器）
steward web --port 9000 --no-open
steward chat --new               # 强制新建会话
steward chat --session <id>      # 恢复会话
steward sessions                 # 列出已保存会话
steward history <id>             # 打印模型实际看到的消息
steward chat --permission read-only
steward chat --yes               # 自动批准 shell 命令
steward --config ./my.toml chat
```

对话内命令：`/new`、`/sessions`、`/exit`。

## 网页界面

`steward web` 在 `http://127.0.0.1:8765` 提供单页界面。它和 CLI 用同一个 `Runner`、同一个 SQLite 会话库——你可以在浏览器里看对话，事后用 `steward history` 打印出来。

- 接口是 FastAPI + uvicorn，由可选依赖 `[web]` 安装；Agent 主循环本身仍然只有一个依赖。`/docs` 列出全部接口。
- 流式文字和工具调用通过 SSE 推送（`GET /api/stream`，带序号，刷新后能接上）。
- `run_shell` 弹的是审批卡片而不是终端提示：允许一次 / 本次运行始终允许 / 拒绝。
- 会话列表、权限模式、思考过程开关都在页面上；切换权限在下一次工具调用生效。
- 右上角齿轮打开 Provider 设置：选预设（DeepSeek、OpenAI、GLM、Moonshot、本地 Ollama，或 opencode go 这类内部网关），贴上 key，点**同步模型**直接从网关（`GET /v1/models`）拉取模型列表挑选，不用手打名字。保存写入 `~/.steward/settings.toml`（页面专用的覆盖文件，不会改写你的 config.toml）；`STEWARD_*` 环境变量始终优先，被锁定的字段在页面上会显示为锁定。
- 顶部的 **Provider** 页签常驻展示当前生效的配置，并把每个已保存的档案渲染成卡片——点一下切换、确认后删除。档案来自设置对话框里的「另存为档案」。

构建产物已提交进仓库，运行界面不需要 Node 工具链。源码在 `web/`（React 18 + Vite + Tailwind + shadcn/ui），重新构建：

```bash
make web      # cd web && npm ci && npm run build -> steward/web/static
make web-dev  # Vite 开发服务器 :5173，把 /api 代理到 :8765
```

### OpenAI 兼容供应商

在「设置 → 供应商」选择「OpenAI 兼容（自定义）」，填写供应商的 Base URL、API Key 和模型 ID。Base URL 支持 `https://gateway.example/v1` 或完整的 `https://gateway.example/v1/chat/completions`，网关自定义的路径前缀会保留。

可以先「同步模型」选择模型，也可以直接填写模型 ID；不提供模型列表接口的供应商仍可通过手动填写接入。「测试连接」使用当前表单中的地址、Key 和模型，不需要提前保存，也不会改动正在使用的配置。测试通过后保存，可选填名称另存为供应商预设。

兼容协议为 Chat Completions，支持流式输出、工具调用和返回普通 JSON 的网关。Agent 执行工具需要模型支持 `tools`；仅提供 Responses 或原生 Anthropic 接口的服务需要先提供 Chat Completions 兼容端点。

## 定时任务

在侧边栏打开「定时任务」，可以创建、编辑、启停、删除任务，也可以立即执行。时间使用服务所在机器的本地时区，采用五段 Cron 表达式，例如 `0 9 * * *` 表示每天 9:00。星期日可写为 `0` 或 `7`；日期与星期都有限制时，匹配任意一个即可。

任务存在 SQLite 中，服务运行时每 30 秒检查一次。每次执行会创建独立会话，完成后可从会话列表查看结果。同一任务不会同时运行两次，执行期间遇到的调度会跳过；失败后等待下一次计划执行，不会立即反复重试。修改时间或重新启用任务时，从当前时间计算下一次执行。

任务继承当前模型、权限和步数等配置，不会自动提升权限。后台执行没有审批人，因此需要审批的工具在未配置自动批准时会被拒绝；只读模式始终禁止写入和 Shell。手动执行接口 `POST /api/scheduled-tasks/{task_id}/run` 立即返回新会话 ID，同一任务正在执行时返回 `409`。

## 配置

页面上能编辑的所有配置都存在 `steward.db`（SQLite）的 `settings` 表里：供应商端点 / 模型 / key、temperature、用量上报、权限模式，以及命名档案。在网页设置对话框里修改即可——不再有需要手工编辑的配置文件。

只有数据库**位置**在 SQLite 之外配置。环境变量（优先级从弱到强：默认值 → 数据库 → 环境变量）：

| 变量 | 含义 |
| --- | --- |
| `STEWARD_API_KEY` | 模型 API Key（钉住该字段） |
| `STEWARD_BASE_URL` | OpenAI 兼容的 base URL（钉住该字段） |
| `STEWARD_MODEL` | 模型 id（钉住该字段） |
| `STEWARD_WORKSPACE` | 工作目录 |
| `STEWARD_DATA_DIR` | 数据库 / 数据目录 |
| `STEWARD_PERMISSION` | `read-only`、`workspace-write`、`full`（钉住权限模式） |

环境变量会**钉住**对应字段：设置对话框将其锁定，因为环境变量在每次重启时都会胜出。仍在使用旧 `config.toml` / `settings.toml` 的部署会在首次启动 web 时迁移进数据库，之后这些文件被忽略。

任意 OpenAI 兼容端点都可以：OpenAI、DeepSeek、GLM、Qwen、Moonshot、MiniMax、本地 Ollama / vLLM，或聚合网关。模型需要支持工具调用。

## 安全模型

三档权限：

| 模式 | 文件 | Shell |
| --- | --- | --- |
| `read-only` | 只读 | 拒绝 |
| `workspace-write`（默认） | 只读；每次写/编辑**先询问** | 每次调用前询问 |
| `full` | 在工作目录内读写 | 不询问，直接执行 |

`ask-before-write` 作为已废弃的别名仍然可用——它原本就和 `workspace-write` 行为一致。

需要明确的是：**这不是沙箱**。文件工具会解析路径并拒绝工作目录之外的访问，shell 子进程只继承一小份环境变量白名单；但 shell 命令仍然拥有你当前用户的全部权限。如果需要真正的隔离，请把 Steward 放进容器，或使用操作系统级沙箱（bubblewrap / Seatbelt）。详见 [docs/zh/decisions.md](docs/zh/decisions.md)。

Key 除了发往配置的 `base_url` 之外，不会发往任何地方。

## 目录结构

```
web/                     React 18 + Vite + Tailwind + shadcn/ui（页面源码）
steward/
  cli.py                 参数、REPL、事件渲染、审批提示
  config.py              TOML + 环境变量覆盖
  core/
    runner.py            Agent 主循环（建议先读这个文件）
    context.py           按完整 turn 裁剪 + 工具输出压缩
    prompt.py            系统提示词
    events.py            类型化事件（UI 的渲染契约）
  providers/
    openai_compat.py     httpx + 手写 SSE + tool_calls 拼装
  tools/
    base.py              注册表、schema、超时与截断
    fs.py                read / write / edit / list，限定在工作目录
    shell.py             run_shell，环境变量白名单
  policy/permissions.py  allow / ask / deny 权限表
  session/store.py       追加式 SQLite 会话日志
  web/
    api.py               FastAPI 路由、JSON、SSE、静态文件
    server.py            uvicorn 启动、端口选择
    service.py           同时只跑一轮、把消息渲染成 block
    stream.py            带序号的事件日志
    approvals.py         允许一次 / 始终允许 / 拒绝
    static/              构建产物（已提交）
```

## 文档

- [docs/zh/architecture.md](docs/zh/architecture.md) —— 数据流、消息模型、工具契约、上下文预算、数据库结构。
- [docs/zh/decisions.md](docs/zh/decisions.md) —— 每个设计选择背后的原因。
- [docs/zh/roadmap.md](docs/zh/roadmap.md) —— 分阶段计划，以及每个阶段要学什么。
- [docs/zh/learning.md](docs/zh/learning.md) —— 实验、阅读地图、评测方案。
- [docs/zh/vscode.md](docs/zh/vscode.md) —— 在 VS Code 中启动与断点调试。

（英文原版见 [README.md](README.md) 与 [docs/architecture.md](docs/architecture.md)。）

## 测试

```bash
python3 -m unittest discover -s tests -v
```

测试会回放录制的 SSE 分片、覆盖每个工具、并用脚本化的 provider 驱动主循环——不需要网络和 API Key。Web 测试覆盖事件日志、审批登记表和 HTTP 接口；没装 `[web]` 依赖时会自动跳过。

## 许可证

MIT。
