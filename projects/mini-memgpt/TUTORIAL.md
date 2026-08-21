# 教程：mini-memgpt — 上下文窗口有限，agent 怎么拥有"无限记忆"

> 前置：读过 [mini-swarm](../mini-swarm/TUTORIAL.md)（agent 运行循环）和
> [mini-hermes](../mini-hermes/TUTORIAL.md)（工具注册与调用）。了解"工具调用"是什么即可。
> 预计 20-25 分钟。全程离线，无需 API key。

## 0. 30 秒跑起来

```bash
cd /Users/bytedance/Projects/mini-agents/projects/mini-memgpt
python3 -m mini_memgpt.demo
```

先跑一遍。turn 1、2 是普通对话，但从 turn 3 开始，输出里冒出一组奇怪的日志：

```
=== turn 3 ===
user: Let's chat about the weather today, it is quite sunny outside.
  ⚠️  memory pressure: 354 tok > threshold 336 (window 420)
  ♻️  paging out 1 oldest message(s) -> recall storage; keeping 9 recent in FIFO
  📝 recursive summary updated -> "user: My name is Ada and I work on distributed databases."
  ✅ context now 349 tok (recall storage holds 10 msgs total)
```

`⚠️ memory pressure` / `♻️ paging out` / `📝 recursive summary` / `✅ context now ...`
——这四行就是本教程要拆解的"承重机制"。它让一个只有 420 token 预算的 agent，在聊了
10 轮之后，依然能答出第 1 轮说过的事情。

## 1. 从一个问题出发

真实的 LLM 上下文窗口是**固定大小**的（8k、128k……不管多大，总有上限）。而对话、
工具输出、检索结果会不停往里塞。一旦超出窗口，最朴素的做法是**丢掉最老的消息**——
但这样 agent 就"失忆"了：你 10 轮前告诉它的发射密码，它再也想不起来。

那问题来了：

> **上下文窗口就这么大，对话一长就爆。agent 怎么还能记住很久以前说过的话？**

MemGPT / Letta 的答案，也是本项目复刻的核心：**把 LLM 当操作系统，给它做"虚拟内存"**。
窗口是有限的物理内存，外部存储是无限的磁盘，agent 通过**工具调用**自己管理换入换出。

跑 demo 时你已经看到它成立了：turn 9 问 Zephyr 发射密码、turn 10 问"我是做什么的"，
虽然原始消息早就滚出了窗口，agent 还是准确答了出来——靠的就是"翻页"。

## 2. 核心思路（先讲人话）

想象一张只能放 6 张便利贴的桌子（固定窗口），旁边有一个无限大的抽屉（外部存储）：

```
        固定大小的 MAIN CONTEXT (窗口，会算 token，会溢出)
   ┌──────────────────────────────────────────────────────┐
   │ [system instructions]   静态指令                       │
   │ [core memory blocks ]   自编辑工作记忆 <persona><human> │ ← core_memory_append/replace
   │ [recursive summary  ]   被驱逐历史的压缩摘要            │ ← 队列管理器写回
   │ [FIFO message queue ]   最近的原始消息                 │
   └──────────────────────────────────────────────────────┘
              │  token 超过阈值 → MEMORY PRESSURE (内存压力)
              │  ① 驱逐最老消息  ② 它们早已存在 recall,不丢失  ③ 摘要写回上面
              ▼
        无限大的 EXTERNAL CONTEXT (磁盘,只能靠工具翻页回来)
   ┌────────────────────────┐   ┌────────────────────────────┐
   │ Recall Storage         │   │ Archival Storage            │
   │ 完整对话日志            │   │ agent 主动写入的长期事实库   │
   │ conversation_search →  │   │ archival_memory_insert →    │
   │                        │   │ archival_memory_search  →   │
   └────────────────────────┘   └────────────────────────────┘
```

三个承重设计，一句话各说清：

1. **OS 式虚拟上下文**：模型每步只看到固定大小的 main context，永远看不到完整历史；
   更老的东西只能靠**调工具**翻回来。
2. **自编辑记忆**：模型不直接改记忆，而是**发工具调用**，runtime 落地效果。
3. **内存压力 / 分页（THE STAR）**：窗口超预算时，"队列管理器"驱逐最老的消息进 recall
   storage，并把它们**递归摘要**写回窗口内。这就是那四行日志。

## 3. 跟着代码走一遍

按**执行顺序**走一遍主链路：`agent.step` → 预算检查 → 超预算就 flush/驱逐 →
写递归摘要 → 后续用搜索工具把旧事实翻页回来。

### 3.1 入口：agent 的 step 循环

`mini_memgpt/agent.py:51` —— 每个用户 turn 从这里进。注意第一行就把用户消息塞进
context，这一步**可能立刻触发分页**（下面 3.3 讲）：

```python
def step(self, user_message: str) -> str:
    self.context.add_message({"role": "user", "content": user_message})
    tool_defs = self.registry.definitions()
    final = ""

    for _ in range(self.max_steps):
        messages = self.context.messages_for_model()
        assistant: AssistantMessage = self.provider.complete(messages, tool_defs)
```

关键在 `agent.py:57`：喂给模型的永远是 `self.context.messages_for_model()`——那个
**固定大小的窗口**，不是全量历史。这就是 MemGPT 和普通 chatbot 的根本区别。

### 3.2 模型每步看到的"窗口"到底是什么

`mini_memgpt/context.py:72` —— `messages_for_model` 就是"system 消息 + FIFO 队列"。
而 system 消息本身（`context.py:60`）把三层拼在一起：静态指令 + 自编辑 core memory +
递归摘要：

```python
def system_message(self) -> dict:
    content = "\n\n".join([
        self.system_instructions,
        self.core_memory.render(),
        self._summary_block(),
    ])
    return {"role": "system", "content": content}

def messages_for_model(self) -> list[dict]:
    return [self.system_message()] + self.fifo
```

为什么每步都重新拼？因为 core memory 和递归摘要随时在变（被工具改、被 flush 写回），
每步重建才能让自编辑**立即生效**。

### 3.3 预算检查：什么时候触发分页

`mini_memgpt/context.py:79` —— 每次 `add_message` 都做三件事：入 FIFO 队列、入 recall
storage（**先存后驱逐，所以永不丢失**）、然后检查预算：

```python
def add_message(self, message: dict) -> None:
    self.fifo.append(message)
    self.recall.append(message)
    self._maybe_flush()
```

阈值定义在 `context.py:49`：`flush_threshold = context_window * flush_fraction`。
demo 里 `context_window=420`（`demo.py:44`）、`flush_fraction=0.8`（`demo.py:45`），
所以阈值 = `int(420*0.8) = 336` token。

### 3.4 THE STAR：队列管理器 flush（驱逐 + 摘要写回）

`mini_memgpt/context.py:86` —— 整个设计的"aha"就在这个方法。先判断是否真的超预算，
且还有可以驱逐的老消息（`context.py:91`，永远保留最近 `keep_recent` 条）：

```python
def _maybe_flush(self) -> None:
    usage = self.token_usage()
    if usage <= self.flush_threshold or len(self.fifo) <= self.keep_recent:
        return

    self.log(f"  ⚠️  memory pressure: {usage} tok > threshold {self.flush_threshold} ...")
```

这一行 log 就是 demo 里的 `⚠️ memory pressure`。接着循环驱逐最老消息，直到回到预算内
（`context.py:102`）：

```python
    evicted: list[dict] = []
    while self.token_usage() > self.flush_threshold and len(self.fifo) > self.keep_recent:
        evicted.append(self.fifo.pop(0))

    self.log(f"  ♻️  paging out {len(evicted)} oldest message(s) -> recall storage; ...")
```

`fifo.pop(0)` 从队头（最老）驱逐——**FIFO 语义**。这些消息不会丢，因为 3.3 已经把它们
存进 recall 了。最后把被驱逐的这段**压成递归摘要**写回窗口（`context.py:112`）：

```python
    digest = summarize(evicted, previous=self.recursive_summary)
    self.recursive_summary = digest
    self.log(f"  📝 recursive summary updated -> \"{_short(digest)}\"")
    self.log(f"  ✅ context now {self.token_usage()} tok ...")
```

### 3.5 递归摘要：让被驱逐消息的"要点"留在窗口里

`mini_memgpt/summarizer.py:34` —— 注意 `previous` 参数：新摘要是**折叠在旧摘要之上**的，
这就是"递归"（每次 flush 都在上次基础上累加）：

```python
def summarize(evicted: list[dict], previous: str = "") -> str:
    points = [_salient(m) for m in evicted if (m.get("content") or m.get("tool_calls"))]
    new_block = "; ".join(p for p in points if p)
    if previous:
        summary = f"{previous} | {new_block}" if new_block else previous
    else:
        summary = new_block
    return _bound(summary, max_chars=360)
```

摘要本身也活在窗口里，所以它必须有界。`summarizer.py:48` 的 `_bound` 在摘要过长时**丢掉
最老的段落**（它们仍在 recall storage 里，需要时能翻回来）。真实 Letta 这里是调 LLM 写
摘要，mini 用确定性的抽取式拼接，但"递归 + 有界"这两个关键性质完全一致。

### 3.6 翻页取回：把滚出窗口的事实读回来

被驱逐的消息去哪了？`mini_memgpt/storage.py:62` 的 `RecallStorage` 存着**完整对话日志**，
`storage.py:38` 的 `ArchivalStorage` 存着 agent 主动归档的长期事实。二者都靠工具翻页。

工具定义在 `mini_memgpt/tools.py`：`archival_memory_search`（`tools.py:108`）搜长期库、
`conversation_search`（`tools.py:123`）搜对话日志。它们都调 storage 的 `search`
（`storage.py:48` / `storage.py:74`，用朴素关键词重叠打分——真实 Letta 是向量检索）：

```python
def search(self, query: str, k: int = 3) -> list[str]:
    q = _words(query)
    scored = []
    for m in self._messages:
        content = str(m.get("content", "") or "")
        score = len(q & _words(content))
        if score > 0:
            scored.append((score, f"[{m.get('role')}] {content}"))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [t for _, t in scored[:k]]
```

回到 `agent.py:66`：模型发出搜索工具调用后，dispatch 执行、把结果作为一条 `tool` 消息
再塞回 context，模型下一步就能用这个结果回答。至此闭环——**旧事实从磁盘翻回窗口**。

## 4. 亲眼看到它工作

把第 3 节的机制和真实日志对上号。turn 3 第一次触发分页：

```
=== turn 3 ===
  ⚠️  memory pressure: 354 tok > threshold 336 (window 420)   ← 3.4: usage 354 > 阈值 336
  ♻️  paging out 1 oldest message(s) -> recall storage; keeping 9 recent in FIFO  ← 3.4: fifo.pop(0)
  📝 recursive summary updated -> "user: My name is Ada and I work on distributed databases."  ← 3.5: 第一段摘要
  ✅ context now 349 tok (recall storage holds 10 msgs total)   ← 回到预算内, recall 累积
```

- `354 tok > threshold 336`：`context.py:91` 的判断成立，进入 flush。
- `paging out 1 oldest`：驱逐了 1 条（`fifo.pop(0)`），最近 9 条留下。
- `recursive summary updated -> "user: My name is Ada..."`：被驱逐的正是 turn 1 那句话，
  它的要点被压进 `<recursive_summary>` 块（`summarizer.py:34`）。

再看闭环的两处翻页（turn 9 / turn 10）：

```
=== turn 9 ===
  🔧 archival_memory_search({"query": "...Zephyr launch code?"}) -> results: - the launch code for project Zephyr is 4417-XG.
assistant: Here's what I found: results: - the launch code for project Zephyr is 4417-XG.

=== turn 10 ===
  🔧 conversation_search({"query": "Earlier, did I mention what I work on?"}) -> results: - [user] ...
assistant: Here's what I found: ... - [user] My name is Ada and I work on distributed databases.
```

`4417-XG` 是 turn 2 归档的，"distributed databases" 是 turn 1 说的——两者的原始消息
早已滚出 FIFO 窗口（看 FINAL STATE：recall 累积到 28 条，FIFO 始终只留 6 条），却都被
`archival_memory_search` / `conversation_search` 从**外部存储**翻了回来。这就是
"finite window, infinite memory"。

## 5. 动手实验（改一行看变化）

> 改完记得改回来，或者复制一份再改。

### 实验 A：降低阈值，让分页来得更早

改 `demo.py:45` 的 `flush_fraction`：

```python
flush_fraction=0.8,   →   flush_fraction=0.4,
```

阈值从 `int(420*0.8)=336` 降到 `int(420*0.4)=168`。**预测**：turn 1 就会触发 memory
pressure（因为一开始 usage 就 200 出头）。跑一遍验证：第一次 `⚠️ memory pressure` 会
提前到 turn 1，而且每 turn 驱逐得更凶。

### 实验 B：缩小 FIFO 保留数

改 `demo.py:46` 的 `keep_recent`：

```python
keep_recent=6,   →   keep_recent=2,
```

**预测**：`context.py:103` 的 `while ... len(self.fifo) > self.keep_recent` 允许把 FIFO
压得更短，所以每次 flush 后 `keeping N recent in FIFO` 里的 N 会更小，窗口 token 占用更低，
但递归摘要会更快变长（因为更多消息被驱逐进摘要）。跑完看 FINAL STATE 的 recursive summary
是不是更臃肿。

### 实验 C：把窗口调大，让分页消失

改 `demo.py:44` 的 `context_window`：

```python
context_window=420,   →   context_window=5000,
```

**预测**：阈值升到 `int(5000*0.8)=4000`，整场 demo 的 token 用量（几百）根本够不到，所以
**一次 `⚠️ memory pressure` 都不会出现**，所有消息都留在 FIFO 里。turn 9/10 还能答对吗？
能——因为搜索工具依旧工作，只是这次答案其实还在窗口里，翻页变成了"锦上添花"而非"必需"。
这恰好说明：分页是**窗口有限时**才被逼出来的机制。

## 6. 自检小测

<details><summary>Q1: 模型每一步"看到"的到底是什么？为什么它看不到完整历史？</summary>
A: 只看到 `context.messages_for_model()`（`context.py:72`）——即 system 消息（静态指令 +
core memory + 递归摘要）加上 FIFO 队列里最近的几条原始消息。更老的消息已经被驱逐进 recall
storage，不在这个列表里，所以模型看不到，只能靠调工具翻回来。</details>

<details><summary>Q2: 被驱逐的消息会丢失吗？依据在哪一行？</summary>
A: 不会。`context.py:79` 的 `add_message` 里，消息在入 FIFO 的同时就 `self.recall.append(message)`
存进了 recall storage——"先存后驱逐"。之后 `context.py:104` 的 `fifo.pop(0)` 只是把它从窗口
里移走，recall 里的副本一直在，可被 `conversation_search` 检索。</details>

<details><summary>Q3: "递归摘要"的"递归"体现在哪里？</summary>
A: `summarizer.py:34` 的 `summarize(evicted, previous=...)` 每次都把新驱逐段落**折叠到上一次
的摘要之上**（`f"{previous} | {new_block}"`），而不是重写。每次 flush 都建立在上次结果上，
所以是递归的。同时 `_bound`（`summarizer.py:48`）保证它不无限膨胀。</details>

<details><summary>Q4: memory pressure 的触发条件是什么？只看 token 够吗？</summary>
A: 不够。`context.py:91` 要求两个条件同时成立：`usage > flush_threshold`（超预算）**且**
`len(self.fifo) > keep_recent`（还有可以安全驱逐的老消息）。后者保证永远不会把最近的
`keep_recent` 条（含当前正在回应的消息）驱逐掉。</details>

<details><summary>Q5: core memory 和 archival storage 都是"记忆",区别是什么？</summary>
A: core memory（`memory.py`）是**活在窗口内**的自编辑工作记忆，每步都渲染进 system 消息，
适合"总是相关"的少量事实（如用户是谁），靠 `core_memory_append/replace` 维护；archival
storage（`storage.py:38`）在**窗口之外**，是无界长期库，靠 `archival_memory_insert` 写入、
`archival_memory_search` 按需翻页取回。demo 里名字进了 core memory，发射密码进了 archival。</details>

## 7. 回到真实项目

**本教程对应的 mini 文件**（详见 [README 的映射表](./README.md)）：

- `context.py` —— 固定窗口拼装 + 内存压力驱逐 + 摘要写回（对应 Letta 的上下文拼装 +
  message-buffer trim / 队列管理器）。**本教程的主角。**
- `storage.py` —— 无界外部存储（对应 Letta 的 PassageManager / MessageManager）。
- `summarizer.py` —— 递归摘要（对应 `letta.services.summarizer`）。
- `tools.py` —— 五个记忆管理函数（对应 `letta/functions/function_sets/base.py`）。
- `agent.py` —— step 循环（对应 `letta.agent.Agent.step / inner_step`）。

**真实项目在此之上还加了什么**（就是 README 的"刻意省略项"）：

- **真实向量检索**：Letta 用 pgvector / embedding 做 archival 搜索；这里用关键词重叠，
  接口与循环中的角色一致，只是排序函数被简化。
- **LLM 摘要**：真实用模型写递归摘要，这里用抽取式拼接（保留"递归"性质）。
- **真实 token 计数**：真实用 tiktoken，这里用词/字符启发式（`tokens.py`），只保证确定性。
- **持久化 / 多后端 / heartbeat / 工具沙箱 / 权限 / provider 适配**：属于工程加固与产品层，
  不影响理解"虚拟上下文管理"这一核心，全部略去。想接真实 LLM，只需替换 `provider.py` 的
  `MockProvider`，其余循环、记忆块、分页逻辑完全不变。

**推荐的下一篇教程**：[mini-deerflow](../mini-deerflow/TUTORIAL.md)（⭐⭐⭐）——把循环、工具、
状态、中间件、子 agent 组装成一个**完整运行时**要解决哪些工程问题。
