# 0005. Promotion vs. Possible Price Bug Classification and Seller Reliability

- **Date:** 2026-12-09
- **Status:** Accepted

## Context

Not every low-priced **Offer** should be treated identically. Obvious pricing mistakes (**Possible Price Bugs**) carry high cancellation risk and, if mixed into historical price series, corrupt median baselines for future comparisons. Likewise, marketplace APIs (such as Shopee) can return extremely cheap listings from untrustworthy or zero-sale sellers, while Telegram channel posts rarely include structured seller ratings or sales counts (except when linking directly to first-party stores).

## Decision

1. **Promotion vs. Possible Price Bug classification:** Classify an **Offer** as a **Possible Price Bug** when either:
   - Its price drops past a configurable extreme-discount threshold relative to reference pricing (historical median or curated expected resale price), **or**
   - The incoming text carries explicit pricing-error signals (such as `"bug"`, `"promobug"`, or `"price error"`).
   When flagged as a **Possible Price Bug**:
   - It triggers a high-priority alert carrying an explicit risk warning (cancellation risk; do not pre-sell before physical receipt).
   - **Historical isolation:** Its price is **excluded from the product's historical baseline/median** so a single outlier cannot distort future anomaly detection.
2. **Three-level Seller Reliability (`verified`, `caution`, `unreported`):** Evaluate every **Offer**'s merchant into three explicit states using configurable per-store thresholds:
   - **`verified`:** Direct first-party retailer (e.g., sold and shipped by the retailer itself) or structured API seller metrics meeting minimum rating, sales-volume, and/or official-store thresholds.
   - **`caution`:** Structured seller metrics are present and fall below configured thresholds; downgrades the offer with an explicit reason and suppresses automatic resale alerts.
   - **`unreported`:** The **Source** provides no seller metadata (common in Telegram channel posts); the offer is not blindly discarded, but carries a neutral reminder to verify the seller before purchasing.

**User rationale:** Separate genuine promotions from risky pricing bugs across both Telegram channels and future official APIs without poisoning price history, and model missing seller metadata honestly so Telegram posts are not discarded while low-trust marketplace sellers are caught.

## Considered Options

- **Price bug classification:**
  - *Visual badge only without historical isolation:* Rejected because a single extreme pricing mistake would skew historical medians and degrade anomaly detection.
  - *Keyword matching only:* Rejected because official store APIs never label their own pricing errors as `"bug"`.
- **Seller reliability:**
  - *Strict binary filter requiring verified metadata:* Rejected because it would discard most offers originating from Telegram channels.
  - *Informational display only (never suppress or downgrade):* Rejected because marketplace APIs would flood alerts with unverified low-reputation listings.

## Consequences

- Domain logic distinguishes "failed trust check" (`caution`) from "missing seller data" (`unreported`), preventing conflation of `False` and `None`.
- Thresholds for extreme discount ratios and per-store seller floors live in external TOML configuration so they can be calibrated against real data without code changes.

## Amendments

- **2026-12-30 (ADR 0117):** posts keep being published with a warning instead of being held; the example extreme-discount threshold goes from 60% to 90% below the reference; the `pt-BR` warning says that the price may be a mistake of the post, or that the store may cancel and refund the order; and an expensive kind of product at or below a price ceiling of the retailer in its link may get the same warning, with no reference price (`store_max_price` and `expensive_product_types` in `[price_bug]` of `classification.toml`). What the price alone says is a mark: the Offer stays a Promotion with the same Destinations, out of the baseline and never bought automatically.
- **2026-12-30 (ADR 0118):** the historical median named above as a reference is read by an optional rule (`[price_bug.history]`), only for an Offer whose Source says that its price can be compared (`price_comparable`), and gives the same mark.
