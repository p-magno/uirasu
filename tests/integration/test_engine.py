"""Engine paths the demo does not take, and the offline adapters against their contracts."""

from __future__ import annotations

import asyncio
import importlib.util
import io
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from uirasu.adapters.example_source import ExampleSource
from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.adapters.terminal_publisher import TerminalPublisher
from uirasu.app.engine import Engine
from uirasu.config.loader import load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.great_deal import SourceComment
from uirasu.domain.offer import RawOffer
from uirasu.domain.routing import AffiliateLink
from uirasu.domain.url import CanonicalUrl
from uirasu.ports.source import NewComments, SourcePost

pytestmark = pytest.mark.integration

_spec = importlib.util.spec_from_file_location(
    "ports_contract", Path(__file__).resolve().parents[1] / "contract" / "test_ports.py"
)
assert _spec is not None
assert _spec.loader is not None
contract = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = contract
_spec.loader.exec_module(contract)

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
CONFIG = load_config(DEFAULT_CONFIG)


class Affiliating:
    def __init__(self) -> None:
        self.calls: list[CanonicalUrl] = []

    async def affiliate(self, url: CanonicalUrl) -> AffiliateLink:
        self.calls.append(url)
        return AffiliateLink(f"{url.value}?tag=mine-20", "amazon")


def engine(affiliator: Affiliating | None = None) -> tuple[Engine, TerminalPublisher, io.StringIO]:
    out = io.StringIO()
    publisher = TerminalPublisher(out)
    return (
        Engine(CONFIG, {"terminal": publisher}, InMemoryOfferRepository(), affiliator=affiliator),
        publisher,
        out,
    )


def post(
    post_id: str, title: str = "Water Cooler 240mm ARGB", url: str | None = None
) -> SourcePost:
    raw = RawOffer(
        title=title,
        price="199,90",
        source="example",
        observed_at=T0,
        url=url or "https://www.kabum.com.br/produto/900002/water-cooler-240mm",
        store="kabum",
    )
    return SourcePost("example", post_id, T0, raw)


def run(*coroutines: object) -> None:
    async def all_of() -> None:
        for coroutine in coroutines:
            await coroutine  # type: ignore[misc]

    asyncio.run(all_of())


def test_offline_adapters_honour_their_contracts() -> None:
    publisher = TerminalPublisher(io.StringIO())
    asyncio.run(contract.check_publisher_contract(publisher, publisher.shown))
    events = asyncio.run(contract.check_source_contract(ExampleSource(), at_least=6))
    assert len(events) == 6


def test_affiliate_links_reach_public_destinations_only() -> None:
    affiliator = Affiliating()
    resale_engine, publisher, _out = engine(affiliator)
    first = ExampleSource().script()[0]
    asyncio.run(resale_engine.handle(first))
    assert publisher.shown("terminal-1").endswith("https://www.amazon.com.br/dp/B0EXAMPLE1")
    assert publisher.shown("terminal-2").endswith("B0EXAMPLE1?tag=mine-20")
    assert len(affiliator.calls) == 1  # only for the public Destination


def test_a_replayed_post_and_a_duplicate_offer_publish_nothing() -> None:
    eng, _publisher, _ = engine()
    run(eng.handle(post("1")), eng.handle(post("1")), eng.handle(post("2")))
    assert eng.notes == ["example/1: replayed post, skipped", "example/2: duplicate offer, skipped"]


def test_comments_on_an_unknown_post_are_noted() -> None:
    eng, _, _ = engine()
    comments = NewComments("example", "99", T0, (SourceComment(T0, "comprei"),))
    asyncio.run(eng.handle(comments))
    assert eng.notes == ["example/99: comments on an unknown post"]


def test_comments_that_are_not_enough_publish_nothing_more() -> None:
    eng, _, out = engine()
    run(eng.handle(post("1")))
    before = out.getvalue()
    run(eng.handle(NewComments("example", "1", T0, (SourceComment(T0, "comprei"),))))
    assert out.getvalue() == before


def test_an_offer_without_a_link_is_noted() -> None:
    eng, _, _ = engine()
    raw = RawOffer(
        title="Water Cooler 240mm ARGB", price="199,90", source="example", observed_at=T0
    )
    run(eng.handle(SourcePost("example", "7", T0, raw)))
    assert eng.notes == ["example/7: no link to publish"]


def test_every_destination_needs_a_loaded_publisher() -> None:
    with pytest.raises(ValueError, match="needs Publisher 'terminal'"):
        Engine(CONFIG, {}, InMemoryOfferRepository())


def test_handle_and_add_details_check_their_arguments() -> None:
    eng, _, _ = engine()
    with pytest.raises(TypeError, match="Source event"):
        asyncio.run(eng.handle("event"))  # type: ignore[arg-type]
    with pytest.raises(LookupError, match="never handled"):
        asyncio.run(eng.add_details("example", "404", ("x",)))


def test_ended_edit_reaches_every_publication() -> None:
    eng, publisher, _ = engine()
    run(eng.handle(post("1")))

    async def end() -> int:
        return await eng.add_details("example", "1", ended=True)

    assert asyncio.run(end()) == 1
    assert "Encerrada: esgotou ou o preço subiu." in publisher.shown("terminal-1")
