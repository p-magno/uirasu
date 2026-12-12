"""The RSS/Atom Source through the Egress HTTP Gateway (issue #49, ADR 0039-0041).

Feeds are synthetic and served offline: a scripted ``HttpClient`` for the Source's own rules, and
``aiohttp``'s local test server behind the real gateway for the ETag path (a second poll gets a
``304`` and yields nothing).
"""

from __future__ import annotations

import asyncio
import importlib.util
import io
import json
import logging
import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.adapters.terminal_publisher import TerminalPublisher
from uirasu.app.engine import Engine
from uirasu.app.log import JsonFormatter
from uirasu.app.runner import run_once
from uirasu.config.feeds import FeedConfig
from uirasu.config.loader import load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.money import MARKET_BR
from uirasu.gateway.client import EgressHttpGateway
from uirasu.gateway.rate_limit import RateLimiter
from uirasu.plugins import PluginError, load_source
from uirasu.ports.http_client import (
    HttpRequest,
    HttpResponse,
    RateLimitExhaustedError,
    RedirectLimitError,
    ResponseTooLargeError,
    RobotsDisallowedError,
    SsrfViolationError,
    TransportError,
)
from uirasu.ports.source import SourcePost
from uirasu.sources.rss_feed import FEEDS_ENV, RssFeedSource

pytestmark = pytest.mark.integration

TESTS = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 1, 15, 30, tzinfo=UTC)
URL = "https://deals.example/feed.xml"


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


ports = _load("ports_contract_rss", TESTS / "contract" / "test_ports.py")
gateway_tests = _load("gateway_tests_rss", TESTS / "integration" / "test_egress_gateway.py")


def rss(*items: str) -> bytes:
    channel = f"<channel><title>Promos</title>{''.join(items)}</channel>"
    return f"<rss version='2.0'>{channel}</rss>".encode()


def item(
    guid: str,
    title: str,
    *,
    link: str | None = "https://www.kabum.com.br/produto/900002/water-cooler-240mm",
    published: str | None = "Tue, 01 Dec 2026 12:00:00 -0300",
    extra: str = "",
) -> str:
    parts = [f"<guid>{guid}</guid>", f"<title>{title}</title>", extra]
    if link is not None:
        parts.append(f"<link>{link}</link>")
    if published is not None:
        parts.append(f"<pubDate>{published}</pubDate>")
    return f"<item>{''.join(parts)}</item>"


FEED = rss(
    item("p-2", "Water Cooler 240mm ARGB por R$ 199,90"),  # newest first, as feeds list them
    item("p-1", "SSD Kingston NV2 1TB por R$ 299,90", published="Tue, 01 Dec 2026 11:00:00 -0300"),
)


def feed(**changes: Any) -> FeedConfig:
    settings: dict[str, Any] = {"source": "promo-feed", "url": URL, "market": "BR", **changes}
    return FeedConfig.model_validate(settings)


class ScriptedClient:
    """An HttpClient that answers each fetch with the next scripted response or error."""

    def __init__(self, *answers: HttpResponse | BaseException) -> None:
        self.answers = list(answers)
        self.requests: list[HttpRequest] = []

    async def fetch(self, request: HttpRequest) -> HttpResponse:
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


def ok(body: bytes, *, from_cache: bool = False) -> HttpResponse:
    return HttpResponse(status=200, headers={}, body=body, final_url=URL, from_cache=from_cache)


async def no_sleep(_: float) -> None:
    return None


def source(client: ScriptedClient, polls: int = 1, **changes: Any) -> RssFeedSource:
    return RssFeedSource(
        "promo-feed",
        feed(**changes),
        client,
        sleep=no_sleep,
        clock=lambda: NOW,
        polls=polls,
    )


def collect(src: RssFeedSource) -> list[SourcePost]:
    async def main() -> list[SourcePost]:
        events = []
        async for event in src.events():
            assert isinstance(event, SourcePost)
            events.append(event)
        return events

    return asyncio.run(main())


@pytest.fixture
def logs() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("uirasu.sources")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    yield stream
    logger.removeHandler(handler)


def entries(stream: io.StringIO) -> list[dict[str, Any]]:
    return [json.loads(line) for line in stream.getvalue().splitlines()]


def test_the_rss_source_honours_the_source_contract() -> None:
    events = asyncio.run(ports.check_source_contract(source(ScriptedClient(ok(FEED))), at_least=2))
    assert len(events) == 2


def test_items_become_posts_oldest_first() -> None:
    client = ScriptedClient(ok(FEED))
    first, second = collect(source(client))
    assert (first.post_id, second.post_id) == ("p-1", "p-2")
    assert first.posted_at == datetime(2026, 12, 1, 14, 0, tzinfo=UTC)
    assert first.offer.title == "SSD Kingston NV2 1TB por R$ 299,90"
    assert first.offer.price == "R$ 299,90"
    assert first.offer.observed_at == first.posted_at
    assert first.offer.url == "https://www.kabum.com.br/produto/900002/water-cooler-240mm"
    assert first.offer.source == "promo-feed"
    assert first.seller is None
    assert client.requests[0].url == URL
    assert client.requests[0].method == "GET"


def test_an_item_is_yielded_once_across_polls() -> None:
    newer = rss(item("p-3", "Mouse Logitech G203 R$ 99,90"))
    client = ScriptedClient(ok(FEED), ok(FEED + b""), ok(newer))
    posts = collect(source(client, polls=3))
    assert [p.post_id for p in posts] == ["p-1", "p-2", "p-3"]


def test_a_cached_answer_is_not_parsed_again() -> None:
    # The gateway answers a 304 from its ETag cache (ADR 0015): nothing changed in the feed.
    client = ScriptedClient(ok(FEED), ok(b"<not even xml", from_cache=True))
    assert len(collect(source(client, polls=2))) == 2


def test_items_older_than_max_age_are_not_published() -> None:
    old = rss(item("p-9", "Monitor LG R$ 799,90", published="Sun, 29 Nov 2026 15:00:00 -0000"))
    assert collect(source(ScriptedClient(ok(old)), max_age_hours=48)) == []
    assert len(collect(source(ScriptedClient(ok(old)), max_age_hours=49))) == 1


def test_a_future_or_missing_date_is_now() -> None:
    body = rss(
        item("p-1", "Fone JBL R$ 149,90", published="Wed, 02 Dec 2026 12:00:00 -0000"),
        item("p-2", "Fone Sony R$ 249,90", published=None),
    )
    posts = collect(source(ScriptedClient(ok(body))))
    assert [p.posted_at for p in posts] == [NOW, NOW]


def test_skipped_items_are_logged_with_the_whole_title(logs: io.StringIO) -> None:
    body = rss(
        item("p-1", "de R$ 399 por R$ 299 Monitor"),
        item("p-2", "Notebook 10x de R$ 299,90"),
        item("p-3", "Cadeira gamer sem preço"),
        item("p-4", "Fone R$ 99,90", link=None),
        item("p-5", "", link="https://www.kabum.com.br/produto/1/x"),
    )
    assert collect(source(ScriptedClient(ok(body)))) == []
    skipped = [(e["post_id"], e["reason"], e["title"]) for e in entries(logs)]
    assert skipped == [
        ("p-5", "no title", ""),
        ("p-4", "no link", "Fone R$ 99,90"),
        ("p-3", "no price", "Cadeira gamer sem preço"),
        ("p-2", "installment price", "Notebook 10x de R$ 299,90"),
        ("p-1", "several prices", "de R$ 399 por R$ 299 Monitor"),
    ]
    assert {e["message"] for e in entries(logs)} == {"feed item skipped"}
    assert {e["source"] for e in entries(logs)} == {"promo-feed"}


def test_the_price_field_wins_over_the_title(logs: io.StringIO) -> None:
    body = rss(
        item("p-1", "de R$ 399 por R$ 299", extra='<merchant price="R$ 299,00"/>'),
        item("p-2", "Fone R$ 99,90", extra='<merchant price="grátis"/>'),
        item("p-3", "Fone R$ 99,90"),
    )
    posts = collect(source(ScriptedClient(ok(body)), price_field="merchant@price"))
    assert [(p.post_id, p.offer.price) for p in posts] == [("p-1", "R$ 299,00")]
    assert [(e["post_id"], e["reason"]) for e in entries(logs)] == [
        ("p-3", "no price field"),
        ("p-2", "unreadable price field"),
    ]


def test_a_long_guid_becomes_a_stable_post_id() -> None:
    guid = "https://deals.example/d/" + "x" * 300
    body = rss(item(guid, "Fone R$ 99,90"))
    (first,) = collect(source(ScriptedClient(ok(body))))
    (again,) = collect(source(ScriptedClient(ok(body))))
    assert first.post_id == again.post_id
    assert len(first.post_id) == 64


def test_refusals_and_bad_feeds_are_logged_and_polling_goes_on(logs: io.StringIO) -> None:
    refused = HttpResponse(status=403, headers={}, body=b"", final_url=URL)
    client = ScriptedClient(
        refused,
        RateLimitExhaustedError("busy", url=URL, retry_after_seconds=60),
        RobotsDisallowedError("robots.txt disallows this URL", url=URL),
        SsrfViolationError("internal address", url=URL),
        RedirectLimitError("too many redirects", url=URL, hops=10),
        ResponseTooLargeError("body is larger than 2097152 bytes", url=URL),
        ok(b"<!DOCTYPE rss><rss/>"),
        ok(b'<?xml version="1.0" encoding="shift_jis"?><rss><channel/></rss>'),
        ok(FEED),
    )
    assert len(collect(source(client, polls=9))) == 2
    problems = [(e["level"], e["message"], e.get("error_type")) for e in entries(logs)]
    assert problems == [
        ("warning", "feed answered an error status", None),
        ("warning", "feed rate limited", None),
        ("warning", "feed refused by the gateway", "RobotsDisallowedError"),
        ("warning", "feed refused by the gateway", "SsrfViolationError"),
        ("warning", "feed refused by the gateway", "RedirectLimitError"),
        ("error", "feed could not be read", None),
        ("error", "feed could not be read", None),
        ("error", "feed could not be read", None),
    ]
    assert entries(logs)[0]["status"] == 403


def test_a_network_failure_ends_the_stream_for_the_runner_to_restart() -> None:
    # TransportError is transient: run_forever restarts the stream, which keeps what it has seen.
    client = ScriptedClient(ok(FEED), TransportError("connection reset", url=URL))
    src = source(client, polls=2)
    with pytest.raises(TransportError):
        collect(src)
    client.answers += [ok(FEED), ok(FEED)]
    assert collect(src) == []  # restarted: what it already posted is not posted again


def test_closing_the_stream_closes_the_client() -> None:
    closed: list[bool] = []

    async def closer() -> None:
        closed.append(True)

    src = RssFeedSource(
        "promo-feed",
        feed(),
        ScriptedClient(ok(FEED)),
        sleep=no_sleep,
        clock=lambda: NOW,
        closer=closer,
    )

    async def first_only() -> None:
        stream = src.events()
        async for _ in stream:
            break
        await stream.aclose()

    asyncio.run(first_only())
    assert closed == [True]


def test_the_source_waits_poll_minutes_between_polls() -> None:
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    src = RssFeedSource(
        "promo-feed",
        feed(poll_minutes=15),
        ScriptedClient(ok(FEED), ok(FEED), ok(FEED)),
        sleep=sleep,
        clock=lambda: NOW,
        polls=3,
    )
    collect(src)
    assert waits == [900, 900]


def test_feed_posts_reach_the_engine() -> None:
    out = io.StringIO()
    engine = Engine(
        load_config(DEFAULT_CONFIG),
        {"terminal": TerminalPublisher(out)},
        InMemoryOfferRepository(),
        market=MARKET_BR,
    )
    report = asyncio.run(run_once(source(ScriptedClient(ok(FEED))), engine))
    assert report.handled == 2
    # "promo-feed" did not opt in to republication (ADR 0006): only the personal radar gets it.
    assert "-> personal-resale [resale_opportunity]" in out.getvalue()
    assert "SSD Kingston NV2 1TB por R$ 299,90 | R$ 299,90" in out.getvalue()
    assert "-> public-" not in out.getvalue()


def test_a_second_poll_gets_304_from_the_real_gateway() -> None:
    seen: list[str | None] = []

    async def handle(request: web.Request) -> web.StreamResponse:
        if request.path == "/robots.txt":
            return web.Response(status=404)
        seen.append(request.headers.get("If-None-Match"))
        if request.headers.get("If-None-Match") == '"v1"':
            return web.Response(status=304, headers={"ETag": '"v1"'})
        return web.Response(body=FEED, headers={"ETag": '"v1"'}, content_type="application/rss+xml")

    async def main() -> list[SourcePost]:
        app = web.Application()
        app.router.add_route("GET", "/{tail:.*}", handle)
        server = TestServer(app)
        await server.start_server()
        gateway = EgressHttpGateway(
            user_agent=gateway_tests.UA,
            product_token=gateway_tests.PRODUCT,
            rate_limiter=RateLimiter(rate_per_second=1000.0, burst=100),
            resolver=gateway_tests.LoopbackResolver(server.port or 0),
            max_timeout_seconds=2,
        )
        src = RssFeedSource(
            "promo-feed",
            feed(url="http://deals.example/feed.xml"),
            gateway,
            sleep=no_sleep,
            clock=lambda: NOW,
            polls=2,
            closer=gateway.close,
        )
        try:
            return [event async for event in src.events()]  # type: ignore[misc]
        finally:
            await server.close()

    posts = asyncio.run(main())
    assert len(posts) == 2  # the 304 poll yields nothing new
    assert seen == [None, '"v1"']


class TestPlugin:
    def test_the_rss_plugin_reads_its_feeds_file(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        path = tmp_path / "feeds.toml"
        path.write_text(
            f'[[feeds]]\nsource = "promo-feed"\nurl = "{URL}"\nmarket = "BR"\n', encoding="utf-8"
        )
        monkeypatch.setenv(FEEDS_ENV, str(path))
        built = load_source("rss", "promo-feed")
        assert isinstance(built, RssFeedSource)
        assert built.id == "promo-feed"

    def test_without_the_variable_the_plugin_says_what_to_set(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv(FEEDS_ENV, raising=False)
        with pytest.raises(PluginError, match=FEEDS_ENV):
            load_source("rss", "promo-feed")


def test_a_source_serves_only_its_own_feed() -> None:
    with pytest.raises(ValueError, match="serves Source 'promo-feed'"):
        RssFeedSource("other", feed(), ScriptedClient())


def test_the_oldest_ids_are_forgotten_past_the_limit() -> None:
    client = ScriptedClient(ok(FEED), ok(FEED))
    src = RssFeedSource(
        "promo-feed", feed(), client, sleep=no_sleep, clock=lambda: NOW, polls=2, max_seen=1
    )
    # With room for one id, the second poll has forgotten p-1 and then p-2.
    assert [p.post_id for p in collect(src)] == ["p-1", "p-2", "p-1", "p-2"]


def test_an_item_without_id_or_link_is_logged(logs: io.StringIO) -> None:
    body = rss("<item><title>Fone R$ 99,90</title></item>")
    assert collect(source(ScriptedClient(ok(body)))) == []
    assert [(e["post_id"], e["reason"]) for e in entries(logs)] == [(None, "no link")]
