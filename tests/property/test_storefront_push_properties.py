"""Hypothesis properties of the Storefront push (issue #142, ADR 0110)."""

from __future__ import annotations

import asyncio
import itertools
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from jsonschema import Draft202012Validator, FormatChecker

from uirasu.adapters.storefront_publisher import MAX_BODY_BYTES, MAX_REVISION, StorefrontPublisher
from uirasu.domain.money import Money
from uirasu.domain.routing import AlertKind, Destination, DestinationKind
from uirasu.ports.http_client import HttpRequest, HttpResponse
from uirasu.ports.publisher import AlertFacts, AlertMessage, MessageRejectedError

SCHEMA = json.loads(
    (Path(__file__).resolve().parents[2] / "schemas/storefront-push/v1.schema.json").read_text(
        "utf-8"
    )
)
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
PAGE = Destination(
    "storefront", DestinationKind.THIRD_PARTY, "storefront", "https://storefront.example"
)
T0 = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


class Accepting:
    """An HttpClient that keeps every body and accepts it."""

    def __init__(self) -> None:
        self.bodies: list[bytes] = []

    async def fetch(self, request: HttpRequest) -> HttpResponse:
        assert request.body is not None
        self.bodies.append(request.body)
        revision = json.loads(request.body)["revision"]
        answer = json.dumps({"status": "applied", "revision": revision}).encode()
        return HttpResponse(200, {}, answer, request.url)


# Any character, lone surrogates included: the port accepts them all.
characters = st.characters(exclude_categories=())
short = st.text(characters, min_size=1, max_size=30).filter(lambda text: bool(text.strip()))
longest = st.builds(lambda c: c * 1000, st.sampled_from('aé€🦅\x01"\\'))
texts = short | longest
urls = st.sampled_from(
    [
        "https://shop.example/p/42",
        "https://shop.example/ção?q=🦅",
        "http://shop.example/p",
        "https://shop.example/a b",
        "https://shop.example/a\n",
        "https://user:pw@shop.example/",
        "https://192.0.2.1/p",
        "https://shop.example/" + "x" * 979,
    ]
)
money = st.builds(
    Money,
    st.decimals(min_value=Decimal(1), max_value=Decimal("1e40"), allow_nan=False),
    st.sampled_from(["BRL", "JPY", "KWD"]),
)
optional_money = st.none() | money


@st.composite
def messages(draw: st.DrawFn) -> AlertMessage:
    link = draw(st.none() | urls | texts)
    preview = None if link is None else draw(st.none() | (urls | texts).filter(lambda u: u != link))
    facts = st.builds(
        AlertFacts,
        store=st.none() | texts | st.sampled_from(["mercado_livre", "amazon", "a_-b", "x" * 32]),
        price=optional_money,
        reference_price=optional_money,
        median_price=optional_money,
    )
    return AlertMessage(
        kind=draw(
            st.sampled_from(["promotion", "possible_price_bug", "coupon", "perk"]).map(AlertKind)
        ),
        title=draw(texts),
        price=draw(texts),
        link=link,
        coupon=draw(st.none() | texts),
        niche=draw(st.none() | texts),
        seller=draw(st.none() | texts),
        warnings=tuple(draw(st.lists(texts, max_size=4))),
        details=tuple(draw(st.lists(texts, max_size=4))) * draw(st.sampled_from([1, 1, 40, 80])),
        facts=draw(st.none() | facts),
        preview_url=preview,
    )


@pytest.mark.property
@settings(max_examples=300, deadline=None)
@given(message=messages())
def test_any_message_of_the_port_fits_the_contract_or_is_rejected(message: AlertMessage) -> None:
    page = Accepting()
    publisher = StorefrontPublisher("invented-" * 5, page, clock=lambda: T0)
    try:
        asyncio.run(publisher.publish(PAGE, message))
    except MessageRejectedError:
        assert page.bodies == []
        return
    (body,) = page.bodies
    assert len(body) <= MAX_BODY_BYTES
    push = json.loads(body.decode("utf-8"))
    VALIDATOR.validate(push)
    assert (push["title"], push["link"]) == (message.title, message.link)
    assert push["details"] == list(message.details)


@pytest.mark.property
@settings(deadline=None)
@given(
    steps=st.lists(st.integers(min_value=-(10**9), max_value=10**9), min_size=1, max_size=20),
    micro=st.booleans(),
)
def test_revisions_always_grow_whatever_the_clock_does(steps: list[int], micro: bool) -> None:
    now = [T0]
    page = Accepting()
    publisher = StorefrontPublisher("invented-" * 5, page, clock=lambda: now[0])
    message = AlertMessage(AlertKind.PROMOTION, "Produto", "R$ 1,00", None)

    async def scenario() -> None:
        publication_id = await publisher.publish(PAGE, message)
        for step in steps:
            now[0] += timedelta(microseconds=step) if micro else timedelta(seconds=step / 30)
            await publisher.edit(publication_id, message)

    asyncio.run(scenario())
    revisions = [json.loads(body)["revision"] for body in page.bodies]
    assert all(1 <= a < b <= MAX_REVISION for a, b in itertools.pairwise(revisions))
