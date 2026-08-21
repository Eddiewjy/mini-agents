"""example_server.py — a demo MCP server exposing all three primitives.

Run directly, it becomes a stdio JSON-RPC server (this is what the client
subprocess-spawns). It registers:

  tools     : `add` (add two numbers), `echo` (repeat text)
  resources : `mem://notes` (a small in-memory text document)
  prompts   : `summarize` (a user-selectable template with an argument)

Everything is deterministic and offline — no LLM, no network.
"""

from __future__ import annotations

from .server import Server

# An in-memory "document" a resource will expose. In real servers this might be
# a file, a DB row, or an API response — anything the *app* decides to surface.
_NOTES = "meeting notes:\n- ship mini-mcp\n- keep it under 600 lines\n- offline demo"


def build_server() -> Server:
    server = Server(name="mini-mcp-example", version="0.1.0")

    # --- tools (model-controlled: the LLM decides to call these) --------------
    server.add_tool(
        name="add",
        description="Add two numbers and return the sum.",
        input_schema={
            "type": "object",
            "properties": {
                "a": {"type": "number"},
                "b": {"type": "number"},
            },
            "required": ["a", "b"],
        },
        handler=lambda args: args["a"] + args["b"],
    )
    server.add_tool(
        name="echo",
        description="Echo the given text back, optionally shouting.",
        input_schema={
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "shout": {"type": "boolean"},
            },
            "required": ["text"],
        },
        handler=lambda args: (args["text"].upper() if args.get("shout") else args["text"]),
    )

    # --- resources (app-controlled: readable data addressed by URI) -----------
    server.add_resource(
        uri="mem://notes",
        name="notes",
        description="A small in-memory notes document.",
        reader=lambda: _NOTES,
        mime_type="text/plain",
    )

    # --- prompts (user-controlled: selectable, parameterized templates) -------
    def summarize_renderer(args: dict) -> list:
        topic = args.get("topic", "the notes")
        # A prompt returns chat messages the host would feed to the model.
        return [
            {
                "role": "user",
                "content": {
                    "type": "text",
                    "text": f"Please summarize {topic} in one sentence.",
                },
            }
        ]

    server.add_prompt(
        name="summarize",
        description="Summarize a topic in a single sentence.",
        arguments=[
            {"name": "topic", "description": "What to summarize", "required": False}
        ],
        renderer=summarize_renderer,
    )

    return server


if __name__ == "__main__":
    # Become a stdio JSON-RPC server: read requests on stdin, reply on stdout.
    build_server().serve()
