"""The agent loop + subagent delegation — the runtime core.

Mirrors deerflow.runtime.runs.worker.run_agent driving `graph.astream(...)`, plus
deerflow.subagents.executor spawning isolated subagents.

The lead-agent loop is the classic ReAct cycle, but wired through the same
abstractions the real system uses:

    while not done and turns < max:
        request  = messages + system prompt, run through middleware.before_model
        response = model.generate(request)
        state.apply({messages: [response]})          # fold via reducers
        if response has tool_calls:
            for each: run tool -> tool_message -> state.apply(update)
        else:
            done = True                              # no tool calls => final answer
        for mw in reversed(middlewares): state.apply(mw.after_model(...))

Subagents are *the same loop* with an isolated ThreadState + a narrower toolset
(no `task`, so no recursive delegation), returning only a compact result brief to
the lead — DeerFlow's context-isolation boundary.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from .middleware import ModelRequest, build_middlewares, render_request
from .model import ChatModel, ScriptedModel
from .sandbox import LocalSandbox, Sandbox
from .state import ThreadState, ai, human, tool_message
from .tools import ToolContext, get_available_tools

LEAD_SYSTEM_PROMPT = (
    "You are the lead agent. Use tools to accomplish the user's request, "
    "then give a final answer. Call one tool at a time."
)
SUBAGENT_SYSTEM_PROMPT = (
    "You are a focused subagent. Complete the delegated subtask and report a "
    "concise result. You cannot delegate further."
)


@dataclass
class RunResult:
    state: ThreadState
    turns: int
    trace: list[str]


class Agent:
    """A generic agent loop reused by both the lead agent and subagents."""

    def __init__(
        self,
        model: ChatModel,
        sandbox: Sandbox,
        *,
        system_prompt: str,
        subagent_enabled: bool,
        max_turns: int = 8,
    ) -> None:
        self.model = model
        self.sandbox = sandbox
        self.system_prompt = system_prompt
        self.tools = get_available_tools(subagent_enabled=subagent_enabled)
        self.middlewares = build_middlewares()
        self.max_turns = max_turns

    def run(self, state: ThreadState, delegate=None) -> RunResult:
        trace: list[str] = []
        turns = 0
        while turns < self.max_turns:
            turns += 1

            # 1. Build the request and run before_model hooks (outermost first).
            request = ModelRequest(system_prompt=self.system_prompt, messages=list(state.messages))
            for mw in self.middlewares:
                request = mw.before_model(state, request)

            # 2. Ask the model.
            prompt = render_request(request)
            response = self.model.generate(prompt, self.tools)
            state.apply({"messages": [response]})
            trace.append(f"turn {turns}: model -> {response['content']!r}")

            # 3. Execute tool calls (if any) and fold their state updates.
            tool_calls = response.get("tool_calls") or []
            if not tool_calls:
                # after_model hooks run in REVERSE order (LangGraph dispatch).
                for mw in reversed(self.middlewares):
                    update = mw.after_model(state, response)
                    if update:
                        state.apply(update)
                trace.append(f"turn {turns}: final answer")
                break

            ctx = ToolContext(sandbox=self.sandbox, state=state, delegate=delegate)
            for tc in tool_calls:
                tool = self.tools[tc["name"]]
                result = tool.run(ctx, tc["args"])
                state.apply({"messages": [tool_message(tc["id"], tc["name"], result.content)]})
                if result.state_update:
                    state.apply(result.state_update)
                trace.append(f"turn {turns}: tool {tc['name']}({tc['args']}) -> {result.content[:60]!r}")

            # after_model hooks after each model call.
            for mw in reversed(self.middlewares):
                update = mw.after_model(state, response)
                if update:
                    state.apply(update)

        return RunResult(state=state, turns=turns, trace=trace)


class Runtime:
    """Owns per-thread state + the sandbox provider, and wires subagent
    delegation into the lead agent. Mirrors RunManager + SandboxProvider."""

    def __init__(self, model: ChatModel, workspace_root):
        self.model = model
        self.workspace_root = workspace_root
        self._threads: dict[str, ThreadState] = {}

    def _sandbox_for(self, thread_id: str) -> Sandbox:
        # Per-thread isolated sandbox dir — DeerFlow's per-thread isolation.
        return LocalSandbox(id=f"sbx-{thread_id}", root=self.workspace_root / thread_id)

    def _make_delegate(self, sandbox: Sandbox):
        """Return a `delegate(subagent_type, description)` used by the task tool.
        Each delegation runs a fresh subagent with an ISOLATED state."""

        def delegate(subagent_type: str, description: str) -> dict:
            sub_state = ThreadState(thread_id=f"sub-{uuid.uuid4().hex[:8]}")
            sub_state.apply({"messages": [human(description)]})
            sub = Agent(
                self.model,
                sandbox,  # shares the workspace, but has its own message context
                system_prompt=SUBAGENT_SYSTEM_PROMPT,
                subagent_enabled=False,  # no recursive delegation
                max_turns=6,
            )
            result = sub.run(sub_state)
            final = result.state.messages[-1]["content"]
            return {
                "id": sub_state.thread_id,
                "subagent_type": subagent_type,
                "description": description,
                "status": "completed",
                "result_brief": f"[{subagent_type}] {final}",
            }

        return delegate

    def run(self, thread_id: str, message: str, *, subagent_enabled: bool = False) -> RunResult:
        """Run the lead agent on a thread, resuming its accumulated state."""
        state = self._threads.setdefault(thread_id, ThreadState(thread_id=thread_id))
        state.apply({"messages": [human(message)]})

        sandbox = self._sandbox_for(thread_id)
        state.sandbox_id = sandbox.id

        lead = Agent(
            self.model,
            sandbox,
            system_prompt=LEAD_SYSTEM_PROMPT,
            subagent_enabled=subagent_enabled,
        )
        delegate = self._make_delegate(sandbox) if subagent_enabled else None
        return lead.run(state, delegate=delegate)
