"""Read listing evidence from the same history used by the engine."""

from dataclasses import dataclass
from datetime import timedelta

from uirasu.domain.watch_evidence import (
    DEFAULT_DISPLAY_DAYS,
    DEFAULT_PRICE_DROP_RULES,
    PriceDropEvidence,
    PriceSummary,
    VariantObservation,
    evaluate_price_drop,
    summarize_variant,
)
from uirasu.ports.price_history import PriceHistoryRepository


@dataclass(frozen=True)
class WatchEvidenceService:
    history: PriceHistoryRepository

    def evidence(
        self, candidate: VariantObservation, *, days: int = DEFAULT_DISPLAY_DAYS
    ) -> tuple[PriceSummary, PriceDropEvidence | None]:
        """Read an already recorded listing. Never expand a key using title or family."""
        target = candidate.observation
        variant = candidate.variant
        product = self.history.get_product(target.product_key)
        rows = []
        if (
            product
            and product.market == variant.market
            and target.price.currency == variant.currency
        ):
            since = target.observed_at - max(
                timedelta(days=days), DEFAULT_PRICE_DROP_RULES.lookback
            )
            rows = [
                VariantObservation(variant, row)
                for row in self.history.clean_observations(
                    target.product_key, variant.currency, since=since
                )
            ]
        return summarize_variant(
            variant, rows, as_of=target.observed_at, days=days
        ), evaluate_price_drop(candidate, rows)
