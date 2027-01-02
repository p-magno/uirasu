"""Offline integration tests for the composed Egress HTTP Gateway (issue #37, ADR 0015).

The gateway talks to ``aiohttp``'s own local test server. Real-looking hostnames reach it through
``LoopbackResolver``, a test-only resolver the tests inject explicitly; the production resolver
(``SsrfSafeResolver``) would refuse the loopback address, which the last tests prove.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import socket
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web
from aiohttp.abc import AbstractResolver, ResolveResult
from aiohttp.test_utils import TestServer

from uirasu.gateway.cache import HttpCache
from uirasu.gateway.client import EgressHttpGateway, EgressUrlResolver, SsrfSafeResolver
from uirasu.gateway.metrics import GatewayMetrics
from uirasu.gateway.rate_limit import RateLimiter
from uirasu.ports.http_client import (
    HttpRequest,
    RateLimitExhaustedError,
    RobotsDisallowedError,
    SsrfViolationError,
    TransportError,
    UnresolvedLinkError,
)

pytestmark = pytest.mark.integration

_spec = importlib.util.spec_from_file_location(
    "http_client_contract",
    Path(__file__).resolve().parents[1] / "contract" / "test_http_client_port.py",
)
assert _spec is not None
assert _spec.loader is not None
contract = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = contract  # dataclasses look their module up while being built
_spec.loader.exec_module(contract)

SCENARIO = contract.Scenario(
    ok="http://example.com/feed.xml",
    not_found="http://example.com/missing",
    echo="http://example.com/echo",
    large="http://example.com/large",
    shortener="http://short.example/abc",
    landing="http://www.amazon.com.br/dp/B0BBWH1R8H?tag=someone-20&utm_source=tg",
    private="http://192.168.0.10/admin",
    to_private="http://short.example/to-private",
    disallowed="http://example.com/private/page",
    limited="http://busy.example/item",
    loop="http://loop.example/start",
    timeout="http://slow.example/item",
)
UA = "Uirasu/0.2 (test)"
PRODUCT = "Uirasu"


class LoopbackResolver(AbstractResolver):
    """Test-only: every name resolves to the local test server."""

    def __init__(self, port: int) -> None:
        self.port = port

    async def resolve(
        self, host: str, port: int = 0, family: socket.AddressFamily = socket.AF_INET
    ) -> list[ResolveResult]:
        return [
            ResolveResult(
                hostname=host,
                host="127.0.0.1",
                port=self.port,
                family=socket.AF_INET,
                proto=0,
                flags=socket.AI_NUMERICHOST,
            )
        ]

    async def close(self) -> None:
        return None


class Site:
    """The local server: routes on (host, path) and counts hits."""

    def __init__(self) -> None:
        self.hits: dict[tuple[str, str], int] = {}
        self.seen_headers: dict[tuple[str, str], dict[str, str]] = {}
        self.robots: dict[str, web.Response] = {
            "example.com": web.Response(text="User-agent: *\nDisallow: /private\n"),
        }

    async def handle(self, request: web.Request) -> web.StreamResponse:
        host = request.host.split(":")[0]
        key = (host, request.path)
        self.hits[key] = self.hits.get(key, 0) + 1
        self.seen_headers[key] = dict(request.headers)
        if request.path == "/robots.txt":
            return self.robots.get(host, web.Response(status=404))
        handler = ROUTES.get(key)
        if handler is None:
            return web.Response(status=404, text="missing")
        return await handler(self, request)


async def _ok(_: Site, __: web.Request) -> web.Response:
    return web.Response(body=b"<html>ok</html>", headers={"Content-Type": "text/html"})


async def _echo(_: Site, request: web.Request) -> web.Response:
    return web.Response(body=await request.read(), headers={"X-Probe": request.headers["X-Probe"]})


async def _large(_: Site, __: web.Request) -> web.Response:
    return web.Response(body=b"x" * 100)


def _redirect(location: str, status: int = 302) -> Callable[[Site, web.Request], Awaitable[Any]]:
    async def handler(_: Site, __: web.Request) -> web.Response:
        return web.Response(status=status, headers={"Location": location})

    return handler


async def _limited(_: Site, __: web.Request) -> web.Response:
    return web.Response(status=429, headers={"Retry-After": "120"})


async def _slow(_: Site, __: web.Request) -> web.Response:
    await asyncio.sleep(2)
    return web.Response(text="late")


async def _flaky(site: Site, __: web.Request) -> web.Response:
    if site.hits[("flaky.example", "/item")] == 1:
        return web.Response(status=503, headers={"Retry-After": "1"})
    return web.Response(text="recovered")


async def _always_busy(_: Site, __: web.Request) -> web.Response:
    return web.Response(status=503, headers={"Retry-After": "1"})


async def _blocked(_: Site, __: web.Request) -> web.Response:
    return web.Response(status=403, headers={"Retry-After": "1"}, text="captcha")


async def _etag(_: Site, request: web.Request) -> web.Response:
    if request.headers.get("If-None-Match") == '"v1"':
        return web.Response(status=304, headers={"ETag": '"v1"'})
    return web.Response(body=b"feed v1", headers={"ETag": '"v1"'})


async def _seen(_: Site, request: web.Request) -> web.Response:
    return web.json_response(
        {
            "method": request.method,
            "ua": request.headers.get("User-Agent"),
            "auth": request.headers.get("Authorization"),
        }
    )


async def _headers_seen(_: Site, request: web.Request) -> web.Response:
    return web.json_response({name.lower(): value for name, value in request.headers.items()})


async def _repeated(_: Site, __: web.Request) -> web.Response:
    response = web.Response(text="ok")
    response.headers.add("X-Tag", "a")
    response.headers.add("X-Tag", "b")
    return response


async def _no_head(_: Site, request: web.Request) -> web.Response:
    if request.method == "HEAD":
        return web.Response(status=405)
    return web.Response(status=302, headers={"Location": SCENARIO.landing})


async def _head_404(_: Site, request: web.Request) -> web.Response:
    """Like link.amazon on 2026-12-14: HEAD answers 404, GET redirects."""
    if request.method == "HEAD":
        return web.Response(status=404)
    return web.Response(status=302, headers={"Location": "http://hop.example/next"})


async def _dead(_: Site, __: web.Request) -> web.Response:
    return web.Response(status=404, text="gone")


async def _landing(_: Site, __: web.Request) -> web.Response:
    return web.Response(text="product")


ROUTES: dict[tuple[str, str], Callable[[Site, web.Request], Awaitable[Any]]] = {
    ("example.com", "/feed.xml"): _ok,
    ("example.com", "/echo"): _echo,
    ("example.com", "/large"): _large,
    ("short.example", "/abc"): _redirect(SCENARIO.landing),
    ("short.example", "/to-private"): _redirect(SCENARIO.private),
    ("www.amazon.com.br", "/dp/B0BBWH1R8H"): _landing,
    ("busy.example", "/item"): _limited,
    ("loop.example", "/start"): _redirect("/start"),
    ("slow.example", "/item"): _slow,
    ("flaky.example", "/item"): _flaky,
    ("blocked.example", "/item"): _blocked,
    ("busy-forever.example", "/item"): _always_busy,
    ("feeds.example", "/rss"): _etag,
    ("seen.example", "/"): _seen,
    ("seen.example", "/post"): _redirect("/", status=303),
    ("seen.example", "/away"): _redirect("http://other.example/"),
    ("other.example", "/"): _seen,
    ("seen.example", "/away-keys"): _redirect("http://other.example/keys"),
    ("other.example", "/keys"): _headers_seen,
    ("seen.example", "/same-origin"): _redirect("/keys"),
    ("seen.example", "/keys"): _headers_seen,
    ("seen.example", "/head-303"): _redirect("/head-target", status=303),
    ("seen.example", "/head-target"): _seen,
    ("headers.example", "/"): _repeated,
    ("nohead.example", "/go"): _no_head,
    ("short.example", "/to-shortener"): _redirect("http://short.example/abc"),
    ("short.example", "/to-home"): _redirect("http://www.amazon.com.br/"),
    ("www.amazon.com.br", "/"): _landing,
    ("headless.example", "/B0x"): _head_404,
    ("hop.example", "/next"): _redirect(SCENARIO.landing),
    ("dead.example", "/x"): _dead,
    ("s.shopee.com.br", "/abc"): _landing,
    ("s.shopee.com.br", "/opaanlp/1/2"): _redirect(
        "http://shopee.com.br/opaanlp/123456/987654?utm_source=an_1"
    ),
    ("s.shopee.com.br", "/sample"): _redirect(
        "http://shopee.com.br/opaanlp/123456/987654?__mobile__=1&mmp_pid=an_1"
        "&utm_medium=affiliates&utm_source=an_1",
        status=301,
    ),
    ("pruuu.me", "/4jOWpTg"): _redirect(
        "http://www.pichau.com.br/processador-intel-core-i3-14100-4-core-8-threads-lga1700"
    ),
    ("tidd.ly", "/nike-af1"): _redirect(
        "https://www.awin1.com/cread.php?awinmid=17652&awinaffid=1408527"
        "&ued=https://www.nike.com.br/tenis-nike-air-force-1-07-se-025814.html%3Fcor%3D55"
        "&platform=sl",
        status=301,
    ),
    ("tidd.ly", "/awin-home"): _redirect(
        "http://www.awin1.com/cread.php?awinmid=17652&awinaffid=1408527"
        "&ued=https://www.nike.com.br/calcados/tenis",
        status=301,
    ),
    ("tenis.cc", "/netshoes-af1"): _redirect(
        "https://click.linksynergy.com/deeplink?id=abc&mid=43984"
        "&murl=https://www.netshoes.com.br/p/tenis-nike-air-force-JD8-8411-006%3Fcampaign%3Dafil_rakuten",
        status=301,
    ),
}


async def _sleep(_: float) -> None:
    return None


def run(test: Callable[[EgressHttpGateway, Site], Awaitable[None]], **options: Any) -> Site:
    """Start the local site, build a gateway that reaches it, and run ``test``."""
    site = Site()

    async def main() -> None:
        app = web.Application()
        app.router.add_route("*", "/{tail:.*}", site.handle)
        server = TestServer(app)
        await server.start_server()
        resolver = options.pop("resolver", None) or LoopbackResolver(server.port or 0)
        settings: dict[str, Any] = {
            "user_agent": UA,
            "product_token": PRODUCT,
            "rate_limiter": RateLimiter(rate_per_second=1000.0, burst=100),
            "resolver": resolver,
            "max_timeout_seconds": 0.5,
            "sleep": _sleep,
            **options,
        }
        try:
            async with EgressHttpGateway(**settings) as gateway:
                await test(gateway, site)
        finally:
            await server.close()

    asyncio.run(main())
    return site


def test_gateway_honours_the_http_client_contract() -> None:
    async def test(gateway: EgressHttpGateway, _: Site) -> None:
        await contract.check_http_client_contract(gateway, SCENARIO)

    run(test)


def test_url_resolver_honours_its_contract() -> None:
    async def test(gateway: EgressHttpGateway, _: Site) -> None:
        await contract.check_url_resolver_contract(EgressUrlResolver(gateway), SCENARIO)

    run(test)


def test_resolver_falls_back_to_get_when_head_is_refused() -> None:
    async def test(gateway: EgressHttpGateway, _: Site) -> None:
        canonical = await EgressUrlResolver(gateway).resolve("http://nohead.example/go")
        assert canonical.native_key == "amazon:B0BBWH1R8H"

    run(test)


def test_resolver_reads_the_store_link_from_location_without_visiting_it() -> None:
    """The store's robots.txt forbids the product page, yet the short link still resolves: the
    resolver reads where the shortener points and never requests the store's page (ADR 0065)."""

    async def test(gateway: EgressHttpGateway, site: Site) -> None:
        site.robots["www.amazon.com.br"] = web.Response(text="User-agent: *\nDisallow: /\n")
        canonical = await EgressUrlResolver(gateway).resolve(SCENARIO.shortener)
        assert canonical.native_key == "amazon:B0BBWH1R8H"
        assert canonical == contract.CanonicalUrl.parse(SCENARIO.landing)
        assert ("www.amazon.com.br", "/dp/B0BBWH1R8H") not in site.hits
        assert ("www.amazon.com.br", "/robots.txt") not in site.hits
        assert site.hits[("short.example", "/abc")] == 1
        record = gateway.metrics.records[-1]
        assert (record.outcome, record.status, record.redirects) == ("ok", 302, 1)

    run(test)


def test_resolver_follows_a_shortener_chain_until_the_store_link() -> None:
    async def test(gateway: EgressHttpGateway, site: Site) -> None:
        canonical = await EgressUrlResolver(gateway).resolve("http://short.example/to-shortener")
        assert canonical.native_key == "amazon:B0BBWH1R8H"
        assert site.hits[("short.example", "/abc")] == 1
        assert ("www.amazon.com.br", "/dp/B0BBWH1R8H") not in site.hits

    run(test)


def test_resolver_returns_a_store_link_without_any_request() -> None:
    async def test(gateway: EgressHttpGateway, site: Site) -> None:
        canonical = await EgressUrlResolver(gateway).resolve(SCENARIO.landing)
        assert canonical.native_key == "amazon:B0BBWH1R8H"
        assert site.hits == {}

    run(test)


def test_resolver_still_visits_a_location_that_is_not_a_product_link() -> None:
    """A redirect to a store home page is not a product link: it is requested, under robots.txt."""

    async def test(gateway: EgressHttpGateway, site: Site) -> None:
        site.robots["www.amazon.com.br"] = web.Response(text="User-agent: *\nDisallow: /\n")
        with pytest.raises(RobotsDisallowedError):
            await EgressUrlResolver(gateway).resolve("http://short.example/to-home")

    run(test)


def test_resolver_tries_get_when_head_is_not_found() -> None:
    async def test(gateway: EgressHttpGateway, site: Site) -> None:
        canonical = await EgressUrlResolver(gateway).resolve("http://headless.example/B0x")
        assert canonical.native_key == "amazon:B0BBWH1R8H"
        assert site.hits[("headless.example", "/B0x")] == 2  # HEAD, then GET
        assert ("www.amazon.com.br", "/dp/B0BBWH1R8H") not in site.hits

    run(test)


def test_resolver_refuses_a_link_that_leads_nowhere() -> None:
    """Never hand back the short link itself: it carries another affiliate's tag."""

    async def test(gateway: EgressHttpGateway, site: Site) -> None:
        with pytest.raises(UnresolvedLinkError) as caught:
            await EgressUrlResolver(gateway).resolve("http://dead.example/x")
        assert caught.value.url == "http://dead.example/x"
        assert site.hits[("dead.example", "/x")] == 2  # HEAD, then GET, before giving up

    run(test)


def test_resolver_refuses_a_shortener_that_answers_200() -> None:
    """A JavaScript redirect answers 200 on the shortener's own address: not a destination."""

    async def test(gateway: EgressHttpGateway, _: Site) -> None:
        with pytest.raises(UnresolvedLinkError):
            await EgressUrlResolver(gateway).resolve("http://example.com/feed.xml")

    run(test)


def test_resolver_refuses_a_store_shortener_that_answers_200() -> None:
    """s.shopee.com.br is on the store's domain, but its address is another affiliate's link."""

    async def test(gateway: EgressHttpGateway, _: Site) -> None:
        with pytest.raises(UnresolvedLinkError):
            await EgressUrlResolver(gateway).resolve("http://s.shopee.com.br/abc")

    run(test)


@pytest.mark.parametrize("path", ["/sample", "/opaanlp/1/2"])
def test_shopee_short_link_stops_at_its_affiliate_landing(path: str) -> None:
    """Shopee's robots.txt refuses "*utm_source=an_"; the landing's address names the product."""

    async def test(gateway: EgressHttpGateway, site: Site) -> None:
        site.robots["shopee.com.br"] = web.Response(
            text="User-agent: *\nDisallow: *utm_source=an_\n"
        )
        canonical = await EgressUrlResolver(gateway).resolve(f"http://s.shopee.com.br{path}")
        assert canonical.native_key == "shopee:123456.987654"
        assert canonical.value == "http://shopee.com.br/product/123456/987654"
        assert site.hits[("s.shopee.com.br", path)] == 1
        assert not any(host == "shopee.com.br" for host, _ in site.hits)  # no robots, no page

    run(test)


def test_pichau_short_link_resolves_without_its_anti_bot_page() -> None:
    """Pichau answers robots with 403; its own shortener points straight at the product slug."""

    async def test(gateway: EgressHttpGateway, site: Site) -> None:
        canonical = await EgressUrlResolver(gateway).resolve("http://pruuu.me/4jOWpTg")
        assert canonical.retailer == "pichau"
        assert not any(host == "www.pichau.com.br" for host, _ in site.hits)

    run(test)


def test_resolver_unwraps_awin_ued_without_visiting_awin_or_store() -> None:
    """tidd.ly -> awin1.com/cread.php?ued=<product> resolves despite Awin robots.txt."""

    async def test(gateway: EgressHttpGateway, site: Site) -> None:
        site.robots["www.awin1.com"] = web.Response(text="User-agent: *\nDisallow: /cread.php\n")
        site.robots["www.nike.com.br"] = web.Response(text="User-agent: *\nDisallow: /\n")
        canonical = await EgressUrlResolver(gateway).resolve("http://tidd.ly/nike-af1")
        assert canonical.retailer == "nike"
        assert canonical.native_id == "025814"
        assert (
            canonical.value
            == "https://www.nike.com.br/tenis-nike-air-force-1-07-se-025814.html?cor=55"
        )
        assert site.hits[("tidd.ly", "/nike-af1")] == 1
        assert not any(host == "www.awin1.com" for host, _ in site.hits)
        assert not any(host == "www.nike.com.br" for host, _ in site.hits)

    run(test)


def test_resolver_unwraps_linksynergy_murl_without_visiting_network_or_store() -> None:
    async def test(gateway: EgressHttpGateway, site: Site) -> None:
        site.robots["click.linksynergy.com"] = web.Response(text="User-agent: *\nDisallow: /\n")
        canonical = await EgressUrlResolver(gateway).resolve("http://tenis.cc/netshoes-af1")
        assert canonical.retailer == "netshoes"
        assert canonical.native_id == "JD8-8411-006"
        assert "campaign=" not in canonical.value
        assert not any(host == "click.linksynergy.com" for host, _ in site.hits)
        assert not any(host == "www.netshoes.com.br" for host, _ in site.hits)

    run(test)


def test_resolver_unwraps_direct_awin_url_without_any_request() -> None:
    async def test(gateway: EgressHttpGateway, site: Site) -> None:
        direct = (
            "https://www.awin1.com/cread.php?awinmid=17652&awinaffid=1"
            "&ued=https://www.nike.com.br/air-force-1-07-lv8-097902.html"
        )
        canonical = await EgressUrlResolver(gateway).resolve(direct)
        assert canonical.native_key == "nike:097902"
        assert site.hits == {}

    run(test)


@pytest.mark.parametrize(
    ("target_url", "expected_key"),
    [
        (
            "https://www.gigantec.com.br/processador-amd-ryzen-5-5600-am4.html",
            "gigantec:processador-amd-ryzen-5-5600-am4",
        ),
        (
            "https://shop.samsung.com/br/galaxy-s25-ultra-512gb/p",
            "shopsamsung:galaxy-s25-ultra-512gb",
        ),
        (
            "https://www.motorola.com.br/smartphone-moto-g85-5g-256gb/p",
            "motorola:smartphone-moto-g85-5g-256gb",
        ),
    ],
)
def test_resolver_unwraps_awin_url_for_awin_br_stores(target_url: str, expected_key: str) -> None:
    async def test(gateway: EgressHttpGateway, site: Site) -> None:
        direct = f"https://www.awin1.com/cread.php?awinmid=1001&awinaffid=1&ued={target_url}"
        canonical = await EgressUrlResolver(gateway).resolve(direct)
        assert canonical.native_key == expected_key
        assert site.hits == {}

    run(test)


def test_resolver_does_not_unwrap_awin_non_product_destination() -> None:
    """When ued= is a category page (no native_id), normal robots.txt rules still apply."""

    async def test(gateway: EgressHttpGateway, site: Site) -> None:
        site.robots["www.awin1.com"] = web.Response(text="User-agent: *\nDisallow: /cread.php\n")
        with pytest.raises(RobotsDisallowedError):
            await EgressUrlResolver(gateway).resolve("http://tidd.ly/awin-home")

    run(test)


def test_resolver_accepts_a_store_page_that_is_not_a_product() -> None:
    async def test(gateway: EgressHttpGateway, _: Site) -> None:
        canonical = await EgressUrlResolver(gateway).resolve("http://short.example/to-home")
        assert canonical.retailer == "amazon"

    run(test)


def test_retry_after_on_503_is_honoured_then_retried() -> None:
    async def test(gateway: EgressHttpGateway, site: Site) -> None:
        response = await gateway.fetch(HttpRequest(url="http://flaky.example/item"))
        assert (response.status, response.body) == (200, b"recovered")
        assert site.hits[("flaky.example", "/item")] == 2

    run(test)


def test_403_is_returned_and_never_retried() -> None:
    async def test(gateway: EgressHttpGateway, site: Site) -> None:
        response = await gateway.fetch(HttpRequest(url="http://blocked.example/item"))
        assert response.status == 403
        assert site.hits[("blocked.example", "/item")] == 1

    run(test)


def test_etag_cache_answers_304_from_the_stored_body() -> None:
    async def test(gateway: EgressHttpGateway, site: Site) -> None:
        first = await gateway.fetch(HttpRequest(url="http://feeds.example/rss"))
        second = await gateway.fetch(HttpRequest(url="http://feeds.example/rss"))
        assert (first.from_cache, second.from_cache) == (False, True)
        assert second.body == b"feed v1"
        assert site.seen_headers[("feeds.example", "/rss")]["If-None-Match"] == '"v1"'

    run(test, cache=HttpCache())


def test_user_agent_cannot_be_replaced_and_303_becomes_get() -> None:
    async def test(gateway: EgressHttpGateway, _: Site) -> None:
        request = HttpRequest(
            url="http://seen.example/post", method="POST", headers={"User-Agent": "x"}, body=b"1"
        )
        response = await gateway.fetch(request)
        assert response.body == b'{"method": "GET", "ua": "Uirasu/0.2 (test)", "auth": null}'

    run(test)


def test_credentials_are_dropped_when_a_redirect_leaves_the_origin() -> None:
    async def test(gateway: EgressHttpGateway, _: Site) -> None:
        request = HttpRequest(url="http://seen.example/away", headers={"Authorization": "t"})
        response = await gateway.fetch(request)
        assert b'"auth": null' in response.body

    run(test)


def test_repeated_headers_are_joined() -> None:
    async def test(gateway: EgressHttpGateway, _: Site) -> None:
        response = await gateway.fetch(HttpRequest(url="http://headers.example/"))
        assert response.header("x-tag") == "a, b"

    run(test)


@pytest.mark.parametrize("status", [500, 503, 429])
def test_unreachable_robots_txt_disallows_everything(status: int) -> None:
    async def test(gateway: EgressHttpGateway, site: Site) -> None:
        site.robots["down.example"] = web.Response(status=status)
        with pytest.raises(RobotsDisallowedError):
            await gateway.fetch(HttpRequest(url="http://down.example/x"))

    run(test, max_retries=0)


def test_metrics_record_each_fetch_without_paths() -> None:
    metrics = GatewayMetrics()

    async def test(gateway: EgressHttpGateway, _: Site) -> None:
        await gateway.fetch(HttpRequest(url="http://example.com/feed.xml"))
        await gateway.fetch(HttpRequest(url="http://example.com/missing"))
        with pytest.raises(RobotsDisallowedError):
            await gateway.fetch(HttpRequest(url="http://example.com/private/page"))

    run(test, metrics=metrics)
    assert [r.outcome for r in metrics.records] == ["ok", "http_error", "RobotsDisallowedError"]
    assert {r.domain for r in metrics.records} == {"example.com"}
    assert metrics.snapshot()["requests"] == 3


def test_a_cancelled_fetch_is_not_counted_as_ok() -> None:
    metrics = GatewayMetrics()

    async def test(gateway: EgressHttpGateway, _: Site) -> None:
        task = asyncio.create_task(gateway.fetch(HttpRequest(url="http://slow.example/item")))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    run(test, metrics=metrics, max_timeout_seconds=5)
    assert [r.outcome for r in metrics.records] == ["CancelledError"]


def test_connection_failure_is_a_transport_error() -> None:
    async def test(gateway: EgressHttpGateway, _: Site) -> None:
        with pytest.raises(TransportError) as caught:
            await gateway.fetch(HttpRequest(url="http://example.com/feed.xml"))
        assert caught.value.url == "http://example.com/robots.txt"

    closed = socket.socket()
    closed.bind(("127.0.0.1", 0))
    port = closed.getsockname()[1]
    closed.close()
    run(test, resolver=LoopbackResolver(port))


def test_production_resolver_refuses_a_name_that_points_inside() -> None:
    """With the SSRF-safe resolver, the same loopback mapping is refused before connecting."""

    async def test(gateway: EgressHttpGateway, _: Site) -> None:
        with pytest.raises(SsrfViolationError) as caught:
            await gateway.fetch(HttpRequest(url="http://example.com/feed.xml"))
        assert caught.value.url == "http://example.com/robots.txt"  # the first request made
        assert "127.0.0.1" in str(caught.value)

    site = Site()

    async def main() -> None:
        app = web.Application()
        app.router.add_route("*", "/{tail:.*}", site.handle)
        server = TestServer(app)
        await server.start_server()
        try:
            resolver = SsrfSafeResolver(LoopbackResolver(server.port or 0))
            async with EgressHttpGateway(
                user_agent=UA, product_token=PRODUCT, resolver=resolver, sleep=_sleep
            ) as gateway:
                await test(gateway, site)
        finally:
            await server.close()

    asyncio.run(main())
    assert site.hits == {}  # nothing reached the server


def test_default_resolver_refuses_localhost() -> None:
    async def main() -> None:
        resolver = SsrfSafeResolver()
        try:
            with pytest.raises(SsrfViolationError):
                await resolver.resolve("localhost", 80)
        finally:
            await resolver.close()

    asyncio.run(main())


def test_retries_are_bounded_even_with_short_waits() -> None:
    async def test(gateway: EgressHttpGateway, site: Site) -> None:
        with pytest.raises(RateLimitExhaustedError) as caught:
            await gateway.fetch(HttpRequest(url="http://busy-forever.example/item"))
        assert caught.value.retry_after_seconds == 1.0
        assert site.hits[("busy-forever.example", "/item")] == 2  # first try + one retry

    run(test, max_retries=1)


def test_a_huge_robots_txt_is_read_up_to_500_kib() -> None:
    async def test(gateway: EgressHttpGateway, site: Site) -> None:
        padding = "#" * (600 * 1024)
        site.robots["big.example"] = web.Response(
            text=f"User-agent: *\nDisallow: /early\n{padding}\nDisallow: /late\n"
        )
        with pytest.raises(RobotsDisallowedError):
            await gateway.fetch(HttpRequest(url="http://big.example/early"))
        response = await gateway.fetch(HttpRequest(url="http://big.example/late"))
        assert response.status == 404  # allowed: the rule past 500 KiB was never read

    run(test)


def test_cross_origin_redirects_keep_only_safe_headers() -> None:
    async def test(gateway: EgressHttpGateway, _: Site) -> None:
        request = HttpRequest(
            url="http://seen.example/away-keys",
            headers={"X-Api-Key": "SECRET", "Accept": "text/html", "Accept-Language": "pt-BR"},
        )
        seen = json.loads((await gateway.fetch(request)).body)
        assert "x-api-key" not in seen
        assert (seen["accept"], seen["accept-language"], seen["host"]) == (
            "text/html",
            "pt-BR",
            "other.example",
        )

    run(test)


def test_same_origin_redirects_keep_the_callers_headers_but_never_its_host() -> None:
    async def test(gateway: EgressHttpGateway, _: Site) -> None:
        request = HttpRequest(
            url="http://seen.example/same-origin",
            headers={"X-Api-Key": "SECRET", "Host": "intranet.example"},
        )
        seen = json.loads((await gateway.fetch(request)).body)
        assert (seen["x-api-key"], seen["host"]) == ("SECRET", "seen.example")

    run(test)


def test_head_stays_head_after_303() -> None:
    async def test(gateway: EgressHttpGateway, site: Site) -> None:
        response = await gateway.fetch(
            HttpRequest(url="http://seen.example/head-303", method="HEAD")
        )
        assert (response.status, response.body) == (200, b"")
        assert site.hits[("seen.example", "/head-target")] == 1

    run(test)


def test_body_headers_do_not_follow_a_post_turned_into_get() -> None:
    async def test(gateway: EgressHttpGateway, _: Site) -> None:
        request = HttpRequest(
            url="http://seen.example/post",
            method="POST",
            headers={"Content-Type": "application/json", "Content-Encoding": "identity"},
            body=b"{}",
        )
        response = await gateway.fetch(request)
        assert json.loads(response.body)["method"] == "GET"

    run(test)


def test_metrics_keep_status_and_redirects_of_a_failed_fetch() -> None:
    metrics = GatewayMetrics()

    async def test(gateway: EgressHttpGateway, _: Site) -> None:
        with pytest.raises(SsrfViolationError):
            await gateway.fetch(HttpRequest(url=SCENARIO.to_private))

    run(test, metrics=metrics)
    (entry,) = metrics.records
    assert (entry.status, entry.redirects, entry.outcome) == (302, 1, "SsrfViolationError")
