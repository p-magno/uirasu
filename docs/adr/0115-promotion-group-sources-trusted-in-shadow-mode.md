# 0115. Promotion Group Sources Trusted for Seller Reliability in Shadow Mode

- **Date:** 2026-12-28
- **Status:** Accepted
- **Amends:** ADR 0017 (item 1 and item 3.1, Seller Reliability in shadow mode)
- **Relates to:** ADR 0005, ADR 0013, ADR 0113
- **Decides:** shadow-mode seller rule for #67

## Context

ADR 0005 classifies **Seller Reliability** into three explicit levels: `verified` (first-party retailer or structured seller metrics above configured floors), `caution` (structured metrics below those floors), and `unreported` (the **Source** gave no seller metadata). ADR 0017 requires `verified` **Seller Reliability** in `PurchasePolicy` across all three autonomy levels, including **Shadow Purchases** (#67).

In practice, many **Offers** observed by the radar originate from curated promotion group **Sources** whose messages rarely carry structured seller data. Enforcing `verified` during shadow simulation rejects those **Resale Opportunities** on `PurchaseRule.SELLER` alone, hiding whether the **Purchase Policy**'s **Net Margin**, spending caps, repeat window, allow-listed retailer, and **Possible Price Bug** rules would have accepted them and starving the #67 hit-rate report of signal. At the same time, real purchases and one-tap alerts must not weaken seller verification.

## Decision

1. **Keep `PurchasePolicy.decide` strict and unchanged.** One-tap alerts (#66) and any future official purchasing channel (levels 2 and 3 of ADR 0017) continue to require `ReliabilityLevel.VERIFIED`.
2. **Add `PurchasePolicy.decide_shadow(..., promotion_group_sources: frozenset[str])` for Shadow Purchases (#67).** When an **Offer**'s `source` matches an ID explicitly supplied in `promotion_group_sources`, `decide_shadow` waives only `PurchaseRule.SELLER` (covering both `unreported` and `caution`).
3. **Preserve every other rule and the original diagnosis.** All other **Purchase Policy** rules (`CURRENCY`, `QUANTITY`, `RETAILER`, `PRICE_BUG`, `MARGIN_AMOUNT`, `MARGIN_PERCENT`, `REPEAT`, `CAP_PER_PURCHASE`, `CAP_PER_DAY`, `CAP_PER_MONTH`, `AVAILABLE_CAPITAL`) continue to reject in canonical order, and `opportunity.seller` (`level` and `reason`) is never mutated so reports and audits keep the underlying **Seller Reliability** diagnosis.
4. **Require exact opt-in per Source.** **Sources** outside `promotion_group_sources` receive the exact strict verdict from `decide`. No source IDs are hardcoded in the public repository (ADR 0001).

**User rationale:** In shadow mode no money moves, and the owner wants to measure how well the radar finds profitable **Resale Opportunities** from promotion group **Sources** he already trusts for shadow evaluation without relaxing the safety rules for real purchases or one-tap alerts, and without erasing the original **Seller Reliability** diagnosis from the shadow report.

## Considered Options

- **Separate `decide_shadow` method waiving only `PurchaseRule.SELLER` for explicitly listed promotion group Sources (chosen):** Keeps `decide` strict for real money and one-tap alerts, requires exact per-Source opt-in, preserves every other rule and the original `SellerReliability`, and keeps the exception pure inside the domain core (ADR 0013).
- **Keep `verified` mandatory in shadow mode (status quo of ADR 0017):** Adds no new method, but rejects most promotion group **Offers** as `unreported` before #67 can measure margin accuracy and price rebounds.
- **Mark promotion group Sources as `verified` during seller evaluation:** Needs no change to `PurchasePolicy`, but falsifies `SellerReliability` everywhere (including one-tap alerts, public **Destinations**, and future real purchasing) and breaks ADR 0005's honest distinction between verified merchants and missing seller data.
- **Add a boolean flag to `PurchasePolicy` or `decide` (such as `waive_seller=True`):** Risks misconfiguring real purchasing or one-tap alerts to skip seller checks and would waive `PurchaseRule.SELLER` globally instead of only for explicitly listed promotion group **Sources**.

## Implementation Details (implementer's choice, not the owner's)

- `decide_shadow` delegates to `decide` and removes only `PurchaseRule.SELLER` via `dataclasses.replace` on the returned `PurchaseDecision`; `ResaleOpportunity` and `SellerReliability` stay frozen and untouched.
- `promotion_group_sources` must be a `frozenset` (rejecting bare `str` or other iterables with `TypeError` to prevent accidental substring matches) containing only non-empty `str` IDs without leading or trailing whitespace (rejecting malformed IDs with `ValueError` so configuration errors fail fast instead of silently never matching).
- Source matching is exact and case-sensitive against `opportunity.offer.source`.
- Guarded by unit tests (including `PurchaseRule.CURRENCY` combined with a listed promotion group **Source**), Hypothesis property tests (proving no rule outside `SELLER` is ever waived and no unlisted **Source** is ever waived), and hand-crafted sabotage defects.

## Consequences

- The #67 shadow ledger and hit-rate report can score **Resale Opportunities** coming from explicitly configured promotion group **Sources** while keeping the original `verified`, `unreported`, or `caution` diagnosis visible for analysis.
- Real purchases and one-tap alerts cannot accidentally inherit the waiver because they call `PurchasePolicy.decide`.
- Callers running shadow mode remain responsible for supplying the exact IDs of trusted promotion group **Sources** from private deployment configuration.
- Because shadow mode may accept **Offers** that `decide` would reject on `PurchaseRule.SELLER`, the #67 report should break down or annotate outcomes by original **Seller Reliability** before moving any retailer toward real purchasing.
