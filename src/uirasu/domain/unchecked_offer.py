"""An Offer known only by the text of its post, with no checked store link (ADR 0116).

The gateway refuses the short links of some stores (``robots.txt``, ADR 0065), so nothing of the
store is known: only the name and the price the post states. These pure helpers decide what a
subscriber may be told about such an Offer:

- ``same_deal``: whether two posts announce the same product at the same price;
- ``offers_several_products``: whether a post is a list, whose price belongs to an unknown line;
- ``public_post_url``: the address of the post, the only link the alert may carry;
- ``without_links``: a text of the post without any link, since a short link in it carries
  another affiliate's id.

Pure and zero-I/O; standard library only (ADR 0013).
"""

from __future__ import annotations

import re

from uirasu.domain.offer import Offer
from uirasu.domain.product_key import ProductKeyError, title_signature
from uirasu.domain.url import AFFILIATE_SHORTENER_HOSTS

__all__ = ["offers_several_products", "public_post_url", "same_deal", "without_links"]

# A private channel is ``t.me/c/<id>/<post>`` (one letter) and an invitation is not a post.
_POST_URL = re.compile(r"https://t\.me/([A-Za-z][A-Za-z0-9_]{3,31})/[1-9][0-9]{0,18}")
_NOT_A_CHANNEL = frozenset({"addlist", "joinchat", "share"})

_HOSTS = "|".join(re.escape(host) for host in sorted(AFFILIATE_SHORTENER_HOSTS))
_LINK = re.compile(
    r"\(?(?:"
    r"[a-z][a-z0-9+.-]*://\S*"  # any scheme: https, tg
    r"|www\.\S+"
    r"|(?<![\w.-])(?:[a-z0-9-]+\.)+[a-z]{2,}/\S*"  # a bare address with a path: apps link it too
    rf"|(?:{_HOSTS})\S*"
    r")",
    re.IGNORECASE,
)
_PRICE = re.compile(r"R\$\s*\d", re.IGNORECASE)
_BEFORE_A_CONDITION = (
    r"off|descontos?|cupom|cupons|acima|limite|m[ií]nim[oa]|m[aá]x(?:imo)?\.?|a partir|frete"
    r"|cashback|receba|ganhe"
)
_CONDITION_PRICE = re.compile(
    rf"\b(?:{_BEFORE_A_CONDITION})(?: de| em)?:? ?R\$ ?\d[\d.,]*"  # "acima de R$ 200"
    r"|R\$ ?\d[\d.,]*(?= (?:off|de desconto|de cashback|em moedas|de limite)\b)",  # "R$ 20 OFF"
    re.IGNORECASE,
)


def _name(offer: Offer) -> frozenset[str]:
    try:
        return frozenset(title_signature(offer.title).split())
    except ProductKeyError:
        return frozenset()


def same_deal(one: Offer, other: Offer) -> bool:
    """Whether both announce the same product at the same price, read from the text only.

    Groups shorten or extend a name, so one title must hold every identifying word of the other;
    a different model or capacity is a different deal. Cents are ignored: a group that writes
    ``R$ 427`` and one that writes ``R$ 427,97`` mean the same price.
    """
    if one.market != other.market or int(one.price.amount) != int(other.price.amount):
        return False
    first, second = _name(one), _name(other)
    return bool(first and second) and (first <= second or second <= first)


def offers_several_products(text: str) -> bool:
    """Whether a post gives two or more prices, each followed by a link of its own.

    The extracted price of such a list may belong to another line, so nobody should be told that
    the named product costs it. A discount or the condition of a coupon is not a price here.
    """
    offers = 0
    priced = False
    for line in text.splitlines():
        if _PRICE.search(_CONDITION_PRICE.sub("", line)):
            priced = True
        if priced and _LINK.search(line):
            offers += 1
            priced = False
    return offers > 1


def public_post_url(url: object) -> str | None:
    """``url`` when it is exactly the address of a post in a public channel, else ``None``.

    A post of a private channel opens only for its members, so it has no address to show.
    """
    if not isinstance(url, str):
        return None
    match = _POST_URL.fullmatch(url)
    if match is None or match[1].lower() in _NOT_A_CHANNEL:
        return None
    return url


def without_links(text: str) -> str:
    """``text`` with every link removed and its spaces collapsed; it may become empty."""
    return " ".join(_LINK.sub(" ", text).split())
