"""StorefrontPublisher: pushes whole Offers to the Storefront Worker, signed (ADR 0110).

``publish`` and ``edit`` both send ``POST /api/offers`` with the complete Offer as it is now
(``schemas/storefront-push/v1.schema.json``), through the Egress HTTP Gateway. The Destination's
``target`` is the Worker's base URL. The secret comes from ``UIRASU_STOREFRONT_SECRET``.

- **Identity:** the id returned to the engine is ``<base URL>#<sf-id>.<code>.<destination>``: all an
  edit needs, the Tracked Link code included, so it works after a restart with no other state.
- **Revision:** microseconds since 1970, and always above the last one this Publisher used, so a
  clock that steps back cannot make an edit older than the message it replaces.
- **Attempts:** each request has its own time, nonce and signature. When a ``publish`` fails
  without an answer, the Worker may have stored it, so the identity of that attempt is kept for a
  while and the next ``publish`` of the same alert to the same page takes it over: a retry never
  puts the Offer on the page twice.
- **Retries keep the revision:** it belongs to the edit, not to the attempt. Another edit can be
  delivered while the ``RetryPolicy`` waits, and the retry of the older one must then be ``stale``.
  The engine hands the same ``AlertMessage`` object to every attempt of one edit and builds a new
  one for every other edit, so the object says which edit it is, even when the text goes back.
  A ``publish`` is built again for each attempt, and gets a new revision only if its text changed.
- **Address:** the base URL is part of the id, so after the ``target`` changes, edits of older
  Offers still go to the old address. If it no longer answers there (a 404 or a redirect), such an
  edit raises ``StorefrontConfigurationError`` and stops the runner. Keep the old address
  answering: Cloudflare serves ``workers.dev`` and an own domain at the same time.
- **Public only:** a personal Destination, or a kind that belongs to a person, is a wrong Routing
  Rule. It raises ``StorefrontConfigurationError`` before anything is sent.
- **Ended Offers:** the owner suspended any notice of them on the page, so the two phrases the
  Formatter uses for that are left out, and the rest of the message is sent as usual.

What a failure of the page does to the run is decided in one place, ``_page_failure``, with the
policy ADR 0072 gives to channels.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import string
import uuid
from collections import deque
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import InvalidOperation
from enum import Enum
from typing import Any

from aiohttp.abc import AbstractResolver

from uirasu import __version__
from uirasu.domain.money import Money
from uirasu.domain.routing import AlertKind, Destination
from uirasu.formatting.catalog import CATALOGS, phrase
from uirasu.gateway.client import EgressHttpGateway
from uirasu.gateway.rate_limit import RateLimiter
from uirasu.gateway.ssrf import RedirectPolicy
from uirasu.ports.http_client import (
    EgressError,
    HttpClient,
    HttpRequest,
    HttpResponse,
    RateLimitExhaustedError,
    TransportError,
)
from uirasu.ports.publisher import (
    AlertFacts,
    AlertMessage,
    MessageRejectedError,
    PublicationNotFoundError,
)
from uirasu.ports.source import check_ids

__all__ = [
    "SCHEMA_VERSION",
    "STOREFRONT_SECRET_ENV",
    "StorefrontConfigurationError",
    "StorefrontPublisher",
    "signed_headers",
    "storefront_gateway",
    "storefront_publisher",
]

_log = logging.getLogger("uirasu.storefront")

STOREFRONT_SECRET_ENV = "UIRASU_STOREFRONT_SECRET"  # noqa: S105 - the variable's name, not a secret
MIN_SECRET_LENGTH = 32
SCHEMA_VERSION = "1.0.0"
PUSH_PATH = "/api/offers"  # part of the signed text
MAX_BODY_BYTES = 256 * 1024
MAX_REVISION = 2**53 - 1
# How many unresolved attempts are remembered, and for how long: far longer than the RetryPolicy
# takes, short enough that an equal alert of another day is another Offer.
MAX_UNRESOLVED = 256
UNRESOLVED_FOR = timedelta(hours=1)

_PUBLIC_KINDS = frozenset(
    {AlertKind.PROMOTION, AlertKind.POSSIBLE_PRICE_BUG, AlertKind.COUPON, AlertKind.PERK}
)
# The https_url of the schema, character by character; a test compares them.
HTTPS_URL_PATTERN = (
    r"^https://(?:[A-Za-z0-9-]+\.)+[A-Za-z][A-Za-z0-9-]*(?::[1-5]?[0-9]{1,4})?"
    r"(?:[/?#][^\u0000-\u0020\u007f-\u00a0]*)?$(?!\n)"
)
_HTTPS_URL = re.compile(HTTPS_URL_PATTERN)
_BASE = r"https://(?:[a-z0-9-]+\.)+[a-z][a-z0-9-]*(?::[1-9][0-9]{0,4})?"
_BASE_RE = re.compile(_BASE)
_PUBLICATION_RE = re.compile(
    rf"(?P<base>{_BASE})#(?P<id>sf-[0-9a-f]{{32}})"
    r"\.(?P<code>[A-Za-z0-9]{8})\.(?P<destination_id>[a-z0-9][a-z0-9_-]{0,63})"
)
_MAX_PORT = 65535
_SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_MAX_SLUG = 32
_CODE_ALPHABET = string.ascii_letters + string.digits
_CODE_LENGTH = 8
_MAX_NEW_CODES = 3  # one collision is already next to impossible: more means something is wrong
_MAX_ANSWER_BYTES = 64 * 1024
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MICROSECOND = timedelta(microseconds=1)


class StorefrontConfigurationError(RuntimeError):
    """The secret, the target, the route, or the Worker itself is set up wrong.

    It is not a ``MessageRejectedError``: another message would fail the same way, so the runner
    stops and the operator sees it (ADR 0072, item 5).
    """


class _Fault(Enum):
    MESSAGE = "this message was refused"
    TRANSIENT = "the page is down for now"
    CONFIGURATION = "the page is set up wrong"


@dataclass(frozen=True, slots=True)
class _Publication:
    """One Offer on one page: everything an edit has to know."""

    base: str
    id: str
    code: str
    destination_id: str

    def __str__(self) -> str:
        return f"{self.base}#{self.id}.{self.code}.{self.destination_id}"

    @classmethod
    def parse(cls, publication_id: str) -> _Publication:
        found = _PUBLICATION_RE.fullmatch(publication_id)
        if found is None:
            raise PublicationNotFoundError(publication_id)
        return cls(**found.groupdict())


@dataclass(slots=True)
class _Push:
    """One publish or edit, whatever the number of attempts it takes."""

    publication: _Publication  # carries the last Tracked Link code tried
    revision: int
    offer: dict[str, Any]


@dataclass(frozen=True, slots=True)
class _Unresolved:
    """A ``publish`` that failed without saying whether the Worker stored it."""

    alert: str
    push: _Push
    at: datetime


@dataclass(frozen=True, slots=True)
class _UnresolvedEdit:
    """An ``edit`` that failed, with the message object its retry will bring again."""

    message: AlertMessage
    push: _Push


def _page_failure(publication: _Publication, fault: _Fault, reason: str) -> Exception:
    """The error for a failure of the page: the one place that decides what it does to the run.

    Today the policy of the channels (ADR 0072): a refused message is skipped, a page that is down
    is retried by the ``RetryPolicy``, and a wrong setup stops the runner.
    """
    if fault is _Fault.MESSAGE:
        return MessageRejectedError(publication.destination_id, reason)
    if fault is _Fault.TRANSIENT:
        return TransportError(reason, url=publication.base)
    return StorefrontConfigurationError(f"Destination {publication.destination_id!r}: {reason}")


def _fault_of(status: int, word: str | None) -> _Fault:
    if status in {400, 413}:
        return _Fault.MESSAGE
    if status == 429 or status >= 500 or (status, word) == (409, "replayed"):
        return _Fault.TRANSIENT
    return _Fault.CONFIGURATION


def signed_headers(secret: bytes, body: bytes, *, timestamp: int, nonce: str) -> dict[str, str]:
    """The headers that prove to the Worker who sent exactly this body, and when (ADR 0110)."""
    digest = hashlib.sha256(body).hexdigest()
    text = "\n".join(["v1", "POST", PUSH_PATH, str(timestamp), nonce, digest])
    signature = hmac.new(secret, text.encode("ascii"), hashlib.sha256).hexdigest()
    return {
        "Content-Type": "application/json; charset=utf-8",
        "X-Uirasu-Timestamp": str(timestamp),
        "X-Uirasu-Nonce": nonce,
        "X-Uirasu-Signature": f"v1={signature}",
    }


def _new_code() -> str:
    return "".join(secrets.choice(_CODE_ALPHABET) for _ in range(_CODE_LENGTH))


def _base_url(destination: Destination) -> str:
    base = destination.target.strip().removesuffix("/").lower()
    port = base.rpartition(":")[2]
    if not _BASE_RE.fullmatch(base) or (port.isdigit() and int(port) > _MAX_PORT):
        # The target is not repeated: a wrong one may carry a credential.
        raise StorefrontConfigurationError(
            f"Destination {destination.id!r}: target must be the https base URL of the Storefront "
            "Worker, with a named host and no path, query or credentials."
        )
    return base


def _check_kind(message: AlertMessage, destination_id: str) -> None:
    if message.kind not in _PUBLIC_KINDS:
        raise StorefrontConfigurationError(
            f"Destination {destination_id!r}: a {message.kind.value} alert belongs to a person and "
            "never goes to the public Storefront; fix the Routing Rule."
        )


def _money(value: Money | None) -> dict[str, Any] | None:
    """Whole minor units, or None for an amount the contract cannot carry (facts are optional)."""
    if value is None:
        return None
    try:
        minor = int(value.quantized().amount.scaleb(value.minor_units))
    except InvalidOperation:
        return None
    if not 1 <= minor <= MAX_REVISION:  # the same limit: the integers JavaScript keeps exact
        return None
    return {"amount_minor": minor, "currency": value.currency}


def _facts(facts: AlertFacts | None) -> dict[str, Any] | None:
    if facts is None:
        return None
    return {
        "store": facts.store,
        "price": _money(facts.price),
        "reference_price": _money(facts.reference_price),
        "median_price": _money(facts.median_price),
    }


def _store_slug(message: AlertMessage) -> str | None:
    """The store in the Tracked Link's address; None when the message has no store or no link."""
    if message.link is None or message.facts is None or message.facts.store is None:
        return None
    slug = message.facts.store.replace("_", "-")
    return slug if len(slug) <= _MAX_SLUG and _SLUG_RE.fullmatch(slug) else None


def _answer(response: HttpResponse) -> dict[str, Any]:
    """The JSON object the Worker answered, or an empty one for anything else."""
    try:
        answer = json.loads(response.body)
    except (ValueError, RecursionError):
        return {}
    return answer if isinstance(answer, dict) else {}


def _now() -> datetime:
    return datetime.now(UTC)


class StorefrontPublisher:
    """A Publisher whose Destinations are Storefront Workers."""

    def __init__(
        self,
        secret: str,
        http: HttpClient,
        *,
        clock: Callable[[], datetime] = _now,
        catalogs: Mapping[str, Mapping[str, str]] = CATALOGS,
        closer: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._secret = _usable(secret)
        self._http = http
        self._clock = clock
        self._closer = closer
        texts = catalogs.values()
        self._ended = {phrase(t, key) for t in texts for key in ("ended", "coupon_ended")}
        self._stale = {phrase(t, "stale_offer") for t in texts}
        self._last_revision = 0
        self._unresolved: deque[_Unresolved] = deque(maxlen=MAX_UNRESOLVED)
        self._unresolved_edits: deque[_UnresolvedEdit] = deque(maxlen=MAX_UNRESOLVED)

    async def publish(self, destination: Destination, message: AlertMessage) -> str:
        if destination.is_personal:
            raise StorefrontConfigurationError(
                f"Destination {destination.id!r} is personal and the Storefront is public: use a "
                "third_party Destination."
            )
        _check_kind(message, destination.id)
        fresh = _Publication(
            _base_url(destination), f"sf-{uuid.uuid4().hex}", _new_code(), destination.id
        )
        try:  # the engine stores the id with this same rule: refuse it before sending, not after
            check_ids(destination.id, str(fresh), owner_name="destination")
        except ValueError:
            raise StorefrontConfigurationError(
                f"Destination {destination.id!r}: target gives a publication id the engine cannot "
                "store; use a shorter address or Destination id."
            ) from None
        offer = self._offer(message, destination.id)
        alert = self._alert_key(offer, fresh)
        push = self._take_unresolved(alert)
        if push is None:
            push = _Push(fresh, self._next_revision(), offer)
        elif push.offer != offer:  # nobody can edit it yet, so the newest text may win
            push = _Push(push.publication, self._next_revision(), offer)
        try:
            await self._deliver(push)
        except MessageRejectedError:
            raise
        except BaseException:  # a cancellation too: the request may already have arrived
            self._unresolved.append(_Unresolved(alert, push, self._clock()))
            raise
        return str(push.publication)

    async def edit(self, publication_id: str, message: AlertMessage) -> None:
        publication = _Publication.parse(publication_id)
        _check_kind(message, publication.destination_id)
        offer = self._offer(message, publication.destination_id)
        push = self._take_unresolved_edit(publication, message)
        if push is None:
            push = _Push(publication, self._next_revision(), offer)
        try:
            await self._deliver(push)
        except MessageRejectedError:
            raise
        except BaseException:
            self._unresolved_edits.append(_UnresolvedEdit(message, push))
            raise

    async def close(self) -> None:
        """Close the HTTP session this Publisher owns, if any (for the composition root)."""
        if self._closer is not None:
            await self._closer()

    def _offer(self, message: AlertMessage, destination_id: str) -> dict[str, Any]:
        """The fields of the contract that come from the message alone."""
        if message.link is not None and not _HTTPS_URL.search(message.link):
            raise MessageRejectedError(destination_id, "the link is not https on a named host")
        preview = message.preview_url
        slug = _store_slug(message)
        return {
            "kind": message.kind.value,
            "title": message.title,
            "price_text": message.price,
            "link": message.link,
            "preview_url": preview if preview and _HTTPS_URL.search(preview) else None,
            "coupon": message.coupon,
            "niche": message.niche,
            "seller": message.seller,
            "warnings": [text for text in message.warnings if text not in self._ended],
            "details": [text for text in message.details if text not in self._ended],
            "facts": _facts(message.facts),
            "tracked_link": None if slug is None else {"store": slug},
        }

    def _alert_key(self, offer: dict[str, Any], publication: _Publication) -> str:
        """What makes two calls the same alert to the same page.

        The engine builds the message again for every attempt, and the only part that depends on
        the time is the warning that the price may have changed: it does not make another alert.
        """
        warnings = [text for text in offer["warnings"] if text not in self._stale]
        same = [publication.base, publication.destination_id, {**offer, "warnings": warnings}]
        return hashlib.sha256(json.dumps(same).encode("ascii")).hexdigest()

    def _take_unresolved(self, alert: str) -> _Push | None:
        """The push of the oldest unresolved attempt of ``alert``, for one caller only."""
        now = self._clock()
        for attempt in self._unresolved:
            if attempt.alert == alert and now - attempt.at <= UNRESOLVED_FOR:
                self._unresolved.remove(attempt)
                return attempt.push
        return None

    def _take_unresolved_edit(
        self, publication: _Publication, message: AlertMessage
    ) -> _Push | None:
        """The push of this very edit: the same object, since an equal one is a later edit."""
        for attempt in self._unresolved_edits:
            if attempt.message is message and attempt.push.publication.id == publication.id:
                self._unresolved_edits.remove(attempt)
                return attempt.push
        return None

    async def _deliver(self, push: _Push) -> None:
        """Send ``push`` until the Worker has it, or a newer revision of the same Offer."""
        signed_again = False
        new_codes = 0
        while True:
            response = await self._send(push)
            answer = _answer(response)
            if response.status == 200 and answer.get("status") in {"applied", "stale"}:
                self._learn(push.publication, answer.get("revision"))
                return
            word = answer.get("error")
            if (response.status, word) == (409, "replayed") and not signed_again:
                signed_again = True
                continue
            if (response.status, word) == (409, "code_taken") and new_codes < _MAX_NEW_CODES:
                new_codes += 1
                push.publication = replace(push.publication, code=_new_code())
                continue
            said = word if word in {"replayed", "code_taken"} else "no known answer"
            raise _page_failure(
                push.publication,
                _fault_of(response.status, word),
                f"the Storefront answered {response.status} ({said})",
            )

    async def _send(self, push: _Push) -> HttpResponse:
        """One attempt: its own time, nonce and signature."""
        publication = push.publication
        now = self._clock().astimezone(UTC)
        body = self._body(push, now)
        request = HttpRequest(
            url=f"{publication.base}{PUSH_PATH}",
            method="POST",
            headers=signed_headers(
                self._secret,
                body,
                timestamp=(now - _EPOCH) // timedelta(seconds=1),
                nonce=secrets.token_hex(16),
            ),
            body=body,
            max_body_bytes=_MAX_ANSWER_BYTES,
        )
        try:
            response = await self._http.fetch(request)
        except (TransportError, RateLimitExhaustedError) as error:
            raise _page_failure(publication, _Fault.TRANSIENT, str(error)) from error
        except EgressError as error:  # robots.txt, a redirect, a private address, a huge answer
            raise _page_failure(
                publication, _Fault.CONFIGURATION, f"{type(error).__name__}: {error}"
            ) from error
        if response.redirects:
            raise _page_failure(
                publication, _Fault.CONFIGURATION, "the Storefront answered with a redirect"
            )
        return response

    def _body(self, push: _Push, now: datetime) -> bytes:
        publication = push.publication
        tracked = push.offer["tracked_link"]
        fields = {
            "schema_version": SCHEMA_VERSION,
            "publication_id": publication.id,
            "revision": push.revision,
            "destination_id": publication.destination_id,
            "pushed_at": now.isoformat().replace("+00:00", "Z"),
            **push.offer,
            "tracked_link": tracked and {**tracked, "code": publication.code},
        }
        try:
            body = json.dumps(fields, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        except UnicodeEncodeError:
            reason = "the text has a character UTF-8 cannot carry"
            raise MessageRejectedError(publication.destination_id, reason) from None
        if len(body) > MAX_BODY_BYTES:
            reason = f"the message takes {len(body)} bytes, over the {MAX_BODY_BYTES} of the page"
            raise MessageRejectedError(publication.destination_id, reason)
        return body

    def _next_revision(self) -> int:
        now = self._clock()
        revision = max(self._last_revision + 1, (now - _EPOCH) // _MICROSECOND)
        if revision > MAX_REVISION:
            raise StorefrontConfigurationError(
                "the clock is past the last revision the Storefront accepts; fix the clock."
            )
        self._last_revision = revision
        return revision

    def _learn(self, publication: _Publication, stored: object) -> None:
        """Never stay behind the page: a restart with the clock set back would lose every edit."""
        if isinstance(stored, int) and self._last_revision < stored <= MAX_REVISION:
            self._last_revision = stored
            _log.warning(
                "storefront holds a newer revision",
                extra={"publication": publication.id, "destination": publication.destination_id},
            )


def _usable(secret: str) -> bytes:
    """The secret as the Worker reads it; the errors never repeat any part of it."""
    if len(secret) < MIN_SECRET_LENGTH or secret != secret.strip():
        raise StorefrontConfigurationError(
            f"{STOREFRONT_SECRET_ENV} must be set to at least {MIN_SECRET_LENGTH} characters, "
            "without spaces or line breaks around them."
        )
    try:
        return secret.encode("utf-8")
    except UnicodeEncodeError:
        raise StorefrontConfigurationError(f"{STOREFRONT_SECRET_ENV} must be UTF-8 text.") from None


def storefront_gateway(*, resolver: AbstractResolver | None = None) -> EgressHttpGateway:
    """The Egress HTTP Gateway of the pushes.

    It follows no redirect, so a signed body never reaches another address, and sends no request
    twice, so every attempt has its own signature. A pause the Worker asks for (``Retry-After``)
    is kept, but one longer than a few seconds fails at once instead of holding the channels.
    """
    return EgressHttpGateway(
        user_agent=f"Uirasu/{__version__} (+https://github.com/p-magno/uirasu)",
        product_token="Uirasu",  # noqa: S106 - the robots.txt product token
        rate_limiter=RateLimiter(rate_per_second=5.0, burst=5, max_wait_seconds=5.0),
        redirect_policy=RedirectPolicy(max_hops=0),
        max_retries=0,
        resolver=resolver,
    )


def storefront_publisher() -> StorefrontPublisher:
    """Entry-point factory (``uirasu.publishers``: ``storefront``)."""
    gateway = storefront_gateway()
    secret = os.environ.get(STOREFRONT_SECRET_ENV, "")
    return StorefrontPublisher(secret, gateway, closer=gateway.close)
