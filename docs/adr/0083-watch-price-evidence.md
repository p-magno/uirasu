# 0083. Price evidence for watch suggestions

- **Date:** 2026-12-17
- **Status:** Accepted
- **Decides:** #208, #211

## Context and decision

A family watch can include several variants (ADR 0081). Suggest each separately
and calculate prices only from equivalent items under comparable conditions.
Show the median, minimum and observation count for **45 days** initially.
Allow the shopper to select the window later.

For each candidate observation, apply the [ADR 0069 price-drop rule](0069-great-deal-by-price-drop-against-own-history.md)
with a drop of at least **25%** from the clean median over the preceding **90 days**.
Require the same Product Key and currency, exclude suspected price bugs and
abstain below the configured sample minimum. Preserve the shopper's ceiling.
Changing the display period leaves this test and editorial routing unchanged.

## Alternatives and consequences

Exact listing matches miss equivalent items across stores. Keyword pooling mixes
editions and accessories. Outliers skew the mean and a lone minimum can suggest
an exceptional price is typical. The count helps readers judge sparse evidence
without showing every statistic.

Seven or thirty days provide less coverage and ninety can obscure recent changes.
A selector adds interface and validation work. Category thresholds and custom
discounts would complicate comparisons before the pilot establishes usefulness.
