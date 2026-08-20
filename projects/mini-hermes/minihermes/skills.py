"""Skills — how-to knowledge as SKILL.md files with YAML frontmatter.

Mirrors hermes-agent's skill model (agent/skill_utils.py::parse_frontmatter,
agent/learning_graph.py::SkillNode) at MVP scale. Skills live on disk under a
skills root as `<name>/SKILL.md`; the loop indexes their frontmatter into the
system prompt's volatile tier, and the background review can create/patch them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Skill:
    name: str
    description: str
    body: str
    tags: list[str] = field(default_factory=list)
    source: str = "profile"     # "base" (bundled) | "profile" (learned)
    path: Path | None = None


def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Split a `---`-delimited YAML-ish frontmatter block from the body.

    Deliberately tiny: only `key: value` and `key: [a, b]` lines, enough for
    SKILL.md's name/description/tags. cf. agent/skill_utils.parse_frontmatter.
    """
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    raw, body = parts[1], parts[2]
    meta: dict = {}
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, _, val = line.partition(":")
        key, val = key.strip(), val.strip().strip('"')
        if val.startswith("[") and val.endswith("]"):
            meta[key] = [v.strip() for v in val[1:-1].split(",") if v.strip()]
        else:
            meta[key] = val
    return meta, body.strip()


def _serialize(skill: Skill) -> str:
    tags = "[" + ", ".join(skill.tags) + "]"
    return (
        f"---\n"
        f"name: {skill.name}\n"
        f'description: "{skill.description}"\n'
        f"tags: {tags}\n"
        f"source: {skill.source}\n"
        f"---\n\n"
        f"{skill.body.strip()}\n"
    )


class SkillStore:
    """Loads/saves SKILL.md files under a root directory."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def load_all(self) -> list[Skill]:
        skills: list[Skill] = []
        for md in sorted(self.root.glob("*/SKILL.md")):
            meta, body = parse_frontmatter(md.read_text(encoding="utf-8"))
            skills.append(Skill(
                name=meta.get("name", md.parent.name),
                description=meta.get("description", ""),
                body=body,
                tags=meta.get("tags", []) if isinstance(meta.get("tags"), list) else [],
                source=meta.get("source", "profile"),
                path=md,
            ))
        return skills

    def write(self, skill: Skill) -> Path:
        safe = re.sub(r"[^a-z0-9-]+", "-", skill.name.lower()).strip("-")
        d = self.root / safe
        d.mkdir(parents=True, exist_ok=True)
        p = d / "SKILL.md"
        skill.path = p
        p.write_text(_serialize(skill), encoding="utf-8")
        return p

    def index_prompt(self) -> str:
        """The one-line-per-skill index injected into the system prompt.

        cf. prompt_builder.build_skills_system_prompt (volatile tier).
        """
        skills = self.load_all()
        if not skills:
            return "No skills learned yet."
        lines = ["Available skills (invoke by name when relevant):"]
        for s in skills:
            tag = f" [{', '.join(s.tags)}]" if s.tags else ""
            mark = "*" if s.source == "profile" else " "
            lines.append(f"  {mark} {s.name}: {s.description}{tag}")
        lines.append("  (* = learned from experience this profile)")
        return "\n".join(lines)
