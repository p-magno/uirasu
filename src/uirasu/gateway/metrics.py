"""Structured per-request metrics for the Egress HTTP Gateway (ADR 0003).

Every ``fetch`` produces one ``RequestRecord``: domain, method, status, latency, whether the cache
answered, how many redirects were followed, and the outcome (``"ok"``, ``"http_error"`` for a
non-2xx answer, or the name of the gateway error that refused the request). ``GatewayMetrics``
keeps the most recent ``max_records`` records and running totals, overall and per domain
(requests, outcomes, and HTTP status codes), and passes each record to an optional ``sink`` (a
logger or, later, the telemetry port of ADR 0023). A sink that fails never hides the request's own
result or error: the failure is counted in ``sink_errors`` and kept as ``last_sink_error``. No URL
paths or query strings are recorded, so tokens in URLs never reach logs.

The per-domain counters show which source starts answering ``403`` or ``429``, so it can be dropped
instead of worked around (ADR 0003). They are bounded: at most ``max_domains`` domains are counted
by name, and every later domain shares the ``OVERFLOW_DOMAIN`` bucket, so links to arbitrary hosts
cannot grow memory without limit.
"""

from __future__ import annotations

import math
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass, field

__all__ = ["OVERFLOW_DOMAIN", "GatewayMetrics", "RequestRecord"]

OVERFLOW_DOMAIN = "(other)"
"""Bucket for domains past ``max_domains``; parentheses never appear in a host name."""


@dataclass(frozen=True, slots=True)
class RequestRecord:
    """One gateway request, without its path or query."""

    domain: str
    method: str
    status: int | None
    latency_ms: float
    from_cache: bool
    redirects: int
    outcome: str


def _percentile(sorted_values: list[float], fraction: float) -> float:
    """Nearest-rank percentile of an already sorted, non-empty list."""
    rank = max(1, math.ceil(fraction * len(sorted_values)))
    return sorted_values[rank - 1]


@dataclass(slots=True)
class _DomainCounters:
    """Running counters for one domain (or the overflow bucket)."""

    requests: int = 0
    outcomes: Counter[str] = field(default_factory=Counter)
    statuses: Counter[int] = field(default_factory=Counter)

    def add(self, entry: RequestRecord) -> None:
        self.requests += 1
        self.outcomes[entry.outcome] += 1
        if entry.status is not None:
            self.statuses[entry.status] += 1

    def summary(self) -> dict[str, object]:
        return {
            "requests": self.requests,
            "outcomes": dict(sorted(self.outcomes.items())),
            "statuses": dict(sorted(self.statuses.items())),
        }


@dataclass
class GatewayMetrics:
    """Recent request records, running totals, and an optional sink."""

    max_records: int = 1000
    max_domains: int = 256
    sink: Callable[[RequestRecord], None] | None = None
    _records: deque[RequestRecord] = field(init=False, repr=False)
    _outcomes: Counter[str] = field(default_factory=Counter, repr=False)
    _domains: dict[str, _DomainCounters] = field(default_factory=dict, repr=False)
    _total: int = 0
    _cache_hits: int = 0
    sink_errors: int = 0
    last_sink_error: Exception | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        for name in ("max_records", "max_domains"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive int.")
        self._records = deque(maxlen=self.max_records)

    def record(self, entry: RequestRecord) -> None:
        self._records.append(entry)
        self._outcomes[entry.outcome] += 1
        self._total += 1
        self._cache_hits += entry.from_cache
        self._counters_for(entry.domain).add(entry)
        if self.sink is not None:
            try:
                self.sink(entry)
            except Exception as error:  # counted and kept: a sink never hides the fetch
                self.sink_errors += 1
                self.last_sink_error = error

    def _counters_for(self, domain: str) -> _DomainCounters:
        counters = self._domains.get(domain)
        if counters is None:
            named = len(self._domains) - (OVERFLOW_DOMAIN in self._domains)
            if named >= self.max_domains:
                domain = OVERFLOW_DOMAIN
            counters = self._domains.setdefault(domain, _DomainCounters())
        return counters

    @property
    def records(self) -> tuple[RequestRecord, ...]:
        return tuple(self._records)

    def snapshot(self) -> dict[str, object]:
        """Totals since start, and latency percentiles over the recent records."""
        latencies = sorted(entry.latency_ms for entry in self._records)
        summary: dict[str, object] = {
            "requests": self._total,
            "cache_hits": self._cache_hits,
            "sink_errors": self.sink_errors,
            "outcomes": dict(sorted(self._outcomes.items())),
            "domains": {
                name: counters.summary() for name, counters in sorted(self._domains.items())
            },
        }
        if latencies:
            summary["latency_ms_p50"] = _percentile(latencies, 0.5)
            summary["latency_ms_p95"] = _percentile(latencies, 0.95)
        return summary
