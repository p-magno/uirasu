"""ExampleAffiliator: an offline Affiliator for the demo (ADR 0006, ADR 0035).

It appends ``tag=demo-20`` to the Canonical URL, so the demo shows public Destinations getting an
Affiliate Link while the personal radar keeps the clean link. No network, no account.
"""

from __future__ import annotations

from uirasu.domain.routing import AffiliateLink, Destination
from uirasu.domain.url import CanonicalUrl

__all__ = ["ExampleAffiliator", "example_affiliator"]


class ExampleAffiliator:
    """Builds demo Affiliate Links locally."""

    async def affiliate(self, url: CanonicalUrl, destination: Destination) -> AffiliateLink:
        if not isinstance(url, CanonicalUrl):
            raise TypeError(f"expected CanonicalUrl, got {type(url).__name__}.")
        joiner = "&" if "?" in url.value else "?"
        return AffiliateLink(f"{url.value}{joiner}tag=demo-20", "example")


def example_affiliator() -> ExampleAffiliator:
    """Entry-point factory (``uirasu.affiliators``: ``example``)."""
    return ExampleAffiliator()
