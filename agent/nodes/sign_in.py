"""sign_in + enter_otp nodes — docs/ARCHITECTURE §10.

Split in two because LangGraph re-runs an interrupted node from its start: `sign_in` sends the OTP (and counts it),
`enter_otp` begins with the interrupt and has no side effects before it. The OTP itself arrives through
`RunContext.otp_inbox`, never through state or the resume value (both are checkpointed).
"""

from __future__ import annotations

from typing import Any

from langchain_core.messages import HumanMessage
from langgraph.runtime import Runtime
from langgraph.types import interrupt

from agent.browser.port import BrowserActionError
from agent.browser.render import render_observation
from agent.context import RunContext
from agent.llm import load_prompt
from agent.schemas import RunnerReport, RunRequest, SignInPage
from agent.state import RunState


def sign_in(state: RunState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    ctx = runtime.context
    run = RunRequest.model_validate(state["run"])
    page = _read_page(ctx, run)
    if page.kind == "signed_in":
        return _signed_in(ctx)
    if page.kind == "otp_form":  # code already sent (e.g. returning to this node): don't send another
        return {"sign_in_step": "need_otp"}
    if page.kind != "phone_form":
        return _blocked(run, "Could not find the sign-in form.")
    if run.otps_requested >= run.request.limits.max_otps:
        return _blocked(run, "The one-time-code limit for this run is reached.")
    try:
        ctx.browser.fill(page.input_id, run.request.user.phone)  # from the chat profile, never from a model
        ctx.browser.click(page.submit_id)
    except BrowserActionError as error:
        return _blocked(run, f"Sign-in failed: {error}")
    run = run.model_copy(update={"otps_requested": run.otps_requested + 1})
    return {"run": run.model_dump(), "sign_in_step": "need_otp"}


def enter_otp(state: RunState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    ctx = runtime.context
    run = RunRequest.model_validate(state["run"])
    phone = run.request.user.phone
    answer = interrupt({"kind": "otp", "phone": phone})  # nothing with side effects before this line
    code = ctx.otp_inbox.pop(phone, None) if answer.get("reply") else None
    if not code:
        return _blocked(run, "No one-time code was given.")

    page = _read_page(ctx, run)
    if page.kind != "otp_form":
        return _blocked(run, "The code form is no longer shown.")
    try:
        ctx.browser.fill(page.input_id, code)
        ctx.browser.click(page.submit_id)
    except BrowserActionError as error:
        return _blocked(run, f"Entering the code failed: {error}")

    after = _read_page(ctx, run)
    if after.kind == "otp_form":  # still asking: the code was wrong or expired
        attempts = state.get("otp_attempts", 0) + 1
        if attempts < run.request.limits.max_otps:
            return {"otp_attempts": attempts, "sign_in_step": "retry"}
        return _blocked(run, f"The code was not accepted{': ' + after.error if after.error else ''}.")
    if after.kind != "signed_in":
        return _blocked(run, "Sign-in did not complete.")
    return {"otp_attempts": 0, **_signed_in(ctx)}


# --- helpers ------------------------------------------------------------------


def _read_page(ctx: RunContext, run: RunRequest) -> SignInPage:
    obs = ctx.browser.observe()
    prompt = load_prompt("sign_in").format_messages(
        store_name=run.request.store.name,
        observation=render_observation(obs, max_chars=ctx.config.max_observation_chars),
    )
    page = ctx.models.structured("reasoning", SignInPage).invoke(prompt, config={"run_name": "sign_in.llm",
                                                                                 "tags": ["sign_in"]})
    ids = {e.id for e in obs.elements}
    if page.kind in ("phone_form", "otp_form") and not ({page.input_id, page.submit_id} <= ids):
        return page.model_copy(update={"kind": "other"})  # a model may not point at elements that don't exist
    return page


def _signed_in(ctx: RunContext) -> dict[str, Any]:
    """Hand back to the runner with the page it now sees."""
    obs = render_observation(ctx.browser.observe(), max_chars=ctx.config.max_observation_chars)
    return {
        "sign_in_step": "signed_in",
        "runner_report": None,
        "messages": [HumanMessage(f"Signed in. Continue the task from this page.\n<page>\n{obs}\n</page>")],
        "decision_trail": [{"node": "sign_in", "decision": "signed_in", "reasoning": "Sign-in completed.",
                            "provider": None}],
    }


def _blocked(run: RunRequest, reason: str) -> dict[str, Any]:
    report = RunnerReport(kind="blocked", reasoning=reason, answer=reason)
    return {
        "sign_in_step": "blocked",
        "run": run.model_copy(update={"status": "blocked"}).model_dump(),
        "runner_report": report.model_dump(),
        "decision_trail": [{"node": "sign_in", "decision": "blocked", "reasoning": reason, "provider": None}],
    }
