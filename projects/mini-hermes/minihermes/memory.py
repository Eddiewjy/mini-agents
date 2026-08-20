"""Memory — the "who/what the user is" store.

Mirrors the builtin MemoryProvider (agent/memory_provider.py::MemoryProvider,
agent/memory_manager.py). MVP keeps a MEMORY.md of `\n§\n`-separated chunks,
exposes a prompt block for the system prompt, and a naive keyword prefetch that
gets injected into the user message before each turn.
"""

from __future__ import annotations

from pathlib import Path

_SEP = "\n§\n"


class MemoryStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.write_text("", encoding="utf-8")

    def chunks(self) -> list[str]:
        text = self.path.read_text(encoding="utf-8").strip()
        return [c.strip() for c in text.split(_SEP) if c.strip()] if text else []

    def remember(self, note: str) -> None:
        """Append a memory chunk (dedup on exact text)."""
        note = note.strip()
        if not note:
            return
        chunks = self.chunks()
        if note in chunks:
            return
        chunks.append(note)
        self.path.write_text(_SEP.join(chunks) + "\n", encoding="utf-8")

    def prompt_block(self) -> str:
        """Full memory snapshot for the system prompt's volatile tier."""
        chunks = self.chunks()
        if not chunks:
            return "No long-term memory about the user yet."
        return "What you know about the user:\n" + "\n".join(f"- {c}" for c in chunks)

    def prefetch(self, query: str, k: int = 3) -> str:
        """Naive keyword recall injected into the user turn (cf. provider.prefetch).

        Real hermes uses FTS5 / dialectic models; here it's word overlap.
        """
        chunks = self.chunks()
        if not chunks:
            return ""
        q = set(_words(query))
        scored = [(len(q & set(_words(c))), c) for c in chunks]
        scored = [(s, c) for s, c in scored if s > 0]
        scored.sort(reverse=True)
        hits = [c for _, c in scored[:k]]
        return ("Relevant memory:\n" + "\n".join(f"- {h}" for h in hits)) if hits else ""


def _words(s: str) -> list[str]:
    return [w for w in "".join(ch.lower() if ch.isalnum() else " " for ch in s).split() if len(w) > 2]
