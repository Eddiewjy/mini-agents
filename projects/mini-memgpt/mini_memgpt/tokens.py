"""Token accounting — the ruler that triggers paging.

The whole point of MemGPT is that the *main context is a fixed-size window*.
To decide when it overflows we need a token counter. Real MemGPT calls tiktoken
(letta/utils.py::count_tokens); here we use a deterministic word/char heuristic
so paging fires reproducibly with no dependencies.

The absolute numbers don't matter — what matters is that the same input always
yields the same count, so the demo pages at exactly the same moment every run.
"""

from __future__ import annotations


def count_tokens(text: str) -> int:
    """Approximate a token count. ~1 token per whitespace word, plus a small
    surcharge for long words (mimicking sub-word splitting)."""
    if not text:
        return 0
    words = text.split()
    total = 0
    for w in words:
        # long words split into multiple sub-word tokens (~4 chars each)
        total += max(1, (len(w) + 3) // 4)
    return total


def count_message_tokens(message: dict) -> int:
    """Tokens for one OpenAI-shaped message (role + content + any tool calls)."""
    n = 3  # per-message framing overhead, cf. the "+3" in token counters
    n += count_tokens(str(message.get("role", "")))
    n += count_tokens(str(message.get("content", "") or ""))
    for tc in message.get("tool_calls", []) or []:
        fn = tc.get("function", {})
        n += count_tokens(str(fn.get("name", "")))
        n += count_tokens(str(fn.get("arguments", "")))
    return n
