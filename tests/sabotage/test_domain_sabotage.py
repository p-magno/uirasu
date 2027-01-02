"""Curated sabotage suite for the highest-stakes domain rules (issue #28).

Each case plants one hand-written defect ("from" -> "to") in a copy of the source tree and runs
the tests that guard that rule against the copy. The suite passes only if every defect is caught:
the guarded tests must fail (pytest exit code 1, not a crash or a collection error). A control
run with no defect must pass, so a broken copy can never look like a caught defect. Each "from"
text must occur exactly once, so a refactor that moves the guarded line also breaks the catalog
instead of silently testing nothing.

The cases cover the rules that move money or decide what gets published: exact Net Margin with
every cost, its percentage on the purchase price, and both minimums (ADR 0004, ADR 0028);
currency safety in Money; the Possible Price Bug triggers, its warning, and its exclusion from
the price baseline, where a store ceiling counts only for the retailer of the link and a name that
starts with an expensive product type, and what the price alone says never changes the kind, a
Destination or a purchase (ADR 0117), and where the usual price is read only for a comparable price
under a native key, from enough clean, recent and steady prices (ADR 0118); seller reliability,
where missing data is ``unreported`` and ``caution`` blocks automatic resale alerts (ADR 0005); and
routing, where a ``personal`` Destination never gets an Affiliate Link, a Source that did not opt in
never reaches a public channel (ADR 0006), and the general channel gets only Great Deals, with exact
Great Deal thresholds (ADR 0030) and a price drop read from clean history only (ADR 0069), and a
Single-Channel Store reaches one channel only (ADR 0063); and the post
state a restart must keep, its comments, seller, and published alerts (ADR 0038); and feeds, where a
DTD is always refused and a title gives a price only when it holds exactly one, not an installment
(ADR 0039, ADR 0041); and the pilot's door, where only the invite code lets a newcomer in, the
intake stays closed without the flag or while PostHog fails, ``/parar`` and a block stop delivery,
and a replayed Telegram update has one effect (ADR 0086, ADR 0087); Source Provenance, where
only a sole first poster votes for an upstream and a tie names none (ADR 0044); and the Offer
Score, where a missing criterion is left out instead of counting as zero and every sub-score
stays from 0 to 100 (ADR 0059); the Offer Outbox, where an edit adds the next revision of the
same publication, a cut line is never written after, a publication id is checked before the line
is written, and every amount is at least one whole minor unit, while a smaller Offer price or an
overlong store id is left out of the facts instead of stopping the alert (ADR 0091); and the
Product Key, where a gift card keeps its face value, so it never shares price history with a card
of another value (issue #241); and the
suggested Niche, which fills only what no rule decided, only with a known Niche, and survives a
restart (ADR 0098); and the Purchase Policy, where every cap counts what was already bought and a
Possible Price Bug, an unverified seller or a repeat is never accepted (ADR 0017), while shadow
mode waives only the seller check for listed promotion group sources (ADR 0115).

The child pytest runs isolated from the parent: ``PYTEST_ADDOPTS`` and coverage variables are
removed, the coverage plugin is disabled, and ``PYTHONPATH`` points at the copy.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

pytestmark = [
    pytest.mark.sabotage,
    pytest.mark.skipif(
        "MUTANT_UNDER_TEST" in os.environ,
        reason="mutmut runs plant their own defects; the sabotage copies would multiply its cost",
    ),
]


@dataclass(frozen=True)
class Defect:
    name: str
    path: str
    before: str
    after: str
    guards: tuple[str, ...]


_RESALE_TESTS = ("tests/unit/test_resale.py", "tests/property/test_resale_properties.py")
_PURCHASE_TESTS = (
    "tests/unit/test_purchase_policy.py",
    "tests/property/test_purchase_policy_properties.py",
)
_PRICE_MARK_TESTS = (
    "tests/integration/test_price_mark.py",
    "tests/property/test_price_mark_properties.py",
)
_COUPON_TESTS = ("tests/unit/test_coupon.py", "tests/property/test_coupon_properties.py")
_SUBSCRIBER_WATCH_TESTS = (
    "tests/unit/test_subscriber_watch.py",
    "tests/unit/test_subscriber_watch_service.py",
    "tests/integration/test_subscriber_watch_store.py",
    "tests/property/test_subscriber_watch_properties.py",
)
_PILOT_TESTS = (
    "tests/unit/test_pilot_chat.py",
    "tests/property/test_pilot_chat_properties.py",
    "tests/integration/test_watch_chat_intake.py",
    "tests/integration/test_telegram_watch_chat.py",
)
_EVIDENCE_CHAT_TESTS = ("tests/integration/test_evidence_watch_chat.py",)
_PROVENANCE_TESTS = ("tests/unit/test_source_provenance.py",)
_SHOPEE_LINK_TESTS = (
    "tests/unit/test_shopee_affiliator.py",
    "tests/property/test_shopee_affiliator_properties.py",
    "tests/integration/test_affiliators.py",
)
_PREVIEW_TESTS = ("tests/integration/test_clean_preview_url.py",)
_OUTBOX_TESTS = (
    "tests/integration/test_offer_outbox.py",
    "tests/unit/test_formatter.py",
    "tests/property/test_offer_outbox_properties.py",
)
_WATCH_TEMPLATE_TESTS = (
    "tests/unit/test_watch_template.py",
    "tests/integration/test_watch_templates.py",
    "tests/property/test_watch_template_properties.py",
)
_WATCH_CHAT_TESTS = (
    "tests/unit/test_watch_chat.py",
    "tests/property/test_watch_chat_properties.py",
)
_SCORE_TESTS = ("tests/unit/test_offer_score.py",)
_MONEY_TESTS = ("tests/unit/test_money.py", "tests/property/test_money_properties.py")
_PRODUCT_KEY_TESTS = (
    "tests/unit/test_product_key.py",
    "tests/property/test_product_key_properties.py",
)

CATALOG = [
    Defect(
        "a bonus is taken for the second product of a combo",
        "src/uirasu/domain/niche.py",
        "or not _MARKER_WORDS.isdisjoint(words)",
        "or False",
        ("tests/unit/test_niche_classifier.py",),
    ),
    Defect(
        "a title side starting with anything counts as a main product",
        "src/uirasu/domain/niche.py",
        "if len(head) == len(phrase) and all(map(_word_matches, head, phrase)):",
        "if _contains(words, frozenset(words), phrase):",
        ("tests/unit/test_niche_classifier.py",),
    ),
    Defect(
        "a combo reaches only one of its two niche channels",
        "src/uirasu/app/engine.py",
        "                also=decision.also,\n",
        "",
        ("tests/integration/test_engine.py",),
    ),
    Defect(
        "one channel under two ids receives a combo twice",
        "src/uirasu/domain/routing.py",
        "continue  # one channel under two ids never gets the combo twice",
        "pass",
        ("tests/unit/test_routing.py",),
    ),
    Defect(
        "a compatible device competes with the main product",
        "src/uirasu/domain/primary_product.py",
        'head = _CONTEXT.split(_LEADING_BONUS.sub("", title), maxsplit=1)[0]',
        "head = title",
        ("tests/unit/test_primary_product.py",),
    ),
    Defect(
        "a leading bonus is taken for the product that is bought",
        "src/uirasu/domain/primary_product.py",
        '_LEADING_BONUS.sub("", title)',
        "title",
        ("tests/unit/test_primary_product.py",),
    ),
    Defect(
        "a gift card loses its face value and shares price history with other values",
        "src/uirasu/domain/product_key.py",
        "    if not _GIFT_CARD_RE.search(text):\n        return None\n",
        "    return None\n",
        _PRODUCT_KEY_TESTS,
    ),
    Defect(
        "a missing Offer Score criterion counts as zero instead of being left out",
        "src/uirasu/domain/offer_score.py",
        "    share = sum((rules.weights.of(c) for c in known), _ZERO)",
        "    share = MAX_POINTS",
        _SCORE_TESTS,
    ),
    Defect(
        "an unreported seller penalizes the Offer Score",
        "src/uirasu/domain/offer_score.py",
        "    seller: Decimal | None = None\n",
        "    seller: Decimal | None = _ZERO\n",
        _SCORE_TESTS,
    ),
    Defect(
        "the discount scale is not capped at 100",
        "src/uirasu/domain/offer_score.py",
        "    if value >= full_at:\n        return MAX_POINTS\n",
        "",
        _SCORE_TESTS,
    ),
    Defect(
        "a price above the usual price lowers the Offer Score below zero",
        "src/uirasu/domain/offer_score.py",
        "    if value <= 0:\n        return _ZERO\n",
        "",
        _SCORE_TESTS,
    ),
    Defect(
        "a stale offer still opens the cart",
        "src/uirasu/domain/shopper_action.py",
        "    stale = now - offer.observed_at > STALE_AFTER",
        "    stale = False",
        ("tests/unit/test_shopper_action.py",),
    ),
    Defect(
        "an alert link differs from its shopper action",
        "src/uirasu/ports/publisher.py",
        "            if self.link != self.action.url:",
        "            if False:",
        ("tests/unit/test_shopper_action.py",),
    ),
    Defect(
        "a stale offer is not warned",
        "src/uirasu/formatting/formatter.py",
        "        if action is not None and action.is_stale:",
        "        if False:",
        ("tests/unit/test_formatter.py",),
    ),
    Defect(
        "the same coupon is published again inside its validity",
        "src/uirasu/app/engine.py",
        "        live = self.coupons.find_live(coupon.store, coupon.code, event.posted_at)",
        "        live = None",
        ("tests/integration/test_engine_coupons.py",),
    ),
    Defect(
        "an expired coupon is never ended by the clock",
        "src/uirasu/app/engine.py",
        "        expired = self.coupons.expired(now)",
        "        expired = ()",
        ("tests/integration/test_engine_coupons.py",),
    ),
    Defect(
        "two sources publish the same coupon at the same time",
        "src/uirasu/app/engine.py",
        "        return self._coupon_locks.setdefault((coupon.store, coupon.code), asyncio.Lock())",
        "        return asyncio.Lock()",
        ("tests/integration/test_engine_coupons.py",),
    ),
    Defect(
        "a coupon is marked ended before its edit is sent, so a failed edit is never retried",
        "src/uirasu/app/engine.py",
        "                    await self._edit_ended_coupon(where, current)\n"
        "                    self.coupons.end(current.id, self.clock())",
        "                    self.coupons.end(current.id, self.clock())\n"
        "                    await self._edit_ended_coupon(where, current)",
        ("tests/integration/test_engine_coupons.py",),
    ),
    Defect(
        "a bare 'acabou' ends the last live sibling of an already ended code",
        "src/uirasu/app/engine.py",
        "            if not said and len(brought) == 1:",
        "            if not said and len(live) == 1:",
        ("tests/integration/test_engine_coupons.py",),
    ),
    Defect(
        "one coupon whose edit keeps failing holds back every other expired coupon",
        "src/uirasu/app/engine.py",
        "                failure = failure or error",
        "                raise",
        ("tests/integration/test_engine_coupons.py",),
    ),
    Defect(
        "a coupon of an unrecognized store (a raffle, a group invitation) is published",
        "src/uirasu/domain/coupon.py",
        "    if store is None:\n        return ()",
        '    if store is None:\n        store = "shopee"',
        _COUPON_TESTS,
    ),
    Defect(
        "a coupon without a discount is accepted",
        "src/uirasu/domain/coupon.py",
        '    discount = _discount(found.group("disc"))\n'
        "    if discount is None:\n        return None",
        '    discount = _discount(found.group("disc"))',
        _COUPON_TESTS,
    ),
    Defect(
        "a store name becomes a coupon code",
        "src/uirasu/domain/coupon.py",
        "    return [c for c in codes if c not in _CODE_STOPWORDS]",
        "    return codes",
        _COUPON_TESTS,
    ),
    Defect(
        "a piece of a link becomes a coupon code",
        "src/uirasu/domain/coupon.py",
        '_CODE = r"(?=[A-Z0-9]*[A-Z])[A-Z0-9]{4,30}"',
        '_CODE = r"(?=[A-Z0-9/]*[A-Z])[A-Z0-9/]{4,30}"',
        _COUPON_TESTS,
    ),
    Defect(
        "purchase policy forgets what was already bought today",
        "src/uirasu/domain/purchase_policy.py",
        "PurchaseRule.CAP_PER_DAY, day + cost <= self.max_per_day",
        "PurchaseRule.CAP_PER_DAY, cost <= self.max_per_day",
        _PURCHASE_TESTS,
    ),
    Defect(
        "purchase policy forgets what was already bought this month",
        "src/uirasu/domain/purchase_policy.py",
        "PurchaseRule.CAP_PER_MONTH, month + cost <= self.max_per_month",
        "PurchaseRule.CAP_PER_MONTH, cost <= self.max_per_month",
        _PURCHASE_TESTS,
    ),
    Defect(
        "purchase policy refuses a cost equal to the cap",
        "src/uirasu/domain/purchase_policy.py",
        "cost <= self.max_per_purchase)",
        "cost < self.max_per_purchase)",
        _PURCHASE_TESTS,
    ),
    Defect(
        "purchase policy ignores the available capital",
        "src/uirasu/domain/purchase_policy.py",
        "cost <= state.available_capital",
        "cost <= self.max_per_purchase",
        _PURCHASE_TESTS,
    ),
    Defect(
        "purchase policy buys a possible price bug",
        "src/uirasu/domain/purchase_policy.py",
        "if classification.is_possible_price_bug:",
        "if False:",
        _PURCHASE_TESTS,
    ),
    Defect(
        "purchase policy accepts a seller that is only not caution",
        "src/uirasu/domain/purchase_policy.py",
        "opportunity.seller.level is not ReliabilityLevel.VERIFIED",
        "opportunity.seller.level is ReliabilityLevel.CAUTION",
        _PURCHASE_TESTS,
    ),
    Defect(
        "purchase policy misses the same product in another store",
        "src/uirasu/domain/purchase_policy.py",
        "keys = item.product_keys | {opportunity.offer.product_key}",
        "keys = {opportunity.offer.product_key}",
        _PURCHASE_TESTS,
    ),
    Defect(
        "purchase policy trusts a margin computed for an older price",
        "src/uirasu/domain/purchase_policy.py",
        "margin = net_margin(opportunity.item, cost)",
        "margin = opportunity.margin",
        _PURCHASE_TESTS,
    ),
    Defect(
        "purchase policy forgets an item bought through a title alias",
        "src/uirasu/domain/purchase_policy.py",
        "(p.item_id == item.id or p.product_key in keys)",
        "p.product_key in keys",
        _PURCHASE_TESTS,
    ),
    Defect(
        "purchase policy measures the repeat window on the wall clock",
        "src/uirasu/domain/purchase_policy.py",
        "instant - p.at.astimezone(UTC) < self.repeat_window",
        "now - p.at < self.repeat_window",
        _PURCHASE_TESTS,
    ),
    Defect(
        "purchase policy counts the day in the zone of the clock",
        "src/uirasu/domain/purchase_policy.py",
        "today = now.astimezone(self.timezone).date()",
        "today = now.date()",
        _PURCHASE_TESTS,
    ),
    Defect(
        "shadow purchase policy waives seller for sources outside promotion groups",
        "src/uirasu/domain/purchase_policy.py",
        "if opportunity.offer.source not in promotion_group_sources:\n            return decision",
        "if False:\n            return decision",
        _PURCHASE_TESTS,
    ),
    Defect(
        "shadow purchase policy waives a rule other than seller",
        "src/uirasu/domain/purchase_policy.py",
        "rule for rule in decision.failed_rules if rule != PurchaseRule.SELLER",
        "rule for rule in decision.failed_rules if rule not in "
        "(PurchaseRule.SELLER, PurchaseRule.PRICE_BUG)",
        _PURCHASE_TESTS,
    ),
    Defect(
        "shadow purchase policy accepts malformed source ids without raising",
        "src/uirasu/domain/purchase_policy.py",
        "isinstance(source, str) and source and source == source.strip()",
        "True",
        _PURCHASE_TESTS,
    ),
    Defect(
        "net margin computes fees in float",
        "src/uirasu/domain/resale.py",
        "self.expected_resale_price.amount * self.marketplace_fee_percent / _HUNDRED",
        "Decimal(float(self.expected_resale_price.amount)"
        " * float(self.marketplace_fee_percent) / 100)",
        _RESALE_TESTS,
    ),
    Defect(
        "net margin drops the marketplace fees",
        "src/uirasu/domain/resale.py",
        "amount = item.expected_resale_price - purchase_price - item.shipping_cost - fees",
        "amount = item.expected_resale_price - purchase_price - item.shipping_cost",
        _RESALE_TESTS,
    ),
    Defect(
        "net margin drops the fixed fee",
        "src/uirasu/domain/resale.py",
        "Money(percent_part + self.marketplace_fee_fixed.amount, self.market.currency)",
        "Money(percent_part, self.market.currency)",
        _RESALE_TESTS,
    ),
    Defect(
        "net margin drops the shipping cost",
        "src/uirasu/domain/resale.py",
        "amount = item.expected_resale_price - purchase_price - item.shipping_cost - fees",
        "amount = item.expected_resale_price - purchase_price - fees",
        _RESALE_TESTS,
    ),
    Defect(
        "money adds and subtracts across currencies",
        "src/uirasu/domain/money.py",
        "        if self.currency != other.currency:\n            raise CurrencyMismatchError(\n"
        '                f"Cannot operate across mismatched currencies:',
        "        if False:\n            raise CurrencyMismatchError(\n"
        '                f"Cannot operate across mismatched currencies:',
        _MONEY_TESTS,
    ),
    Defect(
        "a possible price bug enters the price baseline",
        "src/uirasu/domain/classification.py",
        "return self.is_possible_price_bug",
        "return False",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "net margin percentage measured against the resale value",
        "src/uirasu/domain/resale.py",
        "return self.amount.amount * _HUNDRED / self.purchase_price.amount",
        "return self.amount.amount * _HUNDRED / (self.purchase_price.amount + self.amount.amount)",
        _RESALE_TESTS,
    ),
    Defect(
        "the minimum net margin amount is ignored",
        "src/uirasu/domain/resale.py",
        "if item.min_net_margin is not None and self.amount < item.min_net_margin:",
        "if False:",
        _RESALE_TESTS,
    ),
    Defect(
        "the minimum net margin percentage is ignored",
        "src/uirasu/domain/resale.py",
        "if gained < needed:",
        "if False:",
        _RESALE_TESTS,
    ),
    Defect(
        "a caution seller triggers automatic resale alerts",
        "src/uirasu/domain/seller.py",
        "return self.level is not ReliabilityLevel.CAUTION",
        "return True",
        ("tests/unit/test_seller_reliability.py",),
    ),
    Defect(
        "a resale opportunity alerts whatever the seller",
        "src/uirasu/domain/resale.py",
        "return self.seller.allows_automatic_resale_alert",
        "return True",
        _RESALE_TESTS,
    ),
    Defect(
        "missing seller data is treated as caution",
        "src/uirasu/domain/seller.py",
        'ReliabilityLevel.UNREPORTED, f"the source gave no seller data;',
        'ReliabilityLevel.CAUTION, f"the source gave no seller data;',
        ("tests/unit/test_seller_reliability.py",),
    ),
    Defect(
        "an extreme discount never flags a price bug",
        "src/uirasu/domain/classification.py",
        "if drop * 100 < Fraction(rules.extreme_discount_percent) * Fraction(usual):",
        "if True:",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "a discount exactly at the threshold is not a price bug",
        "src/uirasu/domain/classification.py",
        "if drop * 100 < Fraction(rules.extreme_discount_percent) * Fraction(usual):",
        "if drop * 100 <= Fraction(rules.extreme_discount_percent) * Fraction(usual):",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "pricing-error text signals are ignored",
        "src/uirasu/domain/classification.py",
        "signal = rules.signal_in(text) if text else None",
        "signal = None",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "per-store price bug ceilings are ignored",
        "src/uirasu/domain/classification.py",
        "ceiling = rules.ceiling_for(retailer)",
        "ceiling = None",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "the store ceiling trusts the store the Source names, not the one of the link",
        "src/uirasu/domain/classification.py",
        "retailer = offer.url.retailer if offer.url is not None else None",
        "retailer = offer.store",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "a link of no recognized retailer falls back to the store the Source names",
        "src/uirasu/domain/classification.py",
        "retailer = offer.url.retailer if offer.url is not None else None",
        "retailer = (offer.url.retailer if offer.url is not None else None) or offer.store",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "a price exactly at the store ceiling is not flagged as a price bug",
        "src/uirasu/domain/classification.py",
        "if ceiling is not None and price <= ceiling:",
        "if ceiling is not None and price < ceiling:",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "the ceiling of one store applies to every store",
        "src/uirasu/domain/classification.py",
        "for store_id, c in self.store_max_price if store_id == retailer",
        "for store_id, c in self.store_max_price if retailer",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "an accessory is a price bug because an expensive type is anywhere in its name",
        "src/uirasu/domain/classification.py",
        "if words[: len(phrase)] == phrase",
        "if _contains(words, phrase)",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "any kit is a price bug: only the first word of the type is compared",
        "src/uirasu/domain/classification.py",
        "if words[: len(phrase)] == phrase",
        "if words[:1] == phrase[:1]",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "a longer word that starts like an expensive type counts as the type",
        "src/uirasu/domain/classification.py",
        "if words[: len(phrase)] == phrase",
        "if ' '.join(words).startswith(' '.join(phrase))",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "a cheap accessory at the store ceiling is a price bug: the type is not required",
        "src/uirasu/domain/classification.py",
        "if product_type is not None:",
        "if True:",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "a store ceiling without product types loads and does nothing",
        "src/uirasu/domain/classification.py",
        "if ceilings and not type_words:",
        "if False:",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "the price mark changes the kind, so an Offer may lose a channel",
        "src/uirasu/domain/classification.py",
        "kind=OfferKind.POSSIBLE_PRICE_BUG if reasons else OfferKind.PROMOTION,",
        "kind=OfferKind.POSSIBLE_PRICE_BUG if reasons or marks else OfferKind.PROMOTION,",
        _PRICE_MARK_TESTS,
    ),
    Defect(
        "a price mark gives no warning and enters the baseline",
        "src/uirasu/domain/classification.py",
        "is OfferKind.POSSIBLE_PRICE_BUG or self.marked_by_price",
        "is OfferKind.POSSIBLE_PRICE_BUG",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "a price is compared without the word of its Source",
        "src/uirasu/domain/classification.py",
        "comparable = offer.price_comparable and ",
        "comparable = ",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "a title is compared as if it named one product",
        "src/uirasu/domain/classification.py",
        "offer.price_comparable and offer.product_key.kind is ProductKeyKind.NATIVE",
        "offer.price_comparable",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "the same code at another store counts as the same product",
        "src/uirasu/domain/anomaly.py",
        "if o.product_key == offer.product_key",
        'if o.product_key.value.split(":")[-1] == offer.product_key.value.split(":")[-1]',
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "the usual price reads prices older than its window",
        "src/uirasu/domain/classification.py",
        "(o for o in history if o.observed_at >= since)",
        "history",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "the first instant of the usual price window is left out",
        "src/uirasu/domain/classification.py",
        "if o.observed_at >= since",
        "if o.observed_at > since",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "the price of the Offer itself is part of its usual price",
        "src/uirasu/domain/anomaly.py",
        "and o.observed_at < offer.observed_at",
        "and o.observed_at <= offer.observed_at",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "the usual price decides on less history than configured",
        "src/uirasu/domain/classification.py",
        "if len(prices) < self.min_samples:",
        "if not prices:",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "the usual price needs one price more than configured",
        "src/uirasu/domain/classification.py",
        "if len(prices) < self.min_samples:",
        "if len(prices) <= self.min_samples:",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "an unstable history still gives a usual price",
        "src/uirasu/domain/classification.py",
        "if Fraction(max(prices)) > Fraction(self.max_spread) * Fraction(min(prices)):",
        "if False:",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "a spread exactly at the limit is refused",
        "src/uirasu/domain/classification.py",
        "if Fraction(max(prices)) > Fraction(",
        "if Fraction(max(prices)) >= Fraction(",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "any drop below the usual price is taken for a mistake",
        "src/uirasu/domain/classification.py",
        "if drop * 100 < Fraction(rules.extreme_discount_percent) * Fraction(usual):",
        "if drop <= 0:",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "the usual price is never read from the history",
        "src/uirasu/app/engine.py",
        "reference=reference, history=shared)",
        "reference=reference)",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "only the shortest window is read, so a longer rule sees less history",
        "src/uirasu/app/engine.py",
        "longest = max(w for w",
        "longest = min(w for w",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "each rule reads the window of the longest one",
        "src/uirasu/app/engine.py",
        "return tuple(o for o in shared if o.observed_at >= since)",
        "return tuple(shared)",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "a post with the word bug waits for the history of the radar",
        "src/uirasu/app/engine.py",
        "radar = reference is None and promotion",
        "radar = reference is None",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "a post with the word bug is compared with its usual price",
        "src/uirasu/app/engine.py",
        "elif promotion and (not sent or marked is None):",
        "elif not sent or marked is None:",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "a failed read that only the warning needs stops the post",
        "src/uirasu/app/engine.py",
        "except Exception as error:  # any adapter",
        "except ZeroDivisionError as error:  # any adapter",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "a failed read for the warning hides the failure from the radar and the price drop",
        "src/uirasu/app/engine.py",
        "            return self._read_history(offer, twins, longest)\n        return None",
        "            return self._read_history(offer, twins, longest)\n        return ()",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "the log of a failed read names the product",
        "src/uirasu/app/engine.py",
        '_log.warning(otherwise, extra={"error": type(error).__name__})',
        '_log.warning(otherwise, extra={"error": str(error)})',
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "an edit or a comment compares the price again",
        "src/uirasu/app/engine.py",
        "elif promotion and (not sent or marked is None):",
        "elif promotion:",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "a replay forgets the messages the post already has",
        "src/uirasu/app/engine.py",
        "decision = self._decide(offer, seller_info, finishing)",
        "decision = self._decide(offer, seller_info)",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "a comment forgets the messages the post already has",
        "src/uirasu/app/engine.py",
        "stored.seller, len(stored.publications))\n",
        "stored.seller)\n",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "an edit forgets the messages the post already has",
        "src/uirasu/app/engine.py",
        "stored.offer, stored.seller, len(stored.publications), editing=True",
        "stored.offer, stored.seller, editing=True",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "the stored mark gives no warning",
        "src/uirasu/app/engine.py",
        "classification = replace(classification, marked_by_price=True)",
        "pass",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "an edit that cannot read the mark takes the warning away",
        "src/uirasu/app/engine.py",
        "        if editing:\n            return self.price_history.is_excluded(seen)\n",
        "",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "a post or a comment stops when the mark cannot be read",
        "src/uirasu/app/engine.py",
        "        if editing:\n            return",
        "        if True:\n            return",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "a next channel is not compared again when the mark cannot be read",
        "src/uirasu/app/engine.py",
        "(not sent or marked is None)",
        "not sent",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "a mark found in a comment stays out of the history",
        "src/uirasu/app/engine.py",
        "decision = self._store_mark(stored.offer, decision)",
        "pass",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "a mark found later leaves the price of the post in the baseline",
        "src/uirasu/app/engine.py",
        "record(seen):\n                self.price_history.exclude(seen)",
        "record(seen):\n                pass",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "the marked price of a twin stays a clean sample",
        "src/uirasu/app/engine.py",
        "                self.price_history.exclude(_price_observation(twin.offer))\n",
        "                pass\n",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "a marked post with a twin keeps no mark of its own",
        "src/uirasu/app/engine.py",
        "if not self.price_history.record(seen):",
        "if True:",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "the price of a twin leaves the baseline before the mark of the post is stored",
        "src/uirasu/app/engine.py",
        "        stored = False\n",
        "        stored = False\n        for twin in decision.twins:\n"
        "            self.price_history.exclude(_price_observation(twin.offer))\n",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "a twin whose price cannot leave the baseline takes the warning away",
        "src/uirasu/app/engine.py",
        "            stored = True\n",
        "            for twin in decision.twins:\n"
        "                self.price_history.exclude(_price_observation(twin.offer))\n"
        "            stored = True\n",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "another price that the Source of a twin sent in the same second leaves the baseline",
        "src/uirasu/app/engine.py",
        "            for twin in decision.twins:\n"
        "                self.price_history.exclude(_price_observation(twin.offer))\n",
        "            for o in self.price_history.clean_observations(offer.product_key, "
        "offer.price.currency):\n                if self._is_twin(o, decision.twins):\n"
        "                    self.price_history.exclude(o)\n",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "a price that the database refuses is lost in silence",
        "src/uirasu/app/engine.py",
        "            if self.price_history.record(_price_observation(offer, exclude=excluded)):\n",
        '            with _only_for_the_warning("lost"):\n'
        "                self.price_history.record(_price_observation(offer, exclude=excluded))\n",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "a twin leaves the baseline with no price mark",
        "src/uirasu/app/engine.py",
        "if self.price_history is None or not decision.classification.marked_by_price:",
        "if self.price_history is None:",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "a mark that cannot be stored is given and lost at the next edit",
        "src/uirasu/app/engine.py",
        "return replace(decision, classification=decision.unstored)",
        "return decision",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "a mark that cannot be stored drops the one of the store ceiling",
        "src/uirasu/app/engine.py",
        "        unstored = classification\n",
        "        unstored = replace(classification, marked_by_price=False)\n",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "excluding a price twice counts as a change",
        "src/uirasu/adapters/sqlite_repository.py",
        '            "AND currency = ? AND exclude_from_baseline = 0",\n',
        '            "AND currency = ?",\n',
        ("tests/integration/test_sqlite_repository.py",),
    ),
    Defect(
        "excluding a price reaches the same price of another time",
        "src/uirasu/adapters/sqlite_repository.py",
        'AND observed_at = ? AND amount_key = ? "\n            "AND currency = ? AND',
        'AND observed_at <= ? AND amount_key = ? "\n            "AND currency = ? AND',
        ("tests/integration/test_sqlite_repository.py",),
    ),
    Defect(
        "a price that is only stored counts as marked",
        "src/uirasu/adapters/sqlite_repository.py",
        "return row is not None and bool(row[0])",
        "return row is not None",
        ("tests/integration/test_sqlite_repository.py",),
    ),
    Defect(
        "the reference price history never excludes",
        "src/uirasu/adapters/memory_price_history.py",
        "stored[place] = replace(stored[place], exclude_from_baseline=True)",
        "pass",
        ("tests/contract/test_price_history_port.py",),
    ),
    Defect(
        "the drop is rounded before it is compared with the threshold",
        "src/uirasu/domain/classification.py",
        "drop = Fraction(usual) - Fraction(price)",
        "drop = Fraction(usual - price)",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "a marked price is never looked at by the resale radar",
        "src/uirasu/app/engine.py",
        "        if radar:\n",
        "        if radar and not classification.marked_by_price:\n",
        _PRICE_MARK_TESTS,
    ),
    Defect(
        "a price mark alone is a Great Deal",
        "src/uirasu/domain/great_deal.py",
        "if classification.kind is OfferKind.POSSIBLE_PRICE_BUG:",
        "if classification.is_possible_price_bug:",
        _PRICE_MARK_TESTS,
    ),
    Defect(
        "purchase policy buys at a price that only has the mark",
        "src/uirasu/domain/purchase_policy.py",
        "if classification.is_possible_price_bug:",
        'if classification.kind.value == "possible_price_bug":',
        _PURCHASE_TESTS,
    ),
    Defect(
        "every price a Source sends is taken for comparable",
        "src/uirasu/domain/offer.py",
        "price_comparable=raw.price_comparable,",
        "price_comparable=True,",
        ("tests/unit/test_offer.py",),
    ),
    Defect(
        "a restart forgets that a price is comparable",
        "src/uirasu/adapters/sqlite_repository.py",
        '            "price_comparable": offer.price_comparable,\n',
        "",
        ("tests/contract/test_personal_only_contract.py",),
    ),
    Defect(
        "a record from before the field is taken for comparable",
        "src/uirasu/adapters/sqlite_repository.py",
        'data.get("price_comparable", False)',
        'data.get("price_comparable", True)',
        ("tests/contract/test_personal_only_contract.py",),
    ),
    Defect(
        "the mark of the Source is lost",
        "src/uirasu/domain/offer.py",
        "price_item_unknown=raw.price_item_unknown,",
        "price_item_unknown=False,",
        ("tests/unit/test_offer.py",),
    ),
    Defect(
        "a field added in the middle moves the barcode a Source gives by position",
        "src/uirasu/domain/offer.py",
        "    # GS1 barcode (EAN/UPC/GTIN)",
        "    a_new_mark: bool = False\n    # GS1 barcode (EAN/UPC/GTIN)",
        ("tests/unit/test_offer.py",),
    ),
    Defect(
        "the personal alert does not say that the price may be of another item",
        "src/uirasu/app/subscriber_delivery.py",
        "warnings = (*engine.formatter.price_item_warnings(offer), *base.warnings)",
        "warnings = base.warnings",
        ("tests/integration/test_price_item_unknown.py",),
    ),
    Defect(
        "the personal alert loses the other warnings",
        "src/uirasu/app/subscriber_delivery.py",
        "warnings = (*engine.formatter.price_item_warnings(offer), *base.warnings)",
        "warnings = engine.formatter.price_item_warnings(offer)",
        ("tests/integration/test_price_item_unknown.py",),
    ),
    Defect(
        "a list alerts nobody",
        "src/uirasu/app/subscriber_delivery.py",
        "if offer.personal_only or not self._open():",
        "if offer.personal_only or offer.price_item_unknown or not self._open():",
        ("tests/integration/test_price_item_unknown.py",),
    ),
    Defect(
        "the public channels say it too",
        "src/uirasu/formatting/formatter.py",
        "        if action is not None and action.is_stale:\n",
        "        warnings += self.price_item_warnings(offer)\n"
        "        if action is not None and action.is_stale:\n",
        ("tests/integration/test_price_item_unknown.py",),
    ),
    Defect(
        "a recognized item gets the warning too",
        "src/uirasu/formatting/formatter.py",
        "if not offer.price_item_unknown:",
        "if False:",
        ("tests/integration/test_price_item_unknown.py",),
    ),
    Defect(
        "the warning has another wording",
        "src/uirasu/formatting/texts_pt_br.py",
        "Post com vários produtos: confira o preço deste",
        "Post com vários produtos: confira o preço",
        ("tests/integration/test_price_item_unknown.py",),
    ),
    Defect(
        "a restart forgets that the item is unknown",
        "src/uirasu/adapters/sqlite_repository.py",
        '            "price_item_unknown": offer.price_item_unknown,\n',
        "",
        ("tests/contract/test_personal_only_contract.py",),
    ),
    Defect(
        "a record from before the field gets the warning",
        "src/uirasu/adapters/sqlite_repository.py",
        'data.get("price_item_unknown", False)',
        'data.get("price_item_unknown", True)',
        ("tests/contract/test_personal_only_contract.py",),
    ),
    Defect(
        "the history section loads and does nothing",
        "src/uirasu/config/loader.py",
        "history=None if h is None else PriceHistoryRules(**h.model_dump()),",
        "history=None,",
        ("tests/unit/test_classification.py",),
    ),
    Defect(
        "a personal destination passes through the affiliator (self-referral)",
        "src/uirasu/domain/routing.py",
        "        if affiliate_link is not None:\n            raise SelfReferralError(",
        "        if False:\n            raise SelfReferralError(",
        ("tests/unit/test_routing.py",),
    ),
    Defect(
        "publishable_link calls the Affiliator for a personal destination",
        "src/uirasu/ports/affiliator.py",
        "if affiliator is None or destination.is_personal:",
        "if affiliator is None:",
        ("tests/contract/test_ports.py",),
    ),
    Defect(
        "a replayed post is stored again",
        "src/uirasu/adapters/memory_offer_repository.py",
        "        if key in self._posts:\n            return False\n",
        "",
        ("tests/contract/test_ports.py",),
    ),
    Defect(
        "a source that did not opt in reaches public channels",
        "src/uirasu/domain/routing.py",
        "if not (destination.is_personal or republish):",
        "if False:",
        ("tests/unit/test_routing.py",),
    ),
    Defect(
        "a Shopee great deal also reaches its niche channel (two channels, same audience)",
        "src/uirasu/domain/routing.py",
        "if self.is_single_channel(store):",
        "if False:",
        ("tests/unit/test_routing.py",),
    ),
    Defect(
        "the community signal adds the general channel to a Shopee offer already in its niche",
        "src/uirasu/app/engine.py",
        "if in_a_channel and not destination.is_personal:",
        "if False:",
        ("tests/integration/test_engine.py",),
    ),
    Defect(
        "the general channel receives every offer, not only great deals",
        "src/uirasu/domain/routing.py",
        "and (kind is AlertKind.PERK or great_deal or not self.great_deals_only)",
        "and True",
        ("tests/unit/test_routing.py",),
    ),
    Defect(
        "a Perk needs a Great Deal verdict",
        "src/uirasu/domain/routing.py",
        "and (kind is AlertKind.PERK or great_deal or not self.great_deals_only)",
        "and (great_deal or not self.great_deals_only)",
        ("tests/unit/test_perk_routing.py",),
    ),
    Defect(
        "a replayed Perk is published again",
        "src/uirasu/app/engine.py",
        "if key in self._perks_published:",
        "if False:",
        ("tests/unit/test_perk_routing.py",),
    ),
    Defect(
        "a Perk matching no rule is still a Perk",
        "src/uirasu/domain/classification.py",
        "                return kind\n    return None",
        "                return kind\n    return PerkKind.FREE_GAME",
        ("tests/unit/test_perk_routing.py",),
    ),
    Defect(
        "the community signal needs one comment more than configured",
        "src/uirasu/domain/great_deal.py",
        "if count >= self.community.min_purchase_comments:",
        "if count > self.community.min_purchase_comments:",
        ("tests/unit/test_great_deal.py",),
    ),
    Defect(
        "a price exactly at the drop threshold is not a Great Deal",
        "src/uirasu/domain/great_deal.py",
        "if percent < self.min_drop_percent:",
        "if percent <= self.min_drop_percent:",
        ("tests/unit/test_great_deal.py",),
    ),
    Defect(
        "the price drop decides on less history than configured",
        "src/uirasu/domain/great_deal.py",
        "if len(baseline) < self.min_samples:",
        "if len(baseline) < 1:",
        ("tests/unit/test_great_deal.py",),
    ),
    Defect(
        "a price bug enters the price-drop baseline",
        "src/uirasu/domain/anomaly.py",
        "        and not o.exclude_from_baseline\n"
        "        and o.observed_at < offer.observed_at\n    ]",
        "        and o.observed_at < offer.observed_at\n    ]",
        ("tests/unit/test_great_deal.py",),
    ),
    Defect(
        "the engine never reads the history for the price drop",
        "src/uirasu/app/engine.py",
        "            posted_at=event.posted_at,\n"
        "            history=self._drop_history(offer, decision),",
        "            posted_at=event.posted_at,\n            history=(),",
        ("tests/integration/test_engine.py",),
    ),
    Defect(
        "comments after the window still count",
        "src/uirasu/domain/great_deal.py",
        "if timedelta(0) <= elapsed <= window and self.is_purchase(comment.text):",
        "if self.is_purchase(comment.text):",
        ("tests/unit/test_great_deal.py",),
    ),
    Defect(
        "comments before the post count",
        "src/uirasu/domain/great_deal.py",
        "if timedelta(0) <= elapsed <= window and self.is_purchase(comment.text):",
        "if elapsed <= window and self.is_purchase(comment.text):",
        ("tests/unit/test_great_deal.py",),
    ),
    Defect(
        "a comment exactly at the end of the window does not count",
        "src/uirasu/domain/great_deal.py",
        "if timedelta(0) <= elapsed <= window and self.is_purchase(comment.text):",
        "if timedelta(0) <= elapsed < window and self.is_purchase(comment.text):",
        ("tests/unit/test_great_deal.py",),
    ),
    Defect(
        "the window starts at observation even when the post time is known",
        "src/uirasu/domain/great_deal.py",
        "start = offer.observed_at if posted_at is None else posted_at",
        "start = offer.observed_at",
        ("tests/unit/test_great_deal.py",),
    ),
    Defect(
        "a negated purchase ('nao comprei') counts",
        "src/uirasu/domain/great_deal.py",
        "start == 0 or words[start - 1] not in _NEGATIONS",
        "True",
        ("tests/unit/test_great_deal.py",),
    ),
    Defect(
        "an offer exactly at the target price is not a great deal",
        "src/uirasu/domain/great_deal.py",
        "and offer.price <= self.max_price",
        "and offer.price < self.max_price",
        ("tests/unit/test_great_deal.py",),
    ),
    Defect(
        "price bugs contaminate the anomaly median",
        "src/uirasu/domain/anomaly.py",
        "        and not o.exclude_from_baseline\n",
        "",
        ("tests/unit/test_anomaly.py", "tests/property/test_anomaly_properties.py"),
    ),
    Defect(
        "the detector does not abstain with little history",
        "src/uirasu/domain/anomaly.py",
        "if len(baseline) < rules.min_samples:",
        "if not baseline:",
        ("tests/unit/test_anomaly.py",),
    ),
    Defect(
        "a price seen at the same instant as the offer counts as history",
        "src/uirasu/domain/anomaly.py",
        "        and o.observed_at < offer.observed_at\n",
        "        and o.observed_at <= offer.observed_at\n",
        ("tests/unit/test_anomaly.py", "tests/property/test_anomaly_properties.py"),
    ),
    Defect(
        "currencies mix in the anomaly median",
        "src/uirasu/domain/anomaly.py",
        "        and o.price.currency == currency\n",
        "",
        ("tests/unit/test_anomaly.py",),
    ),
    Defect(
        "a caution seller triggers automatic anomaly alerts",
        "src/uirasu/domain/anomaly.py",
        "        return self.seller.allows_automatic_resale_alert",
        "        return True",
        ("tests/unit/test_anomaly.py",),
    ),
    Defect(
        "a curated product also takes the anomaly path",
        "src/uirasu/app/engine.py",
        "radar = reference is None and promotion",
        "radar = promotion",
        ("tests/integration/test_price_mark.py",),
    ),
    Defect(
        "a curated resale that is a price bug loses the cancellation warning",
        "src/uirasu/formatting/formatter.py",
        "        elif price_bug:",
        "        elif False:",
        ("tests/unit/test_formatter.py", "tests/integration/test_hybrid_radar.py"),
    ),
    Defect(
        "a possible price bug carries no risk warning",
        "src/uirasu/formatting/formatter.py",
        'warnings += [phrase(catalog, "price_bug_warning"), phrase(catalog, "physical_receipt")]',
        "warnings += []",
        ("tests/unit/test_formatter.py",),
    ),
    Defect(
        "a resale alert forgets the physical-receipt reminder",
        "src/uirasu/formatting/formatter.py",
        "        if resale is not None:\n"
        '            warnings.append(phrase(catalog, "physical_receipt"))\n',
        "        if resale is not None:\n",
        ("tests/unit/test_formatter.py",),
    ),
    Defect(
        "a price anomaly alert forgets the physical-receipt reminder",
        "src/uirasu/formatting/formatter.py",
        "        if anomaly is not None:\n"
        '            warnings.append(phrase(catalog, "physical_receipt"))\n',
        "        if anomaly is not None:\n",
        ("tests/unit/test_formatter.py",),
    ),
    Defect(
        "an unreported seller gets no reminder to check it",
        "src/uirasu/formatting/formatter.py",
        "level = ReliabilityLevel.UNREPORTED if seller is None else seller.level",
        "level = ReliabilityLevel.VERIFIED if seller is None else seller.level",
        ("tests/unit/test_formatter.py",),
    ),
    Defect(
        "comments received before a restart stop counting for the community signal",
        "src/uirasu/app/engine.py",
        "comments = (*stored.comments, *event.comments)",
        "comments = event.comments",
        ("tests/integration/test_restart.py",),
    ),
    Defect(
        "the seller is not stored with the post",
        "src/uirasu/adapters/sqlite_repository.py",
        "(source, post_id, _time(moment), _offer_json(offer), _seller_json(seller)),",
        "(source, post_id, _time(moment), _offer_json(offer), None),",
        ("tests/integration/test_restart.py", "tests/integration/test_sqlite_repository.py"),
    ),
    Defect(
        "a publication's alert is not stored",
        "src/uirasu/adapters/sqlite_repository.py",
        "if added and publication.alert is not None:",
        "if False:",
        ("tests/integration/test_restart.py", "tests/integration/test_sqlite_repository.py"),
    ),
    Defect(
        "a feed is parsed without the DTD check",
        "src/uirasu/sources/feed_parser.py",
        "    _check_no_dtd(body)\n",
        "",
        ("tests/unit/test_feed_parser.py",),
    ),
    Defect(
        "a feed title with several prices gives one of them",
        "src/uirasu/sources/rss_feed.py",
        "    if len(found) > 1:",
        "    if False:",
        ("tests/unit/test_feed_price.py", "tests/property/test_feed_price_properties.py"),
    ),
    Defect(
        "a discount amount or a unit price in a feed title is taken for the price",
        "src/uirasu/sources/rss_feed.py",
        "    if context is not None:",
        "    if False:",
        ("tests/unit/test_feed_price.py",),
    ),
    Defect(
        "an installment in a feed title is taken for the price",
        "src/uirasu/sources/rss_feed.py",
        "    if _GLUED_INSTALLMENT.search(title[:start]) or _mentions_installments(title):",
        "    if _GLUED_INSTALLMENT.search(title[:start]):",
        ("tests/unit/test_feed_price.py", "tests/property/test_feed_price_properties.py"),
    ),
    Defect(
        "an installment glued to the currency symbol is taken for the price",
        "src/uirasu/sources/rss_feed.py",
        "    if _GLUED_INSTALLMENT.search(title[:start]) or _mentions_installments(title):",
        "    if _mentions_installments(title):",
        ("tests/unit/test_feed_price.py",),
    ),
    Defect(
        "a replay after a restart records the price again with the new time",
        "src/uirasu/app/engine.py",
        "posted_at=stored.posted_at),\n                stored.offer,\n",
        "posted_at=stored.posted_at),\n                offer,\n",
        ("tests/integration/test_restart.py",),
    ),
    Defect(
        "a zero price in a feed title is published",
        "src/uirasu/sources/rss_feed.py",
        '    if not positive:\n        return TitlePrice(None, "zero price")',
        '    if False:\n        return TitlePrice(None, "zero price")',
        ("tests/unit/test_feed_price.py",),
    ),
    Defect(
        "affiliate redirect unwrap accepts a non-product destination",
        "src/uirasu/gateway/client.py",
        "if key.lower() == param and _is_store_product_link(value):",
        "if key.lower() == param:",
        ("tests/integration/test_egress_gateway.py",),
    ),
    Defect(
        "shopee affiliate landing /opaanlp/<shop>/<item> is not a product link",
        "src/uirasu/domain/url.py",
        "    landing = _SHOPEE_AFFILIATE_LANDING_RE.match(path)\n    if landing:",
        "    landing = None\n    if landing:",
        ("tests/unit/test_url.py", "tests/integration/test_egress_gateway.py"),
    ),
    Defect(
        "shopee affiliate landing keeps its affiliate query",
        "src/uirasu/domain/url.py",
        "        raw_query = []  # the landing's query",
        "        pass  # the landing's query",
        ("tests/unit/test_url.py", "tests/property/test_url_properties.py"),
    ),
    Defect(
        "shopee ad signature stays in the canonical url and makes the link too long",
        "src/uirasu/domain/url.py",
        '        "gads_t_sig",\n',
        "",
        ("tests/unit/test_url.py",),
    ),
    Defect(
        "a message deleted in its channel stops the engine",
        "src/uirasu/app/engine.py",
        "        except PublicationNotFoundError:\n",
        "        except ZeroDivisionError:\n",
        ("tests/test_deleted_message.py",),
    ),
    Defect(
        "a skipped edit of a deleted message counts as an edit",
        "src/uirasu/app/engine.py",
        ' {destination.id}"\n            )\n            return False\n        return True\n',
        ' {destination.id}"\n            )\n            return True\n        return True\n',
        ("tests/test_deleted_message.py",),
    ),
    Defect(
        "a link too long for a message stops the engine",
        "src/uirasu/app/engine.py",
        "        if link_fits(link):\n            return False",
        "        if True:\n            return False",
        ("tests/test_runner.py",),
    ),
    Defect(
        "netshoes affiliate query parameters leak into the canonical url",
        "src/uirasu/domain/url.py",
        '"netshoes": frozenset({"campaign", "a"}),',
        '"netshoes": frozenset(),',
        ("tests/unit/test_url.py",),
    ),
    Defect(
        "watch rule ignores excluded words",
        "src/uirasu/domain/watch.py",
        "return not any("
        "_contains_phrase(title_tokens, phrase) for phrase in self._excluded_phrases"
        ")",
        "return True",
        ("tests/unit/test_watch.py", "tests/property/test_watch_properties.py"),
    ),
    Defect(
        "watch rule ignores max_price cap",
        "src/uirasu/domain/watch.py",
        "        if self.max_price is not None and (\n"
        "            offer.price.currency != self.max_price.currency"
        " or offer.price > self.max_price\n"
        "        ):\n"
        "            return False",
        "        if False:\n            return False",
        ("tests/unit/test_watch.py", "tests/property/test_watch_properties.py"),
    ),
    Defect(
        "watch alert reaches third_party destination from non-republishable source",
        "src/uirasu/app/engine.py",
        "                if not (destination.is_personal or republish):\n"
        "                    continue",
        "                if False:\n                    continue",
        ("tests/integration/test_engine.py",),
    ),
    Defect(
        "personal sends monopolize ready delivery slots",
        "src/uirasu/app/delivery.py",
        "self._personal = not personal",
        "self._personal = True",
        ("tests/integration/test_delivery.py",),
    ),
    Defect(
        "a subscriber retry ignores a paused watch",
        "src/uirasu/app/subscriber_delivery.py",
        "if current != match.watch or current.owner != destination.id:",
        "if current.owner != destination.id:",
        ("tests/integration/test_delivery.py",),
    ),
    Defect(
        "a subscriber reads or changes another owner's watch",
        "src/uirasu/adapters/sqlite_subscriber_watches.py",
        'f"SELECT {_COLUMNS} FROM subscriber_watches WHERE id = ? AND owner_id = ?",',
        'f"SELECT {_COLUMNS} FROM subscriber_watches WHERE id = ? AND ? IS NOT NULL",',
        _SUBSCRIBER_WATCH_TESTS,
    ),
    Defect(
        "a subscriber lists every owner's watches",
        "src/uirasu/adapters/sqlite_subscriber_watches.py",
        'f"SELECT {_COLUMNS} FROM subscriber_watches WHERE owner_id = ? "',
        'f"SELECT {_COLUMNS} FROM subscriber_watches WHERE ? IS NOT NULL "',
        _SUBSCRIBER_WATCH_TESTS,
    ),
    Defect(
        "a stale subscriber watch edit overwrites a newer change",
        "src/uirasu/adapters/sqlite_subscriber_watches.py",
        "            if current.revision != expected_revision:\n"
        "                raise WatchRevisionConflictError("
        "watch_id, expected_revision, current.revision)\n"
        "            connection.execute(\n"
        '                "UPDATE subscriber_watches SET name = ?',
        '            connection.execute(\n                "UPDATE subscriber_watches SET name = ?',
        _SUBSCRIBER_WATCH_TESTS,
    ),
    Defect(
        "a repeated create request makes a second subscriber watch",
        "src/uirasu/adapters/sqlite_subscriber_watches.py",
        "            if replayed is not None:\n"
        "                return replayed\n"
        "            if family_limit is not None:",
        "            if family_limit is not None:",
        _SUBSCRIBER_WATCH_TESTS,
    ),
    Defect(
        "a free subscriber can add a fourth family",
        "src/uirasu/adapters/sqlite_subscriber_watches.py",
        "if count >= family_limit:",
        "if count > family_limit:",
        _SUBSCRIBER_WATCH_TESTS,
    ),
    Defect(
        "a paused subscriber watch still matches",
        "src/uirasu/domain/subscriber_watch.py",
        "        return self.is_active and (",
        "        return (",
        _SUBSCRIBER_WATCH_TESTS,
    ),
    Defect(
        "a subscriber watch names an editorial channel",
        "src/uirasu/domain/subscriber_watch.py",
        "        if targets:\n            raise WatchTargetError(",
        "        if False:\n            raise WatchTargetError(",
        _SUBSCRIBER_WATCH_TESTS,
    ),
    Defect(
        "a watch template accepts a field outside the allow-list",
        "src/uirasu/domain/watch_template.py",
        "        if name not in TEMPLATE_FIELDS:\n            raise TemplateError(",
        "        if False:\n            raise TemplateError(",
        _WATCH_TEMPLATE_TESTS,
    ),
    Defect(
        "a watch template names a recipient",
        "src/uirasu/domain/watch_template.py",
        "        if name in _TARGET_NAMES:\n            raise TemplateError(",
        "        if False:\n            raise TemplateError(",
        _WATCH_TEMPLATE_TESTS,
    ),
    Defect(
        "a watch template keeps control characters from an offer title",
        "src/uirasu/domain/watch_template.py",
        '    flat = "".join(" " if _is_control(char) or char == "\\n" else char for char in value)',
        "    flat = value",
        _WATCH_TEMPLATE_TESTS,
    ),
    Defect(
        "a template that renders nothing sends an empty alert line",
        "src/uirasu/formatting/formatter.py",
        "            if rendered:\n                return rendered",
        "            return rendered",
        _WATCH_TEMPLATE_TESTS,
    ),
    Defect(
        "a replaced or foreign watch chat summary can still be confirmed",
        "src/uirasu/app/watch_chat.py",
        "        if pending is None or pending.token != token:\n            return self._expired()",
        "        if pending is None:\n            return self._expired()",
        _WATCH_CHAT_TESTS,
    ),
    Defect(
        "a watch chat button from an older revision still acts",
        "src/uirasu/app/watch_chat.py",
        "        if watch is None or watch.revision != expected:",
        "        if watch is None:",
        _WATCH_CHAT_TESTS,
    ),
    Defect(
        "a repeated watch chat confirmation is not recognized",
        "src/uirasu/app/watch_chat.py",
        "            if token in done:",
        "            if False:",
        _WATCH_CHAT_TESTS,
    ),
    Defect(
        "a watch chat confirmation gets a new store request id each time",
        "src/uirasu/ports/watch_chat.py",
        '        return f"chat-{self.token}"',
        '        return f"chat-{id(self)}"',
        _WATCH_CHAT_TESTS,
    ),
    Defect(
        "a watch chat pause or resume omits the revision",
        "src/uirasu/app/watch_chat.py",
        "            watch = operation(owner, watch_id, expected_revision=expected)",
        "            watch = operation(owner, watch_id)",
        _WATCH_CHAT_TESTS,
    ),
    Defect(
        "a watch chat delete omits the revision",
        "src/uirasu/app/watch_chat.py",
        "        deleted = self.watches.delete(owner, watch_id, expected_revision=revision)",
        "        deleted = self.watches.delete(owner, watch_id)",
        _WATCH_CHAT_TESTS,
    ),
    Defect(
        "a suggested variant is added without the owner's tap",
        "src/uirasu/app/watch_chat.py",
        "            accepted = tuple(s for s in pending.suggestions if s.key in pending.accepted)",
        "            accepted = pending.suggestions",
        _WATCH_CHAT_TESTS,
    ),
    Defect(
        "any invite code lets a newcomer into the pilot",
        "src/uirasu/app/pilot_chat.py",
        "        return hmac.compare_digest(typed, self._digest)",
        "        return bool(typed)",
        _PILOT_TESTS,
    ),
    Defect(
        "/parar keeps the alerts coming",
        "src/uirasu/app/pilot_chat.py",
        "        self.registry.stop(found.owner, now=self.clock())",
        "        self.registry.get(found.owner)",
        _PILOT_TESTS,
    ),
    Defect(
        "a stopped or blocked subscriber still gets alerts",
        "src/uirasu/app/pilot_chat.py",
        "        if found is None or not found.active:\n            return None",
        "        if found is None:\n            return None",
        _PILOT_TESTS,
    ),
    Defect(
        "the pilot intake opens when the flag is missing",
        "src/uirasu/app/pilot_chat.py",
        "flags.is_enabled(FLAG_WATCH_CHAT, default=False)",
        "flags.is_enabled(FLAG_WATCH_CHAT, default=True)",
        _PILOT_TESTS,
    ),
    Defect(
        "the pilot intake stays open while PostHog fails",
        "src/uirasu/adapters/posthog_feature_flags.py",
        "        if flag in self.fail_closed and not self._fresh:",
        "        if flag in self.fail_closed and False:",
        ("tests/unit/test_feature_flags.py",),
    ),
    Defect(
        "a replayed Telegram update is handled twice",
        "src/uirasu/adapters/telegram_watch_chat.py",
        "        done = self._done.get(action.update_id)",
        "        done = None",
        _PILOT_TESTS,
    ),
    Defect(
        "a 403 on an alert never marks the subscriber blocked",
        "src/uirasu/app/subscriber_delivery.py",
        "                    self.address_book.blocked(destination.id, at=attempted[0])",
        "                    self.address_book.destination(destination.id)",
        _PILOT_TESTS,
    ),
    Defect(
        "every suggested variant is saved without a tap",
        "src/uirasu/app/evidence_watch_chat.py",
        "            i for i, s in enumerate(pending.suggestions, 1) if s.key in pending.accepted",
        "            i for i, s in enumerate(pending.suggestions, 1) if s.key",
        _EVIDENCE_CHAT_TESTS,
    ),
    Defect(
        "an older [Save] confirms a different variant selection",
        "src/uirasu/app/evidence_watch_chat.py",
        "            token=self.token_factory(),  # an older [Save] cannot confirm the new"
        " selection",
        "            token=pending.token,",
        _EVIDENCE_CHAT_TESTS,
    ),
    Defect(
        "a variant is saved on evidence older than a day",
        "src/uirasu/app/evidence_watch_chat.py",
        "summary is None or not timedelta() <= self._now() - summary.window_end < _FRESH",
        "summary is None",
        _EVIDENCE_CHAT_TESTS,
    ),
    Defect(
        "a shared first post votes for an upstream",
        "src/uirasu/provenance/__init__.py",
        "            if len(leaders) == 1:",
        "            if leaders:",
        _PROVENANCE_TESTS,
    ),
    Defect(
        "a tie between upstream votes still names an origin",
        "src/uirasu/provenance/__init__.py",
        "    if not top or (len(top) == 2 and top[0][1] == top[1][1]):",
        "    if not top:",
        _PROVENANCE_TESTS,
    ),
    Defect(
        "a replayed later post moves a source's first sighting",
        "src/uirasu/adapters/sqlite_repository.py",
        '"SELECT product_key, source, MIN(observed_at) FROM price_observations "',
        '"SELECT product_key, source, MAX(observed_at) FROM price_observations "',
        _PROVENANCE_TESTS,
    ),
    Defect(
        "an Offer Outbox edit repeats the revision instead of adding one",
        "src/uirasu/adapters/offer_outbox_publisher.py",
        'revision=latest["revision"] + 1,',
        'revision=latest["revision"],',
        _OUTBOX_TESTS,
    ),
    Defect(
        "an Offer Outbox amount is written in major units",
        "src/uirasu/adapters/offer_outbox_publisher.py",
        "    exact = value.quantized().amount.scaleb(value.minor_units)",
        "    exact = value.quantized().amount",
        _OUTBOX_TESTS,
    ),
    Defect(
        "an alert fact below one minor unit is accepted when it rounds up to one",
        "src/uirasu/ports/publisher.py",
        "            if value.amount < Decimal(1).scaleb(-value.minor_units):",
        "            if not value.quantized().is_positive:",
        _OUTBOX_TESTS,
    ),
    Defect(
        "an Offer price below one minor unit stops the alert for every Destination",
        "src/uirasu/formatting/formatter.py",
        "                price=_fact(offer.price),",
        "                price=offer.price,",
        _OUTBOX_TESTS,
    ),
    Defect(
        "a store id too long for the facts stops the alert for every Destination",
        "src/uirasu/formatting/formatter.py",
        "                store=_store_fact(offer.store),",
        "                store=offer.store,",
        _OUTBOX_TESTS,
    ),
    Defect(
        "an Offer Outbox write lands after a cut line and makes it invalid JSON",
        "src/uirasu/adapters/offer_outbox_publisher.py",
        '        if outbox.read(1) != b"\\n":',
        "        if False:",
        _OUTBOX_TESTS,
    ),
    Defect(
        "an Offer Outbox line is written for a publication id the engine refuses",
        "src/uirasu/adapters/offer_outbox_publisher.py",
        "            check_ids(\n",
        "            (lambda *_, **__: None)(\n",
        _OUTBOX_TESTS,
    ),
    Defect(
        "the Shopee origin_link is sent unencoded",
        "src/uirasu/adapters/shopee_affiliator.py",
        "quote(url.value, safe='')",
        "url.value",
        _SHOPEE_LINK_TESTS,
    ),
    Defect(
        "a Shopee link without an id is still tagged",
        "src/uirasu/adapters/shopee_affiliator.py",
        "if self._affiliate_id is None or ",
        "if ",
        _SHOPEE_LINK_TESTS,
    ),
    Defect(
        "a link outside Shopee Brazil goes through the Shopee redirect",
        "src/uirasu/adapters/shopee_affiliator.py",
        " or url.host not in _BRAZIL_HOSTS:",
        ":",
        _SHOPEE_LINK_TESTS,
    ),
    Defect(
        "a Shopee page that is not a product is tagged",
        "src/uirasu/adapters/shopee_affiliator.py",
        " or not url.has_native_id",
        "",
        _SHOPEE_LINK_TESTS,
    ),
    Defect(
        "a malformed Shopee affiliate id is accepted",
        "src/uirasu/adapters/shopee_affiliator.py",
        "if cleaned and not _ID_RE.fullmatch(cleaned):",
        "if False:",
        _SHOPEE_LINK_TESTS,
    ),
    Defect(
        "every channel shares one Shopee sub_id",
        "src/uirasu/adapters/shopee_affiliator.py",
        "&sub_id={destination.attribution_tag}----",
        "&sub_id=all----",
        _SHOPEE_LINK_TESTS,
    ),
    Defect(
        "an untagged channel loads with a Shopee id",
        "src/uirasu/adapters/shopee_affiliator.py",
        "        if untagged:\n",
        "        if False:\n",
        _SHOPEE_LINK_TESTS,
    ),
    Defect(
        "a Shopee sub_id tag may carry a hyphen",
        "src/uirasu/domain/routing.py",
        '_ATTRIBUTION_TAG_RE = re.compile(r"[a-z0-9]{1,50}")',
        '_ATTRIBUTION_TAG_RE = re.compile(r"[a-z0-9-]{1,50}")',
        _SHOPEE_LINK_TESTS,
    ),
    Defect(
        "an alert with a tagged link has no clean URL to preview",
        "src/uirasu/app/engine.py",
        "            return _clean_preview(message, link, url)\n",
        "            return message\n",
        _PREVIEW_TESTS,
    ),
    Defect(
        "a perk with a tagged link has no clean URL to preview",
        "src/uirasu/app/engine.py",
        "                link,\n                perk.link,\n",
        "                perk.link.value,\n                perk.link,\n",
        _PREVIEW_TESTS,
    ),
    Defect(
        "an edit drops the clean preview URL",
        "src/uirasu/app/engine.py",
        "            message = _clean_preview(message, link, stored.offer.url)"
        "  # type: ignore[arg-type]\n",
        "",
        _PREVIEW_TESTS,
    ),
    Defect(
        "the preview URL is the tagged link itself",
        "src/uirasu/app/engine.py",
        "replace(message, preview_url=url.value)",
        "replace(message, preview_url=link + ' ')",
        _PREVIEW_TESTS,
    ),
    Defect(
        "the suggestion overrides a rule that decided",
        "src/uirasu/domain/niche.py",
        "if not assigned.is_uncategorized or suggested not in known:",
        "if suggested not in known:",
        ("tests/unit/test_niche_classifier.py",),
    ),
    Defect(
        "an unknown suggested niche is accepted",
        "src/uirasu/domain/niche.py",
        "if not assigned.is_uncategorized or suggested not in known:",
        "if not assigned.is_uncategorized or suggested is None:",
        ("tests/integration/test_suggested_niche.py",),
    ),
    Defect(
        "the engine ignores the suggestion",
        "src/uirasu/app/engine.py",
        "assigned = fill_uncategorized(assigned, offer.suggested_niche, self._niche_ids)",
        "assigned = assigned",
        ("tests/integration/test_suggested_niche.py",),
    ),
    Defect(
        "the normalizer drops the suggestion",
        "src/uirasu/domain/offer.py",
        'suggested_niche=_optional_text(raw.suggested_niche, "suggested_niche"),',
        "suggested_niche=None,",
        ("tests/integration/test_suggested_niche.py",),
    ),
    Defect(
        "a restart forgets the suggestion",
        "src/uirasu/adapters/sqlite_repository.py",
        '"suggested_niche": offer.suggested_niche,',
        '"suggested_niche": None,',
        ("tests/integration/test_suggested_niche.py",),
    ),
    Defect(
        "a record written before the suggestion no longer loads",
        "src/uirasu/adapters/sqlite_repository.py",
        'data.get("suggested_niche")',
        'data["suggested_niche"]',
        ("tests/integration/test_suggested_niche.py",),
    ),
    Defect(
        "the normalizer drops the barcode and never unifies by GTIN",
        "src/uirasu/domain/offer.py",
        "product_key = resolve_product_key(url=url, title=title, gtin=gtin)",
        "product_key = resolve_product_key(url=url, title=title)",
        ("tests/unit/test_offer.py",),
    ),
    Defect(
        "an invalid GTIN check digit is accepted as a Product Key",
        "src/uirasu/domain/gtin.py",
        "if gs1_check_digit(digits[:-1]) != int(digits[-1]):\n        return None",
        "if False:\n        return None",
        ("tests/unit/test_gtin.py", "tests/unit/test_offer.py"),
    ),
    Defect(
        "a store-internal restricted GTIN prefix is accepted as a cross-store Product Key",
        "src/uirasu/domain/gtin.py",
        "return None if restricted else gtin14",
        "return gtin14",
        ("tests/unit/test_gtin.py", "tests/unit/test_offer.py"),
    ),
    Defect(
        "an Awin source entry starts enabled by default",
        "src/uirasu/config/awin.py",
        "enabled: StrictBool = False",
        "enabled: StrictBool = True",
        ("tests/unit/test_awin_config.py",),
    ),
    Defect(
        "an Awin token file with permissions wider than 0600 is accepted",
        "src/uirasu/config/awin.py",
        "if stat.S_IMODE(info.st_mode) != _TOKEN_FILE_MODE:",
        "if False:",
        ("tests/unit/test_awin_config.py",),
    ),
]


def _copy_tree(destination: Path) -> None:
    for folder in ("src", "tests", "config", "schemas"):
        shutil.copytree(
            ROOT / folder,
            destination / folder,
            # The copies never need this suite itself, so the copy stays small as it grows.
            ignore=shutil.ignore_patterns("__pycache__", ".hypothesis", "sabotage"),
        )
    shutil.copy2(ROOT / "pyproject.toml", destination / "pyproject.toml")


_INHERITED_NOISE = ("COV_", "COVERAGE", "PYTEST_ADDOPTS")


def _run_guards(copy: Path, guards: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith(_INHERITED_NOISE)}
    env["PYTHONPATH"] = str(copy / "src")
    env["PYTHONDONTWRITEBYTECODE"] = "1"  # a defect of the same size would reuse a .pyc
    command = [sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider"]
    return subprocess.run(  # noqa: S603 - fixed arguments: this interpreter and test paths
        [*command, "-p", "no:pytest_cov", *guards],
        cwd=copy,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


def _tail(result: subprocess.CompletedProcess[str]) -> str:
    return f"{result.stdout[-2000:]}\n--- stderr ---\n{result.stderr[-2000:]}"


def test_control_copy_passes(tmp_path: Path) -> None:
    """Without a defect the copied tree passes every guard, so failures below mean detection."""
    _copy_tree(tmp_path)
    guards = sorted({path for defect in CATALOG for path in defect.guards})
    result = _run_guards(tmp_path, tuple(guards))
    assert result.returncode == 0, _tail(result)


@pytest.mark.parametrize("defect", CATALOG, ids=[defect.name for defect in CATALOG])
def test_defect_is_caught(defect: Defect, tmp_path: Path) -> None:
    _copy_tree(tmp_path)
    target = tmp_path / defect.path
    source = target.read_text(encoding="utf-8")
    assert source.count(defect.before) == 1, f"catalog out of date: {defect.before!r}"
    target.write_text(source.replace(defect.before, defect.after), encoding="utf-8")
    result = _run_guards(tmp_path, defect.guards)
    assert result.returncode == 1, (
        f"defect not caught (exit {result.returncode}): {defect.name}\n{_tail(result)}"
    )
