"""OfferOutboxPublisher: appends published alerts to the Offer Outbox (ADR 0054, ADR 0091).

The Offer Outbox is a JSON Lines file that the owner's video project only reads. Each line follows
``schemas/offer-outbox/v1.schema.json`` and carries ``schema_version``. The file is append-only:

- ``publish`` appends revision 1 of a new publication;
- ``edit`` appends the whole new message as the next revision of the same ``publication_id``, so a
  reader keeps the line with the highest revision (Two-Phase Publication, ADR 0036).

The Destination's ``target`` is the file path; a relative one is resolved against ``base_dir``
(the working directory by default). The id returned to the engine is ``<target>#<line id>``, so an
edit finds its file again after a restart without any extra state; the line itself only carries
the ``outbox-<hex>`` id.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from uirasu.domain.money import Money
from uirasu.domain.routing import Destination
from uirasu.ports.publisher import AlertFacts, AlertMessage, PublicationNotFoundError

__all__ = ["SCHEMA_VERSION", "OfferOutboxPublisher", "offer_outbox_publisher", "outbox_line"]

SCHEMA_VERSION = "1.0.0"
_SEPARATOR = "#"
_PREFIX = "outbox-"


def _money(value: Money | None) -> dict[str, Any] | None:
    if value is None:
        return None
    exact = value.quantized().amount.scaleb(value.minor_units)
    return {"amount_minor": int(exact.to_integral_value()), "currency": value.currency}


def _facts(facts: AlertFacts | None) -> dict[str, Any] | None:
    if facts is None:
        return None
    return {
        "store": facts.store,
        "price": _money(facts.price),
        "reference_price": _money(facts.reference_price),
        "median_price": _money(facts.median_price),
    }


def outbox_line(
    message: AlertMessage,
    *,
    publication_id: str,
    revision: int,
    destination_id: str,
    written_at: datetime,
) -> dict[str, Any]:
    """The Offer Outbox line (schema v1) for one revision of a publication."""
    if written_at.utcoffset() is None:
        raise ValueError("written_at must be timezone-aware.")
    moment = written_at.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return {
        "schema_version": SCHEMA_VERSION,
        "publication_id": publication_id,
        "revision": revision,
        "destination_id": destination_id,
        "written_at": moment,
        "kind": message.kind.value,
        "title": message.title,
        "price_text": message.price,
        "link": message.link,
        "coupon": message.coupon,
        "niche": message.niche,
        "seller": message.seller,
        "warnings": list(message.warnings),
        "details": list(message.details),
        "facts": _facts(message.facts),
    }


def _now() -> datetime:
    return datetime.now(UTC)


class OfferOutboxPublisher:
    """A Publisher whose Destinations are Offer Outbox files."""

    def __init__(self, base_dir: Path | None = None, clock: Callable[[], datetime] = _now) -> None:
        self._base_dir = base_dir
        self._clock = clock
        self._lock = asyncio.Lock()  # one writer at a time: revisions never collide

    def path_of(self, target: str) -> Path:
        """The file a Destination ``target`` names."""
        path = Path(target).expanduser()
        if path.is_absolute():
            return path
        return (self._base_dir if self._base_dir is not None else Path.cwd()) / path

    async def publish(self, destination: Destination, message: AlertMessage) -> str:
        line_id = f"{_PREFIX}{uuid.uuid4().hex}"
        line = outbox_line(
            message,
            publication_id=line_id,
            revision=1,
            destination_id=destination.id,
            written_at=self._clock(),
        )
        async with self._lock:
            await asyncio.to_thread(_append, self.path_of(destination.target), line)
        return f"{destination.target}{_SEPARATOR}{line_id}"

    async def edit(self, publication_id: str, message: AlertMessage) -> None:
        target, _, line_id = publication_id.rpartition(_SEPARATOR)
        if not target or not line_id.startswith(_PREFIX):
            raise PublicationNotFoundError(publication_id)
        path = self.path_of(target)
        async with self._lock:
            latest = await asyncio.to_thread(_latest, path, line_id)
            if latest is None:
                raise PublicationNotFoundError(publication_id)
            line = outbox_line(
                message,
                publication_id=line_id,
                revision=latest["revision"] + 1,
                destination_id=latest["destination_id"],
                written_at=self._clock(),
            )
            await asyncio.to_thread(_append, path, line)

    def shown(self, publication_id: str) -> str:
        """The latest line of ``publication_id`` as text, for tests and the Publisher contract."""
        target, _, line_id = publication_id.rpartition(_SEPARATOR)
        latest = _latest(self.path_of(target), line_id)
        if latest is None:
            raise PublicationNotFoundError(publication_id)
        return json.dumps(latest, ensure_ascii=False)


def _append(path: Path, line: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(line, ensure_ascii=False, separators=(",", ":")) + "\n"
    with path.open("a", encoding="utf-8") as outbox:  # one write per line: never interleaved
        outbox.write(text)


def _latest(path: Path, line_id: str) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    latest: dict[str, Any] | None = None
    with path.open(encoding="utf-8") as outbox:
        for raw in outbox:
            if line_id not in raw:
                continue
            line = json.loads(raw, parse_float=Decimal)
            if line.get("publication_id") == line_id and (
                latest is None or line["revision"] > latest["revision"]
            ):
                latest = line
    return latest


def offer_outbox_publisher() -> OfferOutboxPublisher:
    """Entry-point factory (``uirasu.publishers``: ``offer_outbox``)."""
    return OfferOutboxPublisher()
