"""The hybrid resale radar end to end with SQLite history (issue #33, ADR 0004)."""

from __future__ import annotations

import asyncio
import io
import shutil
from dataclasses import replace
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
from uirasu.domain.anomaly import PriceAnomaly
from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.offer import OfferNormalizer, RawOffer
from uirasu.domain.seller import SellerInfo
from uirasu.ports.price_history import PriceObservation
from uirasu.ports.source import SourcePost

pytestmark = pytest.mark.integration
T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
JBL = "https://www.amazon.com.br/dp/B0JBL52000"
PRICE_BUG = (
    "Possível bug de preço: pode ser erro do anúncio, ou a loja pode cancelar e devolver o valor. "
    "Confira no site."
)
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


def test_a_curated_product_never_takes_the_anomaly_path() -> None:
    eng, history, out = engine()
    url = "https://www.amazon.com.br/dp/B0EXAMPLE1"
    key = OfferNormalizer(MARKET_BR).normalize(raw("SSD Kingston NV2 1TB", "1,00", url)).product_key
    history.upsert_product(key, "SSD Kingston NV2 1TB", MARKET_BR, T0 - timedelta(days=10))
    for i in range(6):  # a rich history far above the offer: the anomaly would fire if asked
        history.record(
            PriceObservation(
                key, Money(Decimal("599.90"), "BRL"), T0 - timedelta(days=10, hours=i), "h"
            )
        )
    curated = OfferNormalizer(MARKET_BR).normalize(raw("SSD Kingston NV2 1TB", "300,00", url))
    decision = eng._decide(curated, None)
    assert not any(isinstance(found, PriceAnomaly) for _, found in decision.alerts)
    handle(eng, SourcePost("example", "1", T0, raw("SSD Kingston NV2 1TB", "300,00", url)))
    shown = out.getvalue()
    assert "Margem líquida estimada: R$ 65,00 (21,7% sobre a compra)" in shown
    assert "abaixo da mediana" not in shown


def test_price_bugs_in_the_history_never_reach_the_median() -> None:
    eng, history, out = engine()
    seed(history, CLEAN)
    # Six bug prices would pull the median down to R$ 9,90 and hide the anomaly if they counted.
    seed(history, ["9.90"] * 6, days_ago=5, bug=True)
    handle(eng, SourcePost("example", "1", T0, raw("Fone JBL Tune 520BT", "149,90", JBL)))
    assert "- Mediana recente: R$ 299,90 (5 preços)" in out.getvalue()


def test_a_price_bug_offer_gets_its_bug_alert_not_an_anomaly() -> None:
    eng, history, out = engine()
    seed(history, CLEAN)
    handle(eng, SourcePost("example", "1", T0, raw("PROMOBUG Fone JBL Tune 520BT", "9,90", JBL)))
    shown = out.getvalue()
    assert "[possible_price_bug]" in shown
    assert "abaixo da mediana" not in shown


def test_a_curated_resale_that_is_also_a_price_bug_carries_the_bug_warning() -> None:
    eng, _, out = engine()
    url = "https://www.amazon.com.br/dp/B0EXAMPLE1"
    handle(eng, SourcePost("example", "1", T0, raw("PROMOBUG SSD Kingston NV2 1TB", "100,00", url)))
    resale = out.getvalue().split("[resale_opportunity] ==")[1].split("\n\n")[0]
    assert f"! {PRICE_BUG}" in resale
    assert "! Só revenda depois que o produto chegar fisicamente." in resale


@pytest.mark.parametrize(
    ("ceiling_of", "clean"),
    [("amazon", 0), ("store_a", 1)],
)
def test_the_store_ceiling_follows_the_link_and_the_price_is_still_recorded(
    tmp_path: Path, ceiling_of: str, clean: int
) -> None:
    folder = tmp_path / "config"
    shutil.copytree(DEFAULT_CONFIG, folder)
    (folder / "classification.toml").write_text(
        '[price_bug]\nextreme_discount_percent = "90"\nsignals = ["bug"]\n'
        f'store_max_price = {{ {ceiling_of} = "5.00" }}\n'
        'expensive_product_types = ["placa de vídeo"]\n',
        encoding="utf-8",
    )
    eng, history, out = engine(folder)
    # An Amazon link in a post whose Source says "store_a".
    sold = replace(raw("Placa de Vídeo RTX 4060 8GB", "4,90", JBL), store="store_a")
    handle(eng, SourcePost("example", "1", T0, sold))
    shown = out.getvalue()
    assert "-> public-hardware [promotion] ==" in shown
    assert "[possible_price_bug] ==" not in shown
    assert (PRICE_BUG in shown) is (clean == 0)
    key = OfferNormalizer(MARKET_BR).normalize(sold).product_key
    assert history.first_sightings()[key] == {"example": T0}
    since = T0 - timedelta(days=1)
    assert len(history.clean_observations(key, "BRL", since=since)) == clean


def custom(tmp_path: Path, section: str) -> Path:
    folder = tmp_path / "config"
    shutil.copytree(DEFAULT_CONFIG, folder)
    text = (folder / "curated.toml").read_text(encoding="utf-8")
    head = text[: text.index("[anomaly]")]
    (folder / "curated.toml").write_text(head + section, encoding="utf-8")
    return folder


@pytest.mark.parametrize(("days_ago", "alerted"), [(29, True), (31, False)])
def test_the_lookback_edge(tmp_path: Path, days_ago: int, alerted: bool) -> None:
    folder = custom(
        tmp_path, '[anomaly]\nmin_drop_percent = "35"\nmin_samples = 5\nlookback_days = 30\n'
    )
    eng, history, out = engine(folder)
    seed(history, CLEAN, days_ago=days_ago)
    handle(eng, SourcePost("example", "1", T0, raw("Fone JBL Tune 520BT", "149,90", JBL)))
    assert ("abaixo da mediana" in out.getvalue()) is alerted


@pytest.mark.parametrize(("min_samples", "alerted"), [(5, True), (6, False)])
def test_min_samples_comes_from_the_configuration(
    tmp_path: Path, min_samples: int, alerted: bool
) -> None:
    folder = custom(tmp_path, f'[anomaly]\nmin_drop_percent = "35"\nmin_samples = {min_samples}\n')
    eng, history, out = engine(folder)
    seed(history, CLEAN)
    handle(eng, SourcePost("example", "1", T0, raw("Fone JBL Tune 520BT", "149,90", JBL)))
    assert ("abaixo da mediana" in out.getvalue()) is alerted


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
