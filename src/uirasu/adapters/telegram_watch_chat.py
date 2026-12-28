"""Bind the single Telegram intake to the owner-scoped watch workflow.

Pass the private runner's owner resolver to WatchChat before starting this adapter.
No credentials, chat IDs, raw callbacks or message text are logged here.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import aiohttp

from uirasu.adapters.telegram_ops_alerts import TelegramTransport
from uirasu.adapters.telegram_polling import (
    Handler,
    TelegramPolling,
    Update,
    _private_action,
    post,
)
from uirasu.ports.watch_chat import (
    ButtonTap,
    ChatReply,
    ChatResponse,
    ChatText,
    ChatUpdate,
    PrivateChat,
)

_log = logging.getLogger(__name__)


def decode(update: Update) -> ChatUpdate | None:
    """Ignore non-text updates and reject untrusted recipient or button data."""
    if not _private_action(update):
        return None
    uid = update["update_id"]
    tap = update.get("callback_query")
    if tap is None:
        message = update["message"]
        text = message.get("text")
        if isinstance(text, str):
            return ChatText(uid, PrivateChat(message["chat"]["id"]), text)
        return None
    data = tap.get("data")
    cid = tap.get("id")
    mid = tap["message"].get("message_id")
    if not isinstance(cid, str) or not cid or type(mid) is not int or mid <= 0:
        return None
    if not isinstance(data, str) or not 1 <= len(data.encode()) <= 64:
        return None
    return ButtonTap(uid, PrivateChat(tap["from"]["id"]), data, cid, mid)


@dataclass
class TelegramWatchChat:
    """Start poller().run() alongside the runner. Calls handle once per accepted action."""

    token: str = field(repr=False)
    handle: Callable[[ChatUpdate], ChatResponse]
    transport: TelegramTransport = post
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep

    def poller(self, state_dir: Path, discover: Handler | None = None) -> TelegramPolling:
        return TelegramPolling(
            self.token, state_dir, self.receive, discover, self.transport, self.sleep
        )

    async def receive(self, incoming: Update) -> None:
        action = decode(incoming)
        if action is None:
            return
        result = self.handle(action)
        answer = result.tap_answer
        if answer and isinstance(action, ButtonTap):
            await self._send(
                "answerCallbackQuery",
                {
                    "callback_query_id": action.callback_id,
                    "text": answer.text or "",
                    "show_alert": answer.alert,
                },
            )
        for reply in result.replies:
            await self._reply(action, reply)

    async def _reply(self, action: ChatUpdate, reply: ChatReply) -> None:
        keyboard = [
            [{"text": b.label, "callback_data": b.data} for b in row] for row in reply.buttons
        ]
        body = {
            "chat_id": action.chat.chat_id,
            "text": reply.text,
            "reply_markup": {"inline_keyboard": keyboard},
        }
        if (
            reply.edit_message_id
            and isinstance(action, ButtonTap)
            and (action.message_id == reply.edit_message_id)
        ):
            status = await self._send("editMessageText", {**body, "message_id": action.message_id})
            if status != 400:
                return
        await self._send("sendMessage", body)

    async def _send(self, method: str, payload: dict[str, Any]) -> int:
        """Retry explicit rate limits without re-running a completed watch mutation."""
        url = f"https://api.telegram.org/bot{self.token.strip()}/{method}"
        for attempt in range(3):
            try:
                status, data = await self.transport(url, payload)
            except (OSError, aiohttp.ClientError, ValueError):
                _log.warning("watch response transport failed")
                return 503
            if status == 200 and data.get("ok") is True:
                return status
            if status == 400 and "message is not modified" in str(data.get("description")):
                return 200
            if status != 429 or attempt == 2:
                _log.warning("watch response rejected", extra={"status": status})
                return status
            options = data.get("parameters")
            wait = options.get("retry_after") if isinstance(options, dict) else None
            await self.sleep(wait if type(wait) is int and wait > 0 else 2)
        return 429
