"""ThreadState + channel reducers — the persistent per-thread data model.

Mirrors deerflow.agents.thread_state. The load-bearing idea in DeerFlow's state
layer is NOT the message list itself, but the *reducers*: each field declares
how a partial write from a node/tool merges into the accumulated thread state.
LangGraph calls these when folding `Command(update=...)` writes; here we call
them ourselves in the agent loop.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable


# --- Reducers -------------------------------------------------------------
# A reducer is `(existing, new) -> merged`. `new is None` always means "this
# node did not touch the channel", so existing must be preserved.


def merge_messages(existing: list[dict] | None, new: list[dict] | None) -> list[dict]:
    """append_messages semantics: dedupe by id, same id replaces in place."""
    existing = existing or []
    if not new:
        return existing
    by_id: dict[str, int] = {m["id"]: i for i, m in enumerate(existing)}
    merged = list(existing)
    for msg in new:
        if msg["id"] in by_id:
            merged[by_id[msg["id"]]] = msg  # replacement at original position
        else:
            by_id[msg["id"]] = len(merged)
            merged.append(msg)
    return merged


def merge_artifacts(existing: list[str] | None, new: list[str] | None) -> list[str]:
    """Merge + dedupe, preserving order (dict.fromkeys trick)."""
    if existing is None:
        return new or []
    if new is None:
        return existing
    return list(dict.fromkeys(existing + new))


def merge_todos(existing: list | None, new: list | None) -> list | None:
    """LastValue: any explicit write (even []) wins; None preserves."""
    return existing if new is None else new


TERMINAL_STATUSES = frozenset({"completed", "failed"})


def merge_delegations(existing: list[dict] | None, new: list[dict] | None) -> list[dict]:
    """Delegation ledger: same id -> latest wins, but a terminal status is
    never downgraded back to a non-terminal one. Preserves first-seen order."""
    if not new:
        return existing or []
    by_id: dict[str, dict] = {}
    order: list[str] = []
    for entry in [*(existing or []), *new]:
        eid = entry["id"]
        prev = by_id.get(eid)
        if prev and prev["status"] in TERMINAL_STATUSES and entry["status"] not in TERMINAL_STATUSES:
            continue  # do not downgrade a finished delegation
        if eid not in by_id:
            order.append(eid)
        by_id[eid] = entry
    return [by_id[eid] for eid in order]


def merge_skill_context(existing: list[dict] | None, new: list[dict] | None) -> list[dict]:
    """Dedupe active skills by path; a fresh read refreshes recency (moves to
    the end). Caps to the most-recent N so context never grows unbounded."""
    MAX = 8
    by_path: dict[str, dict] = {}
    order: list[str] = []
    for entry in (existing or []):
        by_path[entry["path"]] = entry
        order.append(entry["path"])
    for entry in (new or []):
        p = entry["path"]
        if p in order:
            order.remove(p)
        order.append(p)
        by_path[p] = entry
    merged = [by_path[p] for p in order]
    return merged[-MAX:]


# --- Channel table --------------------------------------------------------
# Maps each state key to its reducer. This is the schema equivalent of
# ThreadState's Annotated[...] type hints.

REDUCERS: dict[str, Callable[[Any, Any], Any]] = {
    "messages": merge_messages,
    "artifacts": merge_artifacts,
    "todos": merge_todos,
    "delegations": merge_delegations,
    "skill_context": merge_skill_context,
}


@dataclass
class ThreadState:
    """Per-thread accumulated state. Isolated per thread_id, like DeerFlow's
    checkpointed ThreadState."""

    thread_id: str
    messages: list[dict] = field(default_factory=list)
    artifacts: list[str] = field(default_factory=list)
    todos: list | None = None
    delegations: list[dict] = field(default_factory=list)
    skill_context: list[dict] = field(default_factory=list)
    # Non-reduced scalars (LastValue by nature):
    title: str | None = None
    sandbox_id: str | None = None

    def apply(self, update: dict[str, Any]) -> None:
        """Fold a partial write into state using the per-channel reducers.

        This is the miniature of LangGraph's channel-update mechanism: a node
        or tool returns `{"messages": [...], "artifacts": [...]}` and the graph
        merges each key with its registered reducer instead of overwriting.
        """
        for key, new in update.items():
            if key in REDUCERS:
                current = getattr(self, key)
                setattr(self, key, REDUCERS[key](current, new))
            else:
                setattr(self, key, new)  # scalar / LastValue


# --- Message helpers ------------------------------------------------------

_counter = 0


def _next_id(prefix: str) -> str:
    global _counter
    _counter += 1
    return f"{prefix}-{_counter}"


def human(content: str) -> dict:
    return {"id": _next_id("h"), "role": "user", "content": content}


def ai(content: str, tool_calls: list[dict] | None = None) -> dict:
    return {
        "id": _next_id("a"),
        "role": "assistant",
        "content": content,
        "tool_calls": tool_calls or [],
        "ts": time.time(),
    }


def tool_message(tool_call_id: str, name: str, content: str) -> dict:
    return {
        "id": _next_id("t"),
        "role": "tool",
        "tool_call_id": tool_call_id,
        "name": name,
        "content": content,
    }


def system(content: str) -> dict:
    return {"id": _next_id("s"), "role": "system", "content": content}
