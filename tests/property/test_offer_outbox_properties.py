"""Hypothesis properties of the Offer Outbox line (issue #149, ADR 0091)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st
from jsonschema import Draft202012Validator, FormatChecker

from uirasu.adapters.offer_outbox_publisher import outbox_line
from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.offer import OfferNormalizer, RawOffer
from uirasu.domain.routing import AlertKind
from uirasu.formatting.formatter import Formatter
from uirasu.ports.publisher import AlertFacts, AlertMessage

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "schemas" / "offer-outbox" / "v1.schema.json").read_text("utf-8"))
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
CURRENCIES = ("BRL", "USD", "EUR", "JPY", "KWD")


@st.composite
def money(draw: st.DrawFn) -> Money:
    """Amounts with up to four decimals, from one minor unit up (ADR 0091)."""
    currency = draw(st.sampled_from(CURRENCIES))
    amount = draw(
        st.decimals(
            min_value=Decimal("0.0001"),
            max_value=Decimal("99999999.9999"),
            places=4,
            allow_nan=False,
            allow_infinity=False,
        )
    )
    value = Money(amount, currency)
    assume(value.amount >= Decimal(1).scaleb(-value.minor_units))
    return value


@pytest.mark.property
@given(
    price=money(),
    kind=st.sampled_from(list(AlertKind)),
    revision=st.integers(min_value=1, max_value=10_000),
    offset=st.integers(min_value=-14 * 60, max_value=14 * 60),
)
def test_every_line_is_valid_and_keeps_the_price_in_whole_minor_units(
    price: Money, kind: AlertKind, revision: int, offset: int
) -> None:
    moment = datetime(2026, 12, 18, 12, 0, tzinfo=UTC).astimezone(
        timezone(timedelta(minutes=offset))
    )
    message = AlertMessage(
        kind=kind,
        title="Produto",
        price=str(price.amount),
        link=None,
        facts=AlertFacts(store="loja", price=price),
    )
    line = outbox_line(
        message,
        publication_id="outbox-" + "f" * 32,
        revision=revision,
        destination_id="video-outbox",
        written_at=moment,
    )
    VALIDATOR.validate(line)
    written = line["facts"]["price"]
    exact = Decimal(written["amount_minor"]).scaleb(-price.minor_units)
    assert (exact, written["currency"]) == (price.quantized().amount, price.currency)
    assert line["written_at"] == "2026-12-18T12:00:00Z"


@pytest.mark.property
@given(
    currency=st.sampled_from(CURRENCIES),
    fraction=st.decimals(
        min_value=Decimal("0.0001"), max_value=Decimal("0.9999"), places=4, allow_nan=False
    ),
)
def test_a_positive_amount_below_one_minor_unit_is_refused(
    currency: str, fraction: Decimal
) -> None:
    one = Decimal(1).scaleb(-Money(Decimal(1), currency).minor_units)
    with pytest.raises(ValueError, match="minor unit"):
        AlertFacts(price=Money(fraction * one, currency))


@pytest.mark.property
@given(
    amount=st.decimals(
        min_value=Decimal("0.0001"),
        max_value=Decimal("99999.9999"),
        places=4,
        allow_nan=False,
        allow_infinity=False,
    )
)
def test_any_price_the_normalizer_accepts_gives_an_alert_and_a_valid_line(amount: Decimal) -> None:
    link = "https://www.kabum.com.br/produto/900001/water-cooler"
    moment = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    offer = OfferNormalizer(MARKET_BR).normalize(
        RawOffer(title="Water Cooler", price=amount, source="example", observed_at=moment, url=link)
    )
    message = Formatter().alert(offer, kind=AlertKind.PROMOTION, link=link)
    assert message.facts is not None
    if amount < Decimal("0.01"):
        assert message.facts.price is None  # left out, never a stopped alert
    else:
        assert message.facts.price == offer.price
    VALIDATOR.validate(
        outbox_line(
            message,
            publication_id="outbox-" + "e" * 32,
            revision=1,
            destination_id="video-outbox",
            written_at=moment,
        )
    )


@pytest.mark.property
@given(store=st.text(alphabet="abcdefghij-", min_size=1, max_size=1200))
def test_any_store_the_normalizer_accepts_gives_an_alert(store: str) -> None:
    link = "https://www.kabum.com.br/produto/900001/water-cooler"
    moment = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    offer = OfferNormalizer(MARKET_BR).normalize(
        RawOffer(
            title="Water Cooler",
            price="99,90",
            source="example",
            observed_at=moment,
            url=link,
            store=store,
        )
    )
    message = Formatter().alert(offer, kind=AlertKind.PROMOTION, link=link)
    assert message.facts is not None
    assert message.facts.store == (store if len(store) <= 1000 else None)
