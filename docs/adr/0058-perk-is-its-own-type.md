# 0058. Perk Is Its Own Type

- **Date:** 2026-12-13
- **Status:** Accepted
- **Decides:** part of #139

## Context

A **Perk** (ADR 0051) has no Product and no price, while every **Offer** has both and every Offer rule (Great Deal, price anomaly, Net Margin) relies on them.

## Decision

`Perk` is a domain type of its own, separate from `Offer`, with a title, a link, a kind (free game, subscription, app promotion) and an optional end of validity, and a message template of its own.

**User rationale:** The owner chose a separate type so the Offer rules never see a Perk. An Offer with an optional price and a perk marker would need less code, but every rule that uses the price would have to handle a missing one, which opens room for mistakes.

## Considered Options

- **`Offer` with an optional price and a perk marker:** less code, every price rule must handle "no price".

## Consequences

- Routing and publishing accept Perks next to Offers.
