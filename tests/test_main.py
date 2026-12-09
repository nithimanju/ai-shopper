"""agent.main: run() drives START → planner → END, replies to the user, and wires LangSmith tracing."""

import json

import pytest
from langchain_core.tracers.langchain import LangChainTracer

from agent import main
from agent.llm import llm
from agent.schemas import RunRequest
from agent.settings import Config
from tests.fakes import call, store

SHOP = "http://127.0.0.1:5050"


class RecordingChat:
    profile = {"name": "Asha", "phone": "9000000001"}

    def __init__(self):
        self.said = []

    def say(self, text):
        self.said.append(text)

    def ask(self, question): ...
    def request_otp(self, phone): ...
    def request_approval(self, amount_inr, summary): ...
    def send_payment_qr(self, png_bytes, amount_inr): ...


def plan(intent, items=None, questions=None):
    return json.dumps({"reasoning": "r", "intent": intent, "items": items or [], "max_budget_inr": None,
                       "questions": questions or [], "decision_on_total": None})


def test_buy_that_gets_blocked_replies_once_and_pays_nothing():
    chat = RecordingChat()
    models = llm.fake_models([plan("buy", items=[{"name": "onion", "qty": 2, "uom": "kg"}])],
                             navigator=[call("report", kind="blocked", message="The site is down.")])
    state = main.run_with("get me 2 kg onions", chat, SHOP, config=Config(), models=models, browser=store())
    run = RunRequest.model_validate(state["run"])
    assert run.plan.intent == "buy" and run.payment_status == "ready" and run.status == "blocked"
    assert state["decision_trail"][0]["node"] == "planner"
    assert chat.said == ["I couldn't finish: The site is down. Nothing was ordered or paid."]


def test_lookup_reply_and_thread_id_is_stable():
    first = main.run_with("price of salt?", RecordingChat(), SHOP, config=Config(),
                          models=llm.fake_models([plan("lookup", items=[{"name": "salt", "qty": 1}])],
                                                 navigator=[call("report", kind="answered", message="₹28")]),
                          browser=store())
    second = main.run_with("price of  salt?", RecordingChat(), SHOP, config=Config(),
                           models=llm.fake_models([plan("lookup", items=[{"name": "salt", "qty": 1}])],
                                                  navigator=[call("report", kind="answered", message="₹28")]),
                           browser=store())
    a, b = (RunRequest.model_validate(s["run"]).request for s in (first, second))
    assert a.thread_id == b.thread_id and a.run_id != b.run_id


def test_failure_apologises_and_reraises():
    chat = RecordingChat()
    with pytest.raises(AssertionError):  # scripted model has nothing to answer with
        main.run_with("get onions", chat, SHOP, config=Config(), models=llm.fake_models([]))
    assert chat.said == [main.APOLOGY]


def test_missing_api_key_is_reported_to_the_user():
    chat = RecordingChat()
    with pytest.raises(llm.LLMConfigError):
        main.run_with("get onions", chat, SHOP, config=Config())
    assert chat.said == [main.APOLOGY]


def test_graph_config_without_tracing():
    cfg = main.graph_run_config(Config.model_validate({"SHOPPER_RECURSION_LIMIT": "60"}), run_id="r1", thread_id="t1")
    assert cfg["configurable"] == {"thread_id": "t1"} and cfg["recursion_limit"] == 60
    assert "callbacks" not in cfg and cfg["metadata"]["run_id"] == "r1"


def test_graph_config_with_tracing_attaches_redacting_tracer():
    config = Config.model_validate({"SHOPPER_TRACING": "langsmith", "LANGSMITH_API_KEY": "lsv2_fake",
                                    "LANGSMITH_PROJECT": "dev"})
    cfg = main.graph_run_config(config, run_id="r1", thread_id="t1")
    [tracer] = cfg["callbacks"]
    assert isinstance(tracer, LangChainTracer) and tracer.project_name == "dev"
    assert tracer.client._hide_run_inputs({"otp": "1"}) == {"otp": "[redacted]"}
    assert cfg["configurable"] == {"thread_id": "t1"} and "ai-shopper" in cfg["tags"]
