# 0041. A Feed Item Needs Exactly One Price

- **Date:** 2026-12-12
- **Status:** Accepted
- **Decides:** #49

## Context

RSS and Atom have no price field. A wrong price is dangerous in a deal: reading "de R$ 399 por R$ 29,90" as R$ 399, or the other way round, can become a false Possible Price Bug in the general channel (ADR 0005, ADR 0030).

## Decision

The price of a feed item comes from the element or attribute named by the feed's `price_field` when there is one (`price` or `merchant@price`, matched by local name). Otherwise it comes from the title, only when the title holds **exactly one** price in the feed's Market format. A title with no price, with several prices, or whose only price is not the product's price is skipped: an installment ("10x de R$ 29,90", "em 10 vezes"), a discount amount ("R$ 50 off", "cupom de R$ 20", "R$ 30 de desconto"), or a unit price ("R$ 29,90/mês", "R$ 49,90 por kg"). Each skip is logged with the whole title and the reason.

**User rationale:** The owner chose this rule (q1) to start safe and to collect the skipped titles in the logs; once their patterns are known, per-feed rules (q3) can be written from them.

## Considered Options

- **Always the last price in the title** (the "por" of "de X por Y"): uses more items, but takes shipping or installment values for the price.
- **A regular expression per feed in `feeds.toml`** (q3): flexible, and planned for later, but each rule must be written and kept by hand, and a badly written one can hang (a backtracking risk Sonar already flagged in this project).

## Consequences

- Items like "de R$ 399 por R$ 299" are skipped until per-feed rules exist.
- The logs of skipped items are the input for those rules.
