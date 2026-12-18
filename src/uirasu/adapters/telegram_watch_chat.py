"""Telegram <-> watch chat: updates in, replies out (ADR 0080, ADR 0082, issue #207).

``decode`` turns a private-chat Telegram update into a ``ChatText`` or ``ButtonTap`` and ignores
anything else (groups, channels, stickers, oversized button data). ``TelegramWatchChat.receive``
is the handler of the single ``TelegramPolling`` reader of the bot:

- every reply goes to the chat the update came from, through the bot's shared ``DeliveryQueues``
  (the same global and per-recipient limits as alerts, ADR 0082);
- a reply that edits a message (``editMessageText``) falls back to a new message when Telegram
  refuses the edit; taps are answered with ``answerCallbackQuery``;
- **replay**: the response to an ``update_id`` is kept for a day, with how many replies were
  already sent. A replayed update is never handled again (no second effect); only the replies
  still missing are sent. A transient failure raises, so the cursor keeps the update;
- the person blocking or unblocking the bot (``my_chat_member``, ADR 0087), and a 403 while
  replying, go to ``on_membership``; after a 403 the remaining replies are dropped.

No token, chat id, message text or button data is logged here.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import aiohttp

from uirasu.adapters.telegram_ops_alerts import TelegramTransport
from uirasu.adapters.telegram_polling import (
    Handler,
    RetryLaterError,
    TelegramPolling,
    Update,
    post,
)
from uirasu.app.delivery import DeliveryQueues, RetryAfterError
from uirasu.app.retry import TRANSIENT, RetryPolicy
from uirasu.domain.routing import Destination, DestinationKind
from uirasu.ports.watch_chat import (
    MAX_BUTTON_DATA_BYTES,
    ButtonTap,
    ChatReply,
    ChatResponse,
    ChatText,
    ChatUpdate,
    PrivateChat,
)

__all__ = [
    "REPLAY_TTL_SECONDS",
    "ChatRecipientBlockedError",
    "TelegramWatchChat",
    "decode",
    "membership",
]

REPLAY_TTL_SECONDS = 24 * 3600.0
_MAX_REMEMBERED = 1024
_API = "https://api.telegram.org"
_log = logging.getLogger("uirasu.watch_chat.telegram")


class ChatRecipientBlockedError(Exception):
    """Telegram answered 403: the person blocked the bot."""


def _sender(event: Mapping[str, Any]) -> int | None:
    sender = event.get("from")
    if not isinstance(sender, dict) or sender.get("is_bot") is not False:
        return None
    uid = sender.get("id")
    return uid if type(uid) is int and uid > 0 else None


def _private_chat_of(message: object, uid: int) -> bool:
    chat = message.get("chat") if isinstance(message, dict) else None
    return isinstance(chat, dict) and chat.get("type") == "private" and chat.get("id") == uid


def membership(update: Update) -> tuple[PrivateChat, bool] | None:
    """``(chat, blocked)`` when a person blocked (``kicked``) or unblocked the bot privately."""
    event = update.get("my_chat_member")
    if not isinstance(event, dict):
        return None
    sender = _sender(event)
    new = event.get("new_chat_member")
    status = new.get("status") if isinstance(new, dict) else None
    if sender is None or not _private_chat_of(event, sender) or status not in {"kicked", "member"}:
        return None
    return PrivateChat(sender), status == "kicked"


def decode(update: Update) -> ChatUpdate | None:
    """A ``ChatText`` or ``ButtonTap`` only for a person acting in their own private chat."""
    uid = update.get("update_id")
    if type(uid) is not int or uid < 0:
        return None
    tap = update.get("callback_query")
    if isinstance(tap, dict):
        sender = _sender(tap)
        message = tap.get("message")
        if sender is None or not _private_chat_of(message, sender):
            return None
        data, callback_id = tap.get("data"), tap.get("id")
        message_id = message.get("message_id")  # type: ignore[union-attr]
        if not isinstance(callback_id, str) or not callback_id:
            return None
        if not isinstance(data, str) or not 1 <= len(data.encode()) <= MAX_BUTTON_DATA_BYTES:
            return None
        if type(message_id) is not int or message_id <= 0:
            return None
        return ButtonTap(uid, PrivateChat(sender), data, callback_id, message_id)
    message = update.get("message")
    if not isinstance(message, dict):
        return None
    sender = _sender(message)
    text = message.get("text")
    if sender is None or not _private_chat_of(message, sender) or not isinstance(text, str):
        return None
    return ChatText(uid, PrivateChat(sender), text)


@dataclass
class _Done:
    at: float
    response: ChatResponse
    sent: int = 0
    answered: bool = False


def _keyboard(reply: ChatReply) -> dict[str, Any]:
    rows = [[{"text": b.label, "callback_data": b.data} for b in row] for row in reply.buttons]
    return {"inline_keyboard": rows}


@dataclass
class TelegramWatchChat:
    """The handler of the bot's single Telegram reader. ``handle`` is ``PilotChat.handle``."""

    token: str = field(repr=False)
    handle: Callable[[ChatUpdate], ChatResponse]
    queues: DeliveryQueues
    transport: TelegramTransport = post
    retry: RetryPolicy = field(default_factory=RetryPolicy)
    on_membership: Callable[[PrivateChat, bool], None] | None = None
    clock: Callable[[], float] = time.monotonic
    replay_ttl: float = REPLAY_TTL_SECONDS
    _done: OrderedDict[int, _Done] = field(default_factory=OrderedDict, init=False, repr=False)

    def __post_init__(self) -> None:
        self.token = self.token.strip()
        if not self.token or any(c in self.token for c in "/?#"):
            raise ValueError("Invalid bot token.")
        if not isinstance(self.queues, DeliveryQueues):
            raise TypeError("replies need the bot's shared DeliveryQueues.")

    def poller(
        self,
        state_dir: Path,
        *,
        discover: Handler | None = None,
        enabled: Callable[[], bool] | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> TelegramPolling:
        """The one reader for this token; ``enabled`` closes the intake while it reads False."""
        return TelegramPolling(
            self.token,
            state_dir,
            self.receive,
            discover,
            self.transport,
            sleep,
            enabled=enabled,
        )

    def _remembered(self, action: ChatUpdate) -> _Done:
        now = self.clock()
        while self._done:
            oldest = next(iter(self._done.values()))
            if now - oldest.at < self.replay_ttl and len(self._done) <= _MAX_REMEMBERED:
                break
            self._done.popitem(last=False)
        done = self._done.get(action.update_id)
        if done is None:
            done = _Done(now, self.handle(action))
            self._done[action.update_id] = done
        return done

    async def receive(self, incoming: Update) -> None:
        change = membership(incoming)
        if change is not None:
            if self.on_membership is not None:
                self.on_membership(*change)
            return
        action = decode(incoming)
        if action is None:
            return
        done = self._remembered(action)
        answer = done.response.tap_answer
        if isinstance(action, ButtonTap) and answer is not None and not done.answered:
            done.answered = True
            await self._answer(answer.callback_id, answer.text, answer.alert)
        destination = Destination(
            "watch-chat", DestinationKind.PERSONAL, "telegram", str(action.chat.chat_id)
        )
        replies = done.response.replies
        try:
            while done.sent < len(replies):
                reply = replies[done.sent]
                await self.queues.call(
                    destination, lambda r=reply: self._reply(action, r), self.retry
                )
                done.sent += 1
        except TRANSIENT:
            # Keep the update: the poller retries later and sends only what is missing.
            raise RetryLaterError from None
        except RetryAfterError as error:
            # Still rate limited after the bounded retries: wait as Telegram asked, keep it.
            raise RetryLaterError(max(1, math.ceil(error.seconds))) from None
        except ChatRecipientBlockedError:
            done.sent = len(replies)
            _log.info("watch chat recipient blocked the bot")
            if self.on_membership is not None:
                self.on_membership(action.chat, True)

    async def _reply(self, action: ChatUpdate, reply: ChatReply) -> None:
        body: dict[str, Any] = {
            "chat_id": action.chat.chat_id,
            "text": reply.text,
            "reply_markup": _keyboard(reply),
        }
        if (
            reply.edit_message_id is not None
            and isinstance(action, ButtonTap)
            and action.message_id == reply.edit_message_id
        ):
            edited = {**body, "message_id": reply.edit_message_id}
            if await self._call("editMessageText", edited):
                return
        if not await self._call("sendMessage", body):
            _log.warning("watch chat reply refused by Telegram")

    async def _answer(self, callback_id: str, text: str | None, alert: bool) -> None:
        payload = {"callback_query_id": callback_id, "text": text or "", "show_alert": alert}
        try:
            await self._call("answerCallbackQuery", payload)
        except (ConnectionError, RetryAfterError, ChatRecipientBlockedError):
            # A tap answer is best effort: Telegram drops it after a few seconds anyway.
            _log.warning("watch chat tap answer not delivered")

    async def _call(self, method: str, payload: Mapping[str, Any]) -> bool:
        """``True`` when Telegram accepted it; ``False`` for a refusal of this one request."""
        try:
            status, data = await self.transport(f"{_API}/bot{self.token}/{method}", payload)
        except (aiohttp.ClientError, OSError, ValueError):
            raise ConnectionError("Telegram unreachable") from None
        if status == 200 and data.get("ok") is True:
            return True
        code = data.get("error_code", status)
        if code == 429:
            params = data.get("parameters")
            delay = params.get("retry_after") if isinstance(params, dict) else None
            raise RetryAfterError(float(delay) if type(delay) is int and delay > 0 else 2.0)
        if code == 403:
            raise ChatRecipientBlockedError
        if type(code) is not int or code >= 500:
            raise ConnectionError("Telegram unavailable")
        description = data.get("description")
        if isinstance(description, str) and "message is not modified" in description:
            return True
        _log.warning("watch chat request refused", extra={"status": code, "method": method})
        return False
