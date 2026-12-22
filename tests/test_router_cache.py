"""Decision boundaries for ADR 0021."""

import asyncio
from datetime import UTC, datetime
from unittest.mock import Mock, AsyncMock
import pytest
from uirasu.app.model_router import ModelRouter
from uirasu.adapters.memory_enrichment import MemoryEnrichment
from uirasu.domain.money import MARKET_BR
from uirasu.domain.offer import OfferNormalizer, RawOffer
from uirasu.config.enrichment import EnrichmentConfig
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
