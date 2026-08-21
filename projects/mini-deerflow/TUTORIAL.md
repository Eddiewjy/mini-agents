# 教程：mini-deerflow — 把裸循环升级成一个能扛并发写入、能隔离子任务的运行时

> 前置：读过 mini-swarm（agent 循环 + handoff）、mini-hermes（工具注册/调用）、mini-memgpt（上下文管理）。
> 了解「什么是 ReAct 循环」「工具调用长什么样」。预计 25 分钟。全程离线，无需 API key。

前三篇你已经会写「一个 agent 的循环」了。这一篇的主题不是再造一个循环，而是：
**当循环要变成一个真正的运行时（runtime）——多线程、可恢复、有子任务、有沙箱——会冒出哪些工程问题，DeerFlow 用哪几个正交抽象把它们摁住？**

---

## 0. 30 秒跑起来

```bash
cd /Users/bytedance/Projects/mini-agents/projects/mini-deerflow
python3 -m mini_deerflow.demo
```

留意输出里这几个关键现象，它们就是本教程要拆解的东西：

```
thread-A accumulated ThreadState
artifacts  : ['/workspace/note.txt']      ← 状态是「累积」出来的，不是每次覆盖
#messages  : 16

2. Reducer behavior: artifacts dedupe + delegations no-downgrade
artifacts after duplicate present: ['/workspace/note.txt']   ← 同一个文件 present 两次，只留一条

3. Subagent delegation (isolated context, no recursion)
   - id=sub-5240aee6 type=general-purpose status=completed    ← 子 agent 用独立 state 跑完，只回传一条 brief

4. Sandbox path-traversal guard (fail-closed)
blocked as expected: path traversal blocked: '/workspace/../../etc/passwd' escapes /workspace
```

四个现象分别对应四个承重设计：**reducer 折叠状态**、**去重**、**子 agent 隔离**、**沙箱 fail-closed 护栏**。

## 1. 从一个问题出发

假设你已经有了一个能跑的 ReAct 循环（mini-swarm 那种）。现在产品要上真实业务，问题接踵而至：

1. **一个用户会发很多条消息。** 第二条消息进来时，agent 还记得第一条写过的文件吗？状态存哪、怎么恢复？
2. **一次模型调用可能触发多个写入。** 工具 A 往状态里塞 `artifacts`，工具 B 塞 `delegations`，如果每个工具都「返回一个新 state 覆盖旧的」，它们就会互相踩掉对方的写入。
3. **同一个文件被 present 两次怎么办？** 用户看到两条一样的 artifact 会觉得是 bug。
4. **一个已经 `completed` 的子任务，能不能被一条迟到的 `running` 状态更新覆盖回去？** 不能——那是状态回退。
5. **agent 想读 `/workspace/../../etc/passwd`。** 你的沙箱敢不敢默认放行？
6. **主任务上下文已经很长了，还要塞进一整个子任务的探索过程？** 上下文会爆。

裸循环解决不了这些。**这一篇讲的就是：怎么在循环外面套一层运行时，把这 6 个问题一次性摁住。**

## 2. 核心思路（先讲人话）

DeerFlow 的后端本质是「LangGraph ReAct agent + 四个正交抽象」。mini-deerflow 把这四个抽象各自剥出来：

```
        ┌──────────────── Runtime（按 thread_id 隔离，逐条消息恢复 state）─────────────┐
        │                                                                              │
 用户消息┤   ┌── Middleware 洋葱 ──┐   ┌── Model ──┐   ┌── Tools ──┐                    │
        │   │ before_model 外→内  │→ │ generate  │→ │ execute   │→ 返回「状态更新 dict」│
        │   │ after_model  内→外  │   └───────────┘   └──────────┘        │            │
        │   └─────────────────────┘        │有 tool_calls? 循环 : 收尾    ▼            │
        │                                  │                    ThreadState.apply      │
        │                                  │                    （用 reducer 折叠，不覆盖）│
        │                                  └── task 工具 → 派生「独立 state」的子 agent ─┘
        └──────────────────────────────────────────────────────────────────────────────┘
```

最核心的一句话：**状态不是一个被反复覆盖的对象，而是一组「带 reducer 的 typed channel」。**
工具和节点从不覆盖状态，它们只吐出「局部更新」，由每个 channel 自己的 reducer 去「折叠（fold）」进累积状态。

- 想象状态是一叠账本，每一页（channel）有自己的入账规则（reducer）。
- `messages` 页的规则是「同 id 替换、否则追加」；`artifacts` 页的规则是「合并去重」；`delegations` 页的规则是「同 id 取最新，但终态不许被降级」。
- 这样无论多少个工具同时往不同页写，都不会互相踩踏——**并发写入的确定性，就是靠 reducer 拿到的。**

另外三个抽象是配角，但都解决了第 1 节的具体问题：
- **Sandbox**：所有文件/命令走同一个接口，本地/远程可换；`/workspace` 虚拟前缀 + fail-closed 越界护栏。
- **Middleware 洋葱**：横切关注点（脱敏、限流、注入上下文、起标题）按固定顺序包裹模型调用。
- **Subagent**：`task` 工具派生一个「独立 ThreadState」的子 agent，只回传一条 brief——上下文隔离。

## 3. 跟着代码走一遍

按**执行顺序**走一遍 `rt.run("thread-A", "write ...")` 这条主链路。

### 3.1 入口：Runtime 按 thread 恢复 state

`mini_deerflow/agent.py:156` —— `Runtime.run` 是每条用户消息的入口：

```python
def run(self, thread_id: str, message: str, *, subagent_enabled: bool = False) -> RunResult:
    state = self._threads.setdefault(thread_id, ThreadState(thread_id=thread_id))
    state.apply({"messages": [human(message)]})
    sandbox = self._sandbox_for(thread_id)
    state.sandbox_id = sandbox.id
```

为什么这么写：`setdefault` 是「恢复」的关键——同一个 `thread_id` 第二次进来，拿到的是**上一轮累积的 state**，而不是新建。这就回答了第 1 节的问题 1。`_sandbox_for`（`agent.py:126`）为每个 thread 单开一个目录 `workspace_root / thread_id`，做到**每线程沙箱隔离**。

### 3.2 循环第一步：构造请求 + before_model（外→内）

`mini_deerflow/agent.py:78` —— 进入 `Agent.run` 的循环体，先拼请求再跑 before_model 钩子：

```python
request = ModelRequest(system_prompt=self.system_prompt, messages=list(state.messages))
for mw in self.middlewares:
    request = mw.before_model(state, request)
```

为什么这么写：middleware 链**按注册顺序正向**跑 before_model。`build_middlewares`（`middleware.py:108`）里第一个是 `InputSanitizationMiddleware`，所以「最先跑的中间件 = 请求上最外层的包裹」——它先把用户输入里的 `<system-reminder>` 脱敏，后面所有中间件看到的都是已脱敏的输入。这是洋葱的「外层」。

### 3.3 调模型

`mini_deerflow/agent.py:83` —— 把 request 拍平成文本喂给模型，拿回一条 assistant 消息：

```python
prompt = render_request(request)
response = self.model.generate(prompt, self.tools)
state.apply({"messages": [response]})
```

为什么这么写：模型只认 `ChatModel.generate` 这个抽象接口（`model.py:22`）。离线时用 `ScriptedModel`（`model.py:28`）按正则把「write X to FILE」解析成 `write_file` 工具调用；换成真 LLM 只要重写 `generate`，循环、状态、工具、中间件一律不改。注意这里 `state.apply` 已经用 reducer 把 assistant 消息折进 `messages`——下一步细讲。

### 3.4 承重点：ThreadState.apply 用 reducer 折叠，而不是覆盖

`mini_deerflow/state.py:120` —— 这是整个项目的心脏：

```python
def apply(self, update: dict[str, Any]) -> None:
    for key, new in update.items():
        if key in REDUCERS:
            current = getattr(self, key)
            setattr(self, key, REDUCERS[key](current, new))
        else:
            setattr(self, key, new)  # scalar / LastValue
```

为什么这么写：`update` 是一个「局部写入 dict」，比如 `{"artifacts": ["/workspace/note.txt"]}`。`apply` 逐 key 查 `REDUCERS` 表（`state.py:96`），**用该 channel 的 reducer 把新值折进旧值**，而不是 `setattr` 直接盖掉。没有 reducer 的字段（如 `title`）才是 LastValue 覆盖语义。这就是 LangGraph channel-update 机制的迷你版。

两个最能说明问题的 reducer：

**`merge_artifacts`（`state.py:38`）——合并去重：**

```python
def merge_artifacts(existing, new):
    if existing is None:
        return new or []
    if new is None:
        return existing
    return list(dict.fromkeys(existing + new))
```

`dict.fromkeys` 保序去重——所以同一个文件 present 两次，最终只有一条（对应第 0 节现象 2）。`new is None` 表示「这个工具压根没碰这个 channel」，必须保留 existing——这是所有 reducer 的共同契约。

**`merge_delegations`（`state.py:55`）——终态不许降级：**

```python
for entry in [*(existing or []), *new]:
    eid = entry["id"]
    prev = by_id.get(eid)
    if prev and prev["status"] in TERMINAL_STATUSES and entry["status"] not in TERMINAL_STATUSES:
        continue  # do not downgrade a finished delegation
    ...
```

一个 `completed`/`failed` 的委派条目，永远不会被迟到的 `running` 更新盖回去（对应第 1 节问题 4）。委派账本因此是单调的。

### 3.5 工具执行：返回「状态更新」，而不只是字符串

`mini_deerflow/agent.py:99` —— 有 tool_calls 时逐个执行：

```python
ctx = ToolContext(sandbox=self.sandbox, state=state, delegate=delegate)
for tc in tool_calls:
    tool = self.tools[tc["name"]]
    result = tool.run(ctx, tc["args"])
    state.apply({"messages": [tool_message(tc["id"], tc["name"], result.content)]})
    if result.state_update:
        state.apply(result.state_update)
```

为什么这么写：工具返回的是 `ToolResult(content, state_update)`（`tools.py:32`）——**除了给模型看的文本，还能附带一个状态更新 dict**，等价于 DeerFlow 里工具返回 `Command(update=...)`。例如 `present_file`（`tools.py:70`）返回 `state_update={"artifacts": [path]}`，这条更新经 `state.apply` → `merge_artifacts` 折叠去重。工具不直接改状态，只「提议更新」，由 reducer 统一裁决——这是并发安全的根。

### 3.6 收尾：after_model 反向派发（内→外）

`mini_deerflow/agent.py:89` —— 没有 tool_calls 就是最终答案，此时反向跑 after_model：

```python
if not tool_calls:
    # after_model hooks run in REVERSE order (LangGraph dispatch).
    for mw in reversed(self.middlewares):
        update = mw.after_model(state, response)
        if update:
            state.apply(update)
    trace.append(f"turn {turns}: final answer")
    break
```

为什么这么写：`reversed(self.middlewares)`——**响应阶段顺序反过来**。第一个中间件（before_model 最先跑、最外层）在 after_model 里**最后**才看到响应，正是「洋葱」语义：外层先进后出。`TitleMiddleware`（`middleware.py:94`）就在这里，首轮对话后用第一条用户消息生成 `title`（第 0 节里 `title` 被截断成 40 字符就是它干的）。每次工具调用后也会跑一遍 after_model（`agent.py:109`）。

### 3.7 子 agent 委派：独立 ThreadState，不递归

`mini_deerflow/agent.py:130` —— `task` 工具背后的 `delegate`：

```python
def delegate(subagent_type: str, description: str) -> dict:
    sub_state = ThreadState(thread_id=f"sub-{uuid.uuid4().hex[:8]}")
    sub_state.apply({"messages": [human(description)]})
    sub = Agent(
        self.model,
        sandbox,  # shares the workspace, but has its own message context
        system_prompt=SUBAGENT_SYSTEM_PROMPT,
        subagent_enabled=False,  # no recursive delegation
        max_turns=6,
    )
    result = sub.run(sub_state)
    final = result.state.messages[-1]["content"]
    return {"id": sub_state.thread_id, "subagent_type": subagent_type,
            "description": description, "status": "completed",
            "result_brief": f"[{subagent_type}] {final}"}
```

为什么这么写：三个要点。（1）子 agent 拿的是**全新的 `sub_state`**——它的整个探索过程（可能几十条消息）不会污染主 agent 的上下文，主 agent 只拿回一条 `result_brief`（对应第 1 节问题 6）。（2）`subagent_enabled=False`——子 agent 拿不到 `task` 工具（见 `get_available_tools`，`tools.py:104`），**无法再递归派生**，避免无限下钻。（3）它俩共享同一个 `sandbox`——文件系统是共享工作区，但消息上下文彻底隔离。委派结果经 `_task`（`tools.py:76`）以 `{"delegations": [result]}` 折进主状态。

## 4. 亲眼看到它工作

把第 3 节的机制和 demo 实际输出对上号：

> `#messages  : 16` ← 4 条用户消息各触发 2 轮（模型调工具 + 收尾），累积在**同一个 thread-A 的 state** 里（3.1 的 `setdefault` 恢复）。

> `artifacts  : ['/workspace/note.txt']` ← `present_file` 通过 `state_update` 折进来（3.5），经 `merge_artifacts` 去重（3.4）。

> `artifacts after duplicate present: ['/workspace/note.txt']` ← 第二次 present 同一文件，`dict.fromkeys` 仍只留一条——这行就是 3.4 `merge_artifacts` 去重的直接证据。

> `title : write 'hello from mini deerflow' to /wor` ← `TitleMiddleware.after_model` 在反向派发里（3.6）用首条用户消息截 40 字符生成。

> `id=sub-5240aee6 ... status=completed` / `brief: [general-purpose] Done...` ← 子 agent 用独立 `sub-xxxxxxxx` state 跑完（3.7），主线程只拿回一条 brief 并折进 `delegations`。

> `blocked as expected: path traversal blocked: '/workspace/../../etc/passwd' escapes /workspace` ← `LocalSandbox._resolve` 的 fail-closed 护栏（下面 5.2 细看）。

## 5. 动手实验（改一行看变化）

### 5.1 关掉去重，看 artifacts 重复

把 `state.py:44` 的 `merge_artifacts` 返回改成不去重：

```python
    return existing + (new or [])   # was: list(dict.fromkeys(existing + new))
```

预测：再跑 demo，第 2 节的 `artifacts after duplicate present` 会变成 `['/workspace/note.txt', '/workspace/note.txt']`。跑一遍验证——这就证明「去重是 reducer 给的，不是工具给的」。（记得改回去。）

### 5.2 试一次路径穿越写入，看 fail-closed 护栏

在 `demo.py` 的 main 里，或直接开个 python 交互，试：

```python
from pathlib import Path
from mini_deerflow.sandbox import LocalSandbox
sb = LocalSandbox("t", Path("/tmp/demo-sbx"))
sb.write_file("/workspace/../../etc/evil.txt", "pwned")   # 预测：抛 SandboxError
```

预测：`_resolve`（`sandbox.py:61`）解析出的真实路径跳出了 root，`sandbox.py:69` 的守卫 `if real != self._root and self._root not in real.parents` 命中，抛 `path traversal blocked`。这就是「默认拒绝」——护栏不放行任何越界，哪怕是写。对比一下：把 `/workspace/sub/ok.txt` 传进去则正常落到 root 下。

### 5.3 调换中间件顺序，看洋葱层次变化

把 `middleware.py:111` 的 `build_middlewares` 顺序颠倒，比如把 `TitleMiddleware()` 挪到列表第一位：

```python
    return [
        TitleMiddleware(),               # 挪到最外层
        InputSanitizationMiddleware(),
        ToolOutputBudgetMiddleware(),
        DynamicContextMiddleware(),
    ]
```

预测：`before_model` 正向、`after_model` 反向的规则不变，但现在 `TitleMiddleware` 成了「响应阶段最后看到 response 的人」。功能上 title 仍会生成（它只依赖 state.messages），但如果某个中间件依赖别人先处理过的结果，顺序一换行为就会变。这个实验的目的是**亲手体会「注册顺序 = 洋葱层次」**：正向 before、反向 after（`agent.py:79` 与 `agent.py:92`）。

## 6. 自检小测

<details><summary>Q1: 为什么工具不直接改 ThreadState，而要返回一个 state_update dict？</summary>
A: 因为并发写入的确定性靠的是 reducer。多个工具/节点可能同时写不同 channel，如果各自「覆盖式」改状态就会互相踩踏。统一返回局部更新、由 `ThreadState.apply`（state.py:120）逐 channel 走 reducer 折叠，才能保证去重、终态不降级、消息按 id 合并等语义一致。工具只「提议」，reducer 才「裁决」。</details>

<details><summary>Q2: middleware 的 before_model 和 after_model 为什么一个正向一个反向？</summary>
A: 这是「洋葱」模型。第一个注册的中间件是请求上的最外层包裹，所以 before_model 正向跑（agent.py:79，外→内）；响应回来时最外层应该最后处理，所以 after_model 用 `reversed` 反向跑（agent.py:92，内→外）。先进后出，和函数调用栈同构。</details>

<details><summary>Q3: 同一个文件 present 两次，为什么只留一条 artifact？改哪里能让它保留两条？</summary>
A: 因为 `merge_artifacts`（state.py:38）用 `list(dict.fromkeys(...))` 保序去重。去重发生在 reducer 层，不在工具层。把那行改成 `existing + (new or [])` 就会保留重复（见实验 5.1）。</details>

<details><summary>Q4: 子 agent 为什么拿不到 task 工具？如果拿到了会怎样？</summary>
A: `delegate` 里用 `subagent_enabled=False` 构造子 agent（agent.py:141），`get_available_tools`（tools.py:104）因此不把 `task` 加进工具表。若拿到 `task`，子 agent 就能再派生子子 agent，形成无限递归下钻，上下文与资源都会失控。禁用是刻意的隔离边界。</details>

<details><summary>Q5: 一个 completed 的 delegation 会被迟到的 running 更新覆盖吗？靠什么保证？</summary>
A: 不会。`merge_delegations`（state.py:55）在合并时检查：若已有条目处于 TERMINAL_STATUSES（completed/failed）而新条目是非终态，就 `continue` 跳过不降级。委派账本因此是单调推进的。</details>

## 7. 回到真实项目

本教程各文件对应的真实 DeerFlow 源码（详见本目录 `README.md` 的映射表）：

| 本教程文件 | 真实 DeerFlow 源码 | 承重点 |
|---|---|---|
| `mini_deerflow/state.py` | `packages/harness/deerflow/agents/thread_state.py` | ThreadState + channel reducers；`apply()` = LangGraph channel folding |
| `mini_deerflow/sandbox.py` | `sandbox/sandbox.py`、`sandbox/local/local_sandbox.py` | Sandbox 抽象接口 + `/workspace` 虚拟前缀 + fail-closed 护栏 |
| `mini_deerflow/tools.py` | `tools/tools.py`、`sandbox/tools.py`、`tools/builtins/` | 工具返回 state update（`Command(update=...)`）；`get_available_tools` |
| `mini_deerflow/middleware.py` | `agents/middlewares/*`、`lead_agent/agent.py:build_middlewares` | before/after 钩子链，反向派发 |
| `mini_deerflow/model.py` | `models/`（`create_chat_model`） | ChatModel 抽象，可换 provider |
| `mini_deerflow/agent.py` | `runtime/runs/worker.py:run_agent`、`subagents/executor.py`、`runtime/runs/manager.py` | ReAct 循环 + 子 agent 隔离 + Runtime 逐线程状态 |

真实项目在此之上还加了什么（本 MVP 刻意省略）：
- LangGraph checkpointing / delta channels / SSE 流式（`StreamBridge`）
- MCP 工具、社区工具、skills 发现与激活、memory 后端
- 摘要压缩、loop/token 预算护栏、鉴权、tracing
- 真实 provider 模型（thinking/vision）、远程 e2b/k8s 沙箱

推荐的下一篇教程：[`mini-mcp`](../mini-mcp/TUTORIAL.md) —— 工具/数据怎么跨进程、跨语言标准化地暴露给模型？MCP 协议到底传了什么？
