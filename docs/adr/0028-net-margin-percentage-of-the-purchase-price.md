# 0028. Net Margin Percentage Is Measured Against the Purchase Price

- **Date:** 2026-12-11
- **Status:** Accepted
- **Decides:** #23

## Context

The glossary defines **Net Margin** as the expected resale price minus the purchase price, shipping, and marketplace fees, "expressed as both an amount in **Money** and a percentage", and `curated.toml` (ADR 0025) has a `min_net_margin_percent` floor per **Curated Item**. Neither ADR 0004 nor the specification says what the percentage is measured against.

## Decision

The Net Margin percentage is the Net Margin amount divided by the **purchase price** (the Offer price), times 100: the return on the money invested. Example: buying for R$ 300 an item expected to resell for R$ 450, with R$ 25 of shipping and R$ 60 of fees, leaves R$ 65, which is 21.7%. `min_net_margin_percent` is read the same way.

**User rationale:** The owner chose the purchase price (e1) over the expected resale price (e2) because the radar exists to decide where to put the working capital that resale builds (ADR 0004): measuring against what is paid shows how much each real invested returns, so a cheap item with a large relative gain is not hidden behind an expensive item with a larger absolute but smaller relative gain.

## Considered Options

- **Against the expected resale price (classic profit margin):** never exceeds 100% and shares the base of marketplace fees, but does not compare how much each invested real returns across items of different prices.

## Consequences

- The percentage can exceed 100% when an item resells for more than twice its cost after expenses.
- `min_net_margin_percent` values in `curated.toml` mean "minimum return on the purchase price".
- Changing the base later is a local change in `src/uirasu/domain/resale.py` and the meaning of the configuration field.
