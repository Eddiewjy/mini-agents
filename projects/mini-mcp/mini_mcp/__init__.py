"""mini-mcp — a tiny, zero-dependency replica of the Model Context Protocol.

MCP is a *protocol*, not a framework. Its load-bearing idea is a wire contract:
JSON-RPC 2.0 messages carried over a transport (here: newline-delimited JSON
over a subprocess's stdin/stdout — exactly the real "stdio transport"), an
`initialize` handshake that negotiates capabilities/version, and three server
primitives the host can enumerate and invoke:

- protocol.py       JSON-RPC 2.0 request/response/error framing + stdio reader/writer
- server.py         Server: register tools/resources/prompts, serve JSON-RPC on stdio
- client.py         Client: spawn a server subprocess, initialize, list/call primitives
- example_server.py a demo server (2 tools + 1 resource + 1 prompt)
- demo.py           real end-to-end stdio round trip, printing raw JSON-RPC frames

Run `python3 -m mini_mcp.demo` for an offline end-to-end walkthrough.
"""

from .protocol import (
    PROTOCOL_VERSION,
    JsonRpcError,
    error_response,
    make_request,
    result_response,
)
from .server import Server
from .client import Client

__all__ = [
    "PROTOCOL_VERSION",
    "JsonRpcError",
    "make_request",
    "result_response",
    "error_response",
    "Server",
    "Client",
]
