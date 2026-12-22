# 0091. Offer Outbox Line Contract: Alert Facts, Revisions and Schema v1

- **Date:** 2026-12-18
- **Status:** Accepted
- **Decides:** #149
- **Relates to:** ADR 0031, ADR 0036, ADR 0037, ADR 0054, ADR 0088

## Context

ADR 0054 decided that uirasu hands Offers to the owner's video project through the **Offer Outbox**,
a versioned JSON Lines file with a published JSON Schema, written by a generic `Publisher`. It left
the fields open. A Publisher only receives the `AlertMessage` (ADR 0031): the kind, the title, the
price **already formatted as text** ("R$ 39,90"), the link, coupon, niche, seller, warnings and
details. It carries no store, no numeric price, no reference price and no recent median, and no
image exists anywhere in uirasu. Two-Phase Publication (ADR 0036) edits a published message, while
the Offer Outbox file is append-only. The owner decided five questions on 2026-12-18.

## Decision

1. **Structured facts travel in a new optional field of `AlertMessage`.** `facts` (`AlertFacts`)
   holds the store id, the Offer price as money, the reference price (a Curated Item's expected
   resale price) and the clean median of the Product's recent prices behind a Price Anomaly (the
   price-history lookback, 90 days by default). Every value is optional. The Formatter fills it for
   Offer and Coupon alerts; a Perk carries none. Publishers that show text ignore it, as they do
   with `action` (ADR 0088). In the file each amount is written as an integer of minor units
   (centavos for BRL) with its ISO 4217 currency.
2. **No image in schema v1.** uirasu has no official image yet; it enters later as an optional field
   in a 1.x version when it exists (#146).
3. **An edit appends a new line.** `edit` writes the whole new message as a new line with the same
   `publication_id` and `revision` + 1; the video project keeps the line with the highest revision.
   The file is never rewritten.
4. **Validation with `jsonschema` as a development dependency only.** The tests validate every line
   the Publisher writes against the published schema file itself; the engine does not depend on
   `jsonschema` at run time.
5. **Where things live.** The schema is `schemas/offer-outbox/v1.schema.json`, also shipped inside
   the package (`uirasu/schemas`). The Publisher is the `offer_outbox` entry point in
   `uirasu.publishers` (ADR 0037). The file path is the Destination's `target` in `routing.toml`; a
   relative path is resolved against the working directory, and `config/examples/routing.toml`
   shows a relative example. Every line carries `schema_version: "1.0.0"`.

The schema accepts unknown fields, so a 1.x reader keeps working when a minor version adds an
optional field; a breaking change bumps the major version (ADR 0054).

**User rationale:** The facts travel in an optional field, so the publishers that already work keep working
and the video gets the price as a number instead of text. Leaving the image out keeps the first version
small and true to what uirasu has today. A new line for each edit keeps the history and never risks the
lines already written. `jsonschema` only in development checks the contract without a new dependency in the
engine, and the path in `routing.toml` keeps this Destination configured like all the others.

## Considered Options

- **Facts (1):** only what `AlertMessage` already has (no port change, but the video would get the
  price as text and no store or median); a separate port or engine hook for the Offer Outbox only
  (contradicts the generic Publisher of ADR 0054).
- **Image (2):** an `image_url` field that is always `null` already in v1.
- **Edits (3):** ignore edits, so the file only holds the first version; refuse edits with an error.
- **Validation (4):** generate the schema from a pydantic model (pydantic is already a dependency)
  and validate through pydantic; a hand-written validator.
- **File path (5):** an environment variable `UIRASU_OFFER_OUTBOX_PATH` read by the Publisher's
  factory (ADR 0037), instead of the Destination's `target`.

## Consequences

- `AlertMessage` grows by one optional field; existing Publishers need no change.
- The publication id the engine keeps is `<target>#outbox-<hex>`, so an edit finds its file again
  after a restart without extra state; the line itself carries only `outbox-<hex>`.
- A positive amount below one minor unit is refused when the facts are built, so every written
  amount is at least 1.
- The video project's own contract tests against schema v1 come when its repository exists.
- The file grows with every edit; finding the latest revision reads the file, which is enough for
  a few videos a day.
