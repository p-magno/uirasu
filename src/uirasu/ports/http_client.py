"""HttpClient and UrlResolver ports for the Egress HTTP Gateway (ADR 0003, ADR 0006, ADR 0015).

Every outbound request (official APIs, public feeds, link-shortener resolution) goes through an
``HttpClient``. The gateway adapter (``aiohttp``, ADR 0015) follows redirects itself, validating
every hop, so the port is asynchronous and reports the final URL, the redirect chain, and the
latency.
Failures the gateway enforces on purpose are typed errors, so callers can tell a blocked request
from a network failure:

- ``SsrfViolationError``: the URL or a redirect points at a non-public address (ADR 0015);
- ``RobotsDisallowedError``: ``robots.txt`` forbids the path (RFC 9309, ADR 0003);
- ``RateLimitExhaustedError``: the per-domain budget is spent or the server asked to wait;
- ``RedirectLimitError``: the redirect chain is longer than the allowed number of hops.

``UrlResolver`` turns a link (often a shortener) into the ``CanonicalUrl`` of its destination.
The models are plain frozen dataclasses with their own validation, standard library only.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal, Protocol, runtime_checkable
from urllib.parse import urlsplit

from uirasu.domain.url import CanonicalUrl

__all__ = [
    "EgressError",
    "HttpClient",
    "HttpRequest",
    "HttpResponse",
    "RateLimitExhaustedError",
    "RedirectLimitError",
    "RobotsDisallowedError",
    "SsrfViolationError",
    "UrlResolver",
]

HttpMethod = Literal["GET", "HEAD", "POST"]
_METHODS = frozenset({"GET", "HEAD", "POST"})
_MIN_STATUS = 100
_MAX_STATUS = 599


def _http_url(value: object, what: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{what} must be a string URL, got {type(value).__name__}.")
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError(f"{what} must be an absolute http(s) URL, got {value!r}.")
    return value


def _headers(value: Mapping[str, str], what: str) -> Mapping[str, str]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{what} must be a mapping of header names to values.")
    normalized = {}
    for name, header in value.items():
        if not isinstance(name, str) or not isinstance(header, str) or not name.strip():
            raise ValueError(f"{what} must map non-empty string names to string values.")
        if any(ch in name + header for ch in "\r\n"):
            raise ValueError(f"{what} must not contain line breaks (header injection).")
        normalized[name.strip().lower()] = header
    return MappingProxyType(normalized)


class EgressError(Exception):
    """Base class for requests the Egress HTTP Gateway refuses on purpose."""

    def __init__(self, message: str, *, url: str) -> None:
        super().__init__(message)
        self.url = url


class SsrfViolationError(EgressError):
    """The URL, or one of its redirects, resolves to a non-public address."""


class RobotsDisallowedError(EgressError):
    """``robots.txt`` disallows the path for the gateway's user agent."""


class RateLimitExhaustedError(EgressError):
    """The per-domain budget is spent; ``retry_after_seconds`` says when to try again, if known."""

    def __init__(self, message: str, *, url: str, retry_after_seconds: float | None = None) -> None:
        super().__init__(message, url=url)
        if retry_after_seconds is not None and retry_after_seconds < 0:
            raise ValueError("retry_after_seconds must not be negative.")
        self.retry_after_seconds = retry_after_seconds


class RedirectLimitError(EgressError):
    """The redirect chain exceeded the allowed number of hops."""

    def __init__(self, message: str, *, url: str, hops: int) -> None:
        super().__init__(message, url=url)
        self.hops = hops


@dataclass(frozen=True, slots=True)
class HttpRequest:
    """One outbound request. Header names are stored lowercase."""

    url: str
    method: HttpMethod = "GET"
    headers: Mapping[str, str] = field(default_factory=dict)
    body: bytes | None = None
    timeout_seconds: float = 10.0

    def __post_init__(self) -> None:
        _http_url(self.url, "url")
        if self.method not in _METHODS:
            raise ValueError(f"method must be one of {sorted(_METHODS)}, got {self.method!r}.")
        object.__setattr__(self, "headers", _headers(self.headers, "headers"))
        if self.body is not None and not isinstance(self.body, bytes):
            raise ValueError("body must be bytes or None.")
        if self.body is not None and self.method != "POST":
            raise ValueError(f"a {self.method} request cannot have a body.")
        if (
            isinstance(self.timeout_seconds, bool)
            or not isinstance(self.timeout_seconds, int | float)
            or not 0 < self.timeout_seconds <= 120
        ):
            raise ValueError("timeout_seconds must be a number in (0, 120].")


@dataclass(frozen=True, slots=True)
class HttpResponse:
    """What the gateway got back, after following and validating every redirect."""

    status: int
    headers: Mapping[str, str]
    body: bytes
    final_url: str
    redirects: tuple[str, ...] = ()
    latency_ms: float = 0.0
    from_cache: bool = False

    def __post_init__(self) -> None:
        if (
            isinstance(self.status, bool)
            or not isinstance(self.status, int)
            or not _MIN_STATUS <= self.status <= _MAX_STATUS
        ):
            raise ValueError(f"status must be an HTTP status code, got {self.status!r}.")
        object.__setattr__(self, "headers", _headers(self.headers, "headers"))
        if not isinstance(self.body, bytes):
            raise ValueError("body must be bytes.")
        _http_url(self.final_url, "final_url")
        redirects = tuple(self.redirects)
        for hop in redirects:
            _http_url(hop, "redirects")
        object.__setattr__(self, "redirects", redirects)
        if (
            isinstance(self.latency_ms, bool)
            or not isinstance(self.latency_ms, int | float)
            or self.latency_ms < 0
        ):
            raise ValueError("latency_ms must be a non-negative number.")
        if not isinstance(self.from_cache, bool):
            raise ValueError("from_cache must be a bool.")

    @property
    def ok(self) -> bool:
        """A 2xx status."""
        return 200 <= self.status < 300

    @property
    def canonical_url(self) -> CanonicalUrl:
        """The final URL, canonicalized (tracking and affiliate parameters removed, ADR 0006)."""
        return CanonicalUrl.parse(self.final_url)

    def header(self, name: str) -> str | None:
        """A response header by case-insensitive name."""
        return self.headers.get(name.lower())


@runtime_checkable
class HttpClient(Protocol):
    """Outbound HTTP through the Egress HTTP Gateway."""

    async def fetch(self, request: HttpRequest) -> HttpResponse:
        """Perform ``request``; raise an ``EgressError`` subclass when the gateway refuses it."""
        ...


@runtime_checkable
class UrlResolver(Protocol):
    """Resolves a link (for example a shortener) to the Canonical URL of its destination."""

    async def resolve(self, url: str) -> CanonicalUrl:
        """Follow ``url`` through the gateway and return its canonical destination."""
        ...
