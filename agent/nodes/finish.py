"""finish node: the one closing message for the user, built by code from the RunRequest and the report."""

from __future__ import annotations

from typing import Any

from agent.graph.state import RunState
from agent.schemas import RunnerReport, RunRequest

NOTHING_PAID = "Nothing was ordered or paid."


def finish(state: RunState) -> dict[str, Any]:
    run = RunRequest.model_validate(state["run"])
    report = RunnerReport.model_validate(state["runner_report"]) if state.get("runner_report") else None
    return {"final": final_reply(run, report)}


def quantity_cost(prices: list[dict[str, Any]]) -> str:
    """Code-side arithmetic for lookups of more than one pack ("5 × ₹68 = ₹340"); models never add up prices."""
    lines = [f"{p['packs']} × ₹{p['price_inr']} = ₹{p['packs'] * p['price_inr']} for {p['item']}"
             for p in prices if p.get("packs", 1) > 1]
    return f" For your quantity: {'; '.join(lines)}, before any delivery fee." if lines else ""


def final_reply(run: RunRequest, report: RunnerReport | None) -> str:
    kind = report.kind if report else "blocked"
    if kind == "done" and run.approval:
        return (f"Done: your order for ₹{run.approval.amount_inr} is placed. I've sent the UPI QR code; "
                "scan it to complete the payment.")
    if kind == "answered" and report.answer:
        return report.answer + quantity_cost(report.prices)
    if kind == "unavailable":
        missing = ", ".join(report.unavailable_items) or "those items"
        return f"Sorry, I couldn't find {missing} in the store. {NOTHING_PAID}"
    if kind == "declined":
        return f"Okay, I won't place the order. {NOTHING_PAID}"
    if kind == "no_answer":
        return f"I didn't get a clear approval, so I didn't place the order. {NOTHING_PAID}"
    if kind == "over_budget":
        return f"{report.answer} I didn't place the order. {NOTHING_PAID}"
    reason = (report.answer or report.reasoning) if report else "the run stopped early."
    if run.payment.attempts:
        return f"I couldn't finish: {reason} A payment was started; please check your orders before trying again."
    return f"I couldn't finish: {reason} {NOTHING_PAID}"
