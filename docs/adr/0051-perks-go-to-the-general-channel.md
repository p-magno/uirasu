# 0051. Perks Go to the General Channel

- **Date:** 2026-12-12
- **Status:** Accepted
- **Amended by:** ADR 0053
- **Amends:** ADR 0030

## Context

The monitored channels also post benefits that are not product purchases: free games, free or discounted AI subscriptions and trials, app promotions such as iFood coupons. ADR 0030 lets the general channel receive only **Great Deals**, and a free game has no target price, cannot be a price bug and rarely gets purchase comments, so it would never reach that channel.

## Decision

1. A **Perk** is a benefit that is not the purchase of a **Product**: a free game, a free or discounted subscription or trial, or an app promotion (for example an iFood coupon).
2. The general channel receives every Perk directly, besides the Great Deals of ADR 0030.

**User rationale:** The owner wants free games, free AI subscriptions and app promotions such as iFood in the general channel, because they are opportunities for everyone that the Great Deal rule would never let through. He named them Perks rather than Freebies because some, such as iFood coupons, are discounts and not free.

## Considered Options

- **Call them Freebies:** clear for free games, but leaves out discounted perks.
- **Treat them as ordinary Offers under the Great Deal rule:** no new term, but they would never reach the general channel.
- **A separate perks channel:** keeps the general channel strict, but splits the audience the owner wants in one place.

## Consequences

- Existing rules already cover the rest: a Perk link goes through the **Affiliator** only where a program exists, otherwise it keeps its **Canonical URL** (ADR 0006), and Source posts are reused as facts only (ADR 0044).
- Telling Perks from product Offers starts with the classifier's TOML rules (ADR 0008, stage 1).
- Whether niche channels also receive Perks is not decided here.
- The general channel's volume grows by the number of Perks per day; the classifier rules decide what counts as one.
- A Perk has no price history, so the anomaly detector and the Offer Score's discount criterion do not apply to it.
