"""human node: the runner's `request` tool calls (otp / approval), which pause the run for the user.

Only reads (observe) come before `interrupt()`: an interrupted node re-runs from its start on resume.
Approval outcomes follow the table in docs/ARCHITECTURE §8.3, decided by code.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from langgraph.runtime import Runtime
from langgraph.types import interrupt

from agent.domain.checkout import breakdown, read_summary, summary_text
from agent.domain.contract import apply_plan_update, plan_changes
from agent.graph.context import RunContext
from agent.graph.state import RunState
from agent.llm import load_prompt
from agent.nodes.tool_exec import finish_with, record
from agent.schemas import Approval, Checkout, MemoryItem, Plan, PlanUpdate, RunRequest
from agent.utils import tracing
from agent.utils.untrusted import wrap_safe

PAY_HINT = ("click Pay. If the shop then shows an error such as a gateway error, go back to the summary and click Pay "
            "again: the approval holds while the total is unchanged")
MAX_ASKS_PER_TOTAL = 2  # the first ask, plus one re-ask after an unclear reply or a question


def human(state: RunState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    what = state["pending"]["what"]
    step = _Step(len(state.get("actions") or []) + 1, what)
    # Runs twice per pause: before the interrupt (ends there) and again on resume with the user's answer.
    with tracing.span(f"human.{what}", "CHAIN") as trace:
        trace(output__value="waiting for the user", **{"shopper.next": "user"})  # overwritten after resume
        result = (_otp if what == "otp" else _approval)(state, runtime.context, step)
        report = result.get("runner_report") or {}
        trace(output__value=" | ".join(a["result"] for a in result.get("actions") or []),
              **{"shopper.next": f"finish ({report['kind']})" if report else "runner"})
    return result


def _otp(state: RunState, ctx: RunContext, step: _Step) -> dict[str, Any]:
    run = RunRequest.model_validate(state["run"])
    if run.otps_requested >= run.request.limits.max_otps:
        return step.end(run, "blocked", "One-time code limit reached.")
    answer = interrupt({"kind": "otp", "phone": run.request.user.phone})
    run = run.model_copy(update={"otps_requested": run.otps_requested + 1})
    if not answer.get("reply"):
        return step.end(run, "blocked", "No one-time code from the user.")
    return step.back(run, "the user gave the code: fill the code box with {otp}, then submit",
                     MemoryItem(kind="otp", text=f"One-time code #{run.otps_requested}: the user gave it."),
                     {"node": "human", "decision": "otp_received", "reasoning": "OTP handed over.", "provider": None})


def _approval(state: RunState, ctx: RunContext, step: _Step) -> dict[str, Any]:
    run = RunRequest.model_validate(state["run"])
    checkout = read_summary(ctx.browser.observe())
    if checkout is None:
        return step.back(run, "no payment summary on this page: open it, then call request with what=approval")
    total = checkout.total_inr
    if run.approval and run.approval.fingerprint == checkout.fingerprint and run.payment_status in ("approved",
                                                                                                  "paying"):
        return step.back(run, f"already approved ₹{total}: {PAY_HINT}")
    if over := _over_budget(run.plan, checkout):
        return step.end(run.model_copy(update={"checkout": checkout}), "over_budget", over,
                        payment_status="over_budget")
    if run.asks_for_total.get(total, 0) >= MAX_ASKS_PER_TOTAL:
        return step.end(run, "no_answer", f"No clear answer for ₹{total}.", payment_status="no_answer")

    answer = interrupt({"kind": "approval", "amount_inr": total, "summary": summary_text(checkout)})

    reply = answer.get("reply")
    asks = {**run.asks_for_total, total: run.asks_for_total.get(total, 0) + 1}
    run = run.model_copy(update={"checkout": checkout, "asks_for_total": asks, "payment_status": "awaiting_approval"})
    if reply is None:  # §8.3 row 1: no model call
        return step.end(run, "no_answer", "The user did not answer.", payment_status="no_answer")

    update, provider = _classify(ctx, run, str(reply), total)
    run, diff = apply_plan_update(run, update, source="reply")
    trail = {"node": "classify_reply", "decision": update.decision_on_total, "reasoning": update.reasoning,
             "provider": provider}

    def heard(outcome: str) -> MemoryItem:
        return MemoryItem(kind="approval", text=f'Asked to approve ₹{total} (ask {asks[total]} of '
                                                f'{MAX_ASKS_PER_TOTAL}): the user said "{reply}" → {outcome}.')

    if update.decision_on_total == "decline" or run.plan.intent != "buy":  # row 2
        return step.end(run, "declined", "The user declined.", payment_status="declined", trail=trail)
    if diff.items_differ:  # row 3
        if plan_changes(run) > run.request.limits.max_plan_changes:
            return step.end(run, "blocked", "Too many changes to the order.", trail=trail)
        plan = json.dumps(run.plan.model_dump(mode="json"), sort_keys=True)
        return step.back(run, "the user changed the order: make the cart match the new plan, open the payment "
                         "summary and call request with what=approval again", heard(f"order changed to {plan}"), trail)
    if over := _over_budget(run.plan, checkout):  # row 4 (budget may come from the reply)
        return step.end(run, "over_budget", over, payment_status="over_budget", trail=trail)
    if diff.questions_added and asks[total] == 1:  # answered from checkout facts only, on the first ask of a total
        ctx.chat.say(f"Here is the breakdown: {breakdown(checkout)}.")
    if update.decision_on_total == "approve":  # row 5
        approval = Approval(amount_inr=total, fingerprint=checkout.fingerprint, reply_text=str(reply))
        run = run.model_copy(update={"approval": approval, "payment_status": "approved"})
        return step.back(run, f"approved ₹{total}: {PAY_HINT}", heard("approved"), trail)
    if asks[total] >= MAX_ASKS_PER_TOTAL:  # rows 6, 7
        return step.end(run, "no_answer", f"No clear answer for ₹{total}.", payment_status="no_answer", trail=trail)
    run = run.model_copy(update={"payment_status": "ready"})
    outcome = "a question, answered with the price breakdown" if diff.questions_added else "not a clear yes or no"
    return step.back(run, "call request with what=approval again", heard(outcome), trail)


def _classify(ctx: RunContext, run: RunRequest, reply: str, total: int) -> tuple[PlanUpdate, str | None]:
    plan_json = json.dumps(run.plan.model_dump(mode="json"), sort_keys=True)
    prompt = load_prompt("reply").format_messages(
        store_name=run.request.store.name,
        plan_json=wrap_safe(plan_json, max_chars=ctx.config.max_message_chars),
        total_inr=str(total),
        reply=wrap_safe(reply, max_chars=ctx.config.max_message_chars),
    )
    chain = ctx.models.structured("reasoning", PlanUpdate)
    update = chain.invoke(prompt, config={"run_name": "classify_reply.llm", "tags": ["classify_reply"]})
    return update, chain.last_provider


def _over_budget(plan: Plan, checkout: Checkout) -> str | None:
    if plan.max_budget_inr is not None and checkout.total_inr > plan.max_budget_inr:
        return f"The total ₹{checkout.total_inr} is over your budget of ₹{plan.max_budget_inr}."
    for item in plan.items:
        if item.per_item_budget_inr is None:
            continue
        for line in checkout.lines:
            if item.key() in line.name.lower() and line.line_total_inr > item.per_item_budget_inr:
                return f"{line.name} costs ₹{line.line_total_inr}, over your limit of ₹{item.per_item_budget_inr}."
    return None


@dataclass(frozen=True)
class _Step:
    """The `request` step being answered: it ends as one ActionRecord (+ a memory line), like any other step."""

    n: int
    what: str

    def back(self, run: RunRequest, result: str, memory: MemoryItem | None = None,
             trail: dict[str, Any] | None = None) -> dict[str, Any]:
        out = record(self.n, "request", self.what, result, run, decision_trail=[trail] if trail else [])
        out["memory"] = [memory.model_dump()] if memory else []
        return out

    def end(self, run: RunRequest, kind: str, reason: str, *, payment_status: str | None = None,
            trail: dict[str, Any] | None = None) -> dict[str, Any]:
        done = record(self.n, "request", self.what, f"stopped: {reason}")["actions"]
        return finish_with(run, kind, reason, node="human", payment_status=payment_status, actions=done,
                           decision_trail=[trail] if trail else [])
