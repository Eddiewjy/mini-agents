"""Recursive summarizer — compress evicted history into working context.

When the queue manager evicts messages, their gist must survive inside the
window. Real MemGPT/Letta prompts an LLM with the evicted span plus the prior
summary and asks for an updated recursive summary
(letta.services.summarizer.summarize_messages). To stay offline & deterministic
we do extractive summarization: pull the salient content out of each evicted
message and fold it onto the previous summary.

The behavior that matters is preserved: the summary is *recursive* (each flush
builds on the last), and it keeps facts reachable even after the raw messages
leave the FIFO queue.
"""

from __future__ import annotations


def _salient(message: dict) -> str:
    role = message.get("role", "?")
    content = str(message.get("content", "") or "").strip()
    # surface tool calls too — they're part of the evicted story
    calls = message.get("tool_calls") or []
    if calls:
        names = ", ".join(c.get("function", {}).get("name", "?") for c in calls)
        tail = f" (tool_call: {names})"
    else:
        tail = ""
    content = content.replace("\n", " ")
    if len(content) > 100:
        content = content[:99] + "…"
    return f"{role}: {content}{tail}".strip()


def summarize(evicted: list[dict], previous: str = "") -> str:
    """Return an updated recursive summary folding `evicted` onto `previous`."""
    points = [_salient(m) for m in evicted if (m.get("content") or m.get("tool_calls"))]
    new_block = "; ".join(p for p in points if p)

    if previous:
        summary = f"{previous} | {new_block}" if new_block else previous
    else:
        summary = new_block

    # keep the recursive summary itself bounded (it lives in-context!)
    return _bound(summary, max_chars=360)


def _bound(text: str, max_chars: int) -> str:
    """If the recursive summary grows too long, drop the oldest segments —
    they're still in recall storage if ever needed again."""
    if len(text) <= max_chars:
        return text
    segments = text.split(" | ")
    while segments and len(" | ".join(segments)) > max_chars:
        segments.pop(0)
    return "…| " + " | ".join(segments)
