"""The hybrid resale radar end to end with SQLite history (issue #33, ADR 0004)."""

from __future__ import annotations

import asyncio
import io
import shutil
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from uirasu.adapters.sqlite_migrations import MEMORY, connect, migrate
from uirasu.adapters.sqlite_repository import (
    SqliteDeduplicator,
    SqliteOfferRepository,
    SqlitePriceHistoryRepository,
)
from uirasu.adapters.terminal_publisher import TerminalPublisher
from uirasu.app.engine import Engine
from uirasu.config.loader import load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.offer import OfferNormalizer, RawOffer
from uirasu.domain.seller import SellerInfo
from uirasu.ports.price_history import PriceObservation
from uirasu.ports.source import SourcePost

pytestmark = pytest.mark.integration
T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
JBL = "https://www.amazon.com.br/dp/B0JBL52000"
CAUTION_SELLER = SellerInfo(name="loja-nova", rating=Decimal("3.9"), sales=10)


def raw(title: str, price: str, url: str, minutes: int = 0) -> RawOffer:
    return RawOffer(
        title=title,
        price=price,
        source="example",
        observed_at=T0 + timedelta(minutes=minutes),
        url=url,
        store="amazon",
    )


def engine(
    config_dir: Path = DEFAULT_CONFIG,
) -> tuple[Engine, SqlitePriceHistoryRepository, io.StringIO]:
    connection = connect(MEMORY)
    migrate(connection)
    history = SqlitePriceHistoryRepository(connection)
    out = io.StringIO()
    return (
        Engine(
            load_config(config_dir),
            {"terminal": TerminalPublisher(out)},
            SqliteOfferRepository(connection),
            price_history=history,
            dedup=SqliteDeduplicator(connection, window=timedelta(hours=6)),
        ),
        history,
        out,
    )


def seed(
    history: SqlitePriceHistoryRepository,
    prices: list[str],
    *,
    days_ago: int = 10,
    bug: bool = False,
) -> None:
    key = OfferNormalizer(MARKET_BR).normalize(raw("Fone JBL Tune 520BT", "1,00", JBL)).product_key
    history.upsert_product(key, "Fone JBL Tune 520BT", MARKET_BR, T0 - timedelta(days=days_ago))
    for i, price in enumerate(prices):
        history.record(
            PriceObservation(
                key,
                Money(Decimal(price), "BRL"),
                T0 - timedelta(days=days_ago, hours=i),
                "history",
                bug,
            )
        )


CLEAN = ["299.90", "289.90", "309.90", "299.00", "305.00"]  # median 299.90


def handle(eng: Engine, event: SourcePost) -> None:
    asyncio.run(eng.handle(event))


def test_an_uncurated_product_far_below_its_median_reaches_the_radar() -> None:
    eng, history, out = engine()
    seed(history, CLEAN)
    handle(eng, SourcePost("example", "1", T0, raw("Fone JBL Tune 520BT", "149,90", JBL)))
    shown = out.getvalue()
    assert "== publish terminal-1 -> personal-resale [resale_opportunity] ==" in shown
    assert "- 50,0% abaixo da mediana dos preços recentes" in shown
    assert "- Mediana recente: R$ 299,90 (5 preços)" in shown
    assert "! Só revenda depois que o produto chegar fisicamente." in shown


def test_a_curated_product_still_uses_net_margin() -> None:
    eng, _, out = engine()
    url = "https://www.amazon.com.br/dp/B0EXAMPLE1"
    handle(eng, SourcePost("example", "1", T0, raw("SSD Kingston NV2 1TB", "300,00", url)))
    shown = out.getvalue()
    assert "Margem líquida estimada: R$ 65,00 (21,7% sobre a compra)" in shown
    assert "abaixo da mediana" not in shown


def test_price_bugs_in_the_history_never_make_an_anomaly() -> None:
    eng, history, out = engine()
    seed(history, CLEAN[:3])
    seed(history, ["9.90", "8.90", "7.90"], days_ago=5, bug=True)
    handle(eng, SourcePost("example", "1", T0, raw("Fone JBL Tune 520BT", "149,90", JBL)))
    assert "abaixo da mediana" not in out.getvalue()  # only 3 clean prices: the radar abstains


def test_prices_older_than_the_lookback_are_ignored() -> None:
    eng, history, out = engine()
    seed(history, CLEAN, days_ago=200)
    handle(eng, SourcePost("example", "1", T0, raw("Fone JBL Tune 520BT", "149,90", JBL)))
    assert "abaixo da mediana" not in out.getvalue()


def test_a_caution_seller_keeps_the_receipt_rule_and_no_automatic_alert() -> None:
    eng, history, out = engine()
    seed(history, CLEAN)
    post = SourcePost("example", "1", T0, raw("Fone JBL Tune 520BT", "149,90", JBL), CAUTION_SELLER)
    handle(eng, post)
    assert "[resale_opportunity]" not in out.getvalue()
    assert eng.notes == ["example/1: price anomaly not alerted (caution seller)"]


def test_without_the_anomaly_section_the_historical_radar_is_off(tmp_path: Path) -> None:
    folder = tmp_path / "config"
    shutil.copytree(DEFAULT_CONFIG, folder)
    text = (folder / "curated.toml").read_text(encoding="utf-8")
    (folder / "curated.toml").write_text(
        text[: text.index("# Historical anomaly radar")], encoding="utf-8"
    )
    eng, history, out = engine(folder)
    seed(history, CLEAN)
    handle(eng, SourcePost("example", "1", T0, raw("Fone JBL Tune 520BT", "149,90", JBL)))
    assert "abaixo da mediana" not in out.getvalue()


def test_a_phase_2_edit_keeps_the_anomaly_details() -> None:
    eng, history, out = engine()
    seed(history, CLEAN)
    handle(eng, SourcePost("example", "1", T0, raw("Fone JBL Tune 520BT", "149,90", JBL)))
    asyncio.run(eng.add_details("example", "1", ("Resumo.",)))
    edit = out.getvalue().split("== edit terminal-1")[1]
    assert "- Mediana recente: R$ 299,90 (5 preços)" in edit
    assert "- Resumo." in edit
