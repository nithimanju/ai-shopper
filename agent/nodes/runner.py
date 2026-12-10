"""runner node: the next action(s) for this page, chosen from a fresh step brief — docs/ARCHITECTURE §9, §9.6."""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime

from agent.graph.context import RunContext
from agent.graph.state import RunState
from agent.runner.brief import build_brief
from agent.schemas import ActionRecord, MemoryItem, Observation, RunRequest
from agent.tools import tools_for


def runner(state: RunState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    ctx = runtime.context
    run = RunRequest.model_validate(state["run"])
    page = ctx.browser.observe()
    brief = build_brief(run, page,
                        [ActionRecord.model_validate(a) for a in state.get("actions") or []],
                        [MemoryItem.model_validate(m) for m in state.get("memory") or []], ctx.config)
    reply = ctx.models.navigator(tools_for(run.plan.intent)).invoke(
        brief, config={"run_name": "runner.llm", "tags": ["runner"]})
    calls = reply.tool_calls or []
    limit = ctx.config.max_actions_per_step
    queued = [{"name": c.get("name"), "args": c.get("args") or {}, "target": _fingerprint(page, c.get("args") or {})}
              for c in calls[:limit]]
    return {"calls": queued, "dropped": len(calls) - len(queued)}


def _fingerprint(page: Observation, args: dict[str, Any]) -> dict[str, str] | None:
    """What the model clicked or typed into, as seen on its page: used to find the same element after a reload."""
    element = next((e for e in page.elements if e.id == args.get("element_id")), None)
    return {"role": element.role, "name": element.name, "context": element.context} if element else None
