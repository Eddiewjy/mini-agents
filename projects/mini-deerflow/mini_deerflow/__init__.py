"""mini_deerflow — a ~600-line runnable micro-replica of DeerFlow's core.

Captures the load-bearing abstractions:
  * ThreadState + channel reducers   (state.py)
  * Sandbox interface + LocalSandbox  (sandbox.py)
  * Tool registry returning state updates (tools.py)
  * Middleware chain (before/after model hooks) (middleware.py)
  * ChatModel abstraction + offline stub (model.py)
  * Agent ReAct loop + subagent delegation + Runtime (agent.py)
"""

from .agent import Agent, Runtime, RunResult
from .middleware import build_middlewares
from .model import ChatModel, ScriptedModel
from .sandbox import LocalSandbox, Sandbox
from .state import ThreadState
from .tools import Tool, get_available_tools

__all__ = [
    "Agent",
    "Runtime",
    "RunResult",
    "build_middlewares",
    "ChatModel",
    "ScriptedModel",
    "LocalSandbox",
    "Sandbox",
    "ThreadState",
    "Tool",
    "get_available_tools",
]
