"""planner → runner ⇄ tool_exec → END in the real compiled graph, with scripted models and FakeBrowser."""

import threading

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from agent import main
from agent.llm import llm
from agent.schemas import RunnerReport, RunRequest
from agent.settings import Config
from tests.fakes import RecordingChat, call, plan_json, sign_in_reader, store

SHOP = "http://fake.store"


def go(message, plan, script, browser=None, config=None):
    chat = RecordingChat()
    models = llm.fake_models([plan], navigator=script)
    state = main.run_with(message, chat, SHOP, config=config or Config(), models=models, browser=browser or store())
    report = RunnerReport.model_validate(state["runner_report"])
    return state, report, chat, models


def test_lookup_searches_and_answers_with_price():
    script = [call("fill", element_id=2, text="salt"), call("click", element_id=3),
              call("report_answer", answer="A 1 kg pack of salt costs ₹28.",
                   prices=[{"item": "salt", "pack": "1 kg", "price_inr": 28}])]
    state, report, chat, models = go("price of salt? not buying", plan_json("lookup", [{"name": "salt", "qty": 1}]),
                                     script)
    assert report.kind == "answered" and chat.said == ["A 1 kg pack of salt costs ₹28."]
    run = RunRequest.model_validate(state["run"])
    assert run.status == "answered" and run.payment_status == "not_allowed"
    assert [t["node"] for t in state["decision_trail"]] == ["planner", "runner"]
    # the model saw the search results after its click
    last_seen = models.chat_model("anthropic", "navigator").calls[-1][-1]
    assert isinstance(last_seen, ToolMessage) and "Iodised Salt 1 kg ₹28" in str(last_seen.content)
    assert "cache_control" in str(last_seen.content)  # rolling prompt-cache breakpoint on the newest message


def test_buy_reaches_payment_summary():
    script = [call("goto", path="/?q=onion"), call("click", element_id=4), call("click", element_id=4),
              call("goto", path="/checkout"), call("report_at_summary")]
    state, report, chat, _ = go("get 2 kg onions", plan_json("buy", [{"name": "onion", "qty": 2, "uom": "kg"}]), script)
    assert report.kind == "at_summary"
    assert RunRequest.model_validate(state["run"]).status == "at_summary"
    assert "nothing was ordered or paid" in chat.said[0]


def test_unavailable_and_needs_signin():
    _, report, chat, _ = go("get basmati", plan_json(), [call("goto", path="/?q=basmati"),
                                                         call("report_unavailable", items=["basmati rice"])])
    assert report.unavailable_items == ["basmati rice"] and "couldn't find basmati rice" in chat.said[0]

    # needs_signin now hands over to the sign-in nodes; with no code from the user the run ends blocked
    script = [call("goto", path="/?q=salt"), call("click", element_id=4), call("goto", path="/checkout"),
              call("report_needs_signin")]
    models = llm.fake_models([plan_json(), sign_in_reader], navigator=script)
    state = main.run_with("get salt", RecordingChat(otp_replies=[None]), SHOP, config=Config(), models=models,
                          browser=store(signin_required=True))
    report = RunnerReport.model_validate(state["runner_report"])
    assert report.kind == "blocked" and "No one-time code" in report.reasoning


def test_lookup_cannot_use_report_at_summary_and_bad_calls_are_corrected():
    script = [call("report_at_summary"), call("click", element_id=99), call("fill", element_id=2),
              AIMessage(content="I think I am done"), call("report_answer", answer="Salt costs ₹28.")]
    state, report, _, models = go("price of salt", plan_json("lookup"), script)
    assert report.kind == "answered"
    feedback = [m.content for m in state["messages"] if isinstance(m, (ToolMessage, HumanMessage))]
    assert any("Unknown tool 'report_at_summary'" in f for f in feedback)        # not offered to lookups
    assert any("No clickable element [99]" in f for f in feedback)                # browser error → observation
    assert any("Invalid arguments" in f for f in feedback)                        # fill without text
    assert any("exactly one tool call" in f for f in feedback)                    # plain text reply


def test_two_tool_calls_run_only_the_first():
    double = call("goto", path="/cart")
    double.tool_calls.append({**call("goto", path="/").tool_calls[0]})
    state, report, _, _ = go("price of salt", plan_json("lookup"), [double, call("report_answer", answer="₹28.")])
    ignored = [m for m in state["messages"] if isinstance(m, ToolMessage) and "only one tool call" in m.content]
    assert len(ignored) == 1 and report.kind == "answered"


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
    go("salt", plan_json("lookup"), [call("goto", path="/cart"), call("report_answer", answer="₹28.")], browser=browser)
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

    state = main.run_with("buy 2 kg of onions", RecordingChat(), SHOP, config=config, browser=store())
    assert RunnerReport.model_validate(state["runner_report"]).kind == "at_summary"
