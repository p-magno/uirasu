# Feature Specification: v0.4.0 — Distribution in Brazil

**Feature Branch**: `004-v0-4-distribution-in-brazil`  
**Created**: 2026-12-12  
**Status**: Clarified (grounded in `GLOSSARY.md` and ADRs 0042–0054)  
**Milestone**: `v0.4.0`

## User Scenarios & Testing

### User Story 1 — More affiliate programs with per-Destination attribution (Priority: P1)
As the owner, I want AliExpress, Mercado Livre and Magalu links to carry my tag automatically, and every **Affiliate Link** to carry an **Attribution Tag** naming its **Destination** (ADRs 0043, 0046).

**Independent Test**: Offline contract tests turn **Canonical URLs** from each program into Affiliate Links with the Destination's Attribution Tag; a stopped session adapter degrades to the Canonical URL.

### User Story 2 — Telegram sources, provenance and Perks (Priority: P1)
As the owner, I want deals from the monitored Telegram channels republished with facts only, a **Source Provenance** report per channel, and **Perks** routed to the general channel and to related Niche channels (ADRs 0044, 0051, 0053).

**Independent Test**: Synthetic posts from several Sources produce Offers whose text and images never come from the source post; a fixture of repeated posts yields first-poster rates and copy delays; Perk fixtures reach the general channel and only their related Niche channels.

### User Story 3 — Storefront and Tracked Links (Priority: P1)
As the owner, I want a public **Storefront** with a link-in-bio page, always current, and **Tracked Links** that count each click per Destination and Offer (ADR 0045).

**Independent Test**: Worker tests with a local D1 record a click and answer HTTP 302 to the Affiliate Link; an Offer marked as ended disappears from the next Storefront response.

### User Story 4 — Commission per channel and private dashboard (Priority: P2)
As the owner, I want commission reports imported (APIs and CSV) and a private dashboard joining clicks and commissions by Destination, Offer, Niche and day (ADRs 0046, 0047).

**Independent Test**: Report fixtures from each program load into SQLite idempotently; the dashboard renders totals per Destination from fixtures.

### User Story 5 — Offer Score and Offer Cards (Priority: P2)
As the owner, I want a 0–100 **Offer Score** with a per-criterion breakdown and **Offer Cards** made from official product images (ADRs 0048, 0049).

**Independent Test**: Property tests keep the score within 0–100 and monotonic in each criterion; card rendering from a fixture image produces an image of the expected size with the price drawn.

### User Story 6 — Buffer and the Offer Outbox (Priority: P2)
As the owner, I want the best-scored Offers posted to Threads, Pinterest and X through Buffer, and a versioned JSON Lines Offer Outbox for the sister video project (ADRs 0050, 0054).

**Independent Test**: Buffer GraphQL calls go through a mock server; Outbox lines validate against the published JSON Schema.

## Requirements

- **FR-001**: Session-based link generation follows every guardrail of ADR 0043 and lives in the private repository.
- **FR-002**: No source post text or image is ever republished (ADR 0044).
- **FR-003**: A store's links go through Tracked Links only after its linking rules are read (ADR 0045).
- **FR-004**: Commission data never leaves the owner's machines except click counts already in D1 (ADR 0047).
- **FR-005**: WhatsApp delivery is out of scope (ADR 0052).

## Success Criteria

- **SC-001**: Mutation score stays ≥70% on the Offer Score, Perk routing and attribution modules.
- **SC-002**: Sabotage cases cover the facts-only guard, the self-referral guard with Attribution Tags, and the Tracked Link redirect target.
