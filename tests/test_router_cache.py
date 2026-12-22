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


def test_cache_hit_avoids_duplicate_llm_call() -> None:
    r = router()

    async def run() -> None:
        assert len(set(await asyncio.gather(r.enrich(OFFER), r.enrich(OFFER)))) == 1

    asyncio.run(run())
    r.cheap.enrich.assert_awaited_once()


def test_budget_guard_stops_when_daily_cap_reached() -> None:
    r = router(
        routing={"max_tokens": 10},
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
