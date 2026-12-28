"""Public messages depend on Offer facts, never on source copy or photos (ADR 0044)."""

from dataclasses import dataclass, fields
from datetime import UTC, datetime

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.config.loader import SourcePolicyConfig, load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.money import MARKET_BR
from uirasu.domain.offer import Offer, OfferNormalizer, RawOffer
from uirasu.domain.routing import AlertKind
from uirasu.formatting.formatter import Formatter

pytestmark = pytest.mark.unit

_PRODUCT = "https://www.amazon.com.br/dp/B0BBWH1R8H"


@dataclass(frozen=True, slots=True, kw_only=True)
class _SourceOffer(Offer):
    """Simulate an adapter exposing extra material that the Formatter must ignore."""

    post_text: str
    photo_url: str


@pytest.mark.parametrize("ended", [False, True])
@given(slogan=st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=30))
def test_source_material_never_changes_the_message(ended: bool, slogan: str) -> None:
    facts = OfferNormalizer(MARKET_BR).normalize(
        RawOffer(
            title="SSD NV2 1TB",
            price="299,90",
            source="synthetic",
            observed_at=datetime(2026, 12, 18, tzinfo=UTC),
            url=_PRODUCT,
            coupon="NV2OFF",
        )
    )
    enriched = _SourceOffer(
        **{field.name: getattr(facts, field.name) for field in fields(Offer)},
        post_text=f"Exclusive {slogan}! SSD NV2 1TB for R$ 299,90. Join our group!",
        photo_url=f"https://example.invalid/{slogan}.jpg",
    )
    formatter = Formatter()
    expected = formatter.alert(facts, kind=AlertKind.PROMOTION, link=_PRODUCT, ended=ended)
    actual = formatter.alert(enriched, kind=AlertKind.PROMOTION, link=_PRODUCT, ended=ended)
    assert actual == expected
    assert actual.title == "SSD NV2 1TB"
    assert actual.price == "R$ 299,90"
    assert actual.coupon == "Cupom: NV2OFF"
    assert actual.link == _PRODUCT


def test_explicit_source_switch_is_independent_of_other_sources() -> None:
    sources = tuple(
        SourcePolicyConfig(id=name, plugin="example", third_party_republication=enabled)
        for name, enabled in (("allowed", True), ("disabled", False))
    )
    config = load_config(DEFAULT_CONFIG).model_copy(update={"sources": sources})
    assert config.router().third_party_sources == {"allowed"}
    assert not config.republishes_to_third_party("disabled")
    assert not config.republishes_to_third_party("unknown")
