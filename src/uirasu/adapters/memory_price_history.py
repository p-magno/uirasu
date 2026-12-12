"""In-memory PriceHistoryRepository: the reference implementation for contract tests and demos."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime

from uirasu.domain.money import Market, Money
from uirasu.domain.product_key import ProductKey
from uirasu.ports.price_history import DiscoveredProduct, PriceObservation

__all__ = ["InMemoryPriceHistoryRepository", "UnknownProductError"]


class UnknownProductError(LookupError):
    """An observation was recorded for a Product that was never upserted."""


@dataclass
class InMemoryPriceHistoryRepository:
    """Keeps Discovered Products and observations in dictionaries (no persistence)."""

    _products: dict[ProductKey, DiscoveredProduct] = field(default_factory=dict)
    _observations: dict[ProductKey, list[PriceObservation]] = field(default_factory=dict)

    def upsert_product(
        self, product_key: ProductKey, title: str, market: Market, seen_at: datetime
    ) -> DiscoveredProduct:
        current = self._products.get(product_key)
        if current is None:
            product = DiscoveredProduct(product_key, title, market, seen_at, seen_at)
        else:
            probe = DiscoveredProduct(product_key, title, market, seen_at, seen_at)
            product = replace(
                current,
                title=title if probe.last_seen >= current.last_seen else current.title,
                market=market,
                first_seen=min(current.first_seen, probe.first_seen),
                last_seen=max(current.last_seen, probe.last_seen),
            )
        self._products[product_key] = product
        return product

    def get_product(self, product_key: ProductKey) -> DiscoveredProduct | None:
        return self._products.get(product_key)

    def record(self, observation: PriceObservation) -> None:
        if not isinstance(observation, PriceObservation):
            raise TypeError(f"expected PriceObservation, got {type(observation).__name__}.")
        if observation.product_key not in self._products:
            raise UnknownProductError(f"upsert {observation.product_key} before recording prices.")
        self._observations.setdefault(observation.product_key, []).append(observation)

    def clean_prices(
        self, product_key: ProductKey, currency: str, *, since: datetime | None = None
    ) -> tuple[Money, ...]:
        if since is not None and (
            not isinstance(since, datetime) or since.tzinfo is None or since.utcoffset() is None
        ):
            raise ValueError("since must be a timezone-aware datetime.")
        observations = sorted(self._observations.get(product_key, []), key=lambda o: o.observed_at)
        return tuple(
            o.price
            for o in observations
            if not o.exclude_from_baseline
            and o.price.currency == currency
            and (since is None or o.observed_at >= since)
        )
