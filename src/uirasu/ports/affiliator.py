"""Affiliator port and the one place that calls it (ADR 0006, ADR 0035).

An **Affiliator** turns a **Canonical URL** into an **Affiliate Link** for one affiliate program.
It is asynchronous because some programs build the link through their API (Shopee), while others
answer at once (an Amazon tag, an Awin deeplink).

``publishable_link(destination, url, affiliator)`` is how the engine gets the link to publish: for a
``personal`` Destination it returns the Canonical URL **without calling the Affiliator**, so the
self-referral guard (ADR 0006) holds; for a ``third_party`` Destination it asks the Affiliator and
passes the result through ``link_for``.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from uirasu.domain.routing import AffiliateLink, Destination, link_for
from uirasu.domain.url import CanonicalUrl

__all__ = ["AffiliateLink", "Affiliator", "publishable_link"]


@runtime_checkable
class Affiliator(Protocol):
    """Builds Affiliate Links for one affiliate program."""

    async def affiliate(self, url: CanonicalUrl) -> AffiliateLink:
        """The Affiliate Link for ``url``; only Canonical URLs are accepted."""
        ...


async def publishable_link(
    destination: Destination, url: CanonicalUrl, affiliator: Affiliator | None
) -> str:
    """The link to publish for ``destination``, never affiliated for a personal one."""
    if not isinstance(destination, Destination):
        raise TypeError(f"expected Destination, got {type(destination).__name__}.")
    if affiliator is None or destination.is_personal:
        return link_for(destination, url)
    link = await affiliator.affiliate(url)
    if not isinstance(link, AffiliateLink):
        raise TypeError(f"the Affiliator returned {type(link).__name__}, not an AffiliateLink.")
    return link_for(destination, url, link)
