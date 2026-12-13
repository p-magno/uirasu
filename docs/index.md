# Uirasu

**Uirasu** (*Uiraçu*, the Tupi-Guarani name of the Brazilian Harpy Eagle, *Harpia harpyja*) is a pure, modular multi-market deal intelligence, curated resale-margin radar, and publication engine built in Python 3.11+.

It ingests **Offers** from permitted **Sources**, normalizes multi-currency pricing and **Canonical URLs**, evaluates **Seller Reliability**, distinguishes **Promotions** from **Possible Price Bugs**, calculates exact **Net Margin** for curated resale tracking, and routes alerts to personal or third-party **Destinations** with compliance enforced by design.

## Core Design Pillars

- **Exact multi-currency domain model:** Prices and **Net Margins** use `Decimal` amounts paired with ISO 4217 currency codes and explicit `Market` / `Locale` parsing ([ADR 0004](adr/0004-resale-before-affiliates-and-hybrid-radar.md), [ADR 0010](adr/0010-incremental-release-cuts-and-international-expansion.md)).
- **Clean identity and deduplication:** **Canonical URL** strips shorteners, tracking parameters, and third-party affiliate tags; cascading **Product Key** resolves native retailer identifiers before falling back to normalized title signatures ([ADR 0006](adr/0006-canonical-url-and-affiliator-self-referral-guard.md), [ADR 0007](adr/0007-cascading-product-key-and-ean-evolution.md)).
- **Honest uncertainty:** **Seller Reliability** explicitly distinguishes `verified`, `caution`, and `unreported`, while **Possible Price Bugs** carry cancellation warnings and are excluded from historical baselines ([ADR 0005](adr/0005-promotion-vs-price-bug-and-seller-reliability.md)).
- **Compliance by design:** Only permitted sources are supported (zero HTTP 403, anti-bot, or CAPTCHA circumvention; [ADR 0003](adr/0003-permitted-sources-and-legitimate-egress-gateway.md)), and a structural self-referral guard ensures `personal` **Destinations** always receive clean **Canonical URLs** ([ADR 0006](adr/0006-canonical-url-and-affiliator-self-referral-guard.md)).
- **Low-latency Two-Phase Publication:** Phase 1 publishes deterministic essentials immediately (`Publisher.publish`); Phase 2 enriches the message in place (`Publisher.edit`) once slower analysis finishes ([ADR 0008](adr/0008-niches-two-phase-publication-and-ai-training-track.md)).
- **Strict public/private separation:** Private sources, credentials, sessions, real offer history, and personal resale watchlists live exclusively outside this repository and plug in via standard Python `entry_points` ([ADR 0001](adr/0001-public-private-boundary-and-entry-points.md)).

## Documentation Guide

| Section | What You Will Find |
| --- | --- |
| [Architecture & Roadmap](architecture.md) | Hexagonal ports-and-adapters overview, the milestones and their status, and the engineering quality pipeline |
| [Glossary](glossary.md) | Canonical English Ubiquitous Language published directly from `GLOSSARY.md` |
| [Architecture Decisions](adr/index.md) | Every Architecture Decision Record, with the options evaluated and the owner's rationale |
| [Security Policy](security.md) | Private vulnerability reporting channel, scope, and compliance boundaries |
| [Changelog](changelog.md) | Release and unreleased history following Keep a Changelog and Semantic Versioning |
| [AI Usage](ai-usage.md) | Transparent record of AI-assisted drafting and owner-led architecture and PR review |

## License

Copyright (c) 2026 Pedro Magno. **All Rights Reserved** (source-available).

This repository and documentation site are publicly viewable for reading, study, and portfolio review, with no open-source license granted for copying, modification, redistribution, or production/commercial use. See [ADR 0002](adr/0002-all-rights-reserved-source-available-license.md) for full details.
