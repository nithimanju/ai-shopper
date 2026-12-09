"""runner node: one tool call, chosen from a fresh step brief — docs/ARCHITECTURE §9."""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime

from agent.graph.context import RunContext
from agent.graph.state import RunState
from agent.runner.brief import build_brief
from agent.schemas import ActionRecord, MemoryItem, RunRequest
from agent.tools import tools_for


def runner(state: RunState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    ctx = runtime.context
    run = RunRequest.model_validate(state["run"])
    brief = build_brief(run, ctx.browser.observe(),
                        [ActionRecord.model_validate(a) for a in state.get("actions") or []],
                        [MemoryItem.model_validate(m) for m in state.get("memory") or []], ctx.config)
    reply = ctx.models.navigator(tools_for(run.plan.intent)).invoke(
        brief, config={"run_name": "runner.llm", "tags": ["runner"]})
    calls = reply.tool_calls or []
    first = calls[0] if calls else {}
    return {"call": {"name": first.get("name"), "args": first.get("args") or {}, "extra": len(calls[1:])}}
