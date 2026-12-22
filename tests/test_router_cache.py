"""Decision boundaries for ADR 0021."""

import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock

import pytest

from uirasu.adapters.memory_enrichment import MemoryEnrichment
from uirasu.app.model_router import ModelRouter
from uirasu.config.enrichment import EnrichmentConfig
from uirasu.domain.money import MARKET_BR
from uirasu.domain.offer import OfferNormalizer, RawOffer
from uirasu.ports.enricher import Enrichment, ProviderLimitError

pytestmark = pytest.mark.unit
NOW = datetime(2026, 1, 1, tzinfo=UTC)
OFFER = OfferNormalizer(MARKET_BR).normalize(
    RawOffer(
        title="Orbit",
        price="2,50",
        store="moon",
        source="star",
        url="https://shop.example/orbit",
        observed_at=NOW,
    )
)


def router(**options: object) -> ModelRouter:
    config = EnrichmentConfig.model_validate({"routing": {"strong": "next"}, **options})
    cheap = Mock(
        input_bound=Mock(return_value=10),
        enrich=AsyncMock(return_value=Enrichment("space", 0.9, "Orbit")),
    )
    store = MemoryEnrichment()
    return ModelRouter(
        config,
        ("space",),
        cheap,
        store,
        store,
        strong=Mock(enrich=AsyncMock(return_value=Enrichment("space"))),
        clock=lambda: NOW,
    )


def test_high_confidence_tfidf_skips_llm() -> None:
    r = router()
    r.classifier = Mock(predict=Mock(return_value=Mock(label="space", confidence=0.9)))
    assert asyncio.run(r.enrich(OFFER)) == Enrichment("space", 0.9)
    r.cheap.enrich.assert_not_called()


@pytest.mark.parametrize("cancel", [True, False])
def test_cache_hit_avoids_duplicate_llm_call(cancel: bool) -> None:
    r = router()

    async def run() -> None:
        release = asyncio.Event()
        started = asyncio.Event()

        async def wait(offer: object) -> Enrichment:
            started.set()
            await release.wait()
            return Enrichment("space", 0.9)

        r.cheap.enrich.side_effect = wait
        first = asyncio.create_task(r.enrich(OFFER))
        await started.wait()
        second = asyncio.create_task(r.enrich(OFFER))
        await asyncio.sleep(0)
        if cancel:
            second.cancel()
            with pytest.raises(asyncio.CancelledError):
                await second
        release.set()
        result = await first
        assert result.niche == "space"
        if not cancel:
            assert await second == result

    asyncio.run(run())
    r.cheap.enrich.assert_awaited_once()


def test_budget_guard_stops_when_daily_cap_reached() -> None:
    r = router(
        routing={"max_output": 10},
        budget={"daily_usd": "0.02"},
        prices={"local-model": {"input": "1000", "output": "1000"}},
    )
    assert asyncio.run(r.enrich(OFFER)).summary
    r.cache = MemoryEnrichment()
    assert asyncio.run(r.enrich(OFFER)) == Enrichment()
    r.cheap.enrich.assert_awaited_once()


def test_429_stops_round_without_model_hopping() -> None:
    r = router()
    r.cheap.enrich.side_effect = ProviderLimitError(12)
    for _ in range(2):
        with pytest.raises(ProviderLimitError) as err:
            asyncio.run(r.enrich(OFFER))
        assert err.value.retry_after_seconds == 12
    r.cheap.enrich.assert_awaited_once()
    r.strong.enrich.assert_not_called()


def test_recheck() -> None:
    from dataclasses import replace

    r = router()
    r.cheap.enrich.return_value = Enrichment("space", 0.7, "Orbit 2,50")
    assert asyncio.run(r.enrich(OFFER)).summary
    r.niches = ()
    changed = replace(OFFER, price=replace(OFFER.price, amount=OFFER.price.amount * 2))
    assert asyncio.run(r.enrich(changed)) == Enrichment(confidence=0.7)
    r.cheap.enrich.assert_awaited_once()
    r.strong.enrich.assert_not_called()


@pytest.mark.parametrize("failure", [None, TimeoutError(), ProviderLimitError(1)])
def test_strong(failure: Exception | None) -> None:
    r = router()
    r.cheap.enrich.return_value = Enrichment(summary="Orbit")
    r.strong.enrich.side_effect = failure
    if isinstance(failure, ProviderLimitError):
        with pytest.raises(ProviderLimitError):
            asyncio.run(r.enrich(OFFER))
    else:
        result = asyncio.run(r.enrich(OFFER))
        assert result == (Enrichment(summary="Orbit") if failure else Enrichment("space"))
    r.strong.enrich.assert_awaited_once()


@pytest.mark.parametrize(
    ("cache", "local", "count"),
    [(False, False, 6), (False, True, 3), (True, False, 2), (True, True, 1)],
)
def test_synthetic(cache: bool, local: bool, count: int) -> None:
    from dataclasses import replace

    r = router()
    if local:
        r.classifier = Mock(
            predict=lambda title: Mock(label="space", confidence=0.9 if title == "Orbit" else 0.2)
        )
    other = replace(OFFER, title="Halo", product_key=replace(OFFER.product_key, value="halo"))
    for offer in [OFFER, other] * 3:
        if not cache:
            r.cache = MemoryEnrichment()
        asyncio.run(r.enrich(offer))
    assert r.cheap.enrich.await_count == count


def test_remote() -> None:
    options = {"enabled": True, "base_url": "https://orbit.example/v1"}
    with pytest.raises(ValueError, match="daily_usd"):
        router(**options)
    with pytest.raises(ValueError, match="next"):
        router(
            **options,
            budget={"daily_usd": "1"},
            prices={"local-model": {"input": "1", "output": "3"}},
        )


def test_wire_bound() -> None:
    import json

    from uirasu.enrichment.openai_compatible import OpenAICompatible
    from uirasu.ports.http_client import HttpResponse

    client = AsyncMock()
    body = json.dumps(
        {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {"niche": "space", "confidence": 0.8, "summary": "Orbit"}
                        )
                    }
                }
            ]
        }
    ).encode()
    client.fetch.return_value = HttpResponse(
        status=200, headers={}, body=body, final_url="https://orbit.example"
    )
    provider = OpenAICompatible(client, EnrichmentConfig(), ("space",))
    assert asyncio.run(provider.enrich(OFFER)).summary == "Orbit"
    sent = client.fetch.await_args.args[0].body
    assert len(sent) == provider.input_bound(OFFER)
    assert json.loads(sent)["max_tokens"] == 256


def test_overrun_survives_late_refund() -> None:
    from decimal import Decimal

    from uirasu.ports.enricher import Usage

    r = router(
        routing={},
        budget={"daily_usd": "0.50"},
        prices={"local-model": {"input": "10000", "output": "781.25"}},
    )
    r.cheap.input_bound.return_value = 0

    async def run() -> None:
        gate = asyncio.Event()

        async def complete(offer: object) -> Enrichment:
            if r.cheap.enrich.await_count == 1:
                await gate.wait()
                return Enrichment(usage=Usage("local-model", 5, 0))
            return Enrichment(usage=Usage("local-model", 50, 0))

        r.cheap.enrich.side_effect = complete

        async def call() -> Enrichment | None:
            return await r.budget.call(r.cheap, "local-model", OFFER, "d")

        pending = asyncio.create_task(call())
        await asyncio.sleep(0)
        assert await call()
        gate.set()
        assert await pending
        assert r.budget.ledger.spent("d") == Decimal(".55")
        assert await call() is None

    asyncio.run(run())


@pytest.mark.parametrize("mentioned", [True, False])
def test_other_store(mentioned: bool) -> None:
    from dataclasses import replace

    r = router()
    text = "Orbit at MOON" if mentioned else "Orbit"
    r.cheap.enrich.return_value = Enrichment("space", 0.8, text)
    asyncio.run(r.enrich(OFFER))
    assert asyncio.run(r.enrich(replace(OFFER, store="sun"))) == Enrichment(
        "space", 0.8, None if mentioned else text
    )
    r.cheap.enrich.assert_awaited_once()


def test_warning(caplog: pytest.LogCaptureFixture) -> None:
    router()
    assert not caplog.records
    router(routing={"local_path": "missing"})
    assert len(caplog.records) == 1


@pytest.mark.parametrize("rates", [("1", "0"), ("0", "1")])
def test_rates(rates: tuple[str, str]) -> None:
    with pytest.raises(ValueError, match="daily_usd"):
        router(base_url="https://remote.example")
    with pytest.raises(ValueError, match="prices"):
        router(
            routing={},
            budget={"daily_usd": "1"},
            prices={"local-model": dict(zip(("input", "output"), rates, strict=True))},
        )
