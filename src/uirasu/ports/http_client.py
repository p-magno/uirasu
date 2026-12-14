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
- ``RedirectLimitError``: the redirect chain is longer than the allowed number of hops, or loops;
- ``ResponseTooLargeError``: the body is larger than ``HttpRequest.max_body_bytes``;
- ``TransportError``: the network failed (timeout, DNS, TLS, refused connection), so callers never
  catch an adapter's own exceptions;
- ``UnresolvedLinkError``: a ``UrlResolver`` did not reach a store's page (an error status, or a
  page that is not on a recognized store, such as a shortener answering 200), so it never hands
  back a link that may carry another affiliate's id.

``EgressError.url`` is the URL being requested when the refusal happened: a redirect hop when the
hop is the problem (an SSRF hop, a disallowed or rate-limited hop), otherwise the request URL.
Non-2xx statuses are not errors: they come back as an ``HttpResponse`` with ``ok == False``.

Contract notes: ``timeout_seconds`` is the total time for the request, redirects included;
repeated response headers are joined with ``", "`` (RFC 9110), so a header never silently
disappears; the adapter owns its session and its closing (the composition root calls it), so the
port has no lifecycle methods. ``UrlResolver`` turns a link (often a shortener) into the
``CanonicalUrl`` of its destination. The models are plain frozen dataclasses with their own
validation, standard library only.
"""

from __future__ import annotations

import math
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
    "ResponseTooLargeError",
    "RobotsDisallowedError",
    "SsrfViolationError",
    "TransportError",
    "UnresolvedLinkError",
    "UrlResolver",
]

# PATCH is needed to edit published messages through Discord webhooks (ADR 0024).
HttpMethod = Literal["GET", "HEAD", "POST", "PATCH"]
_METHODS = frozenset({"GET", "HEAD", "POST", "PATCH"})
_WITH_BODY = frozenset({"POST", "PATCH"})
_MAX_PORT = 65535
# RFC 9110 token characters for header names.
_TOKEN_CHARS = frozenset(
    "!#$%&'*+-.^_`|~0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
)
DEFAULT_MAX_BODY_BYTES = 5 * 1024 * 1024
_MIN_STATUS = 100
_MAX_STATUS = 599


def _http_url(value: object, what: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{what} must be a string URL, got {type(value).__name__}.")
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValueError(f"{what} must not contain spaces or control characters.")
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError(f"{what} must be an absolute http(s) URL, got {value!r}.")
    if parts.username is not None or parts.password is not None:
        raise ValueError(f"{what} must not embed credentials.")
    try:
        port = parts.port
    except ValueError:
        raise ValueError(f"{what} has an invalid port: {value!r}.") from None
    if port is not None and not 1 <= port <= _MAX_PORT:
        raise ValueError(f"{what} has an invalid port: {value!r}.")
    return value


def _headers(value: object, what: str) -> Mapping[str, str]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{what} must be a mapping of header names to values.")
    normalized: dict[str, str] = {}
    for name, header in value.items():
        if not isinstance(name, str) or not isinstance(header, str):
            raise ValueError(f"{what} must map string names to string values.")
        if not name or not set(name) <= _TOKEN_CHARS:
            raise ValueError(f"{what} has an invalid header name {name!r} (RFC 9110 token).")
        if any((ord(ch) < 32 and ch != "\t") or ord(ch) == 127 for ch in header):
            raise ValueError(f"{what} has control characters in {name!r} (header injection).")
        key = name.lower()
        if key in normalized:
            raise ValueError(f"{what} repeats the header {name!r} (names are case-insensitive).")
        normalized[key] = header
    return MappingProxyType(normalized)


def _finite_number(value: object, what: str, *, minimum: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise ValueError(f"{what} must be a finite number.")
    if value < minimum:
        raise ValueError(f"{what} must be at least {minimum}.")
    return float(value)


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
        if retry_after_seconds is not None:
            retry_after_seconds = _finite_number(retry_after_seconds, "retry_after_seconds")
        self.retry_after_seconds = retry_after_seconds


class RedirectLimitError(EgressError):
    """The redirect chain exceeded the allowed number of hops, or came back to a URL (a loop)."""

    def __init__(
        self, message: str, *, url: str, hops: int, chain: tuple[str, ...] = (), loop: bool = False
    ) -> None:
        super().__init__(message, url=url)
        if isinstance(hops, bool) or not isinstance(hops, int) or hops < 1:
            raise ValueError("hops must be a positive int.")
        if not isinstance(loop, bool):
            raise ValueError("loop must be a bool.")
        self.hops = hops
        self.chain = tuple(chain)
        self.loop = loop


class ResponseTooLargeError(EgressError):
    """The response body is larger than the request's ``max_body_bytes``."""


class TransportError(EgressError):
    """The network failed: timeout, DNS, TLS, or refused connection."""


class UnresolvedLinkError(EgressError):
    """A link did not lead to a store's page (an error status, or a page off any known store)."""


@dataclass(frozen=True, slots=True)
class HttpRequest:
    """One outbound request. Header names are stored lowercase."""

    url: str
    method: HttpMethod = "GET"
    headers: Mapping[str, str] = field(default_factory=dict)
    body: bytes | None = None
    timeout_seconds: float = 10.0
    max_body_bytes: int = DEFAULT_MAX_BODY_BYTES

    def __post_init__(self) -> None:
        _http_url(self.url, "url")
        if self.method not in _METHODS:
            raise ValueError(f"method must be one of {sorted(_METHODS)}, got {self.method!r}.")
        object.__setattr__(self, "headers", _headers(self.headers, "headers"))
        if self.body is not None and not isinstance(self.body, bytes):
            raise ValueError("body must be bytes or None.")
        if self.body is not None and self.method not in _WITH_BODY:
            raise ValueError(f"a {self.method} request cannot have a body.")
        timeout = _finite_number(self.timeout_seconds, "timeout_seconds")
        if not 0 < timeout <= 120:
            raise ValueError("timeout_seconds must be a number in (0, 120].")
        if (
            isinstance(self.max_body_bytes, bool)
            or not isinstance(self.max_body_bytes, int)
            or self.max_body_bytes < 1
        ):
            raise ValueError("max_body_bytes must be a positive int.")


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
        if isinstance(self.redirects, str) or not hasattr(self.redirects, "__iter__"):
            raise ValueError("redirects must be a sequence of URLs.")
        redirects = tuple(self.redirects)
        for hop in redirects:
            _http_url(hop, "redirects")
        object.__setattr__(self, "redirects", redirects)
        _finite_number(self.latency_ms, "latency_ms")
        if not isinstance(self.from_cache, bool):
            raise ValueError("from_cache must be a bool.")

    @property
    def ok(self) -> bool:
        """A 2xx status."""
        return 200 <= self.status < 300

    @property
    def canonical_url(self) -> CanonicalUrl:
        """The final URL, canonicalized (tracking and affiliate parameters removed, ADR 0006).

        Raises ``InvalidUrlError`` when the final host is not a public hostname (for example an IP
        literal); offline tests reach their local server through a test-only resolver that maps
        real-looking hostnames (ADR 0015), so they still get a canonical URL.
        """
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
