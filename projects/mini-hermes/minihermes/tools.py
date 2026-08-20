"""Builtin tools — concrete examples of the tool contract.

Each is a `(schema, handler)` pair self-registered on the module `registry`,
exactly like tools/*_tool.py in hermes-agent. A handler takes the parsed args
dict (plus optional injected kwargs) and returns a string or JSON-able object.
"""

from __future__ import annotations

import ast
import operator as op
from pathlib import Path

from .registry import registry

# ---- calc -----------------------------------------------------------------
_OPS = {
    ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul,
    ast.Div: op.truediv, ast.Pow: op.pow, ast.USub: op.neg, ast.Mod: op.mod,
}


def _safe_eval(node):
    if isinstance(node, ast.Expression):
        return _safe_eval(node.body)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.BinOp):
        return _OPS[type(node.op)](_safe_eval(node.left), _safe_eval(node.right))
    if isinstance(node, ast.UnaryOp):
        return _OPS[type(node.op)](_safe_eval(node.operand))
    raise ValueError("unsupported expression")


@registry.tool({
    "name": "calc",
    "description": "Evaluate a basic arithmetic expression (+ - * / ** %).",
    "parameters": {
        "type": "object",
        "properties": {"expression": {"type": "string"}},
        "required": ["expression"],
    },
}, emoji="🧮")
def calc(args, **_):
    expr = args["expression"]
    return str(_safe_eval(ast.parse(expr, mode="eval")))


# ---- write_file -----------------------------------------------------------
@registry.tool({
    "name": "write_file",
    "description": "Write text content to a file under the workspace.",
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "content": {"type": "string"},
        },
        "required": ["path", "content"],
    },
}, emoji="✍️")
def write_file(args, *, workspace: Path = None, **_):
    root = Path(workspace) if workspace else Path.cwd()
    root.mkdir(parents=True, exist_ok=True)
    p = (root / args["path"]).resolve()
    if root.resolve() not in p.parents and p != root:
        return {"error": "path escapes workspace"}
    p.write_text(args["content"], encoding="utf-8")
    return f"wrote {len(args['content'])} chars to {p.name}"


# ---- remember (memory write) ---------------------------------------------
# The `memory` store is injected by the agent at dispatch time (**kwargs).
@registry.tool({
    "name": "remember",
    "description": "Save a durable fact about the user to long-term memory.",
    "parameters": {
        "type": "object",
        "properties": {"note": {"type": "string"}},
        "required": ["note"],
    },
}, emoji="🧠")
def remember(args, *, memory=None, **_):
    if memory is None:
        return {"error": "no memory store bound"}
    memory.remember(args["note"])
    return "saved to memory"
