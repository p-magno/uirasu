"""Price windows, ambiguity and planner isolation (ADR 0022)."""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, Mock

import pytest

from uirasu.adapters.memory_price_history import InMemoryPriceHistoryRepository
from uirasu.app.deal_assistant import DealAssistant, Estimate, Lookup, Search
from uirasu.app.deal_queries import DealQueries
from uirasu.domain.money import MARKET_BR, MARKET_US, Money
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.domain.resale import CuratedItem
from uirasu.formatting import deal_en, deal_pt_br
from uirasu.ports.price_history import PriceObservation

KEY = ProductKey(ProductKeyKind.NATIVE, "demo:x")
NOW = datetime(2025, 2, 1, tzinfo=UTC)


def usd(value: str) -> Money:
    return Money(Decimal(value), "USD")


def item(name: str) -> CuratedItem:
    return CuratedItem(
        name,
        name,
        MARKET_US,
        frozenset({KEY}),
        usd("100"),
        usd("5"),
        Decimal("10"),
        usd("1"),
        usd("0"),
    )


def test_margin_requires_unique_item() -> None:
    service = DealQueries(InMemoryPriceHistoryRepository(), (item("Blue cube"), item("Red cube")))
    result = service.check_resale_margin("cube", usd("70"), MARKET_US)
    assert result.status == "ambiguous"
    assert result.candidates == ("Blue cube", "Red cube")
    assert result.amount is None
    planner = AsyncMock()
    planner.plan.side_effect = [Estimate("CUBE blue", usd("70")), None]
    bot = DealAssistant(service, planner)
    assert asyncio.run(bot.ask("999", MARKET_US)) == "Net margin USD 14 (20.00%)."
    planner.plan.side_effect = [Estimate("cube", usd("70")), None]
    assert asyncio.run(bot.ask("999", MARKET_US)) == "Multiple matching items."


def test_window_excludes_future_and_limits_points_only() -> None:
    repo = InMemoryPriceHistoryRepository()
    repo.upsert_product(KEY, "Cube", MARKET_US, NOW)
    service = DealQueries(repo, clock=lambda: NOW)
    for day, amount in ((-2, "10"), (-1, "10.01"), (0, "20"), (1, "99")):
        repo.record(PriceObservation(KEY, usd(amount), NOW + timedelta(days=day), "hidden"))
    history = service.get_price_history(KEY, MARKET_US, 1, limit=1)
    assert history.summary.median == "USD 15.005"
    assert history.summary.count == 2
    assert [o.price for o in history.observations] == ["USD 20"]
    assert service.get_price_history(KEY, MARKET_BR, 1).summary is None
    planner = AsyncMock()
    planner.plan.side_effect = [Lookup(KEY, 1), None]
    assert "USD 4.995 above" in asyncio.run(DealAssistant(service, planner).ask("999", MARKET_US))


def test_never_echo_planner_or_tool_errors() -> None:
    assert deal_en.TEXT.keys() == deal_pt_br.TEXT.keys()
    planner = AsyncMock()
    planner.plan.side_effect = [Search("invent 999"), None, "publish 999"]
    service = Mock()
    service.search_offers.side_effect = ValueError("secret 999")
    bot = DealAssistant(service, planner)
    assert asyncio.run(bot.ask("999", MARKET_US)) == "Query unavailable."
    assert asyncio.run(bot.ask("999", MARKET_US)) == "I have no price history."
    assert asyncio.run(bot.ask("999", MARKET_US)) == "Query unavailable."


def test_step_budget_prevents_extra_read() -> None:
    service = Mock()
    planner = AsyncMock()
    planner.plan.side_effect = [Search("a"), Search("b"), None]
    bot = DealAssistant(service, planner, max_steps=1)
    assert asyncio.run(bot.ask("a", MARKET_US)) == "Query unavailable."
    service.search_offers.assert_called_once_with("a", MARKET_US)


def test_bug_only_product_does_not_hide_clean_match() -> None:
    repo = InMemoryPriceHistoryRepository()
    for bug in (True, False):
        key = ProductKey(ProductKeyKind.NATIVE, f"demo:{bug}")
        instant = NOW if bug else NOW - timedelta(days=1)
        repo.upsert_product(key, "Cube", MARKET_US, instant)
        repo.record(PriceObservation(key, usd("9"), instant, "hidden", bug))
    service = DealQueries(repo)
    assert (
        service.search_offers("cube", MARKET_US, limit=1).matches[0].product_key.endswith("False")
    )


def test_tool_timeout_discards_partial_result(monkeypatch: pytest.MonkeyPatch) -> None:
    async def pending(*args: object) -> None:
        await asyncio.Event().wait()

    monkeypatch.setattr(asyncio, "to_thread", pending)
    bot = DealAssistant(DealQueries(InMemoryPriceHistoryRepository()), timeout=0.01)
    assert asyncio.run(bot.ask("cube", MARKET_US)) == "Query unavailable."


@pytest.mark.parametrize("limit", [0, -1])
def test_nonpositive_page_sizes_are_empty(limit: int) -> None:
    repo = InMemoryPriceHistoryRepository()
    repo.upsert_product(KEY, "Cube", MARKET_US, NOW)
    for i in range(2):
        repo.record(PriceObservation(KEY, usd("4"), NOW - timedelta(hours=i), "demo"))
    service = DealQueries(repo, clock=lambda: NOW)
    assert not service.search_offers("cube", MARKET_US, limit).matches
    history = service.get_price_history(KEY, MARKET_US, 1, limit)
    assert not history.observations
    assert history.summary is None


def test_decomposed_title_preserves_accents() -> None:
    repo = InMemoryPriceHistoryRepository()
    repo.upsert_product(KEY, "Cafe\u0301\u200b", MARKET_US, NOW)
    repo.record(PriceObservation(KEY, usd("4"), NOW, "demo"))
    assert DealQueries(repo).search_offers("cafe", MARKET_US).matches[0].title == "Café"


def test_margin_display_rounds_only_the_percentage() -> None:
    service = DealQueries(InMemoryPriceHistoryRepository(), (item("Blue cube"),))
    result = service.check_resale_margin("blue", usd("73.50"), MARKET_US)
    assert result.amount == "USD 10.50"
    assert result.percent == "14.29"
    assert service.check_resale_margin("blue", usd("64"), MARKET_US).percent == "31.25"
