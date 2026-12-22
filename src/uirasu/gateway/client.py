"""The composed Egress HTTP Gateway: the ``aiohttp`` adapter of the HttpClient port (ADR 0015).

Every outbound request, and every redirect hop, goes through the same steps in order:

1. **SSRF check** of the URL (``check_url``): only public, canonical hosts. It comes before
   robots.txt on purpose, so a robots.txt is never fetched from an internal host;
2. **robots.txt** for the hop's origin (``RobotsGuard``), refusing disallowed paths. The one
   exception, off by default, is ``api_base_url``: a request that starts under that base URL skips
   this step, because robots.txt governs reading websites, not an API called with the owner's
   credentials (ADR 0103). A redirect hop never skips it, and every other step still applies;
3. **per-domain rate limit** (``RateLimiter``): the gateway waits for its slot, or refuses if the
   wait is too long;
4. **ETag cache** (``HttpCache``): ``If-None-Match`` on GETs, a ``304`` answered from the cache;
5. the request itself, with redirects off: the gateway reads ``Location`` and validates the next hop
   with ``RedirectPolicy``. Every name is resolved through ``SsrfSafeResolver``, which refuses
   non-public addresses before connecting, so DNS cannot point a public name at an internal host;
6. **metrics** (``GatewayMetrics``): one structured record per ``fetch``.

A 429 or 503 with a usable ``Retry-After`` blocks the domain and is retried up to ``max_retries``
times when the wait fits the limiter's ``max_wait_seconds``; past that the gateway raises
``RateLimitExhaustedError``. Every other status, 403 included, is returned as it came: a block or a
CAPTCHA is never retried or worked around (ADR 0003). On redirects a 303, or a 301/302 after a
POST, continues as a GET without a body or body headers (a HEAD stays a HEAD); when a redirect
leaves the origin, only ``Accept`` and ``Accept-Language`` (and ``Content-Type`` with a kept body)
follow, so credentials and API keys never reach another site. A caller's ``Host`` header is never
sent: the host always comes from the URL that was checked. ``timeout_seconds`` covers the whole
request, redirects, waits, and robots fetches included, and ``max_timeout_seconds`` can cap it for
every request. Every request carries the gateway's ``User-Agent``; callers cannot replace it.

``EgressUrlResolver`` turns a link (often a shortener) into the ``CanonicalUrl`` of its destination
through the same gateway, trying ``HEAD`` first and ``GET`` when ``HEAD`` arrives nowhere (some
shorteners answer ``HEAD`` with 404); a link that does not arrive at a store page raises
``UnresolvedLinkError``. It
stops at the first link that is already a store's product link (a recognized retailer with a native
id): that link is read from the ``Location`` header and never requested, so the store's page and
its robots.txt are not visited (ADR 0065). Every hop it does request goes through all the
steps above.
"""

from __future__ import annotations

import asyncio
import socket
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlsplit

import aiohttp
from aiohttp.abc import AbstractResolver, ResolveResult

from uirasu.domain.url import AFFILIATE_SHORTENER_HOSTS, CanonicalUrl
from uirasu.gateway.cache import HttpCache
from uirasu.gateway.metrics import GatewayMetrics, RequestRecord
from uirasu.gateway.rate_limit import RateLimiter, retry_after
from uirasu.gateway.robots import ROBOTS_MAX_BYTES, RobotsGuard
from uirasu.gateway.ssrf import (
    ApiScope,
    RedirectPolicy,
    check_resolved,
    check_url,
    is_loopback_literal,
    loopback_origin,
)
from uirasu.ports.http_client import (
    EgressError,
    HttpRequest,
    HttpResponse,
    RateLimitExhaustedError,
    ResponseTooLargeError,
    SsrfViolationError,
    TransportError,
    UnresolvedLinkError,
)

__all__ = ["EgressHttpGateway", "EgressUrlResolver", "SsrfSafeResolver"]

_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_SEE_OTHER = 303
_TO_GET_AFTER_POST = frozenset({301, 302})
_CROSS_ORIGIN_KEPT = frozenset({"accept", "accept-language"})
_BODY_HEADERS = frozenset(
    {"content-type", "content-length", "content-encoding", "transfer-encoding"}
)
_CHUNK = 64 * 1024


class SsrfSafeResolver(AbstractResolver):
    """Resolves names and refuses the result unless every address is public (ADR 0015)."""

    def __init__(
        self, inner: AbstractResolver | None = None, *, local_port: int | None = None
    ) -> None:
        self._local_port = local_port
        self._inner = inner  # the system resolver is built on first use, inside the event loop

    async def resolve(
        self, host: str, port: int = 0, family: socket.AddressFamily = socket.AF_INET
    ) -> list[ResolveResult]:
        if self._inner is None:
            self._inner = aiohttp.ThreadedResolver()
        results = await self._inner.resolve(host, port, family)
        # The resolver only knows the host; the gateway re-raises with the URL being requested.
        if host == "localhost" and port == self._local_port:
            if not results or not all(is_loopback_literal(r["host"]) for r in results):
                raise SsrfViolationError("localhost must resolve only to loopback", url=host)
            return results
        check_resolved(host, [result["host"] for result in results])
        return results

    async def close(self) -> None:
        if self._inner is not None:
            await self._inner.close()


def _origin(url: str) -> tuple[str, str, int | None]:
    parts = urlsplit(url)
    return (parts.scheme, parts.hostname or "", parts.port)


@dataclass
class _Progress:
    """Where a fetch got to, for error URLs and metrics when it fails midway."""

    url: str
    redirects: int = 0
    status: int | None = None
    stopped: bool = False  # stop_before ended the chain at a target it did not request


def _joined_headers(response: aiohttp.ClientResponse) -> dict[str, str]:
    """Response headers with repeated names joined by ", " (RFC 9110)."""
    names = dict.fromkeys(name.lower() for name in response.headers)
    return {name: ", ".join(response.headers.getall(name)) for name in names}


class EgressHttpGateway:
    """HttpClient adapter on ``aiohttp`` with SSRF, robots, rate-limit, cache, and metrics steps."""

    def __init__(
        self,
        *,
        user_agent: str,
        product_token: str,
        rate_limiter: RateLimiter | None = None,
        cache: HttpCache | None = None,
        metrics: GatewayMetrics | None = None,
        redirect_policy: RedirectPolicy | None = None,
        resolver: AbstractResolver | None = None,
        loopback_base_url: str | None = None,
        api_base_url: str | None = None,
        max_retries: int = 2,
        max_timeout_seconds: float | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if (
            not isinstance(user_agent, str)
            or not user_agent.strip()
            or not user_agent.isprintable()
        ):
            raise ValueError("user_agent must be printable, non-empty text.")
        if isinstance(max_retries, bool) or not isinstance(max_retries, int) or max_retries < 0:
            raise ValueError("max_retries must be a non-negative int.")
        self._user_agent = user_agent.strip()
        self._limiter = rate_limiter if rate_limiter is not None else RateLimiter()
        self._cache = cache if cache is not None else HttpCache()
        self.metrics = metrics if metrics is not None else GatewayMetrics()
        self._policy = redirect_policy if redirect_policy is not None else RedirectPolicy()
        self._local_origin = loopback_origin(loopback_base_url) if loopback_base_url else None
        self._api = (
            None
            if api_base_url is None
            else ApiScope.parse(api_base_url, local_origin=self._local_origin)
        )
        local_port = None
        if self._local_origin:
            local = urlsplit(self._local_origin)
            if local.hostname == "localhost":
                local_port = local.port or (443 if local.scheme == "https" else 80)
        self._resolver = (
            resolver if resolver is not None else SsrfSafeResolver(local_port=local_port)
        )
        self._robots = RobotsGuard(product_token=product_token, fetch=self._fetch_robots)
        self._max_retries = max_retries
        if max_timeout_seconds is not None and (
            isinstance(max_timeout_seconds, bool)
            or not isinstance(max_timeout_seconds, int | float)
            or not 0 < max_timeout_seconds <= 120
        ):
            raise ValueError("max_timeout_seconds must be a number in (0, 120] or None.")
        self._max_timeout = max_timeout_seconds
        self._sleep = sleep
        self._now = now
        self._session: aiohttp.ClientSession | None = None

    async def __aenter__(self) -> EgressHttpGateway:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    async def close(self) -> None:
        """Close the HTTP session (the composition root calls this once)."""
        if self._session is not None:
            await self._session.close()
            self._session = None

    def _http(self) -> aiohttp.ClientSession:
        if self._session is None:
            connector = aiohttp.TCPConnector(resolver=self._resolver)
            self._session = aiohttp.ClientSession(
                connector=connector,
                auto_decompress=True,
                cookie_jar=aiohttp.DummyCookieJar(),
            )
        return self._session

    async def fetch(
        self, request: HttpRequest, *, stop_before: Callable[[str], bool] | None = None
    ) -> HttpResponse:
        """Send ``request`` through every gateway step; see the module docstring.

        ``stop_before``, when given, is asked about every validated redirect target: when it
        answers ``True`` the gateway does not request that target and returns the redirect it got,
        with ``final_url`` set to the target and an empty body (ADR 0065).
        """
        started = time.perf_counter()
        progress = _Progress(request.url)
        from_cache = False
        outcome = "ok"
        try:
            timeout = request.timeout_seconds
            if self._max_timeout is not None:
                timeout = min(timeout, self._max_timeout)
            async with asyncio.timeout(timeout):
                response = await self._pipeline(
                    request, progress, robots=True, stop_before=stop_before
                )
            from_cache = response.from_cache
            outcome = "ok" if response.ok or progress.stopped else "http_error"
            return replace(response, latency_ms=(time.perf_counter() - started) * 1000)
        except TimeoutError:
            outcome = TransportError.__name__
            raise TransportError("request timed out", url=progress.url) from None
        except (EgressError, Exception, asyncio.CancelledError) as error:
            outcome = type(error).__name__  # a cancel or an unexpected failure is never "ok"
            raise
        finally:
            self.metrics.record(
                RequestRecord(
                    domain=urlsplit(request.url).hostname or "",
                    method=request.method,
                    status=progress.status,
                    latency_ms=(time.perf_counter() - started) * 1000,
                    from_cache=from_cache,
                    redirects=progress.redirects,
                    outcome=outcome,
                )
            )

    async def _fetch_robots(self, url: str) -> tuple[int, bytes]:
        request = HttpRequest(url=url, max_body_bytes=ROBOTS_MAX_BYTES)
        response = await self._pipeline(request, _Progress(url), robots=False, truncate=True)
        return response.status, response.body

    async def _pipeline(
        self,
        request: HttpRequest,
        progress: _Progress,
        *,
        robots: bool,
        truncate: bool = False,
        stop_before: Callable[[str], bool] | None = None,
    ) -> HttpResponse:
        url = check_url(request.url, local_origin=self._local_origin)
        chain: list[str] = []
        method, body = request.method, request.body
        headers = {k: v for k, v in request.headers.items() if k != "host"}
        retries = 0
        while True:
            progress.url = url
            # Only the initial URL can be the configured API: a redirect hop is always checked.
            if robots and (chain or self._api is None or not self._api.covers(url)):
                await self._robots.check(url)
            domain = urlsplit(url).hostname or ""
            await self._sleep(self._limiter.delay(domain, url=url))
            hop = replace(request, url=url, method=method, body=body, headers=headers)
            raw = await self._send(hop, truncate=truncate)
            progress.status = raw.status
            location = raw.header("location")
            if raw.status in _REDIRECTS and location:
                chain.append(url)
                progress.redirects = len(chain)
                target = self._policy.next_hop(chain, location)
                if stop_before is not None and stop_before(target):
                    progress.stopped = True
                    return HttpResponse(
                        status=raw.status,
                        headers=raw.headers,
                        body=b"",
                        final_url=target,
                        redirects=tuple(chain),
                    )
                if (raw.status == _SEE_OTHER and method != "HEAD") or (
                    raw.status in _TO_GET_AFTER_POST and method == "POST"
                ):
                    method, body = "GET", None
                    headers = {k: v for k, v in headers.items() if k not in _BODY_HEADERS}
                if _origin(target) != _origin(url):
                    kept = _CROSS_ORIGIN_KEPT | ({"content-type"} if body is not None else set())
                    headers = {k: v for k, v in headers.items() if k in kept}
                url, retries = target, 0
                continue
            wait = retry_after(raw.status, raw.headers, self._now())
            if wait is not None:
                self._limiter.block(domain, wait)
                if retries < self._max_retries:
                    retries += 1
                    continue  # the next delay() waits for the block, or refuses if too long
                raise RateLimitExhaustedError(
                    f"{domain} still answers {raw.status} after {retries} retries",
                    url=url,
                    retry_after_seconds=wait,
                )
            served = self._cache.resolve(hop, raw)
            return replace(served, final_url=url, redirects=tuple(chain))

    async def _send(self, hop: HttpRequest, *, truncate: bool) -> HttpResponse:
        headers = {**hop.headers, **self._cache.conditional_headers(hop)}
        headers["user-agent"] = self._user_agent
        try:
            async with self._http().request(
                hop.method,
                hop.url,
                headers=headers,
                data=hop.body,
                allow_redirects=False,
            ) as answer:
                body = await self._read(answer, hop, truncate=truncate)
                return HttpResponse(
                    status=answer.status,
                    headers=_joined_headers(answer),
                    body=body,
                    final_url=hop.url,
                )
        except SsrfViolationError as error:  # from SsrfSafeResolver, which only knows the host
            raise SsrfViolationError(str(error), url=hop.url) from None
        except EgressError:
            raise
        except (aiohttp.ClientError, OSError, ValueError) as error:
            raise TransportError(f"{type(error).__name__}: {error}", url=hop.url) from None

    @staticmethod
    async def _read(answer: aiohttp.ClientResponse, hop: HttpRequest, *, truncate: bool) -> bytes:
        limit = hop.max_body_bytes
        chunks: list[bytes] = []
        size = 0
        async for chunk in answer.content.iter_chunked(_CHUNK):
            size += len(chunk)
            chunks.append(chunk)
            if size > limit:
                if truncate:
                    return b"".join(chunks)[:limit]
                raise ResponseTooLargeError(f"body is larger than {limit} bytes", url=hop.url)
        return b"".join(chunks)


_AFFILIATE_REDIRECT_WRAPPERS: tuple[tuple[str, str, str], ...] = (
    ("awin1.com", "/cread.php", "ued"),
    ("click.linksynergy.com", "/deeplink", "murl"),
)


class EgressUrlResolver:
    """UrlResolver adapter: follows a link through the gateway to its CanonicalUrl."""

    def __init__(self, client: EgressHttpGateway) -> None:
        self._client = client

    async def resolve(self, url: str) -> CanonicalUrl:
        direct = _unwrap_store_product_link(url)
        if direct is not None:
            return CanonicalUrl.parse(direct)
        stop = _has_store_product_link
        response = await self._client.fetch(HttpRequest(url=url, method="HEAD"), stop_before=stop)
        if not _arrived(response):  # some shorteners answer HEAD with 404/405, GET with a redirect
            response = await self._client.fetch(HttpRequest(url=url), stop_before=stop)
        if not _arrived(response):
            # the given link would be handed back, with another affiliate's tag in it
            raise UnresolvedLinkError(f"link answered {response.status}", url=url)
        unwrapped = _unwrap_store_product_link(response.final_url)
        return CanonicalUrl.parse(unwrapped) if unwrapped is not None else response.canonical_url


def _arrived(response: HttpResponse) -> bool:
    """A redirect the resolver stopped at because it holds a product link, or a 2xx store page.

    A 2xx anywhere else is not a destination: a shortener can answer 200 and send the browser on
    with JavaScript, and its own address carries another affiliate's id (ADR 0065).
    """
    if response.status in _REDIRECTS:
        return _has_store_product_link(response.final_url)
    return response.ok and _is_store_link(response.final_url)


def _is_store_link(url: str) -> bool:
    """A page of a store the canonicalizer recognizes, never one of its affiliate shorteners."""
    if (urlsplit(url).hostname or "") in AFFILIATE_SHORTENER_HOSTS:
        return False
    try:
        return CanonicalUrl.parse(url).retailer is not None
    except ValueError:
        return False


def _is_store_product_link(url: str) -> bool:
    """A link the canonicalizer already knows as a store's product page (retailer + native id)."""
    try:
        return CanonicalUrl.parse(url).native_id is not None
    except ValueError:
        return False


def _unwrap_store_product_link(url: str) -> str | None:
    """Return ``url`` or an embedded store product URL carried by an affiliate redirect wrapper.

    Awin (``awin1.com/cread.php?ued=...``) and Rakuten LinkSynergy
    (``click.linksynergy.com/deeplink?murl=...``) disallow automated visits in ``robots.txt``,
    yet embed the target store product link in their query string (ADR 0067, amending ADR 0065).
    Only a recognized store product link (``native_id is not None``) is accepted.
    """
    if _is_store_product_link(url):
        return url
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path.lower()
    for domain, expected_path, param in _AFFILIATE_REDIRECT_WRAPPERS:
        if (host == domain or host.endswith(f".{domain}")) and path == expected_path:
            for key, value in parse_qsl(parsed.query, keep_blank_values=False):
                if key.lower() == param and _is_store_product_link(value):
                    return value
    return None


def _has_store_product_link(url: str) -> bool:
    """Whether ``url`` is, or wraps, a recognized store product link."""
    return _unwrap_store_product_link(url) is not None
