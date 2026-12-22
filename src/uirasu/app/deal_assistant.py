"""Bounded planning and template-only answers (ADRs 0022, 0032)."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from uirasu.app.deal_queries import DealQueries, History, Margin, Matches, Summary
from uirasu.domain.money import Market, Money
from uirasu.domain.product_key import ProductKey
from uirasu.formatting import deal_en, deal_pt_br


@dataclass(frozen=True, slots=True)
class Search:
    query: str


@dataclass(frozen=True, slots=True)
class Lookup:
    product_key: ProductKey
    days: int


@dataclass(frozen=True, slots=True)
class Estimate:
    query: str


Call = Search | Lookup | Estimate
Result = Matches | History | Margin
Steps = tuple[tuple[Call, Result], ...]


class Planner(Protocol):
    async def plan(self, question: str, steps: Steps) -> Call | None:
        """Choose one allowed read or finish without supplying answer text."""
        ...


@dataclass(frozen=True, slots=True)
class KeywordPlanner:
    async def plan(self, question: str, steps: Steps) -> Call | None:
        if steps:
            return None
        query = re.sub(
            r"^(?:tem oferta de|is there a deal for)\s+", "", question.strip(), flags=re.I
        )
        return Search(query.rstrip("?").strip())


@dataclass(frozen=True, slots=True)
class DealAnswer:
    """Keep the selected Product separate from trusted, localized facts."""

    text: str
    product: Summary | None = None
    other_matches: int = 0


def _answer(steps: Steps, text: dict[str, str]) -> DealAnswer:
    if not steps:
        return DealAnswer(text["empty"])
    result = steps[-1][1]
    if isinstance(result, Margin):
        if result.status != "matched":
            return DealAnswer(text[result.status])
        return DealAnswer(text["margin"].format(amount=result.amount, percent=result.percent))
    others = 0
    context = ""
    if isinstance(result, History):
        summary = result.summary
        context = text["day" if result.days == 1 else "days"].format(days=result.days)
    else:
        summary = result.matches[0] if result.matches else None
        others = len(result.matches) - 1
    if summary is None:
        return DealAnswer(text["empty"])
    facts = text["facts"].format(
        date=summary.last_at.date().isoformat(),
        last=summary.last_price,
        median=summary.median,
        minimum=summary.minimum,
    )
    difference = text[summary.direction].format(difference=summary.difference)
    if others:
        context = text["others"].format(count=others)
    return DealAnswer(facts + difference + context, summary, others)


@dataclass(frozen=True, slots=True)
class DealAssistant:
    queries: DealQueries
    planner: Planner = KeywordPlanner()
    max_steps: int = 4
    timeout: float = 3.0
    interrupt: Callable[[], None] | None = None

    def _read(self, call: Call, market: Market, purchase_price: Money | None) -> Result:
        if isinstance(call, Search):
            return self.queries.search_offers(call.query, market, limit=None)
        if isinstance(call, Lookup):
            return self.queries.get_price_history(call.product_key, market, call.days)
        if isinstance(call, Estimate) and purchase_price is not None:
            return self.queries.check_resale_margin(call.query, purchase_price, market)
        raise ValueError("Unknown read request.")

    async def _timed_read(self, call: Call, market: Market, purchase_price: Money | None) -> Result:
        """Keep the thread awaitable alive until an interrupted read releases its connection."""
        task = asyncio.create_task(asyncio.to_thread(self._read, call, market, purchase_price))
        try:
            async with asyncio.timeout(self.timeout):
                return await asyncio.shield(task)
        except (TimeoutError, asyncio.CancelledError):
            # An interrupt between SQL statements has no effect. Retry until the worker exits.
            while not task.done() and self.interrupt is not None:
                self.interrupt()
                await asyncio.wait((task,), timeout=0.01)
            if self.interrupt is None:
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            raise

    async def ask(
        self, question: str, market: Market, purchase_price: Money | None = None
    ) -> DealAnswer:
        """Permit at most max_steps reads and a final stop decision."""
        text = deal_pt_br.TEXT if market.locale == "pt-BR" else deal_en.TEXT
        steps: Steps = ()
        try:
            for _ in range(self.max_steps + 1):
                async with asyncio.timeout(self.timeout):
                    call = await self.planner.plan(question, steps)
                if call is None:
                    return _answer(steps, text)
                if len(steps) >= self.max_steps or any(call == past for past, _ in steps):
                    break
                result = await self._timed_read(call, market, purchase_price)
                steps += ((call, result),)
        except Exception:
            # Planner and repository errors can contain private data.
            return DealAnswer(text["failed"])
        return DealAnswer(text["failed"])
