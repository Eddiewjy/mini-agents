"""MiniHermes — a tiny MVP replica of NousResearch/hermes-agent's core.

Distills the load-bearing abstractions of hermes-agent into ~600 lines:
- registry.py       tool system         (cf. tools/registry.py)
- providers.py      LLM abstraction      (cf. agent/chat_completion_helpers.py)
- system_prompt.py  3-tier prompt        (cf. agent/system_prompt.py)
- skills.py         SKILL.md store        (cf. agent/skill_utils.py, learning_graph.py)
- memory.py         MEMORY.md store       (cf. agent/memory_provider.py, memory_manager.py)
- agent.py          conversation loop +   (cf. agent/conversation_loop.py,
                    self-improving review      agent/background_review.py)
- tools.py          builtin example tools (cf. tools/*_tool.py)

Run `python -m minihermes.cli --demo` for an offline end-to-end walkthrough.
"""

from .agent import Agent, background_review
from .memory import MemoryStore
from .providers import AssistantMessage, MockProvider, OpenAICompatProvider, Provider, ToolCall
from .registry import ToolRegistry, registry
from .skills import Skill, SkillStore

__all__ = [
    "Agent", "background_review",
    "MemoryStore", "SkillStore", "Skill",
    "Provider", "MockProvider", "OpenAICompatProvider", "AssistantMessage", "ToolCall",
    "ToolRegistry", "registry",
]
