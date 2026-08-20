"""CLI / demo entry point for MiniHermes.

    python -m minihermes.cli --demo            # scripted offline walkthrough
    python -m minihermes.cli                   # interactive REPL (mock provider)
    python -m minihermes.cli --live --model gpt-4o-mini   # real OpenAI-compat

Mirrors the session-start flow of cli.py: build stores + provider, construct
the Agent, then feed it user messages one turn at a time.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from . import tools  # noqa: F401  (registers builtin tools on import)
from .agent import Agent
from .providers import MockProvider, OpenAICompatProvider
from .registry import registry
from .memory import MemoryStore
from .skills import SkillStore


def build_agent(profile_dir: Path, provider) -> Agent:
    workspace = profile_dir / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    return Agent(
        provider=provider,
        registry=registry,
        skills=SkillStore(profile_dir / "skills"),
        memory=MemoryStore(profile_dir / "memories" / "MEMORY.md"),
        workspace=workspace,
    )


def _print_state(agent: Agent) -> None:
    print("\n--- learned skills ---")
    for s in agent.skills.load_all():
        print(f"  • {s.name} [{s.source}]: {s.description}")
    print("--- memory ---")
    for c in agent.memory.chunks():
        print(f"  • {c}")
    print()


def demo(profile_dir: Path) -> None:
    # fresh profile so the demo is reproducible
    if profile_dir.exists():
        shutil.rmtree(profile_dir)
    agent = build_agent(profile_dir, MockProvider())

    script = [
        "My name is Ada and I prefer concise answers.",
        "Please compute 6 * 7 + 8.",
        "Write to a file: remember the meeting is at 3pm.",
        "What is 100 / 4?",
    ]
    for i, msg in enumerate(script, 1):
        print(f"\n=== turn {i} ===")
        print(f"user: {msg}")
        reply = agent.run_turn(msg)
        print(f"assistant: {reply}")

    _print_state(agent)
    print("Second session recall check (memory persists on disk):")
    agent2 = build_agent(profile_dir, MockProvider())
    print("  prefetch for 'what did I prefer?':")
    print("   ", agent2.memory.prefetch("what did I prefer") or "(nothing)")


def repl(agent: Agent) -> None:
    print("MiniHermes REPL — type a message, /state to inspect, /quit to exit.")
    while True:
        try:
            line = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not line:
            continue
        if line in ("/quit", "/exit"):
            break
        if line == "/state":
            _print_state(agent)
            continue
        print("hermes>", agent.run_turn(line))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="minihermes")
    ap.add_argument("--demo", action="store_true", help="run the scripted offline walkthrough")
    ap.add_argument("--live", action="store_true", help="use a real OpenAI-compatible provider")
    ap.add_argument("--model", default="gpt-4o-mini")
    ap.add_argument("--base-url", default=None)
    ap.add_argument("--profile", default=str(Path.home() / ".minihermes"))
    args = ap.parse_args(argv)

    profile_dir = Path(args.profile)

    if args.demo:
        demo(profile_dir)
        return 0

    provider = (
        OpenAICompatProvider(args.model, base_url=args.base_url)
        if args.live else MockProvider()
    )
    agent = build_agent(profile_dir, provider)
    repl(agent)
    return 0


if __name__ == "__main__":
    sys.exit(main())
