"""The load-bearing core of Swarm: agents, the Result envelope, and the run
loop that follows HANDOFFS.

The one idea to internalize:

    An Agent = instructions (system prompt) + a list of plain Python functions.
    A function can RETURN AN AGENT. When it does, control transfers to that
    agent — this is the *handoff*, Swarm's only coordination primitive.
    Swarm.run keeps executing the "current agent" until it produces a final
    message with no more tool calls.

Mirrors swarm/core.py::Swarm.run and swarm/util.py::function_to_json.
"""

from __future__ import annotations

import inspect
import json
from dataclasses import dataclass, field
from typing import Callable

from .provider import AssistantMessage, MockProvider, Provider, ToolCall


# ---------------------------------------------------------------------------
# Agent — a routine: instructions + tools (cf. swarm/types.py::Agent).
# ---------------------------------------------------------------------------
@dataclass
class Agent:
    name: str = "Agent"
    # str or a callable(context_variables) -> str, so instructions can react
    # to shared state (cf. Swarm's Agent.instructions Union[str, Callable]).
    instructions: "str | Callable[[dict], str]" = "You are a helpful agent."
    functions: list[Callable] = field(default_factory=list)

    def system(self, context_variables: dict) -> str:
        if callable(self.instructions):
            return self.instructions(context_variables)
        return self.instructions


# ---------------------------------------------------------------------------
# Result — the lightweight envelope a function may return to carry, together:
#   value              -> a string result folded back to the model
#   agent              -> a handoff target (transfer control)
#   context_variables  -> a shallow update merged into the shared dict
# (cf. swarm/types.py::Result). A function may also just return a bare str or
# a bare Agent; `_to_result` normalizes all three shapes.
# ---------------------------------------------------------------------------
@dataclass
class Result:
    value: str = ""
    agent: "Agent | None" = None
    context_variables: dict = field(default_factory=dict)


def _to_result(raw) -> Result:
    """Normalize a tool's return value (cf. Swarm.handle_function_result)."""
    if isinstance(raw, Result):
        return raw
    if isinstance(raw, Agent):
        # returning an Agent = a pure handoff; the fold-back value names it
        return Result(value=json.dumps({"assistant": raw.name}), agent=raw)
    return Result(value=str(raw) if raw is not None else "")


# ---------------------------------------------------------------------------
# function_to_json — derive the tool schema from a function's signature, so
# tools stay plain Python (cf. swarm/util.py::function_to_json). We only need
# the NAME for the mock router, but we build the full schema to be faithful.
# ---------------------------------------------------------------------------
_TYPE_MAP = {str: "string", int: "integer", float: "number", bool: "boolean",
             list: "array", dict: "object"}


def function_to_json(func: Callable) -> dict:
    sig = inspect.signature(func)
    props, required = {}, []
    for pname, param in sig.parameters.items():
        if pname == "context_variables":  # injected, not model-visible
            continue
        ann = param.annotation
        props[pname] = {"type": _TYPE_MAP.get(ann, "string")}
        if param.default is inspect.Parameter.empty:
            required.append(pname)
    return {
        "type": "function",
        "function": {
            "name": func.__name__,
            "description": (func.__doc__ or "").strip(),
            "parameters": {"type": "object", "properties": props, "required": required},
        },
    }


# ---------------------------------------------------------------------------
# Swarm — the client that owns the run loop (cf. swarm/core.py::Swarm).
# ---------------------------------------------------------------------------
@dataclass
class Response:
    """What run() returns (cf. swarm/types.py::Response)."""
    messages: list[dict]
    agent: Agent
    context_variables: dict


class Swarm:
    def __init__(self, provider: Provider | None = None, log: Callable[[str], None] = print):
        self.provider = provider or MockProvider()
        self.log = log

    def run(self, agent: Agent, messages: list[dict],
            context_variables: dict | None = None, max_turns: int = 10) -> Response:
        active = agent
        history = list(messages)
        ctx = dict(context_variables or {})

        self.log(f"── run start · active agent = {active.name}")

        for _ in range(max_turns):
            # Build what the model sees: the active agent's instructions as the
            # system prompt (recomputed each step so a handoff swaps the whole
            # persona), followed by the shared history.
            system = {"role": "system", "content": active.system(ctx)}
            index = {f.__name__: f for f in active.functions}
            tool_names = set(index)

            assistant: AssistantMessage = self.provider.complete(
                active, [system] + history, tool_names)

            if not assistant.tool_calls:
                # Final message for the current agent -> the loop terminates.
                history.append({"role": "assistant", "sender": active.name,
                                "content": assistant.content})
                self.log(f"🗣️  [{active.name}] {assistant.content}")
                break

            # Record the assistant's tool-call message, then run each call.
            history.append({
                "role": "assistant", "sender": active.name,
                "content": assistant.content or "",
                "tool_calls": [_tc_wire(tc) for tc in assistant.tool_calls],
            })

            for tc in assistant.tool_calls:
                result = self._execute(active, index, tc, ctx)
                history.append({"role": "tool", "tool_call_id": tc.id,
                                "name": tc.name, "content": result.value})
                # merge any context update from the tool
                if result.context_variables:
                    ctx.update(result.context_variables)
                    self.log(f"   📦 context <- {result.context_variables}")
                # THE HANDOFF: a tool returned an Agent -> switch active agent.
                if result.agent is not None:
                    self.log(f"   🔀 handoff: {active.name} → {result.agent.name}")
                    active = result.agent
        else:
            self.log("⚠️  hit max_turns")

        self.log(f"── run end · final agent = {active.name}")
        return Response(messages=history, agent=active, context_variables=ctx)

    def _execute(self, active: Agent, index: dict, tc: ToolCall, ctx: dict) -> Result:
        fn = index.get(tc.name)
        if fn is None:
            return Result(value=json.dumps({"error": f"unknown function {tc.name}"}))
        args = dict(tc.arguments)
        # Inject the shared context if the function asks for it (cf. Swarm
        # passing __CTX_VARS_NAME__ into tools).
        if "context_variables" in inspect.signature(fn).parameters:
            args["context_variables"] = ctx
        try:
            raw = fn(**args)
        except Exception as e:  # never let a tool crash the loop
            return Result(value=json.dumps({"error": f"{type(e).__name__}: {e}"}))
        result = _to_result(raw)
        self.log(f"   🔧 [{active.name}] {tc.name}({_short_args(args)}) -> {_short(result.value)}")
        return result


def _tc_wire(tc: ToolCall) -> dict:
    return {"id": tc.id, "type": "function",
            "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)}}


def _short(s: str, n: int = 70) -> str:
    s = s or ""
    return s if len(s) <= n else s[: n - 1] + "…"


def _short_args(args: dict) -> str:
    shown = {k: v for k, v in args.items() if k != "context_variables"}
    return _short(json.dumps(shown, ensure_ascii=False), 50)
