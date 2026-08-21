"""External context — the unbounded storage that lives *outside* the window.

MemGPT's headline idea #2: the context window is tiny, but the agent has an
unbounded external memory it pages data in and out of. There are two stores,
mirroring letta.schemas + the passage/message managers:

  * Recall storage  — every message ever seen (the full conversation log).
    When the main context overflows, evicted messages don't vanish; they
    already live here, searchable via `conversation_search`.
    cf. letta MessageManager / archival of in-context messages.

  * Archival storage — a long-term fact database the agent writes to on
    purpose via `archival_memory_insert`, and reads via
    `archival_memory_search`. cf. letta PassageManager + embedding search.

Real Letta uses a vector DB (pgvector / embeddings). We use naive keyword
overlap so search is deterministic and dependency-free — the *interface* and
its role in the loop are identical; only the ranking function is dumbed down.
"""

from __future__ import annotations

from dataclasses import dataclass, field


def _words(s: str) -> set[str]:
    return {w for w in "".join(c.lower() if c.isalnum() else " " for c in s).split()
            if len(w) > 2}


@dataclass
class Passage:
    """One archival entry, cf. letta.schemas.passage.Passage."""
    text: str
    tags: list[str] = field(default_factory=list)


class ArchivalStorage:
    """Agent-curated long-term facts. Written on purpose, searched on demand."""

    def __init__(self) -> None:
        self._passages: list[Passage] = []

    def insert(self, text: str, tags: list[str] | None = None) -> str:
        self._passages.append(Passage(text=text.strip(), tags=tags or []))
        return f"inserted passage #{len(self._passages)} into archival storage"

    def search(self, query: str, k: int = 3) -> list[str]:
        q = _words(query)
        scored = []
        for p in self._passages:
            score = len(q & (_words(p.text) | set(p.tags)))
            if score > 0:
                scored.append((score, p.text))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [t for _, t in scored[:k]]

    def __len__(self) -> int:
        return len(self._passages)


class RecallStorage:
    """The full message log. Old in-context messages are flushed here on
    eviction, then remain searchable — the model can page a specific past
    exchange back in with `conversation_search`.
    """

    def __init__(self) -> None:
        self._messages: list[dict] = []

    def append(self, message: dict) -> None:
        self._messages.append(message)

    def search(self, query: str, k: int = 3) -> list[str]:
        q = _words(query)
        scored = []
        for m in self._messages:
            content = str(m.get("content", "") or "")
            score = len(q & _words(content))
            if score > 0:
                scored.append((score, f"[{m.get('role')}] {content}"))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [t for _, t in scored[:k]]

    def __len__(self) -> int:
        return len(self._messages)
