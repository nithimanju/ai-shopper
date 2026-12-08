"""LangSmith tracing — see ARCHITECTURE §12.4."""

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

# OTPs (6 digits) and phones (10); prices stay under 6 digits.
_LONG_DIGITS = re.compile(r"(?<!\d)\d{6,}(?!\d)")
_SECRET_KEYS = {"otp", "phone", "api_key", "password", "token"}
# LangChain's env-driven tracer would bypass redaction.
_AUTO_TRACING_VARS = ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING")


@dataclass(frozen=True)
class TracingSettings:
    enabled: bool
    project: str
    reason: str


def settings_from_env(env: Mapping[str, str] = os.environ) -> TracingSettings:
    project = env.get("LANGSMITH_PROJECT") or DEFAULT_PROJECT
    if env.get("SHOPPER_TRACING", "").strip().lower() != "langsmith":
        return TracingSettings(False, project, "SHOPPER_TRACING is not 'langsmith'")
    if not env.get("LANGSMITH_API_KEY"):
        return TracingSettings(False, project, "LANGSMITH_API_KEY is not set")
    return TracingSettings(True, project, "enabled")


def disable_auto_tracing(env: MutableMapping[str, str] = os.environ) -> None:
    for name in _AUTO_TRACING_VARS:
        if env.get(name, "").strip().lower() == "true":
            log.warning("%s=true ignored: use SHOPPER_TRACING=langsmith (redacted tracing)", name)
            env[name] = "false"


def redact(value: Any) -> Any:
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
    for callback in config.get("callbacks") or []:
        if getattr(callback, "latest_run", None) is not None:
            try:
                return callback.get_run_url()
            except Exception as error:  # a broken link must never fail the shopping run
                log.warning("could not build LangSmith trace URL: %s", error)
    return None


def flush() -> None:
    """The grader kills the process right after run() returns; send pending traces first."""
    from langchain_core.tracers.langchain import wait_for_all_tracers

    wait_for_all_tracers()
