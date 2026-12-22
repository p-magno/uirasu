"""Stored titles cannot introduce a number into the answer (ADR 0022)."""

import asyncio
from datetime import UTC, datetime
from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from uirasu.adapters.memory_price_history import InMemoryPriceHistoryRepository
from uirasu.app.deal_assistant import DealAssistant
from uirasu.app.deal_queries import DealQueries
from uirasu.domain.money import MARKET_US, Money
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.ports.price_history import PriceObservation


@given(st.text(), st.integers(1, 99999))
def test_numbers_only_from_history(title: str, amount: int) -> None:
    db = InMemoryPriceHistoryRepository()
    key = ProductKey(ProductKeyKind.NATIVE, "demo:b")
    now = datetime(2025, 1, 1, tzinfo=UTC)
    db.upsert_product(key, "widget " + title, MARKET_US, now)
    db.record(PriceObservation(key, Money(Decimal(amount), "USD"), now, "origin"))
    bot = DealAssistant(DealQueries(db))
    answer = asyncio.run(bot.ask("is there a deal for widget?", MARKET_US))
    assert (
        answer.text == f"Last price on 2025-01-01 USD {amount}. Median USD {amount}."
        f" Minimum USD {amount}. At the median."
    )
