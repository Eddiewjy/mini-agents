"""LLM provider abstraction.

Mirrors the api_mode switch in agent/chat_completion_helpers.py: build request
kwargs -> transport call -> normalize response into a uniform assistant message
with {content, tool_calls}. An MVP needs exactly two things per provider:

    complete(messages, tools) -> AssistantMessage

We ship a MockProvider (deterministic, offline) so the whole loop runs with no
network or API key, and an OpenAICompatProvider for real models.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict  # already-parsed


@dataclass
class AssistantMessage:
    """Uniform normalized shape, cf. build_assistant_message()."""
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)


class Provider:
    def complete(self, messages: list[dict], tools: list[dict]) -> AssistantMessage:
        raise NotImplementedError


# --------------------------------------------------------------------------
# MockProvider — a scripted "model" so the loop is runnable offline.
#
# It pattern-matches the latest user text to decide whether to emit a tool
# call or a final answer. This stands in for the real LLM's decision-making
# while exercising the exact same loop/registry/message plumbing.
# --------------------------------------------------------------------------
class MockProvider(Provider):
    def __init__(self) -> None:
        self._counter = 0

    def _call(self, name: str, args: dict) -> AssistantMessage:
        self._counter += 1
        return AssistantMessage(
            tool_calls=[ToolCall(id=f"call_{self._counter}", name=name, arguments=args)]
        )

    def complete(self, messages: list[dict], tools: list[dict]) -> AssistantMessage:
        tool_names = {t["function"]["name"] for t in tools}
        # Scope reasoning to the CURRENT turn: everything after the last user
        # message. (Real models see full history but decide per-turn; the mock
        # must not resurface tool results from prior turns.)
        last_user = max((i for i, m in enumerate(messages) if m["role"] == "user"),
                        default=0)
        turn = messages[last_user:]
        user_text = _text(messages[last_user]["content"]) if messages else ""
        low = user_text.lower()

        # Has a tool result already come back this turn? Then wrap up.
        already_ran = {m.get("name") for m in turn if m["role"] == "tool"}

        # 1) arithmetic -> calc tool
        if "calc" in tool_names and any(op in low for op in ["+", "-", "*", "/", "compute", "calcul"]):
            if "calc" not in already_ran:
                expr = _extract_expr(user_text)
                return self._call("calc", {"expression": expr})

        # 2) note/remember -> write a skill/memory via remember tool
        if "remember" in tool_names and ("remember" in low or "my name is" in low or "i prefer" in low):
            if "remember" not in already_ran:
                return self._call("remember", {"note": user_text})

        # 3) file write request
        if "write_file" in tool_names and ("write" in low and "file" in low):
            if "write_file" not in already_ran:
                return self._call("write_file", {"path": "note.txt", "content": user_text})

        # Otherwise: compose a final answer, folding in this turn's tool results.
        results = [f"{m['name']}={_text(m['content'])}" for m in turn if m["role"] == "tool"]
        if results:
            return AssistantMessage(content="Done. " + "; ".join(results))
        return AssistantMessage(content=f"(mock) I received: {user_text!r}. No tool needed.")


class OpenAICompatProvider(Provider):
    """Real provider over any OpenAI-compatible chat-completions endpoint."""

    def __init__(self, model: str, base_url: Optional[str] = None, api_key: Optional[str] = None):
        from openai import OpenAI  # lazy import; only needed for live runs
        self.model = model
        self.client = OpenAI(
            base_url=base_url or os.environ.get("OPENAI_BASE_URL"),
            api_key=api_key or os.environ.get("OPENAI_API_KEY"),
        )

    def complete(self, messages: list[dict], tools: list[dict]) -> AssistantMessage:
        kwargs: dict[str, Any] = {"model": self.model, "messages": messages}
        if tools:
            kwargs["tools"] = tools
        resp = self.client.chat.completions.create(**kwargs)
        msg = resp.choices[0].message
        calls = []
        for tc in (msg.tool_calls or []):
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            calls.append(ToolCall(id=tc.id, name=tc.function.name, arguments=args))
        return AssistantMessage(content=msg.content or "", tool_calls=calls)


def _text(content) -> str:
    if isinstance(content, list):  # multimodal blocks
        return " ".join(b.get("text", "") for b in content if isinstance(b, dict))
    return content or ""


def _extract_expr(s: str) -> str:
    allowed = set("0123456789+-*/(). ")
    expr = "".join(ch for ch in s if ch in allowed).strip()
    return expr.rstrip(". ") or "0"
