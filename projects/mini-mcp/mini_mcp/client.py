"""Client (host side) — spawn a server over stdio, then speak JSON-RPC.

The host launches an MCP server as a subprocess and talks to it purely through
its stdin/stdout using newline-delimited JSON. This class:

  1. spawns `command` (e.g. ["python3", "-m", "mini_mcp.example_server"]),
  2. does the `initialize` handshake (capability + version negotiation),
  3. offers thin wrappers for each primitive method.

Every call is request/response with a monotonically increasing id, matching
JSON-RPC's correlation model. An optional `on_frame` callback lets callers
observe the raw frames in both directions — the demo uses it to print the wire.

cf. real MCP: `mcp/client/stdio` launches the subprocess and wires anyio
streams; `ClientSession` (mcp/client/session.py) exposes initialize/list_tools/
call_tool/... over those streams. Same responsibilities, blocking + tiny.
"""

from __future__ import annotations

import subprocess
import sys
from typing import Any, Callable, Optional

from .protocol import PROTOCOL_VERSION, make_request, read_frame, write_frame


class ClientError(Exception):
    """Raised when the server returns a JSON-RPC error response."""


class Client:
    def __init__(
        self,
        command: list,
        client_name: str = "mini-mcp-host",
        on_frame: Optional[Callable[[str, dict], None]] = None,
    ):
        self.command = command
        self.client_name = client_name
        # on_frame(direction, msg): direction is "->server" or "<-server".
        self.on_frame = on_frame or (lambda direction, msg: None)
        self._proc: Optional[subprocess.Popen] = None
        self._next_id = 0
        self.server_capabilities: dict = {}
        self.server_info: dict = {}

    # ---- lifecycle -----------------------------------------------------------

    def start(self) -> None:
        # text=True gives us str pipes; bufsize=1 = line-buffered so frames flush
        # promptly. stderr is passed through to our stderr (server logs there).
        self._proc = subprocess.Popen(
            self.command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=sys.stderr,
            text=True,
            bufsize=1,
        )

    def close(self) -> None:
        if self._proc is None:
            return
        # Closing stdin sends EOF; the server's serve loop then exits.
        if self._proc.stdin:
            self._proc.stdin.close()
        try:
            self._proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self._proc.kill()
        self._proc = None

    def __enter__(self) -> "Client":
        self.start()
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ---- the one primitive: a correlated request/response --------------------

    def _call(self, method: str, params: Optional[dict] = None) -> Any:
        assert self._proc and self._proc.stdin and self._proc.stdout
        self._next_id += 1
        req = make_request(self._next_id, method, params)
        self.on_frame("->server", req)
        write_frame(self._proc.stdin, req)

        resp = read_frame(self._proc.stdout)
        if resp is None:
            raise ClientError(f"server closed the stream during {method!r}")
        self.on_frame("<-server", resp)
        if "error" in resp:
            err = resp["error"]
            raise ClientError(f"[{err.get('code')}] {err.get('message')}")
        return resp.get("result")

    # ---- MCP method wrappers -------------------------------------------------

    def initialize(self) -> dict:
        """Handshake + capability negotiation. Stores what the server supports."""
        result = self._call("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},  # a real host would advertise sampling/roots here
            "clientInfo": {"name": self.client_name, "version": "0.1.0"},
        })
        self.server_capabilities = result.get("capabilities", {})
        self.server_info = result.get("serverInfo", {})
        return result

    def list_tools(self) -> list:
        return self._call("tools/list").get("tools", [])

    def call_tool(self, name: str, arguments: Optional[dict] = None) -> dict:
        return self._call("tools/call", {"name": name, "arguments": arguments or {}})

    def list_resources(self) -> list:
        return self._call("resources/list").get("resources", [])

    def read_resource(self, uri: str) -> dict:
        return self._call("resources/read", {"uri": uri})

    def list_prompts(self) -> list:
        return self._call("prompts/list").get("prompts", [])

    def get_prompt(self, name: str, arguments: Optional[dict] = None) -> dict:
        return self._call("prompts/get", {"name": name, "arguments": arguments or {}})
