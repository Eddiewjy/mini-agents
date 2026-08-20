"""Middleware chain — the `wrap_model_call` / before-after hook system.

Mirrors deerflow.agents.middlewares.*. In DeerFlow every cross-cutting concern
(input sanitization, tool-output budgeting, dynamic context injection, todo
management, summarization, clarification) is an AgentMiddleware with hooks that
LangGraph runs in a fixed order around each model call.

We model the two most load-bearing hooks:
  * before_model(state, request) -> request : shape what the model sees
  * after_model(state, response) -> update  : react to what the model produced

Ordering matters: the first middleware is the OUTERMOST wrapper on the request
and (by reverse dispatch) the LAST to see the response, exactly as documented in
lead_agent/agent.py's build_middlewares comment.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from typing import Any

from .state import ThreadState, system


@dataclass
class ModelRequest:
    """What we're about to send to the model: a system preamble + the messages."""

    system_prompt: str
    messages: list[dict]
    extra_context: list[str] = field(default_factory=list)


class Middleware:
    name = "middleware"

    def before_model(self, state: ThreadState, request: ModelRequest) -> ModelRequest:
        return request

    def after_model(self, state: ThreadState, response: dict) -> dict | None:
        """Return a state update dict (folded via reducers) or None."""
        return None


class InputSanitizationMiddleware(Middleware):
    """Outermost. Neutralizes framework-control tags in the latest user turn so
    a user cannot forge trusted context (mirrors the real one's guardrail)."""

    name = "input_sanitization"

    def before_model(self, state, request):
        for msg in request.messages:
            if msg.get("role") == "user" and isinstance(msg.get("content"), str):
                msg["content"] = (
                    msg["content"]
                    .replace("<system-reminder>", "&lt;system-reminder&gt;")
                    .replace("</system-reminder>", "&lt;/system-reminder&gt;")
                )
        return request


class ToolOutputBudgetMiddleware(Middleware):
    """Caps oversized tool outputs before they re-enter the model context,
    leaving a truncation notice (mirrors externalize-to-file behavior)."""

    name = "tool_output_budget"
    MAX = 800

    def before_model(self, state, request):
        for msg in request.messages:
            if msg.get("role") == "tool" and len(msg.get("content", "")) > self.MAX:
                kept = msg["content"][: self.MAX]
                msg["content"] = kept + f"\n...[truncated {len(msg['content']) - self.MAX} chars]"
        return request


class DynamicContextMiddleware(Middleware):
    """Injects volatile context (current date, active skills) as a system-side
    reminder, keeping the base system prompt static for prefix-cache reuse."""

    name = "dynamic_context"

    def before_model(self, state, request):
        today = _dt.date.today().isoformat()
        lines = [f"Today's date is {today}."]
        if state.skill_context:
            names = ", ".join(s["name"] for s in state.skill_context)
            lines.append(f"Active skills: {names}.")
        request.extra_context.extend(lines)
        return request


class TitleMiddleware(Middleware):
    """After the first exchange, derive a thread title from the first user turn
    (mirrors TitleMiddleware generating a title after first exchange)."""

    name = "title"

    def after_model(self, state, response):
        if state.title is None:
            first_user = next((m for m in state.messages if m["role"] == "user"), None)
            if first_user:
                return {"title": first_user["content"][:40]}
        return None


def build_middlewares() -> list[Middleware]:
    """Assemble the chain in strict order (outermost first). This is the
    miniature of build_lead_runtime_middlewares + build_middlewares."""
    return [
        InputSanitizationMiddleware(),   # 1. outermost — everything inner sees sanitized input
        ToolOutputBudgetMiddleware(),    # 2. cap tool output size
        DynamicContextMiddleware(),      # 3. inject date / active skills
        TitleMiddleware(),               # 4. name the thread after first exchange
    ]


def render_request(request: ModelRequest) -> str:
    """Flatten a ModelRequest into the final prompt text the 'model' sees."""
    parts = [request.system_prompt]
    if request.extra_context:
        parts.append("<context>\n" + "\n".join(request.extra_context) + "\n</context>")
    for msg in request.messages:
        role = msg["role"]
        if role == "tool":
            parts.append(f"[tool:{msg['name']}] {msg['content']}")
        else:
            parts.append(f"[{role}] {msg['content']}")
    return "\n".join(parts)
