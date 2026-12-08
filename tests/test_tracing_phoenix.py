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
                          config=config, models=llm.fake_models([reply], navigator=[call("report_at_summary")]),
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
