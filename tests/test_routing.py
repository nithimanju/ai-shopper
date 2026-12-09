import pytest
from langgraph.graph import END

from agent.routing import route_after_enter_otp, route_after_sign_in, route_after_tool_exec


def test_runner_continues_until_a_report_exists():
    assert route_after_tool_exec({}) == "runner"
    assert route_after_tool_exec({"runner_report": None}) == "runner"
    assert route_after_tool_exec({"runner_report": {"kind": "answered"}}) == END
    assert route_after_tool_exec({"runner_report": {"kind": "needs_signin"}}) == "sign_in"


@pytest.mark.parametrize(("step", "payment_status", "expected"), [
    ("need_otp", "ready", "enter_otp"),
    ("signed_in", "ready", "runner"),
    ("signed_in", "paying", "payment"),  # signed out mid-payment → back to payment
    ("blocked", "ready", END),
])
def test_route_after_sign_in(step, payment_status, expected):
    assert route_after_sign_in({"sign_in_step": step, "run": {"payment_status": payment_status}}) == expected


@pytest.mark.parametrize(("step", "expected"), [("retry", "enter_otp"), ("signed_in", "runner"), ("blocked", END)])
def test_route_after_enter_otp(step, expected):
    assert route_after_enter_otp({"sign_in_step": step, "run": {"payment_status": "ready"}}) == expected
