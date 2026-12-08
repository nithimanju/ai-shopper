"""agent.settings: defaults, .env loading, env precedence, validation."""

import os
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from agent import settings as s

ROOT = Path(__file__).resolve().parents[1]


def test_defaults_without_any_env():
    c = s.Config.model_validate({})
    assert (c.llm_primary, c.llm_fallback, c.tracing, c.prompt_cache, c.headless) == ("anthropic", "google", "off", True, True)
    assert c.model_for("anthropic", "navigator") == "claude-sonnet-5-5"
    assert c.api_key("anthropic") is None


def test_mapping_values_are_parsed_and_case_insensitive():
    c = s.Config.model_validate({"SHOPPER_LLM_PRIMARY": "Google", "SHOPPER_TRACING": "LangSmith",
                                 "SHOPPER_PROMPT_CACHE": "off", "SHOPPER_MAX_OTPS": "3",
                                 "SHOPPER_REFUSAL_FALLBACK_MODELS": '["m1"]', "ANTHROPIC_API_KEY": "sk"})
    assert (c.llm_primary, c.tracing, c.prompt_cache, c.max_otps) == ("google", "langsmith", False, 3)
    assert c.refusal_fallback_models == ["m1"] and c.api_key("anthropic") == "sk"


@pytest.mark.parametrize("bad", [{"SHOPPER_LLM_PRIMARY": "openai"}, {"SHOPPER_MAX_OTPS": "0"},
                                 {"SHOPPER_REASONING_EFFORT": "extreme"}, {"SHOPPER_PROMPT_CACHE_TTL": "2h"}])
def test_invalid_values_are_rejected(bad):
    with pytest.raises(ValidationError):
        s.Config.model_validate(bad)


def test_secrets_are_not_printed():
    c = s.Config.model_validate({"ANTHROPIC_API_KEY": "sk-very-secret"})
    assert "sk-very-secret" not in repr(c) and "sk-very-secret" not in str(c.model_dump())


def test_env_file_then_process_env_precedence(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("SHOPPER_NAVIGATOR_EFFORT=high\nSHOPPER_MAX_RUNNER_STEPS=12\nSHOPPER_STORE_NAME=\n"
                        "SHOPPER_REFUSAL_FALLBACK_MODELS=a, b\n")
    monkeypatch.setenv("SHOPPER_MAX_RUNNER_STEPS", "30")
    monkeypatch.delenv("SHOPPER_NAVIGATOR_EFFORT", raising=False)
    c = s.Settings(_env_file=env_file)
    assert c.navigator_effort == "high"        # from .env
    assert c.max_runner_steps == 30            # process env wins
    assert c.store_name is None                # empty value in .env falls back to the default
    assert c.refusal_fallback_models == ["a", "b"]   # comma-separated list


def test_tests_cannot_see_dotenv_or_exported_keys(tmp_path, monkeypatch):
    assert s.Settings.model_config["env_file"] is None
    assert not [k for k in os.environ if k.startswith(("SHOPPER_", "ANTHROPIC_", "GOOGLE_", "LANGSMITH_"))]
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=leaked\n")
    assert s.get_settings().api_key("anthropic") is None
    assert s.get_settings().model_dump() == s.Config.model_validate({}).model_dump()   # pure defaults


def test_env_example_documents_every_setting():
    documented = set(re.findall(r"^([A-Z0-9_]+)=", (ROOT / ".env.example").read_text(), flags=re.M))
    aliases = {field.validation_alias.choices[0] for field in s.Config.model_fields.values()}
    assert aliases == documented


def test_agent_code_reads_no_env_vars_directly():
    for path in (ROOT / "agent").rglob("*.py"):
        if path.name == "settings.py":
            continue
        text = path.read_text(encoding="utf-8")
        assert "os.environ.get(" not in text and "os.getenv(" not in text, path.name
