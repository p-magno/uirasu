"""A failed Offer Outbox write never stops the channels (issue #252, ADR 0108).

The real Engine, two channels and one Offer Outbox Destination, with and without the delivery
queues production uses.
"""

from __future__ import annotations

import asyncio
import errno
import io
import json
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from uirasu.adapters import offer_outbox_publisher as outbox_module
from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.adapters.memory_ops_alerts import InMemoryOpsAlerts
from uirasu.adapters.offer_outbox_publisher import OfferOutboxPublisher
from uirasu.adapters.terminal_publisher import TerminalPublisher
from uirasu.app.delivery import DeliveryQueues
from uirasu.app.engine import Engine
from uirasu.app.retry import RetryPolicy
from uirasu.app.runner import RunReport, run_once
from uirasu.config.loader import DestinationConfig, RoutingRuleConfig, load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.classification import PerkKind
from uirasu.domain.offer import RawOffer
from uirasu.domain.routing import Destination
from uirasu.ports.publisher import AlertMessage
from uirasu.ports.source import PostText, SourceEvent, SourcePost

pytestmark = pytest.mark.integration

T0 = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
CUT = b'{"schema_version":"1.0.0","publica'
CHANNELS = ["chan-a", "chan-b"]


class Channels(TerminalPublisher):
    """Two channels that remember what reached them."""

    def __init__(self) -> None:
        super().__init__(io.StringIO())
        self.published: list[str] = []
        self.edited = 0

    async def publish(self, destination: Destination, message: AlertMessage) -> str:
        self.published.append(destination.id)
        return await super().publish(destination, message)

    async def edit(self, publication_id: str, message: AlertMessage) -> None:
        await super().edit(publication_id, message)
        self.edited += 1


class Script:
    id = "example"

    def __init__(self, *events: SourceEvent) -> None:
        self.script = events

    async def events(self) -> AsyncIterator[SourceEvent]:
        for event in self.script:
            yield event


class Bench:
    def __init__(self, folder: Path, order: tuple[str, ...], queued: bool) -> None:
        self.path = folder / "offers.jsonl"
        self.channels, self.alerts = Channels(), InMemoryOpsAlerts()
        self.slept: list[float] = []
        destinations = (
            *(
                DestinationConfig(id=name, kind="third_party", publisher="terminal", target=name)
                for name in CHANNELS
            ),
            DestinationConfig(
                id="video-outbox",
                kind="third_party",
                publisher="offer_outbox",
                target=str(self.path),
            ),
        )
        rules = tuple(
            RoutingRuleConfig(market="BR", niche="*", classification=kind, destinations=order)
            for kind in ("promotion", "coupon", "perk")
        )
        config = load_config(DEFAULT_CONFIG).model_copy(
            update={
                "destinations": destinations,
                "routing_rules": rules,
                "watches": (),
                "perks": {PerkKind.FREE_GAME: ("jogo grátis",)},
            }
        )

        async def pause(delay: float) -> None:
            await asyncio.sleep(0)

        async def retry_pause(delay: float) -> None:
            self.slept.append(delay)

        ticks = iter(range(10**6))
        self.engine = Engine(
            config,
            {
                "terminal": self.channels,
                "offer_outbox": OfferOutboxPublisher(clock=lambda: T0, alerts=self.alerts),
            },
            InMemoryOfferRepository(),
            retry=RetryPolicy(sleep=retry_pause),
            clock=lambda: T0,
            delivery=DeliveryQueues(1, 1, clock=lambda: next(ticks), sleep=pause)
            if queued
            else None,
        )

    def run(self, *events: SourceEvent) -> None:
        """Every event is handled: nothing left the engine and nothing was retried."""
        report = asyncio.run(run_once(Script(*events), self.engine))
        assert report == RunReport(handled=len(events), malformed=0, failed=0, rejected=0)
        assert self.slept == []

    def lines(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        return [json.loads(raw) for raw in self.path.read_text("utf-8").splitlines()]

    def recorded(self, post_id: str) -> list[str]:
        stored = self.engine.offers.get("example", post_id)
        assert stored is not None
        return sorted(stored.destination_ids)


@pytest.fixture(
    params=[("video-outbox", "chan-a", "chan-b"), ("chan-a", "chan-b", "video-outbox")],
    ids=["outbox-first", "outbox-last"],
)
def order(request: pytest.FixtureRequest) -> tuple[str, ...]:
    return request.param  # type: ignore[no-any-return]


@pytest.fixture(params=[False, True], ids=["direct", "queued"])
def bench(tmp_path: Path, order: tuple[str, ...], request: pytest.FixtureRequest) -> Bench:
    return Bench(tmp_path, order, request.param)


Breaker = Callable[[Bench], Callable[[], None]]


@pytest.fixture(params=["cut-line", "disk-full", "timeout"])
def break_outbox(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Breaker:
    """Break the Offer Outbox; the returned function repairs it."""

    def cut(bench: Bench) -> Callable[[], None]:
        with bench.path.open("ab") as outbox:
            outbox.write(CUT)
        return lambda: bench.path.write_bytes(bench.path.read_bytes().removesuffix(CUT)) and None

    def disk(bench: Bench) -> Callable[[], None]:
        write = outbox_module._append

        def fail(path: Path, line: dict[str, Any]) -> None:
            if request.param == "timeout":  # an OSError the RetryPolicy would retry
                raise TimeoutError("network share")
            raise OSError(errno.ENOSPC, "No space left on device", str(path))

        monkeypatch.setattr(outbox_module, "_append", fail)
        return lambda: monkeypatch.setattr(outbox_module, "_append", write)

    return cut if request.param == "cut-line" else disk


def offer(post_id: str, title: str = "Water Cooler 240mm ARGB") -> SourcePost:
    raw = RawOffer(
        title=title,
        price="199,90",
        source="example",
        observed_at=T0,
        url=f"https://www.kabum.com.br/produto/9100{post_id}/item",
        store="kabum",
    )
    return SourcePost("example", post_id, T0, raw)


def perk(post_id: str, game: str) -> SourcePost:
    raw = RawOffer(
        title=f"Jogo grátis: {game}",
        price="0",
        source="example",
        observed_at=T0,
        url=f"https://games.example/{post_id}",
    )
    return SourcePost("example", post_id, T0, raw)


def coupon(post_id: str, code: str, end: str = "") -> PostText:
    text = f"Cupom Mercado Livre\n\nR$ 30 OFF acima de R$ 299\nCupom: {code}\n{end}"
    return PostText("example", post_id, T0, text)


def test_an_offer_reaches_both_channels_and_a_replay_writes_the_missing_line(
    bench: Bench, break_outbox: Breaker
) -> None:
    repair = break_outbox(bench)
    bench.run(offer("1"), offer("2", "SSD NVMe 2TB Gen4"))
    assert sorted(bench.channels.published) == ["chan-a", "chan-a", "chan-b", "chan-b"]
    assert bench.recorded("1") == bench.recorded("2") == CHANNELS
    assert len(bench.alerts.alerts) == 1
    repair()
    assert bench.lines() == []
    bench.run(offer("1"))
    (line,) = bench.lines()
    assert (line["title"], line["revision"]) == ("Water Cooler 240mm ARGB", 1)
    assert bench.recorded("1") == [*CHANNELS, "video-outbox"]
    assert len(bench.channels.published) == 4  # no channel received it twice


def test_a_failed_edit_still_edits_both_channels(bench: Bench, break_outbox: Breaker) -> None:
    bench.run(offer("1"))
    repair = break_outbox(bench)
    edited = asyncio.run(bench.engine.add_details("example", "1", details=("Com cupom",)))
    assert (edited, bench.channels.edited) == (2, 2)
    repair()
    assert [line["revision"] for line in bench.lines()] == [1]
    assert asyncio.run(bench.engine.add_details("example", "1", details=("Com cupom",))) == 3
    assert [line["revision"] for line in bench.lines()] == [1, 2]


@pytest.mark.parametrize("clear", ["empty", "deleted"])
def test_clearing_the_file_by_hand_does_not_stop_the_channels(bench: Bench, clear: str) -> None:
    bench.run(offer("1"), coupon("c1", "INVENTED10"))
    if clear == "empty":
        bench.path.write_bytes(b"")
    else:
        bench.path.unlink()
    assert asyncio.run(bench.engine.add_details("example", "1", ended=True)) == 2
    bench.run(coupon("c1", "INVENTED10", "esgotado"), offer("2", "SSD NVMe 2TB Gen4"))
    assert bench.channels.edited == 4
    assert [line["title"] for line in bench.lines()] == ["SSD NVMe 2TB Gen4"]


def test_a_coupon_reaches_both_channels_and_its_end_edits_them(
    bench: Bench, break_outbox: Breaker
) -> None:
    repair = break_outbox(bench)
    bench.run(coupon("c1", "INVENTED10"))
    assert sorted(bench.channels.published) == CHANNELS
    (stored,) = bench.engine.coupons.by_post("example", "c1")
    assert sorted(p.destination_id for p in stored.publications) == CHANNELS
    repair()
    # A limit of the engine, not of the Publisher: a Coupon that is live in a channel is never
    # published again, so its line stays missing (ADR 0108). The next Coupon is written.
    bench.run(coupon("c1", "INVENTED10"), coupon("c2", "INVENTED20"))
    (line,) = bench.lines()
    assert "INVENTED20" in line["coupon"]
    break_outbox(bench)
    bench.run(coupon("c2", "INVENTED20", "esgotado"))
    assert bench.channels.edited == 2


def test_a_perk_reaches_both_channels(bench: Bench, break_outbox: Breaker) -> None:
    repair = break_outbox(bench)
    bench.run(perk("p1", "Invented Quest"))
    assert sorted(bench.channels.published) == CHANNELS
    repair()
    # The engine marks a Perk published before its first delivery: the same limit as a Coupon.
    bench.run(perk("p1", "Invented Quest"), perk("p2", "Invented Quest II"))
    assert len(bench.channels.published) == 4
    (line,) = bench.lines()
    assert line["title"] == "Jogo grátis: Invented Quest II"


def test_the_only_destination_of_a_coupon_gets_its_line_on_a_replay(tmp_path: Path) -> None:
    bench = Bench(tmp_path, ("video-outbox",), queued=False)
    bench.path.write_bytes(CUT)
    bench.run(coupon("c1", "INVENTED10"))
    bench.path.write_bytes(b"")
    bench.run(coupon("c1", "INVENTED10"))
    assert len(bench.lines()) == 1
