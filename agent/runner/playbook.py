"""Site playbook: parse `prompts/steps.md` once and pick the sections for the current page — docs/ARCHITECTURE §9.4.

Selection is code (URL path + `has` text on the page + plan intent), never the model. Unknown pages get the
table of contents; the model can then call `read_playbook(section)`.
"""

from __future__ import annotations

import functools
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from agent.schemas import Observation

_FILE = Path(__file__).parents[1] / "prompts" / "steps.md"
_HEADER = re.compile(r"^## (.+)$", re.M)


@dataclass(frozen=True)
class Section:
    name: str
    paths: tuple[str, ...]
    has: tuple[str, ...]
    intents: tuple[str, ...]
    body: str
    leaves: tuple[str, ...] = ()  # element names that take you to another page (a queue stops after them)

    def matches(self, obs: Observation, intent: str) -> bool:
        if intent not in self.intents:
            return False
        path = urlparse(obs.url).path or "/"
        if "*" not in self.paths and path not in self.paths:
            return False
        page = " ".join([obs.title, obs.text, *(e.name for e in obs.elements)]).lower()
        return all(h.lower() in page for h in self.has)


@functools.cache
def sections() -> tuple[Section, ...]:
    text = _FILE.read_text(encoding="utf-8")
    parts = _HEADER.split(text)[1:]
    out = []
    for name, chunk in zip(parts[::2], parts[1::2], strict=True):
        meta: dict[str, tuple[str, ...]] = {"path": ("*",), "has": (), "intents": (), "leaves": ()}
        body = []
        for line in chunk.strip().splitlines():
            key, _, value = line.partition(":")
            if key in meta and not body:
                meta[key] = tuple(v.strip() for v in value.split(",") if v.strip())
            elif line.strip() or body:
                body.append(line)
        out.append(Section(name.strip(), meta["path"], meta["has"], meta["intents"], "\n".join(body).strip(),
                           meta["leaves"]))
    return tuple(out)


def by_name(name: str) -> Section | None:
    return next((s for s in sections() if s.name == name.strip().lower()), None)


def select(obs: Observation, intent: str) -> list[Section]:
    return [s for s in sections() if s.matches(obs, intent)]


def contents(intent: str) -> str:
    names = ", ".join(s.name for s in sections() if intent in s.intents)
    return f"No playbook section matches this page. Sections: {names}. Call read_playbook(section) if one applies."


def render(chosen: list[Section]) -> str:
    return "\n\n".join(f"### {s.name}\n{s.body}" for s in chosen)


def leaves_page(obs: Observation, intent: str, element_name: str) -> bool:
    """True when the playbook says clicking this element takes you to another page (a queue stops there)."""
    name = element_name.lower()
    return any(name.startswith(leave.lower()) for s in select(obs, intent) for leave in s.leaves)
