"""Property-based tests for the gateway's per-domain counters (issue #108)."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.gateway.metrics import OVERFLOW_DOMAIN, GatewayMetrics, RequestRecord

_RECORDS = st.lists(
    st.builds(
        RequestRecord,
        domain=st.sampled_from(["a.example", "b.example", "c.example", "d.example", ""]),
        method=st.just("GET"),
        status=st.one_of(st.none(), st.sampled_from([200, 304, 403, 404, 429, 503])),
        latency_ms=st.floats(min_value=0, max_value=10_000),
        from_cache=st.booleans(),
        redirects=st.integers(min_value=0, max_value=5),
        outcome=st.sampled_from(["ok", "http_error", "TransportError", "SsrfViolationError"]),
    ),
    max_size=60,
)


@pytest.mark.property
@given(records=_RECORDS, max_domains=st.integers(min_value=1, max_value=6))
def test_per_domain_counters_add_up_to_the_totals(
    records: list[RequestRecord], max_domains: int
) -> None:
    metrics = GatewayMetrics(max_records=5, max_domains=max_domains)
    for entry in records:
        metrics.record(entry)
    snapshot = metrics.snapshot()
    domains = snapshot["domains"]
    assert sum(d["requests"] for d in domains.values()) == snapshot["requests"] == len(records)
    for counters in domains.values():
        assert sum(counters["outcomes"].values()) == counters["requests"]
        assert sum(counters["statuses"].values()) <= counters["requests"]
    named = [name for name in domains if name != OVERFLOW_DOMAIN]
    assert len(named) <= max_domains
