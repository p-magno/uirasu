"""Validation of the core port models (issue #25)."""

from __future__ import annotations

import asyncio
import io
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from types import MappingProxyType

import pytest

from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.adapters.terminal_publisher import TerminalPublisher
from uirasu.domain.great_deal import SourceComment
from uirasu.domain.money import Money
from uirasu.domain.offer import RawOffer
from uirasu.domain.routing import AlertKind, Destination, DestinationKind
from uirasu.ports.offer_repository import Publication, PublishedAlert
from uirasu.ports.publisher import AlertMessage, PublicationNotFoundError
from uirasu.ports.source import NewComments, SourcePost, UncheckedPost

T0 = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
RAW = RawOffer(title="SSD", price="299,90", source="example", observed_at=T0)
COMMENT = SourceComment(T0, "comprei")
BASE = MappingProxyType(
    {
        "kind": AlertKind.PROMOTION,
        "title": "SSD",
        "price": "R$ 299,90",
        "link": "https://x.example/p",
    }
)


@pytest.mark.unit
class TestSourceEvents:
    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"source": "Example"}, "source"),
            ({"post_id": ""}, "post_id"),
            ({"post_id": " 42"}, "post_id"),
            ({"post_id": "4\n2"}, "post_id"),
            ({"post_id": "x" * 201}, "post_id"),
            ({"post_id": 42}, "post_id"),
            ({"posted_at": datetime(2026, 12, 12)}, "posted_at"),
            ({"offer": {"title": "SSD"}}, "RawOffer"),
            ({"source": "other"}, "does not match"),
            ({"seller": {"rating": 4.9}}, "SellerInfo"),
        ],
    )
    def test_invalid_post(self, kwargs: dict[str, object], message: str) -> None:
        base: dict[str, object] = {
            "source": "example",
            "post_id": "42",
            "posted_at": T0,
            "offer": RAW,
        }
        base.update(kwargs)
        with pytest.raises(ValueError, match=message):
            SourcePost(**base)  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        ("comments", "message"),
        [
            ((), "at least one"),
            (COMMENT, "collection"),
            ("comprei", "collection"),
            (("x",), "at least"),
        ],
    )
    def test_invalid_comments(self, comments: object, message: str) -> None:
        with pytest.raises(ValueError, match=message):
            NewComments("example", "42", T0, comments)  # type: ignore[arg-type]

    def test_comments_become_a_tuple(self) -> None:
        assert NewComments("example", "42", T0, [COMMENT]).comments == (COMMENT,)

    @pytest.mark.parametrize("post_url", [None, "https://t.me/canal_exemplo/42"])
    def test_a_post_without_a_checked_link(self, post_url: str | None) -> None:
        brasilia = datetime(2026, 12, 12, 9, 0, tzinfo=timezone(timedelta(hours=-3)))
        post = UncheckedPost("example", "42", brasilia, RAW, post_url)
        assert (post.post_url, post.offer, post.posted_at.tzinfo) == (post_url, RAW, UTC)
        assert post.posted_at == T0

    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"source": "Example"}, "source"),
            ({"post_id": ""}, "post_id"),
            ({"posted_at": datetime(2026, 12, 12)}, "posted_at"),
            ({"offer": {"title": "SSD"}}, "RawOffer"),
            ({"source": "other"}, "does not match"),
            # A link that was opened makes an ordinary post, never this one.
            ({"offer": replace(RAW, url="https://example.com/p/1")}, "url must be None"),
            ({"post_url": ""}, "public post"),
            ({"post_url": "https://t.me/c/123/42"}, "public post"),
            ({"post_url": "https://example.com/p/1"}, "public post"),
        ],
    )
    def test_invalid_post_without_a_checked_link(
        self, kwargs: dict[str, object], message: str
    ) -> None:
        base: dict[str, object] = {
            "source": "example",
            "post_id": "42",
            "posted_at": T0,
            "offer": RAW,
            "post_url": "https://t.me/canal_exemplo/42",
        }
        base.update(kwargs)
        with pytest.raises(ValueError, match=message):
            UncheckedPost(**base)  # type: ignore[arg-type]


@pytest.mark.unit
class TestAlertMessage:
    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"kind": "promotion"}, "kind"),
            ({"title": " "}, "title"),
            ({"price": None}, "price"),
            ({"link": ""}, "link"),
            ({"link": "x" * 1001}, "link"),
            ({"coupon": ""}, "coupon"),
            ({"warnings": "check the seller"}, "not one string"),
            ({"details": ("",)}, "details"),
        ],
    )
    def test_invalid_message(self, kwargs: dict[str, object], message: str) -> None:
        settings = {**BASE, **kwargs}
        with pytest.raises(ValueError, match=message):
            AlertMessage(**settings)  # type: ignore[arg-type]

    def test_parts_become_tuples(self) -> None:
        message = AlertMessage(**{**BASE, "warnings": ["a"], "details": ["b"]})  # type: ignore[arg-type]
        assert (message.warnings, message.details) == (("a",), ("b",))

    def test_a_coupon_without_a_page_has_no_link(self) -> None:
        message = AlertMessage(**{**BASE, "link": None})
        assert message.link is None

    def test_not_found_error_names_the_publication(self) -> None:
        error = PublicationNotFoundError("msg-9")
        assert error.publication_id == "msg-9"
        assert "msg-9" in str(error)


@pytest.mark.unit
class TestTerminalPublisher:
    def test_omits_the_link_line_when_the_message_has_no_link(self) -> None:
        out = io.StringIO()
        publisher = TerminalPublisher(out)
        message = AlertMessage(
            kind=AlertKind.PROMOTION,
            title="Cupom Shopee",
            price="R$ 20 OFF",
            link=None,
            coupon="Cupom: ABCD12",
        )
        destination = Destination("coupons", DestinationKind.THIRD_PARTY, "terminal", "coupons")
        asyncio.run(publisher.publish(destination, message))
        assert publisher.shown("terminal-1").splitlines() == [
            "Cupom Shopee | R$ 20 OFF",
            "Cupom: ABCD12",
        ]


@pytest.mark.unit
class TestOfferRepositoryValidation:
    def test_publication_validation(self) -> None:
        with pytest.raises(ValueError, match="destination_id"):
            Publication("Public HW", "msg-1", T0)
        with pytest.raises(ValueError, match="publication_id"):
            Publication("public-hw", " msg-1", T0)
        with pytest.raises(ValueError, match="published_at"):
            Publication("public-hw", "msg-1", datetime(2026, 12, 12))

    def test_in_memory_repository_validates_its_arguments(self) -> None:
        repository = InMemoryOfferRepository()
        with pytest.raises(ValueError, match="Offer"):
            repository.save("example", "42", T0, RAW)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="posted_at"):
            repository.save("example", "42", "today", RAW)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="post_id"):
            repository.get("example", "")
        with pytest.raises(ValueError, match="Publication"):
            repository.add_publication("example", "42", "msg-1")  # type: ignore[arg-type]


MEDIAN = Money(Decimal("299.90"), "BRL")
RESALE = AlertKind.RESALE_OPPORTUNITY


@pytest.mark.unit
class TestPublishedAlert:
    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"kind": "promotion"}, "kind"),
            ({"kind": AlertKind.PROMOTION, "curated_item_id": "ssd"}, "only a Resale Opportunity"),
            (
                {
                    "kind": AlertKind.POSSIBLE_PRICE_BUG,
                    "anomaly_median": MEDIAN,
                    "anomaly_samples": 5,
                },
                "only a Resale Opportunity",
            ),
            ({"kind": RESALE}, "exactly one"),
            (
                {
                    "kind": RESALE,
                    "curated_item_id": "ssd",
                    "anomaly_median": MEDIAN,
                    "anomaly_samples": 5,
                },
                "exactly one",
            ),
            ({"kind": RESALE, "curated_item_id": "   "}, "curated_item_id"),
            ({"kind": RESALE, "curated_item_id": 7}, "curated_item_id"),
            ({"kind": RESALE, "anomaly_samples": 5}, "anomaly_median"),
            (
                {"kind": RESALE, "anomaly_median": Decimal("299.90"), "anomaly_samples": 5},
                "anomaly_median",
            ),
            (
                {"kind": RESALE, "anomaly_median": Money(Decimal(0), "BRL"), "anomaly_samples": 5},
                "anomaly_median",
            ),
            ({"kind": RESALE, "anomaly_median": MEDIAN}, "anomaly_samples"),
            ({"kind": RESALE, "anomaly_median": MEDIAN, "anomaly_samples": 0}, "anomaly_samples"),
            (
                {"kind": RESALE, "anomaly_median": MEDIAN, "anomaly_samples": True},
                "anomaly_samples",
            ),
            ({"kind": RESALE, "anomaly_median": MEDIAN, "anomaly_samples": 5.0}, "anomaly_samples"),
            ({"kind": AlertKind.WATCH_MATCH}, "watch_rule_id"),
            ({"kind": AlertKind.WATCH_MATCH, "watch_rule_id": "   "}, "watch_rule_id"),
            (
                {
                    "kind": AlertKind.WATCH_MATCH,
                    "watch_rule_id": "air-force-1",
                    "curated_item_id": "ssd",
                },
                "Watch Match",
            ),
            ({"kind": AlertKind.PROMOTION, "watch_rule_id": "air-force-1"}, "watch_rule_id"),
        ],
    )
    def test_invalid_alerts_are_refused(self, kwargs: dict[str, object], message: str) -> None:
        with pytest.raises(ValueError, match=message):
            PublishedAlert(**kwargs)  # type: ignore[arg-type]

    def test_valid_alerts(self) -> None:
        assert PublishedAlert(AlertKind.PROMOTION).curated_item_id is None
        assert (
            PublishedAlert(RESALE, curated_item_id="ssd-nv2-1tb").curated_item_id == "ssd-nv2-1tb"
        )
        # Any id a CuratedItem accepts can be recorded, not only lowercase identifiers.
        assert PublishedAlert(RESALE, curated_item_id="SSD NV2").curated_item_id == "SSD NV2"
        anomaly = PublishedAlert(RESALE, anomaly_median=MEDIAN, anomaly_samples=1)
        assert (anomaly.anomaly_median, anomaly.anomaly_samples) == (MEDIAN, 1)
        watch = PublishedAlert(AlertKind.WATCH_MATCH, watch_rule_id="air-force-1")
        assert watch.watch_rule_id == "air-force-1"

    def test_a_publication_alert_must_be_a_published_alert(self) -> None:
        with pytest.raises(ValueError, match="alert"):
            Publication("general", "msg-1", T0, "promotion")  # type: ignore[arg-type]
        assert Publication("general", "msg-1", T0).alert is None
