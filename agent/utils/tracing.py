"""Tracing — see docs/ARCHITECTURE §12.4. Backends: Phoenix (local Docker, OpenTelemetry) or LangSmith (cloud). Opt-in, redacted."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
from collections.abc import Callable, Iterable, Iterator, Mapping, MutableMapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from agent.settings import Config, load_settings

log = logging.getLogger(__name__)

RUN_NAME = "ai-shopper-run"
REDACTED = "[redacted]"

# OTPs (6 digits) and phones (10) standing alone; prices stay under 6 digits; digits inside ids/hashes are kept.
_LONG_DIGITS = re.compile(r"(?<![0-9A-Za-z])\d{6,}(?![0-9A-Za-z])")
_SECRET_KEYS = {"otp", "phone", "api_key", "password", "token"}
# LangChain's env-driven tracer would bypass redaction.
_AUTO_TRACING_VARS = ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING")

Backend = Literal["phoenix", "langsmith"]


@dataclass(frozen=True)
class TracingSettings:
    enabled: bool
    project: str
    reason: str
    api_key: str | None = field(default=None, repr=False)
    backend: Backend | None = None
    endpoint: str | None = None


def settings_from_env(env: Mapping[str, str] | None = None) -> TracingSettings:
    """`env=None`: process environment + `.env` via agent.settings."""
    return settings_from_config(load_settings(env))


def settings_from_config(config: Config) -> TracingSettings:
    if config.tracing == "phoenix":
        return TracingSettings(True, config.phoenix_project, "enabled", backend="phoenix", endpoint=config.phoenix_endpoint)
    project = config.langsmith_project
    if config.tracing != "langsmith":
        return TracingSettings(False, project, "SHOPPER_TRACING is not 'langsmith' or 'phoenix'")
    if not config.langsmith_api_key or not config.langsmith_api_key.get_secret_value():
        return TracingSettings(False, project, "LANGSMITH_API_KEY is not set")
    return TracingSettings(True, project, "enabled", config.langsmith_api_key.get_secret_value(), backend="langsmith")


def disable_auto_tracing(env: MutableMapping[str, str] = os.environ) -> None:
    for name in _AUTO_TRACING_VARS:
        if env.get(name, "").strip().lower() == "true":
            log.warning("%s=true ignored: use SHOPPER_TRACING (redacted tracing)", name)
            env[name] = "false"


def redact(value: Any) -> Any:
    if isinstance(value, str):
        return _LONG_DIGITS.sub(REDACTED, value)
    if isinstance(value, Mapping):
        return {k: REDACTED if str(k).lower() in _SECRET_KEYS else redact(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(redact(v) for v in value)
    return value


# ---------------------------------------------------------------------------
# Phoenix (OpenTelemetry + OpenInference LangChain instrumentation)
# ---------------------------------------------------------------------------

_phoenix: dict[str, Any] = {}  # process-wide: the instrumentor patches LangChain once


class RedactingSpanExporter:
    """Wraps an OpenTelemetry exporter; every span attribute goes through `redact` before it leaves the process."""

    def __init__(self, inner: Any):
        self.inner = inner

    def export(self, spans: Sequence[Any]) -> Any:
        from opentelemetry.sdk.trace import ReadableSpan

        cleaned = [
            ReadableSpan(name=s.name, context=s.context, parent=s.parent, resource=s.resource,
                         attributes=redact(dict(s.attributes or {})), events=s.events, links=s.links, kind=s.kind,
                         status=s.status, start_time=s.start_time, end_time=s.end_time,
                         instrumentation_scope=s.instrumentation_scope)
            for s in spans
        ]
        return self.inner.export(cleaned)

    def shutdown(self) -> None:
        self.inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self.inner.force_flush(timeout_millis)


def setup_phoenix(settings: TracingSettings, exporter: Any = None, *, batch: bool = True) -> Any:
    """Instrument LangChain once per process and send redacted spans to Phoenix. Returns the tracer provider."""
    if "provider" in _phoenix:
        return _phoenix["provider"]
    from openinference.instrumentation.langchain import LangChainInstrumentor
    from openinference.semconv.resource import ResourceAttributes
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor

    provider = TracerProvider(resource=Resource({ResourceAttributes.PROJECT_NAME: settings.project}))
    inner = exporter or OTLPSpanExporter(endpoint=settings.endpoint)
    processor = BatchSpanProcessor if batch else SimpleSpanProcessor
    provider.add_span_processor(processor(RedactingSpanExporter(inner)))
    instrumentor = LangChainInstrumentor()
    instrumentor.instrument(tracer_provider=provider)
    _phoenix.update(provider=provider, instrumentor=instrumentor, endpoint=settings.endpoint)
    return provider


def shutdown_phoenix() -> None:
    """Undo `setup_phoenix` (tests)."""
    if "provider" in _phoenix:
        _phoenix["instrumentor"].uninstrument()
        _phoenix["provider"].shutdown()
        _phoenix.clear()


Recorder = Callable[..., None]


def _noop(**_: Any) -> None:
    return None


def _otel_attributes(kind: str | None, values: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"openinference.span.kind": kind} if kind else {}
    for key, value in values.items():
        if value is None:
            continue
        key = key.replace("__", ".")  # input__value → input.value (keyword-friendly)
        out[key] = value if isinstance(value, (str, int, float, bool)) else json.dumps(value, default=str,
                                                                                         ensure_ascii=False)
    return out


@contextlib.contextmanager
def span(name: str, kind: str | None = "CHAIN", **attributes: Any) -> Iterator[Recorder]:
    """A named Phoenix span under the current one (no-op when Phoenix is off). Yields `record(**attributes)`.

    Exceptions don't mark it failed: LangGraph's interrupt is raised through it on purpose.
    """
    if "provider" not in _phoenix:
        yield _noop
        return
    from openinference.instrumentation.langchain import get_current_span
    from opentelemetry import trace

    # LangChain node spans are not the OTel "current" span while a node runs; parent to the active node explicitly.
    node = get_current_span()
    parent = trace.set_span_in_context(node) if node is not None else None
    tracer = trace.get_tracer("ai-shopper", tracer_provider=_phoenix["provider"])
    with tracer.start_as_current_span(name, context=parent, attributes=_otel_attributes(kind, attributes),
                                      record_exception=False, set_status_on_exception=False) as current:
        yield lambda **values: current.set_attributes(_otel_attributes(None, values))


@contextlib.contextmanager
def session(settings: TracingSettings, thread_id: str, message: str = "") -> Iterator[Recorder]:
    """One root span for the whole run, so resumes after OTP/approval stay in the same trace; grouped by thread id."""
    if settings.enabled and settings.backend == "phoenix":
        from openinference.instrumentation import using_session

        setup_phoenix(settings)
        with using_session(thread_id), span(RUN_NAME, "AGENT", input__value=message) as record:
            yield record
    else:
        yield _noop


# ---------------------------------------------------------------------------
# Per-run config, link and flush (both backends)
# ---------------------------------------------------------------------------


def run_config(
    settings: TracingSettings,
    *,
    run_id: str,
    thread_id: str,
    tags: Iterable[str] = (),
    metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    config: dict[str, Any] = {
        # Phoenix: the run's root span comes from session(); each invoke/resume is a "graph" child under it.
        "run_name": "graph" if settings.enabled and settings.backend == "phoenix" else RUN_NAME,
        "tags": ["ai-shopper", *tags],
        "metadata": {"run_id": run_id, "thread_id": thread_id, **(metadata or {})},
    }
    if settings.enabled and settings.backend == "langsmith":
        from langchain_core.tracers.langchain import LangChainTracer
        from langsmith import Client

        client = Client(api_key=settings.api_key, hide_inputs=redact, hide_outputs=redact)
        config["callbacks"] = [LangChainTracer(project_name=settings.project, client=client)]
    elif settings.enabled and settings.backend == "phoenix":
        setup_phoenix(settings)
    return config


def trace_url(config: Mapping[str, Any]) -> str | None:
    for callback in config.get("callbacks") or []:
        if getattr(callback, "latest_run", None) is not None:
            try:
                return callback.get_run_url()
            except Exception as error:  # a broken link must never fail the shopping run
                log.warning("could not build LangSmith trace URL: %s", error)
    if "endpoint" in _phoenix:
        return _phoenix["endpoint"].split("/v1/")[0] + "/projects"
    return None


def flush() -> None:
    """The grader kills the process right after run() returns; send pending traces first."""
    from langchain_core.tracers.langchain import wait_for_all_tracers

    wait_for_all_tracers()
    if "provider" in _phoenix:
        _phoenix["provider"].force_flush()
