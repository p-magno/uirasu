"""Unit tests for the subscriber watch workflow and the fail-safe matcher (issue #202)."""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from uirasu.adapters.sqlite_subscriber_watches import SqliteSubscriberWatchStore
from uirasu.app.subscriber_watches import SubscriberWatches, SubscriberWatchMatcher
from uirasu.app.watch_suggestions import Selection
from uirasu.domain.money import MARKET_BR
from uirasu.domain.offer import Offer, OfferNormalizer, RawOffer
from uirasu.domain.subscriber_watch import SubscriberWatch, WatchStatus
from uirasu.ports.subscriber_watches import (
    FamilyLimitError,
    UnknownWatchError,
    WatchStoreBusyError,
    WatchStoreError,
)

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
FIELDS = {"name": "Sneaker", "required_words": ["nike", "air force"], "max_price": "450"}


def _offer(title: str = "Tênis Nike Air Force 1") -> Offer:
    raw = RawOffer(
        title=title,
        price="369,00",
        source="example",
        observed_at=T0,
        url="https://www.amazon.com.br/dp/B0EXAMPLE1",
        store="amazon",
    )
    return OfferNormalizer(MARKET_BR).normalize(raw)


@pytest.fixture
def store():
    opened = SqliteSubscriberWatchStore(":memory:")
    yield opened
    opened.close()


class _Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


class TestSubscriberWatches:
    def test_free_slots_are_owner_scoped_and_released_on_delete(self, store) -> None:
        service = SubscriberWatches(store, MARKET_BR)
        draft = service.draft(FIELDS)
        selected = Selection("owner-a", draft, replace(draft, variants=(("nike", "white"),)))
        first = service.create("owner-a", FIELDS, request_id="one", selection=selected)
        for word in ("phone", "camera"):
            service.create("owner-a", {**FIELDS, "required_words": [word]}, request_id=word)
        assert service.create("owner-a", FIELDS, request_id="one", selection=selected) == first
        paused = service.pause("owner-a", first.id, expected_revision=1)
        with pytest.raises(FamilyLimitError):
            service.create("owner-a", FIELDS, request_id="four")
        service.create("owner-b", FIELDS, request_id="four")
        assert service.delete("owner-a", first.id, expected_revision=paused.revision)
        service.create("owner-a", FIELDS, request_id="four")
        assert len(service.list("owner-a")) == 3

    def test_every_operation_goes_through_the_owner_scope(self, store) -> None:
        clock = _Clock()
        service = SubscriberWatches(store, MARKET_BR, clock=clock)
        created = service.create("owner-a", FIELDS, request_id="r1")
        assert created.created_at == T0 + timedelta(seconds=1)
        assert service.list("owner-a") == (created,)
        assert service.get("owner-a", created.id) == created
        edited = service.edit(
            "owner-a",
            created.id,
            {**FIELDS, "name": "Sneaker 42"},
            expected_revision=1,
            request_id="r2",
        )
        assert edited.draft.name == "Sneaker 42"
        assert edited.updated_at == T0 + timedelta(seconds=2)
        assert service.pause("owner-a", created.id, expected_revision=2).status is (
            WatchStatus.PAUSED
        )
        assert (
            service.resume("owner-a", created.id, expected_revision=3).status is WatchStatus.ACTIVE
        )
        with pytest.raises(UnknownWatchError):
            service.get("owner-b", created.id)
        assert service.delete("owner-b", created.id, expected_revision=4) is False
        assert service.delete("owner-a", created.id, expected_revision=4) is True

    def test_default_clock_is_timezone_aware(self, store) -> None:
        created = SubscriberWatches(store, MARKET_BR).create("owner-a", FIELDS, request_id="r1")
        assert created.created_at.utcoffset() == timedelta(0)

    def test_draft_uses_the_service_market(self, store) -> None:
        draft = SubscriberWatches(store, MARKET_BR).draft(FIELDS)
        assert draft.criteria.market == MARKET_BR
        assert draft.criteria.max_price is not None
        assert draft.criteria.max_price.currency == "BRL"


class _FlakyRepository:
    """Answers once, then fails like a locked store."""

    def __init__(self, watches: tuple[SubscriberWatch, ...], error: WatchStoreError) -> None:
        self.watches = watches
        self.error = error
        self.calls = 0

    def active_watches(self) -> tuple[SubscriberWatch, ...]:
        self.calls += 1
        if self.calls > 1:
            raise self.error
        return self.watches


class TestSubscriberWatchMatcher:
    def test_reads_the_store_on_every_offer(self, store) -> None:
        matcher = SubscriberWatchMatcher(store)
        assert matcher.matches(_offer()) == ()
        draft = SubscriberWatches(store, MARKET_BR).draft(FIELDS)
        store.create("owner-a", draft, request_id="r", now=T0)
        assert [m.recipient for m in matcher.matches(_offer())] == ["owner-a"]

    def test_a_store_error_keeps_the_last_watches_and_never_raises(
        self, store, caplog: pytest.LogCaptureFixture
    ) -> None:
        watch = store.create(
            "owner-a", SubscriberWatches(store, MARKET_BR).draft(FIELDS), request_id="r", now=T0
        )
        flaky = _FlakyRepository((watch,), WatchStoreBusyError("locked"))
        matcher = SubscriberWatchMatcher(flaky)  # type: ignore[arg-type]
        assert len(matcher.matches(_offer())) == 1
        with caplog.at_level(logging.WARNING, logger="uirasu.watches"):
            assert len(matcher.matches(_offer())) == 1
        assert matcher.failures == 1
        assert "using the last watches read" in caplog.text
        assert "locked" not in caplog.text  # only the error type is logged

    def test_an_unexpected_error_is_not_swallowed(self) -> None:
        class Broken:
            def active_watches(self) -> tuple[SubscriberWatch, ...]:
                raise RuntimeError("bug")

        with pytest.raises(RuntimeError, match="bug"):
            SubscriberWatchMatcher(Broken()).matches(_offer())  # type: ignore[arg-type]

    def test_store_errors_before_any_read_give_no_matches(self) -> None:
        flaky = _FlakyRepository((), WatchStoreBusyError("locked"))
        flaky.calls = 1
        matcher = SubscriberWatchMatcher(flaky)  # type: ignore[arg-type]
        assert matcher.matches(_offer()) == ()
        assert matcher.failures == 1

    def test_a_broken_store_is_a_store_error_for_the_matcher(self, store) -> None:
        draft = SubscriberWatches(store, MARKET_BR).draft(FIELDS)
        store.create("owner-a", draft, request_id="r", now=T0)
        matcher = SubscriberWatchMatcher(store)
        assert len(matcher.matches(_offer())) == 1
        store._connection.execute("DROP TABLE subscriber_watches")  # simulate a damaged file
        with pytest.raises(WatchStoreError, match="could not be read"):
            store.active_watches()
        assert len(matcher.matches(_offer())) == 1
        assert matcher.failures == 1
