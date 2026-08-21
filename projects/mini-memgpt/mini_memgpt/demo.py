"""Offline end-to-end walkthrough of MiniMemGPT.

    python3 -m mini_memgpt.demo

Demonstrates the three load-bearing behaviors, all observable in the output:

  1. The agent stores a fact into ARCHIVAL storage via a tool call.
  2. Chatter fills the fixed-size window; MEMORY PRESSURE triggers eviction of
     old messages to recall storage + a recursive summary (the "aha").
  3. The agent later RETRIEVES an evicted fact by paging it back in with
     archival_memory_search / conversation_search.

Everything runs with the standard library only — the mock provider stands in
for the LLM's decisions.
"""

from __future__ import annotations

from .agent import Agent
from .context import ContextManager
from .memory import CoreMemory
from .provider import MockProvider
from .storage import ArchivalStorage, RecallStorage
from .tools import registry

SYSTEM = (
    "You are MiniMemGPT. Your context window is finite. Use core memory for "
    "always-relevant facts about the user, and archival memory for everything "
    "else you must not forget. Search when you need something not in context."
)


def build_agent() -> Agent:
    core = CoreMemory()
    core.add_block("persona", "I am MiniMemGPT, a memory-managing assistant.", limit=200)
    core.add_block("human", "", limit=300)  # filled by the agent as it learns

    archival = ArchivalStorage()
    recall = RecallStorage()
    ctx = ContextManager(
        system_instructions=SYSTEM,
        core_memory=core,
        recall=recall,
        context_window=420,   # deliberately tiny so paging fires after a bit
        flush_fraction=0.8,
        keep_recent=6,
    )
    return Agent(
        provider=MockProvider(),
        registry=registry,
        context=ctx,
        core_memory=core,
        archival=archival,
        recall=recall,
    )


def _turn(agent: Agent, n: int, msg: str) -> None:
    print(f"\n=== turn {n} ===")
    print(f"user: {msg}")
    reply = agent.step(msg)
    print(f"assistant: {reply}")
    ctx = agent.context
    print(f"  [window usage {ctx.token_usage()}/{ctx.context_window} tok | "
          f"fifo {len(ctx.fifo)} msgs | recall {len(ctx.recall)} msgs | "
          f"archival {len(agent.archival)} passages]")


def main() -> int:
    agent = build_agent()

    print("#" * 68)
    print("# MiniMemGPT demo — virtual context management & paging")
    print("#" * 68)

    # (1) store a durable fact into archival storage
    _turn(agent, 1, "My name is Ada and I work on distributed databases.")
    _turn(agent, 2, "Remember that: the launch code for project Zephyr is 4417-XG.")

    # (2) generate chatter to fill the window and trigger paging.
    #     each of these is small talk that the mock just acknowledges, so the
    #     FIFO queue keeps growing until the queue manager must flush.
    filler = [
        "Let's chat about the weather today, it is quite sunny outside.",
        "I had a long meeting this morning about quarterly planning goals.",
        "The cafeteria served pasta and it was surprisingly delicious today.",
        "My commute was slow because of construction on the main highway road.",
        "I think I will go for a run this evening if the rain holds off nicely.",
        "We should schedule a design review for the storage layer next sprint.",
    ]
    for i, msg in enumerate(filler, start=3):
        _turn(agent, i, msg)

    # (3) retrieve facts that have long scrolled out of the FIFO window.
    #     these can only be answered by paging data back in via tool calls.
    _turn(agent, 3 + len(filler),
          "Recall: what do you know about the Zephyr launch code?")
    _turn(agent, 4 + len(filler),
          "Earlier, did I mention what I work on?")

    # final state
    print("\n" + "=" * 68)
    print("FINAL STATE")
    print("=" * 68)
    print("core memory (in-context, self-edited):")
    print("  " + agent.core_memory.render().replace("\n", "\n  "))
    print(f"recursive summary (compressed evicted history):\n  {agent.context.recursive_summary}")
    print(f"archival passages: {len(agent.archival)} | recall messages: {len(agent.recall)}")
    print("\nNote how the launch code + 'distributed databases' were answered from")
    print("EXTERNAL storage even though they had scrolled out of the FIFO window.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
