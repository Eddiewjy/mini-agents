"""The agent loop — where virtual context management ties together.

Each user turn:
  1. push the user message into the main context (may trigger a flush)
  2. loop: ask the provider what to do given `context.messages_for_model()`
       - if it emits a tool call, dispatch it against the live memory surfaces,
         push the result back into context (may trigger a flush), continue
       - else, that's the final answer
  3. push the assistant's final answer into context (may trigger a flush)

The crucial detail vs. a normal chatbot: the model is NEVER handed the full
history. It only ever sees `context.messages_for_model()` — the fixed-size
window (system + core memory + recursive summary + recent FIFO). Everything
older is reachable only by *calling a tool* to page it back in. That is MemGPT.

cf. letta.agent.Agent.step / .inner_step — the same "step until no tool call"
loop, with heartbeat/paging handled by the context manager.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from .context import ContextManager
from .memory import CoreMemory
from .provider import AssistantMessage, Provider, ToolCall
from .storage import ArchivalStorage, RecallStorage
from .tools import ToolRegistry


@dataclass
class Agent:
    provider: Provider
    registry: ToolRegistry
    context: ContextManager
    core_memory: CoreMemory
    archival: ArchivalStorage
    recall: RecallStorage
    max_steps: int = 6
    log: Callable[[str], None] = print

    def _surfaces(self) -> dict:
        return {
            "core_memory": self.core_memory,
            "archival": self.archival,
            "recall": self.recall,
            "context": self.context,
        }

    def step(self, user_message: str) -> str:
        self.context.add_message({"role": "user", "content": user_message})
        tool_defs = self.registry.definitions()
        final = ""

        for _ in range(self.max_steps):
            messages = self.context.messages_for_model()
            assistant: AssistantMessage = self.provider.complete(messages, tool_defs)

            if assistant.tool_calls:
                self.context.add_message({
                    "role": "assistant",
                    "content": assistant.content or "",
                    "tool_calls": [_tc_wire(tc) for tc in assistant.tool_calls],
                })
                for tc in assistant.tool_calls:
                    result = self.registry.dispatch(tc.name, tc.arguments, **self._surfaces())
                    self.log(f"  🔧 {tc.name}({_short(tc.arguments)}) -> {_short(result)}")
                    self.context.add_message({
                        "role": "tool", "tool_call_id": tc.id,
                        "name": tc.name, "content": result,
                    })
                continue

            final = assistant.content or ""
            self.context.add_message({"role": "assistant", "content": final})
            break
        else:
            final = "(stopped: hit max_steps)"

        return final


def _tc_wire(tc: ToolCall) -> dict:
    import json
    return {
        "id": tc.id, "type": "function",
        "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)},
    }


def _short(x, n: int = 70) -> str:
    import json
    s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)
    s = s.replace("\n", " ")
    return s if len(s) <= n else s[: n - 1] + "…"
