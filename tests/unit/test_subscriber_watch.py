"""Unit tests for Subscriber Watches in the domain (ADR 0076, issue #202). Synthetic data only."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from uirasu.domain.money import MARKET_BR, MARKET_US, Money
from uirasu.domain.offer import Offer, OfferNormalizer, RawOffer
from uirasu.domain.subscriber_watch import (
    MAX_FILTER_IDS,
    MAX_NAME_LENGTH,
    MAX_PHRASE_LENGTH,
    MAX_PHRASES,
    SubscriberWatch,
    SubscriberWatchMatch,
    WatchDraft,
    WatchStatus,
    WatchTargetError,
    check_owner,
    check_watch_id,
    find_subscriber_watch_matches,
)
from uirasu.domain.watch import WatchCriteria, WatchRule

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)


def _offer(title: str, price: str = "369,00", *, store: str | None = "amazon") -> Offer:
    raw = RawOffer(
        title=title,
        price=price,
        source="example",
        observed_at=T0,
        url="https://www.amazon.com.br/dp/B0EXAMPLE1",
        store=store,
    )
    return OfferNormalizer(MARKET_BR).normalize(raw)


def _fields(**overrides: object) -> dict[str, object]:
    fields: dict[str, object] = {
        "name": "Sneaker size 42",
        "required_words": ["nike", "air force", "1"],
        "excluded_words": ["infantil"],
        "max_price": "450.00",
    }
    fields.update(overrides)
    return fields


def _watch(
    *, owner: str = "owner-a", status: WatchStatus = WatchStatus.ACTIVE, **fields: object
) -> SubscriberWatch:
    return SubscriberWatch(
        id="w1",
        owner=owner,
        draft=WatchDraft.from_fields(_fields(**fields), MARKET_BR),
        status=status,
        revision=1,
        created_at=T0,
        updated_at=T0,
    )


class TestWatchDraftFromFields:
    def test_builds_criteria_in_the_market_currency(self) -> None:
        draft = WatchDraft.from_fields(_fields(niches=["fashion"], retailers=["amazon"]), MARKET_BR)
        assert draft.name == "Sneaker size 42"
        assert draft.criteria.max_price == Money(Decimal("450.00"), "BRL")
        assert draft.criteria.niches == frozenset({"fashion"})
        assert draft.criteria.retailers == frozenset({"amazon"})
        assert draft.criteria.market == MARKET_BR

    def test_optional_fields_default_to_empty(self) -> None:
        draft = WatchDraft.from_fields(
            {"name": "Console", "required_words": ["console"]}, MARKET_US
        )
        assert draft.criteria.excluded_words == ()
        assert draft.criteria.max_price is None
        assert draft.criteria.niches == frozenset()

    @pytest.mark.parametrize(
        "field",
        [
            "destinations",
            "destination",
            "channel",
            "chat_id",
            "group",
            "recipient",
            "recipients",
            "owner",
            "owner_id",
            "user_id",
            "chat",
        ],
    )
    def test_refuses_any_field_that_picks_a_recipient(self, field: str) -> None:
        with pytest.raises(WatchTargetError, match="delivered to its owner only"):
            WatchDraft.from_fields(_fields(**{field: "editorial-general"}), MARKET_BR)

    def test_refuses_unknown_fields_instead_of_dropping_them(self) -> None:
        with pytest.raises(ValueError, match="unknown watch fields: template"):
            WatchDraft.from_fields(_fields(template="{x}"), MARKET_BR)

    def test_target_error_is_a_value_error(self) -> None:
        assert issubclass(WatchTargetError, ValueError)

    @pytest.mark.parametrize("missing", ["name", "required_words"])
    def test_requires_name_and_words(self, missing: str) -> None:
        fields = _fields()
        del fields[missing]
        with pytest.raises(ValueError, match="needs a name and required_words"):
            WatchDraft.from_fields(fields, MARKET_BR)

    @pytest.mark.parametrize("value", ["abc", "NaN", "Infinity", True, 1.5, ["1"], "0", "-3", ""])
    def test_refuses_a_bad_ceiling(self, value: object) -> None:
        with pytest.raises(ValueError, match="max_price"):
            WatchDraft.from_fields(_fields(max_price=value), MARKET_BR)

    def test_accepts_integer_and_decimal_ceilings(self) -> None:
        assert WatchDraft.from_fields(_fields(max_price=300), MARKET_BR).criteria.max_price == (
            Money(Decimal(300), "BRL")
        )
        draft = WatchDraft.from_fields(_fields(max_price=Decimal("12.5")), MARKET_BR)
        assert draft.criteria.max_price == Money(Decimal("12.5"), "BRL")

    @pytest.mark.parametrize("value", ["nike", b"nike", 3, None, [1, 2]])
    def test_word_lists_must_be_lists_of_strings(self, value: object) -> None:
        with pytest.raises(ValueError, match="required_words"):
            WatchDraft.from_fields(_fields(required_words=value), MARKET_BR)

    def test_a_huge_list_is_refused_before_tokenizing(self) -> None:
        with pytest.raises(ValueError, match="too many entries"):
            WatchDraft.from_fields(_fields(excluded_words=["x"] * 1000), MARKET_BR)

    def test_name_must_be_text(self) -> None:
        with pytest.raises(ValueError, match="name"):
            WatchDraft.from_fields(_fields(name=42), MARKET_BR)

    def test_fields_must_be_a_mapping(self) -> None:
        with pytest.raises(ValueError, match="mapping"):
            WatchDraft.from_fields([("name", "x")], MARKET_BR)  # type: ignore[arg-type]


class TestWatchDraftLimits:
    def test_name_limit(self) -> None:
        WatchDraft.from_fields(_fields(name="n" * MAX_NAME_LENGTH), MARKET_BR)
        with pytest.raises(ValueError, match="at most 80"):
            WatchDraft.from_fields(_fields(name="n" * (MAX_NAME_LENGTH + 1)), MARKET_BR)

    @pytest.mark.parametrize("name", ["", "   "])
    def test_blank_name(self, name: str) -> None:
        with pytest.raises(ValueError, match="non-empty"):
            WatchDraft.from_fields(_fields(name=name), MARKET_BR)

    @pytest.mark.parametrize("field", ["required_words", "excluded_words"])
    def test_phrase_count_limit(self, field: str) -> None:
        words = [f"w{i}" for i in range(MAX_PHRASES)]
        WatchDraft.from_fields(_fields(**{field: words}), MARKET_BR)
        with pytest.raises(ValueError, match=f"{field} accepts at most {MAX_PHRASES}"):
            WatchDraft.from_fields(_fields(**{field: [*words, "extra"]}), MARKET_BR)

    def test_phrase_length_limit(self) -> None:
        WatchDraft.from_fields(_fields(required_words=["a" * MAX_PHRASE_LENGTH]), MARKET_BR)
        with pytest.raises(ValueError, match=f"at most {MAX_PHRASE_LENGTH} characters"):
            WatchDraft.from_fields(
                _fields(required_words=["a" * (MAX_PHRASE_LENGTH + 1)]), MARKET_BR
            )

    @pytest.mark.parametrize("field", ["niches", "retailers"])
    def test_filter_count_limit(self, field: str) -> None:
        ids = [f"id{i}" for i in range(MAX_FILTER_IDS)]
        WatchDraft.from_fields(_fields(**{field: ids}), MARKET_BR)
        with pytest.raises(ValueError, match=f"{field} accepts at most {MAX_FILTER_IDS}"):
            WatchDraft.from_fields(_fields(**{field: [*ids, "more"]}), MARKET_BR)

    def test_criteria_must_be_watch_criteria(self) -> None:
        with pytest.raises(TypeError, match="WatchCriteria"):
            WatchDraft(name="x", criteria="nike")  # type: ignore[arg-type]


class TestIds:
    @pytest.mark.parametrize("owner", ["owner-a", "0", "a_b-c", "x" * 64])
    def test_valid_owner(self, owner: str) -> None:
        assert check_owner(owner) == owner

    @pytest.mark.parametrize("owner", ["", "Owner", "-a", "a b", "x" * 65, 123, None, "a/b"])
    def test_invalid_owner(self, owner: object) -> None:
        with pytest.raises(ValueError, match="owner"):
            check_owner(owner)

    @pytest.mark.parametrize("watch_id", ["", "W1", "a b", "x" * 65, 7])
    def test_invalid_watch_id(self, watch_id: object) -> None:
        with pytest.raises(ValueError, match="watch id"):
            check_watch_id(watch_id)


class TestSubscriberWatch:
    def test_matches_with_the_same_semantics_as_a_file_rule(self) -> None:
        watch = _watch()
        rule = WatchRule(
            id="air-force-1",
            name="Nike Air Force 1",
            market=MARKET_BR,
            required_words=("nike", "air force", "1"),
            excluded_words=("infantil",),
            destinations=("operator-dm",),
            max_price=Money(Decimal("450.00"), "BRL"),
        )
        for title, price in [
            ("Tênis NIKE Air Force 1 '07", "369,00"),
            ("Tênis Nike Air Force 1 Infantil", "199,00"),
            ("Tênis Nike Air Force 1", "499,00"),
            ("SSD Corsair Force 1TB Nike", "300,00"),
        ]:
            offer = _offer(title, price)
            assert watch.matches(offer) is rule.matches(offer)
        assert isinstance(rule.criteria, WatchCriteria)

    def test_a_paused_watch_never_matches(self) -> None:
        offer = _offer("Tênis Nike Air Force 1")
        assert _watch().matches(offer) is True
        assert _watch(status=WatchStatus.PAUSED).matches(offer) is False

    def test_status_accepts_its_text_value(self) -> None:
        watch = SubscriberWatch(
            id="w1",
            owner="owner-a",
            draft=_watch().draft,
            status="paused",  # type: ignore[arg-type]
            revision=1,
            created_at=T0,
            updated_at=T0,
        )
        assert watch.status is WatchStatus.PAUSED
        assert watch.is_active is False

    @pytest.mark.parametrize(
        ("field", "value", "error"),
        [
            ("revision", 0, ValueError),
            ("revision", True, ValueError),
            ("revision", "1", ValueError),
            ("created_at", datetime(2026, 12, 17), ValueError),
            ("updated_at", "2026-12-17", ValueError),
            ("draft", "nike", TypeError),
            ("status", "deleted", ValueError),
            ("owner", "Owner A", ValueError),
            ("template", "{price}", TypeError),
        ],
    )
    def test_rejects_invalid_fields(self, field: str, value: object, error: type) -> None:
        values: dict[str, object] = {
            "id": "w1",
            "owner": "owner-a",
            "draft": _watch().draft,
            "status": WatchStatus.ACTIVE,
            "revision": 1,
            "created_at": T0,
            "updated_at": T0,
        }
        values[field] = value
        with pytest.raises(error):
            SubscriberWatch(**values)  # type: ignore[arg-type]

    def test_has_no_destination_field(self) -> None:
        assert not hasattr(_watch(), "destinations")
        assert "destinations" not in SubscriberWatch.__dataclass_fields__
        assert "destinations" not in WatchDraft.__dataclass_fields__


class TestMatches:
    def test_recipient_is_always_the_owner(self) -> None:
        offer = _offer("Tênis Nike Air Force 1")
        matches = find_subscriber_watch_matches(
            offer, [_watch(owner="owner-a"), _watch(owner="owner-b")]
        )
        assert [m.recipient for m in matches] == ["owner-a", "owner-b"]

    def test_skips_paused_and_non_matching_watches(self) -> None:
        offer = _offer("Tênis Nike Air Force 1")
        watches = [
            _watch(owner="owner-a", status=WatchStatus.PAUSED),
            _watch(owner="owner-b", required_words=["adidas"]),
            _watch(owner="owner-c"),
        ]
        assert [m.recipient for m in find_subscriber_watch_matches(offer, watches)] == ["owner-c"]

    def test_niche_filter_is_respected(self) -> None:
        offer = _offer("Tênis Nike Air Force 1")
        watch = _watch(niches=["fashion"])
        assert find_subscriber_watch_matches(offer, [watch], niche="hardware") == ()
        assert len(find_subscriber_watch_matches(offer, [watch], niche="fashion")) == 1

    def test_type_checks(self) -> None:
        with pytest.raises(TypeError, match="Offer"):
            find_subscriber_watch_matches("offer", [])  # type: ignore[arg-type]
        with pytest.raises(TypeError, match="SubscriberWatch"):
            SubscriberWatchMatch("watch", _offer("x y"))  # type: ignore[arg-type]
        with pytest.raises(TypeError, match="Offer"):
            SubscriberWatchMatch(_watch(), "offer")  # type: ignore[arg-type]
