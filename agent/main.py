"""Agent entry point. Keep `run`'s signature: the eval runner calls it. Flow: ARCHITECTURE §4, §8.1."""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.utils import tracing  # noqa: E402
from agent.context import RunContext  # noqa: E402
from agent.contract import idempotency_key, new_run_id, thread_id_for  # noqa: E402
from agent.schemas import RunRequest  # noqa: E402
from agent.graph import build_graph  # noqa: E402
from agent.llm import Models  # noqa: E402
from agent.settings import Config, get_settings  # noqa: E402

log = logging.getLogger(__name__)

APOLOGY = "Sorry, something went wrong on my side. Nothing was ordered or paid."


def run(message, chat, shop_url):
    """Handle one user message end to end."""
    return run_with(message, chat, shop_url)


def run_with(message: str, chat: Any, shop_url: str, *, config: Config | None = None,
             models: Models | None = None) -> dict[str, Any]:
    config = config or get_settings()
    tracing.disable_auto_tracing()
    run_id = new_run_id()
    thread_id = thread_id_for(idempotency_key(str(chat.profile["phone"]), shop_url, message or ""))
    trace_settings = tracing.settings_from_config(config)
    graph_config = graph_run_config(config, run_id=run_id, thread_id=thread_id)
    try:
        ctx = RunContext(chat=chat, browser=None, models=models or Models(config, run_id=run_id),
                         shop_url=shop_url, run_id=run_id, config=config)
        with tracing.session(trace_settings, thread_id):
            state = build_graph().invoke({"message": message}, graph_config, context=ctx)
        chat.say(interim_reply(RunRequest.model_validate(state["run"])))
        return state
    except Exception:
        chat.say(APOLOGY)
        raise
    finally:
        url = tracing.trace_url(graph_config)
        if url:
            log.info("Trace: %s", url)
        tracing.flush()


def graph_run_config(config: Config, *, run_id: str, thread_id: str) -> dict[str, Any]:
    """LangGraph config: thread + recursion limit, plus tracing tags/metadata (and the LangSmith tracer if chosen)."""
    trace = tracing.run_config(tracing.settings_from_config(config), run_id=run_id, thread_id=thread_id,
                               metadata={"primary_provider": config.llm_primary})
    return {**trace, "configurable": {"thread_id": thread_id}, "recursion_limit": config.recursion_limit}


def interim_reply(run: RunRequest) -> str:
    """Placeholder reply while only the planner exists (browsing lands with #7)."""
    items = ", ".join(f"{i.qty:g}{' ' + i.uom if i.uom else ''} {i.name}" for i in run.plan.items) or "nothing specific"
    if run.plan.intent == "buy":
        what = f"buy {items}"
    elif run.plan.intent == "lookup":
        what = f"check {items}"
    else:
        what = "answer: " + ("; ".join(run.plan.questions) or "your question")
    return f"Understood: you want me to {what}. I can't browse the store yet, so nothing was ordered or paid."


if __name__ == "__main__":
    from chat import TerminalChat

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    settings = get_settings()
    terminal = TerminalChat(shop_url=settings.shop_url)
    run(terminal.ask("Hi! What can I do for you?"), terminal, settings.shop_url)
