"""Unit tests for Offer, OfferNormalizer, and the time-window Deduplicator (issue #18)."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from decimal import Decimal

import pytest

from uirasu.domain.money import MARKET_BR, MARKET_US, Money
from uirasu.domain.offer import Deduplicator, Offer, OfferError, OfferNormalizer, RawOffer
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.domain.url import CanonicalUrl

T0 = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
AMAZON = "https://www.amazon.com.br/dp/B0BBWH1R8H?tag=someone-20&utm_source=tg"


def raw(**changes: object) -> RawOffer:
    base: dict[str, object] = {
        "title": "SSD Kingston NV2 1TB",
        "price": "R$ 349,90",
        "source": "example",
        "observed_at": T0,
        "url": AMAZON,
    }
    base.update(changes)
    return RawOffer(**base)  # type: ignore[arg-type]


BR = OfferNormalizer(MARKET_BR)


@pytest.mark.unit
class TestNormalizer:
    """Raw fields become an exact, canonical Offer."""

    def test_full_offer(self) -> None:
        offer = BR.normalize(
            raw(title="  SSD   Kingston NV2 1TB \n", coupon=" NV2OFF ", payment_terms=" 10x  ")
        )
        assert offer.title == "SSD Kingston NV2 1TB"
        assert offer.price == Money(Decimal("349.90"), "BRL")
        assert offer.market == MARKET_BR
        assert offer.url == CanonicalUrl.parse(AMAZON)
        assert offer.product_key == ProductKey(ProductKeyKind.NATIVE, "amazon:B0BBWH1R8H")
        assert offer.store == "amazon"
        assert (offer.coupon, offer.payment_terms) == ("NV2OFF", "10x")
        assert offer.observed_at == T0

    def test_without_url_the_title_gives_the_product_key(self) -> None:
        offer = BR.normalize(raw(url=None))
        assert offer.product_key.kind is ProductKeyKind.TITLE
        assert offer.store is None
        assert offer.url is None

    def test_explicit_store_wins_over_the_url_retailer(self) -> None:
        assert BR.normalize(raw(store=" KaBuM! ")).store == "KaBuM!"

    def test_canonical_url_object_is_kept(self) -> None:
        url = CanonicalUrl.parse(AMAZON)
        assert BR.normalize(raw(url=url)).url is url

    @pytest.mark.parametrize(
        ("price", "expected"),
        [
            ("R$ 1.299,90", Decimal("1299.90")),
            ("349,90", Decimal("349.90")),
            (Decimal("10"), Decimal("10")),
            (Money(Decimal("5.5"), "BRL"), Decimal("5.5")),
        ],
    )
    def test_price_inputs(self, price: object, expected: Decimal) -> None:
        assert BR.normalize(raw(price=price)).price.amount == expected

    @pytest.mark.parametrize(
        "price", ["R$ 0,00", "0", Decimal("0"), Decimal("-1"), Money(Decimal("-3"), "BRL")]
    )
    def test_zero_or_negative_prices_are_rejected(self, price: object) -> None:
        with pytest.raises(OfferError):
            BR.normalize(raw(price=price))

    @pytest.mark.parametrize(
        "price", ["", "abc", "R$ -5,00", "US$ 10.00", Money(Decimal("10"), "USD"), 10.5, None]
    )
    def test_unparsable_or_foreign_prices_are_rejected(self, price: object) -> None:
        with pytest.raises(OfferError):
            BR.normalize(raw(price=price))

    def test_offset_times_become_utc(self) -> None:
        brasilia = timezone(timedelta(hours=-3))
        offer = BR.normalize(raw(observed_at=datetime(2026, 12, 11, 9, 0, tzinfo=brasilia)))
        assert offer.observed_at == T0
        assert offer.observed_at.tzinfo is UTC

    @pytest.mark.parametrize("moment", [datetime(2026, 12, 11, 12, 0), "2026-12-11"])
    def test_naive_or_non_datetime_times_are_rejected(self, moment: object) -> None:
        with pytest.raises(OfferError):
            BR.normalize(raw(observed_at=moment))

    @pytest.mark.parametrize(
        ("changes", "message"),
        [
            ({"title": "   "}, "title must not be empty"),
            ({"title": None}, "title must not be empty"),
            ({"title": 7}, "title must be a string"),
            ({"title": "x" * 301}, "title is longer than 300"),
            ({"title": "🔥 Oferta!", "url": None}, "no Product Key"),
            ({"source": " "}, "source must not be empty"),
            ({"url": "ftp://example.com/x"}, "invalid url"),
            ({"coupon": 5}, "coupon must be a string"),
            ({"store": 5}, "store must be a string"),
            ({"payment_terms": 5}, "payment_terms must be a string"),
        ],
    )
    def test_invalid_fields_are_rejected(self, changes: dict[str, object], message: str) -> None:
        with pytest.raises(OfferError, match=message):
            BR.normalize(raw(**changes))

    def test_title_of_exactly_the_limit_is_accepted(self) -> None:
        assert len(BR.normalize(raw(title="SSD " + "x" * 296)).title) == 300

    def test_tzinfo_without_an_offset_counts_as_naive(self) -> None:
        class NoOffset(tzinfo):
            def utcoffset(self, dt: datetime | None) -> timedelta | None:
                return None

        with pytest.raises(OfferError, match="timezone-aware"):
            BR.normalize(raw(observed_at=datetime(2026, 12, 11, 12, 0, tzinfo=NoOffset())))

    def test_blank_optional_fields_become_none(self) -> None:
        offer = BR.normalize(raw(coupon="  ", payment_terms="", store=" "))
        assert (offer.coupon, offer.payment_terms, offer.store) == (None, None, "amazon")

    def test_the_suggested_niche_is_kept_and_blank_means_none(self) -> None:
        assert BR.normalize(raw(suggested_niche=" hardware ")).suggested_niche == "hardware"
        assert BR.normalize(raw(suggested_niche="  ")).suggested_niche is None
        assert BR.normalize(raw()).suggested_niche is None
        with pytest.raises(OfferError, match="suggested_niche must be a string"):
            BR.normalize(raw(suggested_niche=5))

    def test_only_raw_offers_are_normalized(self) -> None:
        with pytest.raises(OfferError):
            BR.normalize({"title": "SSD"})  # type: ignore[arg-type]

    def test_normalizer_needs_a_market(self) -> None:
        with pytest.raises(OfferError):
            OfferNormalizer("BR")  # type: ignore[arg-type]

    def test_us_market_parses_dollars(self) -> None:
        offer = OfferNormalizer(MARKET_US).normalize(
            raw(price="$1,299.99", url="https://www.amazon.com/dp/B0BBWH1R8H")
        )
        assert offer.price == Money(Decimal("1299.99"), "USD")

    def test_valid_gtin_unifies_same_product_across_stores(self) -> None:
        kabum = BR.normalize(
            raw(
                url="https://www.kabum.com.br/produto/380745/ssd-kingston-nv2-1tb",
                gtin="7891000100103",
            )
        )
        gigantec = BR.normalize(
            raw(
                url="https://www.gigantec.com.br/ssd-kingston-nv2-1tb-m2-nvme.html",
                gtin="07891000100103",
            )
        )
        assert kabum.product_key == ProductKey(ProductKeyKind.GTIN, "07891000100103")
        assert kabum.product_key == gigantec.product_key
        assert "gtin" not in {field.name for field in dataclasses.fields(Offer)}

    @pytest.mark.parametrize(
        "bad_gtin",
        [
            "7891000100104",
            "2000000000004",
            "12345",
            "not-a-gtin",
            "4006381\n333931",
            "4006381\t333931",
        ],
    )
    def test_invalid_or_restricted_gtin_falls_back_to_native_id(self, bad_gtin: str) -> None:
        offer = BR.normalize(raw(gtin=bad_gtin))
        assert offer.product_key == ProductKey(ProductKeyKind.NATIVE, "amazon:B0BBWH1R8H")

    def test_blank_gtin_is_ignored_and_non_string_gtin_is_rejected(self) -> None:
        assert BR.normalize(raw(gtin="   ")).product_key == ProductKey(
            ProductKeyKind.NATIVE, "amazon:B0BBWH1R8H"
        )
        with pytest.raises(OfferError, match="gtin must be a string"):
            BR.normalize(raw(gtin=7891000100103))


@pytest.mark.unit
class TestOfferInvariants:
    """Offer itself refuses invalid values even when built without the normalizer."""

    def offer(self, **changes: object) -> Offer:
        base = dataclasses.asdict(BR.normalize(raw()))
        base["product_key"] = BR.normalize(raw()).product_key
        base["price"] = BR.normalize(raw()).price
        base["market"] = MARKET_BR
        base["url"] = BR.normalize(raw()).url
        base.update(changes)
        return Offer(**base)

    def test_is_frozen(self) -> None:
        with pytest.raises(dataclasses.FrozenInstanceError):
            self.offer().title = "other"  # type: ignore[misc]

    @pytest.mark.parametrize(
        ("changes", "message"),
        [
            ({"title": " "}, "title must be a non-empty string"),
            ({"price": Decimal("10")}, "price must be Money"),
            ({"price": Money(Decimal("0"), "BRL")}, "price must be greater than zero"),
            ({"price": Money(Decimal("10"), "USD")}, "price currency USD does not match market BR"),
            ({"market": "BR"}, "market must be a Market"),
            ({"product_key": "amazon:B0BBWH1R8H"}, "product_key must be a ProductKey"),
            ({"source": ""}, "source must be a non-empty identifier"),
            ({"url": AMAZON}, "url must be a CanonicalUrl or None"),
            ({"observed_at": datetime(2026, 12, 11, 12, 0)}, "observed_at must be timezone-aware"),
            ({"title": "x" * 301}, "title is longer than 300"),
            ({"store": 7}, "store must be a non-empty string or None"),
            ({"coupon": "   "}, "coupon must be a non-empty string or None"),
            ({"payment_terms": ""}, "payment_terms must be a non-empty string or None"),
        ],
    )
    def test_invalid_values_are_rejected(self, changes: dict[str, object], message: str) -> None:
        with pytest.raises(OfferError, match=message):
            self.offer(**changes)

    def test_the_personal_only_mark_is_off_by_default_and_must_be_a_bool(self) -> None:
        assert BR.normalize(raw()).personal_only is False
        assert BR.normalize(raw(personal_only=True)).personal_only is True
        with pytest.raises(OfferError, match="personal_only"):
            BR.normalize(raw(personal_only="false"))

    def test_a_price_is_not_comparable_by_default_and_the_mark_must_be_a_bool(self) -> None:
        assert BR.normalize(raw()).price_comparable is False
        assert BR.normalize(raw(price_comparable=True)).price_comparable is True
        for bad in ("yes", 1, None):
            with pytest.raises(OfferError, match="price_comparable"):
                BR.normalize(raw(price_comparable=bad))

    def test_a_new_field_never_moves_the_ones_a_source_may_give_by_position(self) -> None:
        url = "https://example.com/p/1"
        ean = "4006381333931"
        by_position = RawOffer(
            "SSD Acme 1TB", "45", "example", T0, url, *[None] * 5, False, None, False, ean
        )
        assert by_position == RawOffer(
            title="SSD Acme 1TB", price="45", source="example", observed_at=T0, url=url, gtin=ean
        )
        assert str(BR.normalize(by_position).product_key) == "gtin:04006381333931"

    def test_the_item_of_the_price_is_known_unless_the_source_says_otherwise(self) -> None:
        assert BR.normalize(raw()).price_item_unknown is False
        assert BR.normalize(raw(price_item_unknown=True)).price_item_unknown is True
        for bad in ("false", 1, None):
            with pytest.raises(OfferError, match="price_item_unknown"):
                BR.normalize(raw(price_item_unknown=bad))

    def test_the_reason_of_the_mark_is_kept_and_checked(self) -> None:
        reason = "a loja cortou o título"
        assert BR.normalize(raw()).personal_only_reason is None
        assert (
            BR.normalize(raw(personal_only=True, personal_only_reason=reason)).personal_only_reason
            == reason
        )
        with pytest.raises(OfferError, match="personal_only_reason"):
            BR.normalize(raw(personal_only_reason=reason))  # a reason for a mark that is not there
        for bad in (3, "x" * 201):
            with pytest.raises(OfferError, match="personal_only_reason"):
                BR.normalize(raw(personal_only=True, personal_only_reason=bad))

    def test_dedup_key_is_product_and_price(self) -> None:
        offer = self.offer()
        assert offer.dedup_key == (offer.product_key, offer.price)


def offer_at(minutes: float, price: str = "349,90", url: str = AMAZON) -> Offer:
    return BR.normalize(raw(price=price, url=url, observed_at=T0 + timedelta(minutes=minutes)))


@pytest.mark.unit
class TestDeduplicator:
    """Same Product at the same price inside the window is a duplicate."""

    def test_identical_offer_inside_the_window_is_dropped(self) -> None:
        dedup = Deduplicator(timedelta(hours=1))
        assert dedup.admit(offer_at(0)) is True
        assert dedup.admit(offer_at(30)) is False
        assert dedup.admit(offer_at(59.9)) is False

    def test_window_expiry_lets_it_through_again(self) -> None:
        dedup = Deduplicator(timedelta(hours=1))
        assert dedup.admit(offer_at(0)) is True
        assert dedup.admit(offer_at(60)) is True

    def test_suppressed_duplicates_do_not_extend_the_window(self) -> None:
        dedup = Deduplicator(timedelta(hours=1))
        assert [dedup.admit(offer_at(m)) for m in (0, 30, 50, 61, 90, 121)] == [
            True,
            False,
            False,
            True,
            False,
            True,
        ]

    def test_tracking_noise_does_not_create_a_new_offer(self) -> None:
        dedup = Deduplicator(timedelta(hours=1))
        assert dedup.admit(offer_at(0)) is True
        assert dedup.admit(
            offer_at(5, url="https://amazon.com.br/gp/product/B0BBWH1R8H?psc=1")
        ) is (False)

    def test_price_change_goes_through_and_a_recent_price_stays_a_duplicate(self) -> None:
        """Key = (ProductKey, Money): two sources alternating card and Pix prices do not spam."""
        dedup = Deduplicator(timedelta(hours=1))
        assert dedup.admit(offer_at(0, "349,90")) is True
        assert dedup.admit(offer_at(10, "329,90")) is True
        assert dedup.admit(offer_at(20, "349,90")) is False
        assert dedup.admit(offer_at(30, "329,90")) is False
        assert dedup.admit(offer_at(60, "349,90")) is True

    def test_late_arrival_never_replaces_a_newer_admission(self) -> None:
        """Review case: an offer observed 2 h earlier must not reset the window."""
        dedup = Deduplicator(timedelta(hours=1))
        assert dedup.admit(offer_at(120)) is True
        assert dedup.admit(offer_at(0)) is False
        assert dedup.admit(offer_at(125)) is False
        assert dedup.admit(offer_at(180)) is True

    def test_same_product_in_another_market_never_collides(self) -> None:
        """Review case: the same ASIN priced in BRL and USD are different keys."""
        dedup = Deduplicator(timedelta(hours=1))
        us = OfferNormalizer(MARKET_US).normalize(
            raw(price="$59.99", url="https://www.amazon.com/dp/B0BBWH1R8H", observed_at=T0)
        )
        assert dedup.admit(offer_at(0)) is True
        assert dedup.admit(us) is True
        assert dedup.admit(offer_at(10)) is False

    def test_equal_amounts_with_different_scale_are_the_same_price(self) -> None:
        dedup = Deduplicator(timedelta(hours=1))
        assert dedup.admit(offer_at(0, "349,9")) is True
        assert dedup.admit(offer_at(1, "349,90")) is False

    def test_different_products_are_independent(self) -> None:
        dedup = Deduplicator(timedelta(hours=1))
        assert dedup.admit(offer_at(0)) is True
        other = "https://www.amazon.com.br/dp/B000000001"
        assert dedup.admit(offer_at(1, url=other)) is True
        assert len(dedup) == 2

    def test_out_of_order_offer_is_still_a_duplicate(self) -> None:
        dedup = Deduplicator(timedelta(hours=1))
        assert dedup.admit(offer_at(30)) is True
        assert dedup.admit(offer_at(5)) is False
        assert dedup.admit(offer_at(89.9)) is False
        assert dedup.admit(offer_at(90)) is True

    def test_is_duplicate_does_not_change_state(self) -> None:
        dedup = Deduplicator(timedelta(hours=1))
        assert dedup.is_duplicate(offer_at(0)) is False
        assert len(dedup) == 0
        dedup.admit(offer_at(0))
        assert dedup.is_duplicate(offer_at(10)) is True

    def test_prune_forgets_only_keys_older_than_the_window(self) -> None:
        dedup = Deduplicator(timedelta(hours=1))
        other = "https://www.amazon.com.br/dp/B000000001"
        dedup.admit(offer_at(0))
        dedup.admit(offer_at(50, url=other))
        assert dedup.prune(T0 + timedelta(minutes=60)) == 1
        assert len(dedup) == 1
        assert dedup.is_duplicate(offer_at(30)) is False  # the t=0 key was forgotten
        assert dedup.is_duplicate(offer_at(55, url=other)) is True  # the t=50 key was kept

    def test_memory_is_bounded_by_max_entries_dropping_the_oldest(self) -> None:
        dedup = Deduplicator(timedelta(hours=1), max_entries=3)
        urls = [f"https://www.amazon.com.br/dp/B{n:09d}" for n in range(5)]
        for minute, url in zip((40, 0, 30, 10, 20), urls, strict=True):  # out of order
            assert dedup.admit(offer_at(minute, url=url)) is True
        assert len(dedup) == 3
        kept = [
            not dedup.is_duplicate(offer_at(m + 1, url=u))
            for m, u in zip((40, 0, 30, 10, 20), urls, strict=True)
        ]
        assert kept == [False, True, False, True, False]  # the t=0 and t=10 admissions were dropped

    def test_a_future_dated_offer_does_not_expire_other_keys(self) -> None:
        """Review case: one source with a clock 2 h ahead must not reopen other products."""
        dedup = Deduplicator(timedelta(hours=1))
        assert dedup.admit(offer_at(0)) is True
        assert dedup.admit(offer_at(125, url="https://www.amazon.com.br/dp/B000000001")) is True
        assert dedup.admit(offer_at(10)) is False

    def test_heap_does_not_grow_with_readmissions(self) -> None:
        dedup = Deduplicator(timedelta(hours=1))
        for hour in range(200):
            assert dedup.admit(offer_at(hour * 60)) is True
        assert len(dedup) == 1
        assert len(dedup._heap) <= 2 * len(dedup) + 17

    @pytest.mark.parametrize("max_entries", [0, -1, True, 1.5])
    def test_max_entries_must_be_a_positive_int(self, max_entries: object) -> None:
        with pytest.raises(ValueError, match="max_entries must be a positive int"):
            Deduplicator(timedelta(hours=1), max_entries=max_entries)  # type: ignore[arg-type]

    def test_prune_needs_an_aware_datetime(self) -> None:
        with pytest.raises(ValueError, match="now must be a timezone-aware datetime"):
            Deduplicator(timedelta(hours=1)).prune(datetime(2026, 12, 11, 12, 0))

    @pytest.mark.parametrize("window", [timedelta(0), timedelta(minutes=-5), 3600])
    def test_window_must_be_a_positive_timedelta(self, window: object) -> None:
        with pytest.raises(ValueError, match="positive timedelta"):
            Deduplicator(window)  # type: ignore[arg-type]

    def test_only_offers_are_admitted_or_checked(self) -> None:
        dedup = Deduplicator(timedelta(hours=1))
        with pytest.raises(TypeError):
            dedup.admit("offer")  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            dedup.is_duplicate("offer")  # type: ignore[arg-type]


@pytest.mark.unit
def test_eviction_skips_stale_heap_entries_of_readmitted_keys() -> None:
    dedup = Deduplicator(timedelta(hours=1), max_entries=1)
    other = "https://www.amazon.com.br/dp/B000000001"
    assert dedup.admit(offer_at(0)) is True
    assert dedup.admit(offer_at(60)) is True  # re-admitted: the t=0 heap entry is now stale
    assert dedup.admit(offer_at(70, url=other)) is True  # evicts the live t=60 entry, not t=0
    assert len(dedup) == 1
    assert dedup.is_duplicate(offer_at(75, url=other)) is True
    assert dedup.is_duplicate(offer_at(75)) is False
