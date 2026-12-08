"""planner node: chat message → PlanUpdate (one structured call) → RunRequest — ARCHITECTURE §4.1, §5."""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime

from agent.context import RunContext
from agent.contract import new_run_request, resolve_store_name
from agent.schemas import PlanUpdate
from agent.llm import load_prompt
from agent.state import RunState
from agent.utils.untrusted import wrap_safe


def planner(state: RunState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    ctx = runtime.context
    message = state.get("message") or ""

    if not message.strip():
        update = PlanUpdate(reasoning="Empty message; nothing to plan.", intent="question")
        provider = None
    else:
        prompt = load_prompt("planner").format_messages(
            store_name=resolve_store_name(ctx.shop_url, ctx.config),
            message=wrap_safe(message, max_chars=ctx.config.max_message_chars),
        )
        chain = ctx.models.structured("reasoning", PlanUpdate)
        update = chain.invoke(prompt, config={"run_name": "planner.llm", "tags": ["planner"]})
        provider = chain.last_provider

    run = new_run_request(update, ctx.chat.profile, ctx.shop_url, message, config=ctx.config, run_id=ctx.run_id)
    return {
        "run": run.model_dump(),
        "decision_trail": [{"node": "planner", "decision": update.intent, "reasoning": update.reasoning,
                            "provider": provider}],
    }
