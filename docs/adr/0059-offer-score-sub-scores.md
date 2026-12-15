# 0059. How Each Criterion Becomes a 0–100 Sub-Score

- **Date:** 2026-12-13
- **Status:** Accepted
- **Decides:** part of #145

## Context

ADR 0048 makes the **Offer Score** a weighted sum of criteria with weights in TOML. Each criterion needs a scale from 0 to 100.

## Decision

1. Each criterion has its own scale, with the thresholds in TOML:
   - discount against the Product's own price history: 0 without discount, 100 at 50% or more below its usual price;
   - **Seller Reliability** *(amended 2026-12-15 to match `domain/seller.py`)*: `verified` = 100, `caution` = 20, and `unreported` is left out of the sum under rule 2 (missing seller data does not penalize the Offer);
   - commission rate: 0% is 0, 10% or more is 100;
   - community signal: 2 purchase comments within 15 minutes is 100, as in ADR 0030;
   - store: a weight per store.
2. A criterion without data is left out of the sum and the remaining weights are renormalized, so an Offer is not penalized for missing data (for example, an unknown commission).

**User rationale:** The owner chose fixed scales with missing criteria left out so every score can be explained and an Offer with little data is not punished for it. Counting missing data as zero would punish Offers with little information, and a score relative to the other Offers of the day would be harder to explain.

## Considered Options

- **Missing criterion counts as 0:** penalizes Offers with little information.
- **Score relative to the day's Offers (rank):** harder to explain.
- **`unreported` seller counts as 60 (neutral) (2B, rejected on 2026-12-15):** creates an exception to rule 2 and slightly lowers scores for sources that do not report seller metrics.
- **Add a 4th `standard` / medium reliability level in `seller.py` (2C, rejected on 2026-12-15):** adds domain and config complexity without real data to distinguish a middle tier from `verified`.
