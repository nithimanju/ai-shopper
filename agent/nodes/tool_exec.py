"""tool_exec node: run the runner's single tool call in this thread — docs/ARCHITECTURE §9.

Not LangGraph's ToolNode: that runs tools on worker threads, and sync Playwright is bound to its creating thread.
Every step ends as one ActionRecord (what was done, what changed) that the next brief shows the runner.
`request` calls go to the `human` node, which pauses the run (interrupt must be a node's first step).
"""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime
from pydantic import ValidationError

from agent.browser.port import BrowserActionError
from agent.domain.checkout import read_summary
from agent.domain.contract import payment_allowed
from agent.graph.context import RunContext
from agent.graph.state import RunState
from agent.runner import playbook
from agent.runner.brief import outcome, path, target
from agent.schemas import (
    ActionRecord,
    Observation,
    PaymentAttempt,
    RunnerReport,
    RunRequest,
)
from agent.tools import spec_named
from agent.utils import tracing

NO_TOOL_CALL = "no tool call: reply with exactly one tool call from your tool list"
PLACEHOLDERS = ("{phone}", "{otp}")
STATUS_FOR_REPORT = {"answered": "answered", "unavailable": "unavailable", "blocked": "blocked", "done": "done",
                     "declined": "done", "no_answer": "done", "over_budget": "done"}


def tool_exec(state: RunState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    """Run the queued calls for this page in order (§9.6, D-43); with SHOPPER_MAX_ACTIONS_PER_STEP=1 there is one."""
    ctx = runtime.context
    run = RunRequest.model_validate(state["run"])
    history = list(state.get("actions") or [])
    queue = list(state.get("calls") or []) or [{}]
    done: list[dict[str, Any]] = []
    start_url = None
    for k, call in enumerate(queue):
        n = len(history) + len(done) + 1
        if n > run.request.limits.max_runner_steps:  # hard cap, whatever the model sent
            return finish_with(run, "blocked", "Step limit reached.", actions=done)
        if ctx.out_of_time():
            return finish_with(run, "blocked", "Ran out of time.", actions=done)
        page = ctx.browser.observe()
        if k:  # a queued action runs only if its element is still the one the model saw
            reason, call = _still_valid(call, page, start_url)
            if reason:
                return _skip_rest(queue[k:], n, reason, run, done)
        start_url = start_url or page.url
        target_name = (call.get("target") or {}).get("name", "")
        leaves = call.get("name") == "click" and bool(target_name) and playbook.leaves_page(
            page, run.plan.intent, target_name)
        paid_before = len(run.payment.attempts)
        result = _run_one(call, history + done, run, ctx, n, f"{k + 1} of {len(queue)}")
        done += result.get("actions") or []
        if result.get("runner_report") or result.get("pending"):  # a pause or the end: nothing queued runs after
            why = "skipped: waiting for the user" if result.get("pending") else "skipped: the run ended"
            return {"run": run.model_dump(), **result, "actions": done + _skip_records(queue[k + 1:], n + 1, why)}
        run = RunRequest.model_validate(result["run"]) if "run" in result else run
        if k + 1 < len(queue):
            stop = _stop_after(call, done[-1]["result"], len(run.payment.attempts) > paid_before, leaves,
                               target_name)
            if stop:
                return _skip_rest(queue[k + 1:], n + 1, stop, run, done)
    if state.get("dropped"):
        done[-1]["result"] += (" (only the first of several tool calls ran)" if len(queue) == 1
                               else f" (only the first {len(queue)} queued calls ran)")
    return {"actions": done, "run": run.model_dump(), "pending": None}


def _run_one(call: dict[str, Any], history: list[dict[str, Any]], run: RunRequest, ctx: RunContext, n: int,
             position: str) -> dict[str, Any]:
    name = call.get("name")
    spec = spec_named(run.plan.intent, name) if name else None
    if spec is None:
        return record(n, name or "(none)", "", f"failed: {f'unknown tool {name!r}' if name else NO_TOOL_CALL}")
    try:
        args = spec.args.model_validate(call.get("args") or {})
    except ValidationError as error:
        return record(n, name, "", f"failed: invalid arguments {error.errors(include_url=False)}")
    detail = getattr(args, "kind", None) or getattr(args, "what", None)  # report.done, request.approval
    with tracing.span(f"tool.{spec.name}" + (f".{detail}" if detail else ""), "TOOL", **{"tool.name": spec.name},
                      input__value=args.model_dump(mode="json", exclude={"reasoning"}),
                      **{"shopper.reasoning": args.reasoning, "shopper.queue": position}) as trace:
        result = _execute(spec, args, history, run, ctx, n)
        trace(output__value=" | ".join(a["result"] for a in result.get("actions") or []),
              **{"shopper.next": _next_step(result)})
    return result


def _still_valid(call: dict[str, Any], page: Observation, start_url: str | None) -> tuple[str | None, dict]:
    """Stagehand-style replay check: same page, and the target element found exactly once by what it is."""
    if start_url and path(page.url) != path(start_url):
        return "skipped: the page changed", call
    target = call.get("target")
    if not target:
        return None, call
    matches = [e for e in page.elements if (e.role, e.name, e.context) == (target["role"], target["name"],
                                                                           target["context"])]
    if len(matches) != 1:
        return "skipped: its element is no longer on the page" if not matches else \
            "skipped: its element is not unique on the page", call
    return None, {**call, "args": {**call["args"], "element_id": matches[0].id}}  # ids change after a reload


def _stop_after(call: dict[str, Any], last: str, paid: bool, leaves: bool, target_name: str) -> str | None:
    """Barriers after an action: an error, a payment request, or an element the playbook says leaves the page."""
    if last.startswith(("failed", "not finished")) or "page says:" in last:
        return "skipped: the previous action showed an error"
    if paid:
        return "skipped: a payment was sent"
    if leaves:
        return f'skipped: the page changes after "{target_name}"'
    if call.get("name") == "goto":
        return "skipped: the page changed"
    return None


def _skip_records(calls: list[dict[str, Any]], n: int, reason: str) -> list[dict[str, Any]]:
    return [ActionRecord(n=n + i, tool=c.get("name") or "(none)",
                         target=(c.get("target") or {}).get("name", "") or ", ".join(
                             f"{k}={v!r}" for k, v in (c.get("args") or {}).items() if k != "reasoning"),
                         result=reason).model_dump() for i, c in enumerate(calls)]


def _skip_rest(calls: list[dict[str, Any]], n: int, reason: str, run: RunRequest,
               done: list[dict[str, Any]]) -> dict[str, Any]:
    return {"actions": done + _skip_records(calls, n, reason), "run": run.model_dump(), "pending": None}


def _execute(spec: Any, args: Any, history: list[dict[str, Any]], run: RunRequest, ctx: RunContext,
             n: int) -> dict[str, Any]:
    if spec.kind == "human":
        return {"pending": {"what": args.what}}
    if spec.kind == "report":
        problem = _report_problem(args)
        if problem is None and args.kind == "done":
            problem, run = _send_qr(run, ctx)
        if problem:
            return record(n, "report", args.kind, f"not finished: {problem}", run)
        report = RunnerReport(kind=args.kind, reasoning=args.reasoning, answer=args.message,
                              prices=[p.model_dump() for p in args.prices], unavailable_items=list(args.items))
        return finish_with(run, report.kind, report.reasoning, report=report)
    if spec.name == "read_playbook":
        section = playbook.by_name(args.section)
        return record(n, "read_playbook", args.section,
                      section.body if section else f"no such section. {playbook.contents(run.plan.intent)}", run)

    before = ctx.browser.observe()
    raw = args.model_dump(exclude={"reasoning"})
    label, at = target(spec.name, raw, before), path(before.url)
    # A loop is the same action that achieved nothing. Repeating an action that keeps changing the page is
    # progress, e.g. "Add to cart" once per pack for 5 L of milk (seen live, D-45).
    repeats = [a for a in history[-(ctx.config.loop_repeat_limit - 1):]
               if (a["tool"], a["target"], a["at"]) == (spec.name, label, at) and _no_progress(a["result"])]
    if len(repeats) == ctx.config.loop_repeat_limit - 1:
        return finish_with(run, "blocked", f"Same action repeated {ctx.config.loop_repeat_limit} times: {spec.name}.")

    note, error, attempts_before = "", None, len(run.payment.attempts)
    try:
        if spec.name == "fill" and args.text.strip() in PLACEHOLDERS:
            note = _fill_secret(args.element_id, args.text.strip(), run, ctx)
        else:
            run = _browser_action(spec.name, raw, run, ctx, before)
    except BrowserActionError as exc:
        error = str(exc)
    after = ctx.browser.observe()
    if len(run.payment.attempts) > attempts_before and after.errors:
        run = _refused(run)  # this click's pay request got an error page, so no order exists for it
    done = record(n, spec.name, label, outcome(before, after, error, note), run, at=at)
    if n >= run.request.limits.max_runner_steps:
        return finish_with(run, "blocked", "Step limit reached.", actions=done["actions"])
    return done


def _no_progress(result: str) -> bool:
    return result.startswith(("failed", "skipped")) or result.endswith("no visible change")


def _browser_action(name: str, args: dict[str, Any], run: RunRequest, ctx: RunContext,
                    before: Observation) -> RunRequest:
    """click/fill/scroll/goto. A Pay request can only pass while the live summary equals the approved one (§7)."""
    live = read_summary(before) if run.approval else None
    allowed = bool(live) and len(run.payment.attempts) < run.request.limits.max_pay_attempts and payment_allowed(
        run.model_copy(update={"checkout": live, "payment_status": "approved"}))
    pays = ctx.browser.pay_requests()
    ctx.browser.allow_payment(allowed)
    try:
        getattr(ctx.browser, name)(**args)
    finally:
        ctx.browser.allow_payment(False)
    if ctx.browser.pay_requests() == pays:
        return run
    attempt = PaymentAttempt(n=len(run.payment.attempts) + 1, amount=run.approval.amount_inr)
    payment = run.payment.model_copy(update={"attempts": [*run.payment.attempts, attempt]})
    return run.model_copy(update={"payment": payment, "payment_status": "paying", "checkout": live})


def _refused(run: RunRequest) -> RunRequest:
    *earlier, last = run.payment.attempts
    payment = run.payment.model_copy(update={"attempts": [*earlier, last.model_copy(update={"refused": True})]})
    return run.model_copy(update={"payment": payment})


def _fill_secret(element_id: int, placeholder: str, run: RunRequest, ctx: RunContext) -> str:
    """The model names the value; code types it. Neither the phone nor the OTP reaches the model."""
    phone = run.request.user.phone
    if placeholder == "{phone}":
        ctx.browser.fill(element_id, phone)
        return "typed the user's mobile number"
    code = ctx.otp_inbox.pop(phone, None)
    if not code:
        raise BrowserActionError("no code from the user yet: call request with what=otp first")
    ctx.browser.fill(element_id, code)
    return "typed the code the user gave"


def _report_problem(args: Any) -> str | None:
    if args.kind == "answered" and not args.message:
        return "kind answered needs a message for the user"
    if args.kind == "unavailable" and not args.items:
        return "kind unavailable needs the missing items"
    if args.kind == "blocked" and not args.message:
        return "kind blocked needs a message saying what stopped you"
    return None


def _send_qr(run: RunRequest, ctx: RunContext) -> tuple[str | None, RunRequest]:
    """report(done): code sends the payment QR once, with the approved amount, then the run can end."""
    if run.payment.qr_sent:
        return None, run
    if not run.payment.attempts or run.approval is None:
        return "no payment was made in this run. Pay first, after approval", run
    try:
        png = ctx.browser.capture_qr()
    except BrowserActionError as exc:
        return f"{exc} Open the scan-to-pay page first", run
    ctx.chat.send_payment_qr(png, run.approval.amount_inr)
    return None, run.model_copy(update={"payment": run.payment.model_copy(update={"qr_sent": True})})


def _next_step(result: dict[str, Any]) -> str:
    if result.get("runner_report"):
        return f"finish ({result['runner_report']['kind']})"
    return "human" if result.get("pending") else "runner"


def record(n: int, tool: str, label: str, result: str, run: RunRequest | None = None, at: str = "",
           **extra: Any) -> dict[str, Any]:
    """A step that continues the run: one ActionRecord (+ the updated RunRequest)."""
    out: dict[str, Any] = {**extra, "pending": None,
                           "actions": [ActionRecord(n=n, tool=tool, target=label, at=at, result=result).model_dump()]}
    if run is not None:
        out["run"] = RunRequest.model_validate(run.model_dump()).model_dump()
    return out


def finish_with(run: RunRequest, kind: str, reasoning: str, *, report: RunnerReport | None = None,
                node: str = "runner", payment_status: str | None = None, **extra: Any) -> dict[str, Any]:
    """A step that ends the run with a report."""
    report = report or RunnerReport(kind=kind, reasoning=reasoning, answer=reasoning)
    update: dict[str, Any] = {"status": STATUS_FOR_REPORT[report.kind]}
    if payment_status:
        update["payment_status"] = payment_status
    updated = run.model_copy(update=update)
    trail = [{"node": node, "decision": report.kind, "reasoning": report.reasoning, "provider": None}]
    return {**extra, "run": RunRequest.model_validate(updated.model_dump()).model_dump(),
            "runner_report": report.model_dump(), "pending": None,
            "decision_trail": [*extra.pop("decision_trail", []), *trail]}
