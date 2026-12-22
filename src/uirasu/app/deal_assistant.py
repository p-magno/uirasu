"""Bounded planning and template-only answers (ADRs 0022, 0032)."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Protocol

from uirasu.app.deal_queries import DealQueries, History, Margin, Matches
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
    purchase_price: Money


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


def _answer(result: Result, text: dict[str, str]) -> str:
    if isinstance(result, Margin):
        if result.status != "matched":
            return text[result.status]
        return text["margin"].format(amount=result.amount, percent=result.percent)
    if isinstance(result, History):
        summary = result.summary
    else:
        summary = result.matches[0] if result.matches else None
    if summary is None:
        return text["empty"]
    facts = text["facts"].format(
        last=summary.last_price, median=summary.median, minimum=summary.minimum
    )
    return facts + text[summary.direction].format(difference=summary.difference)


@dataclass(frozen=True, slots=True)
class DealAssistant:
    queries: DealQueries
    planner: Planner = KeywordPlanner()
    max_steps: int = 4
    timeout: float = 3.0

    def _read(self, call: Call, market: Market) -> Result:
        if isinstance(call, Search):
            return self.queries.search_offers(call.query, market)
        if isinstance(call, Lookup):
            return self.queries.get_price_history(call.product_key, market, call.days)
        if isinstance(call, Estimate):
            return self.queries.check_resale_margin(call.query, call.purchase_price, market)
        raise ValueError("Unknown read request.")

    async def ask(self, question: str, market: Market) -> str:
        """Permit at most max_steps reads and a final stop decision."""
        text = deal_pt_br.TEXT if market.locale == "pt-BR" else deal_en.TEXT
        steps: Steps = ()
        try:
            for _ in range(self.max_steps + 1):
                async with asyncio.timeout(self.timeout):
                    call = await self.planner.plan(question, steps)
                if call is None:
                    return _answer(steps[-1][1], text) if steps else text["empty"]
                if len(steps) >= self.max_steps or any(call == past for past, _ in steps):
                    break
                async with asyncio.timeout(self.timeout):
                    result = await asyncio.to_thread(self._read, call, market)
                steps += ((call, result),)
        except Exception:
            # Planner and repository errors can contain private data.
            return text["failed"]
        return text["failed"]
