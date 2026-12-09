"""sign_in + enter_otp in the real compiled graph, with scripted models and the fake store's OTP flow."""

import pytest
from langgraph.runtime import Runtime

from agent import main
from agent.context import RunContext
from agent.contract import new_run_request
from agent.llm import llm
from agent.nodes.sign_in import sign_in
from agent.schemas import PlanUpdate, RunnerReport, RunRequest
from agent.settings import Config
from tests.fakes import RecordingChat, call, plan_json, sign_in_reader, store

SHOP = "http://fake.store"
CODE = "424242"
TO_CHECKOUT = [call("goto", path="/?q=onion"), call("click", element_id=4), call("goto", path="/checkout"),
               call("report_needs_signin")]


def go(otp_replies, runner_after_sign_in, reader_calls, config=None, browser=None):
    chat = RecordingChat(otp_replies=otp_replies)
    browser = browser or store(signin_required=True)
    models = llm.fake_models([plan_json(), *[sign_in_reader] * reader_calls],
                             navigator=[*TO_CHECKOUT, *runner_after_sign_in])
    state = main.run_with("get onions", chat, SHOP, config=config or Config(), models=models, browser=browser)
    return state, RunnerReport.model_validate(state["runner_report"]), chat, browser


def test_signs_in_once_and_the_runner_continues_to_the_summary():
    state, report, chat, browser = go([CODE], [call("report_at_summary")], reader_calls=3)
    assert report.kind == "at_summary"
    assert browser.signed_in and browser.otps_sent == ["9000000001"]  # phone from the chat profile, one SMS
    assert chat.otp_asks == ["9000000001"]
    run = RunRequest.model_validate(state["run"])
    assert run.otps_requested == 1 and run.status == "at_summary"
    assert [t["decision"] for t in state["decision_trail"] if t["node"] == "sign_in"] == ["signed_in"]


def test_the_code_never_enters_state_or_the_models_view():
    state, _, _, _ = go([CODE], [call("report_at_summary")], reader_calls=3)
    assert CODE not in str(state)  # resume values are checkpointed; the code goes through RunContext instead


def test_wrong_code_gets_one_more_try_without_a_new_sms():
    state, report, chat, browser = go(["111111", CODE], [call("report_at_summary")], reader_calls=5)
    assert report.kind == "at_summary"
    assert browser.otps_sent == ["9000000001"] and len(chat.otp_asks) == 2


def test_no_answer_blocks_without_another_sms():
    state, report, chat, browser = go([None], [], reader_calls=1)
    assert report.kind == "blocked" and "No one-time code" in report.reasoning
    assert browser.otps_sent == ["9000000001"] and not browser.signed_in
    assert RunRequest.model_validate(state["run"]).status == "blocked"


def test_wrong_code_until_the_limit_blocks():
    cfg = Config.model_validate({"SHOPPER_MAX_OTPS": "2"})
    _, report, chat, _ = go(["111111", "222222"], [], reader_calls=5, config=cfg)
    assert report.kind == "blocked" and "not accepted" in report.reasoning
    assert len(chat.otp_asks) == 2


def test_sign_in_refuses_to_send_past_the_otp_budget():
    run = new_run_request(PlanUpdate(reasoning="r", intent="buy", items=[]), RecordingChat.profile, SHOP, "m",
                          config=Config.model_validate({"SHOPPER_MAX_OTPS": "1"}))
    run = run.model_copy(update={"otps_requested": 1})
    browser = store(signin_required=True)
    browser.page = "login"
    ctx = RunContext(chat=RecordingChat(), browser=browser, models=llm.fake_models([sign_in_reader]),
                     shop_url=SHOP, run_id="r", config=Config())
    update = sign_in({"run": run.model_dump()}, Runtime(context=ctx))
    assert update["sign_in_step"] == "blocked" and browser.otps_sent == []


def test_already_signed_in_page_hands_straight_back_to_the_runner():
    browser = store(signin_required=True, signed_in=True)
    state, report, chat, _ = go([], [call("report_at_summary")], reader_calls=1, browser=browser)
    assert report.kind == "at_summary" and chat.otp_asks == [] and browser.otps_sent == []


@pytest.mark.parametrize("bad_reply", ['{"reasoning": "r", "kind": "phone_form", "input_id": 99, "submit_id": 98}'])
def test_reader_pointing_at_missing_elements_is_not_trusted(bad_reply):
    chat = RecordingChat(otp_replies=[CODE])
    browser = store(signin_required=True)
    models = llm.fake_models([plan_json(), bad_reply], navigator=TO_CHECKOUT)
    state = main.run_with("get onions", chat, SHOP, config=Config(), models=models, browser=browser)
    report = RunnerReport.model_validate(state["runner_report"])
    assert report.kind == "blocked" and browser.otps_sent == []
