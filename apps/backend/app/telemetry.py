"""Optional OpenTelemetry export, off unless ``NEXUS_OTLP_ENDPOINT`` is set.

One span per finished run, tool call and model response, with ids, names, states and durations only: never prompts,
replies, tool inputs or outputs.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

log = logging.getLogger("nexus.telemetry")

_ATTRIBUTES = {
    "run.completed": ("steps",),
    "run.failed": ("code",),
    "run.cancelled": (),
    "tool.execution.completed": ("tool", "duration_ms"),
    "tool.execution.failed": ("tool", "code", "duration_ms"),
    "provider.response.received": ("connection_id", "kind", "chars", "duration_ms"),
}


def listener(tracer: Any) -> Callable[[dict[str, Any]], None]:
    def on_event(wire: dict[str, Any]) -> None:
        names = _ATTRIBUTES.get(wire.get("event_type", ""))
        if names is None:
            return
        payload = wire.get("payload") or {}
        attributes = {f"nexus.{n}": payload[n] for n in names if payload.get(n) is not None}
        for key in ("run_id", "agent_id", "organization_id", "source_runtime"):
            if wire.get(key):
                attributes[f"nexus.{key}"] = wire[key]
        duration_ns = int(payload.get("duration_ms") or 0) * 1_000_000
        end = _now_ns()
        span = tracer.start_span(wire["event_type"], start_time=end - duration_ns, attributes=attributes)
        span.end(end_time=end)

    return on_event


def _now_ns() -> int:
    import time

    return time.time_ns()


def setup(endpoint: str) -> tuple[Callable[[dict[str, Any]], None], Callable[[], None]] | None:
    """(event listener, shutdown) for the configured collector, or None when the packages are missing."""
    try:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError:
        log.warning("NEXUS_OTLP_ENDPOINT is set but the otel extra is not installed")
        return None
    provider = TracerProvider(resource=Resource.create({"service.name": "nexus-backend"}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
    return listener(provider.get_tracer("nexus")), provider.shutdown
