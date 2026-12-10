"""The runner's step brief, rebuilt every step from state — docs/ARCHITECTURE §9.5.

One system message (fixed, cached) and one user message: plan, what the user told us, the playbook rules for this
page, the recent actions and the live page. Nothing accumulates, so the prompt stays the same size.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlparse

from langchain_core.messages import BaseMessage

from agent.browser.render import render_observation
from agent.llm import load_prompt
from agent.runner import playbook
from agent.schemas import ActionRecord, MemoryItem, Observation, RunRequest
from agent.settings import Config
from agent.utils.untrusted import wrap_safe

HISTORY = 15  # recent actions shown; older ones are counted, not listed


def build_brief(run: RunRequest, page: Observation, actions: list[ActionRecord], memory: list[MemoryItem],
                config: Config) -> list[BaseMessage]:
    cap = config.max_message_chars
    return load_prompt("runner").format_messages(
        store_name=run.request.store.name,
        max_steps=run.request.limits.max_runner_steps,
        max_actions=config.max_actions_per_step,
        plan_json=wrap_safe(json.dumps(run.plan.model_dump(mode="json"), sort_keys=True), max_chars=cap),
        memory=wrap_safe("\n".join(f"- {m.text}" for m in memory) or "(nothing yet)", max_chars=cap),
        rules=rules_for(page, run.plan.intent),
        history=wrap_safe(history(actions), max_chars=config.max_observation_chars),
        step=len(actions) + 1,
        observation=render_observation(page, max_chars=config.max_observation_chars),
    )


def rules_for(page: Observation, intent: str) -> str:
    chosen = playbook.select(page, intent)
    text = playbook.render(chosen)
    if all(s.name == "always" for s in chosen):
        text += "\n\n" + playbook.contents(intent)
    return text


def history(actions: list[ActionRecord]) -> str:
    if not actions:
        return "(none yet)"
    shown = actions[-HISTORY:]
    lines = [f"({len(actions) - len(shown)} earlier steps omitted)"] if len(actions) > len(shown) else []
    lines += [f"{a.n}. {a.tool} {a.target} → {a.result}".replace("  ", " ") for a in shown]
    return "\n".join(lines)


def target(tool: str, args: dict[str, Any], page: Observation) -> str:
    """How a step is named in history: the element's role, name and card, not its id."""
    label = ""
    if "element_id" in args:
        el = next((e for e in page.elements if e.id == args["element_id"]), None)
        if el is None:
            label = f"[{args['element_id']}] (not on the page)"
        else:
            label = f'{el.role} "{el.name}"' + (f" ({el.context[:60]})" if el.context else "")
    extras = {k: v for k, v in args.items() if k != "element_id"}
    return " ".join([label, *(f"{k}={v!r}" for k, v in extras.items())]).strip()


def outcome(before: Observation, after: Observation, error: str | None, note: str = "") -> str:
    """What changed, seen by code: URL, new element names (e.g. a cart count), new error lines."""
    if error:
        return f"failed: {error}"
    parts = [note] if note else []
    if path(after.url) != path(before.url):
        parts.append(f"now at {path(after.url)}")
    else:
        old = {e.name for e in before.elements}
        new = [e.name for e in after.elements if e.name not in old][:3]
        parts.append(f"same page; now shows {', '.join(new)}" if new else
                     ("same page, content changed" if after.text != before.text else "no visible change"))
    parts += [f"page says: {e}" for e in after.errors if e not in before.errors]
    return "; ".join(parts)


def path(url: str) -> str:
    parsed = urlparse(url)
    return parsed.path + (f"?{parsed.query}" if parsed.query else "")
