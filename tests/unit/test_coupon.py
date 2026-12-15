"""Unit tests for Coupon parsing and store coupon pages (ADR 0070, ADR 0071, issue #192)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from uirasu.domain import coupon as coupon_domain
from uirasu.domain.money import Money

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 15, 3, 0, tzinfo=UTC)
SAO_PAULO = ZoneInfo("America/Sao_Paulo")


def _brl(value: str) -> Money:
    return Money(Decimal(value), "BRL")


def _one(text: str) -> coupon_domain.Coupon:
    coupons = coupon_domain.parse_coupons(text, posted_at=T0)
    assert len(coupons) == 1
    return coupons[0]


class TestParseCoupons:
    """The Coupon keeps only the facts read from the post text."""

    def test_reads_a_marketplace_coupon_with_emoji_and_a_link(self) -> None:
        text = (
            "🔥 Cupom Mercado Livre\n\n"
            "💸 R$ 30 OFF acima de R$ 299\n"
            "🎟️ Cupom: AOPLFFKWFJIOQWFN\n\n"
            "✅ Resgate aqui\n"
            "https://meli.la/x"
        )
        coupon = _one(text)
        assert coupon.store == "mercado_livre"
        assert coupon.code == "AOPLFFKWFJIOQWFN"
        assert coupon.discount == _brl("30.00")
        assert coupon.minimum == _brl("299.00")
        assert coupon.cap is None
        assert coupon.valid_until is None

    def test_reads_discount_and_minimum_on_the_same_line(self) -> None:
        text = (
            "Cupom Mercado Livre\n\n"
            "R$ 100 OFF em R$ 799: MELIMAIS\n\n"
            "-Resgate aqui: https://mercadolivre.com/sec/x"
        )
        coupon = _one(text)
        assert coupon.code == "MELIMAIS"
        assert coupon.discount == _brl("100.00")
        assert coupon.minimum == _brl("799.00")

    def test_keeps_the_cap_of_a_percentage_discount(self) -> None:
        text = "🔥 Cupons Mercado Livre\n\n🎟 15% OFF acima de R$ 150, limite R$ 50: 7HCMELI"
        coupon = _one(text)
        assert coupon.store == "mercado_livre"
        assert coupon.code == "7HCMELI"
        assert coupon.discount == Decimal("15")
        assert coupon.minimum == _brl("150.00")
        assert coupon.cap == _brl("50.00")

    def test_reads_a_shopee_coupon_with_a_link(self) -> None:
        text = (
            "Cupom Shopee\n\n"
            "R$ 20 OFF em R$ 60: 4L3GR14S3MF1M\n\n"
            "Resgate aqui\n"
            "https://s.shopee.com.br/x"
        )
        coupon = _one(text)
        assert coupon.store == "shopee"
        assert coupon.code == "4L3GR14S3MF1M"
        assert coupon.discount == _brl("20.00")
        assert coupon.minimum == _brl("60.00")

    def test_reads_magalu_from_its_alias(self) -> None:
        text = "Cupom Magalu WhatsApp\n\nR$ 500 OFF em R$ 1000: CUPOM500SURPRESA"
        coupon = _one(text)
        assert coupon.store == "magalu"
        assert coupon.code == "CUPOM500SURPRESA"
        assert coupon.discount == _brl("500.00")
        assert coupon.minimum == _brl("1000.00")

    def test_reads_ifood_and_knows_which_stores_have_a_coupon_page(self) -> None:
        coupon = _one("Cupom iFood Restaurantes R$ 12 OFF: BFFOMEON")
        assert coupon.store == "ifood"
        assert coupon.code == "BFFOMEON"
        assert coupon.discount == _brl("12.00")
        assert coupon_domain.coupon_page("ifood") is None
        assert (
            str(coupon_domain.coupon_page("mercado_livre"))
            == "https://www.mercadolivre.com.br/cupons"
        )
        assert coupon_domain.coupon_page("shopee") is None

    def test_ignores_a_store_outside_the_alias_table(self) -> None:
        assert coupon_domain.parse_coupons("Cupom Lojinha X R$ 10 OFF: ABCD12", posted_at=T0) == ()

    def test_drops_a_shopee_coupon_without_a_code(self) -> None:
        text = "Cupom Shopee\n\nR$ 10 OFF\n\nResgate aqui\nhttps://s.shopee.com.br/x"
        assert coupon_domain.parse_coupons(text, posted_at=T0) == ()

    @pytest.mark.parametrize(
        "text",
        [
            "🎁 SORTEIO no nosso Discord! Entre: https://discord.gg/x",
            "Entre no nosso grupo VIP: https://t.me/+x",
            "Resgate até às 23h59 e use após meia-noite\n1. Entre no APP",
        ],
    )
    def test_never_publishes_raffles_invitations_or_channel_announcements(self, text: str) -> None:
        assert coupon_domain.parse_coupons(text, posted_at=T0) == ()

    def test_reads_two_coupons_in_text_order(self) -> None:
        text = "Cupons Mercado Livre\n\nR$ 30 OFF em R$ 299: AAA111\nR$ 50 OFF em R$ 499: BBB222"
        coupons = coupon_domain.parse_coupons(text, posted_at=T0)
        assert [(c.code, c.discount, c.minimum) for c in coupons] == [
            ("AAA111", _brl("30.00"), _brl("299.00")),
            ("BBB222", _brl("50.00"), _brl("499.00")),
        ]

    def test_drops_a_coupon_without_a_discount(self) -> None:
        assert coupon_domain.parse_coupons("Cupom Mercado Livre: ABC123", posted_at=T0) == ()


class TestCouponValidity:
    """A written validity is read in São Paulo time, from the post time."""

    def test_reads_a_written_date_in_sao_paulo_time(self) -> None:
        text = (
            "Cupom Mercado Livre\n\nR$ 30 OFF acima de R$ 299: AOPLFFKWFJIOQWFN\n\nVálido até 20/12"
        )
        coupon = _one(text)
        assert coupon.valid_until is not None
        assert coupon.valid_until.utcoffset() is not None
        local = coupon.valid_until.astimezone(SAO_PAULO)
        assert local.date() == date(2026, 12, 20)
        assert (local.hour, local.minute) == (23, 59)

    def test_reads_a_written_time_in_sao_paulo_time(self) -> None:
        text = "Cupom Shopee\n\nR$ 20 OFF em R$ 60: 4L3GR14S3MF1M\n\nResgate até 23h59"
        coupon = _one(text)
        assert coupon.valid_until is not None
        assert coupon.valid_until.utcoffset() is not None
        local = coupon.valid_until.astimezone(SAO_PAULO)
        assert local.date() == date(2026, 12, 15)
        assert (local.hour, local.minute) == (23, 59)

    def test_without_a_written_validity_it_stays_open(self) -> None:
        text = "Cupom Mercado Livre\n\nR$ 30 OFF acima de R$ 299: AOPLFFKWFJIOQWFN"
        assert _one(text).valid_until is None


class TestRealFormats:
    """Formats measured on 30 days of real coupon posts (2026-12-15)."""

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            (
                "Cupom Mercado Livre\n\n10% OFF em R$ 79, Limite de R$ 100 OFF: OFFHOJENOML",
                [("OFFHOJENOML", Decimal("10"), "79.00", "100.00")],
            ),
            (
                "Cupom Amazon\n\n25% OFF adicional, limitado a R$ 500.00: 25BF26PRIME",
                [("25BF26PRIME", Decimal("25"), None, "500.00")],
            ),
            (
                "Cupom Mercado Livre\n\nR$ 200 OFF em R$ 1.599 em CELL, PC E TECH: MELIS0",
                [("MELIS0", "200.00", "1599.00", None)],
            ),
            (
                "Cupom Mercado Livre\n\n15% OFF, Limite de R$ 40 OFF: LOJASOFICIAIS1911,  MODA1911",
                [
                    ("LOJASOFICIAIS1911", Decimal("15"), None, "40.00"),
                    ("MODA1911", Decimal("15"), None, "40.00"),
                ],
            ),
            (
                "Cupom Mercado Livre em Produtos Apple\n\nR$300 OFF em R$301 - DESCONTABF300",
                [("DESCONTABF300", "300.00", "301.00", None)],
            ),
            (
                "Cupom Mercado Livre\n\nMELIO7N - R$ 25 OFF acima de R$ 159",
                [("MELIO7N", "25.00", "159.00", None)],
            ),
            (
                "🔥 Cupom Kabum em Placa de Vídeo 20% OFF\n\n-Cupom ULTIMACHAMADABF",
                [("ULTIMACHAMADABF", Decimal("20"), None, None)],
            ),
            (
                "Cupom KaBuM em SSDs selecionados - 10% OFF\n\n-CUPOM: DOMINGUEIRA\n\n-Ativo",
                [("DOMINGUEIRA", Decimal("10"), None, None)],
            ),
        ],
    )
    def test_reads_the_facts(self, text: str, expected: list[tuple[object, ...]]) -> None:
        def money(value: object) -> object:
            return _brl(value) if isinstance(value, str) else value

        got = coupon_domain.parse_coupons(text, posted_at=T0)
        assert [(c.code, c.discount, c.minimum, c.cap) for c in got] == [
            (code, money(disc), money(minimum), money(cap)) for code, disc, minimum, cap in expected
        ]

    @pytest.mark.parametrize(
        "text",
        [
            "🔥 Cupom Shopee 50% Cashback em moedas, limitado a 1000 moedas\n\n🎟 Cupom: LAURINHO",
            "cupom de 20% esgotou",
            "Cupom Mercado Livre\n\nhttps://www.mercadopago.com.br/campanha/x",
            "🔥 Cupom Shopee\n\n🎟️ R$ 30 OFF acima de R$ 299\n🎟️ R$ 90 OFF acima de R$ 899",
            "Cupom Kabum 10% OFF em Selecionados: KABUM",  # a store name is never a code
            "Cupom Mercado Livre\n\nR$ 30 OFF: SORTEIO",  # nor a raffle word
            "🔥 Cupom Kabum\n\n10% OFF\n\n-CUPOM: KABUM",
            "Cupom Shopee\n\nR$ 0 OFF em R$ 60: ABCD12",
            "Cupom Shopee\n\n0% OFF: ABCD12",
            "Cupom Shopee\n\nR$ 1.2.3 OFF: ABCD12",
            "Cupom Shopee\n\nR$ 20 OFF em R$ 60: AB/C",  # a piece of a link is never a code
        ],
    )
    def test_without_a_code_and_a_discount_there_is_no_coupon(self, text: str) -> None:
        assert coupon_domain.parse_coupons(text, posted_at=T0) == ()

    def test_a_code_repeated_in_the_post_is_one_coupon(self) -> None:
        text = "Cupom Shopee\n\nR$ 20 OFF em R$ 60: ABCD12\nR$ 20 OFF em R$ 60: ABCD12"
        assert len(coupon_domain.parse_coupons(text, posted_at=T0)) == 1

    def test_an_amount_discount_has_no_cap(self) -> None:
        text = "Cupom Shopee\n\nR$ 20 OFF em R$ 60, limite de R$ 10: ABCD12"
        assert _one(text).cap is None


class TestValidityEdges:
    def test_a_date_early_next_year_is_next_year(self) -> None:
        text = "Cupom Shopee\n\nR$ 20 OFF em R$ 60: ABCD12\n\nVálido até 05/01"
        valid = _one(text).valid_until
        assert valid is not None
        assert valid.astimezone(SAO_PAULO).date() == date(2027, 1, 5)

    @pytest.mark.parametrize("written", ["Válido até 31/02", "Resgate até 25h99"])
    def test_an_impossible_validity_is_ignored(self, written: str) -> None:
        assert _one(f"Cupom Shopee\n\nR$ 20 OFF em R$ 60: ABCD12\n\n{written}").valid_until is None


class TestCouponChecks:
    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"store": "lojinha"}, "store"),
            ({"code": "ab"}, "code"),
            ({"discount": Money(Decimal("-1"), "BRL")}, "positive BRL"),
            ({"discount": Money(Decimal("5"), "USD")}, "positive BRL"),
            ({"cap": _brl("10")}, "only a percentage"),
            ({"discount": Decimal("0")}, "percentage"),
            ({"discount": Decimal("101")}, "percentage"),
            ({"discount": Decimal("10"), "cap": _brl("0")}, "cap"),
            ({"minimum": _brl("0")}, "minimum"),
            ({"valid_until": datetime(2026, 12, 20)}, "valid_until"),
        ],
    )
    def test_invalid_facts(self, kwargs: dict[str, object], message: str) -> None:
        facts: dict[str, object] = {"store": "shopee", "code": "ABCD12", "discount": _brl("10")}
        facts.update(kwargs)
        with pytest.raises(ValueError, match=message):
            coupon_domain.Coupon(**facts)  # type: ignore[arg-type]

    def test_discount_type(self) -> None:
        with pytest.raises(TypeError, match="discount"):
            coupon_domain.Coupon("shopee", "ABCD12", 10)  # type: ignore[arg-type]

    def test_key_and_inputs(self) -> None:
        coupon = _one("Cupom Shopee\n\nR$ 20 OFF em R$ 60: ABCD12")
        assert coupon_domain.coupon_key(coupon) == ("shopee", "ABCD12")
        with pytest.raises(TypeError, match="text"):
            coupon_domain.parse_coupons(None, posted_at=T0)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="posted_at"):
            coupon_domain.parse_coupons("x", posted_at=datetime(2026, 12, 15))


class TestSaysEnded:
    @pytest.mark.parametrize(
        "text",
        ["❌ ESGOTADO", "cupom esgotou já", "Expirou", "Não funciona mais", "encerrada", "acabou"],
    )
    def test_end_signals(self, text: str) -> None:
        assert coupon_domain.says_ended(text)

    @pytest.mark.parametrize(
        "text", ["Resgate até 23h59", "corre antes que acabe", "funcionou aqui!", "comprei"]
    )
    def test_not_end_signals(self, text: str) -> None:
        assert not coupon_domain.says_ended(text)

    def test_only_text(self) -> None:
        with pytest.raises(TypeError, match="text"):
            coupon_domain.says_ended(None)  # type: ignore[arg-type]


def test_a_written_time_already_passed_that_day_means_the_next_day() -> None:
    late = datetime(2026, 12, 16, 2, 0, tzinfo=UTC)  # 23:00 of 15/12 in São Paulo
    coupon = coupon_domain.parse_coupons(
        "Cupom Shopee\n\nR$ 20 OFF em R$ 60: ABCD12\n\nVálido até 01h", posted_at=late
    )[0]
    assert coupon.valid_until is not None
    local = coupon.valid_until.astimezone(SAO_PAULO)
    assert (local.date(), local.hour) == (date(2026, 12, 16), 1)


class TestEndedCodes:
    def test_nothing_ended(self) -> None:
        assert coupon_domain.ended_codes("funcionou!", ["AAA111"]) is None

    def test_ended_without_naming_a_code(self) -> None:
        assert coupon_domain.ended_codes("acabou", ["AAA111", "BBB222"]) == frozenset()

    def test_only_codes_named_on_an_ended_line_and_as_whole_words(self) -> None:
        text = "AAAA ainda funciona\no AAAAB esgotou e o bbb222 também esgotou"
        assert coupon_domain.ended_codes(text, ["AAAA", "AAAAB", "BBB222"]) == {"AAAAB", "BBB222"}
