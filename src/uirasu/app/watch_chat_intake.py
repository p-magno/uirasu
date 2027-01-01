"""Wire the pilot's Telegram watch chat beside a running Engine (ADR 0082, ADR 0086, ADR 0087).

The uirasu core only offers the assembled piece (ADR 0087, D1): whoever runs the engine (the
private motor) reads the bot token, the invite code and the flags from its own secret store and
calls ``attach_watch_chat``, then runs ``intake.run()`` as a task next to the Sources::

    intake = attach_watch_chat(engine, token=..., invite_code=..., watch_database=...,
                               state_dir=..., flags=flags)
    task = asyncio.create_task(intake.run())
    ...
    task.cancel(); await engine.subscribers.drain(); intake.close()

What it does:

- opens the watch store (``watch_database``, the dedicated SQLite file of ADR 0076) and its
  ``subscribers`` table, and builds ``PilotChat`` over ``WatchChat`` (``EvidenceWatchChat`` when
  the caller supplies the #208 ``aliases`` and ``evidence`` lookup);
- gives the Engine owner-only delivery whose addresses come from that table, through the
  bot's shared ``DeliveryQueues`` (created here with Telegram's limits when the Engine has none);
- returns the one ``TelegramPolling`` reader of the token. It reads only while
  ``enable_watch_chat`` is on (off by default and whenever PostHog fails, ADR 0074).

A token can be attached once per process; a second process is refused by the reader's lock.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from uirasu.adapters.memory_watch_chat_sessions import MemoryWatchChatSessions
from uirasu.adapters.sqlite_subscriber_watches import SqliteSubscriberWatchStore
from uirasu.adapters.sqlite_subscribers import SqliteSubscriberRegistry
from uirasu.adapters.telegram_ops_alerts import TelegramTransport
from uirasu.adapters.telegram_polling import TelegramPolling, post
from uirasu.adapters.telegram_watch_chat import TelegramWatchChat
from uirasu.app.delivery import DeliveryQueues
from uirasu.app.engine import Engine
from uirasu.app.evidence_watch_chat import EvidenceLookup, EvidenceWatchChat
from uirasu.app.pilot_chat import (
    InviteCode,
    PilotChat,
    RegistryAddressBook,
    RegistryOwners,
    unchecked_alerts_gate,
    watch_chat_gate,
)
from uirasu.app.subscriber_delivery import SubscriberDelivery
from uirasu.app.subscriber_watches import SubscriberWatches, SubscriberWatchMatcher
from uirasu.app.watch_chat import WatchChat
from uirasu.app.watch_suggestions import Alias
from uirasu.domain.money import MARKET_BR, Market
from uirasu.ports.feature_flags import FeatureFlagPort

__all__ = [
    "TELEGRAM_BOT_INTERVAL",
    "TELEGRAM_CHAT_INTERVAL",
    "WatchChatIntake",
    "attach_watch_chat",
]

TELEGRAM_BOT_INTERVAL = 1 / 25  # Telegram allows about 30 messages a second per bot
TELEGRAM_CHAT_INTERVAL = 1.0  # and about one a second per private chat
_ATTACHED: set[str] = set()


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass
class WatchChatIntake:
    """The assembled intake: run ``poller`` as a task; ``close`` after cancelling it."""

    poller: TelegramPolling
    pilot: PilotChat
    store: SqliteSubscriberWatchStore = field(repr=False)
    _key: str = field(repr=False, default="")

    async def run(self) -> None:
        await self.poller.run()

    def close(self) -> None:
        self.store.close()
        _ATTACHED.discard(self._key)


def attach_watch_chat(
    engine: Engine,
    *,
    token: str,
    invite_code: str,
    watch_database: Path,
    state_dir: Path,
    flags: FeatureFlagPort | None,
    publisher: str = "telegram",
    market: Market = MARKET_BR,
    clock: Callable[[], datetime] = _utc_now,
    transport: TelegramTransport = post,
    aliases: Sequence[Alias] = (),
    evidence: EvidenceLookup | None = None,
) -> WatchChatIntake:
    """Give ``engine`` the pilot's subscriber delivery and return the bot's watch-chat intake.

    With ``evidence`` (criteria -> fresh #208 ``Snapshot``) and the curated ``aliases``, the
    summaries of new and edited watches offer evidence-backed variants (``EvidenceWatchChat``).
    """
    invite = InviteCode(invite_code)
    key = hashlib.sha256(token.strip().encode()).hexdigest()
    if key in _ATTACHED:
        raise ValueError("this bot token already has a watch-chat intake in this process.")
    if publisher not in engine.publishers:
        raise ValueError(f"no Publisher named {publisher!r} for subscriber alerts.")
    if engine.subscribers is not None:
        raise ValueError("the engine already has subscriber delivery.")
    store = SqliteSubscriberWatchStore(watch_database)
    try:
        registry = SqliteSubscriberRegistry(store)
        queues = engine.delivery or DeliveryQueues(TELEGRAM_BOT_INTERVAL, TELEGRAM_CHAT_INTERVAL)
        gate = watch_chat_gate(flags)
        delivery = SubscriberDelivery(
            SubscriberWatchMatcher(store),
            address_book=RegistryAddressBook(registry, publisher, clock),
            reserved=frozenset(d.target.strip() for d in engine.config.destinations),
            enabled=gate,  # one flag pauses the whole pilot: intake and alerts
            unchecked=unchecked_alerts_gate(flags),  # off by default (ADR 0116)
        )
        watches = SubscriberWatches(store, market, clock)
        owners, sessions = RegistryOwners(registry), MemoryWatchChatSessions()
        chat: WatchChat = (
            WatchChat(watches, owners, sessions)
            if evidence is None
            else EvidenceWatchChat(watches, owners, sessions, aliases=aliases, lookup=evidence)
        )
        pilot = PilotChat(registry, chat, invite, clock)
        bot = TelegramWatchChat(
            token, pilot.handle, queues, transport, on_membership=pilot.membership
        )
        poller = bot.poller(state_dir, enabled=gate)
    except BaseException:
        store.close()
        raise
    # Only a complete assembly touches the engine.
    engine.delivery = queues
    engine.subscribers = delivery
    _ATTACHED.add(key)
    return WatchChatIntake(poller, pilot, store, key)
