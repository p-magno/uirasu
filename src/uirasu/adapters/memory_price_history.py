"""In-memory PriceHistoryRepository: the reference implementation for contract tests and demos."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime

from uirasu.domain.money import Market
from uirasu.domain.product_key import ProductKey
from uirasu.domain.url import AFFILIATE_SHORTENER_HOSTS, CanonicalUrl
from uirasu.ports.price_history import (
    DiscoveredProduct,
    PriceObservation,
    UnknownProductError,
    aware_utc,
    check_currency,
    title_words,
)

__all__ = ["InMemoryPriceHistoryRepository"]


@dataclass
class InMemoryPriceHistoryRepository:
    """Keeps Discovered Products and observations in memory (no persistence)."""

    urls: list[tuple[ProductKey, Market, datetime, CanonicalUrl]] = field(
        default_factory=list, kw_only=True
    )
    _products: dict[ProductKey, DiscoveredProduct] = field(default_factory=dict)
    _observations: dict[ProductKey, list[PriceObservation]] = field(default_factory=dict)

    def upsert_product(
        self, product_key: ProductKey, title: str, market: Market, seen_at: datetime
    ) -> DiscoveredProduct:
        sighting = DiscoveredProduct(product_key, title, market, seen_at, seen_at)
        current = self._products.get(product_key)
        if current is None:
            product = sighting
        else:
            newest = sighting if sighting.last_seen >= current.last_seen else current
            product = replace(
                current,
                title=newest.title,
                market=newest.market,
                first_seen=min(current.first_seen, sighting.first_seen),
                last_seen=max(current.last_seen, sighting.last_seen),
            )
        self._products[product_key] = product
        return product

    def get_product(self, product_key: ProductKey) -> DiscoveredProduct | None:
        return self._products.get(product_key)

    def search_products(
        self, query: str, market: Market, *, limit: int
    ) -> tuple[DiscoveredProduct, ...]:
        words = title_words(query)
        if not words or limit <= 0:
            return ()
        matches = [
            p
            for p in self._products.values()
            if p.market == market and words <= title_words(p.title)
        ]
        matches.sort(key=lambda p: str(p.product_key))
        matches.sort(key=lambda p: p.last_seen, reverse=True)
        return tuple(matches[:limit])

    def latest_urls(
        self, keys: Iterable[ProductKey], market: Market
    ) -> Mapping[ProductKey, CanonicalUrl]:
        wanted = set(keys)
        links: dict[ProductKey, CanonicalUrl] = {}
        for key, region, _, url in sorted(
            reversed(self.urls), key=lambda row: row[2], reverse=True
        ):
            if region == market and key in wanted and url.host not in AFFILIATE_SHORTENER_HOSTS:
                links.setdefault(key, url)
        return links

    def record(self, observation: PriceObservation) -> bool:
        if not isinstance(observation, PriceObservation):
            raise TypeError(f"expected PriceObservation, got {type(observation).__name__}.")
        if observation.product_key not in self._products:
            raise UnknownProductError(f"upsert {observation.product_key} before recording prices.")
        if self._find(observation) is not None:
            return False
        self._observations.setdefault(observation.product_key, []).append(observation)
        return True

    def _find(self, observation: PriceObservation) -> int | None:
        """The place of the same observation (Source, time and price) among its Product's."""
        same = (observation.source, observation.observed_at, observation.price)
        stored = self._observations.get(observation.product_key, [])
        return next(
            (i for i, o in enumerate(stored) if (o.source, o.observed_at, o.price) == same), None
        )

    def exclude(self, observation: PriceObservation) -> bool:
        place = self._find(observation)
        if (
            place is None
            or self._observations[observation.product_key][place].exclude_from_baseline
        ):
            return False
        stored = self._observations[observation.product_key]
        stored[place] = replace(stored[place], exclude_from_baseline=True)
        return True

    def is_excluded(self, observation: PriceObservation) -> bool:
        place = self._find(observation)
        stored = self._observations.get(observation.product_key, [])
        return place is not None and stored[place].exclude_from_baseline

    def first_sightings(self) -> dict[ProductKey, dict[str, datetime]]:
        """Earliest observation per product and source, regardless of baseline eligibility."""
        result: dict[ProductKey, dict[str, datetime]] = {}
        for key, observations in self._observations.items():
            sources = result.setdefault(key, {})
            for observation in observations:
                time = observation.observed_at
                sources[observation.source] = min(time, sources.get(observation.source, time))
        return result

    def clean_observations(
        self, product_key: ProductKey, currency: str, *, since: datetime | None = None
    ) -> tuple[PriceObservation, ...]:
        check_currency(currency)
        start = None if since is None else aware_utc(since, "since")
        # Stable sort: observations at the same instant keep their recording order.
        observations = sorted(self._observations.get(product_key, []), key=lambda o: o.observed_at)
        return tuple(
            o
            for o in observations
            if not o.exclude_from_baseline
            and o.price.currency == currency
            and (start is None or o.observed_at >= start)
        )
