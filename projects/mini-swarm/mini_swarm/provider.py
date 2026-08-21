"""LLM abstraction — the piece Swarm delegates to `chat.completions.create`.

Swarm's client (swarm/core.py::Swarm.get_chat_completion) hands the active
agent's instructions + message history + tool schemas to the model and reads
back an assistant message that may contain `tool_calls`. Everything downstream
(executing tools, following handoffs) is driven by what the model emits here.

To stay offline/deterministic we ship a `MockProvider`: a scripted "model"
that keyword-matches the latest user message against the agent's available
tools and decides which tool to call (or to answer plainly). This stands in
for the real LLM's decision-making while exercising the *exact same* run loop.

Swap in an OpenAI-compatible provider (see README) to use a real model — the
loop above `complete()` never changes.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict  # already parsed to a dict


@dataclass
class AssistantMessage:
    """Normalized model output, cf. an OpenAI ChatCompletionMessage."""
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)


class Provider:
    def complete(self, agent, messages: list[dict], tool_names: set[str]) -> AssistantMessage:
        raise NotImplementedError


# ---------------------------------------------------------------------------
# MockProvider — a scripted, offline "model".
#
# Rule of thumb: read the LATEST user message, and pick a tool the CURRENT
# agent actually exposes. Handoffs happen because a *tool* returns an Agent —
# so from the model's point of view a handoff is just "call transfer_to_X".
# The mock therefore treats handoff functions and normal functions uniformly:
# it only has to decide *which function name* to emit.
# ---------------------------------------------------------------------------
class MockProvider(Provider):
    def __init__(self) -> None:
        self._counter = 0

    def _call(self, name: str, args: dict | None = None) -> AssistantMessage:
        self._counter += 1
        return AssistantMessage(
            tool_calls=[ToolCall(id=f"call_{self._counter}", name=name, arguments=args or {})]
        )

    def complete(self, agent, messages: list[dict], tool_names: set[str]) -> AssistantMessage:
        # Scope reasoning to the current turn: everything after the last user
        # message. A real model sees full history but decides per-turn; the
        # mock must not re-fire on tool results from earlier in the turn.
        last_user = max((i for i, m in enumerate(messages) if m["role"] == "user"), default=0)
        turn = messages[last_user:]
        user_text = messages[last_user]["content"] if messages else ""
        low = user_text.lower()

        already_ran = {m.get("name") for m in turn if m["role"] == "tool"}

        # A tiny keyword router. Each rule fires only if (a) the current agent
        # exposes that function and (b) it hasn't already run this turn.
        rules = [
            # keyword(s)                         -> function name, static args
            (("refund", "return", "money back"), "transfer_to_refunds", None),
            (("buy", "purchase", "price", "sale", "sell", "quote"), "transfer_to_sales", None),
            (("talk to a human", "agent please", "back to triage"), "transfer_to_triage", None),
            (("discount", "coupon", "vip"), "apply_discount", None),
            (("refund", "return", "money back", "process"), "process_refund",
             {"amount": _extract_amount(user_text)}),
        ]
        for keywords, fn_name, args in rules:
            if fn_name in tool_names and fn_name not in already_ran:
                if any(k in low for k in keywords):
                    return self._call(fn_name, args)

        # No tool fired: compose a final answer, folding in this turn's results.
        results = [m["content"] for m in turn if m["role"] == "tool"]
        who = agent.name
        if results:
            return AssistantMessage(content=f"[{who}] Done. " + " ".join(results))
        return AssistantMessage(
            content=f"[{who}] {agent.name} here — how can I help? (you said: {user_text!r})"
        )


def _extract_amount(s: str) -> float:
    num = ""
    for ch in s:
        if ch.isdigit() or ch == ".":
            num += ch
        elif num:
            break
    try:
        return float(num) if num else 0.0
    except ValueError:
        return 0.0
