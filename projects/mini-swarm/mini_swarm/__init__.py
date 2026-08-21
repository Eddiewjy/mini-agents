"""mini-swarm — a tiny offline replica of OpenAI Swarm's core.

Distills the one load-bearing idea of https://github.com/openai/swarm:
- core.py      Agent / Result / Swarm.run loop that follows HANDOFFS
- provider.py  offline mock "LLM" that emits tool calls (swap for real model)
- demo.py      Triage -> Sales / Refunds handoff, plus context mutation

Run `python3 -m mini_swarm.demo` for the offline walkthrough.
"""

from .core import Agent, Response, Result, Swarm, function_to_json
from .provider import AssistantMessage, MockProvider, Provider, ToolCall

__all__ = [
    "Agent", "Result", "Response", "Swarm", "function_to_json",
    "Provider", "MockProvider", "AssistantMessage", "ToolCall",
]
