"""What a post needs after it was handled survives a restart with SQLite (issue #118, ADR 0038).

Each test handles events with one Engine, then builds a new Engine on the same SQLite file, as a
new process would after a restart. The Publisher is shared on purpose: a real channel keeps its
messages when uirasu restarts, so a Phase 2 edit can reach them.
"""

from __future__ import annotations

import asyncio
import io
import shutil
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.adapters.sqlite_migrations import connect, migrate
from uirasu.adapters.sqlite_repository import (
    SqliteDeduplicator,
    SqliteOfferRepository,
    SqlitePriceHistoryRepository,
)
from uirasu.adapters.terminal_publisher import TerminalPublisher
from uirasu.app.engine import Engine
from uirasu.config.loader import UirasuConfig, load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.great_deal import SourceComment
from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.offer import OfferNormalizer, RawOffer
from uirasu.domain.routing import AlertKind
from uirasu.domain.seller import SellerInfo
from uirasu.ports.offer_repository import Publication
from uirasu.ports.price_history import PriceObservation
from uirasu.ports.publisher import AlertMessage
from uirasu.ports.source import NewComments, SourcePost

pytestmark = pytest.mark.integration

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
CONFIG = load_config(DEFAULT_CONFIG)
COOLER = "https://www.kabum.com.br/produto/900002/water-cooler-240mm"
JBL = "https://www.amazon.com.br/dp/B0JBL52000"
SSD = "https://www.amazon.com.br/dp/B0EXAMPLE1"
CAUTION_SELLER = SellerInfo(name="loja-nova", rating=Decimal("3.9"), sales=10)


def raw(title: str, price: str, url: str) -> RawOffer:
    return RawOffer(
        title=title, price=price, source="example", observed_at=T0, url=url, store="amazon"
    )


def post(
    post_id: str, title: str, price: str, url: str, seller: SellerInfo | None = None
) -> SourcePost:
    return SourcePost("example", post_id, T0, raw(title, price, url), seller)


def engine(path: Path, publisher: TerminalPublisher, config: UirasuConfig = CONFIG) -> Engine:
    """A new Engine on the SQLite file at ``path``, as after a restart."""
    connection = connect(path)
    migrate(connection)
    return Engine(
        config,
        {"terminal": publisher},
        SqliteOfferRepository(connection),
        price_history=SqlitePriceHistoryRepository(connection),
        dedup=SqliteDeduplicator(connection, window=timedelta(hours=6)),
    )


def run(coroutine: object) -> None:
    asyncio.run(coroutine)  # type: ignore[arg-type]


def comment(minutes: int, text: str) -> NewComments:
    return NewComments("example", "1", T0, (SourceComment(T0 + timedelta(minutes=minutes), text),))


def seed_jbl_history(path: Path) -> None:
    """Five clean prices of the JBL headphones, median R$ 299,90."""
    connection = connect(path)
    migrate(connection)
    history = SqlitePriceHistoryRepository(connection)
    key = OfferNormalizer(MARKET_BR).normalize(raw("Fone JBL Tune 520BT", "1,00", JBL)).product_key
    history.upsert_product(key, "Fone JBL Tune 520BT", MARKET_BR, T0 - timedelta(days=10))
    for i, price in enumerate(["299.90", "289.90", "309.90", "299.00", "305.00"]):
        history.record(
            PriceObservation(
                key, Money(Decimal(price), "BRL"), T0 - timedelta(days=10, hours=i), "history"
            )
        )
    connection.close()


def test_comments_split_by_a_restart_still_make_a_great_deal(tmp_path: Path) -> None:
    database, out = tmp_path / "uirasu.db", io.StringIO()
    publisher = TerminalPublisher(out)
    before = engine(database, publisher)
    run(before.handle(post("1", "Water Cooler 240mm ARGB", "199,90", COOLER)))
    run(before.handle(comment(1, "comprei")))
    assert "-> public-general" not in out.getvalue()  # one purchase comment is not enough

    after = engine(database, publisher)
    run(after.handle(comment(3, "peguei o meu")))
    assert after.notes == []
    assert "-> public-general [promotion]" in out.getvalue()


def test_a_phase_2_edit_after_a_restart_reaches_earlier_publications(tmp_path: Path) -> None:
    database, out = tmp_path / "uirasu.db", io.StringIO()
    publisher = TerminalPublisher(out)
    run(engine(database, publisher).handle(post("1", "Water Cooler 240mm ARGB", "199,90", COOLER)))

    async def edit() -> int:
        return await engine(database, publisher).add_details("example", "1", ("Resumo.",))

    assert asyncio.run(edit()) == 1
    assert "- Resumo." in publisher.shown("terminal-1")


def test_anomaly_details_survive_a_restart(tmp_path: Path) -> None:
    database, out = tmp_path / "uirasu.db", io.StringIO()
    seed_jbl_history(database)
    publisher = TerminalPublisher(out)
    run(engine(database, publisher).handle(post("1", "Fone JBL Tune 520BT", "149,90", JBL)))
    assert "[resale_opportunity]" in out.getvalue()

    run(engine(database, publisher).add_details("example", "1", ("Resumo.",)))
    shown = publisher.shown("terminal-1")
    assert "- 50,0% abaixo da mediana dos preços recentes" in shown
    assert "- Mediana recente: R$ 299,90 (5 preços)" in shown
    assert "- Resumo." in shown


def test_curated_resale_details_survive_a_restart(tmp_path: Path) -> None:
    database, out = tmp_path / "uirasu.db", io.StringIO()
    publisher = TerminalPublisher(out)
    run(engine(database, publisher).handle(post("1", "SSD Kingston NV2 1TB", "300,00", SSD)))
    run(engine(database, publisher).add_details("example", "1", ended=True))
    shown = publisher.shown("terminal-1")
    assert "Margem líquida estimada: R$ 65,00 (21,7% sobre a compra)" in shown
    assert "Encerrada: esgotou ou o preço subiu." in shown


def test_the_seller_survives_a_restart(tmp_path: Path) -> None:
    database, out = tmp_path / "uirasu.db", io.StringIO()
    publisher = TerminalPublisher(out)
    first = post("1", "Water Cooler 240mm ARGB", "199,90", COOLER, CAUTION_SELLER)
    run(engine(database, publisher).handle(first))
    run(engine(database, publisher).add_details("example", "1", ("Resumo.",)))
    shown = publisher.shown("terminal-1")
    assert "Atenção: vendedor com reputação abaixo do mínimo" in shown
    assert "Confira o vendedor antes de comprar." not in shown


def test_a_caution_seller_still_suppresses_the_anomaly_after_a_restart(tmp_path: Path) -> None:
    database, out = tmp_path / "uirasu.db", io.StringIO()
    seed_jbl_history(database)
    publisher = TerminalPublisher(out)
    run(
        engine(database, publisher).handle(
            post("1", "Fone JBL Tune 520BT", "149,90", JBL, CAUTION_SELLER)
        )
    )
    after = engine(database, publisher)
    run(after.handle(comment(1, "comprei")))
    run(after.handle(comment(2, "comprei também")))
    assert "[resale_opportunity]" not in out.getvalue()


def test_a_publication_without_its_alert_is_edited_as_its_classification() -> None:
    # Publications recorded before migration 0002 have no alert: the edit falls back to the
    # Offer's classification instead of failing.
    out = io.StringIO()
    publisher = TerminalPublisher(out)
    offers = InMemoryOfferRepository()
    eng = Engine(CONFIG, {"terminal": publisher}, offers)
    run(eng.handle(post("1", "Water Cooler 240mm ARGB", "199,90", COOLER)))
    run(publisher.publish(CONFIG.router().destinations[1], _message(eng)))  # terminal-2
    offers.add_publication("example", "1", Publication("public-general", "terminal-2", T0))
    run(eng.add_details("example", "1", ("Resumo.",)))
    assert "- Resumo." in publisher.shown("terminal-2")


def _message(eng: Engine) -> AlertMessage:
    stored = eng.offers.get("example", "1")
    assert stored is not None
    return eng.formatter.alert(stored.offer, kind=AlertKind.PROMOTION, link=COOLER)


def test_a_destination_removed_from_the_configuration_is_noted_not_edited(
    tmp_path: Path,
) -> None:
    database, out = tmp_path / "uirasu.db", io.StringIO()
    publisher = TerminalPublisher(out)
    run(engine(database, publisher).handle(post("1", "Water Cooler 240mm ARGB", "199,90", COOLER)))
    folder = tmp_path / "config"
    shutil.copytree(DEFAULT_CONFIG, folder)
    routing = (folder / "routing.toml").read_text(encoding="utf-8")
    routing = routing.replace(
        'destinations = ["public-hardware"]', 'destinations = ["public-general"]'
    )
    start = routing.index('[[destinations]]\nid = "public-hardware"')
    end = routing.index("[[rules]]")
    (folder / "routing.toml").write_text(routing[:start] + routing[end:], encoding="utf-8")

    after = engine(database, publisher, load_config(folder))

    async def edit() -> int:
        return await after.add_details("example", "1", ("Resumo.",))

    assert asyncio.run(edit()) == 0
    assert after.notes == [
        "example/1: publication terminal-1 not edited, destination public-hardware is gone"
    ]


def test_a_curated_item_removed_from_the_configuration_is_edited_as_its_classification(
    tmp_path: Path,
) -> None:
    database, out = tmp_path / "uirasu.db", io.StringIO()
    publisher = TerminalPublisher(out)
    run(engine(database, publisher).handle(post("1", "SSD Kingston NV2 1TB", "300,00", SSD)))
    folder = tmp_path / "config"
    shutil.copytree(DEFAULT_CONFIG, folder)
    curated = (folder / "curated.toml").read_text(encoding="utf-8")
    start = curated.index("[[items]]")
    end = curated.index("[[items]]", start + 1) if curated.count("[[items]]") > 1 else None
    assert end is not None, "the sample needs a second curated item for this test"
    (folder / "curated.toml").write_text(curated[:start] + curated[end:], encoding="utf-8")

    after = engine(database, publisher, load_config(folder))
    run(after.add_details("example", "1", ("Resumo.",)))
    shown = publisher.shown("terminal-1")
    assert "- Resumo." in shown
    assert "Margem líquida" not in shown
    assert after.notes == [
        "example/1: curated item ssd-nv2-1tb no longer matches, "
        "terminal-1 edited without its margin"
    ]


def test_a_replay_after_a_restart_records_no_second_price(tmp_path: Path) -> None:
    """A feed without dates re-sends the item with a new time; the saved Offer wins (#119)."""
    database, publisher = tmp_path / "uirasu.db", TerminalPublisher(io.StringIO())
    first = post("1", "Water Cooler 240mm ARGB", "199,90", COOLER)
    run(engine(database, publisher).handle(first))
    later = replace(first, posted_at=T0 + timedelta(hours=1))
    later = replace(later, offer=replace(later.offer, observed_at=T0 + timedelta(hours=1)))
    run(engine(database, publisher).handle(later))
    connection = connect(database)
    (count,) = connection.execute("SELECT COUNT(*) FROM price_observations").fetchone()
    connection.close()
    assert count == 1
