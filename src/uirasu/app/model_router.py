"""Local prediction, bounded escalation and quota pause (ADR 0021)."""

import asyncio
import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Protocol
from weakref import WeakValueDictionary

from uirasu.app.telemetry import annotate, trace
from uirasu.config.enrichment import EnrichmentConfig
from uirasu.domain.offer import Offer
from uirasu.enrichment.guard import safe_summary
from uirasu.ports.enricher import AsyncEnricher, Enrichment, EnrichmentError, ProviderLimitError
from uirasu.ports.enrichment_cache import EnrichmentCache
from uirasu.ports.spend_ledger import SpendLedger

_log = logging.getLogger(__name__)


class Prediction(Protocol):
    @property
    def label(self) -> str: ...
    @property
    def confidence(self) -> float: ...


class Classifier(Protocol):
    def predict(self, text: str) -> Prediction: ...


class Provider(AsyncEnricher, Protocol):
    def input_bound(self, offer: Offer) -> int: ...


class BudgetGuard:
    def __init__(self, config: EnrichmentConfig, ledger: SpendLedger) -> None:
        config.validate_budget()
        self.config = config
        self.ledger = ledger
        self.cap = Decimal(config.budget.daily_usd)
        self.warned = ""

    async def call(
        self, provider: Provider, name: str, offer: Offer, day: str
    ) -> Enrichment | None:
        if not self.cap:
            return await provider.enrich(offer)
        price = self.config.prices[name]
        reserve = price.cost(provider.input_bound(offer), self.config.routing.max_output)
        if not self.ledger.reserve(day, reserve, self.cap):
            annotate(budget_exhausted=True)
            if self.warned != day:
                _log.warning("Daily enrichment budget insufficient on %s UTC", day)
                self.warned = day
            return None
        # No refund on exceptions, cancellation or missing usage.
        result = await provider.enrich(offer)
        if result.usage:
            actual = price.cost(result.usage.input_tokens, result.usage.output_tokens)
            if actual > reserve:
                _log.error("Provider exceeded billed token bound")
            self.ledger.settle(day, actual - reserve)
        return result


def _now() -> datetime:
    return datetime.now(UTC)


class ModelRouter:
    def __init__(
        self,
        config: EnrichmentConfig,
        niches: tuple[str, ...],
        cheap: Provider,
        cache: EnrichmentCache,
        ledger: SpendLedger,
        *,
        strong: Provider | None = None,
        classifier: Classifier | None = None,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self.config = config
        self.niches = niches
        self.cheap = cheap
        self.cache = cache
        self.budget = BudgetGuard(config, ledger)
        self.strong = strong
        self.classifier = classifier
        self.clock = clock
        self.until = 0.0
        self.locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
        if config.routing.local_path and classifier is None:
            _log.warning("Local classifier unavailable, using provider on cache misses")

    def _check_pause(self) -> None:
        remaining = self.until - self.clock().timestamp()
        if remaining > 0:
            raise ProviderLimitError(remaining)

    async def enrich(self, offer: Offer) -> Enrichment:
        market = offer.market
        key = json.dumps(
            [
                market.country,
                market.currency,
                market.locale,
                offer.product_key.kind.value,
                offer.product_key.value,
            ]
        )
        async with self.locks.setdefault(key, asyncio.Lock()):
            self._check_pause()
            cached = self.cache.get(key, self.clock().timestamp())
            if cached:
                annotate(cache_hit=True)
                summary = safe_summary(
                    cached.result.summary, offer.title, offer.price, market, coupon=offer.coupon
                )
                if (
                    cached.store
                    and cached.store != offer.store
                    and cached.store.casefold() in (summary or "").casefold()
                ):
                    summary = None
                return Enrichment(
                    cached.result.niche if cached.result.niche in self.niches else None,
                    cached.result.confidence,
                    summary,
                )
            result = await self._route(offer)
            if result is None:
                return Enrichment()
            now = self.clock().timestamp()
            self.cache.put(key, now, now + self.config.routing.ttl_seconds, offer.store, result)
            return result

    async def _call(self, provider: Provider, name: str, offer: Offer) -> Enrichment | None:
        self._check_pause()
        try:
            day = self.clock().astimezone(UTC).date().isoformat()
            return await self.budget.call(provider, name, offer, day)
        except ProviderLimitError as exc:
            delay = exc.retry_after_seconds or self.config.pause_seconds
            self.until = max(self.until, self.clock().timestamp() + delay)
            raise

    async def _route(self, offer: Offer) -> Enrichment | None:
        routing = self.config.routing
        if self.classifier:
            with trace("tfidf") as span:
                prediction = self.classifier.predict(offer.title)
                span.set(confidence=prediction.confidence)
            if prediction.confidence >= routing.local_threshold and prediction.label in self.niches:
                return Enrichment(prediction.label, prediction.confidence)
        first = await self._call(self.cheap, self.config.model, offer)
        if not first or not self.strong or not routing.strong:
            return first
        if first.confidence is not None and first.confidence >= routing.escalation_threshold:
            return first
        try:
            return await self._call(self.strong, routing.strong, offer) or first
        except ProviderLimitError:
            raise
        except (EnrichmentError, TimeoutError):
            return first
