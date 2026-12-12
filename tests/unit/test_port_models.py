"""Validation of the core port models (issue #25)."""

from __future__ import annotations

from datetime import UTC, datetime
from types import MappingProxyType

import pytest

from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.domain.great_deal import SourceComment
from uirasu.domain.offer import RawOffer
from uirasu.domain.routing import AlertKind
from uirasu.ports.offer_repository import Publication
from uirasu.ports.publisher import AlertMessage, PublicationNotFoundError
from uirasu.ports.source import NewComments, SourcePost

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


@pytest.mark.unit
class TestAlertMessage:
    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"kind": "promotion"}, "kind"),
            ({"title": " "}, "title"),
            ({"price": None}, "price"),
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

    def test_not_found_error_names_the_publication(self) -> None:
        error = PublicationNotFoundError("msg-9")
        assert error.publication_id == "msg-9"
        assert "msg-9" in str(error)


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
