"""Phoenix tracing (local Docker): opt-in without a key, LangChain spans captured, everything redacted."""

import json

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from agent import main
from agent.llm import llm
from agent.utils import tracing
from agent.settings import Config
from tests.fakes import call, store

PHOENIX = {"SHOPPER_TRACING": "phoenix", "PHOENIX_PROJECT_NAME": "shopper-test"}


@pytest.fixture
def memory():
    exporter = InMemorySpanExporter()
    yield exporter
    tracing.shutdown_phoenix()


def test_phoenix_needs_no_key():
    s = tracing.settings_from_env(PHOENIX)
    assert (s.enabled, s.backend, s.project, s.endpoint) == (True, "phoenix", "shopper-test", "http://localhost:6006/v1/traces")


def test_exporter_redacts_span_attributes():
    memory = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(tracing.RedactingSpanExporter(memory)))
    with provider.get_tracer("t").start_as_current_span("llm") as span:
        span.set_attribute("input.value", json.dumps({"otp": "482913", "phone": "9000000001", "total": 93}))
        span.set_attribute("output.value", "call 9000000001, total ₹93")
    [exported] = memory.get_finished_spans()
    assert "482913" not in exported.attributes["input.value"] and "9000000001" not in exported.attributes["input.value"]
    assert exported.attributes["output.value"] == "call [redacted], total ₹93"


def test_graph_run_is_traced_redacted_and_grouped_by_session(memory):
    config = Config.model_validate(PHOENIX)
    tracing.setup_phoenix(tracing.settings_from_config(config), exporter=memory, batch=False)
    reply = json.dumps({"reasoning": "user gave 9000000001", "intent": "buy", "items": [{"name": "onion", "qty": 1}],
                        "max_budget_inr": None, "questions": [], "decision_on_total": None})

    class Chat:
        profile = {"name": "Asha", "phone": "9000000001"}
        def say(self, text): ...

    state = main.run_with("get 1 kg onions, call me on 9123456789", Chat(), "http://127.0.0.1:5050",
                          config=config, models=llm.fake_models([reply], navigator=[call("report", kind="blocked", message="x")]),
                          browser=store())
    spans = memory.get_finished_spans()
    assert {s.name for s in spans} >= {"ai-shopper-run", "planner", "planner.llm", "runner", "runner.llm", "tool_exec"}
    [llm_span] = [s for s in spans if s.name == "planner.llm"]
    assert llm_span.attributes["openinference.span.kind"] == "LLM"
    everything = json.dumps([dict(s.attributes) for s in spans])
    assert "9123456789" not in everything and "9000000001" not in everything
    thread_id = state["run"]["request"]["thread_id"]
    assert all(s.attributes.get("session.id") == thread_id for s in spans if s.name == "planner")
    assert spans[0].resource.attributes["openinference.project.name"] == "shopper-test"
    assert tracing.trace_url({}) == "http://localhost:6006/projects"


def test_setup_is_idempotent(memory):
    settings = tracing.settings_from_env(PHOENIX)
    assert tracing.setup_phoenix(settings, exporter=memory) is tracing.setup_phoenix(settings, exporter=memory)


def test_purchase_is_one_trace_with_named_tool_and_human_spans(memory):
    from tests.fakes import RecordingChat, plan_json, reply_json

    config = Config.model_validate(PHOENIX)
    tracing.setup_phoenix(tracing.settings_from_config(config), exporter=memory, batch=False)
    onion = [{"name": "onion", "qty": 1, "uom": "kg"}]
    script = [call("goto", path="/?q=onion"), call("click", element_id=4), call("goto", path="/checkout"),
              call("fill", element_id=2, text="{phone}"), call("click", element_id=3), call("request", what="otp"),
              call("fill", element_id=2, text="{otp}"), call("click", element_id=3), call("request", what="approval"),
              call("click", element_id=2), call("report", kind="done")]
    chat = RecordingChat(otp_replies=["424242"], approval_replies=["yes"])
    main.run_with("buy onions", chat, "http://127.0.0.1:5050", config=config, browser=store(signin_required=True),
                  models=llm.fake_models([plan_json("buy", onion), reply_json("approve", onion)], navigator=script))
    spans = memory.get_finished_spans()
    assert len({s.context.trace_id for s in spans}) == 1  # resumes after OTP and approval stay in the run's trace
    [root] = [s for s in spans if s.parent is None]
    assert root.name == "ai-shopper-run" and root.attributes["shopper.outcome"] == "done"
    assert root.attributes["shopper.total_inr"] == 65
    names = [s.name for s in sorted(spans, key=lambda s: s.start_time)]
    tools = [n for n in names if n.startswith("tool.")]
    assert tools == ["tool.goto", "tool.click", "tool.goto", "tool.fill", "tool.click", "tool.request.otp", "tool.fill",
                     "tool.click", "tool.request.approval", "tool.click", "tool.report.done"]
    assert {"human.otp", "human.approval", "user.otp", "user.approval"} <= set(names)
    by_id = {s.context.span_id: s for s in spans}
    parent = {s.name: by_id[s.parent.span_id].name for s in spans if s.parent and s.name.startswith(("tool.", "human."))}
    assert parent["tool.click"] == "tool_exec" and parent["human.approval"] == "human"  # nested under their node
    [approval] = [s for s in spans if s.name == "user.approval"]
    assert approval.attributes["output.value"] == "yes"
    everything = json.dumps([dict(s.attributes) for s in spans])
    assert "424242" not in everything
