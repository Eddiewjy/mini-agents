# MiniHermes — hermes-agent 核心的微型可运行复刻

一个约 600 行的 MVP，把 [NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent)
最"承重"的抽象抽出来，可**完全离线**运行（内置 mock provider，无需 API key / 网络），
也可切到真实的 OpenAI 兼容端点。架构详解见同目录的 [`ARCHITECTURE.md`](./ARCHITECTURE.md)。

> 📖 想从 0 学？读 [手把手教程 `TUTORIAL.md`](./TUTORIAL.md)（本 README 是参考手册）。

## 复刻了什么

| 文件 | 职责 | 对应 hermes |
|---|---|---|
| `registry.py` | 工具系统：`register` / `get_definitions` / `dispatch` | `tools/registry.py` |
| `providers.py` | LLM 抽象 + 归一化 `AssistantMessage`；MockProvider（离线）/ OpenAICompatProvider | `agent/chat_completion_helpers.py` |
| `system_prompt.py` | 三层缓存 prompt（stable / context / volatile） | `agent/system_prompt.py` |
| `skills.py` | `SKILL.md` + frontmatter 存储，索引进 prompt | `agent/skill_utils.py`, `learning_graph.py` |
| `memory.py` | `MEMORY.md`（`\n§\n` 分块）+ 关键词 prefetch | `agent/memory_provider.py`, `memory_manager.py` |
| `agent.py` | **turn 循环** + **turn 后的自我进化复盘** | `agent/conversation_loop.py`, `background_review.py` |
| `tools.py` | 3 个示例工具：`calc` / `write_file` / `remember` | `tools/*_tool.py` |
| `cli.py` | 会话启动 / REPL / demo | `cli.py` |

## 运行

```bash
# 从本项目目录运行

# 1) 脚本化离线演示（推荐先看这个）
python3 -m minihermes.cli --demo --profile /tmp/minihermes-demo

# 2) 交互式 REPL（mock provider，离线）
python3 -m minihermes.cli
#   /state 查看已学技能与记忆，/quit 退出

# 3) 接真实模型（任意 OpenAI 兼容端点）
export OPENAI_API_KEY=sk-...
python3 -m minihermes.cli --live --model gpt-4o-mini
#   或自定义端点： --base-url https://openrouter.ai/api/v1
```

`--demo` 的四轮对话演示了完整闭环：

1. `My name is Ada and I prefer concise answers.` → 触发 `remember` 工具写入记忆，复盘 fork 又独立地把用户事实curate进 `MEMORY.md`。
2. `Please compute 6 * 7 + 8.` → `calc` 工具 → `50`。
3. `Write to a file: ...` → 一轮里连续调用两个工具。
4. `What is 100 / 4?` → 复用已学到的 `calc`。

每次成功用完一个新工具，后台复盘会**自动沉淀一条 `using-<tool>` 技能**到磁盘；
`MEMORY.md` 跨会话持久化，第二个 session 能 prefetch 召回。

## 核心循环（`agent.py::Agent.run_turn`）

```
序幕：拼 3 层 system prompt；把记忆 prefetch 注入到「用户消息」(不进 system，保 cache)
while 未超 max_iterations：
    api_messages = [system] + 剥离 sidecar 后的历史
    assistant = provider.complete(api_messages, tool_defs)   # 归一成 {content, tool_calls}
    if assistant.tool_calls:
        逐个 dispatch，结果作为 role:"tool" 消息追加      # 注入 workspace / memory
        continue
    else:
        final = assistant.content; break
收尾：background_review(agent)   # fork 出「只写记忆/技能」的复盘，沉淀经验
```

## 与真实 hermes 的取舍

**保留**：纯 dict 的 OpenAI 消息模型、每-turn 循环结构、工具注册/派发契约、三层
prompt、SKILL.md/MEMORY.md 磁盘格式、"turn 后 fork 受限复盘"这一招牌学习闭环、
provider 归一化。

**刻意省略**（属于工程加固，非核心概念）：prompt cache 字节稳定、并发/分段工具执行、
上下文压缩、计费/配额、7 种终端后端、MoA、SQLite 持久化、大量 provider 适配器、
prompt 注入沙箱。MockProvider 用启发式规则替代 LLM 的决策，复盘用启发式 reviewer
替代 LLM fork——两者跑的是**完全相同的循环/注册表/消息管线**，只是把"模型判断"换成
确定性规则，从而无需网络即可端到端演示。
