"""System prompt assembly — the three cache tiers.

Mirrors agent/system_prompt.py::build_system_prompt_parts, which orders the
prompt into stable / context / volatile tiers so upstream prompt caches stay
warm. The volatile tier is where the learning loop shows up: the live skills
index and memory snapshot are re-rendered here each session.
"""

from __future__ import annotations

from .memory import MemoryStore
from .skills import SkillStore

DEFAULT_IDENTITY = (
    "You are MiniHermes, a self-improving tool-using agent. "
    "Prefer calling a tool over guessing. When a task teaches you something "
    "durable about the user or a reusable procedure, record it so future "
    "sessions benefit."
)

_STABLE_GUIDANCE = """\
## How you work
- Think, then either call a tool or give a final answer.
- One user message => possibly several tool calls => one final answer (a "turn").
- Tool results are facts; fold them into your answer, don't restate the request.
"""


def build_system_prompt(
    skills: SkillStore,
    memory: MemoryStore,
    tool_defs: list[dict],
    identity: str = DEFAULT_IDENTITY,
) -> str:
    parts = build_system_prompt_parts(skills, memory, tool_defs, identity)
    return "\n\n".join(p for p in (parts["stable"], parts["context"], parts["volatile"]) if p)


def build_system_prompt_parts(skills, memory, tool_defs, identity=DEFAULT_IDENTITY) -> dict:
    # stable: identity + invariant guidance (cacheable across sessions)
    stable = f"{identity}\n\n{_STABLE_GUIDANCE}"

    # context: the tools available this session
    tool_lines = [f"- {t['function']['name']}: {t['function'].get('description','')}"
                  for t in tool_defs]
    context = "## Tools available\n" + ("\n".join(tool_lines) if tool_lines else "(none)")

    # volatile: skills index + memory snapshot (the learning loop's surface)
    volatile = (
        "## Skills\n" + skills.index_prompt()
        + "\n\n## Memory\n" + memory.prompt_block()
    )
    return {"stable": stable, "context": context, "volatile": volatile}
