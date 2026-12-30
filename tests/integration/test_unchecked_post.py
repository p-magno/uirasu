"""A post whose store link was not opened, through the real Engine (ADR 0116).

It may reach nothing but a subscriber's own price alert. All data here is invented.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest

from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.app.engine import Engine
from uirasu.config.loader import load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.offer import RawOffer
from uirasu.ports.source import UncheckedPost

pytestmark = pytest.mark.integration

T0 = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
POST = "https://t.me/canal_exemplo/42"
CONFIG = load_config(DEFAULT_CONFIG)


class Forbidden:
    """A port nobody may touch: it records every use, since a delivery task swallows errors."""

    def __init__(self, name: str, uses: list[str]) -> None:
        self._name, self._uses = name, uses

    def __getattr__(self, attribute: str) -> Any:
        self._uses.append(f"{self._name}.{attribute}")
        raise AssertionError(f"{self._name}.{attribute} was used")


def forbid_everything_else(engine: Engine) -> list[str]:
    """Close every way out of ``engine`` except its Publishers and subscribers."""
    uses: list[str] = []
    for name in ("offers", "price_history", "coupons", "dispatcher", "affiliator", "_dedup"):
        assert hasattr(engine, name)
        setattr(engine, name, Forbidden(name, uses))
    return uses


def unchecked(post_id: str = "42", title: str = "SSD Acme Nimbus 1TB") -> UncheckedPost:
    raw = RawOffer(title, "299,90", "example", T0, store="mercado_livre")
    return UncheckedPost("example", post_id, T0, raw, POST)


class Recorder:
    def __init__(self) -> None:
        self.published: list[tuple[str, Any]] = []

    async def publish(self, destination: Any, message: Any) -> str:
        self.published.append((destination.id, message))
        return f"msg-{len(self.published)}"


def test_an_engine_without_subscribers_does_nothing_with_it() -> None:
    recorder = Recorder()
    engine = Engine(CONFIG, {"terminal": recorder}, InMemoryOfferRepository())
    uses = forbid_everything_else(engine)
    asyncio.run(engine.handle(unchecked()))
    assert (recorder.published, uses, engine.notes) == ([], [], [])
