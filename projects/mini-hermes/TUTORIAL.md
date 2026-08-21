# 教程：mini-hermes — 一个 agent 怎么"用完工具后自己长出一条技能"

> 前置：读过 [mini-swarm 教程](../mini-swarm/TUTORIAL.md) / 知道什么是「工具调用」和「turn 循环」。
> 预计 20 分钟。全程离线，无需 API key（内置 MockProvider）。
> 学习路径里这是第 2 站，难度 ⭐⭐；下一站推荐 [mini-memgpt](../mini-memgpt/TUTORIAL.md)。

## 0. 30 秒跑起来

```bash
cd /Users/bytedance/Projects/mini-agents/projects/mini-hermes
python3 -m minihermes.cli --demo --profile /tmp/hermes-tut
```

你会看到四轮脚本对话，真实输出如下（节选关键行）：

```
=== turn 1 ===
user: My name is Ada and I prefer concise answers.
  🧠 remember({"note": "My name is Ada and I prefer concise answers."}) -> saved to memory
  📚 learned skill: using-remember
assistant: Done. remember=saved to memory

=== turn 2 ===
user: Please compute 6 * 7 + 8.
  🧮 calc({"expression": "6 * 7 + 8"}) -> 50
  📚 learned skill: using-calc
assistant: Done. calc=50

=== turn 3 ===
user: Write to a file: remember the meeting is at 3pm.
  🧠 remember(...) -> saved to memory
  ✍️ write_file(...) -> wrote 48 chars to note.txt
  📚 learned skill: using-write_file
assistant: Done. remember=saved to memory; write_file=wrote 48 chars to note.txt

=== turn 4 ===
user: What is 100 / 4?
  🧮 calc({"expression": "100 / 4"}) -> 25.0
assistant: Done. calc=25.0
```

留意那几行 **`📚 learned skill: using-xxx`**——每次成功用完一个**新**工具，agent 就在磁盘上
沉淀了一条可复用的技能。而 turn 4 又用了 `calc` 却**没有**再学一次（因为 turn 2 已经学过了）。
这个"用过就长记性、且不重复长"的闭环，就是本教程要拆解的东西。

## 1. 从一个问题出发

想象一个真实的 coding agent，它昨天帮你跑通了一个复杂的部署命令，踩了三个坑才成功。今天你
让它做同一件事，它**又从零踩一遍那三个坑**。这就是无状态 agent 的痛：每个 turn 都是失忆的，
经验随对话窗口一起被丢弃。

那能不能让 agent「用完一次工具、解决一个问题之后，自己把方法记下来」，下次直接调用这份笔记？

难点有三个，恰好对应 mini-hermes 的三个承重设计：

1. **工具怎么统一注册和调用**，才能让「新增一个工具」不牵动主循环？→ 工具注册表（tool registry）
2. **prompt 越堆越长**（身份 + 工具 + 技能 + 记忆），怎么组织才不浪费 token？→ 三层缓存 prompt
3. **谁来判断「这次经验值得记下来」**，且这个判断不能污染正在进行的对话？→ **turn 后 fork 受限复盘（本教程的主角）**

真实 hermes-agent 的 `agent/` 目录有约 11.5 万行 Python，但这三个承重抽象只占其中很小一块。
mini-hermes 用约 600 行把它们抽出来，让你能一眼看穿。

## 2. 核心思路（先讲人话）

先看主循环——它和任何 tool-using agent 一样朴素：

```
一条用户消息
   │
   ▼
拼 system prompt ──► 调"模型" ──► 要工具吗?
                        ▲             │ 是：执行工具，结果塞回历史，回到上一步
                        └─────────────┘
                                      │ 否：这句就是最终回答
                                      ▼
                              ★ 收尾：fork 一个"复盘 agent" ★
```

真正的巧思在最后那个 ★。turn 结束后，agent 不是直接结束，而是**分叉出一个"复盘分身"**：

```
       主对话 agent                         复盘分身（fork）
   ┌───────────────────┐              ┌──────────────────────────┐
   │ 能用所有工具       │   fork后    │ 只能碰 memory / skills     │
   │ 面向用户回答       │ ─────────►  │ 不面向用户，只写"经验"     │
   │ 历史/prompt 不动   │              │ 读一份对话摘要 → 决定沉淀啥│
   └───────────────────┘              └──────────────────────────┘
                                            │
                            ┌───────────────┴───────────────┐
                            ▼                                ▼
                    写 SKILL.md（做事方法）          写 MEMORY.md（用户是谁）
                    "using-calc"                    "My name is Ada..."
```

关键约束是**"受限"**二字：复盘分身的工具白名单被砍到只剩"写记忆/写技能"，所以它无论怎么折腾都
**不会改动主对话、不会重复回答用户、不会污染缓存的 prompt**。它唯一的产出就是磁盘上多出来的
经验文件。下一次会话，这些文件被重新索引进 prompt，agent 就"变聪明了"。

真实 hermes 里这个分身是一个由 LLM 驱动的独立 `AIAgent`；mini-hermes 用一个**确定性启发式
reviewer** 替代那次 LLM 判断，跑的是**完全相同的循环形状**，只是把"模型判断"换成规则，从而
无需网络就能端到端演示。

## 3. 跟着代码走一遍

按**执行顺序**走一遍主链路：`run_turn` → 拼 3 层 prompt → `provider.complete` → `dispatch`
→ 循环 → `background_review` 沉淀技能。

### 3.1 入口：一个 turn 的骨架

`minihermes/agent.py:56` —— `Agent.run_turn` 是整个循环的家。它先拼 system prompt，
把记忆预取塞进用户消息，然后进入工具循环，最后收尾时拉起复盘。

```python
def run_turn(self, user_message: str) -> str:
    # ---- prologue -----------------------------------------------------
    system = {"role": "system", "content": self._system_prompt()}
```

（`agent.py:56-58`）为什么 system prompt 单独拿出来、不进 `self.messages`？因为它每 turn 重新
渲染一次，而对话历史是累积的——把它俩分开，才能让"稳定前缀 + 增量历史"这个结构成立。

### 3.2 记忆预取：注入用户消息，而不是 system

`minihermes/agent.py:62` —— prefetch 的结果被拼到**用户消息**前面，而不是塞进 system prompt。

```python
recall = self.memory.prefetch(user_message)
user_content = user_message if not recall else f"{recall}\n\n{user_message}"
self.messages.append({"role": "user", "content": user_content})
```

（`agent.py:62-64`）为什么不放 system？因为 system 是"可缓存前缀"，一旦每 turn 都往里塞不同
的召回内容，上游 prompt cache 就永远命中不了。放进用户消息这一层，既能让模型看到，又保住了
前缀稳定——这是对真实 `TurnContext.ext_prefetch_cache` 那招的精确复刻。`prefetch` 本身是朴素
的词重叠打分（`memory.py:45`）。

### 3.3 拼 3 层 prompt：stable / context / volatile

`minihermes/system_prompt.py:39` —— `build_system_prompt_parts` 把 prompt 切成三个有序层。

```python
# stable: identity + invariant guidance (cacheable across sessions)
stable = f"{identity}\n\n{_STABLE_GUIDANCE}"
# context: the tools available this session
context = "## Tools available\n" + ...
# volatile: skills index + memory snapshot (the learning loop's surface)
volatile = (
    "## Skills\n" + skills.index_prompt()
    + "\n\n## Memory\n" + memory.prompt_block()
)
```

（`system_prompt.py:41-52`）为什么这么排序？**越靠前越稳定，越靠后越易变**。`stable`（身份+
规则）跨会话不变，`context`（本次工具）一次会话内不变，`volatile`（技能索引+记忆快照）随着
agent 学习而变。把易变的放最后，前面的字节就能被缓存复用。**学习循环的产物就体现在 volatile
这一层**——`skills.index_prompt()`（`skills.py:95`）每次会重新列出磁盘上所有技能。

### 3.4 调"模型"：provider 归一化

`minihermes/agent.py:71` —— 进入循环，构造要发送的消息，调 `provider.complete`。

```python
for i in range(self.max_iterations):
    api_messages = [system] + _clone_for_send(self.messages)
    assistant: AssistantMessage = self.provider.complete(api_messages, tool_defs)
```

（`agent.py:71-73`）`_clone_for_send`（`agent.py:108`）在发送前剥掉以 `_` 开头的内部 sidecar
字段。`provider.complete` 无论背后是 mock 还是真实 OpenAI，都归一成同一个 `AssistantMessage`
形状 `{content, tool_calls}`（`providers.py:29`）。离线用的 `MockProvider.complete`
（`providers.py:57`）靠模式匹配用户文本决定"喊哪个工具"——比如看到算式就喊 `calc`；真实
`OpenAICompatProvider.complete`（`providers.py:105`）则把这份判断交给真模型。**循环代码对两者
一视同仁**，这正是 provider 抽象的意义。

### 3.5 派发工具：registry.dispatch

`minihermes/agent.py:82` —— 如果模型要了工具，逐个校验、派发，把结果作为 `role:"tool"` 消息追加。

```python
for tc in assistant.tool_calls:
    if tc.name not in valid:
        result = json.dumps({"error": f"unknown tool {tc.name}"})
        ...
    else:
        emoji = self.registry._tools[tc.name].emoji
        result = self.registry.dispatch(
            tc.name, tc.arguments,
            workspace=self.workspace, memory=self.memory,
        )
    self.log(f"  {emoji} {tc.name}(...) -> {_short(result)}")
    self.messages.append(_tool_result_msg(tc, result))
continue  # loop back for another LLM call
```

（`agent.py:82-94`）注意 `continue`：执行完工具**回到循环顶部再调一次模型**，让模型看到工具
结果后决定继续调工具还是收尾。工具系统本身在 `registry.py`：`register` 在 import 时自注册
（`registry.py:33`，`tools.py` 里三个 `@registry.tool` 装饰器就是靠它），`get_definitions`
把工具变成给模型看的 schema（`registry.py:56`），`dispatch` 查表执行并把任何异常都归一成
`{"error":...}` JSON（`registry.py:72`）——**工具再怎么崩都不会掀翻主循环**。`workspace` 和
`memory` 通过 `**kwargs` 注入给需要它们的工具（如 `remember`，`tools.py:74`）。

### 3.6 收尾并拉起复盘

`minihermes/agent.py:97` —— 当模型这轮不再要工具，它的 `content` 就是最终答案；跳出循环后
调用 `background_review`。

```python
    # no tool calls => this is the final answer
    final_response = assistant.content or ""
    self.messages.append({"role": "assistant", "content": final_response})
    break
...
# ---- finalize: spawn the learning review -------------------------
background_review(self)
return final_response
```

（`agent.py:97-105`）`return` 之前那一行 `background_review(self)` 就是学习闭环的触发点——它在
把答案交还用户**之前**先做一次复盘。

### 3.7 ★ 复盘 fork：受限分身沉淀技能

`minihermes/agent.py:150` —— `background_review` 把对话摘成一份 digest，交给一个"只能写记忆/
技能"的 reviewer。

```python
def background_review(agent: "Agent") -> None:
    digest = _digest(agent.messages)
    reviewer = _HeuristicReviewer(agent.memory, agent.skills, agent.log)
    reviewer.review(digest, agent.messages)
```

（`agent.py:150-161`）注意 `_HeuristicReviewer` 的构造参数：只有 `memory` 和 `skills`——这就是
"受限"在 MVP 里的体现，它**拿不到任何工具、也碰不到主对话的回答路径**，只能往这两个存储写东西。

核心判断在 `review`（`agent.py:170`）：

```python
# 1) SKILL creation: if a tool was used successfully this turn and we
#    don't already have a skill for it, distill a reusable procedure.
used = [m["name"] for m in messages if m["role"] == "tool"
        and '"error"' not in (m.get("content") or "")]
have = {s.name for s in self.skills.load_all()}
for tool_name in dict.fromkeys(used):  # de-dup, keep order
    skill_name = f"using-{tool_name}"
    if skill_name in have:
        continue
    self.skills.write(Skill(
        name=skill_name,
        description=f"How to accomplish tasks with the {tool_name} tool.",
        ...
    ))
    self.log(f"  📚 learned skill: {skill_name}")
```

（`agent.py:172-192`）三个 if 决定"这次经验值不值得记"：① 这个工具本 turn 是否**成功**用过
（结果里没有 `"error"`）；② 是否已经有同名技能（`have` 去重）；③ `dict.fromkeys` 对本 turn
内的多次调用再去重。三关全过，才 `self.skills.write(...)`（`skills.py:86`）落一个 `SKILL.md`
文件到磁盘。**这就解释了 section 0 里 turn 4 用 `calc` 却不再学的现象**——`using-calc` 已在
`have` 里。

`review` 的第二段（`agent.py:198-208`）是记忆策划：独立于 `remember` 工具，reviewer 自己扫描
用户消息里 `my name is` / `i prefer` 这类信号，把持久事实写进 `MEMORY.md`（`memory.py:27`）。
真实 hermes 用一个 LLM 判断这一步，mini-hermes 用关键词规则替身，跑的是同一个"fork → 读摘要
→ 决定沉淀"的形状。

## 4. 亲眼看到它工作

把 section 0 的真实输出和第 3 节的机制对上号：

> `📚 learned skill: using-remember`（turn 1）← 就是 3.7 节 `agent.py:192` 那行 `self.log`。
> turn 1 成功调用了 `remember`，`used` 里有它、`have` 里还没有，三关全过 → 写下 `using-remember`。

> `🧠 remember(...) -> saved to memory` 和后面 `--- memory ---` 里的 `My name is Ada...`
> ← 这是**两条独立路径**都在写记忆：一条是 `remember` 工具本身（3.5 节 `dispatch`），另一条是
> 复盘分身的记忆策划（3.7 节第二段 `agent.py:198`）。mini-hermes 故意让你看到 reviewer 的
> 独立路径。

> turn 4 的 `🧮 calc(...) -> 25.0` 后面**没有** `📚 learned skill` ← 正是 3.7 节那个
> `if skill_name in have: continue`（`agent.py:178-179`）在起作用：`using-calc` 在 turn 2
> 已学过。

> 最后一段：
> ```
> Second session recall check (memory persists on disk):
>   prefetch for 'what did I prefer?':
>     Relevant memory:
>   - My name is Ada and I prefer concise answers.
> ```
> ← 这证明记忆是**跨会话持久**的：`cli.py:68` 新建了 `agent2`（全新进程状态），它仍能从磁盘上
> 的 `MEMORY.md` 里 prefetch 到上一会话学到的用户偏好（3.2 节的 `memory.py:45`）。

你还可以直接看落地的文件：

```bash
ls /tmp/hermes-tut/skills/            # using-calc/ using-remember/ using-write_file/
cat /tmp/hermes-tut/skills/using-calc/SKILL.md
cat /tmp/hermes-tut/memories/MEMORY.md
```

`SKILL.md` 顶部就是 `skills.py:52` 里 `_serialize` 写的 YAML frontmatter（name/description/
tags/source），下面是含 "Observed example" 的正文——一条真正可被下次会话索引进 prompt 的技能。

## 5. 动手实验（改一行看变化）

> 建议每次实验都用**新的 `--profile` 目录**（比如 `/tmp/hermes-exp1`），避免旧技能干扰观察。

### 实验 1：加一个新工具，看它自动长出新技能

在 `minihermes/tools.py` 末尾加一个工具（比如反转字符串）：

```python
@registry.tool({
    "name": "reverse",
    "description": "Reverse a string.",
    "parameters": {"type": "object",
        "properties": {"text": {"type": "string"}}, "required": ["text"]},
}, emoji="🔁")
def reverse(args, **_):
    return args["text"][::-1]
```

再给 `MockProvider.complete`（`providers.py:57`）加一条匹配规则，让某类输入触发 `reverse`
（参考 `calc` 那几行 `providers.py:72-75` 的写法）。**预测**：只要有一个 turn 成功调用了
`reverse`，复盘就会打印 `📚 learned skill: using-reverse` 并在 `skills/` 下多出目录——因为
3.7 节的逻辑对工具名毫不挑剔，`using-<任何新工具>` 都会被沉淀。跑 demo 验证。

### 实验 2：改复盘的启发式，让"用过就学"变成"用够 N 次才学"

`agent.py:172-179` 现在是"成功用过一次新工具就学"。试着把"这个 turn 用过"改成"**累计**用过 2
次才学"——例如在 reviewer 里统计历史消息中该工具出现的次数，`< 2` 就 `continue`。**预测**：
demo 里 `calc` 在 turn 2 首次出现时**不再**立刻学，要等到 turn 4 第二次用完 `calc` 后才打印
`📚 learned skill: using-calc`。这模拟了真实系统"高频经验才值得固化"的策略。跑 demo 看 learned
skill 出现的 turn 是否后移。

### 实验 3：关掉记忆预取，看跨会话召回失效

把 `agent.py:62` 的 `recall = self.memory.prefetch(user_message)` 临时改成 `recall = ""`。
**预测**：技能仍会照常学习（那条路径不依赖 prefetch），但如果你在 REPL 里第二会话问
"what did I prefer?"，agent 的用户消息里**不再**被注入 `Relevant memory:` 块——记忆虽然还在
磁盘上、也还在 volatile 层的快照里，但"按当前问题主动召回"这条通路断了。对比 3.2 节理解
prefetch（主动召回）和 `prompt_block`（全量快照，`memory.py:38`）的分工。

## 6. 自检小测

<details><summary>Q1: 为什么记忆 prefetch 要注入到"用户消息"而不是 system prompt？</summary>
A: 为了保住可缓存的稳定前缀。system prompt 是跨轮复用的前缀，一旦每 turn 往里塞不同的召回内容，
上游 prompt cache 就命中不了。放进用户消息这一层既能被模型看到，又不破坏前缀稳定（`agent.py:62-64`，
对应真实 `TurnContext.ext_prefetch_cache`）。</details>

<details><summary>Q2: turn 4 又用了 calc，为什么没有再学一次 using-calc？</summary>
A: 复盘的 `review` 会先 `have = {s.name for s in self.skills.load_all()}` 读出已有技能，
遇到 `skill_name in have` 就 `continue`（`agent.py:176-179`）。turn 2 已经写过 `using-calc`，
所以 turn 4 跳过。</details>

<details><summary>Q3: 复盘分身"受限"体现在哪里？为什么这个限制重要？</summary>
A: `_HeuristicReviewer` 的构造只接收 `memory` 和 `skills` 两个存储，拿不到工具、也接触不到主
对话的回答路径（`agent.py:160-168`）。这保证它无论怎么复盘都只会往记忆/技能存储写东西，不会重复
回答用户、不会改动 `self.messages`、不会污染缓存的 prompt。</details>

<details><summary>Q4: 三层 prompt 的排序原则是什么？学习循环的产物落在哪一层？</summary>
A: 越靠前越稳定：stable（身份+规则，跨会话不变）→ context（本次工具，会话内不变）→ volatile
（技能索引+记忆快照，随学习变化）。学习产物落在 volatile 层，由 `skills.index_prompt()` 和
`memory.prompt_block()` 每次重新渲染（`system_prompt.py:49-52`）。</details>

<details><summary>Q5: 一个工具在 dispatch 时抛异常，会怎样？</summary>
A: 不会掀翻主循环。`registry.dispatch` 用 try/except 兜住所有异常，归一成 `{"error": ...}`
的 JSON 字符串返回（`registry.py:80-83`）。这条 `role:"tool"` 结果里含 `"error"`，因此复盘的
`used` 过滤（`agent.py:172-173`）也不会把这次失败调用误当成"成功经验"去学技能。</details>

## 7. 回到真实项目

- **本教程对应的 mini 文件**：
  - `minihermes/agent.py` — `run_turn` 主循环 + `background_review` 复盘 fork（本教程主角）
  - `minihermes/registry.py` — 工具注册表 `register`/`get_definitions`/`dispatch`
  - `minihermes/system_prompt.py` — 三层缓存 prompt
  - `minihermes/skills.py` / `minihermes/memory.py` — SKILL.md / MEMORY.md 存储
  - `minihermes/providers.py` — provider 归一化（`AssistantMessage`）
- **对应真实 hermes-agent 的源码**（见 [`README.md`](./README.md) 映射表与 [`ARCHITECTURE.md`](./ARCHITECTURE.md)）：
  - 主循环 → `agent/conversation_loop.py::run_conversation`（`:1634-6991`）
  - 复盘 fork → `agent/background_review.py::spawn_background_review_thread`（`:1093`）
  - 工具注册表 → `tools/registry.py::ToolRegistry`
  - 三层 prompt → `agent/system_prompt.py::build_system_prompt_parts`（`:152`）
  - 技能/记忆 → `agent/skill_utils.py`、`agent/memory_provider.py`、`agent/learning_graph.py`
- **真实项目在此之上还加了什么**（mini 刻意省略的工程加固）：prompt cache 字节稳定、并发/分段
  工具执行、上下文压缩、计费/配额、7 种终端后端、MoA、SQLite 持久化、大量 provider 适配器、
  prompt 注入沙箱，以及由**真 LLM 驱动**的复盘分身（mini 用确定性启发式替代）。
- **推荐的下一篇教程**：[mini-memgpt](../mini-memgpt/TUTORIAL.md) — 上下文窗口有限时，怎么让
  agent 拥有"无限记忆"？分页 / 驱逐 / 摘要如何工作？（难度 ⭐⭐）
