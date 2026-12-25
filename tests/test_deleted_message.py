"""A published message that no longer exists in its channel never stops the engine (#279)."""

from __future__ import annotations

import asyncio
import io
import json
import logging
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta

import pytest

from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.adapters.terminal_publisher import TerminalPublisher
from uirasu.app.engine import Engine
from uirasu.app.log import configure
from uirasu.app.runner import RunReport, run_once
from uirasu.config.loader import DestinationConfig, RoutingRuleConfig, load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.offer import RawOffer
from uirasu.ports.source import PostText, SourceEvent, SourcePost

T0 = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
TWO_CHANNELS = load_config(DEFAULT_CONFIG).model_copy(
    update={
        "destinations": tuple(
            DestinationConfig(id=name, kind="third_party", publisher="terminal", target=name)
            for name in ("chan-a", "chan-b")
        ),
        "routing_rules": tuple(
            RoutingRuleConfig(
                market="BR", niche="*", classification=kind, destinations=("chan-a", "chan-b")
            )
            for kind in ("promotion", "coupon")
        ),
        "watches": (),
    }
)
COUPON = "Cupom Mercado Livre\n\nR$ 20 OFF em R$ 60: EXEMPLO20\n\nVálido até 15/12"
OTHER = "Cupom Mercado Livre\n\nR$ 30 OFF em R$ 299: EXEMPLO30"


class Channels(TerminalPublisher):
    """Two channels; ``delete`` removes a message the way a person does in the app."""

    def __init__(self) -> None:
        self.out = io.StringIO()
        super().__init__(self.out)
        self.tried: list[str] = []

    async def edit(self, publication_id, message) -> None:
        self.tried.append(publication_id)
        await super().edit(publication_id, message)

    def delete(self, publication_id: str) -> None:
        self._shown[publication_id + " deleted"] = self._shown.pop(publication_id)


class Script:
    id = "example"

    def __init__(self, *events: SourceEvent) -> None:
        self.script = events

    async def events(self) -> AsyncIterator[SourceEvent]:
        for event in self.script:
            yield event


@pytest.fixture
def logs() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    configure(logging.INFO, stream)
    yield stream
    logging.getLogger().handlers.clear()


def coupon(post_id: str, body: str) -> PostText:
    return PostText("example", post_id, T0, body)


def engine_with(event: SourceEvent) -> tuple[Engine, Channels]:
    """An engine that published ``event`` in both channels and lost the message of the first."""
    channels = Channels()
    engine = Engine(
        TWO_CHANNELS, {"terminal": channels}, InMemoryOfferRepository(), clock=lambda: T0
    )
    asyncio.run(engine.handle(event))
    assert channels.out.getvalue().count("== publish") == 2
    channels.delete("terminal-1")
    return engine, channels


def test_a_sold_out_coupon_goes_on_to_the_other_channel_and_the_next_post(
    logs: io.StringIO,
) -> None:
    engine, channels = engine_with(coupon("1", COUPON))
    source = Script(coupon("1", "ESGOTADO\n\n" + COUPON), coupon("2", OTHER))

    assert asyncio.run(run_once(source, engine)) == RunReport(handled=2)
    shown = channels.out.getvalue()
    assert "== edit terminal-2 -> chan-b ==" in shown
    assert "EXEMPLO30" in shown  # the next post was published
    assert engine.coupons.find_live("mercado_livre", "EXEMPLO20", T0) is None

    logged = [json.loads(line) for line in logs.getvalue().splitlines()]
    (gone,) = [e for e in logged if e["message"] == "published message not found, edit skipped"]
    assert (gone["publication_id"], gone["destination"]) == ("terminal-1", "chan-a")
    assert any("terminal-1" in note and "no longer exists" in note for note in engine.notes)


def test_the_clock_ends_the_expired_coupon_and_does_not_try_again() -> None:
    engine, channels = engine_with(coupon("1", COUPON))
    later = T0 + timedelta(hours=15)

    assert asyncio.run(engine.expire_coupons(later)) == 1
    assert asyncio.run(engine.expire_coupons(later)) == 0
    assert channels.tried == ["terminal-1", "terminal-2"]


def test_new_details_of_an_offer_still_reach_the_other_channel() -> None:
    raw = RawOffer(
        title="Water Cooler 240mm ARGB",
        price="199,90",
        source="example",
        observed_at=T0,
        url="https://www.kabum.com.br/produto/91001/item",
        store="kabum",
    )
    engine, channels = engine_with(SourcePost("example", "1", T0, raw))

    assert asyncio.run(engine.add_details("example", "1", details=("Cupom aplicado",))) == 1
    assert channels.tried == ["terminal-1", "terminal-2"]
