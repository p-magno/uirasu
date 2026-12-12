"""Unit tests for the curated resale radar and exact Net Margin (issue #23, ADR 0004, ADR 0028)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from uirasu.config import load_config
from uirasu.domain.money import MARKET_BR, MARKET_US, CurrencyMismatchError, Money
from uirasu.domain.offer import Offer, OfferNormalizer, RawOffer
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.domain.resale import CuratedItem, NetMargin, find_resale_opportunities, net_margin
from uirasu.domain.seller import ReliabilityLevel, SellerReliability

EXAMPLES = Path(__file__).resolve().parents[2] / "config" / "examples"
T0 = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
AMAZON_KEY = ProductKey(ProductKeyKind.NATIVE, "amazon:B0BBWH1R8H")
KABUM_KEY = ProductKey(ProductKeyKind.NATIVE, "kabum:123456")
VERIFIED = SellerReliability(ReliabilityLevel.VERIFIED, "official store")
CAUTION = SellerReliability(ReliabilityLevel.CAUTION, "rating 4.0 below floor 4.5")


def brl(amount: str) -> Money:
    return Money(Decimal(amount), "BRL")


def item(**changes: object) -> CuratedItem:
    base: dict[str, object] = {
        "id": "ssd-nv2-1tb",
        "name": "SSD Kingston NV2 1TB",
        "market": MARKET_BR,
        "product_keys": frozenset({AMAZON_KEY, KABUM_KEY}),
        "expected_resale_price": brl("450.00"),
        "shipping_cost": brl("25.00"),
        "marketplace_fee_percent": Decimal("12"),
        "marketplace_fee_fixed": brl("6.00"),
        "min_net_margin": brl("40.00"),
        "min_net_margin_percent": Decimal("10"),
    }
    base.update(changes)
    return CuratedItem(**base)  # type: ignore[arg-type]


def offer(price: str, url: str = "https://www.amazon.com.br/dp/B0BBWH1R8H") -> Offer:
    return OfferNormalizer(MARKET_BR).normalize(
        RawOffer(
            title="SSD Kingston NV2 1TB", price=price, source="example", observed_at=T0, url=url
        )
    )


@pytest.mark.unit
class TestNetMargin:
    """Exact Decimal accounting: resale - purchase - shipping - fees."""

    def test_worked_example(self) -> None:
        margin = net_margin(item(), brl("300.00"))
        assert margin.fees == brl("60.00")  # 12% of 450 + 6
        assert margin.amount == brl("65.00")  # 450 - 300 - 25 - 60
        assert margin.percent.quantize(Decimal("0.01")) == Decimal("21.67")  # 65 / 300 (ADR 0028)

    def test_accounting_identity_is_exact(self) -> None:
        margin = net_margin(item(), brl("299.99"))
        it = item()
        assert margin.amount + margin.purchase_price + it.shipping_cost + margin.fees == (
            it.expected_resale_price
        )

    def test_negative_margin(self) -> None:
        margin = net_margin(item(), brl("420.00"))
        assert margin.amount == brl("-55.00")
        assert margin.percent < 0

    def test_currency_mismatch_raises(self) -> None:
        with pytest.raises(CurrencyMismatchError):
            net_margin(item(), Money(Decimal("60"), "USD"))

    @pytest.mark.parametrize(
        ("price", "error"),
        [(brl("0"), ValueError), (brl("-1"), ValueError), (Decimal("300"), TypeError)],
    )
    def test_invalid_purchase_price(self, price: object, error: type[Exception]) -> None:
        with pytest.raises(error):
            net_margin(item(), price)  # type: ignore[arg-type]

    def test_only_curated_items(self) -> None:
        with pytest.raises(TypeError):
            net_margin("item", brl("1"))  # type: ignore[arg-type]


@pytest.mark.unit
class TestThresholds:
    """Every configured minimum must be reached; comparisons are exact."""

    @pytest.mark.parametrize(
        ("price", "reaches"),
        [("300,00", True), ("319,00", True), ("319,01", False), ("380,00", False)],
    )
    def test_amount_floor(self, price: str, reaches: bool) -> None:
        # 450 - 25 - 60 = 365 left before the purchase; a R$ 46 minimum means price <= 319.00.
        it = item(min_net_margin_percent=None, min_net_margin=brl("46.00"))
        assert net_margin(it, offer(price).price).reaches(it) is reaches

    @pytest.mark.parametrize(("price", "reaches"), [("292,00", True), ("292,01", False)])
    def test_percent_floor_is_exact_at_the_boundary(self, price: str, reaches: bool) -> None:
        # 365 - p >= 0.25 p  <=>  p <= 292.00 exactly.
        it = item(min_net_margin=None, min_net_margin_percent=Decimal("25"))
        assert net_margin(it, offer(price).price).reaches(it) is reaches

    def test_both_floors_must_be_reached(self) -> None:
        it = item(min_net_margin=brl("100.00"), min_net_margin_percent=Decimal("10"))
        margin = net_margin(it, brl("300.00"))  # 65 left: 21.7% passes, R$ 100 does not
        assert margin.percent > it.min_net_margin_percent  # type: ignore[operator]
        assert margin.reaches(it) is False

    def test_accounting_does_not_depend_on_decimal_precision(self) -> None:
        import decimal

        it = item(
            expected_resale_price=brl("451.23"),
            min_net_margin=brl("66.0876"),
            min_net_margin_percent=None,
        )
        # fees = 451.23 x 12% + 6 = 60.1476; margin = 451.23 - 300 - 25 - 60.1476 = 66.0824
        with decimal.localcontext(prec=4):
            margin = net_margin(it, brl("300.00"))
        assert margin.amount == brl("66.0824")
        assert margin.reaches(it) is False
        assert (
            margin.reaches(
                item(
                    expected_resale_price=brl("451.23"),
                    min_net_margin=brl("66.0824"),
                    min_net_margin_percent=None,
                )
            )
            is True
        )

    def test_percent_comparison_does_not_depend_on_decimal_precision(self) -> None:
        import decimal

        it = item(min_net_margin=None, min_net_margin_percent=Decimal("21.67"))
        with decimal.localcontext(prec=4):
            reaches = net_margin(it, brl("300.00")).reaches(it)
        assert reaches is False  # 21.666...% is below 21.67%


@pytest.mark.unit
class TestRadar:
    """Matching by any Product Key in the same Market, and caution suppressing alerts."""

    def test_opportunity_through_any_store_key(self) -> None:
        for url in (
            "https://www.amazon.com.br/dp/B0BBWH1R8H",
            "https://www.kabum.com.br/produto/123456/ssd",
        ):
            found = find_resale_opportunities(offer("300,00", url), [item()], VERIFIED)
            assert len(found) == 1
            assert found[0].margin.amount == brl("65.00")
            assert found[0].automatic_alert is True

    def test_below_the_floor_is_not_an_opportunity(self) -> None:
        assert find_resale_opportunities(offer("400,00"), [item()], VERIFIED) == ()

    def test_unmatched_product_is_ignored(self) -> None:
        other = offer("10,00", "https://www.amazon.com.br/dp/B000000001")
        assert find_resale_opportunities(other, [item()], VERIFIED) == ()

    def test_other_market_never_matches(self) -> None:
        us = OfferNormalizer(MARKET_US).normalize(
            RawOffer(
                title="SSD",
                price="$10.00",
                source="example",
                observed_at=T0,
                url="https://www.amazon.com/dp/B0BBWH1R8H",
            )
        )
        assert find_resale_opportunities(us, [item()], VERIFIED) == ()

    def test_title_alias_matches_an_offer_with_a_store_link(self) -> None:
        """Review case: a curated title key must also match offers that carry a native ID."""
        alias_only = item(
            product_keys=frozenset({ProductKey(ProductKeyKind.TITLE, "1tb kingston nv2 ssd")})
        )
        found = find_resale_opportunities(offer("300,00"), [alias_only], VERIFIED)
        assert len(found) == 1

    def test_title_alias_ignores_titles_without_identity(self) -> None:
        alias_only = item(
            product_keys=frozenset({ProductKey(ProductKeyKind.TITLE, "1tb kingston nv2 ssd")})
        )
        noisy = OfferNormalizer(MARKET_BR).normalize(
            RawOffer(
                title="🔥 Oferta!",
                price="300,00",
                source="example",
                observed_at=T0,
                url="https://www.amazon.com.br/dp/B0BBWH1R8H",
            )
        )
        assert alias_only.matches(noisy) is False

    def test_unreported_seller_keeps_the_automatic_alert(self) -> None:
        unreported = SellerReliability(ReliabilityLevel.UNREPORTED, "no seller data")
        found = find_resale_opportunities(offer("300,00"), [item()], unreported)
        assert found[0].automatic_alert is True

    def test_caution_seller_suppresses_the_automatic_alert(self) -> None:
        found = find_resale_opportunities(offer("300,00"), [item()], CAUTION)
        assert len(found) == 1
        assert found[0].automatic_alert is False

    def test_an_unmatched_item_does_not_stop_the_search(self) -> None:
        other = item(
            id="other", product_keys=frozenset({ProductKey(ProductKeyKind.NATIVE, "kabum:9")})
        )
        found = find_resale_opportunities(offer("300,00"), [other, item()], VERIFIED)
        assert [o.item.id for o in found] == ["ssd-nv2-1tb"]

    def test_opportunity_keeps_the_offer_and_the_seller(self) -> None:
        the_offer = offer("300,00")
        found = find_resale_opportunities(the_offer, [item()], CAUTION)
        assert found[0].offer is the_offer
        assert found[0].seller is CAUTION

    def test_every_matching_item_is_reported(self) -> None:
        cheap = item(id="ssd-b", expected_resale_price=brl("500.00"))
        found = find_resale_opportunities(offer("300,00"), [item(), cheap], VERIFIED)
        assert [o.item.id for o in found] == ["ssd-nv2-1tb", "ssd-b"]

    @pytest.mark.parametrize(
        ("args", "error"),
        [
            (("offer", [], VERIFIED), TypeError),
            ((None, [], "seller"), TypeError),
            ((None, ["item"], VERIFIED), TypeError),
        ],
    )
    def test_wrong_argument_types(self, args: tuple[object, ...], error: type[Exception]) -> None:
        values = list(args)
        if values[0] is None:
            values[0] = offer("300,00")
        with pytest.raises(error):
            find_resale_opportunities(*values)  # type: ignore[arg-type]


@pytest.mark.unit
class TestCuratedItemValidation:
    """Curated Items refuse values that would make the accounting wrong."""

    @pytest.mark.parametrize(
        ("changes", "error", "message"),
        [
            ({"id": " "}, ValueError, "id must be"),
            ({"name": ""}, ValueError, "name must be"),
            ({"market": "BR"}, ValueError, "market must be a Market"),
            ({"product_keys": frozenset()}, ValueError, "at least one ProductKey"),
            ({"product_keys": AMAZON_KEY}, ValueError, "collection of ProductKey"),
            ({"product_keys": frozenset({"amazon:B0BBWH1R8H"})}, ValueError, "ProductKey"),
            ({"expected_resale_price": brl("0")}, ValueError, "expected_resale_price must be"),
            (
                {"expected_resale_price": Money(Decimal("450"), "USD")},
                CurrencyMismatchError,
                "expected_resale_price is in USD",
            ),
            ({"shipping_cost": brl("-1")}, ValueError, "shipping_cost must not be negative"),
            ({"shipping_cost": Decimal("25")}, ValueError, "shipping_cost must be Money"),
            ({"marketplace_fee_fixed": brl("-1")}, ValueError, "marketplace_fee_fixed must not"),
            ({"marketplace_fee_percent": Decimal("101")}, ValueError, "marketplace_fee_percent"),
            ({"marketplace_fee_percent": Decimal("-1")}, ValueError, "marketplace_fee_percent"),
            ({"marketplace_fee_percent": 12}, ValueError, "marketplace_fee_percent"),
            (
                {"min_net_margin": None, "min_net_margin_percent": None},
                ValueError,
                "needs a minimum",
            ),
            ({"min_net_margin": brl("-1")}, ValueError, "min_net_margin must not be negative"),
            ({"min_net_margin_percent": Decimal("NaN")}, ValueError, "min_net_margin_percent"),
        ],
    )
    def test_invalid_values(
        self, changes: dict[str, object], error: type[Exception], message: str
    ) -> None:
        with pytest.raises(error, match=message):
            item(**changes)

    @pytest.mark.parametrize("percent", [Decimal(0), Decimal(100)])
    def test_fee_percent_limits_are_valid(self, percent: Decimal) -> None:
        assert item(marketplace_fee_percent=percent).marketplace_fee_percent == percent

    def test_percent_floor_above_one_hundred_is_allowed(self) -> None:
        assert item(min_net_margin_percent=Decimal("150")).min_net_margin_percent == Decimal("150")

    def test_net_margin_type(self) -> None:
        assert isinstance(net_margin(item(), brl("300")), NetMargin)


@pytest.mark.unit
def test_curated_items_from_the_example_configuration() -> None:
    items = load_config(EXAMPLES).curated_items_for_radar()
    assert [i.id for i in items] == ["ssd-nv2-1tb", "mouse-g203"]
    ssd = items[0]
    assert ssd.marketplace_fees == brl("60.00")
    assert ssd.min_net_margin == brl("40.00")
    assert ssd.min_net_margin_percent == Decimal("10")
    assert ProductKey(ProductKeyKind.NATIVE, "amazon:B0EXAMPLE1") in ssd.product_keys


@pytest.mark.unit
class TestNetMarginInvariants:
    """NetMargin built directly still refuses mixed currencies and non-positive prices."""

    @pytest.mark.parametrize(
        ("kwargs", "error"),
        [
            ({"amount": Money(Decimal("50"), "USD")}, CurrencyMismatchError),
            ({"fees": Money(Decimal("0"), "USD")}, CurrencyMismatchError),
            ({"purchase_price": brl("0")}, ValueError),
            ({"amount": Decimal("50")}, ValueError),
        ],
    )
    def test_invalid(self, kwargs: dict[str, object], error: type[Exception]) -> None:
        base: dict[str, object] = {
            "amount": brl("50"),
            "purchase_price": brl("100"),
            "fees": brl("0"),
        }
        base.update(kwargs)
        with pytest.raises(error):
            NetMargin(**base)  # type: ignore[arg-type]

    def test_reaches_checks_the_item_currency(self) -> None:
        usd = NetMargin(
            amount=Money(Decimal("50"), "USD"),
            purchase_price=Money(Decimal("100"), "USD"),
            fees=Money(Decimal("0"), "USD"),
        )
        with pytest.raises(CurrencyMismatchError):
            usd.reaches(item(min_net_margin=None))
