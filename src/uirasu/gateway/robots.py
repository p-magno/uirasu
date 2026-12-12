"""robots.txt enforcement for the Egress HTTP Gateway (RFC 9309, ADR 0003, ADR 0015).

``RobotsGuard.check(url)`` refuses a URL that the site's ``robots.txt`` disallows for the gateway's
product token, raising ``RobotsDisallowedError``. Rules are parsed by ``protego`` and kept per
origin (scheme, host, port) for ``ttl_seconds`` (RFC 9309 asks for at most 24 hours). The fetch
outcome follows RFC 9309 section 2.3.1:

- a 2xx answer is parsed (only the first 500 KiB, the minimum the RFC asks crawlers to read);
- a 4xx answer means "unavailable": everything is allowed. 429 is the exception, read as
  "unreachable", since it asks the crawler to come back later;
- a 5xx answer or a redirect chain that is too long or loops means "unreachable": everything is
  disallowed, cached only for ``unreachable_ttl_seconds`` so the guard tries again soon;
- a fetch the gateway could not make is not a verdict about robots.txt, so its error propagates
  as it is: ``SsrfViolationError`` (the host or a redirect points inside), ``TransportError`` (the
  network failed; the request itself would fail the same way), ``RateLimitExhaustedError``.

``/robots.txt`` itself is always allowed. The guard does not do I/O on its own: the gateway gives it
a ``fetch`` coroutine that runs the robots request through the same SSRF checks, rate limits, and
redirect policy as any other request.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

from protego import Protego

from uirasu.ports.http_client import (
    RedirectLimitError,
    RobotsDisallowedError,
)

__all__ = ["ROBOTS_MAX_BYTES", "RobotsFetch", "RobotsGuard"]

ROBOTS_MAX_BYTES = 500 * 1024
_DAY = 24 * 60 * 60
_TOO_MANY_REQUESTS = 429

RobotsFetch = Callable[[str], Awaitable[tuple[int, bytes]]]
"""Fetches a robots.txt URL and returns its status and (truncated) body."""


@dataclass(frozen=True, slots=True)
class _Verdict:
    expires: float
    rules: Protego | None = None
    allow_all: bool = False


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), "", "", ""))


@dataclass
class RobotsGuard:
    """Caches robots.txt per origin and refuses disallowed URLs."""

    product_token: str
    fetch: RobotsFetch
    ttl_seconds: float = _DAY
    unreachable_ttl_seconds: float = 600.0
    max_origins: int = 1024
    clock: Callable[[], float] = time.monotonic
    _verdicts: OrderedDict[str, _Verdict] = field(default_factory=OrderedDict, repr=False)

    def __post_init__(self) -> None:
        token = self.product_token
        if not isinstance(token, str) or not token or not token.replace("-", "").isalnum():
            raise ValueError("product_token must be letters, digits, and hyphens (RFC 9309).")
        for name in ("ttl_seconds", "unreachable_ttl_seconds"):
            value = getattr(self, name)
            if (
                isinstance(value, bool)
                or not isinstance(value, int | float)
                or not 0 < value <= _DAY
            ):
                raise ValueError(f"{name} must be a number in (0, 86400].")
        if isinstance(self.max_origins, bool) or not isinstance(self.max_origins, int):
            raise ValueError("max_origins must be a positive int.")
        if self.max_origins < 1:
            raise ValueError("max_origins must be a positive int.")

    async def check(self, url: str) -> None:
        """Raise ``RobotsDisallowedError`` if ``url`` is disallowed for the product token."""
        if urlsplit(url).path == "/robots.txt":
            return
        verdict = await self._verdict(_origin(url))
        if verdict.allow_all:
            return
        if verdict.rules is None or not verdict.rules.can_fetch(url, self.product_token):
            raise RobotsDisallowedError("robots.txt disallows this URL", url=url)

    async def _verdict(self, origin: str) -> _Verdict:
        now = self.clock()
        cached = self._verdicts.get(origin)
        if cached is not None and cached.expires > now:
            self._verdicts.move_to_end(origin)
            return cached
        verdict = await self._load(origin, now)
        self._verdicts[origin] = verdict
        self._verdicts.move_to_end(origin)
        while len(self._verdicts) > self.max_origins:
            self._verdicts.popitem(last=False)
        return verdict

    async def _load(self, origin: str, now: float) -> _Verdict:
        unreachable = _Verdict(expires=now + self.unreachable_ttl_seconds)
        try:
            status, body = await self.fetch(f"{origin}/robots.txt")
        except RedirectLimitError:
            return unreachable
        if 200 <= status < 300:
            # utf-8-sig drops a byte-order mark, which would hide the first "User-agent" line.
            text = body[:ROBOTS_MAX_BYTES].decode("utf-8-sig", errors="replace")
            return _Verdict(expires=now + self.ttl_seconds, rules=Protego.parse(text))
        if 400 <= status < 500 and status != _TOO_MANY_REQUESTS:
            return _Verdict(expires=now + self.ttl_seconds, allow_all=True)
        return unreachable
