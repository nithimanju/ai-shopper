"""Planner → runner → sign_in → enter_otp → runner on the real FreshCart in Chromium. Models are scripted (no API)."""

import pytest

from agent import main
from agent.llm import llm
from agent.schemas import RunnerReport, RunRequest
from agent.settings import Config
from tests.fakes import RecordingChat, call, element_id, plan_json, sign_in_reader, text_of
from tests.shop_server import ShopServer

PHONE = RecordingChat.profile["phone"]


@pytest.fixture(scope="module")
def shop():
    with ShopServer() as server:
        yield server


def page(messages):
    return text_of(messages[-1])


def runner_script():
    """Scripted runner that reads real element ids from the page it was shown."""
    return [
        call("goto", path="/?q=milk"),
        lambda m: call("click", element_id=element_id(page(m), "button", "add to cart", "milk")),
        call("goto", path="/checkout"),
        call("report_needs_signin"),
        lambda m: call("report_at_summary") if "Total ₹93" in page(m) else call("report_blocked", reason="no summary"),
    ]


def test_signs_in_with_one_sms_and_reaches_the_real_summary(shop):
    shop.reset()
    sent = []

    def otp_from_sms(phone):  # the user reading their phone (test side; the agent never calls /mock)
        code = shop.latest_otp(phone)
        sent.append(code)
        return code

    chat = RecordingChat(otp_replies=[otp_from_sms])
    models = llm.fake_models([plan_json("buy", [{"name": "milk", "qty": 1, "uom": "L"}]), *[sign_in_reader] * 3],
                             navigator=runner_script())
    state = main.run_with("buy milk", chat, shop.url, config=Config.model_validate({"SHOPPER_HEADLESS": "true"}),
                          models=models)

    report = RunnerReport.model_validate(state["runner_report"])
    assert report.kind == "at_summary", report
    assert RunRequest.model_validate(state["run"]).otps_requested == 1
    assert chat.otp_asks == [PHONE]
    assert len(sent) == 1 and sent[0] not in str(state)  # the code is never in state or observations
    assert shop.orders() == []  # nothing paid
