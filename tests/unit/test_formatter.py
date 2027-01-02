"""Exact output of the Formatter for each alert kind and Phase 2 edits (issue #26)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from types import MappingProxyType
from zoneinfo import ZoneInfo

import pytest

from uirasu.domain.anomaly import PriceAnomaly
from uirasu.domain.classification import Perk, PerkKind
from uirasu.domain.coupon import Coupon
from uirasu.domain.money import MARKET_BR, MARKET_US, Money
from uirasu.domain.offer import Offer, OfferNormalizer, RawOffer
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.domain.resale import CuratedItem, find_resale_opportunities
from uirasu.domain.routing import AlertKind
from uirasu.domain.seller import ReliabilityLevel, SellerReliability
from uirasu.domain.shopper_action import (
    ShopperAction,
    ShopperActionKind,
    ShopperActionReason,
)
from uirasu.domain.url import CanonicalUrl
from uirasu.domain.watch import WatchMatch, WatchRule
from uirasu.formatting.catalog import CATALOGS, TEXT_KEYS, MissingTextError, catalog_for, phrase
from uirasu.formatting.formatter import Formatter, percent_text
from uirasu.ports.publisher import AlertFacts, AlertMessage

T0 = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
SAO_PAULO = ZoneInfo("America/Sao_Paulo")
LINK = "https://www.amazon.com.br/dp/B0BBWH1R8H"
VERIFIED = SellerReliability(ReliabilityLevel.VERIFIED, "official store")
CAUTION = SellerReliability(ReliabilityLevel.CAUTION, "rating 4.0 below floor 4.5")
UNREPORTED = SellerReliability(ReliabilityLevel.UNREPORTED, "no seller data")
FORMATTER = Formatter()
PRICE_BUG = (
    "Possível bug de preço: pode ser erro do anúncio, ou a loja pode cancelar e devolver o valor. "
    "Confira no site."
)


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
            facts=AlertFacts(store="amazon", price=brl("299.90")),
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
            PRICE_BUG,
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
class TestCouponMessages:
    """A Coupon message carries its facts only, never the channel's text (ADR 0070, ADR 0071)."""

    def test_an_amount_coupon_shows_its_facts_only(self) -> None:
        coupon = Coupon("mercado_livre", "AOPLFFKWFJIOQWFN", brl("30.00"), brl("299.00"))
        message = FORMATTER.coupon(coupon, link="https://www.mercadolivre.com.br/cupons")
        assert message == AlertMessage(
            kind=AlertKind.COUPON,
            title="Cupom Mercado Livre",
            price="R$ 30 OFF",
            link="https://www.mercadolivre.com.br/cupons",
            coupon="Cupom: AOPLFFKWFJIOQWFN",
            details=("Em compras acima de R$ 299,00",),
            facts=AlertFacts(store="mercado_livre"),
        )

    def test_a_percentage_coupon_shows_its_cap_and_validity(self) -> None:
        valid_until = datetime(2026, 12, 20, 23, 59, tzinfo=SAO_PAULO)
        coupon = Coupon(
            "mercado_livre",
            "7HCMELI",
            Decimal("15"),
            brl("150.00"),
            brl("50.00"),
            valid_until,
        )
        message = FORMATTER.coupon(coupon, link=None)
        assert (message.kind, message.title, message.price, message.link) == (
            AlertKind.COUPON,
            "Cupom Mercado Livre",
            "15% OFF",
            None,
        )
        assert message.coupon == "Cupom: 7HCMELI"
        assert message.details == (
            "Em compras acima de R$ 150,00",
            "Desconto máximo de R$ 50,00",
            "Válido até 20/12 às 23h59",
        )
        assert message.warnings == ()

    def test_an_ended_coupon_carries_the_ended_warning(self) -> None:
        coupon = Coupon("shopee", "ABCD12", brl("20.00"))
        message = FORMATTER.coupon(coupon, link=None, ended=True)
        assert message.warnings == ("Encerrado: o cupom acabou ou venceu.",)

    @pytest.mark.parametrize(
        ("store", "title"),
        [
            ("mercado_livre", "Cupom Mercado Livre"),
            ("amazon", "Cupom Amazon"),
            ("kabum", "Cupom KaBuM!"),
            ("magalu", "Cupom Magalu"),
            ("shopee", "Cupom Shopee"),
            ("ifood", "Cupom iFood"),
        ],
    )
    def test_each_store_has_its_display_name(self, store: str, title: str) -> None:
        message = FORMATTER.coupon(Coupon(store, "ABCD12", brl("10.00")), link=None)
        assert message.title == title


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

    def test_coupon_phrases_are_in_the_catalog(self) -> None:
        assert {
            "coupon_title",
            "coupon_amount",
            "coupon_percent",
            "coupon_minimum",
            "coupon_cap",
            "coupon_valid_until",
            "coupon_ended",
        } <= set(catalog_for("pt-BR"))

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
        assert msg_no_cap.warnings == (PRICE_BUG,)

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
        PRICE_BUG,
        "Só revenda depois que o produto chegar fisicamente.",
    )


@pytest.mark.unit
class TestPriceBugWarning:
    """One phrase, in the channel and in a personal alert (ADR 0117)."""

    CAPTION = 1024  # Telegram's limit for the caption of a photo, in UTF-16 units

    @staticmethod
    def _offer(letter: str) -> Offer:
        title = ("Placa " + letter * 300)[:300]  # the longest title and coupon an Offer takes
        return replace(offer("4,90", coupon=letter * 300), title=title)

    @staticmethod
    def _units(message: AlertMessage) -> int:
        """The lines of a caption: the link is a button, and the store shares the niche line."""
        lines = [message.title, message.price, message.coupon, f"Example Store · {message.niche}"]
        lines += [message.seller, *(f"⚠️ {text}" for text in message.warnings)]
        return len("\n".join(filter(None, lines)).encode("utf-16-le")) // 2

    def _alert(self, letter: str, kind: AlertKind) -> AlertMessage:
        return FORMATTER.alert(
            self._offer(letter),
            kind=kind,
            link=LINK,
            seller=CAUTION,
            niche="hardware",
            price_bug=True,
        )

    @pytest.mark.parametrize("kind", [AlertKind.PROMOTION, AlertKind.POSSIBLE_PRICE_BUG])
    def test_it_comes_first_and_fits_with_the_longest_title_and_coupon(
        self, kind: AlertKind
    ) -> None:
        message = self._alert("Ç", kind)
        assert message.warnings[0] == PRICE_BUG  # a Publisher that cuts the end keeps it longest
        assert message.warnings.count(PRICE_BUG) == 1
        assert self._units(message) <= self.CAPTION

    def test_only_a_name_and_a_coupon_full_of_emoji_pass_the_limit(self) -> None:
        # An emoji is one character for an Offer and two units for Telegram. What does not fit is
        # the Publisher's to cut (ADR 0117, known limits).
        assert self._units(self._alert("\N{FIRE}", AlertKind.PROMOTION)) > self.CAPTION

    def test_a_marked_promotion_carries_only_this_line(self) -> None:
        plain = FORMATTER.alert(offer(), kind=AlertKind.PROMOTION, link=LINK)
        marked = FORMATTER.alert(offer(), kind=AlertKind.PROMOTION, link=LINK, price_bug=True)
        assert marked == replace(plain, warnings=(PRICE_BUG,))


@pytest.mark.unit
class TestCouponMessageEdges:
    def test_an_amount_with_cents_keeps_them(self) -> None:
        message = FORMATTER.coupon(Coupon("shopee", "ABCD12", brl("12.50")), link=None)
        assert message.price == "R$ 12,50 OFF"

    def test_a_fractional_percentage_uses_the_decimal_comma(self) -> None:
        message = FORMATTER.coupon(Coupon("shopee", "ABCD12", Decimal("12.5")), link=None)
        assert message.price == "12,5% OFF"

    def test_only_a_coupon_is_accepted(self) -> None:
        with pytest.raises(TypeError, match="Coupon"):
            FORMATTER.coupon("ABCD12", link=None)  # type: ignore[arg-type]


class TestShopperAction:
    """ADR 0088: the action becomes the link, and a stale offer warns."""

    OFFER = Offer(
        "Tênis exemplo",
        Money(Decimal("199.90"), "BRL"),
        MARKET_BR,
        ProductKey(ProductKeyKind.NATIVE, "example:123"),
        "synthetic",
        datetime(2026, 12, 17, 12, 0, tzinfo=UTC),
    )
    LINK = "https://www.example-store.com.br/p/123"

    def test_a_stale_action_adds_one_warning(self) -> None:
        stale = ShopperAction(self.LINK, ShopperActionKind.PRODUCT, ShopperActionReason.STALE)
        message = Formatter().alert(
            self.OFFER, kind=AlertKind.PROMOTION, link=self.LINK, action=stale
        )
        assert message.action == stale
        assert message.warnings.count(phrase(CATALOGS["pt-BR"], "stale_offer")) == 1

    def test_the_reason_of_a_doubtful_title_is_shown_as_it_came(self) -> None:
        """Plain text: the Publisher escapes what its own format needs."""
        reason = 'preço sem "R$" & {x} <b>*_[grátis](u)'
        doubtful = replace(self.OFFER, personal_only=True, personal_only_reason=reason)
        message = Formatter().alert(doubtful, kind=AlertKind.PROMOTION, link=self.LINK)
        assert message.warnings == (f"Título duvidoso: {reason}.",)

    def test_only_the_personal_line_says_that_the_item_of_the_price_is_unknown(self) -> None:
        listed = replace(self.OFFER, price_item_unknown=True)
        assert FORMATTER.price_item_warnings(listed) == (
            "Post com vários produtos: confira o preço deste",
        )
        assert FORMATTER.price_item_warnings(self.OFFER) == ()
        for kind in (AlertKind.PROMOTION, AlertKind.POSSIBLE_PRICE_BUG):
            assert FORMATTER.alert(listed, kind=kind, link=self.LINK) == FORMATTER.alert(
                self.OFFER, kind=kind, link=self.LINK
            )

    def test_a_fresh_action_adds_no_warning(self) -> None:
        fresh = ShopperAction(
            self.LINK, ShopperActionKind.PRODUCT, ShopperActionReason.NO_OFFICIAL_CART
        )
        message = Formatter().alert(
            self.OFFER, kind=AlertKind.PROMOTION, link=self.LINK, action=fresh
        )
        assert message.warnings == ()
        assert message.link == self.LINK

    def test_a_cart_action_replaces_the_link(self) -> None:
        cart = "https://www.example-store.com.br/cart/add?id=123"
        action = ShopperAction(cart, ShopperActionKind.CART, ShopperActionReason.OFFICIAL_CART)
        message = Formatter().alert(
            self.OFFER, kind=AlertKind.PROMOTION, link=self.LINK, action=action
        )
        assert message.link == cart


@pytest.mark.unit
class TestAlertFacts:
    """Every Offer and Coupon message carries its structured facts (ADR 0091)."""

    def test_a_resale_alert_carries_the_expected_resale_price_as_reference(self) -> None:
        found = find_resale_opportunities(offer(), [ITEM], VERIFIED)[0]
        message = FORMATTER.alert(
            offer(), kind=AlertKind.RESALE_OPPORTUNITY, link=LINK, seller=VERIFIED, resale=found
        )
        assert message.facts == AlertFacts(
            store="amazon", price=brl("299.90"), reference_price=brl("450.00")
        )

    def test_an_anomaly_alert_carries_its_median(self) -> None:
        found = TestPriceAnomaly().anomaly()
        message = FORMATTER.alert(
            found.offer, kind=AlertKind.RESALE_OPPORTUNITY, link=LINK, anomaly=found
        )
        assert message.facts == AlertFacts(
            store="amazon", price=brl("149.90"), median_price=brl("299.90")
        )

    def test_a_perk_carries_no_facts(self) -> None:
        perk = Perk("Jogo grátis", CanonicalUrl.parse(LINK), PerkKind.FREE_GAME)
        assert FORMATTER.perk(perk, link=LINK, niche="hardware").facts is None

    @pytest.mark.parametrize(
        ("field", "value", "error"),
        [
            ("store", " ", ValueError),
            ("price", Decimal("1"), TypeError),
            ("reference_price", brl("0.00"), ValueError),
            ("median_price", brl("-1.00"), ValueError),
            ("price", brl("0.004"), ValueError),
            ("price", brl("0.009"), ValueError),
            ("median_price", Money(Decimal("0.9"), "JPY"), ValueError),
        ],
    )
    def test_invalid_facts_are_refused(self, field: str, value: object, error: type) -> None:
        with pytest.raises(error):
            AlertFacts(**{field: value})  # type: ignore[arg-type]

    def test_one_minor_unit_is_the_smallest_fact(self) -> None:
        assert AlertFacts(price=brl("0.01")).price == brl("0.01")
        assert AlertFacts(price=Money(Decimal("1"), "JPY")).price is not None

    def test_a_price_below_one_centavo_is_left_out_of_the_facts(self) -> None:
        tiny = offer(price="0,005")  # the normalizer accepts it; AlertFacts does not
        message = FORMATTER.alert(tiny, kind=AlertKind.PROMOTION, link=LINK)
        assert message.price == "R$ 0,01"  # the same text as before the facts existed
        assert message.facts == AlertFacts(store="amazon")

    def test_a_median_below_one_centavo_is_left_out_of_the_facts(self) -> None:
        tiny = offer(price="0,001")
        anomaly = PriceAnomaly(tiny, brl("0.009"), Decimal("88.89"), 7, VERIFIED)
        message = FORMATTER.alert(
            tiny, kind=AlertKind.RESALE_OPPORTUNITY, link=LINK, anomaly=anomaly
        )
        assert message.facts == AlertFacts(store="amazon")

    def test_a_reference_below_one_centavo_is_left_out_of_the_facts(self) -> None:
        found = find_resale_opportunities(offer(), [ITEM], VERIFIED)[0]
        tiny = replace(found, item=replace(ITEM, expected_resale_price=brl("0.009")))
        message = FORMATTER.alert(
            offer(), kind=AlertKind.RESALE_OPPORTUNITY, link=LINK, seller=VERIFIED, resale=tiny
        )
        assert message.facts == AlertFacts(store="amazon", price=brl("299.90"))

    def test_a_store_too_long_for_the_facts_is_left_out(self) -> None:
        long_store = "s" * 1001  # the normalizer accepts it; AlertFacts takes up to 1000
        offer_with_store = OfferNormalizer(MARKET_BR).normalize(
            RawOffer(
                title="SSD Kingston NV2 1TB",
                price="299,90",
                source="example",
                observed_at=T0,
                url=LINK,
                store=long_store,
            )
        )
        assert offer_with_store.store == long_store
        message = FORMATTER.alert(offer_with_store, kind=AlertKind.PROMOTION, link=LINK)
        assert message.price == "R$ 299,90"
        assert message.facts == AlertFacts(price=brl("299.90"))

    def test_a_store_of_1000_characters_is_kept(self) -> None:
        store = "s" * 1000
        offer_with_store = OfferNormalizer(MARKET_BR).normalize(
            RawOffer(
                title="SSD Kingston NV2 1TB",
                price="299,90",
                source="example",
                observed_at=T0,
                url=LINK,
                store=store,
            )
        )
        message = FORMATTER.alert(offer_with_store, kind=AlertKind.PROMOTION, link=LINK)
        assert message.facts == AlertFacts(store=store, price=brl("299.90"))

    def test_a_message_refuses_facts_of_another_type(self) -> None:
        with pytest.raises(TypeError, match="facts"):
            AlertMessage(
                kind=AlertKind.PROMOTION,
                title="t",
                price="p",
                link=None,
                facts={},  # type: ignore[arg-type]
            )
