"""LangSmith tracing: off by default, opt-in, redacted. Offline except the `live` test."""

import time
import uuid

import pytest

from agent.settings import load_settings
from agent.utils import tracing


def test_off_by_default():
    settings = tracing.settings_from_config(load_settings({}))
    assert not settings.enabled
    assert "SHOPPER_TRACING" in settings.reason


def test_opt_in_without_key_stays_off():
    settings = tracing.settings_from_config(load_settings({"SHOPPER_TRACING": "langsmith"}))
    assert not settings.enabled
    assert "LANGSMITH_API_KEY" in settings.reason


def test_enabled_with_key_and_custom_project():
    env = {"SHOPPER_TRACING": "LangSmith", "LANGSMITH_API_KEY": "lsv2_fake", "LANGSMITH_PROJECT": "dev"}
    settings = tracing.settings_from_config(load_settings(env))
    assert settings.enabled and settings.project == "dev"


def test_disable_auto_tracing_forces_env_off():
    env = {"LANGSMITH_TRACING": "true", "LANGCHAIN_TRACING_V2": "TRUE", "OTHER": "true"}
    tracing.disable_auto_tracing(env)
    assert env == {"LANGSMITH_TRACING": "false", "LANGCHAIN_TRACING_V2": "false", "OTHER": "true"}


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("my otp is 482913", "my otp is [redacted]"),
        ("call 9000000001 please", "call [redacted] please"),
        ("Total ₹93, order a1b2c3d4", "Total ₹93, order a1b2c3d4"),
        ("2 kg for ₹12500", "2 kg for ₹12500"),
        ("thread 9f3a1234567b0c and run r_a91234567f", "thread 9f3a1234567b0c and run r_a91234567f"),
        ("OTP:482913, phone +91 9000000001", "OTP:[redacted], phone +91 [redacted]"),
    ],
)
def test_redact_strings(raw, expected):
    assert tracing.redact(raw) == expected


def test_redact_nested_and_secret_keys():
    value = {"reply": "123456", "otp": "x", "user": {"phone": "9000000001", "name": "Asha"},
             "lines": [("Milk", 68), "code 765432"]}
    assert tracing.redact(value) == {
        "reply": "[redacted]", "otp": "[redacted]", "user": {"phone": "[redacted]", "name": "Asha"},
        "lines": [("Milk", 68), "code [redacted]"],
    }


def test_run_config_without_tracing_has_no_callbacks():
    config = tracing.run_config(tracing.settings_from_config(load_settings({})), run_id="r1", thread_id="t1", tags=["buy"],
                                metadata={"provider": "anthropic"})
    assert "callbacks" not in config
    assert config["tags"] == ["ai-shopper", "buy"]
    assert config["metadata"] == {"run_id": "r1", "thread_id": "t1", "provider": "anthropic"}
    assert tracing.trace_url(config) is None


def test_run_config_with_tracing_uses_redacting_client():
    from langchain_core.tracers.langchain import LangChainTracer

    settings = tracing.TracingSettings(True, "ai-shopper-test", "enabled", backend="langsmith")
    config = tracing.run_config(settings, run_id="r1", thread_id="t1")
    [tracer] = config["callbacks"]
    assert isinstance(tracer, LangChainTracer)
    assert tracer.project_name == "ai-shopper-test"
    assert tracer.client._hide_run_inputs({"otp": "1"}) == {"otp": "[redacted]"}
    assert tracer.client._hide_run_outputs({"text": "otp 123456"}) == {"text": "otp [redacted]"}


@pytest.mark.live
def test_live_trace_is_redacted():
    if not tracing.settings_from_config(load_settings()).enabled:
        pytest.skip("set SHOPPER_TRACING=langsmith and LANGSMITH_API_KEY")
    from langchain_core.runnables import RunnableLambda

    from agent.settings import load_settings
    project = load_settings().langsmith_project
    marker = uuid.uuid4().hex[:8]
    config = tracing.run_config(tracing.settings_from_config(load_settings()), run_id=marker, thread_id=marker)
    RunnableLambda(lambda text: f"echo {text}").invoke("otp 482913 for 9000000001", config=config)
    tracing.flush()
    assert tracing.trace_url(config)

    client = config["callbacks"][0].client
    runs = []
    for _ in range(10):  # ingestion is asynchronous
        runs = list(client.list_runs(project_name=project, filter=f'has(tags, "ai-shopper") and eq(metadata_key, "run_id") and eq(metadata_value, "{marker}")'))
        if runs:
            break
        time.sleep(2)
    assert runs, "trace not found in LangSmith"
    stored = str(runs[0].inputs) + str(runs[0].outputs)
    assert "482913" not in stored and "9000000001" not in stored
    assert "[redacted]" in stored
