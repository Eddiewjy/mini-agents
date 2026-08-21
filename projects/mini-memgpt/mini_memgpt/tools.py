"""Memory-editing tools — how the agent reshapes its own memory.

In MemGPT the model never edits memory directly; it *calls tools*, and the
runtime applies the effect. That indirection is the whole design: memory
management is just another set of function calls the LLM can emit
(letta/functions/function_sets/base.py defines exactly these).

We register the five canonical memory functions. Each handler receives the
live agent surfaces (core memory, archival, recall, context) injected as
kwargs at dispatch time — mirroring how Letta binds an AgentState to its tool
executor.

    core_memory_append   / core_memory_replace   -> edit in-context blocks
    archival_memory_insert / archival_memory_search -> long-term fact store
    conversation_search                            -> recall old messages
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable


@dataclass
class Tool:
    name: str
    schema: dict
    handler: Callable[..., str]


class ToolRegistry:
    """Minimal tool table, cf. letta's function schema registry."""

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, schema: dict, handler: Callable[..., str]) -> None:
        self._tools[schema["name"]] = Tool(schema["name"], schema, handler)

    def definitions(self) -> list[dict]:
        return [{"type": "function", "function": t.schema} for t in self._tools.values()]

    def dispatch(self, name: str, args: dict, **surfaces) -> str:
        tool = self._tools.get(name)
        if tool is None:
            return f"error: unknown tool {name!r}"
        try:
            return tool.handler(args, **surfaces)
        except Exception as e:  # never crash the loop
            return f"error: {type(e).__name__}: {e}"


registry = ToolRegistry()


# --- core memory (in-context, self-editable blocks) ------------------------
registry.register(
    {
        "name": "core_memory_append",
        "description": "Append content to a core-memory block (e.g. 'human' or 'persona').",
        "parameters": {
            "type": "object",
            "properties": {
                "label": {"type": "string"},
                "content": {"type": "string"},
            },
            "required": ["label", "content"],
        },
    },
    lambda args, *, core_memory, **_: core_memory.append(args["label"], args["content"]),
)

registry.register(
    {
        "name": "core_memory_replace",
        "description": "Replace a substring inside a core-memory block.",
        "parameters": {
            "type": "object",
            "properties": {
                "label": {"type": "string"},
                "old": {"type": "string"},
                "new": {"type": "string"},
            },
            "required": ["label", "old", "new"],
        },
    },
    lambda args, *, core_memory, **_: core_memory.replace(args["label"], args["old"], args["new"]),
)


# --- archival memory (unbounded external fact store) -----------------------
registry.register(
    {
        "name": "archival_memory_insert",
        "description": "Save an important fact to long-term archival storage.",
        "parameters": {
            "type": "object",
            "properties": {
                "content": {"type": "string"},
                "tags": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["content"],
        },
    },
    lambda args, *, archival, **_: archival.insert(args["content"], args.get("tags")),
)

registry.register(
    {
        "name": "archival_memory_search",
        "description": "Search long-term archival storage for relevant facts.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    },
    lambda args, *, archival, **_: _fmt(archival.search(args["query"])),
)


# --- recall storage (the full conversation log) ----------------------------
registry.register(
    {
        "name": "conversation_search",
        "description": "Search prior conversation history that has scrolled out of context.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    },
    lambda args, *, recall, **_: _fmt(recall.search(args["query"])),
)


def _fmt(hits: list[str]) -> str:
    if not hits:
        return "no results"
    return "results:\n" + "\n".join(f"- {h}" for h in hits)
