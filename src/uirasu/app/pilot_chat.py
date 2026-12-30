"""The door of the free pilot in front of the watch chat (ADR 0086, issue #207).

``PilotChat.handle`` sees every validated private-chat update before ``WatchChat`` does:

- ``/start <code>`` with the current invite code registers a newcomer. Without a valid code the
  bot explains how to get one and **stores nothing**; the code is compared in constant time and
  is never logged, stored or passed on.
- ``/start`` from someone already registered (stopped or not) makes them active again, so a
  replaced code never locks out those already in.
- ``/parar`` stops delivery; the watches stay.
- Any update from a person who blocked the bot shows they unblocked it.
- Only active subscribers reach the watch chat, as the owner the registry gives them.
"""

from __future__ import annotations

import hmac
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from typing import Protocol

from uirasu.app.watch_chat import CALLBACK_PREFIX
from uirasu.domain.routing import Destination, DestinationKind
from uirasu.formatting.watch_chat_texts import PT_BR_CHAT as T
from uirasu.ports.feature_flags import FLAG_UNCHECKED_ALERTS, FLAG_WATCH_CHAT, FeatureFlagPort
from uirasu.ports.subscriber_watches import WatchStoreBusyError
from uirasu.ports.subscribers import Subscriber, SubscriberRegistry
from uirasu.ports.watch_chat import (
    Button,
    ButtonTap,
    ChatReply,
    ChatResponse,
    ChatText,
    ChatUpdate,
    PrivateChat,
    TapAnswer,
)

__all__ = [
    "MIN_INVITE_LENGTH",
    "InviteCode",
    "PilotChat",
    "RegistryAddressBook",
    "RegistryOwners",
    "unchecked_alerts_gate",
    "watch_chat_gate",
]

MIN_INVITE_LENGTH = 8
_COMMAND = re.compile(r"/([A-Za-z_]+)(?:@\w+)?(?:\s+(.*))?\Z", re.DOTALL)


class InviteCode:
    """The pilot's invite code. Only its digest is kept, and it never shows in ``repr``."""

    __slots__ = ("_digest",)

    def __init__(self, code: str) -> None:
        if not isinstance(code, str):
            raise TypeError("the invite code must be a str.")
        code = code.strip()
        if len(code) < MIN_INVITE_LENGTH or any(char.isspace() for char in code):
            raise ValueError(
                f"the invite code needs at least {MIN_INVITE_LENGTH} characters and no spaces."
            )
        self._digest = sha256(code.encode()).digest()

    def matches(self, candidate: str) -> bool:
        """Constant time: comparing digests hides both the length and the matching prefix."""
        typed = sha256(candidate.strip().encode()).digest()
        return hmac.compare_digest(typed, self._digest)

    def __repr__(self) -> str:
        return "InviteCode(<redacted>)"


def watch_chat_gate(flags: FeatureFlagPort | None) -> Callable[[], bool]:
    """The intake's switch: closed without flags, by default, and while the flag is off."""

    def is_open() -> bool:
        return flags is not None and flags.is_enabled(FLAG_WATCH_CHAT, default=False)

    return is_open


def unchecked_alerts_gate(flags: FeatureFlagPort | None) -> Callable[[], bool]:
    """The switch of alerts without a checked link: its own flag and the pilot's (ADR 0116)."""
    pilot = watch_chat_gate(flags)

    def is_open() -> bool:
        return (
            flags is not None and pilot() and flags.is_enabled(FLAG_UNCHECKED_ALERTS, default=False)
        )

    return is_open


class _Handles(Protocol):
    def handle(self, update: ChatUpdate) -> ChatResponse: ...


@dataclass(frozen=True)
class RegistryOwners:
    """``OwnerResolver`` for ``WatchChat``: the owner the registry gave this person."""

    registry: SubscriberRegistry

    def owner_of(self, chat: PrivateChat) -> str:
        found = self.registry.find(chat.chat_id)
        if found is None:
            raise LookupError("not a pilot subscriber")
        return found.owner


@dataclass(frozen=True)
class RegistryAddressBook:
    """``SubscriberAddressBook`` over the registry: only active subscribers get alerts.

    ``publisher`` names the Publisher plugin that reaches a Telegram private chat.
    """

    registry: SubscriberRegistry
    publisher: str
    clock: Callable[[], datetime]

    def __post_init__(self) -> None:
        # Validates the plugin name the same way a Destination does, before any delivery.
        Destination("check", DestinationKind.PERSONAL, self.publisher, "1")

    def destination(self, owner: str) -> Destination | None:
        found = self.registry.get(owner)
        if found is None or not found.active:
            return None
        return Destination(owner, DestinationKind.PERSONAL, self.publisher, str(found.telegram_id))

    def blocked(self, owner: str, *, at: datetime) -> None:
        if self.registry.get(owner) is not None:
            self.registry.mark_blocked(owner, now=at)


def _reply(text: str, update: ChatUpdate) -> ChatResponse:
    tap = TapAnswer(update.callback_id, text) if isinstance(update, ButtonTap) else None
    return ChatResponse((ChatReply(text),), tap)


@dataclass
class PilotChat:
    """Gate every update through the pilot registry, then hand it to the watch chat."""

    registry: SubscriberRegistry
    watch_chat: _Handles
    invite: InviteCode
    clock: Callable[[], datetime]

    def handle(self, update: ChatUpdate) -> ChatResponse:
        if not isinstance(update, ChatText | ButtonTap):
            raise TypeError(f"expected ChatText or ButtonTap, got {type(update).__name__}.")
        try:
            return self._handle(update)
        except WatchStoreBusyError:
            # A locked store is momentary: say so, like the watch chat, and keep reading.
            return _reply(T.BUSY, update)

    def _handle(self, update: ChatUpdate) -> ChatResponse:
        found = self.registry.find(update.chat.chat_id)
        if found is not None and found.blocked_at is not None:
            found = self.registry.unblock(found.owner, now=self.clock())
        command = _COMMAND.match(update.text.strip()) if isinstance(update, ChatText) else None
        name = command.group(1).casefold() if command else None
        if name == "start":
            return self._start(update, found, (command.group(2) or "").strip())  # type: ignore[union-attr]
        if name == "parar":
            return self._stop(update, found)
        if found is None:
            return _reply(T.INVITE_NEEDED, update)
        if not found.active:
            return _reply(T.STOPPED_HINT, update)
        return self.watch_chat.handle(update)

    def membership(self, chat: PrivateChat, blocked: bool) -> None:
        """The person blocked (or unblocked) the bot. Never registers anyone."""
        found = self.registry.find(chat.chat_id)
        if found is None:
            return
        if blocked:
            self.registry.mark_blocked(found.owner, now=self.clock())
        elif found.blocked_at is not None:
            self.registry.unblock(found.owner, now=self.clock())

    def _start(self, update: ChatUpdate, found: Subscriber | None, code: str) -> ChatResponse:
        if found is not None:
            was_active = found.active
            self.registry.join(found.telegram_id, now=self.clock())
            return self._welcome(T.WELCOME if was_active else T.WELCOME_BACK)
        if not code:
            return _reply(T.INVITE_NEEDED, update)
        if not self.invite.matches(code):
            return _reply(T.INVITE_INVALID, update)
        self.registry.join(update.chat.chat_id, now=self.clock())
        return self._welcome(T.WELCOME)

    def _stop(self, update: ChatUpdate, found: Subscriber | None) -> ChatResponse:
        if found is None:
            return _reply(T.INVITE_NEEDED, update)
        self.registry.stop(found.owner, now=self.clock())
        return _reply(T.STOPPED, update)

    @staticmethod
    def _welcome(first: str) -> ChatResponse:
        menu = (
            Button(T.MENU_NEW, f"{CALLBACK_PREFIX}:new"),
            Button(T.MENU_LIST, f"{CALLBACK_PREFIX}:list"),
        )
        return ChatResponse((ChatReply(f"{first}\n\n{T.HELP}", (menu,)),))
