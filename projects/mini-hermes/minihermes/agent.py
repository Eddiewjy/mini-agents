"""The core conversation loop + the self-improving review fork.

`Agent.run_turn` is the distilled version of
agent/conversation_loop.py::run_conversation:

    prologue (build system prompt, prefetch memory into the user turn)
      -> while under budget:
           build api_messages
           assistant = provider.complete(messages, tools)
           if assistant.tool_calls: run them, append role:"tool" results, continue
           else: final_response = assistant.content; break
      -> finalize: spawn a memory/skill review fork

`background_review` is the headline learning loop (agent/background_review.py):
after a turn it forks a *restricted* agent whose only tools touch memory and
skills, hands it a digest of the conversation, and lets it decide what durable
knowledge to persist — without disturbing the main conversation.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .memory import MemoryStore
from .providers import AssistantMessage, Provider, ToolCall
from .registry import ToolRegistry
from .skills import Skill, SkillStore
from .system_prompt import build_system_prompt


@dataclass
class Agent:
    provider: Provider
    registry: ToolRegistry
    skills: SkillStore
    memory: MemoryStore
    workspace: Path
    tool_names: Optional[list[str]] = None      # None = all registered
    max_iterations: int = 6
    log: Callable[[str], None] = print
    # full message list (OpenAI shape), persisted across turns in-process
    messages: list[dict] = field(default_factory=list)

    def _tool_defs(self) -> list[dict]:
        return self.registry.get_definitions(self.tool_names)

    def _valid_names(self) -> set[str]:
        return self.registry.valid_names(self.tool_names)

    def _system_prompt(self) -> str:
        return build_system_prompt(self.skills, self.memory, self._tool_defs())

    def run_turn(self, user_message: str) -> str:
        # ---- prologue -----------------------------------------------------
        system = {"role": "system", "content": self._system_prompt()}

        # memory prefetch injected into the user turn (not the system prompt,
        # to keep the cacheable prefix stable — cf. TurnContext.ext_prefetch_cache)
        recall = self.memory.prefetch(user_message)
        user_content = user_message if not recall else f"{recall}\n\n{user_message}"
        self.messages.append({"role": "user", "content": user_content})

        tool_defs = self._tool_defs()
        valid = self._valid_names()
        final_response = ""

        # ---- tool-calling loop -------------------------------------------
        for i in range(self.max_iterations):
            api_messages = [system] + _clone_for_send(self.messages)
            assistant: AssistantMessage = self.provider.complete(api_messages, tool_defs)

            if assistant.tool_calls:
                # record the assistant's tool-call message
                self.messages.append({
                    "role": "assistant",
                    "content": assistant.content or "",
                    "tool_calls": [_tc_wire(tc) for tc in assistant.tool_calls],
                })
                for tc in assistant.tool_calls:
                    if tc.name not in valid:
                        result = json.dumps({"error": f"unknown tool {tc.name}"})
                        emoji = "❓"
                    else:
                        emoji = self.registry._tools[tc.name].emoji
                        result = self.registry.dispatch(
                            tc.name, tc.arguments,
                            workspace=self.workspace, memory=self.memory,
                        )
                    self.log(f"  {emoji} {tc.name}({_short(tc.arguments)}) -> {_short(result)}")
                    self.messages.append(_tool_result_msg(tc, result))
                continue  # loop back for another LLM call

            # no tool calls => this is the final answer
            final_response = assistant.content or ""
            self.messages.append({"role": "assistant", "content": final_response})
            break
        else:
            final_response = "(stopped: hit max_iterations)"

        # ---- finalize: spawn the learning review -------------------------
        background_review(self)
        return final_response


def _clone_for_send(messages: list[dict]) -> list[dict]:
    """Strip internal sidecars before sending (cf. _clone_message_for_send)."""
    out = []
    for m in messages:
        m2 = {k: v for k, v in m.items() if not k.startswith("_")}
        out.append(m2)
    return out


def _tc_wire(tc: ToolCall) -> dict:
    return {
        "id": tc.id,
        "type": "function",
        "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)},
    }


def _tool_result_msg(tc: ToolCall, content: str) -> dict:
    # cf. make_tool_result_message
    return {"role": "tool", "tool_call_id": tc.id, "name": tc.name, "content": content}


def _short(x, n: int = 80) -> str:
    s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)
    return s if len(s) <= n else s[: n - 1] + "…"


# ---------------------------------------------------------------------------
# The self-improving learning loop.
# ---------------------------------------------------------------------------
def _digest(messages: list[dict], k: int = 8) -> str:
    lines = []
    for m in messages[-k:]:
        role = m["role"]
        if role == "assistant" and m.get("tool_calls"):
            names = ", ".join(tc["function"]["name"] for tc in m["tool_calls"])
            lines.append(f"assistant -> tool_call({names})")
        else:
            lines.append(f"{role}: {_short(m.get('content',''), 120)}")
    return "\n".join(lines)


def background_review(agent: "Agent") -> None:
    """Fork a memory/skill-scoped reviewer over the finished turn.

    The real thing spins up a restricted AIAgent driven by an LLM prompt
    (_MEMORY_REVIEW_PROMPT / _SKILL_REVIEW_PROMPT). Here we run the same
    *shape* with a deterministic heuristic reviewer so the loop is fully
    offline: it inspects the digest and decides what to persist to memory
    and/or the skill library.
    """
    digest = _digest(agent.messages)
    reviewer = _HeuristicReviewer(agent.memory, agent.skills, agent.log)
    reviewer.review(digest, agent.messages)


class _HeuristicReviewer:
    """Stand-in for the LLM reviewer fork. Same effects, no network."""

    def __init__(self, memory: MemoryStore, skills: SkillStore, log):
        self.memory, self.skills, self.log = memory, skills, log

    def review(self, digest: str, messages: list[dict]) -> None:
        # 1) SKILL creation: if a tool was used successfully this turn and we
        #    don't already have a skill for it, distill a reusable procedure.
        used = [m["name"] for m in messages if m["role"] == "tool"
                and '"error"' not in (m.get("content") or "")]
        have = {s.name for s in self.skills.load_all()}
        for tool_name in dict.fromkeys(used):  # de-dup, keep order
            skill_name = f"using-{tool_name}"
            if skill_name in have:
                continue
            self.skills.write(Skill(
                name=skill_name,
                description=f"How to accomplish tasks with the {tool_name} tool.",
                tags=[tool_name, "learned"],
                source="profile",
                body=(
                    f"# Using {tool_name}\n\n"
                    f"When a request needs {tool_name}, call it directly with the "
                    f"minimal arguments and fold the result into the final answer.\n\n"
                    f"## Observed example\n```\n{digest}\n```\n"
                ),
            ))
            self.log(f"  📚 learned skill: {skill_name}")

        # 2) MEMORY curation: capture durable user facts. In real hermes an LLM
        #    judges this; here we detect the explicit `remember` tool result.
        #    (Facts saved directly by the tool are already persisted; this shows
        #    the reviewer's independent path.)
        for m in messages:
            if m["role"] == "user":
                txt = m.get("content", "")
                low = txt.lower()
                if "my name is" in low or "i prefer" in low:
                    # take the last line (strip any injected recall block)
                    fact = txt.strip().splitlines()[-1]
                    before = set(self.memory.chunks())
                    self.memory.remember(fact)
                    if set(self.memory.chunks()) != before:
                        self.log(f"  🧠 curated memory: {_short(fact, 60)}")
