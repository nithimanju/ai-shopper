"""tool_exec node: run the runner's single tool call in this thread — docs/ARCHITECTURE §9.

Not LangGraph's ToolNode: that runs tools on worker threads, and sync Playwright is bound to its creating thread.
"""

from __future__ import annotations

import json
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.runtime import Runtime
from pydantic import ValidationError

from agent.browser.port import BrowserActionError
from agent.browser.render import render_observation
from agent.context import RunContext
from agent.schemas import Observation, RunnerReport, RunRequest
from agent.state import RunState
from agent.tools import SPECS, specs_for

NO_TOOL_CALL = "Reply with exactly one tool call from your tool list."
_STATUS_FOR_REPORT = {"answered": "answered", "unavailable": "unavailable", "at_summary": "at_summary",
                      "blocked": "blocked", "needs_signin": "browsing"}


def tool_exec(state: RunState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    ctx = runtime.context
    run = RunRequest.model_validate(state["run"])
    messages = state.get("messages") or []
    reply = messages[-1] if messages else None
    steps = sum(isinstance(m, AIMessage) for m in messages)

    calls = reply.tool_calls if isinstance(reply, AIMessage) else []
    if steps > run.request.limits.max_runner_steps:  # hard cap, whatever the model sent
        closing = [ToolMessage("Stopped: step limit.", tool_call_id=c["id"]) for c in calls]
        return _finish(run, "blocked", "Step limit reached.", closing)
    if not calls:
        return {"messages": [HumanMessage(NO_TOOL_CALL)]}

    call, extra = calls[0], calls[1:]
    out: list[Any] = [ToolMessage("Ignored: only one tool call per turn.", tool_call_id=c["id"]) for c in extra]
    spec = SPECS.get(call["name"])
    if spec is None or spec not in specs_for(run.plan.intent):
        return {"messages": [ToolMessage(f"Unknown tool {call['name']!r}. {NO_TOOL_CALL}", tool_call_id=call["id"]),
                             *out]}
    try:
        args = spec.args.model_validate(call["args"])
    except ValidationError as error:
        return {"messages": [ToolMessage(f"Invalid arguments: {error.errors(include_url=False)}",
                                         tool_call_id=call["id"]), *out]}

    if spec.report_kind:
        report = RunnerReport(
            kind=spec.report_kind, reasoning=args.reasoning,
            answer=getattr(args, "answer", None) or getattr(args, "reason", None),
            prices=[p.model_dump() for p in getattr(args, "prices", [])],
            unavailable_items=list(getattr(args, "items", [])),
        )
        return _finish(run, report.kind, report.reasoning, [ToolMessage("Report received.", tool_call_id=call["id"]), *out],
                       report)

    url = ctx.browser.observe().url
    signature = f"{spec.name}:{json.dumps(args.model_dump(exclude={'reasoning'}), sort_keys=True)}@{url}"
    recent = [*(state.get("runner_actions") or []), signature][-ctx.config.loop_repeat_limit:]
    if len(recent) == ctx.config.loop_repeat_limit and len(set(recent)) == 1:
        return _finish(run, "blocked", f"Same action repeated {len(recent)} times: {spec.name}.",
                       [ToolMessage("Stopped: repeated action.", tool_call_id=call["id"]), *out])

    error = None
    try:
        getattr(ctx.browser, spec.name)(**args.model_dump(exclude={"reasoning"}))
    except BrowserActionError as exc:
        error = str(exc)
    observation = ctx.browser.observe()
    if error:
        observation = Observation(**{**observation.model_dump(), "errors": [*observation.errors, error]})
    result = ToolMessage(render_observation(observation, max_chars=ctx.config.max_observation_chars),
                         tool_call_id=call["id"])
    if steps >= run.request.limits.max_runner_steps:
        return _finish(run, "blocked", "Step limit reached.", [result, *out], extra_state={"runner_actions": [signature]})
    return {"messages": [result, *out], "runner_actions": [signature]}


def _finish(run: RunRequest, kind: str, reasoning: str, messages: list[Any], report: RunnerReport | None = None,
            extra_state: dict[str, Any] | None = None) -> dict[str, Any]:
    report = report or RunnerReport(kind=kind, reasoning=reasoning, answer=reasoning if kind == "blocked" else None)
    updated = run.model_copy(update={"status": _STATUS_FOR_REPORT[report.kind]})
    return {
        **(extra_state or {}),
        "messages": messages,
        "run": updated.model_dump(),
        "runner_report": report.model_dump(),
        "decision_trail": [{"node": "runner", "decision": report.kind, "reasoning": report.reasoning,
                            "provider": None}],
    }
