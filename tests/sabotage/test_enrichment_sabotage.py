"""Exact origin -> any private host; validated summary -> invented number (ADR 0020)."""

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

from uirasu.config.enrichment import EnrichmentConfig
from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.offer import OfferNormalizer, RawOffer
from uirasu.enrichment.dispatcher import Dispatcher
from uirasu.enrichment.guard import safe_summary
from uirasu.enrichment.openai_compatible import OpenAICompatible
from uirasu.gateway.client import EgressHttpGateway, SsrfSafeResolver
from uirasu.ports.enricher import Enrichment, EnrichmentError, ProviderLimitError
from uirasu.ports.http_client import HttpRequest, HttpResponse, SsrfViolationError

PRODUCT = "Test"
pytestmark = pytest.mark.sabotage
LOCAL = "http://127.0.0.1:11434/v1"


def test_local_scope() -> None:
    async def scenario() -> None:
        async with EgressHttpGateway(user_agent="Test", product_token=PRODUCT) as ordinary:
            with pytest.raises(SsrfViolationError):
                await ordinary.fetch(HttpRequest(LOCAL))
        async with EgressHttpGateway(
            user_agent="Test", product_token=PRODUCT, loopback_base_url=LOCAL
        ) as gateway:
            for host in [
                "127.0.0.2",
                "localhost",
                "[::1]",
                "10.0.0.1",
                "192.168.1.1",
                "169.254.169.254",
            ]:
                with pytest.raises(SsrfViolationError):
                    await gateway.fetch(HttpRequest(LOCAL.replace("127.0.0.1", host)))
            for target in [LOCAL.replace("11434", "123"), LOCAL.replace("http", "https")]:
                with pytest.raises(SsrfViolationError):
                    await gateway.fetch(HttpRequest(target))
            remote = "https://remote.example/"
            gateway._send = AsyncMock(
                side_effect=[
                    HttpResponse(404, {}, b"", remote),
                    HttpResponse(307, {"Location": LOCAL}, b"", remote),
                ]
            )
            with pytest.raises(SsrfViolationError):
                await gateway.fetch(HttpRequest(remote))

    asyncio.run(scenario())


def test_invented_discount() -> None:
    assert safe_summary("50% off", "Nebula 500", Money(Decimal(150), "BRL"), MARKET_BR) is None


async def settle() -> None:
    """Let the worker and the call it starts run; the clock of these tests stands still."""
    for _ in range(5):
        await asyncio.sleep(0)


@pytest.mark.parametrize("delay", [None, 0, 90])
def test_enqueue_to_await_and_pause_to_retry(
    delay: int | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        now = [1000.0]
        monkeypatch.setattr(asyncio.get_running_loop(), "time", lambda: now[0])
        llm = AsyncMock()
        llm.enrich.side_effect = [ProviderLimitError(delay), Enrichment()]
        engine = AsyncMock()
        settings = EnrichmentConfig(pause_seconds=24)
        offer = OfferNormalizer(MARKET_BR).normalize(
            RawOffer(
                title="Lunar",
                source="secret-source",
                price="27,14",
                observed_at=datetime(2026, 1, 1, tzinfo=UTC),
            )
        )
        async with Dispatcher(llm, settings) as dispatcher:
            assert dispatcher.submit(engine, "secret-source", "1", offer) is None
            llm.enrich.assert_not_called()
            await settle()
            now[0] += (delay or 24) - 1
            dispatcher.submit(engine, "secret-source", "2", offer)
            await settle()
            llm.enrich.assert_awaited_once()
            now[0] += 1
            dispatcher.submit(engine, "secret-source", "3", offer)
        assert llm.enrich.await_count == 2
        engine.add_details.assert_not_called()
        http = AsyncMock()
        http.fetch.side_effect = ValueError("synthetic-credential")
        monkeypatch.setenv("FAKE_KEY", "synthetic-credential")
        adapter = OpenAICompatible(http, EnrichmentConfig(key_env="FAKE_KEY"), ())
        with pytest.raises(EnrichmentError) as error:
            await adapter.enrich(offer)
        request = http.fetch.await_args.args[0]
        assert b"secret-source" not in request.body
        assert "synthetic-credential" not in repr(request)
        assert "synthetic-credential" not in repr(error.value)

    asyncio.run(scenario())


def test_localhost_cannot_resolve_outside_loopback() -> None:
    async def scenario() -> None:
        inner = AsyncMock()
        resolver = SsrfSafeResolver(inner, local_port=11434)
        for addresses in [["8.8.8.8"], ["::ffff:127.0.0.1"], ["127.0.0.1", "10.0.0.1"], []]:
            inner.resolve.return_value = [{"host": ip} for ip in addresses]
            with pytest.raises(SsrfViolationError):
                await resolver.resolve("localhost", 11434)
        inner.resolve.return_value = [{"host": "::1"}, {"host": "127.0.0.2"}]
        assert await resolver.resolve("localhost", 11434) == inner.resolve.return_value
        with pytest.raises(SsrfViolationError):
            await resolver.resolve("localhost", 123)

    asyncio.run(scenario())
