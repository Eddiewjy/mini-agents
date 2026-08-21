"""JSON-RPC 2.0 framing + the stdio transport, distilled.

This is the whole "wire" of MCP. Two orthogonal pieces:

1. Message shapes — every MCP message is a JSON-RPC 2.0 object:
     request   {"jsonrpc":"2.0","id":<n>,"method":"tools/call","params":{...}}
     response  {"jsonrpc":"2.0","id":<n>,"result":{...}}
     error     {"jsonrpc":"2.0","id":<n>,"error":{"code":-32601,"message":...}}
   (Notifications — a request without `id` — are intentionally omitted here.)

2. Transport — MCP's `stdio` transport is *newline-delimited JSON*: each frame
   is one `json.dumps(msg)` + "\n". The client writes frames to the server's
   stdin and reads frames from its stdout. That's it — no HTTP, no SSE.

cf. real MCP: the JSON-RPC types live in `mcp/types.py`; the stdio framing is
`mcp/client/stdio` + `mcp/server/stdio` (both use "\n"-delimited JSON via
anyio streams). We collapse both onto blocking file objects.
"""

from __future__ import annotations

import json
from typing import Any, Optional, TextIO

# The negotiated protocol version. Real MCP uses date-stamped versions like
# "2024-11-05"; we mimic the *shape* (a string both sides must agree on).
PROTOCOL_VERSION = "mini-2024-11-05"

# A subset of the standard JSON-RPC error codes (cf. mcp/types.py).
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603


class JsonRpcError(Exception):
    """A JSON-RPC error a handler can raise; the server turns it into an error
    response frame. Carries the standard {code, message, data}."""

    def __init__(self, code: int, message: str, data: Any = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data

    def to_obj(self) -> dict:
        obj: dict = {"code": self.code, "message": self.message}
        if self.data is not None:
            obj["data"] = self.data
        return obj


# ---- message constructors (pure shape helpers) --------------------------------

def make_request(msg_id: int, method: str, params: Optional[dict] = None) -> dict:
    """Build a JSON-RPC 2.0 request object."""
    req: dict = {"jsonrpc": "2.0", "id": msg_id, "method": method}
    if params is not None:
        req["params"] = params
    return req


def result_response(msg_id: Any, result: Any) -> dict:
    """Build a success response object."""
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def error_response(msg_id: Any, code: int, message: str, data: Any = None) -> dict:
    """Build an error response object."""
    err: dict = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": msg_id, "error": err}


# ---- the stdio transport: one JSON object per line ----------------------------

def write_frame(stream: TextIO, msg: dict) -> None:
    """Serialize one JSON-RPC message and flush it as a single line.

    Flushing after *every* write is the rule that keeps stdio transports from
    deadlocking: the peer is blocked on readline() until the newline lands.
    """
    stream.write(json.dumps(msg, ensure_ascii=False) + "\n")
    stream.flush()


def read_frame(stream: TextIO) -> Optional[dict]:
    """Read one newline-delimited JSON frame. Returns None at EOF.

    Blank lines are skipped so the framing is forgiving of stray newlines.
    """
    while True:
        line = stream.readline()
        if line == "":  # EOF: peer closed the stream
            return None
        line = line.strip()
        if not line:
            continue
        return json.loads(line)
