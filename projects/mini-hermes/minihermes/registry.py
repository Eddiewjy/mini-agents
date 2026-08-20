"""Tool registry — the tool system, distilled.

Mirrors hermes-agent/tools/registry.py::ToolRegistry. A tool is a triple of
(OpenAI function schema, python handler, optional availability probe). Tools
self-register at import time; the loop asks for `get_definitions()` to hand to
the model and calls `dispatch(name, args)` to run one.
"""

from __future__ import annotations

import json
import traceback
from dataclasses import dataclass, field
from typing import Any, Callable, Optional


@dataclass
class ToolEntry:
    """Metadata for a single registered tool (cf. ToolEntry.__slots__)."""

    name: str
    schema: dict           # OpenAI function-schema: {name, description, parameters}
    handler: Callable[..., Any]
    check_fn: Optional[Callable[[], bool]] = None   # availability probe
    is_async: bool = False
    emoji: str = "🔧"


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolEntry] = {}

    def register(self, name, schema, handler, check_fn=None, emoji="🔧", override=False):
        if name in self._tools and not override:
            raise ValueError(f"tool {name!r} already registered")
        self._tools[name] = ToolEntry(name, schema, handler, check_fn, emoji=emoji)

    def tool(self, schema, check_fn=None, emoji="🔧"):
        """Decorator sugar for register()."""
        def deco(fn):
            self.register(schema["name"], schema, fn, check_fn=check_fn, emoji=emoji)
            return fn
        return deco

    def available(self, name: str) -> bool:
        entry = self._tools.get(name)
        if entry is None:
            return False
        if entry.check_fn is None:
            return True
        try:
            return bool(entry.check_fn())
        except Exception:
            return False

    def get_definitions(self, tool_names: Optional[list[str]] = None) -> list[dict]:
        """Return provider-shaped tool defs, filtered by availability.

        cf. ToolRegistry.get_definitions -> [{"type":"function","function":{...}}]
        """
        names = tool_names if tool_names is not None else list(self._tools)
        out = []
        for n in names:
            if n in self._tools and self.available(n):
                out.append({"type": "function", "function": self._tools[n].schema})
        return out

    def valid_names(self, tool_names: Optional[list[str]] = None) -> set[str]:
        names = tool_names if tool_names is not None else list(self._tools)
        return {n for n in names if n in self._tools and self.available(n)}

    def dispatch(self, name: str, args: dict, **kwargs) -> str:
        """Run one tool call, always returning a string (errors normalized).

        cf. ToolRegistry.dispatch -> _normalize_handler_result / tool_error.
        """
        entry = self._tools.get(name)
        if entry is None:
            return _tool_error(f"tool {name!r} does not exist")
        try:
            result = entry.handler(args, **kwargs)
        except Exception as e:  # never let a tool crash the loop
            return _tool_error(f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=2)}")
        if isinstance(result, (dict, list)):
            return json.dumps(result, ensure_ascii=False)
        return str(result)


def _tool_error(msg: str) -> str:
    return json.dumps({"error": msg}, ensure_ascii=False)


# Module-level singleton, like hermes' `registry`.
registry = ToolRegistry()
