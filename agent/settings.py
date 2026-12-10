"""All configuration, from environment variables and the repo's `.env` (see `.env.example`).

Precedence: process environment > `.env` > defaults below. Defaults live only here.
"""

from __future__ import annotations

import functools
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Literal

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    field_validator,
)
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"

Provider = Literal["anthropic", "google"]
Effort = Literal["low", "medium", "high", "xhigh", "max"]
Role = Literal["reasoning", "navigator"]


def _env(*names: str) -> AliasChoices:
    return AliasChoices(*names)


class Config(BaseModel):
    """The settings fields. Build from a mapping with `Config.model_validate(env)` (tests), or use `get_settings()`."""

    model_config = ConfigDict(extra="ignore", frozen=True, populate_by_name=True)

    # --- LLM providers
    llm_primary: Provider = Field("anthropic", validation_alias=_env("SHOPPER_LLM_PRIMARY"))
    llm_fallback: Provider | Literal["none"] = Field("google", validation_alias=_env("SHOPPER_LLM_FALLBACK"))
    anthropic_api_key: SecretStr | None = Field(None, validation_alias=_env("ANTHROPIC_API_KEY"))
    google_api_key: SecretStr | None = Field(None, validation_alias=_env("GOOGLE_API_KEY"))

    anthropic_reasoning_model: str = Field("claude-haiku-5-5", validation_alias=_env("SHOPPER_ANTHROPIC_REASONING_MODEL"))
    anthropic_navigator_model: str = Field("claude-sonnet-5-5", validation_alias=_env("SHOPPER_ANTHROPIC_NAVIGATOR_MODEL"))
    google_reasoning_model: str = Field("gemini-2.5-flash", validation_alias=_env("SHOPPER_GOOGLE_REASONING_MODEL"))
    google_navigator_model: str = Field("gemini-2.5-pro", validation_alias=_env("SHOPPER_GOOGLE_NAVIGATOR_MODEL"))

    reasoning_effort: Effort = Field("low", validation_alias=_env("SHOPPER_REASONING_EFFORT"))
    navigator_effort: Effort = Field("medium", validation_alias=_env("SHOPPER_NAVIGATOR_EFFORT"))
    reasoning_max_tokens: int = Field(4096, gt=0, validation_alias=_env("SHOPPER_REASONING_MAX_TOKENS"))
    navigator_max_tokens: int = Field(8192, gt=0, validation_alias=_env("SHOPPER_NAVIGATOR_MAX_TOKENS"))
    llm_timeout_s: float = Field(60.0, gt=0, validation_alias=_env("SHOPPER_LLM_TIMEOUT_S"))
    llm_max_retries: int = Field(2, ge=0, validation_alias=_env("SHOPPER_LLM_MAX_RETRIES"))
    breaker_threshold: int = Field(2, ge=1, validation_alias=_env("SHOPPER_BREAKER_THRESHOLD"))
    refusal_fallback_models: Annotated[list[str], NoDecode] = Field(
        ["claude-sonnet-5-5", "claude-opus-5-5"], validation_alias=_env("SHOPPER_REFUSAL_FALLBACK_MODELS"))

    prompt_cache: bool = Field(True, validation_alias=_env("SHOPPER_PROMPT_CACHE"))
    prompt_cache_ttl: Literal["5m", "1h"] = Field("5m", validation_alias=_env("SHOPPER_PROMPT_CACHE_TTL"))

    # --- Tracing (ARCHITECTURE §12.4)
    tracing: Literal["off", "phoenix", "langsmith"] = Field("off", validation_alias=_env("SHOPPER_TRACING"))
    phoenix_endpoint: str = Field("http://localhost:6006/v1/traces", validation_alias=_env("PHOENIX_COLLECTOR_ENDPOINT"))
    phoenix_project: str = Field("ai-shopper", validation_alias=_env("PHOENIX_PROJECT_NAME"))
    langsmith_api_key: SecretStr | None = Field(None, validation_alias=_env("LANGSMITH_API_KEY"))
    langsmith_project: str = Field("ai-shopper", validation_alias=_env("LANGSMITH_PROJECT"))

    # --- Run limits (RunRequest.request.limits)
    max_runner_steps: int = Field(40, ge=1, validation_alias=_env("SHOPPER_MAX_RUNNER_STEPS"))
    # Actions the runner may queue for one page in one reply (D-43); 1 = one model call per action
    max_actions_per_step: int = Field(4, ge=1, le=6, validation_alias=_env("SHOPPER_MAX_ACTIONS_PER_STEP"))
    max_otps: int = Field(3, ge=1, validation_alias=_env("SHOPPER_MAX_OTPS"))  # sign-in + payment + re-sign-in
    max_pay_attempts: int = Field(4, ge=1, validation_alias=_env("SHOPPER_MAX_PAY_ATTEMPTS"))
    max_plan_changes: int = Field(2, ge=0, validation_alias=_env("SHOPPER_MAX_PLAN_CHANGES"))
    wall_clock_s: int = Field(480, ge=1, validation_alias=_env("SHOPPER_WALL_CLOCK_S"))

    # --- Untrusted text put into prompts (ARCHITECTURE §18, layer 2)
    max_message_chars: int = Field(2000, ge=100, validation_alias=_env("SHOPPER_MAX_MESSAGE_CHARS"))
    max_observation_chars: int = Field(6000, ge=500, validation_alias=_env("SHOPPER_MAX_OBSERVATION_CHARS"))
    loop_repeat_limit: int = Field(3, ge=2, validation_alias=_env("SHOPPER_LOOP_REPEAT_LIMIT"))

    # --- Graph
    recursion_limit: int = Field(150, ge=10, validation_alias=_env("SHOPPER_RECURSION_LIMIT"))
    checkpointer: Literal["memory", "sqlite"] = Field("memory", validation_alias=_env("SHOPPER_CHECKPOINTER"))
    checkpoint_db: Path = Field(Path("runs/checkpoints.db"), validation_alias=_env("SHOPPER_CHECKPOINT_DB"))

    # --- Store, browser, files
    shop_url: str = Field("http://127.0.0.1:5050", validation_alias=_env("SHOPPER_SHOP_URL"))  # terminal demo only
    store_name: str | None = Field(None, validation_alias=_env("SHOPPER_STORE_NAME"))
    headless: bool = Field(True, validation_alias=_env("SHOPPER_HEADLESS"))
    slow_mo_ms: int = Field(0, ge=0, validation_alias=_env("SHOPPER_SLOW_MO_MS"))
    browser_timeout_ms: int = Field(15000, ge=1000, validation_alias=_env("SHOPPER_BROWSER_TIMEOUT_MS"))
    pay_path: str = Field("/pay", validation_alias=_env("SHOPPER_PAY_PATH"))
    allowed_hosts: Annotated[list[str], NoDecode] = Field([], validation_alias=_env("SHOPPER_ALLOWED_HOSTS"))
    runs_dir: Path = Field(Path("runs"), validation_alias=_env("SHOPPER_RUNS_DIR"))

    @field_validator("llm_primary", "llm_fallback", "reasoning_effort", "navigator_effort", "tracing",
                     "prompt_cache_ttl", "checkpointer", mode="before")
    @classmethod
    def _lowercase_choices(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("refusal_fallback_models", "allowed_hosts", mode="before")
    @classmethod
    def _split_list(cls, value: object) -> object:
        if isinstance(value, str):
            text = value.strip()
            return json.loads(text) if text.startswith("[") else [v.strip() for v in text.split(",") if v.strip()]
        return value

    def api_key(self, provider: Provider) -> str | None:
        secret = self.anthropic_api_key if provider == "anthropic" else self.google_api_key
        return secret.get_secret_value() if secret else None

    def model_for(self, provider: Provider, role: Role) -> str:
        return getattr(self, f"{provider}_{role}_model")

    def effort_for(self, role: Role) -> Effort:
        return getattr(self, f"{role}_effort")

    def max_tokens_for(self, role: Role) -> int:
        return getattr(self, f"{role}_max_tokens")

    @property
    def cache_control(self) -> dict[str, str]:
        return {"type": "ephemeral"} if self.prompt_cache_ttl == "5m" else {"type": "ephemeral", "ttl": "1h"}


class Settings(BaseSettings, Config):
    """Config read from the process environment and `.env`."""

    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", env_ignore_empty=True,
                                      extra="ignore", frozen=True, populate_by_name=True)


@functools.cache
def get_settings() -> Config:
    return Settings()


def load_settings(env: Mapping[str, str] | None = None) -> Config:
    """`env=None`: environment + `.env` (cached). A mapping: only that mapping (tests, explicit overrides)."""
    return get_settings() if env is None else Config.model_validate(dict(env))
