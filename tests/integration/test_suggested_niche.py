"""A Source may suggest a Niche; the engine uses it only when no rule decides (ADR 0098)."""

from __future__ import annotations

import asyncio
import io
import json
import logging
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from uirasu.adapters.sqlite_migrations import connect, migrate
from uirasu.adapters.sqlite_repository import (
    SqliteDeduplicator,
    SqliteOfferRepository,
    SqlitePriceHistoryRepository,
)
from uirasu.adapters.terminal_publisher import TerminalPublisher
from uirasu.app.engine import Engine
from uirasu.config.loader import UirasuConfig, WatchRuleConfig, load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.great_deal import SourceComment
from uirasu.domain.offer import RawOffer
from uirasu.ports.source import NewComments, SourcePost

pytestmark = pytest.mark.integration

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
CONFIG = load_config(DEFAULT_CONFIG)
URL = "https://www.amazon.com.br/dp/B0EXAMPLE9"
UNKNOWN_TITLE = "Gizmo Zeta Azul"  # no rule of the example taxonomy matches it


def post(title: str = UNKNOWN_TITLE, suggested: str | None = "hardware", **extra) -> SourcePost:
    offer = RawOffer(
        title=title,
        price="99,90",
        source="example",
        observed_at=T0,
        url=URL,
        suggested_niche=suggested,
        **extra,
    )
    return SourcePost("example", "1", T0, offer)


def engine(path: Path, publisher: TerminalPublisher, config: UirasuConfig = CONFIG) -> Engine:
    connection = connect(path)
    migrate(connection)
    return Engine(
        config,
        {"terminal": publisher},
        SqliteOfferRepository(connection),
        price_history=SqlitePriceHistoryRepository(connection),
        dedup=SqliteDeduplicator(connection, window=timedelta(hours=6)),
    )


def handle(tmp_path: Path, event: SourcePost, config: UirasuConfig = CONFIG) -> str:
    out = io.StringIO()
    asyncio.run(engine(tmp_path / "db", TerminalPublisher(out), config).handle(event))
    return out.getvalue()


def test_the_suggestion_routes_an_offer_no_rule_matches(tmp_path: Path) -> None:
    assert "-> public-hardware " in handle(tmp_path, post())


def test_without_a_suggestion_the_offer_stays_uncategorized(tmp_path: Path) -> None:
    assert "public-hardware" not in handle(tmp_path, post(suggested=None))


def test_a_matching_rule_beats_the_suggestion(tmp_path: Path) -> None:
    # "SSD" is a hardware keyword: the pets suggestion must not move it.
    assert "-> public-hardware " in handle(tmp_path, post("SSD Example 1TB", suggested="pets"))


def test_an_unknown_suggestion_is_ignored_with_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="uirasu.engine"):
        out = handle(tmp_path, post(suggested="no-such-niche"))
    assert "public-hardware" not in out
    (record,) = [r for r in caplog.records if r.name == "uirasu.engine"]
    assert record.levelno == logging.WARNING
    assert record.suggested_niche == "no-such-niche"
    assert record.source == "example"


def test_an_unused_suggestion_does_not_warn(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="uirasu.engine"):
        handle(tmp_path, post("SSD Example 1TB", suggested="no-such-niche"))
    assert not [r for r in caplog.records if r.name == "uirasu.engine"]


def test_a_watch_rule_of_the_suggested_niche_matches(tmp_path: Path) -> None:
    watch = WatchRuleConfig(
        id="gizmo",
        name="Gizmo",
        market="BR",
        required_words=("gizmo",),
        niches=("hardware",),
        destinations=("personal-resale",),
    )
    config = CONFIG.model_copy(update={"watches": (watch,)})
    assert "[watch_match]" in handle(tmp_path, post(), config)


def test_a_perk_ignores_the_suggestion(tmp_path: Path) -> None:
    title = f"{next(iter(next(iter(CONFIG.perks.values()))))} Gizmo"
    offer = RawOffer(
        title=title,
        price="1,00",
        source="example",
        observed_at=T0,
        url=URL,
        suggested_niche="hardware",
    )
    out = handle(tmp_path, SourcePost("example", "1", T0, offer))
    assert "[perk]" in out
    assert "public-hardware" not in out


def test_the_suggestion_survives_a_restart_for_comments_and_edits(tmp_path: Path) -> None:
    database, out = tmp_path / "db", io.StringIO()
    publisher = TerminalPublisher(out)
    asyncio.run(engine(database, publisher).handle(post()))

    restarted = engine(database, publisher)
    stored = restarted.offers.get("example", "1")
    assert stored is not None
    assert stored.offer.suggested_niche == "hardware"
    out.truncate(0)
    out.seek(0)
    assert asyncio.run(restarted.add_details("example", "1", ("Resumo.",))) == 1
    assert "public-hardware" in out.getvalue()
    assert "#hardware" in out.getvalue()
    comments = tuple(SourceComment(T0 + timedelta(minutes=m), "comprei") for m in (1, 2, 3))
    asyncio.run(restarted.handle(NewComments("example", "1", T0, comments)))
    assert restarted.notes == []


def test_a_record_written_before_the_field_still_loads(tmp_path: Path) -> None:
    database, publisher = tmp_path / "db", TerminalPublisher(io.StringIO())
    asyncio.run(engine(database, publisher).handle(post()))
    with sqlite3.connect(database) as raw_db:
        ((text,),) = raw_db.execute("SELECT offer FROM offer_posts").fetchall()
        data = json.loads(text)
        del data["suggested_niche"]
        raw_db.execute("UPDATE offer_posts SET offer = ?", (json.dumps(data),))
    stored = engine(database, publisher).offers.get("example", "1")
    assert stored is not None
    assert stored.offer.suggested_niche is None
