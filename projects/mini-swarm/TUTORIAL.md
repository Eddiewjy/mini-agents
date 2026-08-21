# 教程：mini-swarm — 一个 agent 的运行循环长什么样，多个 agent 之间怎么交接控制权

> 前置：会读 Python、知道"工具调用（tool call）"大概是"让模型去调一个函数"就够了。
> 这是整套教程的第 1 篇（难度 ⭐），也可能是你**第一次**看到 agent 的运行循环，全程放慢讲。
> 预计 20 分钟。全程离线，无需 API key。

## 0. 30 秒跑起来

```bash
cd /Users/bytedance/Projects/mini-agents/projects/mini-swarm
python3 -m mini_swarm.demo
```

你会看到这样的真实输出（截取自本机运行）：

```
====================================================================
USER 1: Hi, I'd like to buy something — do I get a discount as a VIP?
====================================================================
── run start · active agent = Triage
   🔧 [Triage] transfer_to_sales({}) -> {"assistant": "Sales"}
   🔀 handoff: Triage → Sales
   🔧 [Sales] apply_discount({}) -> Applied a 10% VIP discount.
   📦 context <- {'discount_pct': 10, 'vip': True}
🗣️  [Sales] [Sales] Done. {"assistant": "Sales"} Applied a 10% VIP discount.
── run end · final agent = Sales
```

先跑一遍，盯住这两行：`🔀 handoff: Triage → Sales`（控制权从一个 agent 交接给了另一个）和
`── run end · final agent = Sales`（一开始进来的是 Triage，最后收尾的却是 Sales）。**为什么中途换人了、怎么换的**——这就是本教程要拆解的东西。

## 1. 从一个问题出发

你想做一个客服机器人。它要处理两类完全不同的请求：**买东西**（要会算 VIP 折扣）和
**退款**（要会处理退款金额）。

一个"什么都会"的巨型 agent 当然能写，但它的 system prompt 会越堆越长（"你既是销售又是退款专员又是……"），
工具列表越挂越多，模型很容易在该退款时去算折扣。真实产品里这叫"人格漂移"。

更自然的做法是**分工**：一个 Triage（分诊）agent 只负责判断意图，然后把对话**转交**给对应的专家 agent。
可问题来了——

> 一个 agent 正在跑，它凭什么能把控制权"交"给另一个 agent？交接这件事，在代码里到底是什么？

大多数人第一反应是搞个"调度中心 / 消息总线 / 状态机"，让多个 agent 互相发消息。Swarm 给了一个
出人意料地简单的答案，本教程就带你看清它。

## 2. 核心思路（先讲人话）

Swarm 的答案是：**交接（handoff）就是"一个工具函数 return 了一个 Agent 对象"。**

从模型的视角，"转给销售"和"查天气"没有任何区别——都是"调用某个函数名"。区别只发生在**运行循环里**：
当这个函数的返回值是一个 `Agent` 时，循环就把"当前 agent"换成它。就这么简单。

```
Swarm.run(agent, messages, context):
    active = Triage                 ← 当前 agent（= 一套 instructions + 一批工具）
    循环:
        问"模型": active 该调哪个工具?
        没工具可调 → 记下最终回答, 结束循环
        有工具:
            raw = 调用那个普通 Python 函数
            ┌─ raw 是 str   → 当作文字结果塞回历史
            ├─ raw 是 Result→ 文字 + 更新共享 context
            └─ raw 是 Agent → ★交接★ active = 那个 Agent
```

两个配角概念也在这里露脸：

- **routine（例程）**：一个 `Agent` 就是一条 routine = `instructions`（人格/指令）+ `functions`（它能用的工具）。换 agent = 换整套人格和工具。
- **context_variables（共享上下文）**：一个贯穿全程的字典（比如 `{"customer": "Ada"}`）。工具可以读它、改它，instructions 也能读它来动态生成 prompt。

## 3. 跟着代码走一遍

我们顺着 USER 1（"想买东西，我是 VIP 有折扣吗？"）这一次 `run` 的**真实执行顺序**走一遍。
每一步都指到真实的 `文件:行`。

### 3.1 入口：run 循环建立"当前 agent"

`mini_swarm/core.py:112-118` —— `Swarm.run` 是整个系统唯一的循环。进来先把传入的
`triage_agent` 记成 `active`，把消息、context 各拷一份（避免污染调用方）。

```python
def run(self, agent: Agent, messages: list[dict],
        context_variables: dict | None = None, max_turns: int = 10) -> Response:
    active = agent
    history = list(messages)
    ctx = dict(context_variables or {})

    self.log(f"── run start · active agent = {active.name}")
```

为什么：`active` 是这整篇教程的主角。它是一个**变量**——正因为它只是个变量，后面"交接"才能简单到只是给它重新赋值。

### 3.2 每一圈：用当前 agent 的人格去问"模型"

`mini_swarm/core.py:120-129` —— 循环每一圈都**重新**计算 system prompt（用 `active` 当前的
instructions）和 `active` 当前暴露的工具名，然后交给 provider。

```python
for _ in range(max_turns):
    system = {"role": "system", "content": active.system(ctx)}
    index = {f.__name__: f for f in active.functions}
    tool_names = set(index)

    assistant: AssistantMessage = self.provider.complete(
        active, [system] + history, tool_names)
```

为什么：注意 `active.system(ctx)` 和 `active.functions` 每圈都重新读。这是关键——一旦 `active` 被换掉，
下一圈 system prompt 和可用工具就**整套换成新 agent 的**。这就是"换 agent = 换人格"的实现。
`active.system(ctx)` 见 `core.py:36-39`：instructions 可以是字符串，也可以是 `callable(context_variables)`，
所以 prompt 能读共享上下文。

### 3.3 "模型"决定调哪个工具（mock provider）

`mini_swarm/provider.py:60-85` —— 没有真 LLM。`MockProvider` 读最新的用户消息，用一张关键词表
决定调哪个函数。用户说了 "buy"，命中 `transfer_to_sales`。

```python
rules = [
    (("refund", "return", "money back"), "transfer_to_refunds", None),
    (("buy", "purchase", "price", "sale", "sell", "quote"), "transfer_to_sales", None),
    (("talk to a human", "agent please", "back to triage"), "transfer_to_triage", None),
    (("discount", "coupon", "vip"), "apply_discount", None),
    (("refund", "return", "money back", "process"), "process_refund",
     {"amount": _extract_amount(user_text)}),
]
for keywords, fn_name, args in rules:
    if fn_name in tool_names and fn_name not in already_ran:
        if any(k in low for k in keywords):
            return self._call(fn_name, args)
```

为什么：真实 Swarm 这里是调 `chat.completions.create` 让 GPT 决定。这里换成确定性规则，**唯一目的是离线可复现**。
注意 `fn_name in tool_names`：规则只有在"当前 agent 确实暴露了这个工具"时才会触发——Triage 没有 `apply_discount`，所以此刻不会命中折扣。
从这里看，handoff 函数（`transfer_to_sales`）和普通工具（`apply_discount`）对"模型"来说毫无区别，都只是"输出一个函数名"。

### 3.4 执行工具函数，拿到原始返回值

`mini_swarm/core.py:145-146` 与 `core.py:163-177` —— 循环取出这次 tool call，交给 `_execute` 真正调用那个 Python 函数。

```python
for tc in assistant.tool_calls:
    result = self._execute(active, index, tc, ctx)
```

`_execute` 里的关键（`core.py:170-176`）：如果函数签名里有 `context_variables` 形参，就把共享字典注入进去，然后调用，再把返回值交给 `_to_result` 归一化。

```python
if "context_variables" in inspect.signature(fn).parameters:
    args["context_variables"] = ctx
try:
    raw = fn(**args)
except Exception as e:
    return Result(value=json.dumps({"error": f"{type(e).__name__}: {e}"}))
result = _to_result(raw)
```

此刻被调用的是 `demo.py:26-28` 的 `transfer_to_sales`——它的函数体只有一句 `return sales_agent`。
它 return 了一个 **Agent**。

### 3.5 归一化：返回一个 Agent = 一次交接

`mini_swarm/core.py:57-64` —— `_to_result` 把工具的返回值统一成一个 `Result`。三种形状：`Result` 原样、`Agent` 包成"handoff"、其它当字符串。

```python
def _to_result(raw) -> Result:
    if isinstance(raw, Result):
        return raw
    if isinstance(raw, Agent):
        # returning an Agent = a pure handoff; the fold-back value names it
        return Result(value=json.dumps({"assistant": raw.name}), agent=raw)
    return Result(value=str(raw) if raw is not None else "")
```

为什么：这是把"交接"这件事**翻译**成数据的地方。`transfer_to_sales` 返回的 `sales_agent`（一个 `Agent`）
在这里被塞进 `Result.agent`，同时给模型一段文字 `{"assistant": "Sales"}`（就是输出里那段）。注意——**函数本身完全不知道"交接"这个概念**，它只是 return 了一个对象；是循环赋予了它意义。

### 3.6 循环切换当前 agent（★HANDOFF★）

`mini_swarm/core.py:147-156` —— 回到循环。先把工具文字结果塞进历史，若有 context 更新就 merge；
最关键的：**如果 `result.agent` 非空，就把 `active` 换成它**。

```python
history.append({"role": "tool", "tool_call_id": tc.id,
                "name": tc.name, "content": result.value})
if result.context_variables:
    ctx.update(result.context_variables)
    self.log(f"   📦 context <- {result.context_variables}")
# THE HANDOFF: a tool returned an Agent -> switch active agent.
if result.agent is not None:
    self.log(f"   🔀 handoff: {active.name} → {result.agent.name}")
    active = result.agent
```

为什么：**整个多 agent 协调机制，就浓缩在 `active = result.agent` 这一行。** 没有调度器、没有消息总线，
只是给一个变量重新赋值。下一圈回到 3.2，`active` 已是 `sales_agent`，于是 system prompt 变成销售的指令、
可用工具变成 `[apply_discount, transfer_to_triage]`。这一次的 USER 1 里，销售 agent 接着命中了 `apply_discount`
（因为用户消息里有 "discount / VIP"），改了 context，最后 provider 无工具可调、产出纯文本，循环才 `break`（`core.py:131-136`）。

## 4. 亲眼看到它工作

把第 3 节的机制和第 0 节**实际打印的日志**逐行对上：

```
── run start · active agent = Triage        ← 3.1  active = triage_agent
   🔧 [Triage] transfer_to_sales({}) -> {"assistant": "Sales"}
                                            ← 3.3 provider 命中 buy → 3.4/3.5 执行, _to_result 把 Agent 包成 {"assistant":"Sales"}
   🔀 handoff: Triage → Sales               ← 3.6  active = result.agent 这一行打印的
   🔧 [Sales] apply_discount({}) -> Applied a 10% VIP discount.
                                            ← 换 agent 后，下一圈 Sales 才有 apply_discount 这个工具（3.2 重算工具表）
   📦 context <- {'discount_pct': 10, 'vip': True}
                                            ← 3.6  ctx.update(...)，apply_discount 通过 Result 写共享上下文
🗣️  [Sales] [Sales] Done. ...              ← provider 无工具可调，产出最终文字
── run end · final agent = Sales            ← 进来是 Triage，收尾是 Sales：交接确实发生了
```

再看 USER 2（退款 42 美元）的真实输出，验证同一套机制换个路径也成立：

```
── run start · active agent = Triage
   🔧 [Triage] transfer_to_refunds({}) -> {"assistant": "Refunds"}
   🔀 handoff: Triage → Refunds
   🔧 [Refunds] process_refund({"amount": 42.0}) -> Refund of $42.00 processed for Ada.
   📦 context <- {'refunded_total': 42.0, 'last_refund': 42.0}
```

两个细节印证前文：`process_refund({"amount": 42.0})` 的 `42.0` 来自 `provider.py:97-106` 的 `_extract_amount`
从 "42 dollars" 里抠出来的数字；结果里的 `Ada` 来自 `context_variables` 里的 `customer`（`demo.py:50-56` 读了它）。
最后一行 `FINAL context_variables: {'customer': 'Ada', 'discount_pct': 10, 'vip': True, 'refunded_total': 42.0, 'last_refund': 42.0}`
说明两次 `run` 的状态被 `demo.py:105` 那句 `context_variables = resp.context_variables` **接力**累积了下来。

## 5. 动手实验（改一行看变化）

每个实验都先**预测**，再跑 `python3 -m mini_swarm.demo` 验证。

### 实验 A：新增一个专家 agent，并让 Triage 能交接过去

在 `demo.py` 里加一个"技术支持"agent，再给 Triage 加一个交接函数。

1. 在 `demo.py:36`（`transfer_to_triage` 之后）加：
   ```python
   def transfer_to_support():
       """Route the customer to the Support agent for technical issues."""
       return support_agent
   ```
2. 在 `demo.py:84` 之后定义这个 agent：
   ```python
   support_agent = Agent(
       name="Support",
       instructions="You are Support. Help with technical problems.",
       functions=[transfer_to_triage],
   )
   ```
3. 把 `triage_agent` 的 `functions`（`demo.py:71`）改成
   `functions=[transfer_to_sales, transfer_to_refunds, transfer_to_support]`。
4. 在 `provider.py:77` 的 rules 里加一条：
   `(("broken", "bug", "not working", "support"), "transfer_to_support", None),`
5. 把 `demo.py:93` 的 script 加一句用户消息，比如 `"My app is broken, I need support."`。

**预测**：会看到 `🔀 handoff: Triage → Support`，且 `final agent = Support`。
你会亲手体验到"加一个 agent"= 加一个数据对象 + 加一条 handoff 函数，循环代码一行都不用动。

### 实验 B：改一条关键词规则，观察路由变化

把 `provider.py:75` 里 `transfer_to_refunds` 的关键词 `"refund"` 删掉，只留 `"return", "money back"`。

**预测**：USER 2 说的是 "I need a refund of 42 dollars"，不再命中 refunds 规则。Triage 会走到哪？
（提示：看 rules 顺序和 Triage 手里到底有哪些工具——它没有 sales/refunds 之外的工具，也没有 `apply_discount`。）
跑一遍看看它最终是不是**没有交接**、由 Triage 直接用一句 `[Triage] ... here — how can I help?` 收尾。
这让你直观感受到：**provider 的"决策"完全决定了循环的走向**，换成真 LLM 就是把这张规则表换成模型。

### 实验 C：让工具改写 context，再被 instructions 读到

`demo.py:41-47` 的 `apply_discount` 现在写入 `{"discount_pct": 10, "vip": True}`。
把 `triage_instructions`（`demo.py:62-65`）改成也读折扣：
```python
def triage_instructions(context_variables: dict) -> str:
    customer = context_variables.get("customer", "there")
    vip = context_variables.get("vip", False)
    tag = " (VIP)" if vip else ""
    return (f"You are Triage. Greet {customer}{tag}, figure out whether the request is "
            "about sales or refunds, and hand off to the right specialist.")
```
**预测**：单看日志没有直接变化（demo 不打印 system prompt），但 USER 2 的这一轮，Triage 的 system prompt 里
`customer` 已经带上了 `(VIP)`——因为 USER 1 里 `apply_discount` 写进的 `vip=True` 被 `demo.py:105` 接力到了 USER 2。
想亲眼看到，可以临时在 `core.py:124` 后加一行 `self.log(system["content"])`。这验证了"context 可被工具写、被 instructions 读"的闭环。

## 6. 自检小测

<details><summary>Q1: "交接（handoff）"在代码里究竟是哪一行完成的？</summary>
A: `core.py:156` 的 `active = result.agent`。整个多 agent 协调就是给循环里的 `active` 变量重新赋值，没有调度器/消息总线。</details>

<details><summary>Q2: 一个普通工具（apply_discount）和一个交接工具（transfer_to_sales）在"模型"眼里有区别吗？</summary>
A: 没有。两者都只是"输出一个函数名"（见 `provider.py:82-85`）。区别只发生在循环里：`_to_result`（`core.py:57-64`）发现返回值是 `Agent` 时，才把它当成交接。函数本身不知道"交接"这个概念。</details>

<details><summary>Q3: 为什么交接后，新 agent 的 instructions 和工具立刻就生效了？</summary>
A: 因为循环每一圈都重新读 `active.system(ctx)` 和 `active.functions`（`core.py:124-126`）。`active` 一换，下一圈整套 system prompt 和可用工具就换了。</details>

<details><summary>Q4: 工具怎么把状态写进共享上下文？谁负责把它 merge 进去？</summary>
A: 工具返回 `Result(context_variables={...})`（如 `demo.py:44-47` 的 apply_discount）。循环在 `core.py:150-151` 用 `ctx.update(result.context_variables)` 合并。带 `context_variables` 形参的工具还会被自动注入当前 ctx（`core.py:170-171`）。</details>

<details><summary>Q5: demo 里两次 run 的状态（VIP、退款总额）是怎么累积到一起的？</summary>
A: `run` 返回的 `Response.context_variables` 被 `demo.py:105` 的 `context_variables = resp.context_variables` 接住，作为下一次 `run` 的初始 context 传入。每次 run 都从 Triage 开始，但 ctx 是接力的。</details>

## 7. 回到真实项目

**本教程对应的 mini 文件**（详细映射见 `README.md` 的表）：
- `mini_swarm/core.py` — `Agent` / `Result` / `Swarm.run` 循环，对应真实 `swarm/core.py::Swarm.run` + `swarm/types.py`。
- `mini_swarm/provider.py` — mock "LLM"，对应真实 `swarm/core.py::Swarm.get_chat_completion`（真实项目里是直连 `chat.completions.create`）。
- `mini_swarm/demo.py` — Triage→Sales/Refunds 交接场景，对应真实 `swarm/repl` + `examples/`。

**真实项目在此之上还加了什么**（就是 README 的"刻意省略项"）：
- 真 LLM 调用、streaming、`parallel_tool_calls`、token 用量统计。
- `context_variables` 注入进工具 JSON 参数的完整机制、`__CTX_VARS_NAME__` 常量、函数结果的严格类型校验。
- 多轮 REPL、错误重试与超时、更完整的示例业务（airline / weather 等）。
- 换真实模型的方式：只需实现一个 `Provider.complete()`（见 `README.md` 结尾的 `OpenAIProvider` 例子），`Swarm.run` 的循环、handoff、context 线程化**一行都不用改**。

**推荐的下一篇教程**：[`mini-hermes`](../mini-hermes/TUTORIAL.md)（难度 ⭐⭐）——
本篇你看到"工具就是普通函数、返回 Agent 就能交接"；下一篇会深入"工具怎么注册和调用、prompt 怎么分层省 token、agent 怎么从经验里自我进化"。
