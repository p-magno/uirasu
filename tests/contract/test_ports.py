"""Reusable contract checks for the core ports (issue #25), run against in-memory doubles.

``check_source_contract``, ``check_publisher_contract``, ``check_affiliator_contract``, and
``check_offer_repository_contract`` take an adapter (and what each needs), so the adapters of
``#27`` (``ExampleSource``, ``TerminalPublisher``), ``#31`` (SQLite), and ``#46`` (affiliate
programs) run the same checks.
"""

from __future__ import annotations

import asyncio
import typing
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.domain.great_deal import SourceComment
from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.offer import Offer, OfferNormalizer, RawOffer
from uirasu.domain.routing import AffiliateLink, AlertKind, Destination, DestinationKind
from uirasu.domain.seller import SellerInfo
from uirasu.domain.url import CanonicalUrl
from uirasu.ports.affiliator import Affiliator, publishable_link
from uirasu.ports.offer_repository import (
    OfferRepository,
    Publication,
    PublishedAlert,
    StoredOffer,
    UnknownPostError,
)
from uirasu.ports.publisher import AlertMessage, PublicationNotFoundError, Publisher
from uirasu.ports.source import NewComments, Source, SourceEvent, SourcePost

T0 = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
URL = CanonicalUrl.parse("https://www.amazon.com.br/dp/B0BBWH1R8H?tag=someone-20")
PERSONAL = Destination("resale", DestinationKind.PERSONAL, "terminal", "radar")
PUBLIC = Destination("public-hw", DestinationKind.THIRD_PARTY, "terminal", "hw-channel")
MESSAGE = AlertMessage(
    kind=AlertKind.PROMOTION,
    title="SSD Kingston NV2 1TB",
    price="R$ 299,90",
    link="https://www.amazon.com.br/dp/B0BBWH1R8H",
    coupon="NV2OFF",
    warnings=("Check the seller before buying.",),
)


def raw(source: str = "example", title: str = "SSD Kingston NV2 1TB") -> RawOffer:
    return RawOffer(title=title, price="299,90", source=source, observed_at=T0, url=URL.value)


def offer(source: str = "example") -> Offer:
    return OfferNormalizer(MARKET_BR).normalize(raw(source))


# ---------------------------------------------------------------------------- contract checks


async def check_source_contract(source: Source, *, at_least: int = 1) -> list[SourceEvent]:
    """A Source has an id, streams valid events tagged with it, and can be closed early."""
    assert isinstance(source, Source)
    stream = source.events()
    events: list[SourceEvent] = []
    try:
        async for event in stream:
            assert isinstance(event, SourcePost | NewComments)
            assert event.source == source.id
            events.append(event)
            if len(events) >= at_least:
                break
    finally:
        close = getattr(stream, "aclose", None)  # resource-holding Sources provide it
        if close is not None:
            await close()
    assert len(events) >= at_least
    return events


def _parts(message: AlertMessage) -> list[str]:
    optional = [p for p in (message.coupon, message.niche, message.seller) if p is not None]
    return [
        message.title,
        message.price,
        message.link,
        *optional,
        *message.warnings,
        *message.details,
    ]


async def check_publisher_contract(publisher: Publisher, shown: Callable[[str], str]) -> None:
    """Every part is shown; ids are distinct; edit replaces the whole message; unknown ids raise.

    ``shown(publication_id)`` returns what the Destination currently shows for a publication (the
    text a test channel or a captured terminal received).
    """
    assert isinstance(publisher, Publisher)
    first = await publisher.publish(PUBLIC, MESSAGE)
    again = await publisher.publish(PUBLIC, MESSAGE)
    other = await publisher.publish(PERSONAL, MESSAGE)
    assert isinstance(first, str)
    assert first
    assert len({first, again, other}) == 3  # one id per publication, even to one Destination
    for part in _parts(MESSAGE):
        assert part in shown(first), f"part not shown: {part!r}"
    ended = AlertMessage(
        kind=MESSAGE.kind,
        title=MESSAGE.title,
        price=MESSAGE.price,
        link=MESSAGE.link,
        details=("Out of stock.",),
    )
    await publisher.edit(first, ended)
    await publisher.edit(first, ended)  # the whole message again: same result
    after = shown(first)
    assert "Out of stock." in after
    assert MESSAGE.warnings[0] not in after  # replaced, not merged
    assert MESSAGE.coupon not in after
    assert MESSAGE.warnings[0] in shown(again)  # other publications are untouched
    with pytest.raises(PublicationNotFoundError):
        await publisher.edit("never-published", ended)


async def check_affiliator_contract(affiliator: Affiliator) -> None:
    """affiliate takes a Canonical URL and returns an AffiliateLink."""
    assert isinstance(affiliator, Affiliator)
    link = await affiliator.affiliate(URL, PUBLIC)
    assert isinstance(link, AffiliateLink)
    assert link.url.startswith("https://")
    with pytest.raises(TypeError):
        await affiliator.affiliate(URL.value, PUBLIC)  # type: ignore[arg-type]


def check_offer_repository_contract(make: Callable[[], OfferRepository]) -> None:
    """Posts are stored once, read back, and publications are recorded once per Destination."""
    repository = make()
    assert isinstance(repository, OfferRepository)
    assert repository.get("example", "42") is None
    assert repository.save("example", "42", T0, offer()) is True
    assert repository.save("example", "42", T0 + timedelta(minutes=1), offer()) is False
    stored = repository.get("example", "42")
    assert isinstance(stored, StoredOffer)
    assert (stored.source, stored.post_id, stored.posted_at, stored.publications) == (
        "example",
        "42",
        T0,
        (),
    )
    assert stored.offer == offer()
    assert stored.admitted is False
    repository.mark_admitted("example", "42")
    admitted = repository.get("example", "42")
    assert admitted is not None
    assert admitted.admitted is True
    with pytest.raises(UnknownPostError):
        repository.mark_admitted("example", "missing")
    assert repository.get("other", "42") is None  # posts are per Source
    with pytest.raises(ValueError, match="source"):
        repository.save("other", "44", T0, offer())  # the Offer must come from that Source

    first = Publication("public-hw", "msg-1", T0)
    assert repository.add_publication("example", "42", first) is True
    assert repository.add_publication("example", "42", Publication("public-hw", "m2", T0)) is False
    general = Publication("general", "msg-7", T0 + timedelta(minutes=9))
    assert repository.add_publication("example", "42", general) is True
    stored = repository.get("example", "42")
    assert stored is not None
    assert stored.publications == (first, general)
    assert stored.destination_ids == frozenset({"public-hw", "general"})
    with pytest.raises(UnknownPostError):
        repository.add_publication("example", "missing", first)

    brasilia = datetime(2026, 12, 12, 9, 0, tzinfo=timezone(timedelta(hours=-3)))
    assert repository.save("example", "43", brasilia, offer()) is True
    again = repository.get("example", "43")
    assert again is not None
    assert again.posted_at == T0  # 09:00 in Brasilia is 12:00 UTC, stored in UTC
    assert again.posted_at.utcoffset() == timedelta(0)
    check_post_state_contract(repository)


def check_post_state_contract(repository: OfferRepository) -> None:
    """The seller, the comments, and each publication's alert survive a restart (ADR 0038)."""
    seller = SellerInfo(name="Loja Exemplo", rating=Decimal("4.7"), sales=1200, official_store=True)
    assert repository.save("example", "50", T0, offer(), seller=seller) is True
    with_seller = repository.get("example", "50")
    assert with_seller is not None
    assert (with_seller.seller, with_seller.comments) == (seller, ())
    without = repository.get("example", "42")
    assert without is not None
    assert without.seller is None
    with pytest.raises(ValueError, match="seller"):
        repository.save("example", "51", T0, offer(), seller="Loja Exemplo")  # type: ignore[arg-type]
    assert repository.get("example", "51") is None

    first = SourceComment(T0 + timedelta(minutes=1), "comprei")
    brasilia = SourceComment(
        datetime(2026, 12, 12, 9, 5, tzinfo=timezone(timedelta(hours=-3))), "peguei"
    )
    again = SourceComment(T0 + timedelta(minutes=9), "comprei")  # same words, another comment
    repository.add_comments("example", "50", (first,))
    repository.add_comments("example", "50", [brasilia, again])
    repository.add_comments("example", "50", ())  # nothing new: nothing changes
    commented = repository.get("example", "50")
    assert commented is not None
    assert commented.comments == (first, brasilia, again)
    assert commented.comments[1].posted_at == T0 + timedelta(minutes=5)  # same moment, any zone
    with pytest.raises(UnknownPostError):
        repository.add_comments("example", "missing", (first,))
    with pytest.raises(ValueError, match="comments"):
        repository.add_comments("example", "50", "comprei")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="comments"):
        repository.add_comments("example", "50", ["comprei"])  # type: ignore[list-item]

    alerts = (
        PublishedAlert(AlertKind.PROMOTION),
        PublishedAlert(AlertKind.RESALE_OPPORTUNITY, curated_item_id="ssd-nv2-1tb"),
        PublishedAlert(
            AlertKind.RESALE_OPPORTUNITY,
            anomaly_median=Money(Decimal("299.90"), "BRL"),
            anomaly_samples=5,
        ),
        None,  # recorded without its alert (before ADR 0038)
    )
    published = tuple(
        Publication(f"destination-{i}", f"msg-{i}", T0, alert) for i, alert in enumerate(alerts)
    )
    for publication in published:
        assert repository.add_publication("example", "50", publication) is True
    duplicate = Publication("destination-0", "msg-x", T0, PublishedAlert(AlertKind.PROMOTION))
    assert repository.add_publication("example", "50", duplicate) is False
    stored = repository.get("example", "50")
    assert stored is not None
    assert stored.publications == published


# ---------------------------------------------------------------------------- doubles


@dataclass
class StubSource:
    id: str = "example"
    script: list[SourceEvent] = field(default_factory=list)
    closed: bool = False

    async def events(self) -> AsyncIterator[SourceEvent]:
        try:
            for event in self.script:
                yield event
                await asyncio.sleep(0)
        finally:
            self.closed = True


@dataclass
class StubPublisher:
    messages: dict[str, tuple[Destination, AlertMessage]] = field(default_factory=dict)

    def shown(self, publication_id: str) -> str:
        return "\n".join(_parts(self.messages[publication_id][1]))

    async def publish(self, destination: Destination, message: AlertMessage) -> str:
        publication_id = f"msg-{len(self.messages) + 1}"
        self.messages[publication_id] = (destination, message)
        return publication_id

    async def edit(self, publication_id: str, message: AlertMessage) -> None:
        if publication_id not in self.messages:
            raise PublicationNotFoundError(publication_id)
        destination, _ = self.messages[publication_id]
        self.messages[publication_id] = (destination, message)


@dataclass
class StubAffiliator:
    calls: list[CanonicalUrl] = field(default_factory=list)

    async def affiliate(self, url: CanonicalUrl, destination: Destination) -> AffiliateLink:
        if not isinstance(url, CanonicalUrl):
            raise TypeError("only Canonical URLs are accepted.")
        self.calls.append(url)
        return AffiliateLink(f"{url.value}?tag=mine-20", "amazon")


SCRIPT: list[SourceEvent] = [
    SourcePost("example", "42", T0, raw()),
    NewComments("example", "42", T0, (SourceComment(T0 + timedelta(minutes=2), "comprei"),)),
    SourcePost("example", "43", T0 + timedelta(minutes=5), raw(title="Mouse G203")),
]


# ---------------------------------------------------------------------------- tests


@pytest.mark.contract
def test_stub_source_honours_the_contract_and_closes() -> None:
    source = StubSource(script=SCRIPT)
    events = asyncio.run(check_source_contract(source, at_least=2))
    assert [type(e).__name__ for e in events] == ["SourcePost", "NewComments"]
    assert source.closed  # leaving the loop early released the stream


@pytest.mark.contract
def test_stub_publisher_honours_the_contract() -> None:
    publisher = StubPublisher()
    asyncio.run(check_publisher_contract(publisher, publisher.shown))
    assert publisher.messages["msg-1"][1].details == ("Out of stock.",)


@pytest.mark.contract
def test_stub_affiliator_honours_the_contract() -> None:
    asyncio.run(check_affiliator_contract(StubAffiliator()))


@pytest.mark.contract
def test_in_memory_offer_repository_honours_the_contract() -> None:
    check_offer_repository_contract(InMemoryOfferRepository)


@pytest.mark.contract
class TestPublishableLink:
    """The self-referral guard with an asynchronous Affiliator (ADR 0006, ADR 0035)."""

    def test_a_personal_destination_never_calls_the_affiliator(self) -> None:
        affiliator = StubAffiliator()
        link = asyncio.run(publishable_link(PERSONAL, URL, affiliator))
        assert link == "https://www.amazon.com.br/dp/B0BBWH1R8H"
        assert affiliator.calls == []

    def test_a_third_party_destination_gets_the_affiliate_link(self) -> None:
        link = asyncio.run(publishable_link(PUBLIC, URL, StubAffiliator()))
        assert link == "https://www.amazon.com.br/dp/B0BBWH1R8H?tag=mine-20"

    def test_without_an_affiliator_every_destination_gets_the_canonical_url(self) -> None:
        assert asyncio.run(publishable_link(PUBLIC, URL, None)) == URL.value

    def test_an_affiliator_that_returns_text_is_refused(self) -> None:
        class Broken:
            async def affiliate(self, url: CanonicalUrl, destination: Destination) -> str:
                return url.value

        with pytest.raises(TypeError, match="AffiliateLink"):
            asyncio.run(publishable_link(PUBLIC, URL, Broken()))  # type: ignore[arg-type]


@pytest.mark.contract
def test_classes_without_the_methods_are_not_ports() -> None:
    class Nothing:
        pass

    for port in (Source, Publisher, Affiliator, OfferRepository):
        assert not isinstance(Nothing(), port)


@pytest.mark.contract
def test_a_publisher_that_merges_instead_of_replacing_fails_the_contract() -> None:
    class Merging(StubPublisher):
        async def edit(self, publication_id: str, message: AlertMessage) -> None:
            destination, old = self.messages[publication_id]
            merged = AlertMessage(
                kind=message.kind,
                title=message.title,
                price=message.price,
                link=message.link,
                coupon=old.coupon,
                warnings=old.warnings,
                details=message.details,
            )
            self.messages[publication_id] = (destination, merged)

    publisher = Merging()
    with pytest.raises(AssertionError):
        asyncio.run(check_publisher_contract(publisher, publisher.shown))


@pytest.mark.contract
def test_a_source_that_is_a_plain_async_iterator_passes_without_aclose() -> None:
    class Plain:
        id = "example"

        def __init__(self) -> None:
            self.items = list(SCRIPT)

        def events(self) -> Plain:
            return self

        def __aiter__(self) -> Plain:
            return self

        async def __anext__(self) -> SourceEvent:
            if not self.items:
                raise StopAsyncIteration
            return self.items.pop(0)

    assert len(asyncio.run(check_source_contract(Plain(), at_least=3))) == 3


@pytest.mark.contract
def test_publishable_link_checks_the_destination_type() -> None:
    with pytest.raises(TypeError, match="Destination"):
        asyncio.run(publishable_link("resale", URL, StubAffiliator()))  # type: ignore[arg-type]


@pytest.mark.contract
class TestPostText:
    """The text event a Source sends for a post that is not an Offer (ADR 0071)."""

    def test_accepts_valid_data(self) -> None:
        from uirasu.ports.source import PostText

        event = PostText("example", "42", T0, "Cupom Mercado Livre: ABC123")
        assert (event.source, event.post_id, event.posted_at, event.text) == (
            "example",
            "42",
            T0,
            "Cupom Mercado Livre: ABC123",
        )

    def test_posted_at_is_converted_to_utc_like_aware_utc(self) -> None:
        from uirasu.ports.price_history import aware_utc
        from uirasu.ports.source import PostText

        brasilia = datetime(2026, 12, 12, 9, 0, tzinfo=timezone(timedelta(hours=-3)))
        event = PostText("example", "42", brasilia, "Cupom Mercado Livre: ABC123")
        assert event.posted_at == aware_utc(brasilia, "posted_at")
        assert event.posted_at == T0
        assert event.posted_at.utcoffset() == timedelta(0)

    def test_invalid_source_is_refused(self) -> None:
        from uirasu.ports.source import PostText

        with pytest.raises(ValueError, match="source"):
            PostText("Not A Source", "42", T0, "Cupom Mercado Livre: ABC123")

    @pytest.mark.parametrize("text", ["", "   ", "\n\t "])
    def test_empty_or_blank_text_is_refused(self, text: str) -> None:
        from uirasu.ports.source import PostText

        with pytest.raises(ValueError, match="text"):
            PostText("example", "42", T0, text)

    def test_text_must_be_a_string(self) -> None:
        from uirasu.ports.source import PostText

        with pytest.raises(ValueError, match="text"):
            PostText("example", "42", T0, 123)  # type: ignore[arg-type]

    def test_text_longer_than_4096_characters_is_refused(self) -> None:
        from uirasu.ports.source import PostText

        PostText("example", "42", T0, "a" * 4096)  # the limit itself is accepted
        with pytest.raises(ValueError, match="text"):
            PostText("example", "42", T0, "a" * 4097)

    def test_it_is_a_source_event(self) -> None:
        from uirasu.ports.source import PostText

        assert PostText in typing.get_args(SourceEvent)
