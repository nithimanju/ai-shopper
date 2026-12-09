"""Agent entry point. Keep `run`'s signature: the eval runner calls it. Flow: ARCHITECTURE §4, §8.1."""

from __future__ import annotations

import contextlib
import logging
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from langgraph.types import Command  # noqa: E402

from agent.browser import BrowserPort, BrowserSession, PlaywrightBrowser  # noqa: E402
from agent.context import RunContext  # noqa: E402
from agent.contract import idempotency_key, new_run_id, thread_id_for  # noqa: E402
from agent.graph import build_graph  # noqa: E402
from agent.llm import Models  # noqa: E402
from agent.schemas import RunnerReport, RunRequest  # noqa: E402
from agent.settings import Config, get_settings  # noqa: E402
from agent.utils import tracing  # noqa: E402

log = logging.getLogger(__name__)

APOLOGY = "Sorry, something went wrong on my side. Nothing was ordered or paid."


def run(message, chat, shop_url):
    """Handle one user message end to end."""
    return run_with(message, chat, shop_url)


def run_with(message: str, chat: Any, shop_url: str, *, config: Config | None = None,
             models: Models | None = None, browser: BrowserPort | None = None) -> dict[str, Any]:
    config = config or get_settings()
    tracing.disable_auto_tracing()
    run_id = new_run_id()
    thread_id = thread_id_for(idempotency_key(str(chat.profile["phone"]), shop_url, message or ""))
    trace_settings = tracing.settings_from_config(config)
    graph_config = graph_run_config(config, run_id=run_id, thread_id=thread_id)
    try:
        with contextlib.ExitStack() as stack:
            if browser is None:  # one headless Chromium context for the whole run (failure A)
                session = stack.enter_context(BrowserSession(shop_url, config))
                browser = PlaywrightBrowser(session)
            ctx = RunContext(chat=chat, browser=browser, models=models or Models(config, run_id=run_id),
                             shop_url=shop_url, run_id=run_id, config=config)
            with tracing.session(trace_settings, thread_id):
                graph = build_graph()
                state = graph.invoke({"message": message}, graph_config, context=ctx)
                while "__interrupt__" in state:  # the graph paused for the user (docs/ARCHITECTURE §8.1)
                    state = graph.invoke(Command(resume=_answer(state["__interrupt__"][0].value, chat, ctx)),
                                         graph_config, context=ctx)
        report = RunnerReport.model_validate(state["runner_report"]) if state.get("runner_report") else None
        chat.say(final_reply(RunRequest.model_validate(state["run"]), report))
        return state
    except Exception:
        chat.say(APOLOGY)
        raise
    finally:
        url = tracing.trace_url(graph_config)
        if url:
            log.info("Trace: %s", url)
        tracing.flush()


def _answer(ask: dict[str, Any], chat: Any, ctx: RunContext) -> dict[str, Any]:
    """Ask the user what the graph is waiting for. Resume values are checkpointed, so secrets go via the context."""
    if ask.get("kind") == "otp":
        code = chat.request_otp(ask["phone"])
        code = str(code).strip() if code else ""
        if code:
            ctx.otp_inbox[ask["phone"]] = code
        return {"reply": bool(code)}  # wrapped: Command(resume=None) crashes (CLAUDE.md gotcha)
    raise RuntimeError(f"Unknown interrupt: {ask.get('kind')!r}")


def graph_run_config(config: Config, *, run_id: str, thread_id: str) -> dict[str, Any]:
    """LangGraph config: thread + recursion limit, plus tracing tags/metadata (and the LangSmith tracer if chosen)."""
    trace = tracing.run_config(tracing.settings_from_config(config), run_id=run_id, thread_id=thread_id,
                               metadata={"primary_provider": config.llm_primary})
    return {**trace, "configurable": {"thread_id": thread_id}, "recursion_limit": config.recursion_limit}


def final_reply(run: RunRequest, report: RunnerReport | None) -> str:
    """Reply from the runner's report; the finish node (#12) replaces this as approval/payment land."""
    if report is None:
        return interim_reply(run)
    if report.kind == "answered" and report.answer:
        return report.answer
    if report.kind == "unavailable":
        missing = ", ".join(report.unavailable_items) or "those items"
        return f"Sorry, I couldn't find {missing} in the store. Nothing was ordered or paid."
    if report.kind == "blocked":
        return f"I couldn't finish: {report.answer or report.reasoning} Nothing was ordered or paid."
    return interim_reply(run)


def interim_reply(run: RunRequest) -> str:
    """Placeholder for steps not built yet (sign-in, approval, payment)."""
    items = ", ".join(f"{i.qty:g}{' ' + i.uom if i.uom else ''} {i.name}" for i in run.plan.items) or "nothing specific"
    if run.plan.intent == "buy":
        what = f"buy {items}"
    elif run.plan.intent == "lookup":
        what = f"check {items}"
    else:
        what = "answer: " + ("; ".join(run.plan.questions) or "your question")
    return f"Understood: you want me to {what}. I can't finish that yet, so nothing was ordered or paid."


def demo_config(base: Config | None = None) -> Config:
    """Demo: a visible browser. Slow-mo stays as configured (SHOPPER_SLOW_MO_MS)."""
    return (base or get_settings()).model_copy(update={"headless": False})


if __name__ == "__main__":
    from chat import TerminalChat

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    config = demo_config()
    terminal = TerminalChat(shop_url=config.shop_url)
    run_with(terminal.ask("Hi! What can I do for you?"), terminal, config.shop_url, config=config)
