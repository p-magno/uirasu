"""Unit tests for per-domain token buckets and Retry-After (issue #36), with an injected clock."""

from __future__ import annotations

import time
from datetime import UTC, datetime

import pytest

from uirasu.gateway.rate_limit import (
    MAX_RETRY_AFTER_SECONDS,
    RateLimiter,
    parse_retry_after,
    retry_after,
)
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
            ({"max_tracked_domains": 0}, "max_tracked_domains"),
        ],
    )
    def test_invalid_settings(self, kwargs: dict[str, object], message: str) -> None:
        with pytest.raises(ValueError, match=message):
            RateLimiter(**kwargs)  # type: ignore[arg-type]

    def test_default_clock_is_monotonic(self) -> None:
        assert RateLimiter().clock is time.monotonic

    def test_trailing_dots_and_spaces_name_the_same_domain(self) -> None:
        rl, _ = limiter(rate_per_second=10.0, burst=1, per_domain={"API.example.": 0.5})
        assert rl.delay("api.example") == 0.0
        assert rl.delay(" api.example. ") == 2.0

    @pytest.mark.parametrize(("domain", "error"), [(None, TypeError), ("  . ", ValueError)])
    def test_invalid_domain(self, domain: object, error: type[Exception]) -> None:
        rl, _ = limiter()
        with pytest.raises(error, match="domain"):
            rl.delay(domain)  # type: ignore[arg-type]

    def test_concurrent_waiters_each_get_their_own_slot(self) -> None:
        rl, _ = limiter(rate_per_second=1.0, burst=1)
        assert [rl.delay("a.example") for _ in range(4)] == [0.0, 1.0, 2.0, 3.0]

    def test_a_clock_that_steps_back_frees_no_slots(self) -> None:
        rl, clock = limiter(rate_per_second=1.0, burst=2)
        rl.delay("a.example")
        rl.delay("a.example")
        clock.now = 90.0
        assert rl.delay("a.example") == 11.0  # slot after 100 and 101, seen from 90
        clock.now = 100.0
        assert rl.delay("a.example") == 2.0

    def test_idle_domains_are_forgotten_without_changing_behavior(self) -> None:
        rl, clock = limiter(rate_per_second=1.0, burst=1, max_tracked_domains=2)
        for domain in ("a.example", "b.example", "c.example"):
            rl.delay(domain)
        assert len(rl._due) == 3  # all still have a slot in the future
        clock.now += 50
        rl.delay("d.example")
        assert set(rl._due) == {"d.example"}
        assert rl.delay("a.example") == 0.0


@pytest.mark.unit
class TestRetryAfterBlock:
    def test_block_delays_the_domain_until_it_expires(self) -> None:
        rl, clock = limiter(rate_per_second=10.0, burst=5)
        rl.block("a.example", 30)
        assert rl.delay("a.example") == 30.0
        clock.now += 30
        assert rl.delay("a.example") == pytest.approx(0.1)  # paced, no burst after a block

    def test_an_expired_block_leaves_the_domain_free(self) -> None:
        rl, clock = limiter(rate_per_second=10.0, burst=5)
        rl.block("a.example", 30)
        clock.now += 31
        assert rl.delay("a.example") == 0.0

    def test_waiters_after_a_block_do_not_fire_together(self) -> None:
        rl, clock = limiter(rate_per_second=1.0, burst=1)
        rl.block("a.example", 10)
        assert [rl.delay("a.example") for _ in range(5)] == [10.0, 11.0, 12.0, 13.0, 14.0]
        clock.now += 10
        assert rl.delay("a.example") == 5.0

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

    @pytest.mark.parametrize("seconds", [-1, True, "30", float("inf"), float("nan")])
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

    @pytest.mark.parametrize(
        "value", [None, "", "-5", "soon", "1.5", "Sat, 99 Foo 2026", "\u00b2", "\u0661\u0662"]
    )
    def test_unusable_values_are_ignored(self, value: str | None) -> None:
        assert parse_retry_after(value, NOW) is None

    def test_huge_delays_are_capped(self) -> None:
        assert parse_retry_after("9" * 400, NOW) == MAX_RETRY_AFTER_SECONDS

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


@pytest.mark.unit
class TestBoundaries:
    def test_a_wait_equal_to_the_limit_is_allowed(self) -> None:
        rl, _ = limiter(rate_per_second=0.2, burst=1, max_wait_seconds=5)
        rl.delay("a.example")
        assert rl.delay("a.example") == 5.0

    @pytest.mark.parametrize("seconds", [0, 0.5])
    def test_short_blocks_are_accepted(self, seconds: float) -> None:
        rl, _ = limiter(rate_per_second=1.0, burst=1)
        rl.block("a.example", seconds)
        assert rl.delay("a.example") == seconds

    def test_block_uses_the_domain_rate(self) -> None:
        rl, _ = limiter(rate_per_second=1.0, burst=2, per_domain={"a.example": 4.0})
        rl.block("a.example", 10)
        assert rl.delay("a.example") == 10.0

    def test_tracking_exactly_the_limit_forgets_nothing(self) -> None:
        rl, clock = limiter(rate_per_second=1.0, burst=1, max_tracked_domains=2)
        rl.delay("a.example")
        clock.now += 1  # a.example's slot is due exactly now
        rl.delay("b.example")
        assert set(rl._due) == {"a.example", "b.example"}
        rl.delay("c.example")  # over the limit: only slots due later than now stay
        assert set(rl._due) == {"b.example", "c.example"}

    def test_retry_after_reads_http_dates(self) -> None:
        assert retry_after(503, {"Retry-After": "Sat, 12 Dec 2026 12:00:30 GMT"}, NOW) == 30.0


@pytest.mark.unit
@pytest.mark.parametrize(
    ("value", "seconds"),
    [
        ("9" * 4301, MAX_RETRY_AFTER_SECONDS),  # past int()'s digit limit
        ("0" * 4301, 0.0),
        ("0" * 20 + "45", 45.0),
        ("Fri, 31 Dec 9999 23:59:59 GMT", MAX_RETRY_AFTER_SECONDS),
    ],
)
def test_retry_after_extremes_are_capped_not_crashing(value: str, seconds: float) -> None:
    assert parse_retry_after(value, NOW) == seconds
