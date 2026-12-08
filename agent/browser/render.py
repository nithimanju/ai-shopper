"""Observation → prompt text (`[id] role "name" (context)` lines), escaped as untrusted page data."""

from __future__ import annotations

from agent.schemas import Observation
from agent.utils.untrusted import wrap_safe


def render_observation(obs: Observation, *, max_chars: int) -> str:
    lines = [f"URL: {obs.url}"]
    if obs.title:
        lines.append(f"Title: {obs.title}")
    lines += [f"Error: {error}" for error in obs.errors]
    if obs.text:
        lines += ["Text:", obs.text]
    lines.append("Elements:")
    for el in obs.elements:
        context = f" ({el.context})" if el.context else ""
        lines.append(f'[{el.id}] {el.role} "{el.name}"{context}')
    if not obs.elements:
        lines.append("(none)")
    return wrap_safe("\n".join(lines), max_chars=max_chars)
