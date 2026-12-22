"""The Offer Outbox Publisher writes schema-valid JSON Lines (issue #149, ADR 0054, ADR 0091).

Every line the Publisher writes is checked against the published schema file
(``schemas/offer-outbox/v1.schema.json``). The reader side (the owner's video project) runs its
own contract tests against the same schema version once its repository exists.
"""

from __future__ import annotations

import asyncio
import importlib.util
import io
import json
import logging
import shutil
import subprocess
import sys
import threading
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import ValidationError

from uirasu.adapters import offer_outbox_publisher as outbox_module
from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.adapters.offer_outbox_publisher import (
    SCHEMA_VERSION,
    OfferOutboxDamagedError,
    OfferOutboxPublisher,
    offer_outbox_publisher,
    outbox_line,
)
from uirasu.adapters.terminal_publisher import TerminalPublisher
from uirasu.app.engine import Engine
from uirasu.app.runner import main as run_main
from uirasu.app.runner import run_once
from uirasu.config.loader import load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.anomaly import PriceAnomaly
from uirasu.domain.coupon import Coupon
from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.offer import OfferNormalizer, RawOffer
from uirasu.domain.routing import AlertKind, Destination, DestinationKind
from uirasu.domain.seller import ReliabilityLevel, SellerReliability
from uirasu.formatting.formatter import Formatter
from uirasu.plugins import PUBLISHERS, available, load_publisher
from uirasu.ports.offer_repository import Publication
from uirasu.ports.publisher import (
    AlertMessage,
    DeliverySkippedError,
    PublicationNotFoundError,
    Publisher,
)
from uirasu.ports.source import SourcePost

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


class TestFailures:
    """Review of e28ceb7: cancellation, cut lines, long targets (ADR 0091)."""

    def test_a_cancelled_edit_finishes_its_write_before_the_next_edit_reads(
        self, publisher: OfferOutboxPublisher, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        entered, release = threading.Event(), threading.Event()
        write = outbox_module._append
        calls: list[int] = []

        def slow_first_edit(path: Path, line: dict[str, Any]) -> None:
            calls.append(line["revision"])
            if len(calls) == 1:  # the first edit's thread waits here, holding the write lock
                entered.set()
                release.wait(5)
            write(path, line)

        async def scenario() -> None:
            publication_id = await publisher.publish(OUTBOX, offer_message())
            monkeypatch.setattr(outbox_module, "_append", slow_first_edit)
            first = asyncio.create_task(publisher.edit(publication_id, offer_message()))
            await asyncio.to_thread(entered.wait, 5)
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            second = asyncio.create_task(publisher.edit(publication_id, offer_message()))
            await asyncio.sleep(0.05)  # the second edit is waiting for the lock, not reading
            release.set()
            await second

        asyncio.run(scenario())
        revisions = [line["revision"] for line in assert_valid(tmp_path / "out" / "offers.jsonl")]
        assert revisions == [1, 2, 3]

    def test_a_cut_last_line_stops_every_write_and_keeps_the_file(
        self, publisher: OfferOutboxPublisher, tmp_path: Path
    ) -> None:
        async def scenario() -> None:
            publication_id = await publisher.publish(OUTBOX, offer_message())
            path = tmp_path / "out" / "offers.jsonl"
            with path.open("ab") as outbox:  # a write that failed half-way
                outbox.write(b'{"schema_version":"1.0.0","publica')
            before = path.read_bytes()
            with pytest.raises(DeliverySkippedError) as published:  # ADR 0108
                await publisher.publish(OUTBOX, offer_message())
            with pytest.raises(DeliverySkippedError) as edited:
                await publisher.edit(publication_id, offer_message())
            for skipped in (published, edited):
                cause = skipped.value.__cause__
                assert isinstance(cause, OfferOutboxDamagedError)
                assert cause.path == path
                assert "incomplete line" in str(cause)
            assert path.read_bytes() == before
            VALIDATOR.validate(json.loads(before.splitlines()[0]))

        asyncio.run(scenario())

    def test_an_empty_file_takes_the_first_line(
        self, publisher: OfferOutboxPublisher, tmp_path: Path
    ) -> None:
        path = tmp_path / "out" / "offers.jsonl"
        path.parent.mkdir()
        path.touch()
        asyncio.run(publisher.publish(OUTBOX, offer_message()))
        assert len(assert_valid(path)) == 1

    def test_a_target_too_long_for_the_engine_is_refused_before_writing(
        self, publisher: OfferOutboxPublisher, tmp_path: Path
    ) -> None:
        longest = "o" * 154 + ".jsonl"  # 160 characters: the id has 200, the engine's limit
        too_long = "o" * 155 + ".jsonl"
        fits = Destination("video-outbox", DestinationKind.THIRD_PARTY, "offer_outbox", longest)
        refused = Destination("video-outbox", DestinationKind.THIRD_PARTY, "offer_outbox", too_long)
        publication_id = asyncio.run(publisher.publish(fits, offer_message()))
        assert len(publication_id) == 200
        Publication(fits.id, publication_id, T0)  # the engine stores it
        with pytest.raises(ValueError, match="shorter path"):
            asyncio.run(publisher.publish(refused, offer_message()))
        assert not (tmp_path / too_long).exists()


def test_the_sample_outbox_file_stays_out_of_git() -> None:
    if shutil.which("git") is None or not (ROOT / ".git").exists():
        pytest.skip("needs the git checkout")
    example = (ROOT / "config" / "examples" / "routing.toml").read_text("utf-8")
    target = example.split('publisher = "offer_outbox"')[1].split('"')[1]
    ignored = subprocess.run(  # noqa: S603 - fixed arguments
        ["git", "check-ignore", "--quiet", target],  # noqa: S607 - git from PATH
        cwd=ROOT,
        check=False,
    )
    assert ignored.returncode == 0, f"{target} is not ignored by git"


def sample_config(tmp_path: Path, outbox: Path | None) -> Path:
    """The sample configuration, plus an Offer Outbox Destination at ``outbox`` when given."""
    config = tmp_path / "config"
    shutil.copytree(DEFAULT_CONFIG, config)
    if outbox is None:
        return config
    with (config / "routing.toml").open("a", encoding="utf-8") as routing:
        routing.write(
            f"""
[[destinations]]
id = "video-outbox"
kind = "third_party"
publisher = "offer_outbox"
target = '{outbox}'

[[rules]]
market = "BR"
niche = "*"
classification = "promotion"
destinations = ["video-outbox"]

[[rules]]
market = "BR"
niche = "*"
classification = "resale_opportunity"
destinations = ["video-outbox"]
"""
        )
    return config


class TwoPostSource:
    """A Source of two posts; the first carries what AlertFacts refuses but the normalizer takes."""

    id = "example"

    def __init__(self, first_price: str = "0,005", first_store: str = "kabum") -> None:
        self.posts = (("1", first_price, first_store), ("2", "199,90", "kabum"))

    async def events(self) -> AsyncIterator[SourcePost]:
        for post_id, price, store in self.posts:
            yield SourcePost(
                "example",
                post_id,
                T0,
                RawOffer(
                    title="Water Cooler 240mm ARGB",
                    price=price,
                    source="example",
                    observed_at=T0,
                    url=f"https://www.kabum.com.br/produto/90000{post_id}/water-cooler-240mm",
                    store=store,
                ),
            )


@pytest.mark.parametrize("with_outbox", [False, True], ids=["without-outbox", "with-outbox"])
def test_a_price_below_one_centavo_keeps_the_source_pass_going(
    tmp_path: Path, with_outbox: bool
) -> None:
    """Review of 8ef4c17: the alert goes out as R$ 0,01, as before, with the price fact left out."""
    outbox = tmp_path / "outbox" / "offers.jsonl"
    config = load_config(sample_config(tmp_path, outbox if with_outbox else None))
    out = io.StringIO()
    publishers: dict[str, Publisher] = {"terminal": TerminalPublisher(out)}
    if with_outbox:
        publishers["offer_outbox"] = OfferOutboxPublisher(clock=lambda: T0)
    engine = Engine(config, publishers, InMemoryOfferRepository())
    report = asyncio.run(run_once(TwoPostSource(), engine))
    assert (report.handled, report.malformed, report.failed, report.rejected) == (2, 0, 0, 0)
    shown = out.getvalue()
    assert "Water Cooler 240mm ARGB | R$ 0,01" in shown
    assert "Water Cooler 240mm ARGB | R$ 199,90" in shown
    if with_outbox:
        tiny, regular = assert_valid(outbox)
        assert (tiny["price_text"], tiny["facts"]["price"]) == ("R$ 0,01", None)
        assert tiny["facts"]["store"] == "kabum"
        assert regular["facts"]["price"] == {"amount_minor": 19990, "currency": "BRL"}
    else:
        assert not outbox.exists()


@pytest.mark.parametrize("with_outbox", [False, True], ids=["without-outbox", "with-outbox"])
def test_a_store_too_long_for_the_facts_keeps_the_source_pass_going(
    tmp_path: Path, with_outbox: bool
) -> None:
    """Review of 0033ef4: a store id over 1000 characters is left out of the facts only."""
    outbox = tmp_path / "outbox" / "offers.jsonl"
    config = load_config(sample_config(tmp_path, outbox if with_outbox else None))
    out = io.StringIO()
    publishers: dict[str, Publisher] = {"terminal": TerminalPublisher(out)}
    if with_outbox:
        publishers["offer_outbox"] = OfferOutboxPublisher(clock=lambda: T0)
    engine = Engine(config, publishers, InMemoryOfferRepository())
    source = TwoPostSource(first_price="99,90", first_store="s" * 1001)
    report = asyncio.run(run_once(source, engine))
    assert (report.handled, report.malformed, report.failed, report.rejected) == (2, 0, 0, 0)
    shown = out.getvalue()
    assert "Water Cooler 240mm ARGB | R$ 99,90" in shown
    assert "Water Cooler 240mm ARGB | R$ 199,90" in shown
    if with_outbox:
        long_store, regular = assert_valid(outbox)
        assert long_store["facts"]["store"] is None
        assert long_store["facts"]["price"] == {"amount_minor": 9990, "currency": "BRL"}
        assert regular["facts"]["store"] == "kabum"
    else:
        assert not outbox.exists()


def test_the_runner_loads_the_plugin_and_writes_valid_lines(tmp_path: Path) -> None:
    """The real path: routing.toml names the plugin, the runner loads it by entry point."""
    outbox = tmp_path / "outbox" / "offers.jsonl"
    config = sample_config(tmp_path, outbox)
    arguments = ["--config", str(config), "--once", "--affiliator", "example"]
    try:
        assert run_main([*arguments, "--database", str(tmp_path / "state.db")]) == 0
    finally:
        logging.getLogger().handlers.clear()
    written = assert_valid(outbox)
    assert {line["destination_id"] for line in written} == {"video-outbox"}
    assert {line["schema_version"] for line in written} == {SCHEMA_VERSION}
    assert all("tag=demo-20" in line["link"] for line in written)  # a third-party Destination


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
