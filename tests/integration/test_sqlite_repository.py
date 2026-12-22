"""SQLite migrations and adapters (issue #31, ADR 0014)."""

from __future__ import annotations

import importlib.util
import sqlite3
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import ModuleType

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from uirasu.adapters.sqlite_migrations import (
    Migration,
    MigrationError,
    bundled_migrations,
    connect,
    load_migrations,
    migrate,
)
from uirasu.adapters.sqlite_repository import (
    SqliteDeduplicator,
    SqliteOfferRepository,
    SqlitePriceHistoryRepository,
    _offer_json,
)
from uirasu.domain.money import MARKET_BR, MARKET_US, Money
from uirasu.domain.offer import Deduplicator, Offer, OfferNormalizer, RawOffer
from uirasu.domain.routing import AlertKind
from uirasu.ports.offer_repository import Publication, PublishedAlert
from uirasu.ports.price_history import PriceObservation

pytestmark = pytest.mark.integration
TESTS = Path(__file__).resolve().parents[1]
T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


history_contract = _load("history_contract", TESTS / "contract" / "test_price_history_port.py")
ports_contract = _load("ports_contract_sqlite", TESTS / "contract" / "test_ports.py")


def database() -> sqlite3.Connection:
    connection = connect(":memory:")
    migrate(connection)
    return connection


def offer(title: str = "SSD Kingston NV2 1TB", price: str = "299,90", minutes: int = 0) -> Offer:
    return OfferNormalizer(MARKET_BR).normalize(
        RawOffer(
            title=title,
            price=price,
            source="example",
            observed_at=T0 + timedelta(minutes=minutes),
            url="https://www.amazon.com.br/dp/B0BBWH1R8H?tag=x-20",
            store="amazon",
            coupon="NV2OFF",
            payment_terms="10x sem juros",
        )
    )


class TestMigrations:
    def test_a_fresh_database_reaches_the_last_version_once(self) -> None:
        connection = connect(":memory:")
        assert migrate(connection) == len(bundled_migrations()) == 5
        assert migrate(connection) == 5  # nothing left to apply
        tables = {
            r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert {
            "discovered_products",
            "price_observations",
            "offer_posts",
            "publications",
        } <= tables

    def test_an_older_database_is_upgraded_and_keeps_its_data(self) -> None:
        first = Migration(1, "0001_a.sql", "CREATE TABLE a (x INTEGER);")
        second = Migration(
            2, "0002_b.sql", "-- adds b\nCREATE TABLE b (y INTEGER);\nINSERT INTO b VALUES (7);"
        )
        connection = connect(":memory:")
        assert migrate(connection, [first]) == 1
        connection.execute("INSERT INTO a VALUES (1)")
        assert migrate(connection, [first, second]) == 2
        assert connection.execute("SELECT x FROM a").fetchall() == [(1,)]
        assert connection.execute("SELECT y FROM b").fetchall() == [(7,)]

    def test_a_version_1_database_with_posts_upgrades_to_post_state(self) -> None:
        # #118: migration 0002 adds the seller, the comments, and the alerts without losing rows.
        connection = connect(":memory:")
        assert migrate(connection, bundled_migrations()[:1]) == 1
        connection.execute(
            "INSERT INTO offer_posts (source, post_id, posted_at, offer, admitted) "
            "VALUES (?, ?, ?, ?, 1)",
            ("example", "1", T0.isoformat(timespec="microseconds"), _offer_json(offer())),
        )
        connection.execute(
            "INSERT INTO publications (source, post_id, destination_id, publication_id, "
            "published_at) VALUES ('example', '1', 'public-hardware', 'msg-1', ?)",
            (T0.isoformat(timespec="microseconds"),),
        )
        assert migrate(connection) == 5
        stored = SqliteOfferRepository(connection).get("example", "1")
        assert stored is not None
        assert (stored.offer, stored.admitted, stored.seller, stored.comments) == (
            offer(),
            True,
            None,
            (),
        )
        assert stored.publications == (Publication("public-hardware", "msg-1", T0),)
        assert stored.publications[0].alert is None

    def test_version_2_upgrades_to_3_and_persists_watch_rule_id(self) -> None:
        connection = connect(":memory:")
        assert migrate(connection, bundled_migrations()[:2]) == 2
        assert migrate(connection) == 5
        repo = SqliteOfferRepository(connection)
        item = offer(title="Tênis Nike Air Force 1", price="369,00")
        assert repo.save("example", "watch-1", T0, item) is True
        pub = Publication(
            "roberto-dm",
            "dm:42",
            T0,
            PublishedAlert(AlertKind.WATCH_MATCH, watch_rule_id="air-force-1"),
        )
        assert repo.add_publication("example", "watch-1", pub) is True
        stored = repo.get("example", "watch-1")
        assert stored is not None
        assert stored.publications == (pub,)

    def test_a_failing_migration_leaves_schema_and_version_unchanged(self) -> None:
        good = Migration(1, "0001_a.sql", "CREATE TABLE a (x INTEGER);")
        bad = Migration(
            2, "0002_b.sql", "CREATE TABLE b (y INTEGER);\nINSERT INTO missing VALUES (1);"
        )
        connection = connect(":memory:")
        migrate(connection, [good])
        with pytest.raises(MigrationError, match=r"0002_b\.sql failed"):
            migrate(connection, [good, bad])
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 1
        tables = {
            r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert tables == {"a"}  # table b was rolled back with the version

    @pytest.mark.parametrize(
        "migrations",
        [
            [Migration(2, "0002_b.sql", "SELECT 1;")],
            [Migration(1, "0001_a.sql", "SELECT 1;"), Migration(3, "0003_c.sql", "SELECT 1;")],
        ],
    )
    def test_numbering_must_have_no_gaps(self, migrations: list[Migration]) -> None:
        with pytest.raises(MigrationError, match="numbered"):
            migrate(connect(":memory:"), migrations)

    def test_a_newer_database_is_refused(self) -> None:
        connection = connect(":memory:")
        connection.execute("PRAGMA user_version = 9")
        with pytest.raises(MigrationError, match="newer"):
            migrate(connection)

    def test_the_connection_must_be_in_autocommit(self) -> None:
        with pytest.raises(MigrationError, match="autocommit"):
            migrate(sqlite3.connect(":memory:"))

    def test_only_numbered_sql_files_are_migrations(self, tmp_path: Path) -> None:
        (tmp_path / "0001_first.sql").write_text("CREATE TABLE a (x INTEGER);", encoding="utf-8")
        (tmp_path / "README.md").write_text("notes", encoding="utf-8")
        (tmp_path / "1_bad_name.sql").write_text("SELECT 1;", encoding="utf-8")
        assert [m.name for m in load_migrations(tmp_path)] == ["0001_first.sql"]

    def test_an_incomplete_statement_opens_no_transaction(self) -> None:
        broken = Migration(1, "0001_a.sql", "CREATE TABLE a (x INTEGER); SELECT 1 FROM")
        connection = connect(":memory:")
        with pytest.raises(MigrationError, match="incomplete"):
            migrate(connection, [broken])
        assert not connection.in_transaction
        assert migrate(connection, [Migration(1, "0001_a.sql", "CREATE TABLE a (x);")]) == 1

    def test_an_interruption_rolls_the_migration_back(self) -> None:
        class Interrupting:
            """Delegates to a real connection and is interrupted while the file runs."""

            def __init__(self) -> None:
                self.real = connect(":memory:")
                self.isolation_level = None

            def execute(self, sql: str, *args: object) -> sqlite3.Cursor:
                if sql.startswith("INSERT"):
                    raise KeyboardInterrupt
                return self.real.execute(sql, *args)

        db = Interrupting()
        migration = Migration(1, "0001_a.sql", "CREATE TABLE a (x);\nINSERT INTO a VALUES (1);")
        with pytest.raises(KeyboardInterrupt):
            migrate(db, [migration])  # type: ignore[arg-type]
        assert not db.real.in_transaction
        assert db.real.execute("PRAGMA user_version").fetchone()[0] == 0
        assert db.real.execute("SELECT name FROM sqlite_master").fetchall() == []


def test_price_history_honours_the_contract() -> None:
    history_contract.check_price_history_contract(lambda: SqlitePriceHistoryRepository(database()))


def test_offer_repository_honours_the_contract() -> None:
    ports_contract.check_offer_repository_contract(lambda: SqliteOfferRepository(database()))


class TestPriceHistorySql:
    def test_bugs_and_other_currencies_never_reach_the_baseline(self) -> None:
        repository = SqlitePriceHistoryRepository(database())
        product = offer().product_key
        repository.upsert_product(product, "SSD", MARKET_BR, T0)
        brl = Money(Decimal("299.90"), "BRL")
        repository.record(PriceObservation(product, brl, T0, "a"))
        repository.record(PriceObservation(product, Money(Decimal("9.90"), "BRL"), T0, "b", True))
        repository.record(PriceObservation(product, Money(Decimal("59.90"), "USD"), T0, "c"))
        clean = repository.clean_observations(product, "BRL")
        assert [o.price for o in clean] == [brl]
        assert [o.price.currency for o in repository.clean_observations(product, "USD")] == ["USD"]

    def test_the_same_price_written_differently_is_one_observation(self) -> None:
        repository = SqlitePriceHistoryRepository(database())
        product = offer().product_key
        repository.upsert_product(product, "SSD", MARKET_BR, T0)
        assert repository.record(PriceObservation(product, Money(Decimal("10.0"), "BRL"), T0, "a"))
        assert not repository.record(
            PriceObservation(product, Money(Decimal("10.00"), "BRL"), T0, "a")
        )
        (kept,) = repository.clean_observations(product, "BRL")
        assert kept.price.amount == Decimal("10.0")  # the exact text written first

    def test_an_older_sighting_keeps_the_newest_title_and_market(self) -> None:
        repository = SqlitePriceHistoryRepository(database())
        product = offer().product_key
        repository.upsert_product(product, "New title", MARKET_BR, T0 + timedelta(days=1))
        stored = repository.upsert_product(product, "Old title", MARKET_US, T0)
        assert (stored.title, stored.market, stored.first_seen) == ("New title", MARKET_BR, T0)

    def test_record_checks_its_argument(self) -> None:
        with pytest.raises(TypeError, match="PriceObservation"):
            SqlitePriceHistoryRepository(database()).record("299.90")  # type: ignore[arg-type]

    def test_get_product_checks_its_argument(self) -> None:
        with pytest.raises(TypeError, match="ProductKey"):
            SqlitePriceHistoryRepository(database()).get_product("amazon:B0")  # type: ignore[arg-type]


class TestOffers:
    def test_an_offer_round_trips_exactly(self) -> None:
        repository = SqliteOfferRepository(database())
        original = offer()
        repository.save("example", "1", T0, original)
        stored = repository.get("example", "1")
        assert stored is not None
        assert stored.offer == original

    def test_an_offer_without_optional_fields_round_trips(self) -> None:
        bare = OfferNormalizer(MARKET_BR).normalize(
            RawOffer(title="Mouse Logitech G203", price="99,90", source="example", observed_at=T0)
        )
        repository = SqliteOfferRepository(database())
        repository.save("example", "2", T0, bare)
        stored = repository.get("example", "2")
        assert stored is not None
        assert stored.offer == bare

    def test_argument_checks(self) -> None:
        repository = SqliteOfferRepository(database())
        with pytest.raises(ValueError, match="Offer"):
            repository.save("example", "1", T0, "offer")  # type: ignore[arg-type]
        repository.save("example", "1", T0, offer())
        with pytest.raises(ValueError, match="Publication"):
            repository.add_publication("example", "1", "msg-1")  # type: ignore[arg-type]


def test_everything_survives_closing_and_reopening_the_file(tmp_path: Path) -> None:
    path = str(tmp_path / "uirasu.db")
    connection = connect(path)
    migrate(connection)
    history = SqlitePriceHistoryRepository(connection)
    product = offer().product_key
    history.upsert_product(product, "SSD", MARKET_BR, T0)
    history.record(PriceObservation(product, Money(Decimal("299.90"), "BRL"), T0, "example"))
    offers = SqliteOfferRepository(connection)
    offers.save("example", "1", T0, offer())
    offers.add_publication("example", "1", Publication("public-hw", "msg-1", T0))
    dedup = SqliteDeduplicator(connection, window=timedelta(hours=6))
    dedup.admit(offer())
    connection.close()

    again = connect(path)
    assert migrate(again) == len(bundled_migrations())
    assert SqlitePriceHistoryRepository(again).get_product(product) is not None
    assert len(SqlitePriceHistoryRepository(again).clean_observations(product, "BRL")) == 1
    stored = SqliteOfferRepository(again).get("example", "1")
    assert stored is not None
    assert stored.destination_ids == frozenset({"public-hw"})
    assert SqliteDeduplicator(again, window=timedelta(hours=6)).is_duplicate(offer(minutes=30))


class TestDeduplicator:
    def test_window_and_prune(self) -> None:
        dedup = SqliteDeduplicator(database(), window=timedelta(hours=1))
        assert dedup.admit(offer())
        assert not dedup.admit(offer(minutes=59))
        assert dedup.admit(offer(minutes=60))  # the window has passed
        assert dedup.admit(offer(price="289,90", minutes=61))  # another price is another key
        assert len(dedup) == 2
        assert dedup.prune(T0 + timedelta(hours=3)) == 2
        assert len(dedup) == 0

    @pytest.mark.parametrize("window", [timedelta(0), 60])
    def test_invalid_window(self, window: object) -> None:
        with pytest.raises(ValueError, match="window"):
            SqliteDeduplicator(database(), window=window)  # type: ignore[arg-type]

    def test_argument_checks(self) -> None:
        dedup = SqliteDeduplicator(database(), window=timedelta(hours=1))
        with pytest.raises(TypeError, match="Offer"):
            dedup.admit("offer")  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="now"):
            dedup.prune(datetime(2026, 12, 1))


# A module function, not a method: mutmut runs the suite several times in one process, and
# Hypothesis refuses a method that comes back bound to another instance (differing executors).
@settings(max_examples=60, deadline=None)
@given(
    st.lists(
        st.tuples(
            st.sampled_from(["SSD A", "SSD B"]),
            st.sampled_from(["10,00", "12,00"]),
            st.integers(-120, 600),
        ),
        max_size=25,
    )
)
def test_it_decides_exactly_like_the_domain_deduplicator(
    sightings: list[tuple[str, str, int]],
) -> None:
    domain = Deduplicator(window=timedelta(hours=1))
    sqlite = SqliteDeduplicator(database(), window=timedelta(hours=1))
    for title, price, minutes in sightings:
        candidate = offer(title=title, price=price, minutes=minutes)
        assert sqlite.admit(candidate) == domain.admit(candidate)


class TestConnect:
    def test_a_strange_file_name_is_only_a_name(self, tmp_path: Path) -> None:
        odd = tmp_path / "state?mode=ro&cache=shared#x.db"
        connection = connect(odd)
        migrate(connection)
        connection.execute(
            "INSERT INTO offer_posts (source, post_id, posted_at, offer) "
            "VALUES ('s', 'p', 't', '{}')"
        )
        assert odd.exists()  # the whole text was the file name, not options

    def test_a_folder_or_a_missing_folder_is_refused(self, tmp_path: Path) -> None:
        with pytest.raises(MigrationError, match="folder"):
            connect(tmp_path)
        with pytest.raises(MigrationError, match="does not exist"):
            connect(tmp_path / "missing" / "uirasu.db")
