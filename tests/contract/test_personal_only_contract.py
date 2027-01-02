"""What the Source says about an Offer, in both repositories (ADR 0111, ADR 0118, ADR 0120).

Personal-only Offers in both deduplicators, and the marks stored with the post.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest

from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.adapters.sqlite_migrations import MEMORY, connect, migrate
from uirasu.adapters.sqlite_repository import SqliteDeduplicator, SqliteOfferRepository
from uirasu.domain.money import MARKET_BR
from uirasu.domain.offer import Deduplicator, Offer, OfferNormalizer, RawOffer
from uirasu.domain.routing import AlertKind
from uirasu.ports.offer_repository import OfferRepository, Publication, PublishedAlert

pytestmark = pytest.mark.contract

T0 = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
HOUR = timedelta(hours=1)
Dedup = Deduplicator | SqliteDeduplicator


def offer(
    minutes: float = 0,
    *,
    marked: bool = False,
    price: str = "299,90",
    asin: str = "B0EXAMPLE1",
    source: str = "example",
    reason: str | None = None,
    comparable: bool = False,
    item_unknown: bool = False,
) -> Offer:
    return OfferNormalizer(MARKET_BR).normalize(
        RawOffer(
            title="SSD Kingston NV2 1TB",
            price=price,
            source=source,
            observed_at=T0 + timedelta(minutes=minutes),
            url=f"https://www.amazon.com.br/dp/{asin}",
            personal_only=marked,
            personal_only_reason=reason,
            price_comparable=comparable,
            price_item_unknown=item_unknown,
        )
    )


def _sqlite_dedup() -> SqliteDeduplicator:
    connection = connect(MEMORY)
    migrate(connection)
    return SqliteDeduplicator(connection, window=HOUR)


def _sqlite_offers() -> SqliteOfferRepository:
    connection = connect(MEMORY)
    migrate(connection)
    return SqliteOfferRepository(connection)


@pytest.fixture(params=[lambda: Deduplicator(HOUR), _sqlite_dedup], ids=["memory", "sqlite"])
def dedup(request: pytest.FixtureRequest) -> Dedup:
    make: Callable[[], Dedup] = request.param
    return make()


@pytest.fixture(params=[InMemoryOfferRepository, _sqlite_offers], ids=["memory", "sqlite"])
def offers(request: pytest.FixtureRequest) -> OfferRepository:
    make: Callable[[], OfferRepository] = request.param
    return make()


def test_a_marked_offer_does_not_use_up_the_public_window(dedup: Dedup) -> None:
    assert dedup.admit(offer(0, marked=True))
    assert dedup.admit(offer(10))
    assert not dedup.admit(offer(20))


def test_a_marked_offer_after_a_public_one_is_an_ordinary_duplicate(dedup: Dedup) -> None:
    assert dedup.admit(offer(0))
    assert not dedup.admit(offer(10, marked=True))
    assert dedup.admit(offer(60, marked=True))  # the window has passed


def test_a_second_marked_offer_is_a_duplicate_of_the_first(dedup: Dedup) -> None:
    assert dedup.admit(offer(0, marked=True))
    assert not dedup.admit(offer(10, marked=True))
    assert dedup.admit(offer(50))
    # The first marked one is out of the window by now, the public one is not.
    assert not dedup.admit(offer(70, marked=True))
    assert dedup.admit(offer(110, marked=True))


def test_only_the_same_product_at_the_same_price_has_a_personal_only_twin(dedup: Dedup) -> None:
    assert not dedup.has_personal_only_twin(offer(0))
    dedup.admit(offer(0))
    assert not dedup.has_personal_only_twin(offer(1))
    dedup.admit(offer(0, marked=True, asin="B0EXAMPLE2"))
    assert dedup.has_personal_only_twin(offer(1, asin="B0EXAMPLE2"))
    assert not dedup.has_personal_only_twin(offer(1, asin="B0EXAMPLE2", price="289,90"))
    assert not dedup.has_personal_only_twin(offer(60, asin="B0EXAMPLE2"))


def test_prune_forgets_marked_admissions_too(dedup: Dedup) -> None:
    dedup.admit(offer(0, marked=True))
    dedup.admit(offer(0))
    assert len(dedup) == 2
    assert dedup.prune(T0 + HOUR) == 2
    assert not dedup.has_personal_only_twin(offer(1))


def test_the_mark_is_stored_with_the_post(offers: OfferRepository) -> None:
    offers.save("example", "1", T0, offer(marked=True))
    offers.save("example", "2", T0, offer())
    marked, public = offers.get("example", "1"), offers.get("example", "2")
    assert marked is not None
    assert public is not None
    assert marked.offer.personal_only is True
    assert public.offer.personal_only is False
    assert marked.offer.personal_only_reason is None


def test_the_reason_is_stored_with_the_post(offers: OfferRepository) -> None:
    offers.save("example", "1", T0, offer(marked=True, reason="preço no título"))
    stored = offers.get("example", "1")
    assert stored is not None
    assert stored.offer.personal_only_reason == "preço no título"


def test_a_comparable_price_is_stored_with_the_post(offers: OfferRepository) -> None:
    offers.save("example", "1", T0, offer(comparable=True))
    offers.save("example", "2", T0, offer())
    clear, unknown = offers.get("example", "1"), offers.get("example", "2")
    assert clear is not None
    assert unknown is not None
    assert (clear.offer, unknown.offer) == (offer(comparable=True), offer())
    assert (clear.offer.price_comparable, unknown.offer.price_comparable) == (True, False)


def test_a_record_written_before_the_field_is_not_comparable() -> None:
    connection = connect(MEMORY)
    migrate(connection)
    offers = SqliteOfferRepository(connection)
    offers.save("example", "1", T0, offer(comparable=True))
    ((text,),) = connection.execute("SELECT offer FROM offer_posts").fetchall()
    data = json.loads(text)
    assert data.pop("price_comparable") is True
    connection.execute("UPDATE offer_posts SET offer = ?", (json.dumps(data),))
    stored = offers.get("example", "1")
    assert stored is not None
    assert stored.offer == offer()


def test_an_unknown_item_is_stored_with_the_post(offers: OfferRepository) -> None:
    offers.save("example", "1", T0, offer(item_unknown=True))
    offers.save("example", "2", T0, offer())
    listed, single = offers.get("example", "1"), offers.get("example", "2")
    assert listed is not None
    assert single is not None
    assert (listed.offer, single.offer) == (offer(item_unknown=True), offer())
    assert (listed.offer.price_item_unknown, single.offer.price_item_unknown) == (True, False)


def test_a_record_written_before_the_field_has_a_known_item() -> None:
    connection = connect(MEMORY)
    migrate(connection)
    offers = SqliteOfferRepository(connection)
    offers.save("example", "1", T0, offer(item_unknown=True))
    ((text,),) = connection.execute("SELECT offer FROM offer_posts").fetchall()
    data = json.loads(text)
    assert data.pop("price_item_unknown") is True
    connection.execute("UPDATE offer_posts SET offer = ?", (json.dumps(data),))
    stored = offers.get("example", "1")
    assert stored is not None
    assert stored.offer == offer()


def test_a_field_of_a_later_version_is_ignored() -> None:
    """Going back to an older version reads what a newer one wrote (ADR 0120)."""
    connection = connect(MEMORY)
    migrate(connection)
    offers = SqliteOfferRepository(connection)
    offers.save("example", "1", T0, offer())
    ((text,),) = connection.execute("SELECT offer FROM offer_posts").fetchall()
    later = json.dumps({**json.loads(text), "a_later_mark": True})
    connection.execute("UPDATE offer_posts SET offer = ?", (later,))
    stored = offers.get("example", "1")
    assert stored is not None
    assert stored.offer == offer()


def test_twins_are_the_admitted_marked_posts_of_the_window(offers: OfferRepository) -> None:
    sent = Publication("owner-dm", "msg-1", T0, PublishedAlert(AlertKind.PROMOTION))
    posts = {
        "twin": offer(0, marked=True),
        "public": offer(0),
        "not-admitted": offer(0, marked=True),
        "other-price": offer(0, marked=True, price="289,90"),
        "other-product": offer(0, marked=True, asin="B0EXAMPLE2"),
        "too-old": offer(-60, marked=True),
    }
    for post_id, stored in posts.items():
        offers.save("example", post_id, T0, stored)
        if post_id != "not-admitted":
            offers.mark_admitted("example", post_id)
    offers.add_publication("example", "twin", sent)
    offers.save("example", "posted-long-ago", T0 - HOUR, offer(0, marked=True))
    offers.mark_admitted("example", "posted-long-ago")
    (twin,) = offers.personal_only_twins(offer(0, source="other"), HOUR)
    assert twin.post_id == "twin"
    assert twin.publications == (sent,)


def test_a_message_belongs_to_the_public_post_that_took_it_over(offers: OfferRepository) -> None:
    sent = Publication("owner-dm", "msg-1", T0, PublishedAlert(AlertKind.PROMOTION))
    offers.save("example", "marked", T0, offer(marked=True))
    offers.add_publication("example", "marked", sent)
    # Same Destination and id, sent at another time: a Publisher that numbers from 1 again.
    offers.save("example", "unrelated", T0, offer(asin="B0EXAMPLE2"))
    later = Publication("owner-dm", "msg-1", T0 + HOUR, sent.alert)
    offers.add_publication("example", "unrelated", later)
    assert offers.taken_over_by("example", "marked", sent) is None
    offers.save("other", "good", T0, offer(source="other"))
    offers.add_publication("other", "good", sent)
    assert offers.taken_over_by("example", "marked", sent) == ("other", "good")
    assert offers.taken_over_by("other", "good", sent) is None
