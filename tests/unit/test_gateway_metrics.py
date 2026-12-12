"""Unit tests for the gateway's structured metrics (issue #37)."""

from __future__ import annotations

import pytest

from uirasu.gateway.metrics import GatewayMetrics, RequestRecord


def record(latency: float, outcome: str = "ok", *, cached: bool = False) -> RequestRecord:
    return RequestRecord(
        domain="shop.example",
        method="GET",
        status=200,
        latency_ms=latency,
        from_cache=cached,
        redirects=0,
        outcome=outcome,
    )


@pytest.mark.unit
class TestGatewayMetrics:
    def test_empty_snapshot(self) -> None:
        assert GatewayMetrics().snapshot() == {
            "requests": 0,
            "cache_hits": 0,
            "sink_errors": 0,
            "outcomes": {},
        }

    def test_totals_outcomes_and_percentiles(self) -> None:
        metrics = GatewayMetrics()
        for latency in range(1, 101):
            metrics.record(record(float(latency), cached=latency % 10 == 0))
        metrics.record(record(500.0, "RobotsDisallowedError"))
        snapshot = metrics.snapshot()
        assert snapshot["requests"] == 101
        assert snapshot["cache_hits"] == 10
        assert snapshot["outcomes"] == {"RobotsDisallowedError": 1, "ok": 100}
        assert (snapshot["latency_ms_p50"], snapshot["latency_ms_p95"]) == (51.0, 96.0)

    def test_records_are_bounded_but_totals_are_not(self) -> None:
        metrics = GatewayMetrics(max_records=2)
        for latency in (1.0, 2.0, 3.0):
            metrics.record(record(latency))
        assert [r.latency_ms for r in metrics.records] == [2.0, 3.0]
        assert metrics.snapshot()["requests"] == 3
        assert metrics.snapshot()["latency_ms_p50"] == 2.0

    def test_each_record_reaches_the_sink(self) -> None:
        seen: list[RequestRecord] = []
        metrics = GatewayMetrics(sink=seen.append)
        metrics.record(record(1.0))
        assert seen == [record(1.0)]

    @pytest.mark.parametrize("size", [0, True, 2.5])
    def test_invalid_size(self, size: object) -> None:
        with pytest.raises(ValueError, match="max_records"):
            GatewayMetrics(max_records=size)  # type: ignore[arg-type]


@pytest.mark.unit
def test_a_failing_sink_is_counted_not_raised() -> None:
    def broken(_: RequestRecord) -> None:
        raise OSError("log disk full")

    metrics = GatewayMetrics(sink=broken)
    metrics.record(record(1.0))
    assert (metrics.sink_errors, str(metrics.last_sink_error)) == (1, "log disk full")
    assert metrics.snapshot()["requests"] == 1
