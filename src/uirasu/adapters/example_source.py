"""ExampleSource: synthetic posts for the offline demo, no network (ADR 0010).

The script shows every path of the pipeline: a curated Resale Opportunity from a first-party
seller, a Possible Price Bug, a Resale Opportunity suppressed because its seller is ``caution``, a
Promotion with no seller data (``unreported``) that becomes a Great Deal when two people comment
that they bought it, and a product at its target price. All data is invented.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from uirasu.domain.great_deal import SourceComment
from uirasu.domain.offer import RawOffer
from uirasu.domain.seller import SellerInfo
from uirasu.ports.source import NewComments, SourceEvent, SourcePost

__all__ = ["ExampleSource", "example_source"]

START = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


class ExampleSource:
    """A Source that yields a fixed script of events and ends."""

    def __init__(self, source_id: str = "example") -> None:
        self._id = source_id

    @property
    def id(self) -> str:
        return self._id

    def _post(
        self,
        post_id: str,
        minutes: int,
        title: str,
        price: str,
        *,
        url: str,
        store: str | None = None,
        seller: SellerInfo | None = None,
    ) -> SourcePost:
        at = START + timedelta(minutes=minutes)
        raw = RawOffer(
            title=title, price=price, source=self._id, observed_at=at, url=url, store=store
        )
        return SourcePost(self._id, post_id, at, raw, seller)

    def script(self) -> tuple[SourceEvent, ...]:
        """Every event of the demo, in order."""
        return (
            self._post(
                "1",
                0,
                "SSD Kingston NV2 1TB",
                "300,00",
                url="https://www.amazon.com.br/dp/B0EXAMPLE1?tag=someone-20&utm_source=tg",
                store="amazon",
                seller=SellerInfo(name="Amazon.com.br"),
            ),
            self._post(
                "2",
                1,
                "PROMOBUG Monitor Gamer 27 165Hz",
                "199,00",
                url="https://www.kabum.com.br/produto/900001/monitor-gamer-27",
                store="kabum",
            ),
            self._post(
                "3",
                2,
                "Mouse Logitech G203",
                "60,00",
                url="https://produto.mercadolivre.com.br/MLB-1234567-mouse-g203-_JM",
                store="mercado_livre",
                seller=SellerInfo(name="loja-nova", rating=Decimal("4.1"), sales=40),
            ),
            self._post(
                "4",
                3,
                "Water Cooler 240mm ARGB",
                "199,90",
                url="https://www.kabum.com.br/produto/900002/water-cooler-240mm",
                store="kabum",
            ),
            NewComments(
                self._id,
                "4",
                START + timedelta(minutes=3),
                (
                    SourceComment(START + timedelta(minutes=5), "Comprei 2!"),
                    SourceComment(START + timedelta(minutes=9), "peguei também"),
                ),
            ),
            self._post(
                "5",
                4,
                "Console Example 1TB",
                "1.400,00",
                url="https://www.amazon.com.br/dp/B0EXAMPLE5",
                store="amazon",
                seller=SellerInfo(name="Amazon.com.br"),
            ),
        )

    async def events(self) -> AsyncIterator[SourceEvent]:
        for event in self.script():
            yield event
            await asyncio.sleep(0)


def example_source(source_id: str) -> ExampleSource:
    """Entry-point factory (``uirasu.sources``: ``example``)."""
    return ExampleSource(source_id)
