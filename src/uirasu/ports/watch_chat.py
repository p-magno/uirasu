"""The chat contract for managing Subscriber Watches (ADR 0080, issue #207).

A transport adapter (Telegram long polling, #209) turns an update into a ``ChatText`` or a
``ButtonTap`` **only after it has checked that the update comes from a private chat with the
person who sent it**. Group, channel and inline updates never reach the watch chat. The adapter
then sends every ``ChatReply`` of the ``ChatResponse`` back to that same private chat: a response
has no recipient field, so nothing a subscriber types can send an alert or a reply elsewhere.

Also defined here:

- ``OwnerResolver``: turns a validated ``PrivateChat`` into the opaque ``owner`` id of
  ``SubscriberWatches``. How a chat id becomes an owner is chosen by whoever wires the bot.
- ``WatchChatSessions``: where an owner's unfinished draft and pending confirmation live between
  two updates.
- ``WatchSuggestions``: the extension point for evidence-backed variant suggestions (#208).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Protocol, runtime_checkable

__all__ = [
    "MAX_BUTTON_DATA_BYTES",
    "MAX_BUTTON_LABEL_LENGTH",
    "Button",
    "ButtonTap",
    "ChatReply",
    "ChatResponse",
    "ChatSession",
    "ChatText",
    "ChatUpdate",
    "OwnerResolver",
    "PendingAction",
    "PendingConfirmation",
    "PrivateChat",
    "TapAnswer",
    "VariantSuggestion",
    "WatchChatSessions",
    "WatchStep",
    "WatchSuggestions",
]

MAX_BUTTON_DATA_BYTES = 64  # Telegram's callback_data limit
MAX_BUTTON_LABEL_LENGTH = 64
_SUGGESTION_KEY = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")


def _check_update_id(value: object) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("update_id must be a non-negative int.")


@dataclass(frozen=True, slots=True)
class PrivateChat:
    """A private chat the transport adapter validated: the sender is the chat itself."""

    chat_id: int

    def __post_init__(self) -> None:
        if isinstance(self.chat_id, bool) or not isinstance(self.chat_id, int):
            raise ValueError("chat_id must be an int.")
        if self.chat_id <= 0:  # private chats have positive ids; groups and channels do not
            raise ValueError("chat_id must be a private chat id (a positive int).")

    def __repr__(self) -> str:  # keep real identifiers out of logs and tracebacks
        return "PrivateChat(chat_id=<redacted>)"


@dataclass(frozen=True, slots=True)
class ChatText:
    """A text message sent in a private chat: a command or the answer to a question."""

    update_id: int
    chat: PrivateChat
    text: str

    def __post_init__(self) -> None:
        _check_update_id(self.update_id)
        if not isinstance(self.chat, PrivateChat):
            raise TypeError(f"chat must be a PrivateChat, got {type(self.chat).__name__}.")
        if not isinstance(self.text, str):
            raise TypeError("text must be a str.")


@dataclass(frozen=True, slots=True)
class ButtonTap:
    """A tap on an inline button of a message in a private chat."""

    update_id: int
    chat: PrivateChat
    data: str
    callback_id: str
    message_id: int | None = None

    def __post_init__(self) -> None:
        _check_update_id(self.update_id)
        if not isinstance(self.chat, PrivateChat):
            raise TypeError(f"chat must be a PrivateChat, got {type(self.chat).__name__}.")
        if not isinstance(self.data, str):
            raise TypeError("data must be a str.")
        if not isinstance(self.callback_id, str) or not self.callback_id:
            raise ValueError("callback_id must be a non-empty str.")
        if self.message_id is not None and (
            isinstance(self.message_id, bool) or not isinstance(self.message_id, int)
        ):
            raise ValueError("message_id must be an int or None.")


ChatUpdate = ChatText | ButtonTap


@dataclass(frozen=True, slots=True)
class Button:
    """An inline button; ``data`` comes back in a ``ButtonTap``."""

    label: str
    data: str

    def __post_init__(self) -> None:
        if not isinstance(self.label, str) or not self.label.strip():
            raise ValueError("a button needs a label.")
        if len(self.label) > MAX_BUTTON_LABEL_LENGTH:
            raise ValueError(f"a button label has at most {MAX_BUTTON_LABEL_LENGTH} characters.")
        if not isinstance(self.data, str) or not self.data:
            raise ValueError("a button needs data.")
        if len(self.data.encode("utf-8")) > MAX_BUTTON_DATA_BYTES:
            raise ValueError(f"button data has at most {MAX_BUTTON_DATA_BYTES} bytes.")


@dataclass(frozen=True, slots=True)
class ChatReply:
    """Plain text for the private chat that sent the update, with optional rows of buttons.

    ``edit_message_id`` asks the adapter to edit that message instead of sending a new one.
    """

    text: str
    buttons: tuple[tuple[Button, ...], ...] = ()
    edit_message_id: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.text, str) or not self.text.strip():
            raise ValueError("a reply needs text.")
        rows = tuple(tuple(row) for row in self.buttons)
        for row in rows:
            if not row or not all(isinstance(button, Button) for button in row):
                raise ValueError("every button row needs at least one Button.")
        object.__setattr__(self, "buttons", rows)


@dataclass(frozen=True, slots=True)
class TapAnswer:
    """The answer to a ``ButtonTap`` (Telegram's ``answerCallbackQuery``)."""

    callback_id: str
    text: str | None = None
    alert: bool = False


@dataclass(frozen=True, slots=True)
class ChatResponse:
    """Everything to send back for one update, in order, to the chat that sent it."""

    replies: tuple[ChatReply, ...] = ()
    tap_answer: TapAnswer | None = None


class OwnerResolver(Protocol):
    """Turns a validated private chat into the opaque owner id of its Subscriber Watches."""

    def owner_of(self, chat: PrivateChat) -> str: ...


class WatchStep(StrEnum):
    """What the chat is waiting for the owner to type next."""

    WORDS = "words"
    EXCLUDED = "excluded"
    CEILING = "ceiling"
    NAME = "name"
    TEMPLATE = "template"


class PendingAction(StrEnum):
    """What a summary waits to save."""

    CREATE = "create"
    EDIT = "edit"
    TEMPLATE = "template"
    DEFAULT_TEMPLATE = "default_template"
    DELETE = "delete"


@dataclass(frozen=True, slots=True)
class VariantSuggestion:
    """A close alternative to what the owner asked for, with the evidence behind it (#208)."""

    key: str
    label: str
    evidence: str

    def __post_init__(self) -> None:
        if not isinstance(self.key, str) or not _SUGGESTION_KEY.fullmatch(self.key):
            raise ValueError("a suggestion key is a lowercase id of up to 40 characters.")
        for text, what in ((self.label, "label"), (self.evidence, "evidence")):
            if not isinstance(text, str) or not text.strip():
                raise ValueError(f"a suggestion needs a {what}.")


@dataclass(frozen=True, slots=True)
class PendingConfirmation:
    """A summary shown with [Save] [Cancel]; its ``token`` is the only way to confirm it.

    ``fields`` is the draft to save (create, edit); ``template_text`` the alert text to save;
    ``summary`` the text shown for a delete or a template change.
    """

    token: str
    action: PendingAction
    fields: Mapping[str, object] | None = None
    watch_id: str | None = None
    expected_revision: int | None = None
    template_text: str | None = None
    summary: str = ""
    suggestions: tuple[VariantSuggestion, ...] = ()
    accepted: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        object.__setattr__(self, "action", PendingAction(self.action))
        if self.action is PendingAction.CREATE:
            return
        if not isinstance(self.watch_id, str) or not self.watch_id:
            raise ValueError(f"a {self.action.value} confirmation needs the watch id.")
        revision = self.expected_revision
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
            raise ValueError(
                f"a {self.action.value} confirmation needs the positive revision it was shown at."
            )

    @property
    def request_id(self) -> str:
        """The store's idempotency key: confirming twice can never save twice."""
        return f"chat-{self.token}"


@dataclass(frozen=True, slots=True)
class ChatSession:
    """An owner's unfinished work between two updates.

    ``fields`` is the draft being built (``WatchDraft`` fields); ``watch_id`` and
    ``expected_revision`` name the watch being edited, if any. ``completed`` remembers the last
    confirmed tokens and the watch each one saved, so a repeated tap answers "already saved".
    """

    expires_at: datetime
    step: WatchStep | None = None
    fields: Mapping[str, object] = field(default_factory=dict)
    watch_id: str | None = None
    expected_revision: int | None = None
    pending: PendingConfirmation | None = None
    completed: tuple[tuple[str, str | None], ...] = ()


@runtime_checkable
class WatchChatSessions(Protocol):
    """Per-owner chat sessions; an expired session reads as missing."""

    def get(self, owner: str, *, now: datetime) -> ChatSession | None: ...

    def put(self, owner: str, session: ChatSession) -> None: ...

    def drop(self, owner: str) -> None: ...


class WatchSuggestions(Protocol):
    """Evidence-backed variants to offer before saving (#208, ADR 0081)."""

    def suggest(
        self, owner: str, fields: Mapping[str, object]
    ) -> tuple[VariantSuggestion, ...]: ...

    def apply(
        self, fields: Mapping[str, object], accepted: tuple[VariantSuggestion, ...]
    ) -> Mapping[str, object]: ...
