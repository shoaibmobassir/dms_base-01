"""Shipped Assistant procedure, selected from the authorized turn's task."""
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

import yaml


@dataclass(frozen=True)
class Skill:
    id: str
    title: str
    version: int
    digest: str
    instructions: str


_PACKAGES = (
    "draft-from-precedent", "targeted-edit", "contract-review", "evidence-research",
)
_BY_DELIVERABLE = {"document": "draft-from-precedent", "edits": "targeted-edit"}
_BY_MODE = {"review": "contract-review", "research": "evidence-research"}


@lru_cache(maxsize=len(_PACKAGES))
def load_skill(skill_id: str) -> Skill:
    if skill_id not in _PACKAGES:
        raise KeyError(skill_id)
    raw = (Path(__file__).parent / skill_id / "SKILL.md").read_bytes()
    opening, header, body = raw.decode("utf-8").split("---\n", 2)
    metadata = yaml.safe_load(header)
    if (opening or metadata["name"] != skill_id or type(metadata["version"]) is not int
            or metadata["version"] < 1 or not body.strip()):
        raise ValueError(f"Invalid skill package: {skill_id}")
    return Skill(skill_id, metadata["title"], metadata["version"], sha256(raw).hexdigest(), body.strip())


def select_skill(mode: str | None, deliverable: str | None) -> Skill | None:
    selected = _BY_DELIVERABLE.get(deliverable) or _BY_MODE.get(mode)
    return load_skill(selected) if selected else None
