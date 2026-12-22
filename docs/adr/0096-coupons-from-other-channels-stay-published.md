# 0096. Coupons Copied from Other Channels Stay Published for Every Store

- **Date:** 2026-12-21
- **Status:** Accepted
- **Relates to:** ADR 0070, ADR 0071, ADR 0095

## Context

The engine publishes the facts of Coupons it reads in other channels (ADR 0070). Some affiliate
programs withhold commission when a sale uses a coupon they did not send to that affiliate, and
Shopee's terms treat another affiliate's personal coupon as a violation. With Shopee links now
tagged (ADR 0095), this can cost money.

## Decision

Coupons copied from other channels keep being published for every store, as today. No code changes.

**User rationale:** Followers keep getting every coupon the channels find, and the owner accepts the
risk of losing the commission on those sales.

## Considered Options

- **Publish only coupons the program sends to the owner:** no risk to the commission, but far fewer
  coupons, and it needs each program's coupon feed.
- **Drop copied coupons only for stores with a tagged link:** protects those sales, but Offers there
  lose part of their appeal.

## Consequences

- A sale with a copied coupon may pay no commission.
- The risk is not only the commission: a personal coupon of another affiliate, if one is copied, is
  against Shopee's program terms.
