"""The Offer Outbox Publisher writes schema-valid JSON Lines (issue #149, ADR 0054, ADR 0091).

Every line the Publisher writes is checked against the published schema file
(``schemas/offer-outbox/v1.schema.json``). The reader side (the owner's video project) runs its
own contract tests against the same schema version once its repository exists.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import ValidationError

from uirasu.adapters.offer_outbox_publisher import (
    SCHEMA_VERSION,
    OfferOutboxPublisher,
    offer_outbox_publisher,
    outbox_line,
)
from uirasu.domain.anomaly import PriceAnomaly
from uirasu.domain.coupon import Coupon
from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.offer import OfferNormalizer, RawOffer
from uirasu.domain.routing import AlertKind, Destination, DestinationKind
from uirasu.domain.seller import ReliabilityLevel, SellerReliability
from uirasu.formatting.formatter import Formatter
from uirasu.plugins import PUBLISHERS, available, load_publisher
from uirasu.ports.publisher import AlertMessage, PublicationNotFoundError

pytestmark = pytest.mark.integration

_spec = importlib.util.spec_from_file_location(
    "ports_contract", Path(__file__).resolve().parents[1] / "contract" / "test_ports.py"
)
assert _spec is not None
assert _spec.loader is not None
contract = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = contract
_spec.loader.exec_module(contract)

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "schemas" / "offer-outbox" / "v1.schema.json").read_text("utf-8"))
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
T0 = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
LINK = "https://www.amazon.com.br/dp/B0BBWH1R8H"
OUTBOX = Destination(
    "video-outbox", DestinationKind.THIRD_PARTY, "offer_outbox", "out/offers.jsonl"
)
VERIFIED = SellerReliability(ReliabilityLevel.VERIFIED, "official store")


def brl(amount: str) -> Money:
    return Money(Decimal(amount), "BRL")


def lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(raw) for raw in path.read_text("utf-8").splitlines()]


def assert_valid(path: Path) -> list[dict[str, Any]]:
    found = lines(path)
    assert found
    for line in found:
        VALIDATOR.validate(line)
    return found


def offer_message() -> AlertMessage:
    offer = OfferNormalizer(MARKET_BR).normalize(
        RawOffer(
            title="Fone Bluetooth X",
            price="39,90",
            source="example",
            observed_at=T0,
            url=LINK,
        )
    )
    anomaly = PriceAnomaly(offer, brl("79.90"), Decimal("50.06"), 7, VERIFIED)
    return Formatter().alert(
        offer,
        kind=AlertKind.RESALE_OPPORTUNITY,
        link=LINK,
        seller=VERIFIED,
        niche="hardware",
        anomaly=anomaly,
    )


@pytest.fixture
def publisher(tmp_path: Path) -> OfferOutboxPublisher:
    return OfferOutboxPublisher(base_dir=tmp_path, clock=lambda: T0)


class TestSchema:
    def test_the_schema_is_a_valid_draft_2020_12_schema(self) -> None:
        Draft202012Validator.check_schema(SCHEMA)

    def test_the_written_version_is_a_1_x_version_the_schema_accepts(self) -> None:
        assert SCHEMA_VERSION == "1.0.0"
        line = outbox_line(
            offer_message(),
            publication_id="outbox-" + "a" * 32,
            revision=1,
            destination_id="d",
            written_at=T0,
        )
        VALIDATOR.validate(line)
        for broken in ("2.0.0", "1.0", ""):
            with pytest.raises(ValidationError):
                VALIDATOR.validate({**line, "schema_version": broken})

    @pytest.mark.parametrize(
        "change",
        [
            {"schema_version": None},
            {"revision": 0},
            {"kind": "unknown"},
            {"written_at": "2026-12-18T12:00:00+03:00"},
            {"publication_id": "terminal-1"},
            {"facts": {"store": None, "price": {"amount_minor": 39.9, "currency": "BRL"}}},
        ],
    )
    def test_the_schema_refuses_broken_lines(self, change: dict[str, Any]) -> None:
        line = outbox_line(
            offer_message(),
            publication_id="outbox-" + "b" * 32,
            revision=1,
            destination_id="d",
            written_at=T0,
        )
        with pytest.raises(ValidationError):
            VALIDATOR.validate({**line, **change})

    def test_a_reader_of_1_0_accepts_a_future_optional_field(self) -> None:
        line = outbox_line(
            offer_message(),
            publication_id="outbox-" + "c" * 32,
            revision=1,
            destination_id="d",
            written_at=T0,
        )
        VALIDATOR.validate({**line, "image_url": "https://example.com/x.jpg"})

    def test_a_naive_time_is_refused(self) -> None:
        with pytest.raises(ValueError, match="timezone"):
            outbox_line(
                offer_message(),
                publication_id="outbox-x",
                revision=1,
                destination_id="d",
                written_at=datetime(2026, 12, 18, 12, 0),  # naive on purpose
            )


class TestPublisher:
    def test_the_publisher_contract(self, publisher: OfferOutboxPublisher) -> None:
        async def scenario() -> None:
            await contract.check_publisher_contract(publisher, publisher.shown)

        asyncio.run(scenario())

    def test_a_published_offer_carries_what_the_video_needs(
        self, publisher: OfferOutboxPublisher, tmp_path: Path
    ) -> None:
        async def scenario() -> None:
            publication_id = await publisher.publish(OUTBOX, offer_message())
            (line,) = assert_valid(tmp_path / "out" / "offers.jsonl")
            assert publication_id == f"out/offers.jsonl#{line['publication_id']}"
            assert line["schema_version"] == "1.0.0"
            assert (line["revision"], line["destination_id"]) == (1, "video-outbox")
            assert line["written_at"] == "2026-12-18T12:00:00Z"
            assert (line["kind"], line["title"], line["price_text"]) == (
                "resale_opportunity",
                "Fone Bluetooth X",
                "R$ 39,90",
            )
            assert (line["link"], line["niche"]) == (LINK, "#hardware")
            assert line["facts"] == {
                "store": "amazon",
                "price": {"amount_minor": 3990, "currency": "BRL"},
                "reference_price": None,
                "median_price": {"amount_minor": 7990, "currency": "BRL"},
            }

        asyncio.run(scenario())

    def test_a_coupon_and_a_message_without_facts_are_valid_lines(
        self, publisher: OfferOutboxPublisher, tmp_path: Path
    ) -> None:
        async def scenario() -> None:
            coupon = Formatter().coupon(
                Coupon("shopee", "FRETE10", brl("10.00")), link=None, market=MARKET_BR
            )
            bare = AlertMessage(kind=AlertKind.PERK, title="Jogo grátis", price="Grátis", link=LINK)
            await publisher.publish(OUTBOX, coupon)
            await publisher.publish(OUTBOX, bare)
            first, second = assert_valid(tmp_path / "out" / "offers.jsonl")
            assert first["kind"] == "coupon"
            assert first["link"] is None
            assert first["facts"]["store"] == "shopee"
            assert second["facts"] is None

        asyncio.run(scenario())

    def test_an_edit_appends_the_next_revision_of_the_same_publication(
        self, publisher: OfferOutboxPublisher, tmp_path: Path
    ) -> None:
        async def scenario() -> None:
            publication_id = await publisher.publish(OUTBOX, offer_message())
            ended = AlertMessage(
                kind=AlertKind.RESALE_OPPORTUNITY,
                title="Fone Bluetooth X",
                price="R$ 39,90",
                link=LINK,
                warnings=("Esgotado.",),
            )
            await publisher.edit(publication_id, ended)
            await publisher.edit(publication_id, ended)
            first, second, third = assert_valid(tmp_path / "out" / "offers.jsonl")
            assert first["publication_id"] == second["publication_id"] == third["publication_id"]
            assert [line["revision"] for line in (first, second, third)] == [1, 2, 3]
            assert third["destination_id"] == "video-outbox"
            assert third["warnings"] == ["Esgotado."]

        asyncio.run(scenario())

    def test_an_edit_after_a_restart_finds_its_file_again(self, tmp_path: Path) -> None:
        async def scenario() -> None:
            before = OfferOutboxPublisher(base_dir=tmp_path, clock=lambda: T0)
            publication_id = await before.publish(OUTBOX, offer_message())
            after = OfferOutboxPublisher(base_dir=tmp_path, clock=lambda: T0)
            await after.edit(publication_id, offer_message())
            assert [line["revision"] for line in lines(tmp_path / "out" / "offers.jsonl")] == [1, 2]

        asyncio.run(scenario())

    def test_each_destination_writes_its_own_file(
        self, publisher: OfferOutboxPublisher, tmp_path: Path
    ) -> None:
        async def scenario() -> None:
            absolute = tmp_path / "elsewhere" / "outbox.jsonl"
            other = Destination("other", DestinationKind.THIRD_PARTY, "offer_outbox", str(absolute))
            await publisher.publish(OUTBOX, offer_message())
            await publisher.publish(other, offer_message())
            assert len(assert_valid(tmp_path / "out" / "offers.jsonl")) == 1
            assert len(assert_valid(absolute)) == 1

        asyncio.run(scenario())

    @pytest.mark.parametrize(
        "publication_id",
        ["", "no-separator", "out/offers.jsonl#terminal-1", "out/offers.jsonl#outbox-" + "0" * 32],
    )
    def test_an_unknown_publication_cannot_be_edited(
        self, publisher: OfferOutboxPublisher, publication_id: str
    ) -> None:
        async def scenario() -> None:
            await publisher.publish(OUTBOX, offer_message())
            with pytest.raises(PublicationNotFoundError):
                await publisher.edit(publication_id, offer_message())
            with pytest.raises(PublicationNotFoundError):
                publisher.shown(publication_id)

        asyncio.run(scenario())

    def test_the_engine_contract_destination_works_as_a_relative_file(
        self, publisher: OfferOutboxPublisher, tmp_path: Path
    ) -> None:
        async def scenario() -> None:
            await publisher.publish(contract.PUBLIC, offer_message())
            assert_valid(tmp_path / contract.PUBLIC.target)

        asyncio.run(scenario())


def test_the_plugin_is_registered() -> None:
    assert "offer_outbox" in available(PUBLISHERS)
    assert isinstance(load_publisher("offer_outbox"), OfferOutboxPublisher)


def test_the_default_publisher_writes_in_the_working_directory_in_utc(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    before = datetime.now(UTC)
    asyncio.run(offer_outbox_publisher().publish(OUTBOX, offer_message()))
    (line,) = assert_valid(tmp_path / "out" / "offers.jsonl")
    written = datetime.fromisoformat(line["written_at"])
    assert before <= written <= datetime.now(UTC)


def test_the_schema_ships_in_the_package() -> None:
    pyproject = (ROOT / "pyproject.toml").read_text("utf-8")
    assert '"schemas" = "uirasu/schemas"' in pyproject
