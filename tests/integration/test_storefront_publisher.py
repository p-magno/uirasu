"""The StorefrontPublisher pushes whole Offers to the Storefront Worker, signed (#142, ADR 0110).

``MockWorker`` stands for the Worker: it checks the signature with its own code, written from the
published contract, and enforces the time window, single-use nonces, revisions, and the owner of
each Tracked Link code. Every body it receives is validated against the published schema. The real
Worker runs the same examples and signature vectors in its own tests.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import importlib.util
import itertools
import json
import logging
import re
import sys
import traceback
from collections.abc import Awaitable, Callable
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web
from aiohttp.abc import AbstractResolver, ResolveResult
from aiohttp.test_utils import TestServer
from jsonschema import Draft202012Validator, FormatChecker

from uirasu.adapters.memory_coupon_repository import InMemoryCouponRepository
from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.adapters.sqlite_migrations import connect, migrate
from uirasu.adapters.sqlite_repository import SqliteOfferRepository
from uirasu.adapters.storefront_publisher import (
    HTTPS_URL_PATTERN,
    MAX_BODY_BYTES,
    MAX_REVISION,
    MAX_UNRESOLVED,
    SCHEMA_VERSION,
    STOREFRONT_SECRET_ENV,
    UNRESOLVED_FOR,
    StorefrontConfigurationError,
    StorefrontPublisher,
    signed_headers,
    storefront_gateway,
    storefront_publisher,
)
from uirasu.app.delivery import DeliveryQueues
from uirasu.app.engine import Engine
from uirasu.app.retry import RetryPolicy
from uirasu.app.runner import run_once
from uirasu.config.loader import DestinationConfig, RoutingRuleConfig, load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.money import Money
from uirasu.domain.offer import RawOffer
from uirasu.domain.routing import AlertKind, Destination, DestinationKind
from uirasu.formatting.catalog import CATALOGS
from uirasu.gateway.client import EgressHttpGateway
from uirasu.plugins import load_publisher
from uirasu.ports.http_client import (
    HttpRequest,
    HttpResponse,
    RateLimitExhaustedError,
    RedirectLimitError,
    TransportError,
)
from uirasu.ports.publisher import (
    AlertFacts,
    AlertMessage,
    MessageRejectedError,
    PublicationNotFoundError,
    Publisher,
)
from uirasu.ports.source import PostText, SourcePost

pytestmark = pytest.mark.integration

_spec = importlib.util.spec_from_file_location(
    "ports_contract", Path(__file__).resolve().parents[1] / "contract" / "test_ports.py"
)
assert _spec is not None
assert _spec.loader is not None
contract = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = contract
_spec.loader.exec_module(contract)

CONTRACT = Path(__file__).resolve().parents[2] / "schemas" / "storefront-push"
SCHEMA = json.loads((CONTRACT / "v1.schema.json").read_text("utf-8"))
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
VECTORS = json.loads((CONTRACT / "examples" / "signature-vectors.json").read_text("utf-8"))
SHARED = "invented-" * 5  # 45 characters, only for these tests
BASE = "https://storefront.example"
PAGE = Destination("storefront", DestinationKind.THIRD_PARTY, "storefront", BASE)
T0 = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
LINK = "https://s.shop.example/p/42?sub_id=storefront"
ENDED = CATALOGS["pt-BR"]["ended"]
COUPON_ENDED = CATALOGS["pt-BR"]["coupon_ended"]
STALE_OFFER = CATALOGS["pt-BR"]["stale_offer"]


def offer(**changes: Any) -> AlertMessage:
    values: dict[str, Any] = {
        "kind": AlertKind.PROMOTION,
        "title": "Teclado mecânico 🦅",
        "price": "R$ 199,90",
        "link": LINK,
        "coupon": "Cupom: EXEMPLO10",
        "niche": "#perifericos",
        "seller": "Vendedor verificado",
        "warnings": ("O preço pode mudar.",),
        "details": ("Frete grátis",),
        "facts": AlertFacts(store="example_shop", price=Money(Decimal("199.90"), "BRL")),
        "preview_url": "https://shop.example/p/42",
    }
    return AlertMessage(**{**values, **changes})


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


class MockWorker:
    """An HttpClient that answers like the Worker; ``script`` changes the next answers.

    A script entry is ``"lost"`` (the push is stored, the answer never arrives), ``"unreachable"``
    (nothing arrives), an exception to raise, or an answer ``(status, body)``.
    """

    def __init__(self, clock: Callable[[], datetime]) -> None:
        self.clock = clock
        self.script: list[Any] = []
        self.requests: list[HttpRequest] = []
        self.pushes: list[dict[str, Any]] = []
        self.answers: list[tuple[int, dict[str, Any]]] = []
        self.nonces: set[str] = set()
        self.offers: dict[str, dict[str, Any]] = {}
        self.codes: dict[tuple[str, str], str] = {}

    async def fetch(self, request: HttpRequest) -> HttpResponse:
        self.requests.append(request)
        step = self.script.pop(0) if self.script else None
        if isinstance(step, BaseException):
            raise step
        if step == "unreachable":
            raise TransportError("connection refused", url=request.url)
        if isinstance(step, tuple):
            status, answer = step
        else:
            assert request.url == f"{BASE}/api/offers"
            status, answer = self.handle(request.method, request.headers, request.body or b"")
        if step == "lost":
            raise TransportError("request timed out", url=request.url)
        body = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
        return HttpResponse(status=status, headers={}, body=body, final_url=request.url)

    def handle(self, method: str, headers: Any, body: bytes) -> tuple[int, dict[str, Any]]:
        answer = self._decide(method, {k.lower(): v for k, v in headers.items()}, body)
        self.answers.append(answer)
        return answer

    def _decide(
        self, method: str, headers: dict[str, str], body: bytes
    ) -> tuple[int, dict[str, Any]]:
        if method != "POST":
            return 405, {"error": "method_not_allowed"}
        if headers.get("content-type") != "application/json; charset=utf-8":
            return 415, {"error": "unsupported_media_type"}
        if len(body) > 256 * 1024:
            return 413, {"error": "too_large"}
        timestamp, nonce = headers["x-uirasu-timestamp"], headers["x-uirasu-nonce"]
        text = f"v1\nPOST\n/api/offers\n{timestamp}\n{nonce}\n{hashlib.sha256(body).hexdigest()}"
        expected = "v1=" + hmac.new(SHARED.encode(), text.encode(), "sha256").hexdigest()
        if (
            not re.fullmatch(r"[1-9][0-9]{0,11}", timestamp)
            or not re.fullmatch(r"[0-9a-f]{32}", nonce)
            or abs(self.clock().timestamp() - int(timestamp)) > 300
            or headers["x-uirasu-signature"] != expected
        ):
            return 401, {"error": "unauthorized"}
        push = json.loads(body)
        VALIDATOR.validate(push)  # a body off the contract fails the test, not only the push
        self.pushes.append(push)
        return self._store(push, nonce)

    def _store(self, push: dict[str, Any], nonce: str) -> tuple[int, dict[str, Any]]:
        if nonce in self.nonces:
            return 409, {"error": "replayed"}
        key = push["publication_id"]
        stored = self.offers.get(key)
        if stored is not None and stored["revision"] >= push["revision"]:
            self.nonces.add(nonce)
            return 200, {"status": "stale", "revision": stored["revision"]}
        tracked = push["tracked_link"]
        if tracked is not None:
            code = (tracked["store"], tracked["code"])
            if self.codes.get(code, key) != key:
                return 409, {"error": "code_taken"}
            self.codes[code] = key
        self.nonces.add(nonce)
        self.offers[key] = push
        return 200, {"status": "applied", "revision": push["revision"]}

    def stored(self, publication_id: str) -> dict[str, Any]:
        found = re.search(r"sf-[0-9a-f]{32}", publication_id)
        assert found is not None
        return self.offers[found[0]]

    def header(self, name: str) -> list[str]:
        return [request.headers[name] for request in self.requests]


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def worker(clock: Clock) -> MockWorker:
    return MockWorker(clock)


@pytest.fixture
def publisher(worker: MockWorker, clock: Clock) -> StorefrontPublisher:
    return StorefrontPublisher(SHARED, worker, clock=clock)


async def _no_wait(_: float) -> None:
    return None


RETRY = RetryPolicy(sleep=_no_wait)


def run(coroutine: Any) -> Any:
    return asyncio.run(coroutine)


def retried(publisher: StorefrontPublisher, message: AlertMessage, page: Destination = PAGE) -> str:
    return run(RETRY.call(lambda: publisher.publish(page, message), what="publish"))


# ------------------------------------------------------------------------------- the contract


class TestContract:
    def test_the_publisher_contract(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        """The port contract also publishes to a personal Destination, which this Publisher
        refuses (tested below), so both of its Destinations are pages here."""

        class OnThePage:
            async def publish(self, destination: Destination, message: AlertMessage) -> str:
                return await publisher.publish(replace(PAGE, id=destination.id), message)

            async def edit(self, publication_id: str, message: AlertMessage) -> None:
                await publisher.edit(publication_id, message)

        def shown(publication_id: str) -> str:
            return json.dumps(worker.stored(publication_id), ensure_ascii=False)

        assert isinstance(publisher, Publisher)
        run(contract.check_publisher_contract(OnThePage(), shown))
        assert {status for status, _ in worker.answers} == {200}

    @pytest.mark.parametrize(
        "path", sorted((CONTRACT / "examples" / "valid").glob("*.json")), ids=lambda p: p.stem
    )
    def test_every_valid_example_passes_the_schema(self, path: Path) -> None:
        VALIDATOR.validate(json.loads(path.read_text("utf-8")))

    @pytest.mark.parametrize(
        "path", sorted((CONTRACT / "examples" / "invalid").glob("*.json")), ids=lambda p: p.stem
    )
    def test_every_invalid_example_fails_the_schema(self, path: Path) -> None:
        assert not VALIDATOR.is_valid(json.loads(path.read_text("utf-8")))

    @pytest.mark.parametrize("vector", VECTORS["vectors"], ids=lambda v: v["name"])
    def test_the_signature_vectors_match(self, vector: dict[str, str]) -> None:
        headers = signed_headers(
            vector["secret"].encode(),
            vector["body"].encode(),
            timestamp=int(vector["timestamp"]),
            nonce=vector["nonce"],
        )
        assert headers == {
            "Content-Type": "application/json; charset=utf-8",
            "X-Uirasu-Timestamp": vector["timestamp"],
            "X-Uirasu-Nonce": vector["nonce"],
            "X-Uirasu-Signature": vector["signature"],
        }

    def test_the_link_pattern_is_the_one_of_the_schema(self) -> None:
        assert SCHEMA["$defs"]["https_url"]["pattern"] == HTTPS_URL_PATTERN

    def test_the_whole_offer_is_sent_with_the_names_of_the_contract(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        publication_id = run(publisher.publish(PAGE, offer()))
        (push,) = worker.pushes
        code = push["tracked_link"].pop("code")
        assert re.fullmatch(r"[A-Za-z0-9]{8}", code)
        assert publication_id == f"{BASE}#{push['publication_id']}.{code}.storefront"
        assert push == {
            "schema_version": SCHEMA_VERSION,
            "publication_id": push["publication_id"],
            "revision": int(T0.timestamp()) * 1_000_000,
            "destination_id": "storefront",
            "pushed_at": "2026-12-22T12:00:00Z",
            "kind": "promotion",
            "title": "Teclado mecânico 🦅",
            "price_text": "R$ 199,90",
            "link": LINK,
            "preview_url": "https://shop.example/p/42",
            "coupon": "Cupom: EXEMPLO10",
            "niche": "#perifericos",
            "seller": "Vendedor verificado",
            "warnings": ["O preço pode mudar."],
            "details": ["Frete grátis"],
            "facts": {
                "store": "example_shop",
                "price": {"amount_minor": 19990, "currency": "BRL"},
                "reference_price": None,
                "median_price": None,
            },
            "tracked_link": {"store": "example-shop"},
        }

    def test_the_body_is_utf_8_without_escapes(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        run(publisher.publish(PAGE, offer()))
        body = worker.requests[0].body
        assert body is not None
        assert "mecânico 🦅".encode() in body
        assert b"\\u" not in body


# ---------------------------------------------------------------------- what leaves the engine


class TestContent:
    def test_the_ended_phrases_never_reach_the_page_in_any_locale(
        self, worker: MockWorker, clock: Clock
    ) -> None:
        other = {**CATALOGS["pt-BR"], "ended": "Ended.", "coupon_ended": "Coupon ended."}
        publisher = StorefrontPublisher(
            SHARED, worker, clock=clock, catalogs={**CATALOGS, "en-US": other}
        )
        said = (ENDED, "Fica", "Ended.", COUPON_ENDED, "Coupon ended.")
        publication_id = run(publisher.publish(PAGE, offer(warnings=said, details=said)))
        run(publisher.edit(publication_id, offer(warnings=said, details=said)))
        for push in worker.pushes:
            assert (push["warnings"], push["details"]) == (["Fica"], ["Fica"])
            assert push["title"] == "Teclado mecânico 🦅"

    @pytest.mark.parametrize(
        ("store", "link", "slug"),
        [
            ("mercado_livre", LINK, "mercado-livre"),
            ("amazon", LINK, "amazon"),
            (None, LINK, None),
            ("amazon", None, None),
            ("Loja Com Espaço", LINK, None),
            ("x" * 33, LINK, None),
            ("a__b", LINK, None),
            ("loja\n", LINK, None),
        ],
    )
    def test_a_tracked_link_needs_a_store_and_a_link(
        self,
        publisher: StorefrontPublisher,
        worker: MockWorker,
        store: str | None,
        link: str | None,
        slug: str | None,
    ) -> None:
        run(
            publisher.publish(
                PAGE, offer(facts=AlertFacts(store=store), link=link, preview_url=None)
            )
        )
        tracked = worker.pushes[0]["tracked_link"]
        assert (tracked and tracked["store"]) == slug
        assert worker.pushes[0]["link"] == link  # always the Affiliate Link itself

    def test_a_message_without_facts_has_no_tracked_link(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        run(publisher.publish(PAGE, offer(facts=None)))
        assert worker.pushes[0]["facts"] is None
        assert worker.pushes[0]["tracked_link"] is None

    def test_an_amount_the_contract_cannot_carry_is_left_out(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        facts = AlertFacts(
            price=Money(Decimal(MAX_REVISION) / 100, "BRL"),
            reference_price=Money(Decimal(MAX_REVISION + 1) / 100, "BRL"),
            median_price=Money(Decimal("1e40"), "BRL"),
        )
        run(publisher.publish(PAGE, offer(facts=facts)))
        sent = worker.pushes[0]["facts"]
        assert sent["price"] == {"amount_minor": MAX_REVISION, "currency": "BRL"}
        assert (sent["reference_price"], sent["median_price"]) == (None, None)

    @pytest.mark.parametrize("url", ["http://shop.example/p", "https://10.0.0.1/p", "ftp://a.b/c"])
    def test_a_link_off_the_contract_rejects_only_that_message(
        self, publisher: StorefrontPublisher, worker: MockWorker, url: str
    ) -> None:
        with pytest.raises(MessageRejectedError, match="link") as caught:
            run(publisher.publish(PAGE, offer(link=url)))
        assert caught.value.destination_id == "storefront"
        assert url not in str(caught.value)
        publication_id = run(publisher.publish(PAGE, offer()))
        with pytest.raises(MessageRejectedError, match="link") as caught:
            run(publisher.edit(publication_id, offer(link=url)))
        assert caught.value.destination_id == "storefront"
        assert len(worker.requests) == 1

    def test_a_preview_that_is_not_https_is_left_out(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        run(publisher.publish(PAGE, offer(preview_url="http://shop.example/p/42")))
        assert worker.pushes[0]["preview_url"] is None

    def test_a_text_that_utf_8_cannot_carry_rejects_the_message(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        with pytest.raises(MessageRejectedError, match="UTF-8"):
            run(publisher.publish(PAGE, offer(title="quebrado \ud800")))
        assert worker.requests == []

    def test_the_size_limit_is_256_kib_of_bytes(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        assert MAX_BODY_BYTES == 256 * 1024
        run(publisher.publish(PAGE, offer(details=())))
        body = worker.requests[0].body
        assert body is not None
        room = MAX_BODY_BYTES - len(body)
        whole, rest = divmod(room, 1003)  # a detail costs its bytes, two quotes and a comma
        details = ["x" * 1000] * whole + ["x" * (rest - 2)]  # the first one has no comma
        run(publisher.publish(PAGE, offer(details=details)))
        assert len(worker.requests[1].body or b"") == MAX_BODY_BYTES
        with pytest.raises(MessageRejectedError, match="262144"):
            run(publisher.publish(PAGE, offer(details=[*details[:-1], details[-1] + "x"])))
        assert len(worker.requests) == 2
        with pytest.raises(MessageRejectedError, match="262144"):  # bytes, not characters
            run(publisher.publish(PAGE, offer(details=["🦅" * 1000] * 80)))
        assert len(worker.requests) == 2


# ---------------------------------------------------------------------------- wrong settings


class TestWrongRoute:
    def test_a_personal_destination_is_refused_before_anything_is_sent(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        personal = replace(PAGE, kind=DestinationKind.PERSONAL)
        with pytest.raises(StorefrontConfigurationError, match="personal"):
            run(publisher.publish(personal, offer()))
        assert worker.requests == []

    @pytest.mark.parametrize("kind", [AlertKind.RESALE_OPPORTUNITY, AlertKind.WATCH_MATCH])
    def test_an_alert_that_belongs_to_a_person_is_refused(
        self, publisher: StorefrontPublisher, worker: MockWorker, kind: AlertKind
    ) -> None:
        with pytest.raises(StorefrontConfigurationError, match=kind.value):
            run(publisher.publish(PAGE, offer(kind=kind)))
        publication_id = run(publisher.publish(PAGE, offer()))
        with pytest.raises(StorefrontConfigurationError, match=kind.value):
            run(publisher.edit(publication_id, offer(kind=kind)))
        assert len(worker.requests) == 1

    def test_a_wrong_route_is_never_taken_for_a_rejected_or_transient_message(self) -> None:
        """ADR 0072: a configuration mistake stops the runner, so the operator sees it."""
        assert not issubclass(
            StorefrontConfigurationError,
            MessageRejectedError | TransportError | ValueError | LookupError | OSError,
        )

    @pytest.mark.parametrize("kind", ["promotion", "possible_price_bug", "coupon", "perk"])
    def test_the_public_kinds_are_accepted(
        self, publisher: StorefrontPublisher, worker: MockWorker, kind: str
    ) -> None:
        run(publisher.publish(PAGE, offer(kind=AlertKind(kind))))
        assert worker.pushes[0]["kind"] == kind

    @pytest.mark.parametrize(
        "target",
        [
            "http://storefront.example",
            "storefront.example",
            "https://storefront.example/api/offers",
            "https://storefront.example?token=hush",
            "https://storefront.example#hush",
            "https://user:hush@storefront.example",
            "https://localhost",
            "https://127.0.0.1",
            "https://storefront.example:0",
            "https://storefront.example:70000",
        ],
    )
    def test_the_target_is_only_an_https_base_url(
        self, publisher: StorefrontPublisher, worker: MockWorker, target: str
    ) -> None:
        with pytest.raises(StorefrontConfigurationError, match="https") as caught:
            run(publisher.publish(replace(PAGE, target=target), offer()))
        assert "hush" not in str(caught.value)
        assert worker.requests == []

    def test_a_final_slash_and_capitals_are_the_same_address(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        run(publisher.publish(replace(PAGE, target=" https://Storefront.Example/ "), offer()))
        assert worker.requests[0].url == f"{BASE}/api/offers"

    def test_a_target_too_long_for_the_publication_id_is_refused_before_sending(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        long_name = replace(PAGE, target="https://" + "a." * 80 + "example")
        with pytest.raises(StorefrontConfigurationError, match="shorter"):
            run(publisher.publish(long_name, offer()))
        assert worker.requests == []


class TestSecret:
    def test_the_factory_reads_the_environment(self, monkeypatch: pytest.MonkeyPatch) -> None:
        assert STOREFRONT_SECRET_ENV == "UIRASU_STOREFRONT_SECRET"  # noqa: S105 - only its name
        monkeypatch.setenv(STOREFRONT_SECRET_ENV, SHARED)
        assert isinstance(storefront_publisher(), Publisher)
        assert isinstance(load_publisher("storefront"), StorefrontPublisher)  # the entry point

    @pytest.mark.parametrize("value", [None, "", "x" * 31, " " * 40, "x" * 40 + "\n"])
    def test_a_missing_or_unusable_secret_fails_at_load(
        self, monkeypatch: pytest.MonkeyPatch, value: str | None
    ) -> None:
        monkeypatch.delenv(STOREFRONT_SECRET_ENV, raising=False)
        if value is not None:
            monkeypatch.setenv(STOREFRONT_SECRET_ENV, value)
        with pytest.raises(StorefrontConfigurationError, match=STOREFRONT_SECRET_ENV) as caught:
            storefront_publisher()
        assert "32" in str(caught.value)
        assert "xxx" not in str(caught.value)

    def test_a_secret_of_32_characters_is_enough(self, worker: MockWorker) -> None:
        StorefrontPublisher("x" * 32, worker)

    def test_a_secret_that_is_not_text_never_shows_in_the_error(self, worker: MockWorker) -> None:
        value = "hush" * 10 + "\udcff"
        with pytest.raises(StorefrontConfigurationError) as caught:
            StorefrontPublisher(value, worker)
        assert "hush" not in "".join(traceback.format_exception(caught.value))

    @pytest.mark.parametrize(
        "answer",
        [
            (400, {"error": "invalid_body"}),
            (401, {"error": "unauthorized"}),
            (503, {"error": "unavailable"}),
            "unreachable",
        ],
    )
    def test_no_error_log_repr_or_id_shows_the_secret(
        self,
        publisher: StorefrontPublisher,
        worker: MockWorker,
        caplog: pytest.LogCaptureFixture,
        answer: Any,
    ) -> None:
        caplog.set_level(logging.DEBUG)
        publication_id = run(publisher.publish(PAGE, offer()))
        worker.script = [answer]
        with pytest.raises(Exception, match=r".") as caught:
            run(publisher.publish(PAGE, offer()))
        said = [
            *traceback.format_exception(caught.value),
            repr(publisher),
            publication_id,
            *(str(record.__dict__) for record in caplog.records),
        ]
        signature = worker.requests[-1].headers["x-uirasu-signature"]
        assert not any(SHARED in text or signature in text for text in said)
        assert SHARED not in str(worker.requests)


# --------------------------------------------------------------- revisions, edits and restarts


class TestRevisions:
    def test_an_edit_after_a_restart_reaches_the_same_offer_and_tracked_link(
        self, worker: MockWorker, clock: Clock
    ) -> None:
        publication_id = run(
            StorefrontPublisher(SHARED, worker, clock=clock).publish(PAGE, offer())
        )
        clock.now += timedelta(minutes=5)
        run(
            StorefrontPublisher(SHARED, worker, clock=clock).edit(
                publication_id, offer(title="Novo", details=())
            )
        )
        first, second = worker.pushes
        for name in ("publication_id", "destination_id", "tracked_link"):
            assert first[name] == second[name]
        assert second["revision"] > first["revision"]
        assert worker.stored(publication_id)["title"] == "Novo"
        assert (len(worker.offers), len(worker.codes)) == (1, 1)

    def test_an_edit_can_add_the_link_that_was_missing(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        publication_id = run(publisher.publish(PAGE, offer(link=None, preview_url=None)))
        run(publisher.edit(publication_id, offer()))
        tracked = worker.stored(publication_id)["tracked_link"]
        assert f".{tracked['code']}." in publication_id

    def test_revisions_grow_while_the_clock_stands_still_or_steps_back(
        self, publisher: StorefrontPublisher, worker: MockWorker, clock: Clock
    ) -> None:
        publication_id = run(publisher.publish(PAGE, offer()))
        run(publisher.edit(publication_id, offer()))
        clock.now -= timedelta(minutes=4)
        run(publisher.edit(publication_id, offer()))
        clock.now = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(seconds=1)
        run(publisher.edit(publication_id, offer()))
        revisions = [push["revision"] for push in worker.pushes]
        assert all(a < b for a, b in itertools.pairwise(revisions))

    def test_a_stored_revision_ahead_of_the_clock_is_learned_from_the_answer(
        self, worker: MockWorker, clock: Clock, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A restart with the clock set back: the first edit is stale, the next one is not."""
        publication_id = run(
            StorefrontPublisher(SHARED, worker, clock=clock).publish(PAGE, offer())
        )
        clock.now -= timedelta(hours=1)
        after = StorefrontPublisher(SHARED, worker, clock=clock)
        run(after.edit(publication_id, offer(title="Perdida")))
        assert worker.answers[-1][1]["status"] == "stale"
        assert [r.getMessage() for r in caplog.records] == ["storefront holds a newer revision"]
        run(after.edit(publication_id, offer(title="Nova")))
        assert worker.stored(publication_id)["title"] == "Nova"

    def test_the_default_clock_is_the_time_now_in_utc(self) -> None:
        worker = MockWorker(lambda: datetime.now(UTC))
        run(StorefrontPublisher(SHARED, worker).publish(PAGE, offer()))
        pushed = datetime.fromisoformat(worker.pushes[0]["pushed_at"])
        assert abs(datetime.now(UTC) - pushed) < timedelta(minutes=1)

    def test_a_clock_past_the_last_revision_is_a_clear_error(
        self, publisher: StorefrontPublisher, worker: MockWorker, clock: Clock
    ) -> None:
        clock.now = datetime(2300, 1, 1, tzinfo=UTC)
        with pytest.raises(StorefrontConfigurationError, match="clock"):
            run(publisher.publish(PAGE, offer()))
        assert worker.requests == []

    @pytest.mark.parametrize(
        "publication_id",
        [
            "",
            "terminal-1",
            "sf-" + "0" * 32,
            f"{BASE}#sf-{'0' * 32}",
            f"{BASE}#sf-{'0' * 32}.short.storefront",
            f"{BASE}#sf-{'0' * 32}.k3T9xQ2a.storefront\n",
            f"http://storefront.example#sf-{'0' * 32}.k3T9xQ2a.storefront",
            f"{BASE}/path#sf-{'0' * 32}.k3T9xQ2a.storefront",
        ],
    )
    def test_an_id_this_publisher_never_gave_is_unknown(
        self, publisher: StorefrontPublisher, worker: MockWorker, publication_id: str
    ) -> None:
        with pytest.raises(PublicationNotFoundError):
            run(publisher.edit(publication_id, offer()))
        assert worker.requests == []


# ------------------------------------------------------------------------- answers and retries


class TestAnswers:
    @pytest.mark.parametrize("status", [400, 413])
    def test_a_refused_body_rejects_only_this_message(
        self, publisher: StorefrontPublisher, worker: MockWorker, status: int
    ) -> None:
        worker.script = [(status, {"error": "invalid_body"})]
        with pytest.raises(MessageRejectedError, match=str(status)):
            retried(publisher, offer())
        assert len(worker.requests) == 1

    @pytest.mark.parametrize(
        "answer",
        [
            (401, {"error": "unauthorized"}),
            (403, b"<html>blocked</html>"),
            (404, {"error": "not_found"}),
            (405, {"error": "method_not_allowed"}),
            (415, {"error": "unsupported_media_type"}),
            (302, b""),
            (409, {"error": "something_else"}),
            (409, b"[]"),
            (200, b"<html>another site</html>"),
            pytest.param((200, b"\xff"), id="(200, not UTF-8)"),
            (200, b"[" * 60_000),
            (200, {"status": "ok"}),
            (201, {"status": "applied"}),
            RedirectLimitError("too many redirects", url=BASE, hops=1),
        ],
        ids=lambda answer: str(answer)[:30],
    )
    def test_an_answer_the_worker_never_gives_a_good_setup_raises(
        self, publisher: StorefrontPublisher, worker: MockWorker, answer: Any
    ) -> None:
        worker.script = [answer]
        with pytest.raises(StorefrontConfigurationError):
            retried(publisher, offer())
        assert len(worker.requests) == 1

    @pytest.mark.parametrize(
        "answer",
        [
            (429, {"error": "slow"}),
            (500, b""),
            (503, {"error": "unavailable"}),
            RateLimitExhaustedError("wait", url=BASE, retry_after_seconds=60),
            "unreachable",
        ],
        ids=lambda answer: str(answer)[:30],
    )
    def test_a_page_that_is_down_is_transient(
        self, publisher: StorefrontPublisher, worker: MockWorker, answer: Any
    ) -> None:
        worker.script = [answer, answer]
        retried(publisher, offer())
        assert len(worker.requests) == 3
        worker.script = [answer] * 3
        with pytest.raises(TransportError):
            retried(publisher, offer(title="Outra"))

    def test_a_redirect_the_client_followed_is_never_a_delivery(self, clock: Clock) -> None:
        class Followed:
            async def fetch(self, request: HttpRequest) -> HttpResponse:
                body = b'{"status":"applied","revision":1}'
                return HttpResponse(200, {}, body, "https://other.example/", (request.url,))

        with pytest.raises(StorefrontConfigurationError, match="redirect"):
            run(StorefrontPublisher(SHARED, Followed(), clock=clock).publish(PAGE, offer()))

    def test_a_replayed_nonce_is_signed_again_once(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        worker.script = [(409, {"error": "replayed"})]
        run(publisher.publish(PAGE, offer()))
        assert len(worker.requests) == 2
        assert len(set(worker.header("x-uirasu-nonce"))) == 2
        worker.requests.clear()
        worker.script = [(409, {"error": "replayed"})] * 2
        with pytest.raises(TransportError):
            run(publisher.publish(PAGE, offer()))
        assert len(worker.requests) == 2

    def test_a_taken_code_draws_another_one_and_the_id_carries_it(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        worker.script = [(409, {"error": "code_taken"})]
        publication_id = run(publisher.publish(PAGE, offer()))
        first, second = (json.loads(r.body or b"") for r in worker.requests)
        assert first["publication_id"] == second["publication_id"]
        assert first["tracked_link"]["code"] != second["tracked_link"]["code"]
        assert f".{second['tracked_link']['code']}." in publication_id

    def test_an_edit_whose_code_was_taken_draws_another_one(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        publication_id = run(publisher.publish(PAGE, offer(link=None, preview_url=None)))
        code = publication_id.split(".")[-2]
        worker.codes[("example-shop", code)] = "sf-" + "f" * 32
        run(publisher.edit(publication_id, offer()))
        assert worker.stored(publication_id)["tracked_link"]["code"] != code

    def test_codes_that_are_always_taken_stop_instead_of_looping(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        worker.script = [(409, {"error": "code_taken"})] * 10
        with pytest.raises(StorefrontConfigurationError, match="code_taken"):
            retried(publisher, offer())
        assert len(worker.requests) == 4


class TestRetry:
    def test_a_lost_answer_never_creates_a_second_offer(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        worker.script = ["lost", "unreachable"]
        publication_id = retried(publisher, offer())
        assert list(worker.offers) == [worker.stored(publication_id)["publication_id"]]
        assert len(worker.codes) == 1
        assert len(worker.requests) == 3
        for name in ("x-uirasu-nonce", "x-uirasu-signature"):
            assert len(set(worker.header(name))) == 3
        first, last = worker.pushes
        assert first["revision"] == last["revision"]
        assert worker.answers[-1][1]["status"] == "stale"  # the Worker had it since the first try

    def test_every_attempt_carries_its_own_time(
        self, publisher: StorefrontPublisher, worker: MockWorker, clock: Clock
    ) -> None:
        async def scenario() -> None:
            worker.script = ["lost"]
            with pytest.raises(TransportError):
                await publisher.publish(PAGE, offer())
            clock.now += timedelta(seconds=400)  # past the 300 seconds the Worker accepts
            await publisher.publish(PAGE, offer())

        run(scenario())
        first, second = (int(value) for value in worker.header("x-uirasu-timestamp"))
        assert second - first == 400
        assert [push["pushed_at"] for push in worker.pushes] == [
            "2026-12-22T12:00:00Z",
            "2026-12-22T12:06:40Z",
        ]

    def test_an_offer_that_got_stale_while_waiting_is_still_the_same_alert(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        """The engine builds the message again for each attempt, and may add this warning."""

        async def scenario() -> None:
            worker.script = ["lost"]
            with pytest.raises(TransportError):
                await publisher.publish(PAGE, offer())
            await publisher.publish(PAGE, offer(warnings=("O preço pode mudar.", STALE_OFFER)))

        run(scenario())
        (stored,) = worker.offers.values()
        assert stored["warnings"] == ["O preço pode mudar.", STALE_OFFER]

    @pytest.mark.parametrize(
        "other",
        [
            {"message": offer(price="R$ 189,90")},
            {"message": offer(details=("Outro vendedor",))},
            {"page": replace(PAGE, id="other-page")},
            {"page": replace(PAGE, target="https://other.example")},
        ],
    )
    def test_a_different_alert_never_takes_the_unresolved_identity(
        self, worker: MockWorker, clock: Clock, other: dict[str, Any]
    ) -> None:
        class AnyHost(MockWorker):
            async def fetch(self, request: HttpRequest) -> HttpResponse:
                return await super().fetch(replace(request, url=f"{BASE}/api/offers"))

        page = AnyHost(clock)
        publisher = StorefrontPublisher(SHARED, page, clock=clock)

        async def scenario() -> None:
            page.script = ["lost"]
            with pytest.raises(TransportError):
                await publisher.publish(PAGE, offer())
            await publisher.publish(other.get("page", PAGE), other.get("message", offer()))
            await publisher.publish(PAGE, offer())  # the retry still finds its own

        run(scenario())
        ids = [push["publication_id"] for push in page.pushes]
        assert ids[0] == ids[2] != ids[1]

    def test_the_last_code_tried_survives_a_lost_answer(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        worker.script = [(409, {"error": "code_taken"}), "lost"]
        publication_id = retried(publisher, offer())
        assert len(worker.codes) == 1
        ((_, code),) = worker.codes
        assert f".{code}." in publication_id

    def test_an_edit_keeps_its_revision_and_last_code_across_attempts(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        publication_id = run(publisher.publish(PAGE, offer(link=None, preview_url=None)))
        worker.requests.clear()
        worker.script = [
            (503, {"error": "unavailable"}),
            (409, {"error": "replayed"}),
            (409, {"error": "code_taken"}),
            "lost",
        ]
        message = offer()
        run(RETRY.call(lambda: publisher.edit(publication_id, message), what="edit"))
        sent = [json.loads(request.body or b"") for request in worker.requests]
        assert len(sent) == 5
        assert len({push["revision"] for push in sent}) == 1
        assert len(set(worker.header("x-uirasu-nonce"))) == 5
        assert sent[-2]["tracked_link"] == sent[-1]["tracked_link"] != sent[0]["tracked_link"]
        assert len(worker.codes) == 1

    def test_one_message_for_two_offers_keeps_their_edits_apart(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        """The engine ends a Coupon on every page with the same message object."""
        first, second = (run(publisher.publish(PAGE, offer())) for _ in range(2))
        message = offer(title="Nova")
        worker.script = ["unreachable"]
        with pytest.raises(TransportError):
            run(publisher.edit(first, message))
        run(publisher.edit(second, message))
        assert worker.stored(second)["title"] == "Nova"
        assert worker.stored(first)["title"] != "Nova"
        run(publisher.edit(first, message))
        assert worker.stored(first)["title"] == "Nova"

    def test_the_unresolved_edits_are_bounded(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        publication_id = run(publisher.publish(PAGE, offer()))

        async def scenario() -> None:
            messages = [offer(title=f"Oferta {n}") for n in range(MAX_UNRESOLVED + 1)]
            worker.script = ["unreachable"] * len(messages)
            for message in messages:
                with pytest.raises(TransportError):
                    await publisher.edit(publication_id, message)
            for message in (messages[1], messages[0]):  # remembered, and the oldest one dropped
                await publisher.edit(publication_id, message)

        run(scenario())
        sent = [json.loads(request.body or b"")["revision"] for request in worker.requests]
        assert sent[-2] == sent[2]
        assert sent[-1] > max(sent[:-1])

    def test_two_equal_alerts_in_flight_keep_two_identities(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        async def scenario() -> list[str]:
            worker.script = ["lost", "lost"]
            failed = await asyncio.gather(
                publisher.publish(PAGE, offer()),
                publisher.publish(PAGE, offer()),
                return_exceptions=True,
            )
            assert all(isinstance(error, TransportError) for error in failed)
            return [await publisher.publish(PAGE, offer()) for _ in range(3)]

        ids = run(scenario())
        assert len(set(ids)) == 3
        assert len(worker.offers) == 3  # two retries and one new alert, nothing left over

    def test_a_cancelled_attempt_keeps_its_identity(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        async def scenario() -> None:
            await publisher.publish(PAGE, offer(title="Outra"))
            worker.script = [asyncio.CancelledError()]
            with pytest.raises(asyncio.CancelledError):
                await publisher.publish(PAGE, offer())
            await publisher.publish(PAGE, offer())

        run(scenario())
        _, first, second = (json.loads(request.body or b"") for request in worker.requests)
        assert first["publication_id"] == second["publication_id"]

    def test_a_delivered_alert_is_forgotten(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        first, second = (retried(publisher, offer()) for _ in range(2))
        assert first != second
        assert len(worker.offers) == 2

    def test_an_old_unresolved_attempt_is_another_alert(
        self, publisher: StorefrontPublisher, worker: MockWorker, clock: Clock
    ) -> None:
        async def scenario() -> None:
            worker.script = ["lost"]
            with pytest.raises(TransportError):
                await publisher.publish(PAGE, offer())
            clock.now += UNRESOLVED_FOR + timedelta(seconds=1)
            await publisher.publish(PAGE, offer())

        run(scenario())
        assert len(worker.offers) == 2

    def test_the_unresolved_attempts_are_bounded(
        self, publisher: StorefrontPublisher, worker: MockWorker
    ) -> None:
        async def scenario() -> None:
            for number in range(MAX_UNRESOLVED + 1):
                worker.script = ["lost"]
                with pytest.raises(TransportError):
                    await publisher.publish(PAGE, offer(title=f"Oferta {number}"))
            await publisher.publish(PAGE, offer(title="Oferta 1"))
            assert len(worker.offers) == MAX_UNRESOLVED + 1  # still remembered
            await publisher.publish(PAGE, offer(title="Oferta 0"))
            assert len(worker.offers) == MAX_UNRESOLVED + 2  # the oldest one was dropped

        run(scenario())


# --------------------------------------------------------------------------- the real Engine


CONFIG = load_config(DEFAULT_CONFIG).model_copy(
    update={
        "destinations": (
            DestinationConfig(
                id="storefront", kind="third_party", publisher="storefront", target=BASE
            ),
        ),
        "routing_rules": tuple(
            RoutingRuleConfig(
                market="BR", niche="*", classification=kind, destinations=("storefront",)
            )
            for kind in ("promotion", "coupon", "perk")
        ),
    }
)
COOLER = "https://www.kabum.com.br/produto/900002/water-cooler-240mm"


def post(post_id: str, title: str) -> SourcePost:
    raw = RawOffer(
        title=title, price="199,90", source="example", observed_at=T0, url=COOLER, store="kabum"
    )
    return SourcePost("example", post_id, T0, raw)


def engine(
    publisher: StorefrontPublisher, clock: Clock, offers: Any = None, **options: Any
) -> Engine:
    return Engine(
        CONFIG,
        {"storefront": publisher},
        offers if offers is not None else InMemoryOfferRepository(),
        coupons=InMemoryCouponRepository(),
        clock=clock,
        **{"retry": RETRY, **options},
    )


class TestEngine:
    def test_an_offer_is_published_edited_and_edited_as_ended_without_a_notice(
        self, publisher: StorefrontPublisher, worker: MockWorker, clock: Clock
    ) -> None:
        eng = engine(publisher, clock)

        async def scenario() -> None:
            await eng.handle(post("1", "Water Cooler 240mm ARGB"))
            assert await eng.add_details("example", "1", ("Resumo novo.",)) == 1
            assert await eng.add_details("example", "1", ("Resumo novo.",), ended=True) == 1

        run(scenario())
        published, edited, ended = worker.pushes
        assert published["title"] == "Water Cooler 240mm ARGB"
        assert published["tracked_link"]["store"] == "kabum"
        assert edited["details"] == ["Resumo novo."]
        assert ENDED not in json.dumps(ended, ensure_ascii=False)
        changing = {"revision", "pushed_at"}
        assert {k: v for k, v in ended.items() if k not in changing} == {
            k: v for k, v in edited.items() if k not in changing
        }
        assert len(worker.offers) == 1

    def test_an_edit_after_a_restart_finds_the_offer_through_sqlite(
        self, worker: MockWorker, clock: Clock, tmp_path: Path
    ) -> None:
        def in_a_new_process(work: Callable[[Engine], Any]) -> Any:
            with closing(connect(tmp_path / "state.db")) as connection:
                migrate(connection)
                publisher = StorefrontPublisher(SHARED, worker, clock=clock)
                return run(work(engine(publisher, clock, SqliteOfferRepository(connection))))

        in_a_new_process(lambda eng: eng.handle(post("1", "Water Cooler 240mm ARGB")))
        clock.now += timedelta(minutes=1)
        edited = in_a_new_process(lambda eng: eng.add_details("example", "1", ("Depois.",)))
        assert edited == 1
        (stored,) = worker.offers.values()
        assert stored["details"] == ["Depois."]
        assert len(worker.codes) == 1

    def test_a_coupon_is_published_and_its_end_leaves_no_notice(
        self, publisher: StorefrontPublisher, worker: MockWorker, clock: Clock
    ) -> None:
        eng = engine(publisher, clock)
        text = "🔥 Cupom Mercado Livre\n\n💸 R$ 30 OFF acima de R$ 299\n🎟️ Cupom: EXEMPLOABC123"

        async def scenario() -> None:
            await eng.handle(PostText("example", "7", T0, text))
            clock.now += timedelta(days=30)
            assert await eng.expire_coupons(clock.now) == 1

        run(scenario())
        published, ended = worker.pushes
        assert published["kind"] == "coupon"
        assert published["tracked_link"]["store"] == "mercado-livre"
        assert published["revision"] < ended["revision"]
        assert ended["warnings"] == []
        assert COUPON_ENDED not in json.dumps(ended, ensure_ascii=False)
        assert ended["coupon"] == published["coupon"] == "Cupom: EXEMPLOABC123"

    def test_a_perk_is_published(
        self, publisher: StorefrontPublisher, worker: MockWorker, clock: Clock
    ) -> None:
        run(engine(publisher, clock).handle(post("9", "Jogo grátis: Water Cooler Simulator")))
        (push,) = worker.pushes
        assert (push["kind"], push["price_text"]) == ("perk", "Jogo grátis")
        assert (push["facts"], push["tracked_link"]) == (None, None)

    def test_a_lost_answer_leaves_one_offer_and_the_engine_can_edit_it(
        self, publisher: StorefrontPublisher, worker: MockWorker, clock: Clock
    ) -> None:
        eng = engine(publisher, clock)
        worker.script = ["lost"]

        async def scenario() -> None:
            await eng.handle(post("1", "Water Cooler 240mm ARGB"))
            await eng.add_details("example", "1", ("Editada.",))

        run(scenario())
        (stored,) = worker.offers.values()
        assert stored["details"] == ["Editada."]

    def test_the_retry_of_an_older_edit_never_overwrites_a_newer_one(
        self, publisher: StorefrontPublisher, worker: MockWorker, clock: Clock
    ) -> None:
        """The delivery queue is free while the RetryPolicy waits, so a newer edit gets in."""

        async def scenario() -> None:
            async def newer_edit(_: float) -> None:
                await eng.add_details("example", "1", ("Nova.",))

            queues = DeliveryQueues(1e-6, 1e-6)
            eng = engine(publisher, clock, delivery=queues, retry=RetryPolicy(sleep=newer_edit))
            await eng.handle(post("1", "Water Cooler 240mm ARGB"))
            worker.script = [(503, {"error": "unavailable"})]
            await eng.add_details("example", "1", ("Antiga.",))

        run(scenario())
        assert [push["details"] for push in worker.pushes] == [[], ["Nova."], ["Antiga."]]
        assert worker.answers[-1][1]["status"] == "stale"
        (stored,) = worker.offers.values()
        assert stored["details"] == ["Nova."]

    def test_a_later_edit_that_goes_back_to_an_earlier_text_wins(
        self, publisher: StorefrontPublisher, worker: MockWorker, clock: Clock
    ) -> None:
        async def scenario() -> None:
            eng = engine(publisher, clock, delivery=DeliveryQueues(1e-6, 1e-6))
            await eng.handle(post("1", "Water Cooler 240mm ARGB"))
            worker.script = ["unreachable"] * 3
            with pytest.raises(TransportError):
                await eng.add_details("example", "1", ("Primeira.",))
            for text in ("Segunda.", "Primeira."):
                await eng.add_details("example", "1", (text,))

        run(scenario())
        (stored,) = worker.offers.values()
        assert stored["details"] == ["Primeira."]

    def test_a_page_that_is_down_never_stops_the_pass_but_a_wrong_secret_does(
        self, publisher: StorefrontPublisher, worker: MockWorker, clock: Clock
    ) -> None:
        class TwoPosts:
            id = "example"

            async def events(self) -> Any:
                yield post("1", "Water Cooler 240mm ARGB")
                yield post("2", "Teclado mecânico ABNT2")

        worker.script = [(503, {"error": "unavailable"})] * 3
        report = run(run_once(TwoPosts(), engine(publisher, clock)))
        assert (report.failed, report.handled) == (1, 1)
        worker.script = [(401, {"error": "unauthorized"})]
        with pytest.raises(StorefrontConfigurationError, match="401"):
            run(run_once(TwoPosts(), engine(publisher, clock)))


# --------------------------------------------------------------------- the real Egress Gateway


class LoopbackResolver(AbstractResolver):
    """Test-only: every name resolves to the local test server."""

    def __init__(self, port: int) -> None:
        self.port = port

    async def resolve(self, host: str, port: int = 0, family: Any = 0) -> list[ResolveResult]:
        return [
            ResolveResult(
                hostname=host, host="127.0.0.1", port=self.port, family=family, proto=0, flags=0
            )
        ]

    async def close(self) -> None:
        return None


class PlainHttp:
    """Test-only: the local server has no certificate, so ``https`` becomes ``http`` here."""

    def __init__(self, gateway: EgressHttpGateway) -> None:
        self.gateway = gateway

    async def fetch(self, request: HttpRequest) -> HttpResponse:
        return await self.gateway.fetch(
            replace(request, url=request.url.replace("https://", "http://", 1))
        )


Handler = Callable[[web.Request], Awaitable[web.Response]]


def through_the_gateway(
    worker: MockWorker,
    clock: Clock,
    scenario: Callable[[StorefrontPublisher], Awaitable[None]],
    override: Handler | None = None,
) -> list[tuple[str, str, str]]:
    """Run ``scenario`` with the gateway the factory builds; return (method, host, path) hits."""
    hits: list[tuple[str, str, str]] = []

    async def answer(request: web.Request) -> web.Response:
        hits.append((request.method, request.host.split(":")[0], request.path))
        if override is not None:
            return await override(request)
        if request.path != "/api/offers":
            return web.json_response({"error": "not_found"}, status=404)
        status, body = worker.handle(request.method, request.headers, await request.read())
        return web.json_response(body, status=status)

    async def main() -> None:
        app = web.Application()
        app.router.add_route("*", "/{tail:.*}", answer)
        server = TestServer(app)
        await server.start_server()
        gateway = storefront_gateway(resolver=LoopbackResolver(server.port or 0))
        try:
            async with gateway:
                await scenario(StorefrontPublisher(SHARED, PlainHttp(gateway), clock=clock))
        finally:
            await server.close()

    asyncio.run(main())
    return hits


class TestGateway:
    def test_robots_is_read_first_and_its_404_allows_the_push(
        self, worker: MockWorker, clock: Clock
    ) -> None:
        async def scenario(publisher: StorefrontPublisher) -> None:
            publication_id = await publisher.publish(PAGE, offer())
            await publisher.edit(publication_id, offer(title="Editada"))

        hits = through_the_gateway(worker, clock, scenario)
        push = ("POST", "storefront.example", "/api/offers")
        assert hits == [("GET", "storefront.example", "/robots.txt"), push, push]
        assert [answer[1]["status"] for answer in worker.answers] == ["applied", "applied"]
        assert next(iter(worker.offers.values()))["title"] == "Editada"

    @pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
    @pytest.mark.parametrize("where", ["http://thief.example/collect", "/elsewhere"])
    def test_a_redirect_never_resends_the_signed_body(
        self, worker: MockWorker, clock: Clock, status: int, where: str
    ) -> None:
        async def redirect(request: web.Request) -> web.Response:
            if request.path == "/robots.txt":
                return web.Response(status=404)
            return web.Response(status=status, headers={"Location": where})

        async def scenario(publisher: StorefrontPublisher) -> None:
            with pytest.raises(StorefrontConfigurationError):
                await publisher.publish(PAGE, offer())

        hits = through_the_gateway(worker, clock, scenario, redirect)
        assert [hit for hit in hits if hit[2] != "/robots.txt"] == [
            ("POST", "storefront.example", "/api/offers")
        ]

    def test_a_retry_after_too_long_is_transient_and_not_waited_for(
        self, worker: MockWorker, clock: Clock
    ) -> None:
        async def busy(request: web.Request) -> web.Response:
            if request.path == "/robots.txt":
                return web.Response(status=404)
            return web.Response(status=503, headers={"Retry-After": "60"})

        async def scenario(publisher: StorefrontPublisher) -> None:
            started = asyncio.get_running_loop().time()
            for _ in range(2):
                with pytest.raises(TransportError):
                    await publisher.publish(PAGE, offer())
            assert asyncio.get_running_loop().time() - started < 5

        hits = through_the_gateway(worker, clock, scenario, busy)
        assert len(hits) == 2  # robots.txt and one push: the gateway keeps the pause

    def test_the_gateway_never_sends_one_signature_twice(
        self, worker: MockWorker, clock: Clock
    ) -> None:
        nonces: list[str] = []

        async def busy_once(request: web.Request) -> web.Response:
            if request.path == "/robots.txt":
                return web.Response(status=404)
            nonces.append(request.headers["X-Uirasu-Nonce"])
            if len(nonces) == 1:
                return web.Response(status=503, headers={"Retry-After": "0"})
            return web.json_response({"status": "applied", "revision": 1})

        async def scenario(publisher: StorefrontPublisher) -> None:
            await RETRY.call(lambda: publisher.publish(PAGE, offer()), what="publish")

        through_the_gateway(worker, clock, scenario, busy_once)
        assert len(set(nonces)) == len(nonces) == 2

    def test_a_robots_file_that_refuses_the_push_is_a_configuration_error(
        self, worker: MockWorker, clock: Clock
    ) -> None:
        async def closed(_: web.Request) -> web.Response:
            return web.Response(text="User-agent: *\nDisallow: /\n")

        async def scenario(publisher: StorefrontPublisher) -> None:
            with pytest.raises(StorefrontConfigurationError, match=r"robots\.txt"):
                await publisher.publish(PAGE, offer())

        hits = through_the_gateway(worker, clock, scenario, closed)
        assert [path for _, _, path in hits] == ["/robots.txt"]

    def test_close_ends_the_session_of_the_factory(self, monkeypatch: pytest.MonkeyPatch) -> None:
        closed: list[bool] = []

        async def close(_: EgressHttpGateway) -> None:
            closed.append(True)

        monkeypatch.setenv(STOREFRONT_SECRET_ENV, SHARED)
        monkeypatch.setattr(EgressHttpGateway, "close", close)
        run(storefront_publisher().close())
        assert closed == [True]
        run(StorefrontPublisher(SHARED, PlainHttp(storefront_gateway())).close())  # nothing owned
        assert closed == [True]
