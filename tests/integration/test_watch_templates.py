"""Subscriber watch templates end to end: storage, preview and owner scope (issue #204).

Synthetic owners and offers only; the store is a real WAL file in ``tmp_path``.
"""

from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from threading import Barrier

import pytest

from uirasu.adapters.sqlite_migrations import connect, migrate
from uirasu.adapters.sqlite_subscriber_watches import (
    WATCH_STORE_APPLICATION_ID,
    SqliteSubscriberWatchStore,
    watch_store_migrations,
)
from uirasu.app.subscriber_watches import SubscriberWatches
from uirasu.domain.money import MARKET_BR, MARKET_US, Money
from uirasu.domain.offer import Offer, OfferNormalizer, RawOffer
from uirasu.domain.routing import AlertKind
from uirasu.domain.subscriber_watch import SubscriberWatchMatch
from uirasu.domain.watch import WatchMatch, WatchRule
from uirasu.domain.watch_template import TemplateError, WatchTemplate
from uirasu.formatting.formatter import Formatter, watch_template_values
from uirasu.ports.subscriber_watches import (
    UnknownWatchError,
    WatchRequestReusedError,
    WatchRevisionConflictError,
)

pytestmark = pytest.mark.integration

T0 = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
A = "owner-a"
B = "owner-b"
FIELDS = {"name": "Tênis branco", "required_words": ["nike", "air force"], "max_price": "450"}


def _offer(title: str = "Tênis Nike Air Force 1", *, store: str | None = "amazon") -> Offer:
    raw = RawOffer(
        title=title,
        price="369,00",
        source="example",
        observed_at=T0,
        url="https://www.amazon.com.br/dp/B0EXAMPLE1",
        store=store,
    )
    return OfferNormalizer(MARKET_BR).normalize(raw)


class _Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "watches.sqlite3"


@pytest.fixture
def store(db: Path):
    opened = SqliteSubscriberWatchStore(db)
    yield opened
    opened.close()


@pytest.fixture
def service(store) -> SubscriberWatches:
    return SubscriberWatches(store, MARKET_BR, clock=_Clock())


class TestDefaultLine:
    def test_without_a_template_the_line_is_the_file_rule_default(self, service) -> None:
        watch = service.create(A, FIELDS, request_id="r1")
        offer = _offer()
        rule = WatchRule(
            id="legacy",
            name="Tênis branco",
            market=MARKET_BR,
            required_words=("nike", "air force"),
            destinations=("operator-dm",),
            max_price=Money(Decimal(450), "BRL"),
        )
        legacy = Formatter().alert(
            offer, kind=AlertKind.WATCH_MATCH, link="https://e.x", watch=WatchMatch(rule, offer)
        )
        line = service.preview(A, watch.id, offer)
        assert line == "Alerta: Tênis branco (até R$ 450,00)"
        assert line in legacy.details

    def test_default_without_a_ceiling(self, service) -> None:
        fields = {"name": "Console", "required_words": ["nike"]}
        watch = service.create(A, fields, request_id="r1")
        assert service.preview(A, watch.id, _offer()) == "Alerta: Console"


class TestTemplateLifecycle:
    def test_save_preview_restore(self, service, store) -> None:
        watch = service.create(A, FIELDS, request_id="r1")
        text = "🔥 {product} por {price} na {store} (meu teto {ceiling})"
        expected = "🔥 Tênis Nike Air Force 1 por R$ 369,00 na Amazon (meu teto R$ 450,00)"
        # an unsaved preview shows the exact line and changes nothing
        assert service.preview(A, watch.id, _offer(), text=text) == expected
        assert store.get(A, watch.id).template is None

        saved = service.set_template(A, watch.id, text, expected_revision=1, request_id="t1")
        assert saved.template == WatchTemplate(text)
        assert saved.revision == 2
        assert service.preview(A, watch.id, _offer()) == expected

        restored = service.restore_default_template(
            A, watch.id, expected_revision=2, request_id="t2"
        )
        assert restored.template is None
        assert service.preview(A, watch.id, _offer()) == "Alerta: Tênis branco (até R$ 450,00)"

    def test_editing_the_criteria_keeps_the_template(self, service) -> None:
        watch = service.create(A, FIELDS, request_id="r1")
        service.set_template(A, watch.id, "{price}!", expected_revision=1, request_id="t1")
        edited = service.edit(
            A, watch.id, {**FIELDS, "name": "Outro"}, expected_revision=2, request_id="e1"
        )
        assert edited.template == WatchTemplate("{price}!")

    def test_template_survives_a_restart(self, db: Path) -> None:
        first = SqliteSubscriberWatchStore(db)
        service = SubscriberWatches(first, MARKET_BR, clock=_Clock())
        watch = service.create(A, FIELDS, request_id="r1")
        service.set_template(A, watch.id, "{product}\n{price}", expected_revision=1, request_id="t")
        first.close()
        second = SqliteSubscriberWatchStore(db)
        try:
            assert second.get(A, watch.id).template == WatchTemplate("{product}\n{price}")
        finally:
            second.close()

    def test_a_bad_template_is_refused_and_nothing_changes(self, service, store) -> None:
        watch = service.create(A, FIELDS, request_id="r1")
        for text in ("{chat_id}", "{price.__class__}", "{title}", "x" * 281, ""):
            with pytest.raises(TemplateError):
                service.set_template(A, watch.id, text, expected_revision=1, request_id="t1")
            with pytest.raises(TemplateError):
                service.preview(A, watch.id, _offer(), text=text)
        assert store.get(A, watch.id) == watch

    def test_a_template_that_renders_nothing_falls_back_to_the_default(self, service) -> None:
        fields = {"name": "Console", "required_words": ["nike"]}
        watch = service.create(A, fields, request_id="r1")
        line = service.preview(A, watch.id, _offer(store="loja-sem-nome"), text="{store} {ceiling}")
        assert line == "Alerta: Console"


class TestMissingValues:
    def test_unknown_store_and_missing_ceiling(self, service) -> None:
        watch = service.create(A, {"name": "X", "required_words": ["nike"]}, request_id="r1")
        text = "{product} na {store}\nteto: {ceiling}\npor {price}"
        assert service.preview(A, watch.id, _offer(store="loja-sem-nome"), text=text) == (
            "Tênis Nike Air Force 1 na\nteto:\npor R$ 369,00"
        )

    def test_values_come_from_the_offer_and_the_watch(self) -> None:
        values = watch_template_values(_offer(store="loja-sem-nome"), None)
        assert values == {
            "product": "Tênis Nike Air Force 1",
            "price": "R$ 369,00",
            "store": None,
            "ceiling": None,
        }
        with pytest.raises(TypeError, match="Offer"):
            watch_template_values("offer", None)  # type: ignore[arg-type]

    def test_offer_title_is_data(self, service) -> None:
        watch = service.create(A, FIELDS, request_id="r1")
        offer = _offer("Nike Air Force {ceiling} <script>x</script>")
        assert service.preview(A, watch.id, offer, text="{product}") == (
            "Nike Air Force {ceiling} <script>x</script>"
        )


class TestOwnerScopeAndRequests:
    def test_another_owner_cannot_preview_or_change_the_template(self, service, store) -> None:
        watch = service.create(A, FIELDS, request_id="r1")
        with pytest.raises(UnknownWatchError):
            service.preview(B, watch.id, _offer())
        with pytest.raises(UnknownWatchError):
            service.set_template(B, watch.id, "{price}", expected_revision=1, request_id="t1")
        with pytest.raises(UnknownWatchError):
            service.restore_default_template(B, watch.id, expected_revision=1, request_id="t2")
        assert store.get(A, watch.id).template is None

    def test_repeated_and_stale_template_requests(self, service, store) -> None:
        watch = service.create(A, FIELDS, request_id="r1")
        saved = service.set_template(A, watch.id, "{price}", expected_revision=1, request_id="t1")
        assert (
            service.set_template(A, watch.id, "{price}", expected_revision=1, request_id="t1")
            == saved
        )
        with pytest.raises(WatchRequestReusedError):
            service.set_template(A, watch.id, "{store}", expected_revision=1, request_id="t1")
        with pytest.raises(WatchRevisionConflictError):
            service.set_template(A, watch.id, "{store}", expected_revision=1, request_id="t2")
        assert store.get(A, watch.id).template == WatchTemplate("{price}")

    def test_store_type_checks(self, store) -> None:
        watch = store.create(
            A, SubscriberWatches(store, MARKET_BR).draft(FIELDS), request_id="r1", now=T0
        )
        with pytest.raises(TypeError, match="WatchTemplate or None"):
            store.set_template(A, watch.id, "{price}", expected_revision=1, request_id="t1", now=T0)

    def test_formatter_type_checks(self, service) -> None:
        watch = service.create(A, FIELDS, request_id="r1")
        formatter = Formatter()
        with pytest.raises(TypeError, match="SubscriberWatchMatch"):
            formatter.subscriber_watch_line("match")  # type: ignore[arg-type]
        with pytest.raises(TypeError, match="WatchTemplate"):
            formatter.subscriber_watch_line(
                SubscriberWatchMatch(watch, _offer()),
                template="{price}",  # type: ignore[arg-type]
            )


def test_unrenderable_ceiling_is_rejected_before_writing(service) -> None:
    fields = dict(FIELDS, max_price="1e30")
    with pytest.raises(ValueError, match="max_price"):
        service.create(A, fields, request_id="bad")
    assert service.list(A) == ()
    watch = service.create(A, FIELDS, request_id="valid")
    with pytest.raises(ValueError, match="max_price"):
        service.edit(A, watch.id, fields, expected_revision=watch.revision, request_id="edit")
    assert service.get(A, watch.id) == watch


@pytest.mark.parametrize("ceiling", [None, "450"])
def test_preview_rejects_another_market(service, ceiling) -> None:
    watch = service.create(A, dict(FIELDS, max_price=ceiling), request_id="r1")
    sample = replace(_offer(), market=MARKET_US, price=Money(Decimal("20"), "USD"))
    with pytest.raises(ValueError, match="watch market"):
        service.preview(A, watch.id, sample, text="{product}")


def _version_one(db: Path, ceiling: str | None = None) -> None:
    connection = connect(db)
    connection.execute("PRAGMA journal_mode = WAL")
    migrate(connection, watch_store_migrations()[:1])
    connection.execute(
        "INSERT INTO subscriber_watches (id, owner_id, name, market_country, market_currency, "
        "market_locale, required_words, excluded_words, max_price, niches, retailers, status, "
        "revision, created_at, updated_at) VALUES ('w1', ?, 'Legacy', 'BR', 'BRL', 'pt-BR', "
        "'[\"nike\"]', '[]', ?, '[]', '[]', 'active', 1, ?, ?)",
        (A, ceiling, T0.isoformat(), T0.isoformat()),
    )
    assert connection.execute("PRAGMA user_version").fetchone()[0] == 1
    connection.close()


def test_a_store_from_before_templates_upgrades_without_changes(db: Path) -> None:
    _version_one(db)
    store = SqliteSubscriberWatchStore(db)
    try:
        watch = store.get(A, "w1")
        assert watch.template is None
        assert watch.revision == 1
        assert SubscriberWatches(store, MARKET_BR).preview(A, "w1", _offer()) == "Alerta: Legacy"
    finally:
        store.close()
    raw = sqlite3.connect(db)
    try:
        assert raw.execute("PRAGMA user_version").fetchone()[0] == len(watch_store_migrations())
        assert raw.execute("PRAGMA application_id").fetchone()[0] == WATCH_STORE_APPLICATION_ID
    finally:
        raw.close()


def test_legacy_ceiling_remains_editable_and_is_omitted_from_alerts(db: Path) -> None:
    _version_one(db, "1e30")
    store = SqliteSubscriberWatchStore(db)
    try:
        service = SubscriberWatches(store, MARKET_BR, clock=_Clock())
        offer = _offer()
        assert service.preview(A, "w1", offer) == "Alerta: Legacy"
        assert service.preview(A, "w1", offer, text="{product}") == offer.title
        assert service.preview(A, "w1", offer, text="{ceiling}") == "Alerta: Legacy"
        assert service.get(A, "w1").draft.criteria.max_price == Money(Decimal("1e30"), "BRL")
        service.edit(A, "w1", FIELDS, expected_revision=1, request_id="repair")
        assert service.preview(A, "w1", offer, text="{ceiling}") == "R$ 450,00"
    finally:
        store.close()


def test_simultaneous_upgrade_from_version_one(db: Path, monkeypatch) -> None:
    _version_one(db)
    ready = Barrier(2)

    def synchronized_connect(path):
        connection = connect(path)

        def before_statement(sql: str) -> None:
            # Both openers reach their first transaction before either can upgrade.
            if sql.startswith("BEGIN"):
                connection.set_trace_callback(None)
                ready.wait(timeout=5)

        connection.set_trace_callback(before_statement)
        return connection

    monkeypatch.setattr("uirasu.adapters.sqlite_subscriber_watches.connect", synchronized_connect)

    def open_store():
        store = SqliteSubscriberWatchStore(db)
        try:
            return store.get(A, "w1")
        finally:
            store.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(open_store) for _ in range(2)]
        first, second = (future.result() for future in futures)
    assert not ready.broken
    assert first == second
    assert first.revision == 1
    assert first.template is None
