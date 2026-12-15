"""Exact output of the Formatter for each alert kind and Phase 2 edits (issue #26)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from types import MappingProxyType

import pytest

from uirasu.domain.anomaly import PriceAnomaly
from uirasu.domain.money import MARKET_BR, MARKET_US, Money
from uirasu.domain.offer import Offer, OfferNormalizer, RawOffer
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.domain.resale import CuratedItem, find_resale_opportunities
from uirasu.domain.routing import AlertKind
from uirasu.domain.seller import ReliabilityLevel, SellerReliability
from uirasu.domain.watch import WatchMatch, WatchRule
from uirasu.formatting.catalog import CATALOGS, TEXT_KEYS, MissingTextError, catalog_for, phrase
from uirasu.formatting.formatter import Formatter, percent_text
from uirasu.ports.publisher import AlertMessage

T0 = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
LINK = "https://www.amazon.com.br/dp/B0BBWH1R8H"
VERIFIED = SellerReliability(ReliabilityLevel.VERIFIED, "official store")
CAUTION = SellerReliability(ReliabilityLevel.CAUTION, "rating 4.0 below floor 4.5")
UNREPORTED = SellerReliability(ReliabilityLevel.UNREPORTED, "no seller data")
FORMATTER = Formatter()


def offer(price: str = "299,90", coupon: str | None = "NV2OFF") -> Offer:
    return OfferNormalizer(MARKET_BR).normalize(
        RawOffer(
            title="SSD Kingston NV2 1TB",
            price=price,
            source="example",
            observed_at=T0,
            url=LINK,
            coupon=coupon,
        )
    )


def brl(amount: str) -> Money:
    return Money(Decimal(amount), "BRL")


ITEM = CuratedItem(
    id="ssd-nv2-1tb",
    name="SSD Kingston NV2 1TB",
    market=MARKET_BR,
    product_keys=frozenset({ProductKey(ProductKeyKind.NATIVE, "amazon:B0BBWH1R8H")}),
    expected_resale_price=brl("450.00"),
    shipping_cost=brl("25.00"),
    marketplace_fee_percent=Decimal("12"),
    marketplace_fee_fixed=brl("6.00"),
    min_net_margin=brl("40.00"),
    min_net_margin_percent=None,
)


@pytest.mark.unit
class TestPhase1:
    def test_promotion(self) -> None:
        message = FORMATTER.alert(
            offer(), kind=AlertKind.PROMOTION, link=LINK, seller=VERIFIED, niche="hardware"
        )
        assert message == AlertMessage(
            kind=AlertKind.PROMOTION,
            title="SSD Kingston NV2 1TB",
            price="R$ 299,90",
            link=LINK,
            coupon="Cupom: NV2OFF",
            niche="#hardware",
            seller="Vendedor verificado",
        )

    def test_unreported_seller_gets_a_neutral_reminder(self) -> None:
        for seller in (UNREPORTED, None):
            message = FORMATTER.alert(
                offer(coupon=None), kind=AlertKind.PROMOTION, link=LINK, seller=seller
            )
            assert message.seller == "Confira o vendedor antes de comprar."
            assert (message.coupon, message.niche, message.warnings) == (None, None, ())

    def test_possible_price_bug(self) -> None:
        message = FORMATTER.alert(
            offer("9,90"), kind=AlertKind.POSSIBLE_PRICE_BUG, link=LINK, seller=CAUTION
        )
        assert message.price == "R$ 9,90"
        assert message.seller == "Atenção: vendedor com reputação abaixo do mínimo"
        assert message.warnings == (
            "Possível bug de preço: a loja pode cancelar o pedido.",
            "Só revenda depois que o produto chegar fisicamente.",
        )

    def test_resale_opportunity(self) -> None:
        bought = offer("300,00", coupon=None)
        (opportunity,) = find_resale_opportunities(bought, [ITEM], VERIFIED)
        message = FORMATTER.alert(
            bought,
            kind=AlertKind.RESALE_OPPORTUNITY,
            link=LINK,
            seller=VERIFIED,
            niche="hardware",
            resale=opportunity,
        )
        # 450 - 300 - 25 - (450 x 12% + 6 = 60) = 65, which is 21.7% of 300.
        assert message.warnings == ("Só revenda depois que o produto chegar fisicamente.",)
        assert message.details == (
            "Revenda: SSD Kingston NV2 1TB",
            "Margem líquida estimada: R$ 65,00 (21,7% sobre a compra)",
        )

    def test_resale_with_a_caution_seller_asks_to_check_before_buying(self) -> None:
        bought = offer("300,00", coupon=None)
        (opportunity,) = find_resale_opportunities(bought, [ITEM], CAUTION)
        message = FORMATTER.alert(
            bought, kind=AlertKind.RESALE_OPPORTUNITY, link=LINK, seller=CAUTION, resale=opportunity
        )
        assert message.warnings == (
            "Só revenda depois que o produto chegar fisicamente.",
            "Revenda sem alerta automático: confira o vendedor antes de comprar.",
        )

    def test_uncategorized_offers_have_no_niche_tag(self) -> None:
        message = FORMATTER.alert(
            offer(), kind=AlertKind.PROMOTION, link=LINK, niche="uncategorized"
        )
        assert message.niche is None

    @pytest.mark.parametrize(
        ("niche", "tag"),
        [("peripherals", "#perifericos"), ("fashion", "#moda"), ("phones", "#celulares")],
    )
    def test_the_niche_tag_is_in_the_market_language(self, niche: str, tag: str) -> None:
        message = FORMATTER.alert(offer(), kind=AlertKind.PROMOTION, link=LINK, niche=niche)
        assert message.niche == tag

    def test_a_niche_without_a_tag_in_the_language_gets_no_tag(self) -> None:
        # never the English id (ADR 0032: no silent fallback to another language)
        message = FORMATTER.alert(offer(), kind=AlertKind.PROMOTION, link=LINK, niche="new_niche")
        assert message.niche is None

    def test_every_sample_niche_has_a_pt_br_tag(self) -> None:
        import tomllib
        from pathlib import Path

        from uirasu.formatting.catalog import NICHE_TAGS

        path = Path(__file__).resolve().parents[2] / "config" / "examples" / "niches.toml"
        ids = {n["id"] for n in tomllib.loads(path.read_text(encoding="utf-8"))["niches"]}
        assert ids <= set(NICHE_TAGS["pt-BR"])

    def test_the_same_inputs_give_the_same_message(self) -> None:
        first = FORMATTER.alert(offer(), kind=AlertKind.PROMOTION, link=LINK, seller=VERIFIED)
        assert (
            FORMATTER.alert(offer(), kind=AlertKind.PROMOTION, link=LINK, seller=VERIFIED) == first
        )


@pytest.mark.unit
class TestPhase2:
    def test_enrichment_is_added_to_the_whole_message(self) -> None:
        message = FORMATTER.alert(
            offer(),
            kind=AlertKind.PROMOTION,
            link=LINK,
            seller=VERIFIED,
            details=("Resumo: SSD NVMe de 1 TB, leitura de 3.500 MB/s.",),
        )
        assert message.details == ("Resumo: SSD NVMe de 1 TB, leitura de 3.500 MB/s.",)
        assert message.coupon == "Cupom: NV2OFF"  # every Phase 1 part is still there

    def test_ended_offer_comes_first_in_the_details(self) -> None:
        bought = offer("300,00", coupon=None)
        (opportunity,) = find_resale_opportunities(bought, [ITEM], VERIFIED)
        message = FORMATTER.alert(
            bought,
            kind=AlertKind.RESALE_OPPORTUNITY,
            link=LINK,
            resale=opportunity,
            details=("Resumo.",),
            ended=True,
        )
        assert message.details == (
            "Encerrada: esgotou ou o preço subiu.",
            "Revenda: SSD Kingston NV2 1TB",
            "Margem líquida estimada: R$ 65,00 (21,7% sobre a compra)",
            "Resumo.",
        )


@pytest.mark.unit
class TestValidation:
    def test_resale_kind_and_opportunity_go_together(self) -> None:
        bought = offer("300,00")
        (opportunity,) = find_resale_opportunities(bought, [ITEM], VERIFIED)
        with pytest.raises(ValueError, match="Resale Opportunity"):
            FORMATTER.alert(bought, kind=AlertKind.RESALE_OPPORTUNITY, link=LINK)
        with pytest.raises(ValueError, match="Resale Opportunity"):
            FORMATTER.alert(bought, kind=AlertKind.PROMOTION, link=LINK, resale=opportunity)
        with pytest.raises(ValueError, match="this Offer"):
            FORMATTER.alert(
                offer("310,00"), kind=AlertKind.RESALE_OPPORTUNITY, link=LINK, resale=opportunity
            )

    @pytest.mark.parametrize(
        ("kwargs", "error"),
        [
            ({"offer": "offer"}, TypeError),
            ({"kind": "promotion"}, TypeError),
            ({"seller": "verified"}, TypeError),
            ({"details": "Resumo"}, TypeError),
            ({"niche": 5}, TypeError),
            ({"link": ""}, ValueError),
        ],
    )
    def test_invalid_arguments(self, kwargs: dict[str, object], error: type[Exception]) -> None:
        arguments: dict[str, object] = {"offer": offer(), "kind": AlertKind.PROMOTION, "link": LINK}
        arguments.update(kwargs)
        with pytest.raises(error):
            FORMATTER.alert(arguments.pop("offer"), **arguments)  # type: ignore[arg-type]

    def test_a_market_without_a_catalog_is_an_error(self) -> None:
        us = OfferNormalizer(MARKET_US).normalize(
            RawOffer(title="SSD", price="$29.90", source="x", observed_at=T0)
        )
        with pytest.raises(MissingTextError, match="en-US"):
            FORMATTER.alert(us, kind=AlertKind.PROMOTION, link=LINK)


@pytest.mark.unit
class TestCatalog:
    @pytest.mark.parametrize("locale", sorted(CATALOGS))
    def test_every_locale_defines_exactly_every_phrase(self, locale: str) -> None:
        assert set(catalog_for(locale)) == TEXT_KEYS

    def test_unknown_locale(self) -> None:
        with pytest.raises(MissingTextError, match="xx-XX"):
            catalog_for("xx-XX")

    def test_phrase_needs_every_placeholder_and_no_other(self) -> None:
        catalog = catalog_for("pt-BR")
        assert phrase(catalog, "coupon", coupon="X") == "Cupom: X"
        with pytest.raises(MissingTextError, match="coupon"):
            phrase(catalog, "coupon")
        with pytest.raises(MissingTextError, match="needs"):
            phrase(catalog, "ended", extra="x")
        with pytest.raises(MissingTextError, match="nope"):
            phrase(catalog, "nope")

    def test_an_incomplete_catalog_fails_when_the_formatter_is_built(self) -> None:
        catalog = {k: v for k, v in CATALOGS["pt-BR"].items() if k != "ended"}
        with pytest.raises(MissingTextError, match="ended"):
            Formatter({"pt-BR": MappingProxyType(catalog)})
        with pytest.raises(MissingTextError, match="surprise"):
            Formatter({"pt-BR": MappingProxyType({**CATALOGS["pt-BR"], "surprise": "!"})})

    @pytest.mark.parametrize(
        ("value", "shown"),
        [
            ("21.66", "21,7"),
            ("21.65", "21,7"),  # half up
            ("-0.04", "0,0"),  # never "-0,0"
            ("-12.34", "-12,3"),
            ("0", "0,0"),
            ("1234567.89", "1.234.567,9"),
        ],
    )
    def test_percent_text(self, value: str, shown: str) -> None:
        assert percent_text(catalog_for("pt-BR"), Decimal(value)) == shown


@pytest.mark.unit
class TestPriceAnomaly:
    def anomaly(self, seller: SellerReliability = VERIFIED) -> PriceAnomaly:
        return PriceAnomaly(
            offer=offer("149,90", coupon=None),
            median=Money(Decimal("299.90"), "BRL"),
            drop_percent=Decimal("50.0166722240746915638546182060686895631877292430810270090030"),
            samples=7,
            seller=seller,
        )

    def test_an_uncurated_anomaly_shows_its_drop_and_median(self) -> None:
        found = self.anomaly()
        message = FORMATTER.alert(
            found.offer,
            kind=AlertKind.RESALE_OPPORTUNITY,
            link=LINK,
            seller=VERIFIED,
            anomaly=found,
        )
        assert message.warnings == ("Só revenda depois que o produto chegar fisicamente.",)
        assert message.details == (
            "50,0% abaixo da mediana dos preços recentes",
            "Mediana recente: R$ 299,90 (7 preços)",
        )

    def test_a_caution_anomaly_asks_to_check_the_seller(self) -> None:
        found = self.anomaly(CAUTION)
        message = FORMATTER.alert(
            found.offer, kind=AlertKind.RESALE_OPPORTUNITY, link=LINK, anomaly=found
        )
        assert message.warnings[-1] == (
            "Revenda sem alerta automático: confira o vendedor antes de comprar."
        )

    def test_an_alert_is_curated_or_an_anomaly_never_both(self) -> None:
        found = self.anomaly()
        (opportunity,) = find_resale_opportunities(offer("300,00"), [ITEM], VERIFIED)
        with pytest.raises(ValueError, match="not both"):
            FORMATTER.alert(
                found.offer,
                kind=AlertKind.RESALE_OPPORTUNITY,
                link=LINK,
                resale=opportunity,
                anomaly=found,
            )
        with pytest.raises(ValueError, match="this Offer"):
            FORMATTER.alert(
                offer("1,00"), kind=AlertKind.RESALE_OPPORTUNITY, link=LINK, anomaly=found
            )


@pytest.mark.unit
class TestWatchAlerts:
    def _match(self, max_price: Money | None = None) -> WatchMatch:
        rule = WatchRule(
            id="air-force-1",
            name="Nike Air Force 1",
            market=MARKET_BR,
            required_words=("nike", "air force"),
            destinations=("roberto-dm",),
            max_price=max_price,
        )
        return WatchMatch(rule, offer("369,00", coupon=None))

    def test_renders_watch_match_with_and_without_max_price(self) -> None:
        with_cap = self._match(Money(Decimal("450.00"), "BRL"))
        msg_cap = FORMATTER.alert(
            with_cap.offer, kind=AlertKind.WATCH_MATCH, link=LINK, watch=with_cap
        )
        assert msg_cap.kind is AlertKind.WATCH_MATCH
        assert msg_cap.details == ("Alerta: Nike Air Force 1 (até R$ 450,00)",)

        without_cap = self._match(None)
        msg_no_cap = FORMATTER.alert(
            without_cap.offer,
            kind=AlertKind.WATCH_MATCH,
            link=LINK,
            watch=without_cap,
            price_bug=True,
        )
        assert msg_no_cap.details == ("Alerta: Nike Air Force 1",)
        assert msg_no_cap.warnings == ("Possível bug de preço: a loja pode cancelar o pedido.",)

    def test_rejects_mismatched_watch_arguments(self) -> None:
        matched = self._match()
        other = offer("199,90", coupon=None)
        (opportunity,) = find_resale_opportunities(offer("300,00"), [ITEM], VERIFIED)
        with pytest.raises(ValueError, match="WatchMatch"):
            FORMATTER.alert(matched.offer, kind=AlertKind.WATCH_MATCH, link=LINK)
        with pytest.raises(ValueError, match="WatchMatch"):
            FORMATTER.alert(matched.offer, kind=AlertKind.PROMOTION, link=LINK, watch=matched)
        with pytest.raises(ValueError, match="match of this Offer"):
            FORMATTER.alert(other, kind=AlertKind.WATCH_MATCH, link=LINK, watch=matched)
        with pytest.raises(ValueError, match="resale or anomaly"):
            FORMATTER.alert(
                matched.offer,
                kind=AlertKind.WATCH_MATCH,
                link=LINK,
                resale=opportunity,
                watch=matched,
            )


@pytest.mark.unit
def test_a_resale_alert_for_a_price_bug_carries_the_cancellation_warning() -> None:
    bought = offer("300,00", coupon=None)
    (opportunity,) = find_resale_opportunities(bought, [ITEM], VERIFIED)
    message = FORMATTER.alert(
        bought, kind=AlertKind.RESALE_OPPORTUNITY, link=LINK, resale=opportunity, price_bug=True
    )
    assert message.warnings == (
        "Possível bug de preço: a loja pode cancelar o pedido.",
        "Só revenda depois que o produto chegar fisicamente.",
    )
