"""Secrets never cross the export boundary (ADR 0023)."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.app.telemetry import InMemoryTracer, trace

pytestmark = pytest.mark.property


@given(
    st.text(),
    st.text(),
    st.text(),
    st.sampled_from(
        ["sk-" + "Z" * 22, "123456789:" + "a" * 32, "ghp_" + "y" * 22, "Bearer abcdefghi"]
    ),
)
def test_secret(prefix: str, suffix: str, key: str, secret: str) -> None:
    tracer = InMemoryTracer()
    attrs = dict.fromkeys(
        [
            key,
            "model",
            "error_type",
            "input_tokens",
            "output_tokens",
            "latency_ms",
            "confidence",
            "cost_usd",
            "schema_error",
            "cache_hit",
            "paused",
            "budget_exhausted",
        ],
        prefix + secret + suffix,
    )
    for reserved in ("name", "parent", "telemetry", "self"):
        attrs.pop(reserved, None)
    with trace("offer", telemetry=tracer, **attrs) as span:
        assert secret not in repr(tracer.spans)
        span.set(**attrs)
    assert secret not in repr(tracer.spans)
