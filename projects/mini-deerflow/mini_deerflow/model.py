"""Chat model abstraction + a scriptable stub.

Mirrors deerflow.models.create_chat_model, which returns a provider-bound model
with thinking/vision support. Since this MVP must run offline with no API key,
`ScriptedModel` plays the role of the LLM: it receives the rendered prompt and
returns an assistant message (optionally with tool calls), following a simple
policy so the full agent loop executes deterministically.

Swapping in a real LLM means implementing `ChatModel.generate` to call an API
and parse tool calls from the response — nothing else in the system changes.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod

from .state import ai
from .tools import Tool


class ChatModel(ABC):
    @abstractmethod
    def generate(self, prompt: str, tools: dict[str, Tool]) -> dict:
        """Return an assistant message dict (see state.ai)."""


class ScriptedModel(ChatModel):
    """A deterministic stand-in for an LLM.

    Policy (a tiny 'reasoning' heuristic over the latest user turn):
      * "write X to FILE"      -> write_file tool call
      * "read FILE"            -> read_file tool call
      * "list" / "ls"          -> ls tool call
      * "run: CMD"             -> bash tool call
      * "delegate: TASK"       -> task tool call (if available)
      * "present FILE"         -> present_file tool call
      * otherwise              -> a final text answer (ends the loop)
    It also stops (final answer) once it sees a tool result for the same intent.
    """

    def __init__(self) -> None:
        self._served: set[str] = set()

    def generate(self, prompt: str, tools: dict[str, Tool]) -> dict:
        # Grab the most recent user instruction from the flattened prompt.
        user_turns = re.findall(r"\[user\] (.+)", prompt)
        instruction = user_turns[-1].strip() if user_turns else ""
        low = instruction.lower()

        # If we've already executed a tool for this instruction, wrap up.
        already_ran = "[tool:" in prompt.split("[user] " + instruction, 1)[-1] if instruction else False

        def call(name: str, args: dict) -> dict:
            return ai(
                content=f"(calling {name})",
                tool_calls=[{"id": f"call-{name}", "name": name, "args": args}],
            )

        if not already_ran:
            m = re.match(r"write '(.+)' to (\S+)", instruction)
            if m and "write_file" in tools:
                return call("write_file", {"path": m.group(2), "content": m.group(1)})
            m = re.match(r"read (\S+)", low)
            if m and "read_file" in tools:
                return call("read_file", {"path": m.group(1)})
            if low in ("list", "ls") and "ls" in tools:
                return call("ls", {"path": "/workspace"})
            m = re.match(r"run: (.+)", instruction)
            if m and "bash" in tools:
                return call("bash", {"command": m.group(1)})
            m = re.match(r"delegate: (.+)", instruction)
            if m and "task" in tools:
                return call("task", {"subagent_type": "general-purpose", "description": m.group(1)})
            m = re.match(r"present (\S+)", low)
            if m and "present_file" in tools:
                return call("present_file", {"path": m.group(1)})

        # Final answer — no tool calls ends the agent loop.
        return ai(content=f"Done. (handled: {instruction or 'nothing to do'})")
