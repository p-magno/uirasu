"""Contract tests for the HttpClient and UrlResolver ports (issue #34), run against stubs.

``check_http_client_contract`` and ``check_url_resolver_contract`` are coroutines that take the
adapter and a ``Scenario`` with the URLs of each case, so the gateway adapter of ``v0.2.0`` can run
the same checks inside its own event loop against ``aiohttp``'s local test server (ADR 0015).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Mapping
from dataclasses import dataclass, field

import pytest

from uirasu.domain.url import CanonicalUrl
from uirasu.ports.http_client import (
    EgressError,
    HttpClient,
    HttpRequest,
    HttpResponse,
    RateLimitExhaustedError,
    RedirectLimitError,
    ResponseTooLargeError,
    RobotsDisallowedError,
    SsrfViolationError,
    TransportError,
    UnresolvedLinkError,
    UrlResolver,
)


@dataclass(frozen=True)
class Scenario:
    """The URLs each contract case uses; an adapter test points them at its local server."""

    ok: str = "https://example.com/feed.xml"
    not_found: str = "https://example.com/missing"
    echo: str = "https://example.com/echo"
    large: str = "https://example.com/large"
    shortener: str = "https://short.example/abc"
    landing: str = "https://www.amazon.com.br/dp/B0BBWH1R8H?tag=someone-20&utm_source=tg"
    private: str = "http://192.168.0.10/admin"
    to_private: str = "https://short.example/to-private"
    disallowed: str = "https://example.com/private/page"
    limited: str = "https://busy.example/item"
    loop: str = "https://loop.example/start"
    timeout: str = "https://slow.example/item"


S = Scenario()


@dataclass
class StubHttpClient:
    """Deterministic in-memory HttpClient: canned responses and the gateway's refusals."""

    scenario: Scenario = S
    max_hops: int = 5
    routes: Mapping[str, tuple[int, str | None]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        s = self.scenario
        self.routes = {
            s.ok: (200, None),
            s.not_found: (404, None),
            s.shortener: (301, s.landing),
            s.landing: (200, None),
            s.to_private: (302, s.private),
            s.loop: (302, s.loop),
        }

    async def fetch(self, request: HttpRequest) -> HttpResponse:
        s, url, chain = self.scenario, request.url, []
        while True:
            if url.startswith("http://192.168."):
                raise SsrfViolationError("non-public address", url=url)
            if url == s.disallowed:
                raise RobotsDisallowedError("robots.txt disallows the path", url=url)
            if url == s.limited:
                raise RateLimitExhaustedError("budget spent", url=url, retry_after_seconds=30)
            if url == s.timeout:
                raise TransportError("timed out", url=url)
            if url == s.large and request.max_body_bytes < 1000:
                raise ResponseTooLargeError("body over the limit", url=url)
            if url == s.echo:
                return HttpResponse(200, request.headers, request.body or b"", url)
            status, location = self.routes.get(url, (404, None))
            if location is None:
                return HttpResponse(
                    status=status,
                    headers={"Content-Type": "text/html"},
                    body=b"" if request.method == "HEAD" else b"ok",
                    final_url=url,
                    redirects=tuple(chain),
                    latency_ms=12.5,
                )
            chain.append(url)
            if location in chain or len(chain) > self.max_hops:
                raise RedirectLimitError(
                    "redirect loop" if location in chain else "too many redirects",
                    url=url,
                    hops=len(chain),
                    chain=tuple(chain),
                    loop=location in chain,
                )
            url = location


@dataclass
class StubUrlResolver:
    """UrlResolver on top of any HttpClient: HEAD the link, canonicalize where it lands."""

    client: HttpClient

    async def resolve(self, url: str) -> CanonicalUrl:
        response = await self.client.fetch(HttpRequest(url=url, method="HEAD"))
        if not response.ok or response.canonical_url.retailer is None:
            raise UnresolvedLinkError(f"link answered {response.status}", url=url)
        return response.canonical_url


async def _refused(call: Awaitable[object], error: type[EgressError], url: str) -> EgressError:
    with pytest.raises(error) as caught:
        await call
    assert isinstance(caught.value, EgressError)
    assert caught.value.url == url
    return caught.value


async def check_http_client_contract(client: HttpClient, s: Scenario) -> None:
    """What every HttpClient adapter must do."""
    assert isinstance(client, HttpClient)

    response = await client.fetch(HttpRequest(url=s.ok))
    assert isinstance(response, HttpResponse)
    assert response.ok
    assert (response.final_url, response.redirects) == (s.ok, ())
    assert response.latency_ms >= 0
    assert response.header("CONTENT-TYPE") == "text/html"

    missing = await client.fetch(HttpRequest(url=s.not_found))
    assert (missing.status, missing.ok) == (404, False)  # non-2xx is a response, not an error

    echoed = await client.fetch(
        HttpRequest(url=s.echo, method="POST", headers={"X-Probe": "1"}, body=b"{}")
    )
    assert (echoed.body, echoed.header("x-probe")) == (b"{}", "1")

    followed = await client.fetch(HttpRequest(url=s.shortener))
    assert (followed.final_url, followed.redirects) == (s.landing, (s.shortener,))

    await _refused(client.fetch(HttpRequest(url=s.private)), SsrfViolationError, s.private)
    # Every redirect hop is validated, not only the first URL (ADR 0015).
    await _refused(client.fetch(HttpRequest(url=s.to_private)), SsrfViolationError, s.private)
    await _refused(client.fetch(HttpRequest(url=s.disallowed)), RobotsDisallowedError, s.disallowed)
    limited = await _refused(
        client.fetch(HttpRequest(url=s.limited)), RateLimitExhaustedError, s.limited
    )
    assert isinstance(limited, RateLimitExhaustedError)
    assert limited.retry_after_seconds is not None
    looped = await _refused(client.fetch(HttpRequest(url=s.loop)), RedirectLimitError, s.loop)
    assert isinstance(looped, RedirectLimitError)
    assert looped.loop is True
    await _refused(client.fetch(HttpRequest(url=s.timeout)), TransportError, s.timeout)
    await _refused(
        client.fetch(HttpRequest(url=s.large, max_body_bytes=10)), ResponseTooLargeError, s.large
    )


async def check_url_resolver_contract(resolver: UrlResolver, s: Scenario) -> None:
    """What every UrlResolver adapter must do."""
    assert isinstance(resolver, UrlResolver)
    canonical = await resolver.resolve(s.shortener)
    assert canonical == CanonicalUrl.parse(s.landing)
    assert canonical.native_key == "amazon:B0BBWH1R8H"
    await _refused(resolver.resolve(s.to_private), SsrfViolationError, s.private)
    # never hand back a link that did not reach a store page (ADR 0065)
    await _refused(resolver.resolve(s.not_found), UnresolvedLinkError, s.not_found)
    await _refused(resolver.resolve(s.ok), UnresolvedLinkError, s.ok)


@pytest.mark.contract
def test_stub_http_client_honours_the_contract() -> None:
    asyncio.run(check_http_client_contract(StubHttpClient(), S))


@pytest.mark.contract
def test_stub_url_resolver_honours_the_contract() -> None:
    asyncio.run(check_url_resolver_contract(StubUrlResolver(StubHttpClient()), S))


@pytest.mark.contract
def test_hop_limit_without_a_loop() -> None:
    chain = {f"https://hop.example/{i}": (302, f"https://hop.example/{i + 1}") for i in range(10)}
    client = StubHttpClient(max_hops=3)
    client.routes = {**client.routes, **chain}
    with pytest.raises(RedirectLimitError) as caught:
        asyncio.run(client.fetch(HttpRequest(url="https://hop.example/0")))
    assert (caught.value.loop, caught.value.hops, len(caught.value.chain)) == (False, 4, 4)


@pytest.mark.contract
def test_a_class_without_fetch_is_not_an_http_client() -> None:
    assert not isinstance(object(), HttpClient)
    assert not isinstance(object(), UrlResolver)
