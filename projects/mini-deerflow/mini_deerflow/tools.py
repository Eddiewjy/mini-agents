"""Tool registry — bash / read_file / write_file / ls / present_file / task.

Mirrors deerflow.tools + deerflow.sandbox.tools. Each tool is a small object
carrying a name, a JSON-ish arg schema (for the model), and an implementation
that receives a `ToolContext` (the runtime handle: sandbox + current state).

Key DeerFlow ideas preserved:
  * tools return a *state update dict*, not just a string — so a tool can push
    `artifacts` or `delegations` into ThreadState via the reducers, exactly like
    DeerFlow tools returning `Command(update=...)`.
  * `present_file` is how the agent surfaces a produced artifact.
  * `task` is the subagent-delegation tool (only present when enabled).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from .sandbox import Sandbox
from .state import ThreadState


@dataclass
class ToolContext:
    sandbox: Sandbox
    state: ThreadState
    # Injected by the runtime so the `task` tool can spawn subagents.
    delegate: Callable[[str, str], dict] | None = None


@dataclass
class ToolResult:
    """What a tool hands back: text for the model + an optional state update
    folded through the reducers."""

    content: str
    state_update: dict[str, Any] | None = None


@dataclass
class Tool:
    name: str
    description: str
    schema: dict[str, str]  # arg name -> human description
    run: Callable[[ToolContext, dict], ToolResult]


# --- Tool implementations -------------------------------------------------


def _bash(ctx: ToolContext, args: dict) -> ToolResult:
    return ToolResult(ctx.sandbox.execute_command(args["command"]))


def _read_file(ctx: ToolContext, args: dict) -> ToolResult:
    return ToolResult(ctx.sandbox.read_file(args["path"]))


def _write_file(ctx: ToolContext, args: dict) -> ToolResult:
    ctx.sandbox.write_file(args["path"], args["content"])
    return ToolResult(f"wrote {len(args['content'])} chars to {args['path']}")


def _ls(ctx: ToolContext, args: dict) -> ToolResult:
    entries = ctx.sandbox.list_dir(args.get("path", "/workspace"))
    return ToolResult("\n".join(entries) or "[empty]")


def _present_file(ctx: ToolContext, args: dict) -> ToolResult:
    """Surface a produced file as a thread artifact (folded via merge_artifacts)."""
    path = args["path"]
    return ToolResult(f"presented artifact: {path}", state_update={"artifacts": [path]})


def _task(ctx: ToolContext, args: dict) -> ToolResult:
    """Delegate a subtask to a subagent. Records a delegation ledger entry and
    returns the subagent's result brief to the lead."""
    if ctx.delegate is None:
        return ToolResult("[subagents disabled]")
    result = ctx.delegate(args["subagent_type"], args["description"])
    return ToolResult(
        result["result_brief"],
        state_update={"delegations": [result]},
    )


BUILTIN_TOOLS: dict[str, Tool] = {
    "bash": Tool("bash", "Run a shell command in the sandbox.", {"command": "shell command"}, _bash),
    "read_file": Tool("read_file", "Read a file.", {"path": "virtual path"}, _read_file),
    "write_file": Tool("write_file", "Write a file.", {"path": "virtual path", "content": "text"}, _write_file),
    "ls": Tool("ls", "List a directory.", {"path": "virtual path"}, _ls),
    "present_file": Tool("present_file", "Surface a produced file as an artifact.", {"path": "virtual path"}, _present_file),
}

TASK_TOOL = Tool(
    "task",
    "Delegate a focused subtask to a subagent and get back a result brief.",
    {"subagent_type": "e.g. general-purpose", "description": "the subtask"},
    _task,
)


def get_available_tools(subagent_enabled: bool = False) -> dict[str, Tool]:
    """Assemble the toolset for a run. Mirrors DeerFlow's get_available_tools:
    builtins always, subagent `task` only when enabled."""
    tools = dict(BUILTIN_TOOLS)
    if subagent_enabled:
        tools[TASK_TOOL.name] = TASK_TOOL
    return tools
