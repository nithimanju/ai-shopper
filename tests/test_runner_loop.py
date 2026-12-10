"""planner → runner ⇄ tool_exec on the real FreshCart: briefs, corrections, limits, threading (scripted models)."""

import threading

import pytest
from langchain_core.messages import AIMessage

from agent.browser import PlaywrightBrowser
from agent.settings import Config
from tests.harness import Brief, RecordingChat, call, go, plan_json, results

MILK_LOOKUP = plan_json("lookup", [{"name": "milk", "qty": 1, "uom": "L"}])


def by_name(role, name):
    return lambda m: call("fill" if role == "textbox" else "click", element_id=Brief(m).el(role, name),
                          **({"text": "milk"} if role == "textbox" else {}))


def test_lookup_searches_and_answers_with_price(shop):
    nav = [call("goto", path="/"), by_name("textbox", "Search"), by_name("button", "^Search$"),
           call("report", kind="answered", message="A 1 L pack of toned milk costs ₹68.",
                prices=[{"item": "toned milk", "pack": "1 L", "price_inr": 68}])]
    state, run, report, chat, models = go(shop, plan=MILK_LOOKUP, navigator=nav, message="price of milk?")
    assert report.kind == "answered" and chat.said == ["A 1 L pack of toned milk costs ₹68."]
    assert run.status == "answered" and run.payment_status == "not_allowed"
    assert [t["node"] for t in state["decision_trail"]] == ["planner", "runner"]
    calls = models.chat_model("anthropic", "navigator").calls
    assert {len(c) for c in calls} == {2}  # every step is a fresh system + brief
    last = Brief(calls[-1])
    assert "Toned Milk 1 L ₹68" in last.page and last.last.startswith('3. click button "Search"')


def test_unavailable_item(shop):
    _, _, report, chat, _ = go(shop, navigator=[call("goto", path="/?q=basmati"),
                                                call("report", kind="unavailable", items=["basmati rice"])])
    assert report.unavailable_items == ["basmati rice"] and "couldn't find basmati rice" in chat.said[0]


def test_lookup_cannot_use_purchase_tools_and_bad_calls_are_corrected(shop):
    nav = [call("request", what="approval"), call("click", element_id=99), call("fill", element_id=2),
           call("report", kind="answered", message="Milk costs ₹68.")]
    state, _, report, _, _ = go(shop, plan=MILK_LOOKUP, navigator=nav)
    found = results(state)
    assert report.kind == "answered"
    assert "unknown tool 'request'" in found[0]            # not offered to lookups
    assert "not on the latest page" in found[1]            # browser error recorded, never a crash
    assert "invalid arguments" in found[2]                 # fill without text


def test_two_tool_calls_run_only_the_first(shop):
    double = call("goto", path="/cart")
    double.tool_calls.append({**call("goto", path="/").tool_calls[0]})
    state, _, report, _, _ = go(shop, plan=MILK_LOOKUP, config=Config.model_validate({"SHOPPER_MAX_ACTIONS_PER_STEP": "1"}),
                                navigator=[double, call("report", kind="answered", message="₹68.")])
    assert "only the first of several tool calls ran" in results(state)[0] and report.kind == "answered"


def test_loop_detector_and_step_cap_block(shop):
    _, _, report, chat, _ = go(shop, plan=MILK_LOOKUP, navigator=[call("goto", path="/cart") for _ in range(5)])
    assert report.kind == "blocked" and "repeated" in report.reasoning
    assert chat.said[0].startswith("I couldn't finish")

    cfg = Config.model_validate({"SHOPPER_MAX_RUNNER_STEPS": "3"})
    nav = [call("goto", path="/"), call("goto", path="/cart"), call("goto", path="/?q=milk"), call("goto", path="/")]
    _, _, report, _, _ = go(shop, plan=MILK_LOOKUP, navigator=nav, config=cfg)
    assert report.kind == "blocked" and "Step limit" in report.reasoning


def test_tools_run_on_the_graph_node_thread(shop, monkeypatch):
    """Guards the ToolNode gotcha: sync Playwright must be driven from the thread that executes the node."""
    seen, original = [], PlaywrightBrowser.goto

    def recording_goto(self, path):
        seen.append(threading.get_ident())
        original(self, path)

    monkeypatch.setattr(PlaywrightBrowser, "goto", recording_goto)
    go(shop, plan=MILK_LOOKUP, navigator=[call("goto", path="/cart"), call("report", kind="answered", message="₹68.")])
    assert seen == [threading.get_ident()]


def test_plain_text_reply_is_a_recorded_correction(shop):
    state, *_ = go(shop, plan=MILK_LOOKUP, navigator=[AIMessage(content="done?"),
                                                      call("report", kind="answered", message="₹68.")])
    assert "no tool call" in results(state)[0]


@pytest.mark.live
def test_live_runner_drives_the_real_shop(shop):
    from agent import main
    from agent.settings import load_settings

    config = load_settings()
    if not config.api_key("anthropic"):
        pytest.skip("ANTHROPIC_API_KEY not set")
    shop.reset()
    chat = RecordingChat()
    state = main.run_with("what does a litre of milk cost? not ordering", chat, shop.url, config=config)
    assert state["runner_report"]["kind"] == "answered" and "68" in (state["runner_report"]["answer"] or "")


def test_repeating_an_action_that_makes_progress_is_not_a_loop(shop):
    """Seen live: 5 L of milk needs 5 clicks on the same Add button; the loop detector must not stop it."""
    add = lambda m: call("click", element_id=Brief(m).el("button", "Add to cart", "Toned Milk"))  # noqa: E731
    nav = [call("goto", path="/?q=milk"), *[add] * 5, call("report", kind="blocked", message="stop here")]
    state, _, report, _, _ = go(shop, plan=plan_json("buy", [{"name": "milk", "qty": 5, "uom": "L"}]), navigator=nav,
                                config=Config.model_validate({"SHOPPER_MAX_ACTIONS_PER_STEP": "1"}))
    assert report.reasoning != "Same action repeated 3 times: click."
    assert "Cart (5)" in results(state)[-1]
