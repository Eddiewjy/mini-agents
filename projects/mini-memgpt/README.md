# mini-memgpt — MemGPT / Letta 核心的微型可运行复刻

一个约 850 行（含大量注释，纯代码 ~680 行）、**零依赖**、可**完全离线运行**的微型复刻，
蒸馏自 [MemGPT / Letta](https://github.com/letta-ai/letta)（论文 *MemGPT: Towards LLMs
as Operating Systems*）。用确定性的启发式 **mock LLM** 替代真实模型与网络——跑的是
与真实 Letta **完全相同**的「虚拟上下文管理 + 自编辑记忆 + 分页」循环，只把"模型判断"
换成规则，因此无需 API key / 网络即可看到完整闭环。

> 📖 想从 0 学？读 [手把手教程 `TUTORIAL.md`](./TUTORIAL.md)（本 README 是参考手册）。

## 运行

```bash
cd projects/mini-memgpt
python3 -m mini_memgpt.demo
```

会打印出内存压力、消息驱逐、递归摘要写回、以及后续从外部存储把旧事实"翻页"回来的全过程。

## 核心心智模型（这东西到底是什么）

MemGPT 的一句话：**把 LLM 当操作系统，给它做"虚拟内存"**。上下文窗口是有限的物理内存，
外部存储是无限的磁盘，Agent 通过**工具调用**自己管理这两者之间的换入换出。

```
        固定大小的 MAIN CONTEXT (窗口，会算 token，会溢出)
   ┌──────────────────────────────────────────────────────┐
   │ [system instructions]   静态指令                       │
   │ [core memory blocks ]   自编辑工作记忆 <persona><human> │ ← core_memory_append/replace
   │ [recursive summary  ]   被驱逐历史的压缩摘要            │ ← 队列管理器写回
   │ [FIFO message queue ]   最近的原始消息                 │
   └──────────────────────────────────────────────────────┘
              │  token 超过阈值 → MEMORY PRESSURE
              │  ① 驱逐最老消息   ② 已在 recall 中不丢失   ③ 摘要写回上面
              ▼
        无限大的 EXTERNAL CONTEXT (磁盘，只能靠工具翻页回来)
   ┌────────────────────────┐   ┌────────────────────────────┐
   │ Recall Storage         │   │ Archival Storage            │
   │ 完整对话日志            │   │ Agent 主动写入的长期事实库   │
   │ conversation_search →  │   │ archival_memory_insert →    │
   │                        │   │ archival_memory_search  →   │
   └────────────────────────┘   └────────────────────────────┘
```

**三个承重设计**：

1. **OS 式虚拟上下文**：模型每步只看到固定大小的 main context（`context.py`），
   永远看不到完整历史；更老的东西只能靠**调工具**翻回来。
2. **自编辑记忆**：模型不直接改记忆，而是**发工具调用**（`tools.py`），runtime 落地效果——
   `core_memory_append/replace` 改窗口内的工作记忆，`archival_memory_insert/search`
   读写长期库。
3. **内存压力 / 分页**：当 main context 超预算，队列管理器（`context.py::_maybe_flush`）
   驱逐最老消息到 recall storage，并把它们**递归摘要**写回工作上下文。这就是那个"aha"——
   demo 里能亲眼看到 `⚠️ memory pressure` / `♻️ paging out` / `📝 recursive summary`。

## mini 文件 → 真实源码映射

| mini 文件 | 真实源码（letta-ai/letta） | 复刻了什么 |
|---|---|---|
| `tokens.py` | `letta/utils.py::count_tokens`（tiktoken） | 触发分页的 token 计数（这里用词/字符启发式） |
| `memory.py` | `letta/schemas/block.py::Block`、`letta/schemas/memory.py::Memory` | 带 label/字符上限的自编辑核心记忆块 |
| `storage.py` | `letta` PassageManager / MessageManager（archival + recall） | 无界外部存储：归档库 + 完整对话日志 |
| `summarizer.py` | `letta/services/summarizer/*`、`summarize_messages` | 被驱逐历史的**递归摘要**（这里用抽取式替代 LLM） |
| `context.py` | 上下文拼装 + message-buffer trim / 队列管理器 | 固定窗口 + 内存压力驱逐 + 摘要写回 |
| `tools.py` | `letta/functions/function_sets/base.py` | 五个记忆管理函数（append/replace/insert/search×2） |
| `provider.py` | LLM 后端（这里 MockProvider） | 归一化 `AssistantMessage{content, tool_calls}` 的离线 mock |
| `agent.py` | `letta/agent.py::Agent.step / inner_step` | "调工具直到无工具调用"的 step 循环 |
| `demo.py` | `letta` quickstart / 会话流程 | 离线端到端演示 |

## 可以观察到的忠实行为

1. **模型只看到固定窗口**：每步喂给 provider 的是 `context.messages_for_model()`
   （system + core memory + 递归摘要 + FIFO），不是全量历史。
2. **自编辑工作记忆**：turn 1 说 "My name is Ada..." 触发 `core_memory_append`，
   最终 `<human>` 块里就长出了这条事实——它一直待在窗口内。
3. **主动归档**：turn 2 "Remember that: launch code..." 触发 `archival_memory_insert`
   写入长期库。
4. **内存压力驱逐 + 递归摘要**（招牌机制）：闲聊把 FIFO 撑爆后，打印
   `⚠️ memory pressure → ♻️ paging out N oldest → 📝 recursive summary updated`，
   被驱逐的消息进 recall storage，其要点被压进 `<recursive_summary>` 块。
5. **翻页取回已驱逐的事实**：后面问 "what about the Zephyr launch code?"，
   虽然原始消息早已滚出窗口，Agent 靠 `archival_memory_search` 把 `4417-XG` 取回；
   问 "Earlier, did I mention what I work on?" 则靠 `conversation_search` 从
   recall storage 翻回 "distributed databases"。

## 刻意省略（真实项目有、这里为清晰而砍掉）

- **真实向量检索**：Letta 用 pgvector / embedding 做 archival 搜索；这里用关键词重叠，
  搜索的**接口与在循环中的角色**一致，只是排序函数被简化。
- **LLM 摘要**：真实用模型写递归摘要，这里用抽取式拼接——都保持"递归"这一关键性质。
- **真实 token 计数**：用 tiktoken 精确计；这里用词/字符启发式，只要保证确定性、
  能在固定时刻触发分页即可。
- **持久化 / 多后端 / Agent 编排 / 工具沙箱 / 权限 / heartbeat 细节 / 多种 provider 适配**：
  属于工程加固与产品层，不影响理解"虚拟上下文管理"这一核心概念，全部略去。

## 接真实 LLM / 后端（如适用）

`provider.py` 的 `MockProvider` 就是唯一的替换点：实现一个 `Provider.complete(messages,
tools) -> AssistantMessage`，内部调真实 OpenAI 兼容端点、把返回归一化成
`{content, tool_calls}` 即可，其余循环、记忆块、分页逻辑完全不变。若要真实检索，把
`storage.py` 里的关键词 `search` 换成向量检索，把 `summarizer.py` 换成一次 LLM 调用即可。
