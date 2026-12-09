"""Durable runs and crash-after-yes resume — docs/ARCHITECTURE §11.1.

With `SHOPPER_CHECKPOINTER=sqlite` every step is saved. Calling run() again with the same message (same thread id)
continues an unfinished run in a fresh browser; the pay guard decides, as always, whether the old approval still
holds (same total and cart fingerprint). A pay request that may have created an order is never sent again.
"""

from __future__ import annotations

import contextlib
import sqlite3
from collections.abc import Iterator
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver

from agent.schemas import MemoryItem, RunnerReport, RunRequest
from agent.settings import Config

RESTARTED = ("The run restarted in a new browser: sign in again, rebuild the cart if it is empty and re-open the "
             "payment summary. An approval above still holds only if the total is unchanged.")
PAID_BEFORE_CRASH = "The run stopped after a payment was sent, so I did not pay again."


@contextlib.contextmanager
def open_checkpointer(config: Config) -> Iterator[Any]:
    if config.checkpointer != "sqlite":
        yield InMemorySaver()
        return
    from langgraph.checkpoint.sqlite import SqliteSaver

    config.checkpoint_db.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(config.checkpoint_db, check_same_thread=False)
    try:
        yield SqliteSaver(connection)
    finally:
        connection.close()


def first_input(graph: Any, graph_config: dict[str, Any], message: str, run_id: str) -> tuple[Any, dict[str, Any]]:
    """What to invoke the graph with: a fresh start, or None to continue a saved unfinished run."""
    saved = graph.get_state(graph_config).values
    if not saved:
        return {"message": message}, graph_config
    if saved.get("final") or "run" not in saved:  # finished earlier (or died before planning): a new request
        thread = f"{graph_config['configurable']['thread_id']}:{run_id}"
        return {"message": message}, {**graph_config, "configurable": {"thread_id": thread}}
    graph.update_state(graph_config, resume_update(saved), as_node="planner")  # next: runner (or finish)
    return None, graph_config


def resume_update(saved: dict[str, Any]) -> dict[str, Any]:
    run = RunRequest.model_validate(saved["run"])
    trail = {"node": "resume", "decision": "continue", "reasoning": "Unfinished run found after a restart.",
             "provider": None}
    if any(not a.refused for a in run.payment.attempts) and not run.payment.qr_sent:
        report = RunnerReport(kind="blocked", reasoning="Restarted after a payment request was sent.",
                              answer=PAID_BEFORE_CRASH)
        return {"runner_report": report.model_dump(), "pending": None, "call": None,
                "decision_trail": [{**trail, "decision": "stop: payment may exist"}]}
    return {"pending": None, "call": None, "decision_trail": [trail],
            "memory": [MemoryItem(kind="restart", text=RESTARTED).model_dump()]}
