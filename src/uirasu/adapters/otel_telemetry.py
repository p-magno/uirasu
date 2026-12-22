"""Private, opt-in OTLP/HTTP provider (ADR 0023)."""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from threading import Thread
from typing import TYPE_CHECKING

from uirasu import __version__
from uirasu.app.telemetry import NoopTelemetry, Span, TelemetryPort

if TYPE_CHECKING:
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.trace import Span as NativeSpan
    from opentelemetry.trace import Tracer

_log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _Handle:
    ref: NativeSpan

    def set(self, **attributes: object) -> None:
        for key, value in attributes.items():
            if isinstance(value, Decimal):
                value = float(value)
            if isinstance(value, (str, int, float)):
                self.ref.set_attribute(key, value)


@dataclass(frozen=True, slots=True)
class _Otel:
    tracer: Tracer

    @contextmanager
    def span(self, name: str, *, parent: object = None, **attributes: object) -> Iterator[Span]:
        from opentelemetry.context import Context
        from opentelemetry.trace import Span as NativeSpan
        from opentelemetry.trace import set_span_in_context

        context = Context()
        if isinstance(parent, NativeSpan):
            context = set_span_in_context(parent, context)
        native = self.tracer.start_span(
            name, context=context, record_exception=False, set_status_on_exception=False
        )
        try:
            handle = _Handle(native)
            handle.set(**attributes)
            yield handle
        finally:
            native.end()


def _provider(endpoint: str) -> TracerProvider:
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    resource = Resource({"service.name": "uirasu", "service.version": __version__})
    provider = TracerProvider(resource=resource, shutdown_on_exit=False)
    exporter = OTLPSpanExporter(endpoint=endpoint, timeout=1)
    provider.add_span_processor(
        BatchSpanProcessor(
            exporter, max_queue_size=1024, max_export_batch_size=128, schedule_delay_millis=500
        )
    )
    return provider


def _shutdown(provider: TracerProvider) -> None:
    try:
        provider.shutdown()
    except Exception:
        _log.warning("Trace shutdown failed")


@contextmanager
def configured() -> Iterator[TelemetryPort]:
    """Never use the SDK's default localhost endpoint or global provider."""
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "").strip()
    base = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
    if not endpoint and not base:
        yield NoopTelemetry()
        return
    try:
        provider = _provider(endpoint or base.rstrip("/") + "/v1/traces")
        port = _Otel(provider.get_tracer("uirasu"))
    except ImportError:
        _log.warning("Tracing disabled. Install uirasu[observability] for OTLP export.")
    except Exception:
        _log.warning("Tracing disabled. Check OTLP settings.")
    else:
        try:
            yield port
        finally:
            # SDK shutdown may wait on a full queue or a stalled resolver.
            worker = Thread(target=_shutdown, args=(provider,), daemon=True)
            worker.start()
            worker.join(timeout=1.5)
        return
    yield NoopTelemetry()
