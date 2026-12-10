"""Agent entry point. Keep `run`'s signature: the eval runner calls it. Flow: ARCHITECTURE §4, §8.1."""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from langgraph.types import Command  # noqa: E402

from agent.browser import BrowserSession, PlaywrightBrowser  # noqa: E402
from agent.domain.contract import idempotency_key, new_run_id, thread_id_for  # noqa: E402
from agent.graph import build_graph  # noqa: E402
from agent.graph.context import RunContext  # noqa: E402
from agent.graph.resume import first_input, open_checkpointer  # noqa: E402
from agent.llm import Models  # noqa: E402
from agent.settings import Config, get_settings  # noqa: E402
from agent.utils import tracing  # noqa: E402

log = logging.getLogger(__name__)

# Library noise in run logs: one "HTTP Request: …" line per model call, and langchain-google-genai warning that
# Gemini's schema format drops `additionalProperties` (harmless: tool_exec still validates arguments with pydantic).
for _name, _level in (("httpx", logging.WARNING), ("httpx2", logging.WARNING),
                      ("langchain_google_genai", logging.ERROR)):
    logging.getLogger(_name).setLevel(_level)

APOLOGY = "Sorry, something went wrong on my side. Nothing was ordered or paid."
APOLOGY_AFTER_PAYMENT = ("Sorry, something went wrong on my side after the payment was sent. An order may have been "
                         "placed: please check your orders before trying again.")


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
    apology = APOLOGY
    try:
        # one Chromium context for the whole run (failure A); saved steps when SHOPPER_CHECKPOINTER=sqlite (§11.1)
        with BrowserSession(shop_url, config) as session, open_checkpointer(config) as saver:
            ctx = RunContext(chat=chat, browser=PlaywrightBrowser(session), shop_url=shop_url, run_id=run_id,
                             models=models or Models(config, run_id=run_id), config=config)
            with tracing.session(trace_settings, thread_id, message or "") as record_run:
                graph = build_graph(saver)
                start, graph_config = first_input(graph, graph_config, message or "", run_id)
                try:
                    state = graph.invoke(start, graph_config, context=ctx)
                    while "__interrupt__" in state:  # the graph paused for the user (docs/ARCHITECTURE §8.1)
                        state = graph.invoke(Command(resume=_answer(state["__interrupt__"][0].value, chat, ctx)),
                                             graph_config, context=ctx)
                except Exception:
                    apology = APOLOGY_AFTER_PAYMENT if _payment_sent(graph, graph_config) else APOLOGY
                    raise
                record_run(**_run_summary(state))
        chat.say(state.get("final") or APOLOGY)
        return state
    except Exception:
        chat.say(apology)  # never claim "nothing was paid" once a pay request went through (D-44)
        raise
    finally:
        url = tracing.trace_url(graph_config)
        if url:
            log.info("Trace: %s", url)
        tracing.flush()


def _payment_sent(graph: Any, graph_config: dict[str, Any]) -> bool:
    """From the last saved step: did any pay request get through the guard (not refused by an error page)?"""
    try:
        attempts = graph.get_state(graph_config).values["run"]["payment"]["attempts"]
    except Exception:  # nothing saved yet, or the state can't be read: assume nothing was paid
        return False
    return any(not a.get("refused") for a in attempts)


def _answer(ask: dict[str, Any], chat: Any, ctx: RunContext) -> dict[str, Any]:
    """Ask the user what the graph is waiting for. Resume values are checkpointed, so secrets go via the context."""
    kind = ask.get("kind")
    with tracing.span(f"user.{kind}", "CHAIN", input__value={k: v for k, v in ask.items() if k != "phone"}) as record:
        if kind == "otp":
            code = chat.request_otp(ask["phone"])
            code = str(code).strip() if code else ""
            if code:
                ctx.otp_inbox[ask["phone"]] = code
            record(output__value="code received" if code else "no code")  # never the code itself
            return {"reply": bool(code)}  # wrapped: Command(resume=None) crashes (CLAUDE.md gotcha)
        if kind == "approval":
            reply = chat.request_approval(ask["amount_inr"], ask["summary"])
            record(output__value=reply if reply is not None else "(no answer)")
            return {"reply": reply}
    raise RuntimeError(f"Unknown interrupt: {kind!r}")


def _run_summary(state: dict[str, Any]) -> dict[str, Any]:
    """Root-span attributes: what the run ended with, readable at a glance in the trace list."""
    run, report = state.get("run") or {}, state.get("runner_report") or {}
    return {"output__value": state.get("final"), "shopper.intent": (run.get("plan") or {}).get("intent"),
            "shopper.outcome": report.get("kind"), "shopper.payment_status": run.get("payment_status"),
            "shopper.total_inr": (run.get("approval") or {}).get("amount_inr"),
            "shopper.steps": len(state.get("actions") or [])}


def graph_run_config(config: Config, *, run_id: str, thread_id: str) -> dict[str, Any]:
    """LangGraph config: thread + recursion limit, plus tracing tags/metadata (and the LangSmith tracer if chosen)."""
    trace = tracing.run_config(tracing.settings_from_config(config), run_id=run_id, thread_id=thread_id,
                               metadata={"primary_provider": config.llm_primary})
    return {**trace, "configurable": {"thread_id": thread_id}, "recursion_limit": config.recursion_limit}



def demo_config(base: Config | None = None) -> Config:
    """Demo: a visible browser. Slow-mo stays as configured (SHOPPER_SLOW_MO_MS)."""
    return (base or get_settings()).model_copy(update={"headless": False})


if __name__ == "__main__":
    from chat import TerminalChat

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    config = demo_config()
    terminal = TerminalChat(shop_url=config.shop_url)
    run_with(terminal.ask("Hi! What can I do for you?"), terminal, config.shop_url, config=config)
