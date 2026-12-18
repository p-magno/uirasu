"""Synthetic listing history through SQLite and Telegram details."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from uirasu.adapters.sqlite_migrations import connect, migrate
from uirasu.adapters.sqlite_repository import SqlitePriceHistoryRepository
from uirasu.app.watch_evidence import WatchEvidenceService
from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.domain.watch_evidence import VariantIdentity, VariantObservation
from uirasu.formatting.watch_evidence import format_watch_evidence
from uirasu.ports.price_history import PriceObservation

pytestmark = pytest.mark.integration


def test_listing_history_keeps_price_changes_and_separates_display_from_drop() -> None:
    now = datetime(2026, 12, 1, tzinfo=UTC)
    key = ProductKey(ProductKeyKind.NATIVE, "shop:211")
    other = ProductKey(ProductKeyKind.NATIVE, "shop:212")
    connection = connect(":memory:")
    migrate(connection)
    history = SqlitePriceHistoryRepository(connection)
    service = WatchEvidenceService(history)
    variant = VariantIdentity("shoe", MARKET_BR, "unknown")

    def row(
        day: int, price: int, listing: ProductKey = key, *, bug: bool = False
    ) -> PriceObservation:
        return PriceObservation(
            listing, Money(Decimal(price), "BRL"), now - timedelta(days=day), "example", bug
        )

    candidate = VariantObservation(variant, row(0, 75))
    assert "sem amostras" in format_watch_evidence(*service.evidence(candidate))
    for listing in (key, other):
        history.upsert_product(listing, "Shoe", MARKET_BR, now)
    for item in (
        row(90, 100),
        row(80, 100),
        row(60, 100),
        row(2, 1, bug=True),
        row(-1, 2),
        row(3, 5, other),
        row(0, 75),
    ):
        history.record(item)
    summary, drop = service.evidence(candidate)
    assert summary.sample_count == 1
    assert drop is None
    history.record(row(70, 110))
    summary, drop = service.evidence(candidate, days=7)
    assert summary.sample_count == 1
    assert drop is not None
    assert drop.samples == 3
    assert "queda de 25,0%" in format_watch_evidence(summary, drop)
    assert service.evidence(candidate, days=90)[0].sample_count == 4
    connection.close()
