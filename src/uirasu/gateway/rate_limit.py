"""Per-domain token-bucket rate limiting and Retry-After handling (ADR 0003).

``RateLimiter`` keeps one token bucket per domain (case-insensitive host): ``rate_per_second``
tokens refill continuously up to ``burst``. ``delay(domain)`` takes a token and says how long the
caller must wait before sending; nothing here sleeps, so tests drive it with an injected clock and
the ``aiohttp`` adapter awaits ``asyncio.sleep(delay)``. A wait longer than ``max_wait_seconds``
raises ``RateLimitExhaustedError`` instead of queueing forever.

A server's ``Retry-After`` (seconds or an HTTP date) blocks the domain until then. ``retry_after``
for a response decides whether a request may be tried again: only 429 and 503 with a usable
``Retry-After`` can be; **403 and every other status are never retried**, so a block or a CAPTCHA is
never worked around (ADR 0003).
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

from uirasu.ports.http_client import RateLimitExhaustedError

__all__ = ["RETRYABLE_STATUSES", "RateLimiter", "parse_retry_after", "retry_after"]

RETRYABLE_STATUSES = frozenset({429, 503})


def _positive(value: object, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise ValueError(f"{what} must be a finite number.")
    if value <= 0:
        raise ValueError(f"{what} must be greater than zero.")
    return float(value)


def parse_retry_after(value: str | None, now: datetime) -> float | None:
    """Seconds to wait from a ``Retry-After`` value (delta-seconds or HTTP-date), or ``None``.

    A date in the past means 0; anything unparseable means ``None`` (the header is ignored).
    """
    if value is None:
        return None
    text = value.strip()
    if text.isdigit():
        return float(int(text))
    try:
        when = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)  # RFC 9110 dates are GMT
    return max(0.0, (when - now).total_seconds())


def retry_after(status: int, headers: Mapping[str, str], now: datetime) -> float | None:
    """Seconds after which a response may be retried, or ``None`` when it must not be retried.

    Only 429 and 503 with a usable ``Retry-After`` are retryable. 403 (a block, often a CAPTCHA)
    and every other status return ``None``: the gateway never retries or works around them.
    """
    if status not in RETRYABLE_STATUSES:
        return None
    header = next((v for k, v in headers.items() if k.lower() == "retry-after"), None)
    return parse_retry_after(header, now)


@dataclass
class _Bucket:
    tokens: float
    updated: float
    blocked_until: float = 0.0


@dataclass
class RateLimiter:
    """Token buckets per domain; ``clock`` is a monotonic time source in seconds."""

    rate_per_second: float = 1.0
    burst: int = 1
    per_domain: Mapping[str, float] = field(default_factory=dict)
    max_wait_seconds: float = 60.0
    clock: Callable[[], float] = time.monotonic
    _buckets: dict[str, _Bucket] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        _positive(self.rate_per_second, "rate_per_second")
        if isinstance(self.burst, bool) or not isinstance(self.burst, int) or self.burst < 1:
            raise ValueError("burst must be a positive int.")
        self.per_domain = {
            domain.lower(): _positive(rate, f"rate for {domain}")
            for domain, rate in dict(self.per_domain).items()
        }
        _positive(self.max_wait_seconds, "max_wait_seconds")

    def _rate(self, domain: str) -> float:
        return self.per_domain.get(domain, self.rate_per_second)

    def _bucket(self, domain: str, now: float) -> _Bucket:
        bucket = self._buckets.get(domain)
        if bucket is None:
            bucket = self._buckets[domain] = _Bucket(tokens=float(self.burst), updated=now)
        else:
            elapsed = max(0.0, now - bucket.updated)
            bucket.tokens = min(float(self.burst), bucket.tokens + elapsed * self._rate(domain))
            bucket.updated = now
        return bucket

    def delay(self, domain: str, *, url: str | None = None) -> float:
        """Take a token for ``domain`` and return the seconds to wait before sending.

        Raises:
            RateLimitExhaustedError: if the wait (token or ``Retry-After`` block) exceeds
                ``max_wait_seconds``; nothing is taken in that case.
        """
        key = domain.lower()
        now = self.clock()
        bucket = self._bucket(key, now)
        token_wait = 0.0 if bucket.tokens >= 1 else (1 - bucket.tokens) / self._rate(key)
        wait = max(token_wait, bucket.blocked_until - now)
        if wait > self.max_wait_seconds:
            raise RateLimitExhaustedError(
                f"{key} is rate-limited for {wait:.1f} s",
                url=url or f"https://{key}/",
                retry_after_seconds=wait,
            )
        bucket.tokens -= 1  # may go negative: the debt is what the caller waits for
        return wait

    def block(self, domain: str, seconds: float) -> None:
        """Honor a ``Retry-After``: no request to ``domain`` before ``seconds`` from now."""
        if isinstance(seconds, bool) or not isinstance(seconds, int | float) or seconds < 0:
            raise ValueError("seconds must be a non-negative number.")
        key = domain.lower()
        now = self.clock()
        bucket = self._bucket(key, now)
        bucket.blocked_until = max(bucket.blocked_until, now + seconds)
