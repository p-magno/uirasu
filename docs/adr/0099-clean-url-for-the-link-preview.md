# 0099. A Link Preview Uses the Clean URL, Never the Affiliate Link

- **Date:** 2026-12-21
- **Status:** Accepted
- **Amends:** ADR 0031 (`AlertMessage` gains an optional part)
- **Relates to:** ADR 0066, ADR 0091, ADR 0095

## Context

With Shopee links tagged (ADR 0095), a Publisher that builds a link preview from the message link
makes the messaging service request an address that carries the affiliate id, with nobody clicking.
Affiliate programs count only voluntary clicks.

## Decision

`AlertMessage` carries an optional `preview_url`, the Canonical URL, set by the engine only when the
link to publish is an Affiliate Link. A Publisher that builds a preview, or fetches anything from
the link, uses `preview_url` when it is set. The person still clicks `link`.

Without an affiliate id nothing changes: the field stays `None`.

**User rationale:** The posts keep the product photo and preview, and the affiliate id appears only
in the link a person clicks.

## Considered Options

- **Keep previewing the tagged link:** no change, but the program may read the automatic requests as
  artificial clicks.
- **No preview and no photo for tagged offers:** no automatic request and no contract change, but
  those posts lose their image.

## Consequences

- A Publisher that previews and ignores the field still requests the tagged address, so each one has
  to read it.
- The Offer Outbox line (ADR 0091, schema v1) is unchanged: it carries only `link`. A program that
  reads the outbox must not open `link`; giving it the clean URL would change the schema and needs a
  decision of its own.
