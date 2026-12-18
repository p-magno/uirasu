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
from uirasu.domain.money import Money
from uirasu.domain.routing import AlertKind
from uirasu.ports.publisher import AlertFacts, AlertMessage

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "schemas" / "offer-outbox" / "v1.schema.json").read_text("utf-8"))
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
CURRENCIES = ("BRL", "USD", "EUR", "JPY", "KWD")


@st.composite
def money(draw: st.DrawFn) -> Money:
    """Positive amounts with up to four decimals, worth at least one minor unit once rounded."""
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
    assume(value.quantized().is_positive)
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
