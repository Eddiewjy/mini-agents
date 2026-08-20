"""Runnable demo of mini_deerflow.

    python -m mini_deerflow.demo

Exercises: the tool loop (write -> read -> ls -> bash), artifact surfacing,
per-thread state accumulation with reducers, middleware (title + date context),
and subagent delegation with isolated context.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from .agent import Runtime
from .model import ScriptedModel


def _banner(title: str) -> None:
    print("\n" + "=" * 70)
    print(title)
    print("=" * 70)


def main() -> None:
    workspace = Path(tempfile.mkdtemp(prefix="mini_deerflow_"))
    rt = Runtime(model=ScriptedModel(), workspace_root=workspace)
    print(f"workspace root: {workspace}")

    _banner("1. Lead agent: write a file, then read it back (per-thread state)")
    for msg in [
        "write 'hello from mini deerflow' to /workspace/note.txt",
        "read /workspace/note.txt",
        "list",
        "present /workspace/note.txt",
    ]:
        print(f"\n>>> user: {msg}")
        result = rt.run("thread-A", msg)
        for line in result.trace:
            print("   ", line)

    state = rt._threads["thread-A"]
    _banner("thread-A accumulated ThreadState")
    print("title      :", state.title)
    print("sandbox_id :", state.sandbox_id)
    print("artifacts  :", state.artifacts)  # deduped by merge_artifacts
    print("#messages  :", len(state.messages))

    _banner("2. Reducer behavior: artifacts dedupe + delegations no-downgrade")
    # present the same file twice -> merge_artifacts keeps one entry.
    rt.run("thread-A", "present /workspace/note.txt")
    print("artifacts after duplicate present:", state.artifacts)

    _banner("3. Subagent delegation (isolated context, no recursion)")
    print(">>> user: delegate: summarize the project layout")
    result = rt.run("thread-B", "delegate: summarize the project layout", subagent_enabled=True)
    for line in result.trace:
        print("   ", line)
    dele = rt._threads["thread-B"].delegations
    print("\ndelegation ledger:")
    for d in dele:
        print(f"   - id={d['id']} type={d['subagent_type']} status={d['status']}")
        print(f"     brief: {d['result_brief']}")

    _banner("4. Sandbox path-traversal guard (fail-closed)")
    try:
        rt._sandbox_for("thread-A").read_file("/workspace/../../etc/passwd")
    except Exception as exc:
        print("blocked as expected:", exc)


if __name__ == "__main__":
    main()
