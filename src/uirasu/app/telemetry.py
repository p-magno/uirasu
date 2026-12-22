"""Offer tracing boundary (ADR 0023). Only sanitized attributes reach a port."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from contextlib import AbstractContextManager, ExitStack, contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass, field
from decimal import Decimal
from time import perf_counter
from typing import Protocol

from uirasu.app.log import REDACTED, redact

_NAMES = frozenset({"offer", "normalize", "classify", "publish", "enrich", "llm", "tfidf"})
_NUMBERS = frozenset({"input_tokens", "output_tokens", "latency_ms", "confidence", "cost_usd"})
_FLAGS = frozenset({"schema_error", "cache_hit", "budget_exhausted", "paused"})
# A key embedded in an identifier can lack the word boundary used by log.redact.
_KEY = re.compile(r"(?:sk|pk|rk)-[\w-]{16,}|(?:ph[cx]|gh[pousr])_\w{16,}|\d{6}:[\w-]{30,}")


class Span(Protocol):
    @property
    def ref(self) -> object: ...
    def set(self, **attributes: object) -> None: ...


class TelemetryPort(Protocol):
    def span(
        self, name: str, *, parent: object = None, **attributes: object
    ) -> AbstractContextManager[Span]: ...


class _Null:
    ref = None

    def set(self, **attributes: object) -> None:
        pass


_NULL = _Null()


class NoopTelemetry:
    def span(
        self, name: str, *, parent: object = None, **attributes: object
    ) -> AbstractContextManager[Span]:
        return nullcontext(_NULL)


@dataclass(frozen=True, slots=True)
class _Record:
    name: str
    parent: object
    attributes: dict[str, object]
    ref: object = field(default_factory=object)

    def set(self, **attributes: object) -> None:
        self.attributes.update(attributes)


class InMemoryTracer:
    def __init__(self) -> None:
        self.spans: list[_Record] = []

    def span(
        self, name: str, *, parent: object = None, **attributes: object
    ) -> AbstractContextManager[Span]:
        record = _Record(name, parent, attributes)
        self.spans.append(record)
        return nullcontext(record)


def _clean(attributes: dict[str, object]) -> dict[str, object]:
    clean = {}
    for key, value in attributes.items():
        if key in {"model", "error_type"} and isinstance(value, str):
            text = redact(value)
            clean[key] = (
                text
                if re.fullmatch(r"[\w.-]+(?:[/:][\w.-]+)*", text) and not _KEY.search(text)
                else REDACTED
            )
        elif (key in _NUMBERS and type(value) in (float, int, Decimal)) or (
            key in _FLAGS and isinstance(value, bool)
        ):
            clean[key] = value
    return clean


@dataclass(slots=True)
class OfferTrace:
    port: TelemetryPort
    ref: object = None
    warned: bool = False

    def warn(self) -> None:
        if not self.warned:
            self.warned = True
            logging.getLogger(__name__).warning("Tracing failed, continuing delivery")


@dataclass(frozen=True, slots=True)
class _Active:
    session: OfferTrace
    target: Span
    ref: object

    def set(self, **attributes: object) -> None:
        try:
            clean = _clean(attributes)
            self.target.set(**clean)
        except BaseException:
            self.session.warn()


_current: ContextVar[_Active | None] = ContextVar("offer_trace", default=None)


def offer_ref() -> OfferTrace | None:
    active = _current.get()
    return active.session if active else None


def annotate(**attributes: object) -> None:
    active = _current.get()
    if active:
        active.set(**attributes)


def _open(
    stack: ExitStack,
    session: OfferTrace,
    name: str,
    parent: object,
    attributes: dict[str, object],
) -> _Active:
    try:
        clean = _clean(attributes)
        scope = session.port.span(name, parent=parent, **clean)
        target = stack.enter_context(scope)
        ref = target.ref
        if name == "offer":
            session.ref = ref
        return _Active(session, target, ref)
    except BaseException:
        session.warn()
        return _Active(session, _NULL, parent)


@contextmanager
def trace(
    name: str,
    *,
    telemetry: TelemetryPort | None = None,
    parent: object = None,
    **attributes: object,
) -> Iterator[Span]:
    """Keep the application exception away from the exporter, even on cancellation."""
    previous = _current.get()
    if isinstance(parent, OfferTrace):
        session = parent
        parent = session.ref
    elif telemetry is None and previous:
        session = previous.session
        parent = previous.ref
    elif telemetry is None or isinstance(telemetry, NoopTelemetry):
        yield _NULL
        return
    else:
        session = OfferTrace(telemetry)
    if name not in _NAMES:
        yield _NULL
        return
    stack = ExitStack()
    active = _open(stack, session, name, parent, attributes)
    token = _current.set(active)
    started = perf_counter()
    try:
        yield active
    except BaseException as error:
        active.set(error_type=type(error).__name__)
        raise  # application error
    finally:
        _current.reset(token)
        if name in {"llm", "tfidf", "publish"}:
            active.set(latency_ms=(perf_counter() - started) * 1000)
        try:
            stack.close()
        except BaseException:
            session.warn()
