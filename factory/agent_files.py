"""Loads an agent from its files under factory/agents/<name>/.

An agent is three things this lab owns, kept as plain files so that the loop underneath can be swapped:
  instructions.md   who the agent is and how it works
  skills/*/SKILL.md how-to files, each with a name and a one-line description on top
  agent.json        the tools it may use (by this lab's own names), its budget, the files it must write
  task.md           the first message, with {placeholders} that the stage code fills in

An agent may also use how-to files of another agent, named in agent.json as "shared_skills" ("agent/skill").
They are read from that agent's folder, so there is one copy of each how-to file. The fingerprint of an
agent covers the shared files too: it changes when any file the agent runs with changes.

Nothing in this file knows about any loop.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

AGENTS = Path(__file__).resolve().parent / "agents"
KNOWN_TOOLS = ("read_file", "write_file", "edit_file")


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    content: str


@dataclass(frozen=True)
class AgentFiles:
    name: str
    purpose: str
    instructions: str
    task_template: str
    skills: tuple[Skill, ...]
    tools: tuple[str, ...]
    outputs: tuple[str, ...]
    max_model_calls: int
    max_total_tokens: int
    repair_turns: int
    fingerprint: str                # changes whenever any of the agent's files changes

    def task(self, **values: str) -> str:
        text = self.task_template
        for key, value in values.items():
            text = text.replace("{" + key + "}", value)
        return text


def _read_skill(path: Path) -> Skill:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        raise ValueError(f"{path}: a skill file starts with a block holding name and description")
    head, _, body = text[4:].partition("\n---\n")
    fields = {}
    for line in head.splitlines():
        key, sep, value = line.partition(":")
        if sep:
            fields[key.strip()] = value.strip()
    if not fields.get("name") or not fields.get("description"):
        raise ValueError(f"{path}: name and description are both needed")
    if fields["name"] != path.parent.name:
        raise ValueError(f"{path}: the name inside must match the folder name")
    return Skill(fields["name"], fields["description"], body.strip() + "\n")


def load_agent(name: str, root: Path = AGENTS) -> AgentFiles:
    folder = root / name
    spec = json.loads((folder / "agent.json").read_text(encoding="utf-8"))
    unknown = [t for t in spec["tools"] if t not in KNOWN_TOOLS]
    if unknown:
        raise ValueError(f"agent {name}: unknown tool name(s) {unknown}")
    budget = spec["budget"]
    if not budget.get("max_model_calls") or not budget.get("max_total_tokens"):
        raise ValueError(f"agent {name}: every agent needs a budget on model calls and on tokens")
    own = [_read_skill(p) for p in sorted((folder / "skills").glob("*/SKILL.md"))]
    shared_paths = []
    for ref in spec.get("shared_skills", []):
        other, _, skill = str(ref).partition("/")
        path = root / other / "skills" / skill / "SKILL.md"
        if not other or not skill or "/" in skill or ".." in ref or other == name or not path.is_file():
            raise ValueError(f"agent {name}: shared skill {ref!r} not found")
        shared_paths.append(path)
    shared = [_read_skill(p) for p in shared_paths]
    names = [s.name for s in own + shared]
    if len(set(names)) != len(names):
        raise ValueError(f"agent {name}: two skills share a name")
    skills = tuple(sorted(own + shared, key=lambda s: s.name))
    digest = hashlib.sha256()
    # Files a file browser leaves behind (their names start with a dot) are not part of an agent.
    for path in sorted(p for p in folder.rglob("*") if p.is_file() and not p.name.startswith(".")):
        digest.update(str(path.relative_to(folder)).encode())
        digest.update(path.read_bytes())
    for path in shared_paths:
        digest.update(str(path.relative_to(root)).encode())
        digest.update(path.read_bytes())
    return AgentFiles(
        name=spec["name"], purpose=spec["purpose"],
        instructions=(folder / "instructions.md").read_text(encoding="utf-8"),
        task_template=(folder / "task.md").read_text(encoding="utf-8"),
        skills=skills, tools=tuple(spec["tools"]), outputs=tuple(spec["outputs"]),
        max_model_calls=int(budget["max_model_calls"]), max_total_tokens=int(budget["max_total_tokens"]),
        repair_turns=int(spec.get("repair_turns", 0)), fingerprint=digest.hexdigest()[:16],
    )
