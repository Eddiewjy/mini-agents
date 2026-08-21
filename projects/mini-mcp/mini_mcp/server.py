"""Server — register the three primitives, then serve JSON-RPC on stdio.

An MCP server exposes three kinds of primitives, differing by *who* is in
control (this "control" axis is the conceptual heart of MCP):

  - tools     : model-controlled. Callable functions the LLM may invoke.
                methods: tools/list, tools/call
  - resources : app-controlled. Readable data addressed by URI.
                methods: resources/list, resources/read
  - prompts   : user-controlled. Parameterized message templates a user picks.
                methods: prompts/list, prompts/get

The server also answers `initialize`, echoing its capabilities and the agreed
protocol version (capability negotiation). The serve loop is dead simple:
read a JSON-RPC request frame from stdin, dispatch to a method handler, write a
response frame to stdout. Requests are handled one at a time, in order.

cf. real MCP: `mcp/server/lowlevel/server.py` routes methods to handlers and
builds ServerCapabilities; the decorators (@server.list_tools, @server.call_tool,
...) are the same register-then-dispatch pattern, minus async + pydantic.
"""

from __future__ import annotations

import sys
import traceback
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, TextIO

from .protocol import (
    INTERNAL_ERROR,
    INVALID_PARAMS,
    METHOD_NOT_FOUND,
    PROTOCOL_VERSION,
    JsonRpcError,
    error_response,
    read_frame,
    result_response,
    write_frame,
)


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict                       # JSON-Schema for arguments
    handler: Callable[[dict], Any]           # (arguments) -> result payload

    def definition(self) -> dict:
        # cf. mcp.types.Tool — note the `inputSchema` camelCase on the wire.
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
        }


@dataclass
class Resource:
    uri: str
    name: str
    description: str
    mime_type: str
    reader: Callable[[], str]                 # () -> text contents

    def definition(self) -> dict:
        return {
            "uri": self.uri,
            "name": self.name,
            "description": self.description,
            "mimeType": self.mime_type,
        }


@dataclass
class Prompt:
    name: str
    description: str
    arguments: list                           # [{name, description, required}]
    renderer: Callable[[dict], list]          # (arguments) -> list[message]

    def definition(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "arguments": self.arguments,
        }


class Server:
    """Register primitives, then `serve()` a JSON-RPC-over-stdio loop."""

    def __init__(self, name: str, version: str = "0.1.0"):
        self.name = name
        self.version = version
        self._tools: dict[str, Tool] = {}
        self._resources: dict[str, Resource] = {}
        self._prompts: dict[str, Prompt] = {}
        # Method table: name -> handler(params) -> result dict.
        self._methods: dict[str, Callable[[dict], Any]] = {
            "initialize": self._on_initialize,
            "tools/list": self._on_tools_list,
            "tools/call": self._on_tools_call,
            "resources/list": self._on_resources_list,
            "resources/read": self._on_resources_read,
            "prompts/list": self._on_prompts_list,
            "prompts/get": self._on_prompts_get,
        }

    # ---- registration API ----------------------------------------------------

    def add_tool(self, name, description, input_schema, handler) -> None:
        self._tools[name] = Tool(name, description, input_schema, handler)

    def add_resource(self, uri, name, description, reader, mime_type="text/plain") -> None:
        self._resources[uri] = Resource(uri, name, description, mime_type, reader)

    def add_prompt(self, name, description, arguments, renderer) -> None:
        self._prompts[name] = Prompt(name, description, arguments, renderer)

    def capabilities(self) -> dict:
        """Advertise which primitive groups this server supports.

        The presence of a key = "I can serve this". Real MCP nests sub-flags
        (listChanged, subscribe) we omit; the negotiation *shape* is the point.
        """
        caps: dict = {}
        if self._tools:
            caps["tools"] = {}
        if self._resources:
            caps["resources"] = {}
        if self._prompts:
            caps["prompts"] = {}
        return caps

    # ---- method handlers ------------------------------------------------------

    def _on_initialize(self, params: dict) -> dict:
        # Capability negotiation: we could branch on the client's requested
        # protocolVersion / clientInfo here. We echo our own and report caps.
        client_version = (params or {}).get("protocolVersion")
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": self.capabilities(),
            "serverInfo": {"name": self.name, "version": self.version},
            # Non-standard courtesy field so the demo can show negotiation:
            "_negotiated": {"clientRequested": client_version, "agreed": PROTOCOL_VERSION},
        }

    def _on_tools_list(self, params: dict) -> dict:
        return {"tools": [t.definition() for t in self._tools.values()]}

    def _on_tools_call(self, params: dict) -> dict:
        params = params or {}
        name = params.get("name")
        args = params.get("arguments", {}) or {}
        tool = self._tools.get(name)
        if tool is None:
            raise JsonRpcError(INVALID_PARAMS, f"unknown tool: {name!r}")
        try:
            payload = tool.handler(args)
        except JsonRpcError:
            raise
        except Exception as e:  # tool crash -> a result flagged isError, not a transport error
            return {
                "content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}],
                "isError": True,
            }
        # Tool results are a list of content blocks (cf. mcp.types.TextContent).
        return {"content": [{"type": "text", "text": str(payload)}], "isError": False}

    def _on_resources_list(self, params: dict) -> dict:
        return {"resources": [r.definition() for r in self._resources.values()]}

    def _on_resources_read(self, params: dict) -> dict:
        params = params or {}
        uri = params.get("uri")
        res = self._resources.get(uri)
        if res is None:
            raise JsonRpcError(INVALID_PARAMS, f"unknown resource: {uri!r}")
        text = res.reader()
        # A resource read returns one-or-more contents keyed by uri (cf. types).
        return {"contents": [{"uri": uri, "mimeType": res.mime_type, "text": text}]}

    def _on_prompts_list(self, params: dict) -> dict:
        return {"prompts": [p.definition() for p in self._prompts.values()]}

    def _on_prompts_get(self, params: dict) -> dict:
        params = params or {}
        name = params.get("name")
        args = params.get("arguments", {}) or {}
        prompt = self._prompts.get(name)
        if prompt is None:
            raise JsonRpcError(INVALID_PARAMS, f"unknown prompt: {name!r}")
        messages = prompt.renderer(args)
        return {"description": prompt.description, "messages": messages}

    # ---- the serve loop -------------------------------------------------------

    def serve(self, stdin: Optional[TextIO] = None, stdout: Optional[TextIO] = None) -> None:
        """Read JSON-RPC requests from stdin, write responses to stdout.

        One frame in -> dispatch -> one frame out. Loop until stdin hits EOF
        (client closed the pipe). All logging must go to *stderr* so it can't
        corrupt the stdout JSON-RPC channel.
        """
        rx = stdin if stdin is not None else sys.stdin
        tx = stdout if stdout is not None else sys.stdout
        while True:
            try:
                req = read_frame(rx)
            except Exception as e:  # malformed JSON on the wire
                write_frame(tx, error_response(None, INTERNAL_ERROR, f"parse error: {e}"))
                continue
            if req is None:
                break  # EOF -> shut down cleanly

            msg_id = req.get("id")
            method = req.get("method")
            params = req.get("params", {})
            handler = self._methods.get(method)
            if handler is None:
                write_frame(tx, error_response(msg_id, METHOD_NOT_FOUND, f"no such method: {method!r}"))
                continue
            try:
                result = handler(params)
                write_frame(tx, result_response(msg_id, result))
            except JsonRpcError as e:
                write_frame(tx, error_response(msg_id, e.code, e.message, e.data))
            except Exception as e:  # never let a handler crash the transport
                write_frame(tx, error_response(
                    msg_id, INTERNAL_ERROR,
                    f"{type(e).__name__}: {e}",
                    data=traceback.format_exc(limit=2),
                ))
