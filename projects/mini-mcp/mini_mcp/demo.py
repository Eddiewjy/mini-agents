"""demo.py — a real end-to-end MCP round trip over stdio.

Spawns the example server as a subprocess, does the initialize handshake with
capability negotiation, then exercises all three primitives — printing every
raw JSON-RPC frame in both directions so the wire protocol is visible.

    python3 -m mini_mcp.demo

No network, no API key, deterministic. Exits 0 on success.
"""

from __future__ import annotations

import json
import sys

from .client import Client


def _print_frame(direction: str, msg: dict) -> None:
    # "->server" = a request we sent; "<-server" = a response we got back.
    arrow = "\033[36m->\033[0m" if direction == "->server" else "\033[32m<-\033[0m"
    label = "client -> server" if direction == "->server" else "server -> client"
    print(f"  {arrow} [{label}] {json.dumps(msg, ensure_ascii=False)}")


def _section(title: str) -> None:
    print(f"\n\033[1m{title}\033[0m")


def main() -> int:
    command = [sys.executable, "-m", "mini_mcp.example_server"]
    print("mini-mcp demo — JSON-RPC 2.0 over stdio (newline-delimited JSON)")
    print(f"spawning server: {' '.join(command)}")

    with Client(command, on_frame=_print_frame) as client:
        # 1) initialize: handshake + capability/version negotiation
        _section("1) initialize (handshake + capability negotiation)")
        init = client.initialize()
        print(f"     negotiated: {json.dumps(init.get('_negotiated'), ensure_ascii=False)}")
        print(f"     server: {init.get('serverInfo')}")
        print(f"     server capabilities: {json.dumps(client.server_capabilities, ensure_ascii=False)}")

        # 2) tools: list, then call (model-controlled primitive)
        _section("2) tools/list + tools/call (model-controlled)")
        tools = client.list_tools()
        print(f"     tools available: {[t['name'] for t in tools]}")
        call = client.call_tool("add", {"a": 2, "b": 40})
        print(f"     add(2, 40) -> {call['content'][0]['text']}  (isError={call['isError']})")

        # 3) resources: list, then read (app-controlled primitive)
        _section("3) resources/list + resources/read (app-controlled)")
        resources = client.list_resources()
        print(f"     resources available: {[r['uri'] for r in resources]}")
        read = client.read_resource("mem://notes")
        preview = read["contents"][0]["text"].splitlines()[0]
        print(f"     read mem://notes -> first line: {preview!r}")

        # 4) prompts: list, then get (user-controlled primitive)
        _section("4) prompts/list + prompts/get (user-controlled)")
        prompts = client.list_prompts()
        print(f"     prompts available: {[p['name'] for p in prompts]}")
        got = client.get_prompt("summarize", {"topic": "the meeting notes"})
        rendered = got["messages"][0]["content"]["text"]
        print(f"     summarize -> {rendered!r}")

        # 5) error path: an unknown tool yields a JSON-RPC error response
        _section("5) error handling (unknown tool -> JSON-RPC error)")
        try:
            client.call_tool("does_not_exist", {})
        except Exception as e:
            print(f"     caught expected error: {e}")

    print("\n\033[1mOK\033[0m — full stdio round trip completed, server subprocess closed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
