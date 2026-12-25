"""Publisher port: Two-Phase Publication of named message parts (ADR 0008, ADR 0031, ADR 0036).

The Formatter decides what an alert says and returns an ``AlertMessage`` of named parts; a
**Publisher** only decides how a Destination shows them (a card on Discord, lines on a terminal).

- ``publish(destination, message)`` delivers the alert at once (Phase 1) and returns a
  ``publication_id``;
- ``edit(publication_id, message)`` replaces the published message with the **whole new message**
  (Phase 2), so a Publisher never merges parts, and editing twice with the same message gives the
  same result. An unknown ``publication_id`` raises ``PublicationNotFoundError``, and the engine
  skips that edit (ADR 0072).

A Publisher does not know whether ``message.link`` is an Affiliate Link: the engine builds every
link with ``uirasu.ports.affiliator.publishable_link``, which never affiliates a personal
Destination (ADR 0006). Network adapters are asynchronous (ADR 0015, ADR 0024).

``AlertMessage.facts`` (ADR 0091) carries the structured facts behind the text (store, price,
reference price, recent median) for Publishers that hand alerts to another program, such as the
Offer Outbox; a Publisher that shows text ignores it.

``AlertMessage.preview_url`` (ADR 0099) is set only when ``link`` carries an affiliate id: it is the
clean Canonical URL, and a Publisher that builds a link preview, or fetches anything from the link,
must use it instead. The person still clicks ``link``.

A Publisher that keeps something open, such as an HTTP session, may have a ``close()`` method: the
runner calls it once, when the run ends.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol, runtime_checkable

from uirasu.domain.money import Money
from uirasu.domain.routing import AlertKind, Destination
from uirasu.domain.shopper_action import ShopperAction

__all__ = [
    "AlertFacts",
    "AlertMessage",
    "DeliverySkippedError",
    "MessageRejectedError",
    "PublicationNotFoundError",
    "Publisher",
    "RecipientBlockedError",
    "link_fits",
]

_MAX_PART = 1000


def _text(value: object, what: str, *, optional: bool = False) -> None:
    if value is None and optional:
        return
    if not isinstance(value, str) or not value.strip() or len(value) > _MAX_PART:
        raise ValueError(f"{what} must be non-empty text of at most {_MAX_PART} characters.")


def link_fits(link: str) -> bool:
    """Whether an ``AlertMessage`` can carry ``link``."""
    return len(link) <= _MAX_PART


def _texts(values: object, what: str) -> tuple[str, ...]:
    if isinstance(values, str):
        raise ValueError(f"{what} must be a collection of texts, not one string.")
    items = tuple(values)  # type: ignore[arg-type]
    for item in items:
        _text(item, what)
    return items


@dataclass(frozen=True, slots=True)
class AlertFacts:
    """The structured facts behind an alert's text (ADR 0091); every one is optional.

    ``store`` is the store id (``"shopee"``); ``price`` the Offer price; ``reference_price`` the
    price the engine measures the discount against (a Curated Item's expected resale price);
    ``median_price`` the clean median of the Product's recent prices behind a Price Anomaly.
    """

    store: str | None = None
    price: Money | None = None
    reference_price: Money | None = None
    median_price: Money | None = None

    def __post_init__(self) -> None:
        _text(self.store, "store", optional=True)
        for name in ("price", "reference_price", "median_price"):
            value = getattr(self, name)
            if value is None:
                continue
            if not isinstance(value, Money):
                raise TypeError(f"{name} must be Money, got {type(value).__name__}.")
            if value.amount < Decimal(1).scaleb(-value.minor_units):  # ADR 0091: at least 1
                raise ValueError(f"{name} must be at least one minor unit, got {value}.")


@dataclass(frozen=True, slots=True)
class AlertMessage:
    """What an alert says, in named parts (ADR 0031)."""

    kind: AlertKind
    title: str
    price: str
    link: str | None  # None: a Coupon of a store without a coupon page (ADR 0071)
    coupon: str | None = None
    niche: str | None = None
    seller: str | None = None
    warnings: tuple[str, ...] = ()
    details: tuple[str, ...] = ()
    # Optional (ADR 0088): a Publisher that knows it labels the button by its kind; one that
    # does not keeps showing ``link``, which always equals ``action.url``.
    action: ShopperAction | None = None
    # Optional (ADR 0091): structured facts for Publishers that hand alerts to another program.
    facts: AlertFacts | None = None
    # Optional (ADR 0099): the clean URL to preview when ``link`` is an Affiliate Link.
    preview_url: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.kind, AlertKind):
            raise ValueError(f"kind must be an AlertKind, got {self.kind!r}.")
        if self.facts is not None and not isinstance(self.facts, AlertFacts):
            raise TypeError(f"facts must be AlertFacts, got {self.facts!r}.")
        if self.action is not None:
            if not isinstance(self.action, ShopperAction):
                raise TypeError(f"action must be a ShopperAction, got {self.action!r}.")
            if self.link != self.action.url:
                raise ValueError("link must equal action.url.")
        for name in ("title", "price"):
            _text(getattr(self, name), name)
        for name in ("link", "coupon", "niche", "seller", "preview_url"):
            _text(getattr(self, name), name, optional=True)
        if self.preview_url is not None and (self.link is None or self.link == self.preview_url):
            raise ValueError("preview_url is only for a link that differs from it.")
        object.__setattr__(self, "warnings", _texts(self.warnings, "warnings"))
        object.__setattr__(self, "details", _texts(self.details, "details"))


class PublicationNotFoundError(LookupError):
    """``edit`` was asked for a publication the Publisher does not know."""

    def __init__(self, publication_id: str) -> None:
        super().__init__(f"unknown publication {publication_id!r}")
        self.publication_id = publication_id


class MessageRejectedError(Exception):
    """A Destination refused one specific message (e.g. HTTP 400 from the channel, ADR 0072).

    Configuration and permission failures (unknown channel, missing rights, bad token) must
    not be wrapped in ``MessageRejectedError``: they raise so the runner stops and alerts the
    operator.
    """

    def __init__(self, destination_id: str, reason: str) -> None:
        super().__init__(f"destination {destination_id!r} rejected message: {reason}")
        self.destination_id = destination_id
        self.reason = reason


class DeliverySkippedError(MessageRejectedError):
    """A side Destination could not take this delivery: skip it and go on (ADR 0108).

    It is a ``MessageRejectedError``, so it is never retried, records no publication, and the
    other Destinations continue (ADR 0072). Only a Destination that is not a channel may raise it
    for its own failure, such as the Offer Outbox file on a full disk, and its Publisher must warn
    the operator. A channel's configuration and permission failures still raise as they are.
    """

    def __init__(self, destination_id: str, reason: str) -> None:
        super().__init__(destination_id, reason)
        self.args = (f"destination {destination_id!r} skipped this delivery: {reason}",)


class RecipientBlockedError(Exception):
    """The person behind a personal Destination blocked the bot (Telegram's HTTP 403, ADR 0087).

    A Publisher raises it only for a person who refused the bot, never for a channel or group
    without rights (that is a configuration failure). Subscriber delivery marks that subscriber
    blocked and stops sending to them; their watches stay.
    """

    def __init__(self, destination_id: str) -> None:
        super().__init__(f"destination {destination_id!r} blocked the bot")
        self.destination_id = destination_id


@runtime_checkable
class Publisher(Protocol):
    """Delivers alerts to Destinations and edits them in place (Two-Phase Publication)."""

    async def publish(self, destination: Destination, message: AlertMessage) -> str:
        """Publish ``message`` to ``destination`` and return its publication id."""
        ...

    async def edit(self, publication_id: str, message: AlertMessage) -> None:
        """Replace a published message with ``message``."""
        ...
