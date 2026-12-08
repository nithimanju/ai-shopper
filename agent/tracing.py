"""LangSmith tracing for debugging: opt-in, redacted, and flushed before the process exits.

Turn on with SHOPPER_TRACING=langsmith and LANGSMITH_API_KEY (optional LANGSMITH_PROJECT).
Every run then shows up in LangSmith as one trace: graph nodes, LLM calls, tool calls.
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Iterable, Mapping, MutableMapping
from dataclasses import dataclass
from typing import Any

log = logging.getLogger(__name__)

DEFAULT_PROJECT = "ai-shopper"
RUN_NAME = "ai-shopper-run"
REDACTED = "[redacted]"

# Six or more digits in a row: OTPs (6) and phone numbers (10). Prices are at most 5 digits.
_LONG_DIGITS = re.compile(r"(?<!\d)\d{6,}(?!\d)")
_SECRET_KEYS = {"otp", "phone", "api_key", "password", "token"}
# Env vars that make LangChain add its own tracer, which would bypass our redaction.
_AUTO_TRACING_VARS = ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING")


@dataclass(frozen=True)
class TracingSettings:
    enabled: bool
    project: str
    reason: str


def settings_from_env(env: Mapping[str, str] = os.environ) -> TracingSettings:
    """Tracing is off unless SHOPPER_TRACING=langsmith and an API key are both set."""
    project = env.get("LANGSMITH_PROJECT") or DEFAULT_PROJECT
    if env.get("SHOPPER_TRACING", "").strip().lower() != "langsmith":
        return TracingSettings(False, project, "SHOPPER_TRACING is not 'langsmith'")
    if not env.get("LANGSMITH_API_KEY"):
        return TracingSettings(False, project, "LANGSMITH_API_KEY is not set")
    return TracingSettings(True, project, "enabled")


def disable_auto_tracing(env: MutableMapping[str, str] = os.environ) -> None:
    """Force LangChain's env-driven tracer off; we attach our own redacting tracer instead."""
    for name in _AUTO_TRACING_VARS:
        if env.get(name, "").strip().lower() == "true":
            log.warning("%s=true ignored: use SHOPPER_TRACING=langsmith (redacted tracing)", name)
            env[name] = "false"


def redact(value: Any) -> Any:
    """Remove OTPs, phone numbers and secret fields from trace inputs/outputs."""
    if isinstance(value, str):
        return _LONG_DIGITS.sub(REDACTED, value)
    if isinstance(value, Mapping):
        return {k: REDACTED if str(k).lower() in _SECRET_KEYS else redact(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(redact(v) for v in value)
    return value


def run_config(
    settings: TracingSettings,
    *,
    run_id: str,
    thread_id: str,
    tags: Iterable[str] = (),
    metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Config fragment to merge into graph.invoke(config=...). Adds the tracer only when enabled."""
    config: dict[str, Any] = {
        "run_name": RUN_NAME,
        "tags": ["ai-shopper", *tags],
        "metadata": {"run_id": run_id, "thread_id": thread_id, **(metadata or {})},
    }
    if settings.enabled:
        from langchain_core.tracers.langchain import LangChainTracer
        from langsmith import Client

        client = Client(hide_inputs=redact, hide_outputs=redact)
        config["callbacks"] = [LangChainTracer(project_name=settings.project, client=client)]
    return config


def trace_url(config: Mapping[str, Any]) -> str | None:
    """Link to the latest traced run in the LangSmith UI, or None when tracing is off."""
    for callback in config.get("callbacks") or []:
        if getattr(callback, "latest_run", None) is not None:
            try:
                return callback.get_run_url()
            except Exception as error:  # a broken link must never fail the shopping run
                log.warning("could not build LangSmith trace URL: %s", error)
    return None


def flush() -> None:
    """Send pending traces now. The eval grader kills the agent process right after run() returns."""
    from langchain_core.tracers.langchain import wait_for_all_tracers

    wait_for_all_tracers()
