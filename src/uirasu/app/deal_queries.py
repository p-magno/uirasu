"""Source-free, read-only deal queries (ADRs 0005, 0013, 0022, 0028)."""

from __future__ import annotations

import sys
import unicodedata
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_EVEN, localcontext
from statistics import median
from typing import Literal

from uirasu.domain.money import Market, Money
from uirasu.domain.product_key import ProductKey
from uirasu.domain.resale import CuratedItem, net_margin
from uirasu.domain.url import CanonicalUrl
from uirasu.ports.price_history import (
    DiscoveredProduct,
    PriceHistoryRepository,
    PriceObservation,
    title_words,
)


def _now() -> datetime:
    return datetime.now(UTC)


def _title(text: str) -> str:
    """Keep external text in a bounded display field, outside the answer template."""
    text = unicodedata.normalize("NFC", text)
    return "".join(
        c for c in text if unicodedata.category(c)[0] not in "CM" and c not in "\u2028\u2029"
    )[:200]


def price_text(price: Money) -> str:
    return f"{price.currency} {price.amount:f}"


@dataclass(frozen=True)
class Summary:
    title: str
    product_key: str
    currency: str
    minimum: str
    median: str
    last_price: str
    last_at: datetime
    count: int
    first_seen: datetime
    last_seen: datetime
    url: str | None
    source_count: int
    difference: str
    direction: Literal["above", "below", "equal"]


@dataclass(frozen=True)
class Matches:
    matches: tuple[Summary, ...]


@dataclass(frozen=True)
class Point:
    observed_at: datetime
    price: str


@dataclass(frozen=True)
class History:
    days: int
    summary: Summary | None
    observations: tuple[Point, ...]


@dataclass(frozen=True)
class Margin:
    status: Literal["missing", "ambiguous", "matched"]
    candidates: tuple[str, ...]
    amount: str | None = None
    percent: str | None = None


@dataclass(frozen=True)
class DealQueries:
    repository: PriceHistoryRepository
    items: tuple[CuratedItem, ...] = ()
    clock: Callable[[], datetime] = _now

    def _summary(
        self,
        product: DiscoveredProduct,
        rows: tuple[PriceObservation, ...],
        url: CanonicalUrl | None,
    ) -> Summary:
        last = rows[-1]
        currency = product.market.currency
        amounts = [o.price.amount for o in rows]
        with localcontext() as ctx:
            ctx.prec = 100
            middle = Money(median(amounts), currency)
            delta = last.price - middle
            difference = price_text(abs(delta))
        return Summary(
            title=_title(product.title),
            product_key=str(product.product_key),
            currency=currency,
            minimum=price_text(Money(min(amounts), currency)),
            median=price_text(middle),
            last_price=price_text(last.price),
            last_at=last.observed_at,
            count=len(rows),
            first_seen=product.first_seen,
            last_seen=product.last_seen,
            url=url.value if url else None,
            source_count=len({o.source for o in rows}),
            difference=difference,
            direction="below" if delta.is_negative else "above" if delta.is_positive else "equal",
        )

    def search_offers(self, query: str, market: Market, limit: int | None = 10) -> Matches:
        """Summarize clean prices for recently seen matching Products."""
        # The assistant counts all clean matches. MCP always supplies a bounded page size.
        if limit is None:
            limit = sys.maxsize
        matches = []
        for product in self._candidates(query, market, limit):
            rows = self.repository.clean_observations(product.product_key, market.currency)
            if rows:
                matches.append((product, rows))
                if len(matches) == limit:
                    break
        urls = self.repository.latest_urls((p.product_key for p, _ in matches), market)
        return Matches(
            tuple(self._summary(p, rows, urls.get(p.product_key)) for p, rows in matches)
        )

    def _candidates(self, query: str, market: Market, limit: int) -> Iterator[DiscoveredProduct]:
        """Extend the prefix only if bug-only products crowded out clean matches."""
        seen: set[ProductKey] = set()
        while limit > 0:
            page = self.repository.search_products(query, market, limit=limit)
            for product in page:
                if product.product_key not in seen:
                    seen.add(product.product_key)
                    yield product
            if len(page) < limit:
                break
            limit *= 2

    def get_price_history(
        self, product_key: ProductKey, market: Market, days: int, limit: int = 100
    ) -> History:
        """Summarize the whole window, returning the newest points in chronological order."""
        if limit < 1:
            return History(days, None, ())
        product = self.repository.get_product(product_key)
        if not product or product.market != market:
            return History(days, None, ())
        end = self.clock()
        clean = self.repository.clean_observations(
            product_key, market.currency, since=end - timedelta(days=days)
        )
        rows = tuple(o for o in clean if o.observed_at <= end)
        return History(
            days,
            self._summary(
                product, rows, self.repository.latest_urls((product_key,), market).get(product_key)
            )
            if rows
            else None,
            tuple(Point(o.observed_at, price_text(o.price)) for o in rows[-limit:]),
        )

    def check_resale_margin(self, query: str, purchase_price: Money, market: Market) -> Margin:
        words = title_words(query)
        found = [
            item
            for item in self.items
            if item.market == market and words and words <= title_words(item.name)
        ]
        names = tuple(_title(item.name) for item in found)
        if len(found) != 1:
            return Margin("ambiguous" if found else "missing", names)
        result = net_margin(found[0], purchase_price)
        with localcontext() as ctx:
            ctx.rounding = ROUND_HALF_EVEN
            percent = f"{result.percent:.2f}"
        return Margin("matched", names, price_text(result.amount), percent)
