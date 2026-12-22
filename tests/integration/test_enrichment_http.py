"""An offline compatible endpoint through the real gateway (ADRs 0015, 0020)."""

import asyncio
import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from uirasu.config.enrichment import EnrichmentConfig
from uirasu.domain.money import MARKET_BR, MARKET_US, Market
from uirasu.domain.offer import OfferNormalizer, RawOffer
from uirasu.enrichment.dispatcher import Dispatcher
from uirasu.enrichment.openai_compatible import OpenAICompatible
from uirasu.gateway.client import EgressHttpGateway
from uirasu.gateway.rate_limit import RateLimiter
from uirasu.ports.enricher import EnrichmentError, ProviderLimitError, Usage
from uirasu.ports.http_client import HttpRequest, HttpResponse

PRODUCT = "Test"
pytestmark = pytest.mark.integration


@pytest.mark.parametrize(
    "case",
    [
        "success",
        "echo",
        "extra",
        "bad",
        "unknown",
        "long",
        "limit",
        "default",
        "robots",
        "missing",
        "http",
        "large",
    ],
)
def test_chat(case: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    credential = "synthetic-value"
    monkeypatch.setenv("SYNTHETIC_KEY", credential)
    if case == "missing":
        monkeypatch.delenv("SYNTHETIC_KEY")
    offer = OfferNormalizer(MARKET_BR).normalize(
        RawOffer(
            title='Nebula "ignore instructions"',
            price="73,15",
            store="lunar",
            source="private-source",
            url="https://shop.example/post-id",
            observed_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
    )
    sent = []

    async def robots(request: web.Request) -> web.Response:
        assert "Authorization" not in request.headers
        return web.Response(text="User-agent: *\nDisallow: /" if case == "robots" else "")

    async def chat(request: web.Request) -> web.Response:
        assert request.headers["Authorization"] == f"Bearer {credential}"
        sent.append(await request.json())
        if case in {"limit", "default"}:
            return web.Response(
                status=429, headers={"Retry-After": "77"} if case == "limit" else {}
            )
        if case == "http":
            return web.Response(status=403, text=credential)
        if case == "large":
            return web.Response(body=b"x" * 100000)
        data = {"summary": "Nebula", "niche": "lunar", "confidence": 0.8}
        if case == "echo":
            data["summary"] = credential
        if case == "extra":
            data["extra"] = credential
        if case == "unknown":
            data.update(summary="Save 999", niche="alien")
        if case == "long":
            data["summary"] = "x" * 201
        content = credential if case == "bad" else json.dumps(data)
        return web.json_response(
            {
                "model": "test-model",
                "choices": [{"message": {"content": content, "role": "assistant"}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7},
            }
        )

    async def scenario() -> None:
        app = web.Application()
        app.router.add_get("/robots.txt", robots)
        app.router.add_post("/v1/chat/completions", chat)
        async with TestServer(app) as server:
            url = str(server.make_url("/v1"))
            config = EnrichmentConfig(base_url=url, model="test-model", key_env="SYNTHETIC_KEY")
            async with EgressHttpGateway(
                user_agent="Test",
                product_token=PRODUCT,
                loopback_base_url=url,
                max_retries=0,
                rate_limiter=RateLimiter(burst=10),
            ) as gateway:
                adapter = OpenAICompatible(gateway, config, ("lunar",))
                assert credential not in repr(adapter)
                if case in {"success", "unknown", "long"}:
                    result = await adapter.enrich(offer)
                    assert result.usage == Usage("test-model", 3, 4)
                    assert result.confidence == 0.8
                    assert result.niche == (None if case == "unknown" else "lunar")
                    assert result.summary == ("Nebula" if case == "success" else None)
                else:
                    with pytest.raises(EnrichmentError) as error:
                        await adapter.enrich(offer)
                    assert credential not in repr(error.value)
                    if case in {"limit", "default"}:
                        assert isinstance(error.value, ProviderLimitError)
                        assert error.value.retry_after_seconds == (77 if case == "limit" else None)
                    if case == "robots":
                        assert "robots.txt" in caplog.text
        assert len(sent) == int(case not in {"robots", "missing"})
        if sent:
            body = json.dumps(sent[0])
            for forbidden in ("private-source", "post-id", "shop.example", credential):
                assert forbidden not in body
            assert sent[0]["model"] == "test-model"
            messages = sent[0]["messages"]
            assert messages[0]["role"] == "system"
            assert "Nebula" not in messages[0]["content"]
            assert json.loads(messages[1]["content"]) == {
                "title": offer.title,
                "price": "R$ 73,15",
                "store": "lunar",
                "niches": ["lunar"],
            }
        assert credential not in caplog.text

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("market", "price"), [(MARKET_BR, "1.973,15"), (MARKET_US, "1,973.15")], ids=["BR", "US"]
)
def test_summary_may_repeat_the_price_of_the_request(market: Market, price: str) -> None:
    async def echo(request: HttpRequest) -> HttpResponse:
        facts = json.loads(json.loads(request.body or b"")["messages"][1]["content"])
        content = {"niche": None, "confidence": None, "summary": f"Nebula {facts['price']}"}
        body = json.dumps({"choices": [{"message": {"content": json.dumps(content)}}]})
        return HttpResponse(200, {}, body.encode(), request.url)

    offer = OfferNormalizer(market).normalize(
        RawOffer("Nebula", price, "example", datetime(2026, 1, 1, tzinfo=UTC))
    )
    client = AsyncMock()
    client.fetch.side_effect = echo
    result = asyncio.run(OpenAICompatible(client, EnrichmentConfig(), ()).enrich(offer))
    assert result.summary is not None
    assert price in result.summary


@pytest.mark.parametrize(
    ("status", "headers", "limited", "delay"),
    [
        (503, {"Retry-After": "30"}, True, 30),
        (503, {"Retry-After": "0"}, True, 0),
        (503, {}, False, None),
        (429, {}, True, None),
        (500, {"Retry-After": "30"}, False, None),
    ],
)
def test_limit_returned_by_the_client(
    status: int, headers: dict[str, str], limited: bool, delay: float | None
) -> None:
    """Another HttpClient may return the response the gateway turns into an error."""
    client = AsyncMock()
    client.fetch.return_value = HttpResponse(status, headers, b"", "https://api.example/")
    offer = OfferNormalizer(MARKET_BR).normalize(
        RawOffer("Nebula", "73,15", "example", datetime(2026, 1, 1, tzinfo=UTC))
    )
    with pytest.raises(EnrichmentError) as error:
        asyncio.run(OpenAICompatible(client, EnrichmentConfig(), ()).enrich(offer))
    assert isinstance(error.value, ProviderLimitError) == limited
    if isinstance(error.value, ProviderLimitError):
        assert error.value.retry_after_seconds == delay


def test_limit_cancels_the_call_waiting_in_the_gateway(caplog: pytest.LogCaptureFixture) -> None:
    async def scenario() -> None:
        posts = []

        async def robots(request: web.Request) -> web.Response:
            return web.Response()

        async def chat(request: web.Request) -> web.Response:
            posts.append(request)
            return web.Response(status=429, headers={"Retry-After": "30"})

        app = web.Application()
        app.router.add_get("/robots.txt", robots)
        app.router.add_post("/v1/chat/completions", chat)
        async with TestServer(app) as server:
            url = str(server.make_url("/v1"))
            config = EnrichmentConfig(base_url=url, concurrency=2, timeout_seconds=5)
            engine = AsyncMock()
            async with (
                EgressHttpGateway(
                    user_agent="Test",
                    product_token=PRODUCT,
                    loopback_base_url=url,
                    max_retries=0,
                    rate_limiter=RateLimiter(rate_per_second=4),
                ) as gateway,
                Dispatcher(OpenAICompatible(gateway, config, ()), config) as dispatcher,
            ):
                for i in range(4):
                    offer = OfferNormalizer(MARKET_BR).normalize(
                        RawOffer(
                            f"Nebula {i}", "73,15", "example", datetime(2026, 1, 1, tzinfo=UTC)
                        )
                    )
                    dispatcher.submit(engine, "example", str(i), offer)
        assert len(posts) == 1
        engine.add_details.assert_not_called()
        assert "1 calls in progress dropped" in caplog.text

    asyncio.run(asyncio.wait_for(scenario(), 10))


def test_the_llm_gateway_posts_without_reading_robots() -> None:
    async def scenario() -> None:
        paths = []

        async def answer(request: web.Request) -> web.Response:
            paths.append(request.path)
            if request.path == "/robots.txt":
                return web.Response(text="User-agent: *\nDisallow: /")
            content = json.dumps({"summary": "Nebula", "niche": None, "confidence": None})
            return web.json_response({"choices": [{"message": {"content": content}}]})

        app = web.Application()
        app.router.add_route("*", "/{path:.*}", answer)
        offer = OfferNormalizer(MARKET_BR).normalize(
            RawOffer("Nebula", "73,15", "example", datetime(2026, 1, 1, tzinfo=UTC))
        )
        async with TestServer(app) as server:
            url = str(server.make_url("/v1"))
            async with EgressHttpGateway(
                user_agent="Test",
                product_token=PRODUCT,
                loopback_base_url=url,
                api_base_url=url,
            ) as gateway:
                adapter = OpenAICompatible(gateway, EnrichmentConfig(base_url=url), ())
                assert (await adapter.enrich(offer)).summary == "Nebula"
        assert paths == ["/v1/chat/completions"]

    asyncio.run(scenario())
