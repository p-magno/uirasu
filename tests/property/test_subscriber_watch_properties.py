"""Property tests for Subscriber Watches (issue #202): same matching as #188, strict owner scope."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from uirasu.adapters.sqlite_subscriber_watches import SqliteSubscriberWatchStore
from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.offer import Offer, OfferNormalizer, RawOffer
from uirasu.domain.subscriber_watch import SubscriberWatch, WatchDraft, WatchStatus
from uirasu.domain.watch import WatchCriteria, WatchRule
from uirasu.ports.subscriber_watches import UnknownWatchError

pytestmark = pytest.mark.property

T0 = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
_NORMALIZER = OfferNormalizer(MARKET_BR)
_WORD = st.sampled_from(["nike", "air", "force", "1", "branco", "infantil", "tenis", "corsair"])
_PRICE = st.decimals(min_value=Decimal("1.00"), max_value=Decimal("900.00"), places=2)


def _offer(words: list[str], price: Decimal) -> Offer:
    return _NORMALIZER.normalize(
        RawOffer(
            title=" ".join(words),
            price=price,
            source="example",
            observed_at=T0,
            url="https://www.amazon.com.br/dp/B0EXAMPLE1",
            store="amazon",
        )
    )


@given(
    title=st.lists(_WORD, min_size=1, max_size=8),
    required=st.lists(_WORD, min_size=1, max_size=3),
    excluded=st.lists(_WORD, max_size=2),
    price=_PRICE,
    cap=st.none() | _PRICE,
)
def test_a_subscriber_watch_matches_exactly_like_a_file_rule(
    title: list[str],
    required: list[str],
    excluded: list[str],
    price: Decimal,
    cap: Decimal | None,
) -> None:
    max_price = None if cap is None else Money(cap, "BRL")
    rule = WatchRule(
        id="rule",
        name="rule",
        market=MARKET_BR,
        required_words=tuple(required),
        excluded_words=tuple(excluded),
        destinations=("operator-dm",),
        max_price=max_price,
    )
    criteria = WatchCriteria(
        market=MARKET_BR,
        required_words=tuple(required),
        excluded_words=tuple(excluded),
        max_price=max_price,
    )
    active = SubscriberWatch(
        id="w",
        owner="owner-a",
        draft=WatchDraft("watch", criteria),
        status=WatchStatus.ACTIVE,
        revision=1,
        created_at=T0,
        updated_at=T0,
    )
    offer = _offer(title, price)
    assert active.matches(offer) is rule.matches(offer)
    paused = SubscriberWatch(
        id="w",
        owner="owner-a",
        draft=active.draft,
        status=WatchStatus.PAUSED,
        revision=1,
        created_at=T0,
        updated_at=T0,
    )
    assert paused.matches(offer) is False


_OWNERS = ("owner-a", "owner-b", "owner-c")


@settings(max_examples=40, deadline=None)
@given(
    steps=st.lists(
        st.tuples(st.sampled_from(_OWNERS), st.sampled_from(("create", "pause", "delete"))),
        min_size=1,
        max_size=25,
    )
)
def test_no_sequence_of_requests_crosses_accounts(steps: list[tuple[str, str]]) -> None:
    store = SqliteSubscriberWatchStore(":memory:")
    draft = WatchDraft.from_fields({"name": "x", "required_words": ["nike"]}, MARKET_BR)
    owned: dict[str, set[str]] = {owner: set() for owner in _OWNERS}
    try:
        for number, (owner, action) in enumerate(steps):
            others = [w for o, ids in owned.items() if o != owner for w in ids]
            if action == "create":
                owned[owner].add(store.create(owner, draft, request_id=f"r{number}", now=T0).id)
            elif others:
                target = others[number % len(others)]
                if action == "pause":
                    with pytest.raises(UnknownWatchError):
                        store.pause(owner, target, now=T0, expected_revision=1)
                else:
                    assert store.delete(owner, target, expected_revision=1) is False
            for each in _OWNERS:
                assert {w.id for w in store.list(each)} == owned[each]
                assert all(w.owner == each for w in store.list(each))
        assert all(w.status is WatchStatus.ACTIVE for w in store.active_watches())
    finally:
        store.close()


@given(price=_PRICE, cap=_PRICE, excluded=st.booleans(), paused=st.booleans(), black=st.booleans())
def test_family_applies_shared_constraints_to_either_color(price, cap, excluded, paused, black):
    criteria = WatchCriteria(MARKET_BR, ("runner", "white"), ("case",), Money(cap, "BRL"))
    watch = SubscriberWatch(
        "w",
        "owner-a",
        WatchDraft("runner", criteria, (("runner", "black"),)),
        WatchStatus.PAUSED if paused else WatchStatus.ACTIVE,
        1,
        T0,
        T0,
    )
    words = ["runner", "black" if black else "white"]
    if excluded:
        words.append("case")
    assert watch.matches(_offer(words, price)) is (not paused and not excluded and price <= cap)
