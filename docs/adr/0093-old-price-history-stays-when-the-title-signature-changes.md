# 0093. Old Price History Stays When the Title Signature Changes

- **Date:** 2026-12-19
- **Status:** Accepted
- **Relates to:** ADR 0007, issue #241

## Context

When an Offer has neither a barcode nor a retailer native identifier, its **Product Key** is the
normalized title signature (ADR 0007). Issue #241 showed that the signature merged distinct
products: gift cards of different face values, `Off-White` and `White`, `Free Run` and `Run`, and
`HDMI para VGA` and `VGA para HDMI`. The fix keeps a gift card's face value, treats `off` and `free`
as noise only inside discount and shipping phrases, and prefixes the target of a direction word
(`para`, `pra`, `to`), the next word as written (hyphenated parts included), with `to`.

Price history is stored by Product Key, so a product whose signature changes starts a new history.
Measured on a read-only copy of the live database on 2026-12-19: 71 of 11,296 discovered products use
a title key; 20 of them get a new signature, almost all because of a direction word; those 20 hold
27 price observations, and 15 of them have a single observation. No stored title had a gift card
amount, nor `off` or `free` as a name.

## Decision

The stored rows stay as they are. A product whose signature changed starts a new price history under
its new key; the rows under the old key remain in the database and are no longer read. No migration
script runs and nothing is deleted.

**User rationale:** Nothing has to run and the live database is not touched, so there is no risk of
damaging it. The change reaches 20 of 11,296 products and 27 prices, and 15 of those products had a
single price, so almost no useful history is lost. The old rows stay where they are, so moving them
later is still possible.

## Considered Options

- **Move the old rows to the new keys:** a one-off script in the private repository recomputes each
  stored title and moves its observations, run once on the PC with the engine stopped and a copy made
  first. Keeps the 27 prices, but touches the live database and carries along any prices that an old
  key had merged from two different products, which is the defect being fixed.
- **Delete the old rows:** leaves no unused data, but removes it for good with no practical gain,
  since the engine no longer reads it.

## Consequences

- For their next sightings, the 20 products have no price-drop baseline until new prices accumulate.
- Rows under the 20 old title keys stay in `discovered_products` and `price_observations` unread.
- This decision covers the signature change of issue #241.
