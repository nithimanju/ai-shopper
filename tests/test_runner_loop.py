"""planner → runner ⇄ tool_exec → END in the real compiled graph, with scripted models and FakeBrowser."""

import threading

import pytest
from langchain_core.messages import AIMessage

from agent import main
from agent.llm import llm
from agent.schemas import RunnerReport, RunRequest
from agent.settings import Config
from tests.fakes import RecordingChat, call, plan_json, store

SHOP = "http://fake.store"


def go(message, plan, script, browser=None, config=None):
    chat = RecordingChat()
    models = llm.fake_models([plan], navigator=script)
    state = main.run_with(message, chat, SHOP, config=config or Config(), models=models, browser=browser or store())
    report = RunnerReport.model_validate(state["runner_report"])
    return state, report, chat, models


def test_lookup_searches_and_answers_with_price():
    script = [call("fill", element_id=2, text="salt"), call("click", element_id=3),
              call("report", kind="answered", message="A 1 kg pack of salt costs ₹28.",
                   prices=[{"item": "salt", "pack": "1 kg", "price_inr": 28}])]
    state, report, chat, models = go("price of salt? not buying", plan_json("lookup", [{"name": "salt", "qty": 1}]),
                                     script)
    assert report.kind == "answered" and chat.said == ["A 1 kg pack of salt costs ₹28."]
    run = RunRequest.model_validate(state["run"])
    assert run.status == "answered" and run.payment_status == "not_allowed"
    assert [t["node"] for t in state["decision_trail"]] == ["planner", "runner"]
    # every step is a fresh two-message brief; the last one shows the results page and what the click did
    calls = models.chat_model("anthropic", "navigator").calls
    assert {len(c) for c in calls} == {2}
    brief = str(calls[-1][-1].content)
    assert "Iodised Salt 1 kg ₹28" in brief and 'button "Search"' in brief and "2. click" in brief


def test_unavailable_item():
    _, report, chat, _ = go("get basmati", plan_json(), [call("goto", path="/?q=basmati"),
                                                         call("report", kind="unavailable", items=["basmati rice"])])
    assert report.unavailable_items == ["basmati rice"] and "couldn't find basmati rice" in chat.said[0]


def test_lookup_cannot_use_purchase_tools_and_bad_calls_are_corrected():
    script = [call("request", what="approval"), call("click", element_id=99), call("fill", element_id=2),
              AIMessage(content="I think I am done"), call("report", kind="answered", message="Salt costs ₹28.")]
    state, report, _, models = go("price of salt", plan_json("lookup"), script)
    assert report.kind == "answered"
    results = [a["result"] for a in state["actions"]]
    assert "unknown tool 'request'" in results[0]          # not offered to lookups
    assert "No clickable element [99]" in results[1]       # browser error recorded, never a crash
    assert "invalid arguments" in results[2]               # fill without text
    assert "no tool call" in results[3]                    # plain text reply


def test_two_tool_calls_run_only_the_first():
    double = call("goto", path="/cart")
    double.tool_calls.append({**call("goto", path="/").tool_calls[0]})
    state, report, _, _ = go("price of salt", plan_json("lookup"), [double, call("report", kind="answered", message="₹28.")])
    assert "only the first of several tool calls ran" in state["actions"][0]["result"] and report.kind == "answered"


def test_loop_detector_and_step_cap_block():
    _, report, chat, _ = go("salt", plan_json("lookup"), [call("goto", path="/cart") for _ in range(5)])
    assert report.kind == "blocked" and "repeated" in report.reasoning
    assert chat.said[0].startswith("I couldn't finish")

    cfg = Config.model_validate({"SHOPPER_MAX_RUNNER_STEPS": "3"})
    script = [call("goto", path="/"), call("goto", path="/cart"), call("goto", path="/?q=salt"), call("goto", path="/")]
    _, report, _, _ = go("salt", plan_json("lookup"), script, config=cfg)
    assert report.kind == "blocked" and "Step limit" in report.reasoning


def test_tools_run_on_the_graph_node_thread():
    """Guards the ToolNode gotcha: sync Playwright must be driven from the thread that executes the node."""
    seen = []
    browser = store()
    original = browser.goto

    def recording_goto(path):
        seen.append(threading.get_ident())
        original(path)

    browser.goto = recording_goto
    go("salt", plan_json("lookup"), [call("goto", path="/cart"), call("report", kind="answered", message="₹28.")], browser=browser)
    assert seen == [threading.get_ident()]


@pytest.mark.live
def test_live_runner_drives_fake_store():
    from agent.settings import load_settings

    config = load_settings()
    if not config.api_key("anthropic"):
        pytest.skip("ANTHROPIC_API_KEY not set")
    chat = RecordingChat()
    state = main.run_with("what does a 1 kg pack of salt cost? not ordering", chat, SHOP, config=config,
                          browser=store())
    report = RunnerReport.model_validate(state["runner_report"])
    assert report.kind == "answered" and "28" in (report.answer or ""), report

    chat = RecordingChat(approval_replies=["yes, go ahead"])
    state = main.run_with("buy 2 kg of onions", chat, SHOP, config=config, browser=store())
    assert RunnerReport.model_validate(state["runner_report"]).kind == "done", state["runner_report"]
    assert [a for a, _ in chat.approvals] == [105] and [a for _, a in chat.qrs] == [105]
