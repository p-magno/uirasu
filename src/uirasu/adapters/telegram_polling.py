"""Single-consumer Telegram intake for an existing asyncio runner (ADR 0082).

All processes for one token must use the same local state directory. The exclusive
SQLite lock belongs only to this bot's cursor, never to the subscriber or engine DB.
A crash between a handler's side effect and the cursor commit can replay an update.
Use update_id for idempotent requests and revision checks for stale buttons.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import sqlite3
import time
from collections.abc import Awaitable, Callable, Iterator, Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import aiohttp

from uirasu.adapters.sqlite_migrations import connect
from uirasu.adapters.telegram_ops_alerts import TelegramTransport

Update = Mapping[str, Any]
Handler = Callable[[Update], Awaitable[None]]
_log = logging.getLogger(__name__)
_TYPES = ("message", "callback_query", "channel_post", "edited_channel_post", "my_chat_member")
# Telegram can choose a new random sequence after a week without updates.
_CURSOR_LIFETIME = 6 * 24 * 3600


class IntakeError(RuntimeError):
    """Invalid configuration, competing reader or permanent API rejection."""


class RetryLaterError(Exception):
    """Transient network or Telegram failure without URL or user data."""

    def __init__(self, delay: int = 2) -> None:
        self.delay = delay


async def post(url: str, payload: Mapping[str, Any]) -> tuple[int, dict[str, Any]]:
    """Keep the client timeout longer than Telegram's long poll."""
    async with (
        aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=45)) as session,
        session.post(url, json=payload, allow_redirects=False) as response,
    ):
        data = await response.json(content_type=None)
        return response.status, data if isinstance(data, dict) else {}


def _private_action(update: Update) -> bool:
    """Only the sender in their own private chat may act on a watch."""
    tap = update.get("callback_query")
    member = update.get("my_chat_member")  # the person blocked or unblocked the bot (ADR 0087)
    event = tap if tap is not None else member if member is not None else update.get("message")
    if not isinstance(event, dict):
        return False
    message = event.get("message") if tap is not None else event
    chat = message.get("chat") if isinstance(message, dict) else None
    sender = event.get("from")
    if not isinstance(chat, dict) or not isinstance(sender, dict):
        return False
    uid = sender.get("id")
    return (
        type(uid) is int
        and uid > 0
        and sender.get("is_bot") is False
        and chat.get("type") == "private"
        and type(chat.get("id")) is int
        and chat["id"] == uid
    )


def _results(status: int, data: dict[str, Any]) -> list[Update]:
    code = data.get("error_code", status)
    if code == 429:
        params = data.get("parameters")
        delay = params.get("retry_after") if isinstance(params, dict) else None
        raise RetryLaterError(delay if type(delay) is int and delay > 0 else 2)
    if type(code) is int and 400 <= code < 500:
        raise IntakeError("Telegram rejected intake. Check credentials and competing readers.")
    batch = data.get("result")
    if status != 200 or data.get("ok") is not True or not isinstance(batch, list):
        raise RetryLaterError
    for item in batch:
        if not isinstance(item, dict) or type(item.get("update_id")) is not int:
            raise IntakeError("Invalid update envelope.")
    return sorted(batch, key=lambda u: u["update_id"])


@contextmanager
def _reader(path: Path) -> Iterator[sqlite3.Connection]:
    with closing(connect(path)) as db:
        db.execute("PRAGMA busy_timeout=0")
        db.execute("PRAGMA locking_mode=EXCLUSIVE")
        try:
            db.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError:
            raise IntakeError("Cannot acquire exclusive bot cursor.") from None
        db.execute("CREATE TABLE IF NOT EXISTS cursor (id INTEGER PRIMARY KEY, offset, saved)")
        db.execute("COMMIT")
        yield db


@dataclass
class TelegramPolling:
    """Run as a cancellable task alongside the offer runner, once per bot.

    ``enabled`` (a feature flag, ADR 0074) is checked before every read: while it is False
    nothing is read or confirmed.

    Discovery is a tap on this stream. Never start a second getUpdates reader.
    Handlers return after processing or durable handoff, and raise to leave an
    update unconfirmed. Explicit cancellation propagates and releases the lock.
    """

    token: str = field(repr=False)
    state_dir: Path
    handle: Handler
    discover: Handler | None = None
    transport: TelegramTransport = post
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    clock: Callable[[], float] = time.time
    enabled: Callable[[], bool] | None = None
    idle: float = 15.0

    def __post_init__(self) -> None:
        self.token = self.token.strip()
        if not self.token or any(c in self.token for c in "/?#"):
            raise ValueError("Invalid bot token.")

    async def _fetch(self, offset: int) -> list[Update]:
        payload = {"offset": offset, "timeout": 30, "allowed_updates": list(_TYPES)}
        try:
            status, data = await self.transport(
                f"https://api.telegram.org/bot{self.token}/getUpdates", payload
            )
        except (aiohttp.ClientError, OSError, ValueError):
            raise RetryLaterError from None
        return _results(status, data)

    async def _consume(self, db: sqlite3.Connection) -> None:
        row = db.execute("SELECT offset, saved FROM cursor WHERE id=1").fetchone()
        offset = row[0] if row and self.clock() - row[1] < _CURSOR_LIFETIME else 0
        batch = await self._fetch(offset)
        if self.enabled is not None and not self.enabled():
            return  # closed while long polling: confirm nothing, Telegram keeps the batch
        for update in batch:
            uid = update["update_id"]
            if uid < offset:
                continue
            if self.discover and "callback_query" not in update and "my_chat_member" not in update:
                await self.discover(update)
            if _private_action(update):
                await self.handle(update)
            offset = uid + 1
            db.execute("INSERT OR REPLACE INTO cursor VALUES (1, ?, ?)", (offset, self.clock()))

    async def run(self, *, passes: int | None = None) -> None:
        """Poll until cancelled. Bound passes only for deterministic offline runs."""
        key = hashlib.sha256(self.token.encode()).hexdigest()
        with _reader(self.state_dir / f"telegram-{key}.sqlite") as db:
            done = 0
            while passes is None or done < passes:
                done += 1
                if self.enabled is not None and not self.enabled():
                    # Closed intake: read nothing, so updates wait at Telegram (up to 24 h).
                    await self.sleep(self.idle)
                    continue
                try:
                    await self._consume(db)
                except RetryLaterError as retry:
                    _log.warning("Telegram temporarily unavailable, retaining cursor")
                    await self.sleep(retry.delay)
