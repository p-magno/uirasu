"""Contract tests for the HttpClient and UrlResolver ports (issue #34), run against stubs.

``check_http_client_contract`` and ``check_url_resolver_contract`` hold what every adapter must do;
the gateway adapter of ``v0.2.0`` will run the same checks against a local test server.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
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
    RobotsDisallowedError,
    SsrfViolationError,
    UrlResolver,
)

PUBLIC = "https://example.com/feed.xml"
SHORT = "https://short.example/abc"
LANDING = "https://www.amazon.com.br/dp/B0BBWH1R8H?tag=someone-20&utm_source=tg"
PRIVATE = "http://192.168.0.10/admin"
DISALLOWED = "https://example.com/private/page"
LIMITED = "https://busy.example/item"
LOOP = "https://loop.example/start"


@dataclass
class StubHttpClient:
    """Deterministic in-memory HttpClient: canned responses and the gateway's refusals."""

    max_hops: int = 5
    routes: Mapping[str, tuple[int, str | None]] = field(
        default_factory=lambda: {
            PUBLIC: (200, None),
            SHORT: (301, LANDING),
            LANDING: (200, None),
            LOOP: (302, LOOP),
        }
    )

    async def fetch(self, request: HttpRequest) -> HttpResponse:
        url, chain = request.url, []
        while True:
            if url.startswith("http://192.168."):
                raise SsrfViolationError("non-public address", url=url)
            if url == DISALLOWED:
                raise RobotsDisallowedError("robots.txt disallows the path", url=url)
            if url == LIMITED:
                raise RateLimitExhaustedError("budget spent", url=url, retry_after_seconds=30)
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
            if len(chain) > self.max_hops:
                raise RedirectLimitError("too many redirects", url=request.url, hops=len(chain))
            url = location


@dataclass
class StubUrlResolver:
    """UrlResolver on top of any HttpClient: HEAD the link, canonicalize where it lands."""

    client: HttpClient

    async def resolve(self, url: str) -> CanonicalUrl:
        response = await self.client.fetch(HttpRequest(url=url, method="HEAD"))
        return response.canonical_url


def run(coro: object) -> object:
    return asyncio.run(coro)  # type: ignore[arg-type]


def check_http_client_contract(make: Callable[[], HttpClient]) -> None:
    """What every HttpClient adapter must do."""
    client = make()
    assert isinstance(client, HttpClient)

    response = run(client.fetch(HttpRequest(url=PUBLIC)))
    assert isinstance(response, HttpResponse)
    assert response.ok
    assert response.final_url == PUBLIC
    assert response.redirects == ()
    assert response.latency_ms >= 0
    assert response.header("CONTENT-TYPE") == "text/html"

    followed = run(client.fetch(HttpRequest(url=SHORT)))
    assert followed.final_url == LANDING
    assert followed.redirects == (SHORT,)

    refusals = [
        (PRIVATE, SsrfViolationError),
        (DISALLOWED, RobotsDisallowedError),
        (LIMITED, RateLimitExhaustedError),
        (LOOP, RedirectLimitError),
    ]
    for url, error in refusals:
        with pytest.raises(error) as caught:
            run(client.fetch(HttpRequest(url=url)))
        assert isinstance(caught.value, EgressError)
        assert caught.value.url == url


def check_url_resolver_contract(make: Callable[[], UrlResolver]) -> None:
    """What every UrlResolver adapter must do."""
    resolver = make()
    assert isinstance(resolver, UrlResolver)
    canonical = run(resolver.resolve(SHORT))
    assert canonical == CanonicalUrl.parse("https://www.amazon.com.br/dp/B0BBWH1R8H")
    assert canonical.native_key == "amazon:B0BBWH1R8H"
    with pytest.raises(SsrfViolationError):
        run(resolver.resolve(PRIVATE))


@pytest.mark.contract
def test_stub_http_client_honours_the_contract() -> None:
    check_http_client_contract(StubHttpClient)


@pytest.mark.contract
def test_stub_url_resolver_honours_the_contract() -> None:
    check_url_resolver_contract(lambda: StubUrlResolver(StubHttpClient()))


@pytest.mark.contract
def test_typed_errors_carry_their_details() -> None:
    with pytest.raises(RateLimitExhaustedError) as limited:
        run(StubHttpClient().fetch(HttpRequest(url=LIMITED)))
    assert limited.value.retry_after_seconds == 30
    with pytest.raises(RedirectLimitError) as looped:
        run(StubHttpClient(max_hops=3).fetch(HttpRequest(url=LOOP)))
    assert looped.value.hops == 4


@pytest.mark.contract
def test_a_class_without_fetch_is_not_an_http_client() -> None:
    assert not isinstance(object(), HttpClient)
    assert not isinstance(object(), UrlResolver)
