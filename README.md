# mini-agents

[![CI](https://github.com/Eddiewjy/mini-agents/actions/workflows/ci.yml/badge.svg)](https://github.com/Eddiewjy/mini-agents/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](./LICENSE)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](./CONTRIBUTING.md)

> 把热门 Agent / AI 基础设施项目，逐一复刻成**可运行的微型版本**——只保留最"承重"的核心设计与理念，剔除工程加固与业务噪声，专门用于**学习、记录与分享**。

大型 Agent 项目（DeerFlow、hermes-agent、各类 CLI Harness……）动辄十万行，真正的
"骨架"往往只有几百行：一个 ReAct 循环、一套状态 reducer、一层工具注册表、一个
prompt 拼装策略。这个仓库把每个项目蒸馏成一个 **300–800 行、零/极少依赖、能离线跑起来**
的 mini 版本，配一份「概念 → 源码映射 → 可运行 demo → 刻意省略项」的说明，让核心设计
一眼看懂、动手可跑。

**为什么做这个？** 读大项目源码最难的不是读不懂某一行，而是被工程噪声（鉴权、
计费、并发、多后端适配）淹没，看不清"它到底靠哪个设计工作"。每个 mini 把那个承重
设计单独拎出来、做成能亲手跑、能打断点的最小系统——先在 mini 里建立心智模型，再回
大项目里对照源码，效率完全不同。

## 🎓 教程从这里开始

**想从 0 系统学习？先读 [学习总纲 `docs/README.md`](./docs/README.md)** —— 它把 6 个
项目排成一条由浅入深的学习路径，每篇配一份手把手 `TUTORIAL.md`（从一个问题出发 →
跟着代码走 → 动手实验 → 自检）。

| 顺序 | 教程 | 你会学到 | 难度 |
|---|---|---|---|
| 1 | [mini-swarm](./projects/mini-swarm/TUTORIAL.md) | agent 运行循环 + 多 agent **handoff** 交接 | ⭐ |
| 2 | [mini-hermes](./projects/mini-hermes/TUTORIAL.md) | 工具注册/调用 + 三层 prompt + **自进化学习闭环** | ⭐⭐ |
| 3 | [mini-memgpt](./projects/mini-memgpt/TUTORIAL.md) | 有限窗口下的"无限记忆"：**分页 / 驱逐 / 摘要** | ⭐⭐ |
| 4 | [mini-deerflow](./projects/mini-deerflow/TUTORIAL.md) | 把循环/状态/中间件/子 agent 组装成**完整运行时** | ⭐⭐⭐ |
| 5 | [mini-mcp](./projects/mini-mcp/TUTORIAL.md) | 工具/数据**跨进程标准暴露**：MCP 线协议 | ⭐⭐ |
| 6 | [mini-layered-cli](./projects/mini-layered-cli/TUTORIAL.md) | 上百个能力的工具层怎么**分层**才不腐化 | ⭐⭐ |

> 每个项目有两份文档：`README.md` 是参考手册（查阅用），`TUTORIAL.md` 是手把手教程（学习用）。

## 📦 已收录

| 项目 | 类别 | 语言 | 复刻自 | 核心看点 | 一键运行 |
|---|---|---|---|---|---|
| [`mini-deerflow`](./projects/mini-deerflow) | 运行时 / 编排 harness | Python | [bytedance/deer-flow](https://github.com/bytedance/deer-flow) | LangGraph 式 ReAct 循环、typed-channel 状态 reducer、Sandbox 抽象、中间件洋葱模型、Subagent 上下文隔离 | `python3 -m mini_deerflow.demo` |
| [`mini-swarm`](./projects/mini-swarm) | 多 Agent 编排 | Python | [openai/swarm](https://github.com/openai/swarm) | **HANDOFF 协调原语**：工具函数 return 一个 Agent 即交接控制权、routine（指令+工具）、context_variables 线程化 | `python3 -m mini_swarm.demo` |
| [`mini-hermes`](./projects/mini-hermes) | 自进化 / 学习闭环 | Python | [NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent) | 工具注册表、三层缓存 prompt、SKILL.md/MEMORY.md 存储、**turn 后 fork 受限复盘的自进化学习闭环** | `python3 -m minihermes.cli --demo` |
| [`mini-memgpt`](./projects/mini-memgpt) | 记忆 / Memory | Python | [letta-ai/letta](https://github.com/letta-ai/letta) (MemGPT) | **OS 式虚拟上下文管理**：固定窗口 vs 无界外部存储、工具化自编辑记忆、内存压力驱逐 + 递归摘要分页 | `python3 -m mini_memgpt.demo` |
| [`mini-mcp`](./projects/mini-mcp) | 工具协议 / 互操作 | Python | [Model Context Protocol](https://modelcontextprotocol.io) | JSON-RPC 2.0 over stdio 线协议、initialize 能力协商、tools/resources/prompts 三原语、逐帧可见的端到端往返 | `python3 -m mini_mcp.demo` |
| [`mini-layered-cli`](./projects/mini-layered-cli) | 工具层基础设施 | Node/JS | 大型多域命令行工具的分层架构 | 严格分层的 CLI 架构：commands→handlers→api→utils、边界校验、统一输出契约、可注入 transport | `node bin/mini-cli.js weather search --keyword beijing` |

> 每个项目都能**完全离线**运行：用脚本化 / mock provider 替代真实 LLM 与网络，跑的是
> 与真实项目**完全相同**的循环、注册表、状态与管线，只是把"模型判断"换成确定性规则。

## 🚀 快速开始

```bash
git clone <this-repo> mini-agents && cd mini-agents

# DeerFlow 微型版：状态累积 / 沙箱越权防护 / 子 agent 隔离
cd projects/mini-deerflow && python3 -m mini_deerflow.demo

# hermes 微型版：工具调用 + 记忆持久化 + 技能自进化
cd projects/mini-hermes && python3 -m minihermes.cli --demo --profile /tmp/mh

# 分层 CLI 微型版
cd projects/mini-layered-cli && node bin/mini-cli.js weather search -j && npm test

# Swarm 微型版：HANDOFF 交接（工具 return Agent）+ context_variables 累积
cd projects/mini-swarm && python3 -m mini_swarm.demo

# MemGPT 微型版：固定窗口 vs 外部存储、内存压力驱逐 + 递归摘要分页
cd projects/mini-memgpt && python3 -m mini_memgpt.demo

# MCP 微型版：stdio 上的 JSON-RPC 端到端往返（逐帧可见）
cd projects/mini-mcp && python3 -m mini_mcp.demo
```

无需 API key、无需网络即可看到完整闭环。想接真实模型的项目会在各自 README 说明。
想一次性验证所有项目：在仓库根运行 `bash run_all.sh`（CI 也跑这个）。

## 🗺️ Roadmap（计划收录）

按类别持续扩充。想认领某一项或提议新项目，请开一个
[「收录新 mini」issue](https://github.com/Eddiewjy/mini-agents/issues/new/choose)。

- [x] 运行时 / 编排 harness — `mini-deerflow`
- [x] 多 Agent 编排 — `mini-swarm`
- [x] 自进化 / 学习闭环 — `mini-hermes`
- [x] 记忆 / Memory — `mini-memgpt`
- [x] 工具协议 / 互操作 — `mini-mcp`
- [x] 工具层基础设施 — `mini-layered-cli`
- [ ] RAG / 检索 — `mini-graphrag`（社区发现 + 分层摘要）
- [ ] 代码 Agent — `mini-swe-agent`（ACI）或 `mini-aider`（repo map + edit format）
- [ ] 声明式 prompt 编程 — `mini-dspy`（signature + compile）
- [ ] 推理 / 规划策略 — `mini-tot`（思维树）/ `mini-reflexion`（反思重试）
- [ ] GUI / 浏览器控制 — `mini-browser-use`（感知-动作循环）
- [ ] 评测 / 可观测 — `mini-trace`（trace 树）/ `mini-eval`（LLM-as-judge）

## 🧭 仓库理念

- **只留骨架**：保留能"改变系统行为"的核心抽象，删掉鉴权、计费、并发加固、多后端适配等工程层。
- **可运行优先**：每个 mini 都能一条命令跑起来，离线、确定性、可复现。
- **概念可追溯**：每份 README 都有一张「mini 文件 → 真实源码」映射表和一份「刻意省略项」清单，
  既方便回到大项目里读源码，也讲清楚"为什么这样简化不失真"。
- **学习记录**：这是一个持续生长的学习档案，欢迎新增更多热门项目的 mini 版本。

## 📐 命名与结构约定

统一命名，便于检索与横向对比：

- 目录名：`projects/mini-<项目名>`，全小写、连字符分隔（如 `mini-deerflow`）。
- 每个项目**自包含**：源码 + `README.md` + 可运行 demo/测试，独立于其他项目。
- 每份项目 README 遵循统一模板（见 [`TEMPLATE.md`](./TEMPLATE.md)）：
  1. 一句话定位（复刻自谁、约多少行、能干什么）
  2. **运行方式**（离线一键跑）
  3. **核心心智模型**（一张图或一段话讲清"这东西到底是什么"）
  4. **mini 文件 → 真实源码** 映射表
  5. **刻意省略项**（说明取舍）
- 语言不限（Python / Node / …），运行说明写在各自 README。

## 🤝 参与贡献

见 [`CONTRIBUTING.md`](./CONTRIBUTING.md)。核心流程：先开 issue 认领 → 从大项目里
找出"承重抽象" → 写一个能离线跑的最小复刻 → 按 [`TEMPLATE.md`](./TEMPLATE.md) 补齐
映射表与省略项 → `bash run_all.sh` 全绿后开 PR。参与请遵守
[`CODE_OF_CONDUCT.md`](./CODE_OF_CONDUCT.md)。

## 📄 License

[MIT](./LICENSE)。复刻代码仅用于学习目的；各原项目版权归其原作者所有。
