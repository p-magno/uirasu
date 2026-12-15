# 0069. Great Deal by a Price Drop Against the Product's Own History

- **Date:** 2026-12-15
- **Status:** Accepted
- **Amends:** ADR 0030

## Context

ADR 0030 makes an Offer a Great Deal (good enough for the general channel) when it reaches a target
price, is a Possible Price Bug, or its source post gets two purchase comments within 15 minutes (the
community signal). In the first days of real use, the general channel was fed almost only by the
community signal, and the owner does not find it a valid measure of a good deal: a comment like
"comprei" says that someone bought, not that the price is low, and it depends on how big and how
chatty the source channel is.

The discount a post announces ("de R$ 999 por R$ 499") is not a better measure: stores inflate the
"from" price. What the engine already has is the price history (ADR 0004): every admitted Offer is
recorded per Product Key, and price bugs never enter a baseline.

A backtest over 30 days of collected posts (products with a native id, deduplicated, at least 3
earlier prices in 90 days) gave 5.0 Great Deals a day at 20%, 3.1 at 25%, 2.0 at 30% and 1.2 at 40%.

## Decision

1. A new Great Deal reason, **price drop** (`GreatDealReason.PRICE_DROP`): the Offer's price is at
   least `min_drop_percent` below the **clean median** of its Product's earlier prices in the last
   `lookback_days` (default 90), with at least `min_samples` such prices. The baseline is the one of
   the anomaly detector (`clean_baseline`: same Product Key, same currency, observed before the Offer,
   never a Possible Price Bug). With less history the rule abstains.
2. It is configured in `routing.toml` as `[great_deals.price_drop]` (`min_drop_percent`,
   `min_samples`, `lookback_days`). It is checked after the target price and the price bug, and
   before the community signal.
3. The community signal stays available but optional: leaving its three keys out turns it off.
4. The rule reads the price history, so the Engine refuses to start with `[great_deals.price_drop]`
   and no `price_history`. The runner without a state file now keeps the price history in memory, as
   its docstring already said.

**User rationale:** purchase comments are not a valid measure of a good deal for the general channel;
a price clearly below what the same product usually costs is, and the store's invented "from" price
cannot fool it.

## Considered Options

- **Only price bugs (no community signal):** configuration only, but the general channel would be
  almost silent.
- **Announced discount above N%:** decided at once and needs no history, but stores inflate the
  "from" price, so the general channel would fill with fake discounts.
- **General channel receives everything:** configuration only, but hundreds of posts a day, and
  Single-Channel Store Offers would still go to their niche only.

## Consequences

- A Product seen for the first time never is a price-drop Great Deal: the general channel only gets
  products the Sources have posted before (at least `min_samples` times in the window).
- The history is the history of **posted** prices, mostly promotions, so the median is "the usual
  promotional price": a drop below it is a promotion better than the usual ones.
- The same Product Key must be recognized across posts: stores whose links carry no native product id
  build a title key, which repeats less.
