"""Model access — see docs/ARCHITECTURE §12. Claude primary, Gemini fallback, prompt caching on the Claude branch."""

from __future__ import annotations

import functools
import json
import logging
import re
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, ValidationError

from agent.settings import Config, Provider, Role, load_settings

log = logging.getLogger(__name__)

Schema = TypeVar("Schema", bound=BaseModel)

PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"
_KEY_ENV: dict[Provider, str] = {"anthropic": "ANTHROPIC_API_KEY", "google": "GOOGLE_API_KEY"}


class LLMConfigError(RuntimeError):
    pass


class RefusalError(RuntimeError):
    """A model declined (stop_reason refusal) even after any server-side fallback."""


class StructuredOutputError(RuntimeError):
    """Output still invalid after one repair attempt."""


# ---------------------------------------------------------------------------
# Providers and errors
# ---------------------------------------------------------------------------


def provider_model(provider: Provider, role: Role, config: Config) -> BaseChatModel:
    model_id = config.model_for(provider, role)
    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        extra: dict[str, Any] = {}
        if model_id in config.refusal_fallback_models:
            extra = {"betas": ["server-side-fallback-2026-07-01"], "model_kwargs": {"fallbacks": "default"}}
        # No temperature: non-default sampling values are rejected (400) on the 5.5 models.
        return ChatAnthropic(model=model_id, max_tokens=config.max_tokens_for(role), reasoning_effort=config.effort_for(role),
                             api_key=config.api_key("anthropic"), max_retries=config.llm_max_retries,
                             default_request_timeout=config.llm_timeout_s, **extra)
    from langchain_google_genai import ChatGoogleGenerativeAI

    return ChatGoogleGenerativeAI(model=model_id, temperature=0, max_output_tokens=config.max_tokens_for(role),
                                  google_api_key=config.api_key("google"),
                                  max_retries=config.llm_max_retries, timeout=config.llm_timeout_s)


def is_provider_error(error: BaseException) -> bool:
    """Errors that mean "this provider can't answer now" — the only ones that trigger the fallback."""
    if isinstance(error, (RefusalError, StructuredOutputError)):
        return True
    try:
        import anthropic

        if isinstance(error, (anthropic.RateLimitError, anthropic.InternalServerError, anthropic.APITimeoutError,
                              anthropic.APIConnectionError, anthropic.AuthenticationError,
                              anthropic.PermissionDeniedError)):
            return True
        # Spend limit / empty balance come back as a plain 400 (seen live: "You have reached your specified API
        # usage limits"); that is "this provider can't answer now", so the fallback must take over (D-44).
        if isinstance(error, anthropic.BadRequestError) and any(
                k in str(error).lower() for k in ("usage limit", "credit balance", "billing")):
            return True
    except ImportError:  # pragma: no cover
        pass
    try:
        from google.genai import errors as genai_errors

        if isinstance(error, genai_errors.ServerError):
            return True
        if isinstance(error, genai_errors.APIError) and getattr(error, "code", None) in (401, 403, 408, 429):
            return True
    except ImportError:  # pragma: no cover
        pass
    return isinstance(error, (TimeoutError, ConnectionError))


# ---------------------------------------------------------------------------
# Prompt caching (Claude branch only; Gemini never sees cache_control)
# ---------------------------------------------------------------------------


def _as_blocks(content: Any) -> list[Any]:
    return [{"type": "text", "text": content}] if isinstance(content, str) else [dict(b) if isinstance(b, dict) else b for b in content]


def _with_marker(message: BaseMessage, marker: Mapping[str, str]) -> BaseMessage:
    blocks = _as_blocks(message.content)
    if blocks and isinstance(blocks[-1], dict):
        blocks[-1] = {**blocks[-1], "cache_control": dict(marker)}
    return message.model_copy(update={"content": blocks})


def add_cache_markers(messages: Sequence[BaseMessage], marker: Mapping[str, str] | None = None) -> list[BaseMessage]:
    """One breakpoint on the last system message: caches tools + system (the user part changes every call)."""
    marker = marker or {"type": "ephemeral"}
    out = list(messages)
    system_idx = [i for i, m in enumerate(out) if isinstance(m, SystemMessage)]
    if system_idx:
        out[system_idx[-1]] = _with_marker(out[system_idx[-1]], marker)
    return out


# ---------------------------------------------------------------------------
# Logging and breaker
# ---------------------------------------------------------------------------


class JsonlLLMLogger:
    """One JSON line per model call in runs/<run_id>/llm.jsonl. Never logs prompts, OTPs or keys."""

    def __init__(self, run_id: str | None = None, root: str | Path | None = None):
        root = root if root is not None else load_settings().runs_dir
        self.path = Path(root) / run_id / "llm.jsonl" if run_id else None
        self.records: list[dict[str, Any]] = []

    def record(self, **entry: Any) -> None:
        self.records.append(entry)
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, sort_keys=True) + "\n")


@dataclass
class ProviderBreaker:
    threshold: int = 2
    failures: int = 0

    def record_failure(self) -> None:
        self.failures += 1

    @property
    def open(self) -> bool:
        return self.failures >= self.threshold


def _usage(message: AIMessage) -> dict[str, int]:
    usage = message.usage_metadata or {}
    details = usage.get("input_token_details") or {}
    # Anthropic splits cache writes by lifetime; LangChain then reports cache_creation as 0 (verified 2026-12-09).
    writes = sum(details.get(k, 0) or 0 for k in ("cache_creation", "ephemeral_5m_input_tokens", "ephemeral_1h_input_tokens"))
    return {"input_tokens": usage.get("input_tokens", 0), "output_tokens": usage.get("output_tokens", 0),
            "cache_read_tokens": details.get("cache_read", 0) or 0, "cache_write_tokens": writes}


# ---------------------------------------------------------------------------
# Calls with fallback
# ---------------------------------------------------------------------------


class _Chain:
    """Primary → fallback on provider errors; the breaker keeps a run on the fallback after repeated failures."""

    def __init__(self, models: Models, role: Role, build: Callable[[Provider, BaseChatModel], Any]):
        self.models, self.role = models, role
        self.last_provider: Provider | None = None
        self._runnables = {p: build(p, models.chat_model(p, role)) for p in models.providers()}

    def _call(self, provider: Provider, messages: Sequence[BaseMessage], config: Mapping[str, Any] | None) -> Any:
        if provider == "anthropic" and self.models.config.prompt_cache:
            messages = add_cache_markers(messages, marker=self.models.config.cache_control)
        return self._runnables[provider](list(messages), dict(config or {}))

    def invoke(self, messages: Sequence[BaseMessage], config: Mapping[str, Any] | None = None) -> Any:
        primary, fallback = self.models.primary, self.models.fallback
        order: list[Provider] = [primary] + ([fallback] if fallback else [])
        if fallback and self.models.breaker.open:
            order = [fallback]
        last_error: BaseException | None = None
        for provider in order:
            started = time.monotonic()
            try:
                result, message = self._call(provider, messages, config)
            except Exception as error:  # noqa: BLE001 — classified below
                if not is_provider_error(error) or provider == order[-1]:
                    raise
                log.warning("%s %s call failed (%s); trying %s", provider, self.role, type(error).__name__, order[-1])
                if provider == primary:
                    self.models.breaker.record_failure()
                last_error = error
                continue
            self.models.logger.record(provider=provider, model=self.models.config.model_for(provider, self.role),
                                      role=self.role, fallback_used=provider != primary,
                                      latency_ms=round((time.monotonic() - started) * 1000), **_usage(message))
            self.last_provider = provider
            return result
        raise last_error  # pragma: no cover — loop always returns or raises


def _check_refusal(message: AIMessage) -> AIMessage:
    if (message.response_metadata or {}).get("stop_reason") == "refusal":
        raise RefusalError(str((message.response_metadata or {}).get("stop_details") or "refusal"))
    return message


def _text_of(message: AIMessage) -> str:
    if isinstance(message.content, str):
        return message.content
    return "".join(b.get("text", "") for b in message.content if isinstance(b, dict) and b.get("type") == "text")


def _parse(schema: type[Schema], text: str) -> Schema:
    match = re.search(r"\{.*\}", text, flags=re.S)  # tolerate fences or stray prose around the object
    return schema.model_validate_json(match.group(0) if match else text)


def _structured_builder(schema: type[Schema]) -> Callable[[Provider, BaseChatModel], Any]:
    def build(provider: Provider, model: BaseChatModel):
        if provider == "anthropic":
            from anthropic import transform_schema

            bound = model.bind(output_config={"format": {"type": "json_schema", "schema": transform_schema(schema)}})
        elif provider == "google":
            bound = model.bind(response_mime_type="application/json", response_json_schema=schema.model_json_schema())
        else:  # fake models in tests
            bound = model

        def call(messages: list[BaseMessage], config: dict[str, Any]) -> tuple[Schema, AIMessage]:
            message = _check_refusal(bound.invoke(messages, config=config))
            try:
                return _parse(schema, _text_of(message)), message
            except (ValidationError, ValueError) as error:
                repair = [*messages, message, HumanMessage(
                    f"Your last output did not match the required schema: {error}. Return only the corrected object.")]
                retry = _check_refusal(bound.invoke(repair, config=config))
                try:
                    return _parse(schema, _text_of(retry)), retry
                except (ValidationError, ValueError) as second:
                    raise StructuredOutputError(f"{schema.__name__}: {second}") from second

        return call

    return build


def _tools_builder(tools: Sequence[Any], many: bool = False) -> Callable[[Provider, BaseChatModel], Any]:
    def build(provider: Provider, model: BaseChatModel):
        if provider == "anthropic":
            bound = model.bind_tools(list(tools), parallel_tool_calls=many)  # several calls = a queue (D-43)
        elif provider == "google":
            # Gemini otherwise may write the call as JSON text (seen with flash-lite); force a function call.
            # Not on Claude: forced tool_choice is rejected with thinking on Claude 5.5 models (D-24).
            bound = model.bind_tools(list(tools), tool_choice="any")
        else:  # fake models in tests
            bound = model.bind_tools(list(tools))

        def call(messages: list[BaseMessage], config: dict[str, Any]) -> tuple[AIMessage, AIMessage]:
            message = _check_refusal(bound.invoke(messages, config=config))
            return message, message

        return call

    return build


class Models:
    """Per-run model access: usable providers, the breaker and the logger. Nodes get this via RunContext.models."""

    def __init__(self, config: Config, *, run_id: str | None = None,
                 chat_models: Mapping[tuple[Provider, Role], BaseChatModel] | None = None, check_keys: bool = True):
        self.config = config
        self.primary: Provider = config.llm_primary
        fallback = None if config.llm_fallback in ("none", config.llm_primary) else config.llm_fallback
        if check_keys:
            if not config.api_key(self.primary):
                raise LLMConfigError(f"{_KEY_ENV[self.primary]} is not set (primary provider {self.primary}).")
            if fallback and not config.api_key(fallback):
                log.warning("%s is not set: %s fallback disabled", _KEY_ENV[fallback], fallback)
                fallback = None
        self.fallback: Provider | None = fallback
        self.breaker = ProviderBreaker(config.breaker_threshold)
        self.logger = JsonlLLMLogger(run_id, root=config.runs_dir)
        self._chat_models = dict(chat_models or {})

    def providers(self) -> list[Provider]:
        return [self.primary] + ([self.fallback] if self.fallback else [])

    def chat_model(self, provider: Provider, role: Role) -> BaseChatModel:
        key = (provider, role)
        if key not in self._chat_models:
            self._chat_models[key] = provider_model(provider, role, self.config)
        return self._chat_models[key]

    def structured(self, role: Role, schema: type[Schema]) -> _Chain:
        """`.invoke(messages, config) -> schema instance`."""
        return _Chain(self, role, _structured_builder(schema))

    def navigator(self, tools: Sequence[Any]) -> _Chain:
        """`.invoke(messages, config) -> AIMessage` with up to `max_actions_per_step` tool calls. Fixed tool order."""
        return _Chain(self, "navigator", _tools_builder(tools, many=self.config.max_actions_per_step > 1))


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

_SECTION = re.compile(r"^## (system|user)\n(.*?)(?=^## (?:system|user)\n|\Z)", flags=re.S | re.M)


@functools.cache
def load_prompt(name: str) -> ChatPromptTemplate:
    """agent/prompts/<name>.md → system + user messages, with `_master.md` filled in at `{master_prompt}`."""
    text = (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")
    sections = dict(_SECTION.findall(text))
    if set(sections) != {"system", "user"}:
        raise ValueError(f"{name}.md needs exactly one '## system' and one '## user' section")
    if sections["system"].count("{master_prompt}") != 1:
        raise ValueError(f"{name}.md must contain {{master_prompt}} exactly once in its system section")
    master = (PROMPTS_DIR / "_master.md").read_text(encoding="utf-8").strip()
    template = ChatPromptTemplate.from_messages([("system", sections["system"].strip()), ("human", sections["user"].strip())])
    return template.partial(master_prompt=master)


# ---------------------------------------------------------------------------
# Test doubles
# ---------------------------------------------------------------------------


class ScriptedChatModel(BaseChatModel):
    """Returns scripted replies in order; an Exception in the script is raised instead. Records what it was sent."""

    script: list[Any]
    calls: list[list[BaseMessage]] = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def _generate(self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any) -> ChatResult:
        self.calls.append(list(messages))
        if not self.script:
            raise AssertionError("ScriptedChatModel: script exhausted")
        item = self.script.pop(0)
        if callable(item) and not isinstance(item, (AIMessage, BaseException)):
            item = item(messages)  # a function of what the model was shown (tests that read the real page)
        if isinstance(item, BaseException):
            raise item
        message = item if isinstance(item, AIMessage) else AIMessage(content=item if isinstance(item, str) else json.dumps(item))
        return ChatResult(generations=[ChatGeneration(message=message)])

    def bind_tools(self, tools: Iterable[Any], **kwargs: Any) -> ScriptedChatModel:
        return self


def fake_models(primary: Iterable[Any], fallback: Iterable[Any] | None = None, *, role: Role = "reasoning",
                prompt_cache: bool = True, navigator: Iterable[Any] | None = None) -> Models:
    """Models backed by scripted replies. `primary` plays Anthropic, `fallback` plays Google, for `role`.
    `navigator` (optional) scripts the Anthropic navigator model when `role` is reasoning (planner + runner tests)."""
    config = Config.model_validate({"SHOPPER_PROMPT_CACHE": prompt_cache,
                                    "SHOPPER_LLM_FALLBACK": "google" if fallback is not None else "none"})
    chat_models = {("anthropic", role): ScriptedChatModel(script=list(primary), calls=[])}
    if fallback is not None:
        chat_models[("google", role)] = ScriptedChatModel(script=list(fallback), calls=[])
    if navigator is not None:
        chat_models[("anthropic", "navigator")] = ScriptedChatModel(script=list(navigator), calls=[])
    return Models(config, chat_models=chat_models, check_keys=False)
