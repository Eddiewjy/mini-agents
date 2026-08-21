# mini-swarm — OpenAI Swarm 核心的微型可运行复刻

一个约 430 行、**零第三方依赖**、可**完全离线运行**的微型复刻，蒸馏自
[openai/swarm](https://github.com/openai/swarm)。用一个确定性的 mock provider
替代真实 LLM 与网络（无需 API key），跑的是与真实 Swarm **完全相同**的
`run` 循环与 handoff 机制，只把"模型判断"换成关键词规则。

只保留 Swarm 唯一的承重设计：**HANDOFF（交接）作为多 agent 的协调原语**——
一个 agent 的工具函数可以**返回另一个 agent**，从而把控制权交接过去。其余全砍。

> 📖 想从 0 学？读 [手把手教程 `TUTORIAL.md`](./TUTORIAL.md)（本 README 是参考手册）。

## 运行

```bash
cd projects/mini-swarm
python3 -m mini_swarm.demo
```

会看到 Triage agent 根据用户意图**交接**给 Sales 或 Refunds 专家，并在
`context_variables` 里累积状态（VIP 折扣、退款总额）。

## 核心心智模型（这东西到底是什么）

Swarm 不是"多个 agent 互相聊天"。它只有一个循环 + 一个原语：

```
Swarm.run(agent, messages, context_variables):

  active = agent                      # 当前 agent = 一条 routine（指令 + 工具）
  while 未超 max_turns:
      system  = active.instructions(ctx)          # 换 agent 就换整套人格
      msg     = provider.complete(active, history, active的工具名)
      if 没有 tool_calls:
          记录最终回答;  break         # 当前 agent 收尾 → 循环结束
      for tc in msg.tool_calls:
          raw = 调用 active.functions 里名为 tc.name 的普通 Python 函数
          result = normalize(raw)      # str | Agent | Result 三选一都归一化
          history += tool 结果(result.value)
          ctx.update(result.context_variables)     # 工具可改共享上下文
          if result.agent is not None:             # ★ HANDOFF ★
              active = result.agent    # 一个工具「返回了一个 agent」= 交接
  return Response(messages, active, ctx)
```

关键点：**handoff 就是「工具函数 return 一个 Agent」**。从模型视角看，交接和
调用普通工具没有区别——都是"call 某个函数名"；控制权切换发生在 `run` 循环里，
因为该函数的返回值是一个 `Agent`。

## mini 文件 → 真实源码映射

| mini 文件 | 真实源码 | 复刻了什么 |
|---|---|---|
| `core.py::Swarm.run` | `swarm/core.py::Swarm.run` | 主循环：跑当前 agent、执行工具、跟随 handoff、线程化 context |
| `core.py::Agent` | `swarm/types.py::Agent` | routine = `name` + `instructions`(str 或 callable) + `functions` |
| `core.py::Result` / `_to_result` | `swarm/types.py::Result` + `Swarm.handle_function_result` | 工具返回值归一化：`str` \| `Agent` \| `Result(value, agent, context_variables)` |
| `core.py::function_to_json` | `swarm/util.py::function_to_json` | 由函数签名反推工具 schema（工具就是普通 Python 函数） |
| `provider.py::MockProvider` | `swarm/core.py::Swarm.get_chat_completion` | LLM 决策：读最新用户消息 → 决定 call 哪个函数（含 handoff 函数） |
| `demo.py` | `swarm/repl` + `examples/` | Triage → Sales/Refunds 交接 + 改 context 的示例 |

## 可以观察到的忠实行为

1. **Handoff 通过"工具返回 Agent"发生**：`transfer_to_sales()` 只是 `return sales_agent`，
   demo 里能看到 `🔀 handoff: Triage → Sales`，且此后 system prompt 换成 Sales 的指令。
2. **当前 agent 循环到无工具调用才收尾**：交接后新 agent 继续在同一个 `run` 里跑工具，
   直到产出纯文本回答，循环才结束（`── run end · final agent = ...`）。
3. **context_variables 被线程化并可被工具更新**：`apply_discount` / `process_refund`
   通过 `Result(context_variables=...)` 写入共享字典，`run` 返回后状态累积到下一轮。
4. **指令可依赖上下文**：`triage_instructions(context_variables)` 是个 callable，
   会把 `customer` 名字读进 system prompt。
5. **工具即普通函数**：无需装饰器/注册表，`function_to_json` 从签名生成 schema；
   带 `context_variables` 形参的函数会被自动注入共享上下文。

## 刻意省略（真实项目有、这里为清晰而砍掉）

- **真实 LLM 与流式**：`streaming`、`parallel_tool_calls`、token 用量——用确定性
  mock 替代模型决策，其余循环/交接逻辑与真实一致。
- **OpenAI 客户端与 provider 适配**：真实 Swarm 直连 `chat.completions.create`；
  这里抽象成一个 `Provider.complete()`，换真实模型只需替换它（见下）。
- **`context_variables` 注入进 JSON 参数的完整机制、`__CTX_VARS_NAME__` 常量、
  函数结果的严格类型校验、debug/print 工具**等工程细节。
- 多轮 REPL、示例业务场景（airline/weather 等）、错误重试与超时。

## 接真实 LLM（如适用）

只需实现一个 provider：

```python
class OpenAIProvider(Provider):
    def complete(self, agent, messages, tool_names) -> AssistantMessage:
        resp = client.chat.completions.create(
            model="gpt-4o-mini", messages=messages,
            tools=[function_to_json(f) for f in agent.functions],
        )
        msg = resp.choices[0].message
        return AssistantMessage(
            content=msg.content or "",
            tool_calls=[ToolCall(tc.id, tc.function.name,
                                 json.loads(tc.function.arguments or "{}"))
                        for tc in (msg.tool_calls or [])],
        )

Swarm(provider=OpenAIProvider()).run(triage_agent, messages)
```

`Swarm.run` 的循环、handoff、context 线程化**一行都不用改**。
