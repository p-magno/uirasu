"""Unit tests for the gateway's structured metrics (issues #37 and #108)."""

from __future__ import annotations

import pytest

from uirasu.gateway.metrics import OVERFLOW_DOMAIN, GatewayMetrics, RequestRecord


def record(
    latency: float,
    outcome: str = "ok",
    *,
    cached: bool = False,
    domain: str = "shop.example",
    status: int | None = 200,
) -> RequestRecord:
    return RequestRecord(
        domain=domain,
        method="GET",
        status=status,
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
            "domains": {},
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

    def test_counts_requests_outcomes_and_statuses_per_domain(self) -> None:
        metrics = GatewayMetrics()
        metrics.record(record(1.0, domain="api.shop.example"))
        metrics.record(record(1.0, "http_error", domain="api.shop.example", status=403))
        metrics.record(record(1.0, "http_error", domain="api.shop.example", status=403))
        metrics.record(record(1.0, "TransportError", domain="feed.example", status=None))
        assert metrics.snapshot()["domains"] == {
            "api.shop.example": {
                "requests": 3,
                "outcomes": {"http_error": 2, "ok": 1},
                "statuses": {200: 1, 403: 2},
            },
            "feed.example": {
                "requests": 1,
                "outcomes": {"TransportError": 1},
                "statuses": {},
            },
        }

    def test_per_domain_counters_are_not_bounded_by_max_records(self) -> None:
        metrics = GatewayMetrics(max_records=1)
        for _ in range(3):
            metrics.record(record(1.0, domain="a.example"))
        assert metrics.snapshot()["domains"]["a.example"]["requests"] == 3

    def test_domains_past_the_limit_share_the_overflow_bucket(self) -> None:
        metrics = GatewayMetrics(max_domains=2)
        for domain in ("a.example", "b.example", "c.example", "d.example", "a.example"):
            metrics.record(record(1.0, domain=domain))
        domains = metrics.snapshot()["domains"]
        assert list(domains) == [OVERFLOW_DOMAIN, "a.example", "b.example"]
        assert domains["a.example"]["requests"] == 2
        assert domains[OVERFLOW_DOMAIN]["requests"] == 2

    def test_snapshot_counters_are_copies(self) -> None:
        metrics = GatewayMetrics()
        metrics.record(record(1.0))
        metrics.snapshot()["domains"]["shop.example"]["outcomes"]["ok"] = 99
        assert metrics.snapshot()["domains"]["shop.example"]["outcomes"] == {"ok": 1}

    @pytest.mark.parametrize("size", [0, -1, True, 2.5])
    def test_invalid_domain_limit(self, size: object) -> None:
        with pytest.raises(ValueError, match="max_domains"):
            GatewayMetrics(max_domains=size)  # type: ignore[arg-type]


@pytest.mark.unit
def test_a_failing_sink_is_counted_not_raised() -> None:
    def broken(_: RequestRecord) -> None:
        raise OSError("log disk full")

    metrics = GatewayMetrics(sink=broken)
    metrics.record(record(1.0))
    assert (metrics.sink_errors, str(metrics.last_sink_error)) == (1, "log disk full")
    assert metrics.snapshot()["requests"] == 1
