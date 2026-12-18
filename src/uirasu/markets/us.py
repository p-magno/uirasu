"""US retail product links for RawOffer input. No network access."""

import re
from urllib.parse import urlsplit

from uirasu.domain.money import MARKET_US
from uirasu.domain.url import CanonicalUrl

__all__ = ["MARKET_US", "canonicalize"]

# For these product paths the identifier is in the path. Drop the entire
# marketing query only on a match, leaving ordinary search URLs to the core.
_PRODUCTS = {
    "walmart.com": ("walmart", r"/ip/(?:[^/]+/)?([0-9]+)"),
    "target.com": ("target", r"/p/(?:[^/]+/)?-/A-([0-9]+)"),
    "bestbuy.com": ("bestbuy", r"/site/(?:[^/]+/)?([0-9]+)\.p"),
    "newegg.com": ("newegg", r"/(?:[^/]+/)?p/([A-Z0-9]+(?:-[A-Z0-9]+)*)"),
    "bhphotovideo.com": ("bhphotovideo", r"/c/product/([0-9]+)(?:-[a-zA-Z0-9]+)?(?:/[^/]+)?"),
    "costco.com": ("costco", r"/(?:[^/]+\.)?product\.([0-9]+)\.html"),
}


def canonicalize(raw_url: str | CanonicalUrl) -> CanonicalUrl:
    """Validate a US link, reusing the shared Amazon ASIN extractor."""
    url = CanonicalUrl.parse(str(raw_url))
    host = url.host.removeprefix("www.")
    if host == "amazon.com" and url.native_id:
        return CanonicalUrl(url.value.partition("?")[0], "amazon", url.native_id)
    rule = _PRODUCTS.get(host)
    if rule is None:
        return url
    retailer, pattern = rule
    match = re.fullmatch(pattern, url.path, re.ASCII | re.IGNORECASE)
    if not match:
        return url
    return CanonicalUrl(urlsplit(url.value)._replace(query="").geturl(), retailer, match[1].upper())
