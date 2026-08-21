"""Core memory — the self-editable working-memory blocks.

This is MemGPT's headline idea #1: a small, structured chunk of the main context
that the *agent itself* rewrites via tool calls. In Letta these are "memory
blocks" (letta/schemas/block.py::Block) grouped into a "Memory" object
(letta/schemas/memory.py::Memory) — each block has a label, a character limit,
and a value, and is rendered verbatim into the system prompt every step.

The two canonical blocks are `persona` (who the agent is) and `human` (who the
user is). The agent keeps them fresh with `core_memory_append` /
`core_memory_replace`. Because the blocks live *inside* the fixed context
window, editing them is how the agent "remembers" without growing the window.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .tokens import count_tokens


@dataclass
class Block:
    """One labeled memory block, cf. letta.schemas.block.Block."""

    label: str
    value: str = ""
    limit: int = 200  # character budget; edits that overflow are rejected

    def render(self) -> str:
        return f"<{self.label}>\n{self.value}\n</{self.label}>"


class CoreMemory:
    """A set of blocks rendered into the main context every step.

    cf. letta.schemas.memory.Memory — holds the blocks and produces the
    `<memory_blocks>` section of the system prompt.
    """

    def __init__(self, blocks: dict[str, Block] | None = None):
        self.blocks: dict[str, Block] = blocks or {}

    def add_block(self, label: str, value: str = "", limit: int = 200) -> None:
        self.blocks[label] = Block(label=label, value=value, limit=limit)

    def get(self, label: str) -> Block:
        if label not in self.blocks:
            raise KeyError(f"no such core-memory block: {label!r}")
        return self.blocks[label]

    # --- the two self-edit primitives the agent calls as tools -------------
    def append(self, label: str, content: str) -> str:
        blk = self.get(label)
        new_value = (blk.value + "\n" + content).strip() if blk.value else content.strip()
        if len(new_value) > blk.limit:
            return f"error: block {label!r} would exceed its {blk.limit}-char limit"
        blk.value = new_value
        return f"appended to core-memory[{label}]"

    def replace(self, label: str, old: str, new: str) -> str:
        blk = self.get(label)
        if old not in blk.value:
            return f"error: {old!r} not found in block {label!r}"
        candidate = blk.value.replace(old, new)
        if len(candidate) > blk.limit:
            return f"error: block {label!r} would exceed its {blk.limit}-char limit"
        blk.value = candidate
        return f"replaced in core-memory[{label}]"

    def render(self) -> str:
        if not self.blocks:
            return "<memory_blocks>\n(empty)\n</memory_blocks>"
        body = "\n".join(b.render() for b in self.blocks.values())
        return f"<memory_blocks>\n{body}\n</memory_blocks>"

    def token_count(self) -> int:
        return count_tokens(self.render())
