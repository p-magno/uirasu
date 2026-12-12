"""Structured per-request metrics for the Egress HTTP Gateway (ADR 0003).

Every ``fetch`` produces one ``RequestRecord``: domain, method, status, latency, whether the cache
answered, how many redirects were followed, and the outcome (``"ok"``, ``"http_error"`` for a
non-2xx answer, or the name of the gateway error that refused the request). ``GatewayMetrics``
keeps the most recent ``max_records`` records and running totals, and passes each record to an
optional ``sink`` (a logger or, later, the telemetry port of ADR 0023). A sink that fails never
hides the request's own result or error: the failure is counted in ``sink_errors`` and kept as
``last_sink_error``. No URL paths or query strings are recorded, so tokens in URLs never reach
logs.
"""

from __future__ import annotations

import math
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass, field

__all__ = ["GatewayMetrics", "RequestRecord"]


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


@dataclass
class GatewayMetrics:
    """Recent request records, running totals, and an optional sink."""

    max_records: int = 1000
    sink: Callable[[RequestRecord], None] | None = None
    _records: deque[RequestRecord] = field(init=False, repr=False)
    _outcomes: Counter[str] = field(default_factory=Counter, repr=False)
    _total: int = 0
    _cache_hits: int = 0
    sink_errors: int = 0
    last_sink_error: Exception | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if isinstance(self.max_records, bool) or not isinstance(self.max_records, int):
            raise ValueError("max_records must be a positive int.")
        if self.max_records < 1:
            raise ValueError("max_records must be a positive int.")
        self._records = deque(maxlen=self.max_records)

    def record(self, entry: RequestRecord) -> None:
        self._records.append(entry)
        self._outcomes[entry.outcome] += 1
        self._total += 1
        self._cache_hits += entry.from_cache
        if self.sink is not None:
            try:
                self.sink(entry)
            except Exception as error:  # counted and kept: a sink never hides the fetch
                self.sink_errors += 1
                self.last_sink_error = error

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
        }
        if latencies:
            summary["latency_ms_p50"] = _percentile(latencies, 0.5)
            summary["latency_ms_p95"] = _percentile(latencies, 0.95)
        return summary
