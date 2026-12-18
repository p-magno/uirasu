"""In-memory PriceHistoryRepository: the reference implementation for contract tests and demos."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime

from uirasu.domain.money import Market
from uirasu.domain.product_key import ProductKey
from uirasu.ports.price_history import (
    DiscoveredProduct,
    PriceObservation,
    UnknownProductError,
    aware_utc,
    check_currency,
)

__all__ = ["InMemoryPriceHistoryRepository"]


@dataclass
class InMemoryPriceHistoryRepository:
    """Keeps Discovered Products and observations in memory (no persistence)."""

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

    def record(self, observation: PriceObservation) -> bool:
        if not isinstance(observation, PriceObservation):
            raise TypeError(f"expected PriceObservation, got {type(observation).__name__}.")
        if observation.product_key not in self._products:
            raise UnknownProductError(f"upsert {observation.product_key} before recording prices.")
        stored = self._observations.setdefault(observation.product_key, [])
        if any(
            o.source == observation.source
            and o.observed_at == observation.observed_at
            and o.price == observation.price
            for o in stored
        ):
            return False
        stored.append(observation)
        return True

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
