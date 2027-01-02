"""Alert text catalogs per locale (ADR 0032).

Every phrase an alert uses comes from a catalog keyed by locale (``pt-BR`` first). A missing locale
or phrase is an error, never a silent fallback to another language.
"""

from __future__ import annotations

import string
from collections.abc import Mapping

from uirasu.formatting.texts_pt_br import CARD_SECTIONS_PT_BR, NICHE_TAGS_PT_BR, PT_BR

__all__ = [
    "CARD_SECTIONS",
    "CATALOGS",
    "NICHE_TAGS",
    "TEXT_KEYS",
    "MissingTextError",
    "catalog_for",
    "check_catalogs",
    "phrase",
]

TEXT_KEYS = frozenset(
    {
        "decimal_separator",
        "thousands_separator",
        "coupon",
        "free_game",
        "subscription",
        "app_promotion",
        "coupon_title",
        "coupon_amount",
        "coupon_percent",
        "coupon_minimum",
        "coupon_cap",
        "coupon_valid_until",
        "coupon_ended",
        "seller_verified",
        "seller_caution",
        "seller_unreported",
        "price_bug_warning",
        "physical_receipt",
        "resale_item",
        "resale_margin",
        "anomaly_drop",
        "anomaly_median",
        "resale_manual",
        "watch_match",
        "watch_match_max_price",
        "ended",
        "stale_offer",
        "doubtful_title",
        "unchecked_offer",
        "price_item_unknown",
        "group_post",
        "card_median",
        "card_discount",
        "card_below_common",
        "card_coupons",
        "card_date",
        *(f"month_{month}" for month in range(1, 13)),
    }
)

CATALOGS: Mapping[str, Mapping[str, str]] = {"pt-BR": PT_BR}

# Niche id -> tag word, per locale; a Niche missing from its locale gets no tag (ADR 0032).
NICHE_TAGS: Mapping[str, Mapping[str, str]] = {"pt-BR": NICHE_TAGS_PT_BR}

# Tag word -> section name on the Offer Card, per locale (ADR 0100).
CARD_SECTIONS: Mapping[str, Mapping[str, str]] = {"pt-BR": CARD_SECTIONS_PT_BR}


class MissingTextError(LookupError):
    """A locale has no catalog, or a catalog lacks a phrase."""


def check_catalogs(catalogs: Mapping[str, Mapping[str, str]]) -> None:
    """Every catalog must define exactly ``TEXT_KEYS`` (ADR 0032)."""
    for locale, catalog in catalogs.items():
        missing = TEXT_KEYS - set(catalog)
        extra = set(catalog) - TEXT_KEYS
        if missing or extra:
            raise MissingTextError(
                f"catalog {locale!r}: missing {sorted(missing)}, unknown {sorted(extra)}."
            )


def catalog_for(
    locale: str, catalogs: Mapping[str, Mapping[str, str]] = CATALOGS
) -> Mapping[str, str]:
    """The catalog of ``locale``; ``MissingTextError`` when there is none."""
    catalog = catalogs.get(locale)
    if catalog is None:
        raise MissingTextError(f"no alert text catalog for locale {locale!r}.")
    return catalog


def phrase(catalog: Mapping[str, str], key: str, **values: str) -> str:
    """The phrase ``key`` with its placeholders filled; every placeholder must be given."""
    template = catalog.get(key)
    if template is None:
        raise MissingTextError(f"the catalog has no phrase {key!r}.")
    needed = {name for _, name, _, _ in string.Formatter().parse(template) if name}
    if needed != set(values):
        raise MissingTextError(f"phrase {key!r} needs {sorted(needed)}, got {sorted(values)}.")
    return template.format(**values)
