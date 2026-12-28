"""Purchase Policy: the fixed rules that say whether a Resale Opportunity may be bought (ADR 0017).

The policy reads structured data only, and no text of an Offer or language model output is an
input: the price, the Net Margin, the store id, the Seller Reliability level, the pricing
classification, the Product Keys, and what was already bought. It accepts an opportunity only when
every rule passes; otherwise the decision names every rule that failed, so a report can show why.

- **Net Margin**, computed again from the current price, reaches both the minimum amount and the
  minimum percentage.
- **Caps:** the cost fits the cap per purchase, what is left of the calendar day and month in the
  policy's time zone, and the available capital. A cost equal to a cap fits.
- **Retailer** is in the allow-list, and the **Seller Reliability** is ``verified`` (ADR 0005).
  For **Shadow Purchases** only, ``decide_shadow`` waives ``PurchaseRule.SELLER`` when the Offer's
  Source is in the caller's configured promotion group Sources, leaving every other rule and the
  original seller diagnosis intact (ADR 0115); real purchases and one-tap alerts use ``decide``.
- The Offer is not a **Possible Price Bug** (ADR 0005).
- **No repeat:** neither the same Curated Item nor any of its Product Keys was bought within the
  window, so the same Product in another store is a repeat too. A purchase dated in the future also
  blocks: after a clock error, not buying is safer than buying twice.
- **Quantity** is 1.

The cost is the Offer price. ``PurchaseState`` holds the capital still available, already without
what was spent. The caller keeps that state and must decide and record one purchase at a time.

Pure and zero-I/O; standard library only (ADR 0013).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta, tzinfo
from decimal import Context, Decimal, localcontext
from enum import StrEnum
from fractions import Fraction

from uirasu.domain.classification import OfferClassification
from uirasu.domain.money import CurrencyMismatchError, Money
from uirasu.domain.product_key import ProductKey
from uirasu.domain.resale import ResaleOpportunity, net_margin
from uirasu.domain.seller import ReliabilityLevel

__all__ = [
    "PurchaseDecision",
    "PurchasePolicy",
    "PurchaseRecord",
    "PurchaseRule",
    "PurchaseState",
]

# Sums of money are exact whatever the caller's Decimal context is.
_EXACT = Context(prec=100)


class PurchaseRule(StrEnum):
    """The rules of the Purchase Policy, in the order a decision lists them."""

    CURRENCY = "currency"
    QUANTITY = "quantity"
    RETAILER = "retailer"
    SELLER = "seller"
    PRICE_BUG = "price_bug"
    MARGIN_AMOUNT = "margin_amount"
    MARGIN_PERCENT = "margin_percent"
    REPEAT = "repeat"
    CAP_PER_PURCHASE = "cap_per_purchase"
    CAP_PER_DAY = "cap_per_day"
    CAP_PER_MONTH = "cap_per_month"
    AVAILABLE_CAPITAL = "available_capital"


def _require_aware(moment: object, what: str) -> None:
    if not isinstance(moment, datetime):
        raise TypeError(f"{what} must be a datetime, got {type(moment).__name__}.")
    if moment.utcoffset() is None:
        raise ValueError(f"{what} must be timezone-aware.")


@dataclass(frozen=True, slots=True)
class PurchaseRecord:
    """One purchase already made (or one Shadow Purchase already recorded)."""

    item_id: str
    product_key: ProductKey
    amount: Money
    at: datetime

    def __post_init__(self) -> None:
        if not isinstance(self.item_id, str) or not self.item_id.strip():
            raise ValueError("item_id must be a non-empty string.")
        if not isinstance(self.product_key, ProductKey):
            raise TypeError("product_key must be a ProductKey.")
        if not isinstance(self.amount, Money):
            raise TypeError("amount must be Money.")
        if not self.amount.is_positive:
            raise ValueError(f"amount must be greater than zero, got {self.amount}.")
        _require_aware(self.at, "at")


@dataclass(frozen=True, slots=True)
class PurchaseState:
    """What the policy needs to know about the past: the capital left and the purchases made."""

    available_capital: Money
    purchases: tuple[PurchaseRecord, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.available_capital, Money):
            raise TypeError("available_capital must be Money.")
        object.__setattr__(self, "purchases", tuple(self.purchases))
        for purchase in self.purchases:
            if not isinstance(purchase, PurchaseRecord):
                raise TypeError("purchases must contain PurchaseRecord values.")
            if purchase.amount.currency != self.available_capital.currency:
                raise CurrencyMismatchError("purchases and available_capital differ in currency.")


@dataclass(frozen=True, slots=True)
class PurchaseDecision:
    """The verdict on one opportunity, with every failed rule and the version of the policy."""

    failed_rules: tuple[PurchaseRule, ...]
    cost: Money
    policy_version: str
    decided_at: datetime

    @property
    def accepted(self) -> bool:
        return not self.failed_rules


@dataclass(frozen=True, slots=True)
class PurchasePolicy:
    """The configured rules. ``version`` names this set of values in every decision."""

    version: str
    min_net_margin: Money
    min_net_margin_percent: Decimal
    max_per_purchase: Money
    max_per_day: Money
    max_per_month: Money
    allowed_retailers: frozenset[str]
    repeat_window: timedelta
    timezone: tzinfo

    def __post_init__(self) -> None:
        if not isinstance(self.version, str) or not self.version.strip():
            raise ValueError("version must be a non-empty string.")
        for name in ("min_net_margin", "max_per_purchase", "max_per_day", "max_per_month"):
            value = getattr(self, name)
            if not isinstance(value, Money):
                raise TypeError(f"{name} must be Money.")
            if value.currency != self.min_net_margin.currency:
                raise CurrencyMismatchError("every amount of the policy must share a currency.")
            if value.is_negative:
                raise ValueError(f"{name} must not be negative, got {value}.")
        percent = self.min_net_margin_percent
        if not isinstance(percent, Decimal) or not percent.is_finite() or percent < 0:
            raise ValueError(f"min_net_margin_percent must be a Decimal >= 0, got {percent!r}.")
        if not self.max_per_purchase <= self.max_per_day <= self.max_per_month:
            raise ValueError("caps must grow: per purchase <= per day <= per month.")
        if isinstance(self.allowed_retailers, str):
            raise TypeError("allowed_retailers must be a collection of store ids, not one string.")
        retailers = frozenset(self.allowed_retailers)
        if not all(isinstance(r, str) and r.strip() for r in retailers):
            raise ValueError("allowed_retailers must contain non-empty store ids.")
        object.__setattr__(self, "allowed_retailers", retailers)
        if not isinstance(self.repeat_window, timedelta) or self.repeat_window <= timedelta(0):
            raise ValueError("repeat_window must be a positive timedelta.")
        if not isinstance(self.timezone, tzinfo):
            raise TypeError("timezone must be a tzinfo.")

    def decide(
        self,
        opportunity: ResaleOpportunity,
        classification: OfferClassification,
        state: PurchaseState,
        *,
        now: datetime,
        quantity: int = 1,
    ) -> PurchaseDecision:
        """Accept or reject ``opportunity`` at the instant ``now``.

        Raises:
            CurrencyMismatchError: if ``state`` is not in the policy's currency.
        """
        if not isinstance(opportunity, ResaleOpportunity):
            raise TypeError(f"expected ResaleOpportunity, got {type(opportunity).__name__}.")
        if not isinstance(classification, OfferClassification):
            raise TypeError(f"expected OfferClassification, got {type(classification).__name__}.")
        if not isinstance(state, PurchaseState):
            raise TypeError(f"expected PurchaseState, got {type(state).__name__}.")
        _require_aware(now, "now")
        if state.available_capital.currency != self.max_per_purchase.currency:
            raise CurrencyMismatchError("the state and the policy differ in currency.")

        offer = opportunity.offer
        cost = offer.price
        failed = []
        if type(quantity) is not int or quantity != 1:
            failed.append(PurchaseRule.QUANTITY)
        if offer.store not in self.allowed_retailers:
            failed.append(PurchaseRule.RETAILER)
        if opportunity.seller.level is not ReliabilityLevel.VERIFIED:
            failed.append(PurchaseRule.SELLER)
        if classification.is_possible_price_bug:
            failed.append(PurchaseRule.PRICE_BUG)
        if self._is_repeat(opportunity, state.purchases, now):
            failed.append(PurchaseRule.REPEAT)
        if cost.currency != self.max_per_purchase.currency:
            # Amounts in different currencies cannot be compared, so no amount rule is checked.
            failed.append(PurchaseRule.CURRENCY)
        else:
            failed.extend(self._failed_amounts(opportunity, state, now))
        order = list(PurchaseRule)
        return PurchaseDecision(
            failed_rules=tuple(sorted(failed, key=order.index)),
            cost=cost,
            policy_version=self.version,
            decided_at=now,
        )

    def decide_shadow(
        self,
        opportunity: ResaleOpportunity,
        classification: OfferClassification,
        state: PurchaseState,
        *,
        now: datetime,
        promotion_group_sources: frozenset[str],
        quantity: int = 1,
    ) -> PurchaseDecision:
        """Simulate only. The caller supplies the exact source IDs of its promotion groups.

        Waive only the seller failure, keeping the original reliability and reason for reporting.
        Orders and one-tap alerts must use decide.
        """
        if not isinstance(promotion_group_sources, frozenset):
            raise TypeError("promotion_group_sources must be a frozenset of source IDs.")
        if not all(
            isinstance(source, str) and source and source == source.strip()
            for source in promotion_group_sources
        ):
            raise ValueError(
                "promotion_group_sources must contain non-empty source IDs without outer spaces."
            )
        decision = self.decide(opportunity, classification, state, now=now, quantity=quantity)
        if opportunity.offer.source not in promotion_group_sources:
            return decision
        return replace(
            decision,
            failed_rules=tuple(
                rule for rule in decision.failed_rules if rule != PurchaseRule.SELLER
            ),
        )

    def _is_repeat(
        self, opportunity: ResaleOpportunity, purchases: Iterable[PurchaseRecord], now: datetime
    ) -> bool:
        item = opportunity.item
        keys = item.product_keys | {opportunity.offer.product_key}
        # In UTC: subtracting two times of the same zone would ignore a clock change.
        instant = now.astimezone(UTC)
        return any(
            (p.item_id == item.id or p.product_key in keys)
            and instant - p.at.astimezone(UTC) < self.repeat_window
            for p in purchases
        )

    def _failed_amounts(
        self, opportunity: ResaleOpportunity, state: PurchaseState, now: datetime
    ) -> list[PurchaseRule]:
        cost = opportunity.offer.price
        margin = net_margin(opportunity.item, cost)
        today = now.astimezone(self.timezone).date()
        day = month = Money.zero(cost.currency)
        with localcontext(_EXACT):
            for purchase in state.purchases:
                date = purchase.at.astimezone(self.timezone).date()
                if date == today:
                    day += purchase.amount
                if (date.year, date.month) == (today.year, today.month):
                    month += purchase.amount
            checks = (
                (PurchaseRule.MARGIN_AMOUNT, margin.amount >= self.min_net_margin),
                (
                    PurchaseRule.MARGIN_PERCENT,
                    Fraction(margin.amount.amount) * 100
                    >= Fraction(self.min_net_margin_percent)
                    * Fraction(margin.purchase_price.amount),
                ),
                (PurchaseRule.CAP_PER_PURCHASE, cost <= self.max_per_purchase),
                (PurchaseRule.CAP_PER_DAY, day + cost <= self.max_per_day),
                (PurchaseRule.CAP_PER_MONTH, month + cost <= self.max_per_month),
                (PurchaseRule.AVAILABLE_CAPITAL, cost <= state.available_capital),
            )
        return [rule for rule, passed in checks if not passed]
