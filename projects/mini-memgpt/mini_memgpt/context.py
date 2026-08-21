"""Main context (the fixed-size window) + the paging / queue-manager flush.

This is MemGPT's headline idea #3, and the "aha" of the whole design.

The *main context* is everything the model sees each step, laid out in tiers:

    [ system instructions ]        static
    [ core memory blocks  ]        self-edited working memory (memory.py)
    [ recursive summary   ]        a compressed digest of evicted history
    [ FIFO message queue  ]        the most recent raw messages

Because the window is finite, the FIFO queue can only hold so much. When the
main context's token count crosses `flush_threshold` (a fraction of
`context_window`), the *queue manager* runs a flush:

    1. Evict the oldest messages from the FIFO queue.
    2. They are already durable in recall storage (nothing is lost).
    3. Summarize the evicted span and fold that summary into the recursive
       summary block, so their gist stays in-context.

cf. letta.agents.summarizer / letta.services.summarizer — "summarize_messages"
and the "message buffer" trimming. Real Letta asks an LLM to write the summary;
we use a deterministic extractive summarizer (summarizer.py) to stay offline.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .memory import CoreMemory
from .storage import RecallStorage
from .summarizer import summarize
from .tokens import count_message_tokens, count_tokens


@dataclass
class ContextManager:
    system_instructions: str
    core_memory: CoreMemory
    recall: RecallStorage
    context_window: int = 220          # total token budget of the "window"
    flush_fraction: float = 0.75       # flush when usage crosses this fraction
    keep_recent: int = 4               # messages to retain after a flush
    log: callable = print

    recursive_summary: str = ""        # compressed digest of evicted history
    fifo: list[dict] = field(default_factory=list)  # recent raw messages

    @property
    def flush_threshold(self) -> int:
        return int(self.context_window * self.flush_fraction)

    # -- assembling what the model actually sees ---------------------------
    def _summary_block(self) -> str:
        return (
            "<recursive_summary>\n" + (self.recursive_summary or "(none yet)")
            + "\n</recursive_summary>"
        )

    def system_message(self) -> dict:
        """The single system message = instructions + core memory + summary.

        In real MemGPT these tiers are concatenated into the system prompt that
        is rebuilt every step so self-edits take effect immediately."""
        content = "\n\n".join([
            self.system_instructions,
            self.core_memory.render(),
            self._summary_block(),
        ])
        return {"role": "system", "content": content}

    def messages_for_model(self) -> list[dict]:
        return [self.system_message()] + self.fifo

    def token_usage(self) -> int:
        return sum(count_message_tokens(m) for m in self.messages_for_model())

    # -- the queue manager -------------------------------------------------
    def add_message(self, message: dict) -> None:
        """Append a message to the FIFO queue *and* to recall storage, then
        page out if we've blown the budget."""
        self.fifo.append(message)
        self.recall.append(message)
        self._maybe_flush()

    def _maybe_flush(self) -> None:
        usage = self.token_usage()
        # Only page out when we're over budget AND there are older messages we
        # can afford to evict (never drop the most-recent `keep_recent`, which
        # includes the message we're currently responding to).
        if usage <= self.flush_threshold or len(self.fifo) <= self.keep_recent:
            return

        self.log(
            f"  ⚠️  memory pressure: {usage} tok > threshold {self.flush_threshold} "
            f"(window {self.context_window})"
        )

        # ---- MEMORY PRESSURE: the queue manager flushes -----------------
        # Evict oldest messages until back under budget (or nothing left to
        # evict). All evicted messages are already durable in recall storage.
        evicted: list[dict] = []
        while self.token_usage() > self.flush_threshold and len(self.fifo) > self.keep_recent:
            evicted.append(self.fifo.pop(0))

        self.log(
            f"  ♻️  paging out {len(evicted)} oldest message(s) -> recall storage; "
            f"keeping {len(self.fifo)} recent in FIFO"
        )

        # compress the evicted span into the (recursive) working summary
        digest = summarize(evicted, previous=self.recursive_summary)
        self.recursive_summary = digest
        self.log(f"  📝 recursive summary updated -> \"{_short(digest)}\"")
        self.log(f"  ✅ context now {self.token_usage()} tok (recall storage holds {len(self.recall)} msgs total)")


def _short(s: str, n: int = 90) -> str:
    s = s.replace("\n", " ")
    return s if len(s) <= n else s[: n - 1] + "…"
