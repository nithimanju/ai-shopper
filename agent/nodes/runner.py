"""runner node: one tool-calling turn of the browser worker — docs/ARCHITECTURE §9."""

from __future__ import annotations

import json
from typing import Any

from langgraph.runtime import Runtime

from agent.browser.render import render_observation
from agent.context import RunContext
from agent.llm import load_prompt
from agent.schemas import RunRequest
from agent.state import RunState
from agent.tools import tools_for
from agent.utils.untrusted import wrap_safe


def runner(state: RunState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    ctx = runtime.context
    run = RunRequest.model_validate(state["run"])
    history = list(state.get("messages") or [])
    new: list[Any] = []
    if not history:  # first turn: system prompt + plan + first observation
        plan_json = json.dumps(run.plan.model_dump(mode="json"), sort_keys=True)
        new = load_prompt("runner").format_messages(
            store_name=run.request.store.name,
            max_steps=run.request.limits.max_runner_steps,
            plan_json=wrap_safe(plan_json, max_chars=ctx.config.max_message_chars),
            observation=render_observation(ctx.browser.observe(), max_chars=ctx.config.max_observation_chars),
        )
    chain = ctx.models.navigator(tools_for(run.plan.intent))
    reply = chain.invoke([*history, *new], config={"run_name": "runner.llm", "tags": ["runner"]})
    return {"messages": [*new, reply]}
