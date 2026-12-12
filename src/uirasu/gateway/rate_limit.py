"""Per-domain rate limiting and Retry-After handling (ADR 0003).

``RateLimiter`` paces requests per domain with a token bucket written as a schedule (GCRA): each
domain keeps the time its next request is due, every request reserves a slot ``1 /
rate_per_second`` after the previous one, and up to ``burst`` requests may go at once. Because a
reservation moves the schedule forward, callers that wait concurrently each get their own slot,
and a clock that steps back never frees slots. ``delay(domain)`` reserves the slot and says how long
to wait; nothing here sleeps, so tests drive it with an injected clock and the ``aiohttp`` adapter
awaits ``asyncio.sleep(delay)``. A wait longer than ``max_wait_seconds`` raises
``RateLimitExhaustedError`` and reserves nothing.

A server's ``Retry-After`` (seconds or an HTTP date) moves the domain's schedule past that time,
and pacing resumes from there without a burst. ``retry_after`` for a response decides whether a
request may be tried again: only 429 and 503 with a usable ``Retry-After`` can be; **403 and every
other status are never retried**, so a block or a CAPTCHA is never worked around (ADR 0003).
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

from uirasu.ports.http_client import RateLimitExhaustedError

__all__ = [
    "MAX_RETRY_AFTER_SECONDS",
    "RETRYABLE_STATUSES",
    "RateLimiter",
    "parse_retry_after",
    "retry_after",
]

RETRYABLE_STATUSES = frozenset({429, 503})
MAX_RETRY_AFTER_SECONDS = 10**9  # longer waits are all "far too long" for the gateway


def _positive(value: object, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise ValueError(f"{what} must be a finite number.")
    if value <= 0:
        raise ValueError(f"{what} must be greater than zero.")
    return float(value)


def _domain_key(domain: object) -> str:
    """One spelling per host: trimmed, lowercase, no trailing dot (``API.x.`` is ``api.x``)."""
    if not isinstance(domain, str):
        raise TypeError(f"domain must be a str, got {type(domain).__name__}.")
    key = domain.strip().rstrip(".").lower()
    if not key:
        raise ValueError("domain must not be empty.")
    return key


def parse_retry_after(value: str | None, now: datetime) -> float | None:
    """Seconds to wait from a ``Retry-After`` value (delta-seconds or HTTP-date), or ``None``.

    A date in the past means 0; anything unparseable means ``None`` (the header is ignored); a
    delay above ``MAX_RETRY_AFTER_SECONDS`` is capped there.
    """
    if value is None:
        return None
    text = value.strip()
    if text.isascii() and text.isdigit():
        digits = text.lstrip("0") or "0"
        if len(digits) > len(str(MAX_RETRY_AFTER_SECONDS)):  # int() refuses 4,300+ digits
            return float(MAX_RETRY_AFTER_SECONDS)
        return float(min(int(digits), MAX_RETRY_AFTER_SECONDS))
    try:
        when = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)  # RFC 9110 dates are GMT
    return min(max(0.0, (when - now).total_seconds()), float(MAX_RETRY_AFTER_SECONDS))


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
class RateLimiter:
    """Per-domain pacing; ``clock`` is a monotonic time source in seconds."""

    rate_per_second: float = 1.0
    burst: int = 1
    per_domain: Mapping[str, float] = field(default_factory=dict)
    max_wait_seconds: float = 60.0
    max_tracked_domains: int = 1024
    clock: Callable[[], float] = time.monotonic
    _due: dict[str, float] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        _positive(self.rate_per_second, "rate_per_second")
        for name in ("burst", "max_tracked_domains"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive int.")
        self.per_domain = {
            _domain_key(domain): _positive(rate, f"rate for {domain}")
            for domain, rate in dict(self.per_domain).items()
        }
        _positive(self.max_wait_seconds, "max_wait_seconds")

    def _interval(self, key: str) -> float:
        return 1.0 / self.per_domain.get(key, self.rate_per_second)

    def _forget_idle(self, now: float) -> None:
        """Drop domains whose schedule is in the past: an unknown domain behaves the same."""
        if len(self._due) > self.max_tracked_domains:
            self._due = {key: due for key, due in self._due.items() if due > now}

    def delay(self, domain: str, *, url: str | None = None) -> float:
        """Reserve the next slot for ``domain`` and return the seconds to wait before sending.

        Raises:
            RateLimitExhaustedError: if the wait exceeds ``max_wait_seconds``; nothing is reserved.
        """
        key = _domain_key(domain)
        now = self.clock()
        interval = self._interval(key)
        due = max(self._due.get(key, now), now)
        send_at = max(now, due - (self.burst - 1) * interval)
        wait = send_at - now
        if wait > self.max_wait_seconds:
            raise RateLimitExhaustedError(
                f"{key} is rate-limited for {wait:.1f} s",
                url=url or f"https://{key}/",
                retry_after_seconds=wait,
            )
        self._due[key] = due + interval
        self._forget_idle(now)
        return wait

    def block(self, domain: str, seconds: float) -> None:
        """Honor a ``Retry-After``: no request to ``domain`` before ``seconds`` from now.

        Pacing resumes after the block without a burst; a shorter block never shortens a longer one.
        """
        if (
            isinstance(seconds, bool)
            or not isinstance(seconds, int | float)
            or not math.isfinite(seconds)
            or seconds < 0
        ):
            raise ValueError("seconds must be a finite, non-negative number.")
        key = _domain_key(domain)
        now = self.clock()
        resume = now + seconds + (self.burst - 1) * self._interval(key)
        self._due[key] = max(self._due.get(key, now), resume)
