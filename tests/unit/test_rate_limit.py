"""Unit tests for per-domain token buckets and Retry-After (issue #36), with an injected clock."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from uirasu.gateway.rate_limit import RateLimiter, parse_retry_after, retry_after
from uirasu.ports.http_client import RateLimitExhaustedError

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def limiter(**kwargs: object) -> tuple[RateLimiter, Clock]:
    clock = Clock()
    return RateLimiter(clock=clock, **kwargs), clock  # type: ignore[arg-type]


@pytest.mark.unit
class TestTokenBucket:
    def test_burst_then_one_request_per_interval(self) -> None:
        rl, _ = limiter(rate_per_second=2.0, burst=2)
        assert [rl.delay("shop.example") for _ in range(4)] == [0.0, 0.0, 0.5, 1.0]

    def test_tokens_refill_with_time_up_to_the_burst(self) -> None:
        rl, clock = limiter(rate_per_second=1.0, burst=2)
        rl.delay("a.example")
        rl.delay("a.example")
        clock.now += 10  # refills to the burst, never above it
        assert [rl.delay("a.example") for _ in range(3)] == [0.0, 0.0, 1.0]

    def test_domains_are_independent_and_case_insensitive(self) -> None:
        rl, _ = limiter(rate_per_second=1.0, burst=1)
        assert rl.delay("A.example") == 0.0
        assert rl.delay("a.EXAMPLE") == 1.0
        assert rl.delay("b.example") == 0.0

    def test_per_domain_rates(self) -> None:
        rl, _ = limiter(rate_per_second=1.0, burst=1, per_domain={"API.example": 4.0})
        rl.delay("api.example")
        assert rl.delay("api.example") == 0.25
        rl.delay("slow.example")
        assert rl.delay("slow.example") == 1.0

    def test_wait_beyond_the_limit_raises_and_takes_nothing(self) -> None:
        rl, _ = limiter(rate_per_second=0.1, burst=1, max_wait_seconds=5)
        rl.delay("a.example")
        with pytest.raises(RateLimitExhaustedError) as caught:
            rl.delay("a.example", url="https://a.example/x")
        assert caught.value.url == "https://a.example/x"
        assert caught.value.retry_after_seconds == pytest.approx(10.0)
        with pytest.raises(RateLimitExhaustedError) as again:
            rl.delay("a.example")
        assert again.value.retry_after_seconds == pytest.approx(10.0)  # no token was taken
        assert again.value.url == "https://a.example/"

    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"rate_per_second": 0}, "rate_per_second"),
            ({"rate_per_second": float("nan")}, "rate_per_second"),
            ({"rate_per_second": True}, "rate_per_second"),
            ({"burst": 0}, "burst"),
            ({"burst": 1.5}, "burst"),
            ({"per_domain": {"a.example": -1}}, "a.example"),
            ({"max_wait_seconds": 0}, "max_wait_seconds"),
        ],
    )
    def test_invalid_settings(self, kwargs: dict[str, object], message: str) -> None:
        with pytest.raises(ValueError, match=message):
            RateLimiter(**kwargs)  # type: ignore[arg-type]

    def test_default_clock_is_monotonic(self) -> None:
        assert RateLimiter().delay("a.example") == 0.0


@pytest.mark.unit
class TestRetryAfterBlock:
    def test_block_delays_the_domain_until_it_expires(self) -> None:
        rl, clock = limiter(rate_per_second=10.0, burst=5)
        rl.block("a.example", 30)
        assert rl.delay("a.example") == 30.0
        clock.now += 30
        assert rl.delay("a.example") == 0.0

    def test_a_shorter_block_never_shortens_a_longer_one(self) -> None:
        rl, _ = limiter(rate_per_second=10.0, burst=5)
        rl.block("a.example", 50)
        rl.block("a.example", 5)
        assert rl.delay("a.example") == 50.0

    def test_block_beyond_the_limit_raises(self) -> None:
        rl, _ = limiter(max_wait_seconds=60)
        rl.block("a.example", 3600)
        with pytest.raises(RateLimitExhaustedError):
            rl.delay("a.example")

    @pytest.mark.parametrize("seconds", [-1, True, "30"])
    def test_invalid_block(self, seconds: object) -> None:
        rl, _ = limiter()
        with pytest.raises(ValueError, match="seconds"):
            rl.block("a.example", seconds)  # type: ignore[arg-type]


@pytest.mark.unit
class TestParseRetryAfter:
    @pytest.mark.parametrize(
        ("value", "seconds"),
        [
            ("120", 120.0),
            (" 0 ", 0.0),
            ("Sat, 12 Dec 2026 12:01:30 GMT", 90.0),
            ("Sat, 12 Dec 2026 11:00:00 GMT", 0.0),  # in the past
        ],
    )
    def test_delta_seconds_and_http_dates(self, value: str, seconds: float) -> None:
        assert parse_retry_after(value, NOW) == seconds

    @pytest.mark.parametrize("value", [None, "", "-5", "soon", "1.5", "Sat, 99 Foo 2026"])
    def test_unusable_values_are_ignored(self, value: str | None) -> None:
        assert parse_retry_after(value, NOW) is None

    def test_naive_date_is_read_as_gmt(self) -> None:
        assert parse_retry_after("Sat, 12 Dec 2026 12:00:10", NOW) == 10.0


@pytest.mark.unit
class TestRetryDecision:
    @pytest.mark.parametrize("status", [429, 503])
    def test_429_and_503_with_retry_after_are_retryable(self, status: int) -> None:
        assert retry_after(status, {"Retry-After": "7"}, NOW) == 7.0
        assert retry_after(status, {"retry-after": "7"}, NOW) == 7.0

    def test_without_a_usable_retry_after_nothing_is_retried(self) -> None:
        assert retry_after(429, {}, NOW) is None
        assert retry_after(503, {"Retry-After": "later"}, NOW) is None

    @pytest.mark.parametrize("status", [403, 401, 404, 500, 200])
    def test_blocks_and_other_statuses_are_never_retried(self, status: int) -> None:
        """ADR 0003: a 403 (often a CAPTCHA wall) is never retried or worked around."""
        assert retry_after(status, {"Retry-After": "1"}, NOW) is None
