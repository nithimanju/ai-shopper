"""Routing between nodes: plain Python over the state, no LLM, no I/O — docs/ARCHITECTURE §4.2.

Built so far: runner loop and sign-in. END stands in for finish / verify_summary / payment until they land.
"""

from __future__ import annotations

from langgraph.graph import END

from agent.state import RunState


def route_after_tool_exec(state: RunState) -> str:
    """No report yet → another runner turn; the site asks to sign in → sign_in; any other report → END for now."""
    report = state.get("runner_report")
    if not report:
        return "runner"
    return "sign_in" if report.get("kind") == "needs_signin" else END


def route_after_sign_in(state: RunState) -> str:
    step = state.get("sign_in_step")
    if step == "need_otp":
        return "enter_otp"
    if step == "signed_in":
        return _after_signed_in(state)
    return END  # blocked


def route_after_enter_otp(state: RunState) -> str:
    step = state.get("sign_in_step")
    if step == "retry":
        return "enter_otp"
    if step == "signed_in":
        return _after_signed_in(state)
    return END  # blocked


def _after_signed_in(state: RunState) -> str:
    """Signed out mid-payment → back to payment; otherwise the runner continues the task."""
    return "payment" if (state.get("run") or {}).get("payment_status") == "paying" else "runner"
