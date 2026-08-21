# mini-deerflow

A ~700-line, zero-dependency, **runnable** micro-replica of
[DeerFlow](https://github.com/bytedance/deer-flow)'s backend agent core. Built to
make the load-bearing abstractions legible without the LangGraph / FastAPI /
provider machinery. Everything runs offline with a scripted stand-in for the LLM.

```bash
python3 -m mini_deerflow.demo
```

> 📖 想从 0 学？读 [手把手教程 `TUTORIAL.md`](./TUTORIAL.md)（本 README 是参考手册）。

## The mental model (what DeerFlow actually is)

DeerFlow's backend is a **LangGraph ReAct agent** with four orthogonal
abstractions layered around the model call:

```
             ┌──────────────────────── Runtime (RunManager) ────────────────────────┐
             │  per-thread isolation: ThreadState + Sandbox, resumes on each message │
             │                                                                        │
  user msg ──┤   ┌── Middleware chain ──┐   ┌── Model ──┐   ┌── Tools ──┐            │
             │   │ before_model (in)    │→ │ generate  │→ │ execute   │→ ThreadState │
             │   │ after_model  (rev)   │   └───────────┘   └──────────┘  (reducers) │
             │   └──────────────────────┘        │ tool_calls? loop : final answer   │
             │                                    └── task tool → isolated Subagent ──┘
             └────────────────────────────────────────────────────────────────────────┘
```

The single most important design choice: **state is a set of typed channels,
each with a reducer**. Tools and nodes never overwrite state — they emit partial
updates that get *folded* through per-channel reducers. That's what makes
concurrent writes, delegation ledgers, and dedup deterministic.

## Module map (MVP → real source)

| MVP file | Real DeerFlow source | What it captures |
|---|---|---|
| `state.py` | `packages/harness/deerflow/agents/thread_state.py` | `ThreadState` + channel **reducers** (`merge_artifacts`, `merge_delegations`, `merge_skill_context`, message merge). `apply()` = LangGraph channel folding. |
| `sandbox.py` | `sandbox/sandbox.py`, `sandbox/local/local_sandbox.py` | Abstract `Sandbox` interface + `LocalSandbox` with a **virtual `/workspace` prefix** and **fail-closed path-traversal guard**. |
| `tools.py` | `tools/tools.py`, `sandbox/tools.py`, `tools/builtins/` | Tool registry; tools return **state updates** (like `Command(update=...)`). `present_file` → artifacts, `task` → delegation. `get_available_tools(subagent_enabled=)`. |
| `middleware.py` | `agents/middlewares/*`, `lead_agent/agent.py:build_middlewares` | Ordered middleware chain with `before_model` / `after_model` (reverse dispatch). Sanitization, tool-output budget, dynamic context, title. |
| `model.py` | `models/` (`create_chat_model`) | `ChatModel` abstraction; `ScriptedModel` is an offline stand-in that parses tool calls deterministically. |
| `agent.py` | `runtime/runs/worker.py:run_agent`, `subagents/executor.py`, `runtime/runs/manager.py` | The ReAct **agent loop**, **subagent delegation** (isolated `ThreadState`, no recursion), and `Runtime` (per-thread state + sandbox provider). |

## Faithful behaviors you can see in the demo

1. **Reducer folding** — `apply({"artifacts": [...]})` dedupes; presenting the
   same file twice yields one artifact entry.
2. **Terminal-status protection** — `merge_delegations` never downgrades a
   `completed` delegation back to running.
3. **Per-thread isolation** — each `thread_id` gets its own accumulated state
   and its own sandbox directory; runs resume state across messages.
4. **Middleware ordering** — first middleware is outermost on the request and
   last to see the response (reverse `after_model`).
5. **Context isolation via subagents** — the `task` tool spawns a subagent with
   a fresh message context and returns only a compact `result_brief`.
6. **Fail-closed sandbox** — path traversal outside `/workspace` is rejected.

## Deliberate omissions (present in DeerFlow, cut here for clarity)

- LangGraph checkpointing / delta channels / SSE streaming (`StreamBridge`)
- MCP tools, community tools, skills discovery + activation, memory backend
- Summarization, loop/token-budget guards, authorization, tracing
- Real provider models (thinking/vision), remote/e2b/k8s sandboxes

## Wiring in a real LLM

Implement `ChatModel.generate` to call an API and parse tool calls from the
response. Nothing else changes — the loop, state, tools, and middleware are
provider-agnostic, exactly as in the real harness/app split.
