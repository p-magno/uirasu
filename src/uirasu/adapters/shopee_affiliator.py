"""ShopeeAffiliator: Affiliate Links built from the owner's affiliate id (ADR 0095).

The link follows the format Shopee documents for a third-party shortener (Help Center article
173243): ``s.shopee.com.br/an_redir`` with the clean product address, the affiliate id and a
``sub_id`` of five hyphen-separated parts, whose first part is the Destination's **Attribution
Tag**. It is only text: nothing here opens it, and opening it would count as a click.

The id comes from ``SHOPEE_AFFILIATE_ID``. Without it the Affiliator leaves every link as it is.
A later Affiliator over Shopee's official API replaces this one behind the same port.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable
from urllib.parse import quote

from uirasu.domain.routing import AffiliateLink, Destination
from uirasu.domain.url import CanonicalUrl

__all__ = ["SHOPEE_AFFILIATE_ID_ENV", "ShopeeAffiliator", "shopee_affiliator"]

SHOPEE_AFFILIATE_ID_ENV = "SHOPEE_AFFILIATE_ID"

_REDIRECT = "https://s.shopee.com.br/an_redir"
_BRAZIL_HOSTS = frozenset({"shopee.com.br", "www.shopee.com.br"})
_ID_RE = re.compile(r"[0-9]{1,20}")


class ShopeeAffiliator:
    """Tags Shopee Brazil product links; every other link is left alone."""

    def __init__(self, affiliate_id: str | None) -> None:
        cleaned = (affiliate_id or "").strip()
        if cleaned and not _ID_RE.fullmatch(cleaned):
            raise ValueError(f"{SHOPEE_AFFILIATE_ID_ENV} must be digits only (up to 20).")
        self._affiliate_id = cleaned or None

    def check_destinations(self, destinations: Iterable[Destination]) -> None:
        """Refuse, at load, a channel whose sales could not be told apart."""
        if self._affiliate_id is None:
            return
        untagged = [d.id for d in destinations if not d.is_personal and d.attribution_tag is None]
        if untagged:
            raise ValueError(
                f"routing.toml: set attribution_tag on the destinations {', '.join(untagged)}:"
                f" {SHOPEE_AFFILIATE_ID_ENV} is set."
            )

    async def affiliate(self, url: CanonicalUrl, destination: Destination) -> AffiliateLink | None:
        if not isinstance(url, CanonicalUrl):
            raise TypeError("only Canonical URLs are accepted.")
        if self._affiliate_id is None or not url.has_native_id or url.host not in _BRAZIL_HOSTS:
            return None
        self.check_destinations((destination,))
        return AffiliateLink(
            f"{_REDIRECT}?origin_link={quote(url.value, safe='')}"
            f"&affiliate_id={self._affiliate_id}&sub_id={destination.attribution_tag}----",
            "shopee",
        )


def shopee_affiliator() -> ShopeeAffiliator:
    """Entry-point factory (``uirasu.affiliators``: ``shopee``)."""
    return ShopeeAffiliator(os.environ.get(SHOPEE_AFFILIATE_ID_ENV))
