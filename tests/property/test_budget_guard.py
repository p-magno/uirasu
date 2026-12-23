"""Interleave outstanding reservations and settlements (ADR 0021)."""

import asyncio
import contextlib
from decimal import Decimal
from unittest.mock import Mock

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from uirasu.adapters.memory_enrichment import MemoryEnrichment
from uirasu.app.model_router import BudgetGuard
from uirasu.config.enrichment import EnrichmentConfig
from uirasu.domain.offer import Offer
from uirasu.ports.enricher import Enrichment, Usage

pytestmark = pytest.mark.property


# Errors keep their reservation: random sequences do not always reach a third call.
@example([(-1, False)] * 3)
@example([(-1, True)] * 3)
@given(st.lists(st.tuples(st.integers(-3, 40), st.booleans()), min_size=1, max_size=30))
def test_cap(sequence: list[tuple[int, bool]]) -> None:
    store = MemoryEnrichment()
    config = EnrichmentConfig.model_validate(
        {
            "routing": {"max_output": 5},
            "budget": {"daily_usd": "25"},
            "prices": {"local-model": {"input": "1000000", "output": "1000000"}},
        }
    )
    guard = BudgetGuard(config, store)
    expected = 0
    balance = 0

    async def submit(n: int) -> None:
        nonlocal balance
        allowed = balance + 10 <= 25
        if allowed:
            balance += 10

        async def respond(offer: Offer) -> Enrichment:
            nonlocal expected, balance
            assert allowed
            expected += 10 if n < 0 else n
            assert store.spent("d") <= 25
            await asyncio.sleep(0)
            if n >= 0:
                balance += n - 10
            if n == -3:
                raise asyncio.CancelledError
            if n == -2:
                raise TimeoutError
            return Enrichment(usage=None if n < 0 else Usage("local-model", n // 2, n - n // 2))

        provider = Mock(input_bound=Mock(return_value=5), enrich=respond)
        with contextlib.suppress(TimeoutError, asyncio.CancelledError):
            result = await guard.call(provider, "local-model", Mock(), "d")

            assert (result is not None) == allowed

    async def run() -> None:
        pending = []
        for n, wait in sequence:
            pending.append(asyncio.create_task(submit(n)))
            if wait:
                await asyncio.gather(*pending)
                pending.clear()
        await asyncio.gather(*pending)

    asyncio.run(run())
    assert store.spent("d") == Decimal(expected) == balance
