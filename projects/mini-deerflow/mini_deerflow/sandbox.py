"""Sandbox abstraction — the isolated execution surface for tools.

Mirrors deerflow.sandbox.sandbox.Sandbox (abstract interface) and
deerflow.sandbox.local.LocalSandbox (concrete provider). Every filesystem /
command tool goes through this interface, so a thread can be pointed at a local
dir today or a remote/e2b/k8s sandbox tomorrow without touching tool code.

The load-bearing invariants copied from DeerFlow:
  * a virtual path prefix (`/workspace`) is mapped onto a real host dir, and
  * path traversal outside the mapped root is rejected (fail-closed).
"""

from __future__ import annotations

import subprocess
from abc import ABC, abstractmethod
from pathlib import Path

VIRTUAL_PREFIX = "/workspace"


class SandboxError(Exception):
    pass


class Sandbox(ABC):
    """Abstract execution environment. Tools depend on THIS, not on any
    concrete provider — the same dependency-inversion DeerFlow uses to swap
    local/remote backends."""

    def __init__(self, id: str) -> None:
        self._id = id

    @property
    def id(self) -> str:
        return self._id

    @abstractmethod
    def execute_command(self, command: str, timeout: float | None = None) -> str: ...

    @abstractmethod
    def read_file(self, path: str) -> str: ...

    @abstractmethod
    def write_file(self, path: str, content: str, append: bool = False) -> None: ...

    @abstractmethod
    def list_dir(self, path: str = VIRTUAL_PREFIX) -> list[str]: ...


class LocalSandbox(Sandbox):
    """Maps a virtual `/workspace` prefix onto a real host directory."""

    DEFAULT_TIMEOUT = 30

    def __init__(self, id: str, root: Path) -> None:
        super().__init__(id)
        self._root = root.resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    def _resolve(self, path: str) -> Path:
        """Translate a virtual path to a real one and forbid escaping root."""
        if path.startswith(VIRTUAL_PREFIX):
            rel = path[len(VIRTUAL_PREFIX):].lstrip("/")
        else:
            rel = path.lstrip("/")
        real = (self._root / rel).resolve()
        # Fail-closed traversal guard: the resolved path must stay under root.
        if real != self._root and self._root not in real.parents:
            raise SandboxError(f"path traversal blocked: {path!r} escapes {VIRTUAL_PREFIX}")
        return real

    def execute_command(self, command: str, timeout: float | None = None) -> str:
        try:
            proc = subprocess.run(
                command,
                shell=True,
                cwd=self._root,
                capture_output=True,
                text=True,
                timeout=timeout or self.DEFAULT_TIMEOUT,
            )
        except subprocess.TimeoutExpired:
            return f"[command timed out after {timeout or self.DEFAULT_TIMEOUT}s]"
        out = proc.stdout + proc.stderr
        return out.strip() or "[no output]"

    def read_file(self, path: str) -> str:
        real = self._resolve(path)
        if not real.is_file():
            raise SandboxError(f"file not found: {path}")
        return real.read_text()

    def write_file(self, path: str, content: str, append: bool = False) -> None:
        real = self._resolve(path)
        real.parent.mkdir(parents=True, exist_ok=True)
        with real.open("a" if append else "w") as fh:
            fh.write(content)

    def list_dir(self, path: str = VIRTUAL_PREFIX) -> list[str]:
        real = self._resolve(path)
        if not real.exists():
            return []
        return sorted(p.name + ("/" if p.is_dir() else "") for p in real.iterdir())
