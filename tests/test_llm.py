"""agent.llm: settings, Claude payload shape, prompt-cache markers, fallback, repair, breaker. Offline except `live`."""

import anthropic
import httpx2
import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import BaseModel

from agent.llm import llm
from agent.schemas import PlanUpdate
from agent.settings import Config, load_settings

KEYS = {"ANTHROPIC_API_KEY": "sk-test", "GOOGLE_API_KEY": "g-test"}


class Echo(BaseModel):
    reasoning: str
    value: int


def overloaded() -> anthropic.InternalServerError:
    response = httpx2.Response(529, request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
    return anthropic.InternalServerError("overloaded", response=response, body=None)


MESSAGES = [SystemMessage("You are a test."), HumanMessage("hi")]


# --- settings ------------------------------------------------------------------


def models_for(env):
    return llm.Models(load_settings(env))


def test_defaults_from_env():
    m = models_for(KEYS)
    assert (m.primary, m.fallback, m.config.prompt_cache) == ("anthropic", "google", True)
    assert m.config.model_for("anthropic", "reasoning") == "claude-haiku-5-5"
    assert m.config.model_for("anthropic", "navigator") == "claude-sonnet-5-5"
    assert (m.config.effort_for("reasoning"), m.config.effort_for("navigator")) == ("low", "medium")
    assert m.config.cache_control == {"type": "ephemeral"}


def test_missing_primary_key_is_a_clear_error():
    with pytest.raises(llm.LLMConfigError, match="ANTHROPIC_API_KEY"):
        models_for({"GOOGLE_API_KEY": "g"})


def test_missing_fallback_key_disables_fallback(caplog):
    m = models_for({"ANTHROPIC_API_KEY": "k"})
    assert m.fallback is None and m.providers() == ["anthropic"]
    assert "GOOGLE_API_KEY" in caplog.text


def test_env_overrides_and_validation():
    env = {**KEYS, "SHOPPER_LLM_PRIMARY": "google", "SHOPPER_LLM_FALLBACK": "none", "SHOPPER_PROMPT_CACHE": "off",
           "SHOPPER_GOOGLE_NAVIGATOR_MODEL": "gemini-x", "SHOPPER_NAVIGATOR_EFFORT": "high",
           "SHOPPER_PROMPT_CACHE_TTL": "1h"}
    m = models_for(env)
    assert (m.primary, m.fallback, m.config.prompt_cache) == ("google", None, False)
    assert m.config.model_for("google", "navigator") == "gemini-x" and m.config.effort_for("navigator") == "high"
    assert m.config.cache_control == {"type": "ephemeral", "ttl": "1h"}
    with pytest.raises(ValueError):  # invalid settings fail when loaded (agent/settings.py)
        models_for({**KEYS, "SHOPPER_LLM_PRIMARY": "openai"})


# --- Claude request shape ------------------------------------------------------------


@pytest.fixture
def claude():
    config = Config.model_validate(KEYS)
    return {role: llm.provider_model("anthropic", role, config) for role in ("reasoning", "navigator")}


def test_structured_payload_has_schema_effort_and_no_temperature_or_forced_tool(claude):
    from anthropic import transform_schema

    model = claude["reasoning"]
    bound = model.bind(output_config={"format": {"type": "json_schema", "schema": transform_schema(PlanUpdate)}})
    payload = model._get_request_payload(llm.add_cache_markers(MESSAGES), **bound.kwargs)
    assert payload["model"] == "claude-haiku-5-5"
    assert payload["output_config"]["effort"] == "low"
    assert payload["output_config"]["format"]["type"] == "json_schema"
    assert "temperature" not in payload and "tool_choice" not in payload
    assert "fallbacks" not in payload  # Haiku 5.5 has no server-side refusal fallback


def test_navigator_payload(claude):
    from langchain_core.tools import tool

    @tool
    def click(element_id: int, reasoning: str) -> str:
        """Click a numbered element."""
        return "ok"

    model = claude["navigator"]
    bound = model.bind_tools([click], parallel_tool_calls=False)
    payload = model._get_request_payload(MESSAGES, **bound.kwargs)
    assert payload["model"] == "claude-sonnet-5-5"
    assert payload["tool_choice"] == {"type": "auto", "disable_parallel_tool_use": True}
    assert payload["output_config"]["effort"] == "medium"
    assert payload["fallbacks"] == "default"
    assert "temperature" not in payload


# --- prompt-cache markers --------------------------------------------------------------


def _markers(payload):
    found = [b for b in payload["system"] if isinstance(b, dict) and "cache_control" in b]
    for message in payload["messages"]:
        content = message["content"]
        found += [b for b in (content if isinstance(content, list) else []) if isinstance(b, dict) and "cache_control" in b]
    return found


def test_cache_markers_reach_the_claude_request(claude):
    model = claude["navigator"]
    brief = [SystemMessage("system rules"), HumanMessage("<plan>{}</plan>")]
    payload = model._get_request_payload(llm.add_cache_markers(brief))
    assert len(_markers(payload)) == 1 and payload["system"][-1]["cache_control"] == {"type": "ephemeral"}


def test_markers_do_not_mutate_input():
    msgs = [SystemMessage("s"), HumanMessage("u")]
    llm.add_cache_markers(msgs)
    assert msgs[0].content == "s" and msgs[1].content == "u"


def test_gemini_branch_gets_no_cache_markers():
    models = llm.fake_models(primary=[overloaded()], fallback=['{"reasoning": "r", "value": 2}'])
    models.structured("reasoning", Echo).invoke(MESSAGES)
    sent_to_primary = models.chat_model("anthropic", "reasoning").calls[0]
    sent_to_fallback = models.chat_model("google", "reasoning").calls[0]
    assert "cache_control" in str(sent_to_primary[0].content)
    assert "cache_control" not in str(sent_to_fallback)


def test_prompt_cache_off_sends_plain_messages():
    models = llm.fake_models(primary=['{"reasoning": "r", "value": 1}'], prompt_cache=False)
    models.structured("reasoning", Echo).invoke(MESSAGES)
    assert models.chat_model("anthropic", "reasoning").calls[0][0].content == "You are a test."


# --- structured output, fallback, breaker -------------------------------------------


def test_structured_parses_and_logs():
    models = llm.fake_models(primary=['```json\n{"reasoning": "r", "value": 7}\n```'])
    assert models.structured("reasoning", Echo).invoke(MESSAGES) == Echo(reasoning="r", value=7)
    [entry] = models.logger.records
    assert entry["provider"] == "anthropic" and entry["fallback_used"] is False and entry["role"] == "reasoning"
    assert {"latency_ms", "input_tokens", "cache_read_tokens", "cache_write_tokens"} <= set(entry)


def test_invalid_output_gets_one_repair_on_same_provider():
    models = llm.fake_models(primary=['{"reasoning": "r"}', '{"reasoning": "r", "value": 3}'], fallback=[])
    assert models.structured("reasoning", Echo).invoke(MESSAGES).value == 3
    repair_call = models.chat_model("anthropic", "reasoning").calls[1]
    assert "did not match the required schema" in repair_call[-1].content


def test_still_invalid_after_repair_falls_back():
    models = llm.fake_models(primary=["not json", "still not json"], fallback=['{"reasoning": "g", "value": 1}'])
    assert models.structured("reasoning", Echo).invoke(MESSAGES).reasoning == "g"
    assert models.logger.records[-1]["fallback_used"] is True


def test_provider_error_falls_back_but_other_errors_raise():
    models = llm.fake_models(primary=[overloaded()], fallback=['{"reasoning": "g", "value": 1}'])
    assert models.structured("reasoning", Echo).invoke(MESSAGES).value == 1

    models = llm.fake_models(primary=[ValueError("bug in our code")], fallback=['{"reasoning": "g", "value": 1}'])
    with pytest.raises(ValueError):
        models.structured("reasoning", Echo).invoke(MESSAGES)


def test_refusal_is_treated_as_provider_error():
    refused = AIMessage(content="", response_metadata={"stop_reason": "refusal", "stop_details": {"category": "cyber"}})
    models = llm.fake_models(primary=[refused], fallback=['{"reasoning": "g", "value": 1}'])
    assert models.structured("reasoning", Echo).invoke(MESSAGES).value == 1


def test_no_fallback_configured_raises_provider_error():
    models = llm.fake_models(primary=[overloaded()])
    with pytest.raises(anthropic.InternalServerError):
        models.structured("reasoning", Echo).invoke(MESSAGES)


def test_breaker_keeps_the_run_on_the_fallback():
    ok = '{"reasoning": "g", "value": 1}'
    models = llm.fake_models(primary=[overloaded(), overloaded()], fallback=[ok, ok, ok])
    chain = models.structured("reasoning", Echo)
    chain.invoke(MESSAGES)
    chain.invoke(MESSAGES)
    assert models.breaker.open
    chain.invoke(MESSAGES)  # primary script is empty: it would raise if called
    assert len(models.chat_model("anthropic", "reasoning").calls) == 2
    assert [r["provider"] for r in models.logger.records] == ["google"] * 3


def test_navigator_returns_tool_call_message():
    call = AIMessage(content="", tool_calls=[{"name": "click", "args": {"element_id": 4, "reasoning": "r"}, "id": "c1"}])
    models = llm.fake_models(primary=[call], role="navigator")
    message = models.navigator(tools=[]).invoke(MESSAGES)
    assert message.tool_calls[0]["args"]["element_id"] == 4
    sent = models.chat_model("anthropic", "navigator").calls[0]
    assert "cache_control" in str(sent[0].content) and "cache_control" not in str(sent[-1].content)


def test_cache_writes_counted_when_split_by_lifetime():
    from agent.llm.llm import _usage

    split = AIMessage(content="", usage_metadata={"input_tokens": 10, "output_tokens": 2, "total_tokens": 12,
                      "input_token_details": {"cache_creation": 0, "ephemeral_5m_input_tokens": 5257,
                                              "ephemeral_1h_input_tokens": 0, "cache_read": 0}})
    plain = AIMessage(content="", usage_metadata={"input_tokens": 1, "output_tokens": 1, "total_tokens": 2,
                      "input_token_details": {"cache_creation": 300, "cache_read": 40}})
    assert _usage(split)["cache_write_tokens"] == 5257
    assert _usage(plain) == {"input_tokens": 1, "output_tokens": 1, "cache_read_tokens": 40, "cache_write_tokens": 300}


def test_demo_config_is_headed_and_keeps_slow_mo():
    from agent.main import demo_config

    cfg = demo_config(Config.model_validate({"SHOPPER_SLOW_MO_MS": "250", "SHOPPER_HEADLESS": "true"}))
    assert cfg.headless is False and cfg.slow_mo_ms == 250


def test_logger_writes_jsonl(tmp_path):
    logger = llm.JsonlLLMLogger("r_test", root=tmp_path)
    logger.record(provider="anthropic", cache_read_tokens=10)
    assert (tmp_path / "r_test" / "llm.jsonl").read_text().strip() == '{"cache_read_tokens": 10, "provider": "anthropic"}'


# --- live -----------------------------------------------------------------------------


@pytest.mark.live
@pytest.mark.parametrize("primary", ["anthropic", "google"])
def test_live_models_and_prompt_cache(primary):
    from agent.settings import load_settings
    base = load_settings()
    if not base.api_key(primary):
        pytest.skip(f"{llm._KEY_ENV[primary]} not set")
    config = base.model_copy(update={"llm_primary": primary, "llm_fallback": "none"})
    models = llm.Models(config)
    prompt = llm.load_prompt("planner")
    chain = models.structured("reasoning", PlanUpdate)
    for message in ("pls get 2 kilos of atta", "what does sugar cost there? not ordering"):
        update = chain.invoke(prompt.format_messages(store_name="FreshCart", message=message))
        assert isinstance(update, PlanUpdate) and update.reasoning
    if primary == "anthropic":
        assert models.logger.records[-1]["cache_read_tokens"] > 0, "second call should read the cached system prompt"


def test_spend_limit_and_billing_errors_trigger_the_fallback():
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    limit = anthropic.BadRequestError("You have reached your specified API usage limits.",
                                      response=httpx2.Response(400, request=request), body=None)
    plain = anthropic.BadRequestError("messages: field required", response=httpx2.Response(400, request=request),
                                      body=None)
    assert llm.is_provider_error(limit)            # provider can't answer now -> Gemini takes over
    assert not llm.is_provider_error(plain)        # our own bad request must surface, not be hidden by a fallback
