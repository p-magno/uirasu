"""Synthetic campaigns and editable family selections."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from uirasu.app.watch_suggestions import Alias, Publication, refresh, suggest
from uirasu.domain.money import MARKET_BR, MARKET_US, Money
from uirasu.domain.offer import Offer
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.domain.subscriber_watch import WatchDraft
from uirasu.domain.watch_evidence import VariantIdentity

NOW = datetime(2026, 12, 17, tzinfo=UTC)
WHITE, BLACK, RED, BLUE, GREEN = [
    Alias(
        ("runner", color, "42"), VariantIdentity("runner", MARKET_BR, "new", size="42", color=color)
    )
    for color in ("white", "black", "red", "blue", "green")
]
DRAFT = WatchDraft.from_fields(
    {"name": "shoe", "required_words": WHITE.words, "excluded_words": ["case"], "max_price": "75"},
    MARKET_BR,
)


def rows(alias, drops=(), days=14):
    return [
        Publication(
            Offer(
                " ".join(alias.words),
                Money(Decimal(75 - i % 3 if i in drops else 100 + i % 2), "BRL"),
                MARKET_BR,
                ProductKey(ProductKeyKind.NATIVE, "kabum:123456"),
                "synthetic",
                NOW - timedelta(days=i),
            ),
            str(i),
        )
        for i in range(days)
    ]


def preview(data, draft=DRAFT):
    snapshot = refresh(draft.criteria, data, as_of=NOW, checkpoint=1)
    return suggest("alice", draft, 1, list(data), snapshot, as_of=NOW)


def test_window_ranking_and_opt_in():
    data = {
        WHITE: rows(WHITE),
        BLACK: rows(BLACK, range(3)),
        RED: rows(RED, range(1, 4)),
        BLUE: rows(BLUE, range(4)),
        GREEN: rows(GREEN, range(2, 5)),
    }
    result = preview(data)
    assert [o.words for o in result.options] == [BLUE.words, BLACK.words, RED.words]
    option = result.options[1]
    assert (option.common_days, option.promotion_days, option.original_days) == (14, 3, 0)
    assert option.summary.window_days == 45
    assert option.summary.sample_count == 14
    assert option.summary.minimum.amount == 73
    assert option.summary.median.amount == 100
    assert result.accept("alice", DRAFT, 1, choices=()).draft == DRAFT
    assert result.accept("alice", DRAFT, 1, choices=(2, 2)).draft.variants == (BLACK.words,)
    for owner, rev, index in [("bob", 1, 1), ("alice", 2, 1), ("alice", 1, 0), ("alice", 1, 4)]:
        with pytest.raises(ValueError, match=r"preview|suggestion"):
            result.accept(owner, DRAFT, rev, choices=(index,))


@pytest.mark.parametrize(
    "candidate",
    [
        rows(BLACK, range(3), 13),
        rows(BLACK, range(2)),
        rows(BLACK),
        [replace(r, campaign="shared") for r in rows(BLACK, range(3))],
        [
            replace(r, offer=replace(r.offer, title=r.offer.title + " case"))
            for r in rows(BLACK, range(3))
        ],
        [replace(r, exclude_from_baseline=True) for r in rows(BLACK, range(3))],
        rows(BLACK, range(46, 49), 60),
    ],
)
def test_abstains(candidate):
    assert preview({WHITE: rows(WHITE), BLACK: candidate}).reason == "insufficient"


def test_checkpoint_correction_and_fallback():
    aliases = [WHITE, BLACK]
    snapshot = refresh(
        DRAFT.criteria, {WHITE: rows(WHITE), BLACK: rows(BLACK, range(3))}, as_of=NOW, checkpoint=1
    )
    assert refresh(DRAFT.criteria, {}, as_of=NOW, checkpoint=1, previous=snapshot) is snapshot
    corrected = refresh(DRAFT.criteria, {BLACK: []}, as_of=NOW, checkpoint=2, previous=snapshot)
    assert corrected.aggregates[WHITE] is snapshot.aggregates[WHITE]
    assert suggest("alice", DRAFT, 1, aliases, corrected, as_of=NOW).reason == "insufficient"
    assert suggest("alice", DRAFT, 1, aliases, None, as_of=NOW).reason == "unavailable"
    assert (
        suggest("alice", DRAFT, 1, aliases, snapshot, as_of=NOW + timedelta(days=1)).reason
        == "stale"
    )
    for variant in [
        replace(WHITE.variant, color=None),
        replace(WHITE.variant, family="runner pro"),
    ]:
        assert (
            suggest(
                "alice", DRAFT, 1, [*aliases, Alias(WHITE.words, variant)], snapshot, as_of=NOW
            ).reason
            == "clarify"
        )


def test_reposts_and_campaign_returns():
    repeated = rows(BLACK, range(3))
    repeated[:3] = [
        replace(row, offer=replace(row.offer, price=repeated[0].offer.price))
        for row in repeated[:3]
    ]
    assert not preview({WHITE: rows(WHITE), BLACK: repeated}).options
    regular = rows(WHITE)
    future = replace(
        regular[0], offer=replace(regular[0].offer, observed_at=NOW + timedelta(days=1))
    )
    assert preview({WHITE: [*regular, future], BLACK: rows(BLACK, range(3))}).options
    assert not preview({WHITE: rows(WHITE, range(3)), BLACK: rows(BLACK, range(3))}).options
    assert not preview(
        {WHITE: regular, BLACK: rows(BLACK, range(3))},
        replace(DRAFT, criteria=replace(DRAFT.criteria, max_price=Money(Decimal(72), "BRL"))),
    ).options


def test_a_campaign_seen_at_full_price_still_counts_when_it_drops():
    black = rows(BLACK, range(3))
    # Days 3-5 are regular prices of the campaigns that drop on days 0-2.
    black[3:6] = [replace(row, campaign=str(i)) for i, row in enumerate(black[3:6])]
    assert [o.words for o in preview({WHITE: rows(WHITE), BLACK: black}).options] == [BLACK.words]


def test_refresh_requires_complete_rollover():
    data = {WHITE: rows(WHITE)}
    snapshot = refresh(DRAFT.criteria, data, as_of=NOW, checkpoint=1)
    for when, checkpoint in [(NOW, 0), (NOW + timedelta(days=1), 2)]:
        with pytest.raises(ValueError, match=r"checkpoint|incomplete"):
            refresh(DRAFT.criteria, {}, as_of=when, checkpoint=checkpoint, previous=snapshot)
    newer = refresh(
        DRAFT.criteria, data, as_of=NOW + timedelta(days=1), checkpoint=2, previous=snapshot
    )
    assert newer.checkpoint == 2
    with pytest.raises(ValueError, match="campaign"):
        replace(data[WHITE][0], campaign="").observation(WHITE.variant)


def test_unknown_aliases_and_invalid_alternatives():
    for color in (None, "--", "red"):
        alias = replace(WHITE, variant=replace(WHITE.variant, color=color))
        foreign = replace(WHITE, variant=replace(WHITE.variant, market=MARKET_US))
        assert suggest("alice", DRAFT, 1, [alias, foreign], None, as_of=NOW).reason == "clarify"
    for variants in ((BLACK.words,) * 4, ("black",)):
        with pytest.raises(ValueError, match="variant"):
            replace(DRAFT, variants=variants)


def test_reference_before_window_and_common_days_only():
    # The first three in-window prices need earlier samples outside the display.
    recent = rows(BLACK, (11, 12, 13))
    history = rows(BLACK, days=55)[50:]
    assert not preview({WHITE: rows(WHITE), BLACK: recent}).options
    option = preview({WHITE: rows(WHITE), BLACK: recent + history}).options[0]
    assert option.summary.sample_count == 14
    assert option.promotion_days == 3
    assert not preview({WHITE: rows(WHITE), BLACK: rows(BLACK, (14, 15, 16), days=25)}).options


def test_unverified_price_changes_and_alias_scope():
    # Coverage and different prices alone do not establish a qualifying drop.
    unlimited = replace(DRAFT, criteria=replace(DRAFT.criteria, max_price=None))
    assert not preview({WHITE: rows(WHITE), BLACK: rows(BLACK)}, unlimited).options
    for alias in (
        replace(BLACK, variant=replace(BLACK.variant, edition="pro")),
        replace(BLACK, words=("runner", "black")),
    ):
        assert not preview({WHITE: rows(WHITE), alias: rows(alias, range(3))}).options
