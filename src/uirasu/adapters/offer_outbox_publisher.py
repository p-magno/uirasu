"""OfferOutboxPublisher: appends published alerts to the Offer Outbox (ADR 0054, ADR 0091).

The Offer Outbox is a JSON Lines file that the owner's video project only reads. Each line follows
``schemas/offer-outbox/v1.schema.json`` and carries ``schema_version``. The file is append-only:

- ``publish`` appends revision 1 of a new publication;
- ``edit`` appends the whole new message as the next revision of the same ``publication_id``, so a
  reader keeps the line with the highest revision (Two-Phase Publication, ADR 0036).

The Destination's ``target`` is the file path; a relative one is resolved against ``base_dir``
(the working directory by default). The id returned to the engine is ``<target>#<line id>``, so an
edit finds its file again after a restart without any extra state; the line itself only carries
the ``outbox-<hex>`` id. A target too long for a publication id is refused before anything is
written, so the engine never loses a line it already wrote.

Every write runs in a worker thread that holds one process-wide lock from reading the latest
revision to the end of the write: a cancelled ``publish`` or ``edit`` stops waiting, but its write
still finishes before the next one reads the file, so revisions never repeat. A file that ends in
a cut line (a write that failed half-way) is never appended to or rewritten: every later write is
skipped until the owner repairs the file by hand.

A failed write never stops the channels (ADR 0108). A damaged file (``OfferOutboxDamagedError``) or
a disk error (``OSError``) becomes a ``DeliverySkippedError``: the engine records no publication and
goes on with the other Destinations. Each skip is logged, and ``alerts``, when set, tells the
operator at most once per file per ``ALERT_COOLDOWN``. The translation happens here, before the
``RetryPolicy`` sees the error, because ``TimeoutError`` and ``ConnectionError`` are ``OSError``s it
would retry. An edit of a publication that left the file (the owner cleared it) is a skip too, and
still a ``PublicationNotFoundError``.
"""

from __future__ import annotations

import asyncio
import errno
import json
import logging
import os
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path, PureWindowsPath
from typing import Any, TypeVar

from uirasu.domain.money import Money
from uirasu.domain.routing import Destination
from uirasu.ports.ops_alerts import AlertSeverity, OpsAlert, OpsAlertPort
from uirasu.ports.publisher import (
    AlertFacts,
    AlertMessage,
    DeliverySkippedError,
    PublicationNotFoundError,
)
from uirasu.ports.source import check_ids

__all__ = [
    "ALERT_COOLDOWN",
    "SCHEMA_VERSION",
    "OfferOutboxDamagedError",
    "OfferOutboxPublisher",
    "offer_outbox_publisher",
    "outbox_line",
]

T = TypeVar("T")

SCHEMA_VERSION = "1.0.0"
ALERT_COOLDOWN = timedelta(minutes=60)
_ALERT_TIMEOUT_SECONDS = 10.0  # an alert port that hangs must not hold the delivery
_SEPARATOR = "#"
_PREFIX = "outbox-"
# Held by the thread that writes, never by the awaiting coroutine, so a cancellation cannot free it
# while a write is still running. One lock for the process: every Offer Outbox file shares it.
_WRITE_LOCK = threading.Lock()
_log = logging.getLogger("uirasu.offer_outbox")

# What the operator reads (pt-BR): what failed, what to do.
_CUT = (
    "a última linha do arquivo está incompleta (uma gravação parou no meio)",
    "abra o arquivo e apague à mão a última linha, a incompleta.",
)
_UNREADABLE = (
    "uma linha do arquivo está ilegível",
    "abra o arquivo e corrija ou apague à mão a linha ilegível.",
)
_GONE = (
    "a linha que seria atualizada não está mais no arquivo",
    "nada, se você limpou o arquivo; se não, confira se ele foi movido ou se o disco está fora.",
)
_NO_PERMISSION = (
    "sem permissão para gravar o arquivo",
    "confira a permissão de escrita do arquivo e da pasta.",
)
_NOT_FOUND = (
    "a pasta ou o disco do arquivo não foi encontrado",
    "confira se o disco está conectado e se a pasta existe.",
)
_DISK_ERRORS = {
    errno.ENOSPC: ("o disco está cheio", "libere espaço no disco."),
    errno.EACCES: _NO_PERMISSION,
    errno.EPERM: _NO_PERMISSION,
    errno.EROFS: _NO_PERMISSION,
    errno.ENOENT: _NOT_FOUND,
    errno.ENOTDIR: _NOT_FOUND,
}


class OfferOutboxDamagedError(RuntimeError):
    """The Offer Outbox file holds a cut or unreadable line; nothing was written to it."""

    def __init__(self, path: Path, *, unreadable: bool = False) -> None:
        super().__init__(
            f"{path} holds an unreadable line; nothing was written. "
            "Fix or remove that line by hand."
            if unreadable
            else f"{path} ends in an incomplete line (a write failed half-way); nothing was "
            "written. Remove the incomplete last line by hand before publishing again."
        )
        self.path = path
        self.unreadable = unreadable


class _PublicationGoneError(DeliverySkippedError, PublicationNotFoundError):
    """The publication left the file: not found (port contract), and a skip for the engine."""

    def __init__(self, publication_id: str, destination_id: str, reason: str) -> None:
        super().__init__(destination_id, reason)
        self.publication_id = publication_id


def _file_name(target: str) -> str:
    """Only the last part of ``target``, for logs and alerts; both kinds of separator count."""
    return PureWindowsPath(target).name


def _explain(error: Exception | None, name: str) -> tuple[str, str, str]:
    """The reason for the log, then what failed and what to do for the operator."""
    if error is None:
        return (f"the publication is no longer in {name}", *_GONE)
    if isinstance(error, OfferOutboxDamagedError):
        if error.unreadable:
            return (f"{name} holds an unreadable line", *_UNREADABLE)
        return (f"{name} ends in an incomplete line", *_CUT)
    kind = type(error).__name__
    code = error.errno if isinstance(error, OSError) else None
    unknown = (f"erro de disco ({kind})", "confira o disco e a pasta do arquivo.")
    # Never str(error): an OSError carries the full path.
    return (f"{kind} (errno {code}) on {name}", *_DISK_ERRORS.get(code or 0, unknown))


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

    def __init__(
        self,
        base_dir: Path | None = None,
        clock: Callable[[], datetime] = _now,
        alerts: OpsAlertPort | None = None,
    ) -> None:
        self._base_dir = base_dir
        self._clock = clock
        # Public: the entry-point factory takes no arguments, so the caller sets it after loading.
        self.alerts = alerts
        self._alerted_at: dict[str, datetime] = {}  # by file; a successful write removes it
        self._untold: dict[str, int] = {}  # skipped writes no delivered alert has counted yet

    def path_of(self, target: str) -> Path:
        """The file a Destination ``target`` names."""
        path = Path(target).expanduser()
        if path.is_absolute():
            return path
        return (self._base_dir if self._base_dir is not None else Path.cwd()) / path

    async def publish(self, destination: Destination, message: AlertMessage) -> str:
        line_id = f"{_PREFIX}{uuid.uuid4().hex}"
        publication_id = f"{destination.target}{_SEPARATOR}{line_id}"
        try:  # the engine stores the id with this same rule: refuse it before writing, not after
            check_ids(
                destination.id, publication_id, owner_name="destination", item_name="publication_id"
            )
        except ValueError as error:
            raise ValueError(
                f"Destination {destination.id!r}: target {destination.target!r} gives a "
                "publication id the engine cannot store; use a shorter path."
            ) from error
        line = outbox_line(
            message,
            publication_id=line_id,
            revision=1,
            destination_id=destination.id,
            written_at=self._clock(),
        )
        target = destination.target
        file, _, error = await self._attempt(target, lambda path: _publish_line(path, line))
        if error is not None:
            reason = await self._skipped(file, target, destination.id, "publish", error)
            raise DeliverySkippedError(destination.id, reason) from error
        self._alerted_at.pop(file, None)
        return publication_id

    async def edit(self, publication_id: str, message: AlertMessage) -> None:
        target, _, line_id = publication_id.rpartition(_SEPARATOR)
        if not target or not line_id.startswith(_PREFIX):
            raise PublicationNotFoundError(publication_id)
        written_at = self._clock()

        def next_revision(latest: dict[str, Any]) -> dict[str, Any]:
            return outbox_line(
                message,
                publication_id=line_id,
                revision=latest["revision"] + 1,
                destination_id=latest["destination_id"],
                written_at=written_at,
            )

        # An edit is not told its Destination's id; the file name stands for it (the engine knows).
        name = _file_name(target)
        file, found, error = await self._attempt(
            target, lambda path: _edit_line(path, line_id, next_revision)
        )
        if error is not None:
            reason = await self._skipped(file, target, name, "edit", error)
            raise DeliverySkippedError(name, reason) from error
        if not found:
            reason = await self._skipped(file, target, name, "edit", None)
            raise _PublicationGoneError(publication_id, name, reason)
        self._alerted_at.pop(file, None)

    async def _attempt(
        self, target: str, write: Callable[[Path], T]
    ) -> tuple[str, T | None, Exception | None]:
        """Run ``write`` in a worker thread: the file's key, its result, and what a skip caught."""

        def work() -> tuple[str, T | None, Exception | None]:
            file = self._file_key(target)  # reads the disk, so it stays off the event loop
            try:
                return file, write(self.path_of(target)), None
            except (OfferOutboxDamagedError, OSError) as error:
                return file, None, error

        return await asyncio.to_thread(work)

    def _file_key(self, target: str) -> str:
        """One key for every spelling of a path; the target itself when it cannot be resolved."""
        try:
            return os.path.normcase(self.path_of(target).resolve())
        except (OSError, RuntimeError):  # RuntimeError: a symlink loop on Python 3.11
            return target

    async def _skipped(
        self,
        file: str,
        target: str,
        destination_id: str,
        operation: str,
        error: Exception | None,
    ) -> str:
        """Log a skipped write, tell the operator when it is time, and return the reason."""
        name = _file_name(target)
        reason, failed, advice = _explain(error, name)
        skipped = self._untold[file] = self._untold.get(file, 0) + 1
        _log.warning(
            "offer outbox write skipped",
            extra={
                "destination": destination_id,
                "file": name,
                "operation": operation,
                "error_type": None if error is None else type(error).__name__,
                "reason": reason,
                "skipped": skipped,
            },
        )
        if self.alerts is None:
            return reason
        now, before = self._clock(), self._alerted_at.get(file)
        if before is not None and now - before < ALERT_COOLDOWN:
            return reason
        self._alerted_at[file] = now  # before the send: a dead port is not called every time
        alert = OpsAlert(
            title=f"Offer Outbox: gravação pulada em {name}",
            body=(
                f"O que falhou: {failed}.\n"
                "Os canais continuam recebendo normalmente.\n"
                f"Gravações puladas desde o último aviso: {skipped}.\n"
                f"O que fazer: {advice}"
            ),
            severity=AlertSeverity.WARNING,
            component="offer_outbox",
        )
        self._untold[file] = 0  # this alert owns its count: another one may start meanwhile
        delivered = False
        try:
            delivered = await _send(self.alerts, alert)
        finally:
            if not delivered:  # also when cancelled: the next alert tells it
                self._untold[file] += skipped
        return reason

    def shown(self, publication_id: str) -> str:
        """The latest line of ``publication_id`` as text, for tests and the Publisher contract."""
        target, _, line_id = publication_id.rpartition(_SEPARATOR)
        latest = _latest(self.path_of(target), line_id)
        if latest is None:
            raise PublicationNotFoundError(publication_id)
        return json.dumps(latest, ensure_ascii=False)


async def _send(alerts: OpsAlertPort, alert: OpsAlert) -> bool:
    """Send ``alert``; an alert port that fails, raises, or hangs never breaks the delivery."""
    failure = "refused"
    try:
        if await asyncio.wait_for(alerts.send(alert), _ALERT_TIMEOUT_SECONDS):
            return True
    except Exception as error:
        failure = type(error).__name__
    _log.warning("offer outbox alert not delivered", extra={"error_type": failure})
    return False


def _publish_line(path: Path, line: dict[str, Any]) -> None:
    with _WRITE_LOCK:
        _append(path, line)


def _edit_line(
    path: Path, line_id: str, next_revision: Callable[[dict[str, Any]], dict[str, Any]]
) -> bool:
    """Append the next revision of ``line_id``; False when the file holds no such publication."""
    with _WRITE_LOCK:  # the read and the write are one step: no other write can come between
        _refuse_a_cut_line(path)
        latest = _latest(path, line_id)
        if latest is None:
            return False
        _append(path, next_revision(latest))
        return True


def _refuse_a_cut_line(path: Path) -> None:
    if not path.is_file():
        return
    with path.open("rb") as outbox:
        if outbox.seek(0, os.SEEK_END) == 0:
            return
        outbox.seek(-1, os.SEEK_END)
        if outbox.read(1) != b"\n":
            raise OfferOutboxDamagedError(path)


def _append(path: Path, line: dict[str, Any]) -> None:
    """Append one whole line; a file that ends in a cut line is left as it is (never rewritten)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    _refuse_a_cut_line(path)
    data = (json.dumps(line, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    with path.open("ab") as outbox:  # one write per line, at the end of the file
        outbox.write(data)


def _latest(path: Path, line_id: str) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    latest: dict[str, Any] | None = None
    try:
        with path.open(encoding="utf-8") as outbox:
            for raw in outbox:
                if line_id not in raw:
                    continue
                line = _parsed(raw)
                if line.get("publication_id") == line_id and (
                    latest is None or line["revision"] > latest["revision"]
                ):
                    latest = line
    except ValueError as error:  # invalid UTF-8, invalid JSON, or not an Offer Outbox line
        raise OfferOutboxDamagedError(path, unreadable=True) from error
    return latest


def _parsed(raw: str) -> dict[str, Any]:
    line = json.loads(raw, parse_float=Decimal)
    if (
        not isinstance(line, dict)
        or type(line.get("revision")) is not int
        or not isinstance(line.get("destination_id"), str)
    ):
        raise ValueError("not an Offer Outbox line")
    return line


def offer_outbox_publisher() -> OfferOutboxPublisher:
    """Entry-point factory (``uirasu.publishers``: ``offer_outbox``)."""
    return OfferOutboxPublisher()
