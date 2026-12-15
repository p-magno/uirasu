"""Per-message Destination rejections (ADR 0072)."""

from __future__ import annotations

import asyncio
import io
import json
import logging
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime

import pytest

from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.adapters.terminal_publisher import TerminalPublisher
from uirasu.app.engine import Engine
from uirasu.app.log import configure
from uirasu.app.retry import RetryPolicy
from uirasu.app.runner import RunReport, run_once
from uirasu.config.loader import (
    DestinationConfig,
    RoutingRuleConfig,
    UirasuConfig,
    load_config,
)
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.offer import RawOffer
from uirasu.domain.routing import Destination
from uirasu.ports.publisher import AlertMessage, MessageRejectedError
from uirasu.ports.source import PostText, SourceEvent, SourcePost

T0 = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
BASE_CONFIG = load_config(DEFAULT_CONFIG)


async def no_sleep(_: float) -> None:
    return None


@pytest.fixture
def logs() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    configure(logging.INFO, stream)
    yield stream
    logging.getLogger().handlers.clear()


def entries(stream: io.StringIO) -> list[dict[str, object]]:
    return [json.loads(line) for line in stream.getvalue().splitlines()]


class ScriptedSource:
    id = "example"

    def __init__(self, *events: SourceEvent) -> None:
        self.script = events

    async def events(self) -> AsyncIterator[SourceEvent]:
        for event in self.script:
            yield event


def offer_post(
    post_id: str,
    title: str = "Water Cooler 240mm ARGB",
    *,
    store: str = "kabum",
    url: str | None = None,
) -> SourcePost:
    raw = RawOffer(
        title=title,
        price="199,90",
        source="example",
        observed_at=T0,
        url=url or f"https://www.kabum.com.br/produto/9100{post_id}/item",
        store=store,
    )
    return SourcePost("example", post_id, T0, raw)


def two_channel_config(*, single_channel_stores: tuple[str, ...] = ()) -> UirasuConfig:
    dest_a = DestinationConfig(id="chan-a", kind="third_party", publisher="terminal", target="a")
    dest_b = DestinationConfig(id="chan-b", kind="third_party", publisher="terminal", target="b")
    rules = (
        RoutingRuleConfig(
            market="BR",
            niche="*",
            classification="promotion",
            destinations=("chan-a", "chan-b"),
        ),
        RoutingRuleConfig(
            market="BR",
            niche="*",
            classification="coupon",
            destinations=("chan-a", "chan-b"),
        ),
    )
    return BASE_CONFIG.model_copy(
        update={
            "destinations": (dest_a, dest_b),
            "routing_rules": rules,
            "single_channel_stores": single_channel_stores,
            "watches": (),
        }
    )


def test_message_rejected_is_not_retried() -> None:
    calls = 0

    async def reject() -> None:
        nonlocal calls
        calls += 1
        raise MessageRejectedError("chan-a", "Bad Request: wrong file identifier")

    with pytest.raises(MessageRejectedError) as exc:
        asyncio.run(RetryPolicy(sleep=no_sleep).call(reject, what="publish to chan-a"))
    assert calls == 1
    assert exc.value.destination_id == "chan-a"
    assert "wrong file identifier" in exc.value.reason


def test_rejected_destination_does_not_block_other_destinations_or_next_posts(
    logs: io.StringIO,
) -> None:
    class RejectChanA(TerminalPublisher):
        def __init__(self) -> None:
            super().__init__(io.StringIO())
            self.attempts: list[str] = []

        async def publish(self, destination: Destination, message: AlertMessage) -> str:
            self.attempts.append(destination.id)
            if destination.id == "chan-a":
                raise MessageRejectedError(destination.id, "Bad Request: button URL invalid")
            return await super().publish(destination, message)

    pub = RejectChanA()
    eng = Engine(
        two_channel_config(),  # type: ignore[arg-type]
        {"terminal": pub},
        InMemoryOfferRepository(),
        retry=RetryPolicy(sleep=no_sleep),
    )
    source = ScriptedSource(
        offer_post("1", "Water Cooler 240mm ARGB"),
        offer_post("2", "SSD NVMe 2TB Gen4"),
    )
    report = asyncio.run(run_once(source, eng))
    assert report == RunReport(handled=2, malformed=0, failed=0, rejected=0)
    # chan-a tried once per post (no retries) and chan-b still received both posts.
    assert pub.attempts == ["chan-a", "chan-b", "chan-a", "chan-b"]
    stored_1 = eng.offers.get("example", "1")
    assert stored_1 is not None
    assert stored_1.destination_ids == frozenset({"chan-b"})
    warnings = [e for e in entries(logs) if e["message"] == "message rejected by destination"]
    assert len(warnings) == 2
    assert warnings[0]["destination"] == "chan-a"
    assert warnings[0]["reason"] == "Bad Request: button URL invalid"


def test_rejected_first_channel_does_not_consume_single_channel_store_slot() -> None:
    class RejectFirst(TerminalPublisher):
        async def publish(self, destination: Destination, message: AlertMessage) -> str:
            if destination.id == "chan-a":
                raise MessageRejectedError(destination.id, "Bad Request: rejected")
            return await super().publish(destination, message)

    # chan-a matches great_deals_only (first choice for Shopee); chan-b matches all promotions.
    dest_a = DestinationConfig(id="chan-a", kind="third_party", publisher="terminal", target="a")
    dest_b = DestinationConfig(id="chan-b", kind="third_party", publisher="terminal", target="b")
    cfg = BASE_CONFIG.model_copy(
        update={
            "destinations": (dest_a, dest_b),
            "routing_rules": (
                RoutingRuleConfig(
                    market="BR",
                    niche="*",
                    classification="promotion",
                    destinations=("chan-a",),
                ),
                RoutingRuleConfig(
                    market="BR",
                    niche="*",
                    classification="possible_price_bug",
                    destinations=("chan-b",),
                ),
            ),
            "single_channel_stores": ("shopee",),
            "watches": (),
        }
    )
    eng = Engine(
        cfg,
        {"terminal": RejectFirst(io.StringIO())},
        InMemoryOfferRepository(),
        retry=RetryPolicy(sleep=no_sleep),
    )
    shopee_post = offer_post(
        "10",
        "Mouse Gamer Sem Fio",
        store="shopee",
        url="https://shopee.com.br/product/123456/7890123",
    )
    asyncio.run(eng.handle(shopee_post))
    stored = eng.offers.get("example", "10")
    assert stored is not None
    # chan-a rejected the promotion; nothing was recorded in any channel.
    assert stored.destination_ids == frozenset()


def test_rejected_coupon_and_rejected_edit_continue_to_remaining_destinations(
    logs: io.StringIO,
) -> None:
    class RejectChanAOnPublishOrEdit(TerminalPublisher):
        def __init__(self) -> None:
            super().__init__(io.StringIO())
            self.reject_publish_a = True
            self.edited: list[str] = []

        async def publish(self, destination: Destination, message: AlertMessage) -> str:
            if self.reject_publish_a and destination.id == "chan-a":
                raise MessageRejectedError(destination.id, "Bad Request: coupon rejected")
            return await super().publish(destination, message)

        async def edit(self, publication_id: str, message: AlertMessage) -> None:
            if publication_id == "terminal-1":
                raise MessageRejectedError("chan-a", "Bad Request: cannot edit")
            self.edited.append(publication_id)
            await super().edit(publication_id, message)

    pub = RejectChanAOnPublishOrEdit()
    eng = Engine(
        two_channel_config(),  # type: ignore[arg-type]
        {"terminal": pub},
        InMemoryOfferRepository(),
        retry=RetryPolicy(sleep=no_sleep),
        clock=lambda: T0,
    )
    # 1. Coupon rejected on chan-a still publishes to chan-b.
    coupon_event = PostText(
        source="example",
        post_id="c1",
        posted_at=T0,
        text=(
            "🔥 Cupom Mercado Livre\n\n💸 R$ 30 OFF acima de R$ 299\n"
            "🎟️ Cupom: AOPLFFKWFJIOQWFN\n\n✅ Resgate aqui\nhttps://meli.la/abc"
        ),
    )
    asyncio.run(eng.handle(coupon_event))
    live = eng.coupons.find_live("mercado_livre", "AOPLFFKWFJIOQWFN", T0)
    assert live is not None
    assert [p.destination_id for p in live.publications] == ["chan-b"]

    # 2. Offer published to both chan-a (terminal-2) and chan-b (terminal-3);
    #    Phase 2 edit fails on terminal-1? Let's test on a fresh engine where terminal-1 is chan-a.
    pub2 = RejectChanAOnPublishOrEdit()
    pub2.reject_publish_a = False
    eng2 = Engine(
        two_channel_config(),  # type: ignore[arg-type]
        {"terminal": pub2},
        InMemoryOfferRepository(),
        retry=RetryPolicy(sleep=no_sleep),
        clock=lambda: T0,
    )
    asyncio.run(eng2.handle(offer_post("20", "Teclado Mecanico RGB")))
    edited_count = asyncio.run(eng2.add_details("example", "20", details=("Cupom aplicado",)))
    assert edited_count == 1
    assert pub2.edited == ["terminal-2"]
    edit_warnings = [e for e in entries(logs) if e["message"] == "edit rejected by destination"]
    assert len(edit_warnings) == 1
    assert edit_warnings[0]["destination"] == "chan-a"

    # 3. Coupon end edit rejected on one destination does not crash.
    pub3 = RejectChanAOnPublishOrEdit()
    pub3.reject_publish_a = False
    eng3 = Engine(
        two_channel_config(),  # type: ignore[arg-type]
        {"terminal": pub3},
        InMemoryOfferRepository(),
        retry=RetryPolicy(sleep=no_sleep),
        clock=lambda: T0,
    )
    asyncio.run(eng3.handle(coupon_event))
    asyncio.run(
        eng3.handle(
            PostText(
                source="example",
                post_id="c1",
                posted_at=T0,
                text="Cupom Mercado Livre AOPLFFKWFJIOQWFN esgotado",
            )
        )
    )
    assert pub3.edited == ["terminal-2"]


def test_run_once_catches_direct_message_rejected_error(logs: io.StringIO) -> None:
    eng = Engine(
        BASE_CONFIG,
        {"terminal": TerminalPublisher(io.StringIO())},
        InMemoryOfferRepository(),
        retry=RetryPolicy(sleep=no_sleep),
    )

    async def raise_rejected(_: SourceEvent) -> None:
        raise MessageRejectedError("chan-x", "Bad Request: rejected")

    eng.handle = raise_rejected  # type: ignore[method-assign]
    report = asyncio.run(run_once(ScriptedSource(offer_post("1")), eng))
    assert report == RunReport(handled=0, malformed=0, failed=0, rejected=1)
    logged = [e for e in entries(logs) if e["message"] == "message rejected by destination"]
    assert len(logged) == 1
    assert logged[0]["destination"] == "chan-x"


def test_configuration_error_still_crashes_run_once() -> None:
    class ConfigBroken(TerminalPublisher):
        async def publish(self, destination: Destination, message: AlertMessage) -> str:
            raise RuntimeError("Telegram 400: Bad Request: chat not found")

    eng = Engine(
        BASE_CONFIG,
        {"terminal": ConfigBroken(io.StringIO())},
        InMemoryOfferRepository(),
        retry=RetryPolicy(sleep=no_sleep),
    )
    with pytest.raises(RuntimeError, match="chat not found"):
        asyncio.run(run_once(ScriptedSource(offer_post("1")), eng))
