"""Mock LLM provider — deterministic stand-in for the model's decisions.

Like mini-hermes' MockProvider, this replaces the real LLM with heuristic
pattern-matching so the whole loop runs offline. The interface is the one thing
that matters: given the messages the context manager assembled and the tool
schemas, return either a tool call or a final answer.

What the mock decides to do maps directly onto MemGPT's memory-management
behavior:
  * "my name is / i live in / i prefer ..."   -> core_memory_append
  * "remember that ... / note that ..."        -> archival_memory_insert
  * "what did i tell you about X / recall X"   -> archival_memory_search
  * "earlier we discussed / what did we say"   -> conversation_search
The real model would make these same calls from its instructions; we hard-code
the mapping so it's reproducible.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class AssistantMessage:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)


class Provider:
    def complete(self, messages: list[dict], tools: list[dict]) -> AssistantMessage:
        raise NotImplementedError


class MockProvider(Provider):
    """Scripted 'model' that emits memory tool calls or a final answer."""

    def __init__(self) -> None:
        self._counter = 0

    def _call(self, name: str, args: dict) -> AssistantMessage:
        self._counter += 1
        return AssistantMessage(tool_calls=[ToolCall(f"call_{self._counter}", name, args)])

    def complete(self, messages: list[dict], tools: list[dict]) -> AssistantMessage:
        # scope to the current turn: text after the last user message
        last_user = max((i for i, m in enumerate(messages) if m["role"] == "user"), default=0)
        turn = messages[last_user:]
        user_text = str(messages[last_user].get("content", "")) if messages else ""
        low = user_text.lower()
        ran = {m.get("name") for m in turn if m.get("role") == "tool"}

        # If a search tool already returned this turn, answer using its result.
        for m in turn:
            if m.get("role") == "tool" and m.get("name") in ("archival_memory_search",
                                                              "conversation_search"):
                return AssistantMessage(content=f"Here's what I found: {m['content']}")

        # 1) recall intent is checked first, so "did i mention what i work on"
        #    pages history back in instead of being mistaken for a new fact.
        if any(k in low for k in ("earlier", "we discussed", "what did we say", "did i mention")):
            if "conversation_search" not in ran:
                return self._call("conversation_search", {"query": user_text})

        if any(k in low for k in ("what did i tell you", "what do you know", "recall", "look up")):
            if "archival_memory_search" not in ran:
                return self._call("archival_memory_search", {"query": user_text})

        # 2) durable personal facts -> core memory (working memory block)
        if any(k in low for k in ("my name is", "i live in", "i prefer", "i work", "call me")):
            if "core_memory_append" not in ran:
                return self._call("core_memory_append",
                                  {"label": "human", "content": user_text.strip()})

        # 3) explicit "remember/note" -> archival storage
        if any(k in low for k in ("remember that", "note that", "for the record", "don't forget")):
            if "archival_memory_insert" not in ran:
                fact = user_text.split(":", 1)[-1].strip() if ":" in user_text else user_text.strip()
                return self._call("archival_memory_insert",
                                  {"content": fact, "tags": _keywords(fact)})

        # otherwise: plain acknowledgement (fills the FIFO queue -> pressure)
        tool_echo = [f"{m['name']}={m['content']}" for m in turn if m.get("role") == "tool"]
        if tool_echo:
            return AssistantMessage(content="Done. " + "; ".join(tool_echo))
        return AssistantMessage(content=f"(mock) noted: {user_text.strip()}")


def _keywords(text: str) -> list[str]:
    return [w for w in "".join(c.lower() if c.isalnum() else " " for c in text).split()
            if len(w) > 3][:5]
