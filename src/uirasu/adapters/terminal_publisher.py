"""TerminalPublisher: prints alerts instead of posting them (offline demo, ADR 0010).

``publish`` prints the message under its Destination with a new ``terminal-N`` publication id;
``edit`` prints the whole new message for that id (ADR 0036). ``shown(publication_id)`` returns what
the "channel" currently shows, for tests and the Publisher contract.
"""

from __future__ import annotations

import sys
from typing import TextIO

from uirasu.domain.routing import Destination
from uirasu.domain.shopper_action import ShopperActionKind
from uirasu.ports.publisher import AlertMessage, PublicationNotFoundError

__all__ = ["TerminalPublisher", "render"]

# The shopper opens the store; Uirasu never orders or pays (ADR 0088).
_LABELS = {ShopperActionKind.PRODUCT: "Abrir na loja", ShopperActionKind.CART: "Abrir carrinho"}


def render(message: AlertMessage) -> str:
    """The text a terminal shows for ``message``: one part per line."""
    lines = [f"{message.title} | {message.price}"]
    lines += [part for part in (message.coupon, message.niche, message.seller) if part]
    lines += [f"! {warning}" for warning in message.warnings]
    lines += [f"- {detail}" for detail in message.details]
    if message.action is not None:
        label = _LABELS[message.action.kind]
        lines.append(f"{label}: {message.action.url}")
    elif message.link is not None:
        lines.append(message.link)
    return "\n".join(lines)


class TerminalPublisher:
    """A Publisher whose Destinations are blocks of text on a stream."""

    def __init__(self, stream: TextIO | None = None) -> None:
        self._stream = stream if stream is not None else sys.stdout
        self._shown: dict[str, tuple[Destination, AlertMessage]] = {}

    def _write(self, header: str, message: AlertMessage) -> None:
        self._stream.write(f"{header}\n{render(message)}\n\n")

    async def publish(self, destination: Destination, message: AlertMessage) -> str:
        publication_id = f"terminal-{len(self._shown) + 1}"
        self._shown[publication_id] = (destination, message)
        self._write(
            f"== publish {publication_id} -> {destination.id} [{message.kind.value}] ==", message
        )
        return publication_id

    async def edit(self, publication_id: str, message: AlertMessage) -> None:
        if publication_id not in self._shown:
            raise PublicationNotFoundError(publication_id)
        destination, _ = self._shown[publication_id]
        self._shown[publication_id] = (destination, message)
        self._write(f"== edit {publication_id} -> {destination.id} ==", message)

    def shown(self, publication_id: str) -> str:
        """What the Destination currently shows for ``publication_id``."""
        return render(self._shown[publication_id][1])


def terminal_publisher() -> TerminalPublisher:
    """Entry-point factory (``uirasu.publishers``: ``terminal``)."""
    return TerminalPublisher()
