"""MiniMemGPT — a tiny offline replica of MemGPT / Letta's core design.

Distills the load-bearing ideas of MemGPT into ~500 lines:
- tokens.py      token accounting that triggers paging   (cf. letta/utils count_tokens)
- memory.py      self-editable core-memory blocks         (cf. letta schemas Block/Memory)
- storage.py     archival + recall external context       (cf. letta Passage/Message managers)
- summarizer.py  recursive summary of evicted history     (cf. letta services.summarizer)
- context.py     fixed-size window + queue-manager flush  (cf. letta context/summarizer)
- tools.py       the memory-editing function set          (cf. letta functions/function_sets/base)
- provider.py    deterministic mock LLM                    (offline stand-in for the model)
- agent.py       the step-until-no-tool-call loop          (cf. letta.agent.Agent.step)

Run `python3 -m mini_memgpt.demo` for an offline end-to-end walkthrough.
"""

from .agent import Agent
from .context import ContextManager
from .memory import Block, CoreMemory
from .provider import AssistantMessage, MockProvider, Provider, ToolCall
from .storage import ArchivalStorage, Passage, RecallStorage
from .tools import ToolRegistry, registry

__all__ = [
    "Agent", "ContextManager",
    "Block", "CoreMemory",
    "ArchivalStorage", "RecallStorage", "Passage",
    "Provider", "MockProvider", "AssistantMessage", "ToolCall",
    "ToolRegistry", "registry",
]
