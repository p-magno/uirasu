"""Engine paths the demo does not take, and the offline adapters against their contracts."""

from __future__ import annotations

import asyncio
import importlib.util
import io
import logging
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from uirasu.adapters.example_source import ExampleSource
from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.adapters.sqlite_migrations import connect, migrate
from uirasu.adapters.sqlite_repository import SqliteOfferRepository, SqlitePriceHistoryRepository
from uirasu.adapters.terminal_publisher import TerminalPublisher
from uirasu.app import engine as engine_module
from uirasu.app.engine import Engine
from uirasu.config.loader import DestinationConfig, WatchRuleConfig, load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.great_deal import SourceComment
from uirasu.domain.offer import RawOffer
from uirasu.domain.routing import AffiliateLink, Destination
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

    async def affiliate(self, url: CanonicalUrl, destination: Destination) -> AffiliateLink:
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


def test_comments_on_a_skipped_duplicate_are_noted() -> None:
    eng, _, _ = engine()
    run(eng.handle(post("1")), eng.handle(post("2")))
    run(eng.handle(NewComments("example", "2", T0, (SourceComment(T0, "comprei"),))))
    assert eng.notes[-1] == "example/2: comments on a skipped post"


def test_two_publishers_with_the_same_ids_are_edited_apart() -> None:
    out_a, out_b = io.StringIO(), io.StringIO()
    hardware, general = TerminalPublisher(out_a), TerminalPublisher(out_b)
    routing = CONFIG.model_copy(
        update={
            "destinations": tuple(
                d.model_copy(update={"publisher": "other"}) if d.id == "public-general" else d
                for d in CONFIG.destinations
            )
        }
    )
    eng = Engine(routing, {"terminal": hardware, "other": general}, InMemoryOfferRepository())
    comments = (SourceComment(T0, "comprei"), SourceComment(T0, "peguei"))
    run(eng.handle(post("1")), eng.handle(NewComments("example", "1", T0, comments)))
    assert "terminal-1" in out_a.getvalue()
    assert "terminal-1" in out_b.getvalue()  # both Publishers numbered their first message 1
    run(eng.add_details("example", "1", ("Resumo.",)))
    assert "== edit terminal-1 -> public-hardware ==" in out_a.getvalue()
    assert "== edit terminal-1 -> public-general ==" in out_b.getvalue()


def test_a_single_channel_store_offer_already_in_its_niche_is_not_added_to_general() -> None:
    config = CONFIG.model_copy(update={"single_channel_stores": ("shopee",)})
    out = io.StringIO()
    eng = Engine(config, {"terminal": TerminalPublisher(out)}, InMemoryOfferRepository())
    raw = RawOffer(
        title="Water Cooler 240mm ARGB",
        price="199,90",
        source="example",
        observed_at=T0,
        url="https://shopee.com.br/product/123/456",  # the store comes from the link: shopee
    )
    shopee = SourcePost("example", "1", T0, raw)
    comments = (SourceComment(T0, "comprei"), SourceComment(T0, "peguei"))
    run(eng.handle(shopee), eng.handle(NewComments("example", "1", T0, comments)))
    assert "-> public-hardware" in out.getvalue()
    assert "-> public-general" not in out.getvalue()  # Shopee: one channel only (ADR 0063)
    assert any("one channel only" in note for note in eng.notes)


def test_other_stores_still_reach_general_after_the_community_signal() -> None:
    config = CONFIG.model_copy(update={"single_channel_stores": ("shopee",)})
    out = io.StringIO()
    eng = Engine(config, {"terminal": TerminalPublisher(out)}, InMemoryOfferRepository())
    comments = (SourceComment(T0, "comprei"), SourceComment(T0, "peguei"))
    run(eng.handle(post("1")), eng.handle(NewComments("example", "1", T0, comments)))
    assert "-> public-hardware" in out.getvalue()
    assert "-> public-general" in out.getvalue()


def _combo_engine() -> tuple[Engine, io.StringIO]:
    """The example configuration with one synthetic channel for notebooks and one for tablets."""
    hardware = next(d for d in CONFIG.destinations if d.id == "public-hardware")
    rule = next(r for r in CONFIG.routing_rules if r.niche == "hardware")
    channels = tuple(
        hardware.model_copy(update={"id": f"public-{niche}", "target": f"example-{niche}"})
        for niche in ("notebooks", "tablets")
    )
    rules = tuple(
        rule.model_copy(update={"niche": niche, "destinations": (f"public-{niche}",)})
        for niche in ("notebooks", "tablets")
    )
    config = CONFIG.model_copy(
        update={
            "destinations": (*CONFIG.destinations, *channels),
            "routing_rules": (*CONFIG.routing_rules, *rules),
            "single_channel_stores": ("shopee",),
        }
    )
    out = io.StringIO()
    return Engine(config, {"terminal": TerminalPublisher(out)}, InMemoryOfferRepository()), out


@pytest.mark.parametrize(
    ("url", "first", "with_signal"),
    [
        (
            "https://www.kabum.com.br/produto/900003/combo",
            {"public-notebooks": 1, "public-tablets": 1, "public-general": 0},
            {"public-notebooks": 1, "public-tablets": 1, "public-general": 1},
        ),
        (
            "https://shopee.com.br/product/123/789",
            {"public-notebooks": 1, "public-tablets": 0, "public-general": 0},
            {"public-notebooks": 1, "public-tablets": 0, "public-general": 0},
        ),
    ],
    ids=["both channels", "single-channel store"],
)
def test_a_combo_is_published_once_in_each_channel_it_may_reach(
    url: str, first: dict[str, int], with_signal: dict[str, int]
) -> None:
    eng, out = _combo_engine()
    raw = RawOffer(
        title="Tablet e notebook", price="199,90", source="example", observed_at=T0, url=url
    )  # no store given: it comes from the link
    combo = SourcePost("example", "1", T0, raw)
    comments = (SourceComment(T0, "comprei"), SourceComment(T0, "peguei"))

    def sent() -> dict[str, int]:
        return {name: out.getvalue().count(f"-> {name} [") for name in first}

    run(eng.handle(combo), eng.handle(combo))
    assert sent() == first
    run(eng.handle(NewComments("example", "1", T0, comments)), eng.handle(combo))
    assert sent() == with_signal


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


def test_example_affiliator_honours_the_contract() -> None:
    from uirasu.adapters.example_affiliator import ExampleAffiliator

    asyncio.run(contract.check_affiliator_contract(ExampleAffiliator()))
    with_query = CanonicalUrl.parse("https://loja.example/produto?id=123")
    link = asyncio.run(ExampleAffiliator().affiliate(with_query, contract.PUBLIC))
    assert link.url == "https://loja.example/produto?id=123&tag=demo-20"


def test_every_note_is_logged_for_the_runner(caplog: pytest.LogCaptureFixture) -> None:
    eng, _, _ = engine()
    with caplog.at_level(logging.INFO, logger="uirasu.engine"):
        run(eng.handle(post("1")), eng.handle(post("1")))
    logged = [r for r in caplog.records if r.name == "uirasu.engine"]
    assert [(r.getMessage(), r.__dict__["note"]) for r in logged] == [
        ("engine note", "example/1: replayed post, skipped")
    ]


def test_only_the_latest_notes_are_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine_module, "MAX_NOTES", 2)
    eng, _, _ = engine()
    run(*(eng.handle(post("1")) for _ in range(4)))
    assert eng.notes == ["example/1: replayed post, skipped"] * 2


def test_watch_rule_publishes_to_dm_survives_restart_and_ignores_single_channel_cap() -> None:
    dm = DestinationConfig(
        id="roberto-dm", kind="third_party", publisher="terminal", target="12345"
    )
    watch = WatchRuleConfig(
        id="air-force-1",
        name="Nike Air Force 1",
        market="BR",
        required_words=("nike", "air force"),
        excluded_words=("infantil",),
        destinations=("roberto-dm",),
        max_price="450.00",
    )
    config = CONFIG.model_copy(
        update={
            "destinations": (*CONFIG.destinations, dm),
            "watches": (watch,),
            "single_channel_stores": ("shopee",),
        }
    )
    connection = connect(":memory:")
    migrate(connection)
    repo = SqliteOfferRepository(connection)
    out = io.StringIO()
    publisher = TerminalPublisher(out)
    affiliator = Affiliating()
    history = SqlitePriceHistoryRepository(connection)
    eng = Engine(
        config, {"terminal": publisher}, repo, affiliator=affiliator, price_history=history
    )

    raw = RawOffer(
        title="Tênis Nike Air Force 1 '07 SE",
        price="369,00",
        source="example",
        observed_at=T0,
        url="https://shopee.com.br/Tenis-Nike-Air-Force-1-i.123.456",
        store="shopee",
    )
    run(eng.handle(SourcePost("example", "af1", T0, raw)))
    stored = repo.get("example", "af1")
    assert stored is not None
    assert "roberto-dm" in stored.destination_ids
    dm_pub = next(p for p in stored.publications if p.destination_id == "roberto-dm")
    assert dm_pub.alert is not None
    assert dm_pub.alert.watch_rule_id == "air-force-1"
    rendered = publisher.shown(dm_pub.publication_id)
    assert "Alerta: Nike Air Force 1 (até R$ 450,00)" in rendered
    assert "?tag=mine-20" in rendered  # third_party destination gets affiliated link

    assert "mediana R$ 369,00" in rendered
    # Simulate restart with SQLite: Phase 2 edit keeps the watch label
    restarted = Engine(
        config, {"terminal": publisher}, repo, affiliator=affiliator, price_history=history
    )
    assert asyncio.run(restarted.add_details("example", "af1", ended=True)) >= 1
    edited = publisher.shown(dm_pub.publication_id)
    assert "cobertura parcial (1/45)" in edited
    assert "Encerrada: esgotou ou o preço subiu." in edited
    assert "Alerta: Nike Air Force 1 (até R$ 450,00)" in edited

    # If the watch rule is later removed, Phase 2 edit falls back cleanly and notes it
    without_watch = config.model_copy(update={"watches": ()})
    restarted_no_watch = Engine(without_watch, {"terminal": publisher}, repo, affiliator=affiliator)
    assert asyncio.run(restarted_no_watch.add_details("example", "af1", ("Atualizado.",))) >= 1
    assert any("watch rule air-force-1 is gone" in note for note in restarted_no_watch.notes)
    connection.close()


def test_watch_rule_does_not_duplicate_an_already_served_destination() -> None:
    watch = WatchRuleConfig(
        id="cooler-watch",
        name="Water Cooler",
        market="BR",
        required_words=("water cooler",),
        destinations=("public-hardware",),
    )
    config = CONFIG.model_copy(update={"watches": (watch,)})
    repo = InMemoryOfferRepository()
    eng = Engine(config, {"terminal": TerminalPublisher(io.StringIO())}, repo)
    run(eng.handle(post("1")))
    stored = repo.get("example", "1")
    assert stored is not None
    assert len(stored.publications) == 1


def test_watch_rule_respects_source_republication_policy_for_third_party_dm() -> None:
    dm = DestinationConfig(
        id="roberto-dm", kind="third_party", publisher="terminal", target="12345"
    )
    watch = WatchRuleConfig(
        id="air-force-1",
        name="Nike Air Force 1",
        market="BR",
        required_words=("nike", "air force"),
        destinations=("roberto-dm",),
    )
    private_sources = tuple(
        s.model_copy(update={"third_party_republication": False}) for s in CONFIG.sources
    )
    config = CONFIG.model_copy(
        update={
            "destinations": (*CONFIG.destinations, dm),
            "sources": private_sources,
            "watches": (watch,),
        }
    )
    repo = InMemoryOfferRepository()
    eng = Engine(config, {"terminal": TerminalPublisher(io.StringIO())}, repo)
    raw = RawOffer(
        title="Tênis Nike Air Force 1 '07",
        price="350,00",
        source="example",
        observed_at=T0,
        url="https://www.amazon.com.br/dp/B0EXAMPLE1",
        store="amazon",
    )
    run(eng.handle(SourcePost("example", "priv-1", T0, raw)))
    stored = repo.get("example", "priv-1")
    assert stored is not None
    assert "roberto-dm" not in stored.destination_ids


def _drop_engine(*, with_history: bool = True) -> tuple[Engine, io.StringIO]:
    from uirasu.adapters.memory_price_history import InMemoryPriceHistoryRepository
    from uirasu.config.loader import GreatDealsConfig, PriceDropConfig

    drop = PriceDropConfig(min_drop_percent=Decimal("25"), min_samples=3)
    config = CONFIG.model_copy(
        update={"great_deals": GreatDealsConfig(price_drop=drop)}  # no community signal
    )
    out = io.StringIO()
    history = InMemoryPriceHistoryRepository() if with_history else None
    eng = Engine(
        config,
        {"terminal": TerminalPublisher(out)},
        InMemoryOfferRepository(),
        price_history=history,
    )
    return eng, out


def _priced(post_id: str, price: str, days_ago: int) -> SourcePost:
    when = T0 - timedelta(days=days_ago)
    raw = RawOffer(
        title="Water Cooler 240mm ARGB",
        price=price,
        source="example",
        observed_at=when,
        url="https://www.kabum.com.br/produto/900002/water-cooler-240mm",
        store="kabum",
    )
    return SourcePost("example", post_id, when, raw)


def test_a_real_price_drop_reaches_general_without_any_comment() -> None:
    eng, out = _drop_engine()
    prices = [("299,90", 30), ("289,90", 20), ("309,90", 10)]
    history = [_priced(str(i), p, d) for i, (p, d) in enumerate(prices)]
    run(*(eng.handle(h) for h in history))
    assert "-> public-general" not in out.getvalue()  # an ordinary price never is a Great Deal
    run(eng.handle(_priced("9", "199,90", 0)))  # 33% below the median 299.90
    assert out.getvalue().count("-> public-general") == 1


def test_a_small_drop_or_too_little_history_stays_out_of_general() -> None:
    eng, out = _drop_engine()
    run(eng.handle(_priced("1", "299,90", 20)), eng.handle(_priced("2", "309,90", 10)))
    run(eng.handle(_priced("3", "99,90", 0)))  # 67% below, but only 2 earlier prices
    assert "-> public-general" not in out.getvalue()
    run(eng.handle(_priced("4", "289,90", 5)), eng.handle(_priced("5", "279,90", 0)))
    assert "-> public-general" not in out.getvalue()  # 5% below: an ordinary promotion


def test_purchase_comments_no_longer_count_without_the_community_keys() -> None:
    eng, out = _drop_engine()
    comments = (SourceComment(T0, "comprei"), SourceComment(T0, "peguei"))
    run(eng.handle(post("1")), eng.handle(NewComments("example", "1", T0, comments)))
    assert "-> public-general" not in out.getvalue()


def test_the_price_drop_needs_a_price_history() -> None:
    with pytest.raises(ValueError, match="price_history"):
        _drop_engine(with_history=False)


def _clocked(now: datetime) -> tuple[Engine, TerminalPublisher]:
    publisher = TerminalPublisher(io.StringIO())
    eng = Engine(CONFIG, {"terminal": publisher}, InMemoryOfferRepository(), clock=lambda: now)
    return eng, publisher


def test_an_alert_opens_the_product_and_never_orders() -> None:
    eng, publisher = _clocked(T0)
    run(eng.handle(post("1")))
    shown = publisher.shown("terminal-1")
    assert shown.endswith(
        "Abrir na loja: https://www.kabum.com.br/produto/900002/water-cooler-240mm"
    )
    assert "pode ter mudado" not in shown


def test_an_offer_seen_over_six_hours_ago_warns_and_opens_the_product() -> None:
    eng, publisher = _clocked(T0 + timedelta(hours=6, seconds=1))
    run(eng.handle(post("1")))
    shown = publisher.shown("terminal-1")
    assert "! O preço pode ter mudado; confira na loja." in shown
    assert "Abrir na loja: " in shown
    assert "Abrir carrinho" not in shown


def test_a_retry_past_six_hours_sends_the_stale_warning() -> None:
    from uirasu.app.retry import RetryPolicy
    from uirasu.ports.http_client import TransportError

    now = [T0 + timedelta(hours=6) - timedelta(seconds=1)]
    sent: list[str] = []

    class FlakyOnce(TerminalPublisher):
        async def publish(self, destination, message):  # type: ignore[no-untyped-def]
            if not sent:
                sent.append("failed")
                now[0] += timedelta(seconds=2)  # the retry happens past the 6-hour mark
                raise TransportError("synthetic outage", url="https://example.test")
            return await super().publish(destination, message)

    publisher = FlakyOnce(io.StringIO())
    eng = Engine(
        CONFIG,
        {"terminal": publisher},
        InMemoryOfferRepository(),
        clock=lambda: now[0],
        retry=RetryPolicy(delays=()),
    )
    run(eng.handle(post("1")))
    assert "! O preço pode ter mudado; confira na loja." in publisher.shown("terminal-1")
