# 🎓 学习总纲 / Learning Path

> 这是 `mini-agents` 的**教程入口**。如果你想"从 0 理解现代 AI Agent 是怎么搭起来的"，
> 按下面的顺序走，每个项目配一篇手把手 [`TUTORIAL.md`](../projects)。
>
> 每个 mini 都能**离线跑**、代码只有几百行、盯住**一个**承重设计。先在 mini 里建立
> 心智模型，再回大项目对照源码。

## 怎么用这份教程

每个项目目录下有两份文档，分工不同：

- **`README.md`** — 参考手册：是什么、mini→真实源码映射表、刻意省略项。**懂了之后查阅用。**
- **`TUTORIAL.md`** — 手把手教程：从一个问题出发 → 跟着代码走一遍 → 动手实验 → 回到真实项目。**从 0 学习用。**

建议每篇的走法：先按「30 秒跑起来」把 demo 跑通看输出 → 读「从一个问题出发」建立动机 →
跟着「代码走一遍」对照源码 → 做「动手实验」→ 用「自检小测」验证。

## 推荐学习顺序（由浅入深）

一条主线：**先搞懂单个 agent 的循环，再逐步加上工具、记忆、编排、协议、工程化。**

| 顺序 | 项目 | 你会学到的核心问题 | 难度 |
|---|---|---|---|
| 1 | [`mini-swarm`](../projects/mini-swarm/TUTORIAL.md) | 一个 agent 的"运行循环"长什么样？多个 agent 之间**怎么交接控制权**（handoff）？ | ⭐ |
| 2 | [`mini-hermes`](../projects/mini-hermes/TUTORIAL.md) | 工具怎么注册和调用？prompt 怎么分层省 token？agent 怎么**从经验里自我进化**？ | ⭐⭐ |
| 3 | [`mini-memgpt`](../projects/mini-memgpt/TUTORIAL.md) | 上下文窗口有限，怎么让 agent 拥有"无限记忆"？**分页/驱逐/摘要**如何工作？ | ⭐⭐ |
| 4 | [`mini-deerflow`](../projects/mini-deerflow/TUTORIAL.md) | 把循环、工具、状态、中间件、子 agent 组装成一个**完整运行时**，要解决哪些工程问题？ | ⭐⭐⭐ |
| 5 | [`mini-mcp`](../projects/mini-mcp/TUTORIAL.md) | 工具/数据怎么**跨进程、跨语言**标准化地暴露给模型？MCP 协议到底传了什么？ | ⭐⭐ |
| 6 | [`mini-layered-cli`](../projects/mini-layered-cli/TUTORIAL.md) | 一个有几百个能力的工具层，怎么**分层设计**才不会腐化？ | ⭐⭐ |

> 不想按顺序也行：每篇教程都自包含。上表只是"最省力"的路径。

## 学完这一套，你会建立的整体心智模型

```
                         ┌─────────────── 一个 Agent ───────────────┐
      用户消息 ──────────▶│  拼 prompt → 调模型 → 要工具? → 执行 → 循环  │──▶ 最终回答
                         └───────┬──────────┬──────────┬────────────┘
                                 │          │          │
                    ┌────────────┘   ┌──────┘   ┌──────┘
              工具系统 (hermes)   记忆/上下文    多 agent 交接
              工具协议 (mcp)      分页 (memgpt)  handoff (swarm)
                                                子 agent 隔离 (deerflow)
```

真实的 agent 框架 = 上面这些设计的**组合 + 工程加固**。你在这套 mini 里逐个吃透它们，
就拿到了读任何大型 agent 项目源码的"钥匙"。

## 想贡献一篇新教程？

见 [`TUTORIAL_TEMPLATE.md`](../TUTORIAL_TEMPLATE.md) 和 [`CONTRIBUTING.md`](../CONTRIBUTING.md)。
