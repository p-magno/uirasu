# Feature Specification: v0.5.0 — Multi-Region & International Expansion (PT, EU, US) and Multi-Channel Routing

**Feature Branch**: `005-v0-5-international-expansion-and-routing`  
**Created**: 2026-12-09  
**Status**: Clarified (grounded in `GLOSSARY.md` and ADRs 0003, 0006, 0009, 0010)  
**Milestone**: `v0.5.0` (was `v0.4.0` until ADR 0042 moved it after the distribution release)

## User Scenarios & Testing

### User Story 1 — Regional Normalizers, Canonicalizers, and Permitted Source Adapters (PT, EU, US) (Priority: P1)
As an operator expanding `uirasu` beyond Brazil, I want locale-aware normalizers, URL canonicalizers (native retailer ID extractors), and permitted `Source` adapters for Portugal (`EUR`, `pt-PT`), Europe (`EUR`/`GBP`), and the United States (`USD`, `en-US`) covering major regional retailers without altering the `v0.1.0` domain core.

**Why this priority**: Validates the multi-currency `Money` and `Market` abstractions built into `v0.1.0` (ADR 0010).

**Independent Test**: Run synthetic regional offer fixtures (`USD`/`en-US`, `EUR`/`pt-PT`, `EUR`/`es-ES`, `EUR`/`de-DE`, `GBP`/`en-GB`) through regional normalizers and canonicalizers; assert exact `Money`, `Market`, native `ProductKey`, and zero core modifications.

**Acceptance Scenarios**:
1. **Given** a US offer (`$249.99`, Amazon US / Best Buy / Newegg / Walmart / Target / B&H / Costco URL), **When** normalized, **Then** `Money(Decimal("249.99"), "USD")`, `Market(US)`, and native retailer `ProductKey` are extracted.
2. **Given** a Portugal or EU offer (`249,99 €` or `£199.99`, Amazon ES/DE/FR/UK, Worten, PCDIGA, Fnac, Globaldata, Radio Popular, MediaMarkt, PcComponentes, Alternate, Currys, Argos, Zalando), **When** normalized, **Then** exact `EUR`/`GBP` `Money` and regional `Market` are resolved.

---

### User Story 2 — Multi-Market / Multi-Niche TOML Routing & Localized Formatting Templates (Priority: P1)
As a multi-region publisher, I want TOML-driven `(Market, Niche, Kind)` routing to multiple handles/channels (e.g., `@uirasu_tech`, `@uirasu_us_tech`, `@uirasu_pt_tech`, dedicated bug/resale destinations) with locale-appropriate formatting templates (`pt-BR`, `pt-PT`, `en-US`, `es-ES`, `de-DE`) and strict self-referral compliance per destination.

**Why this priority**: Allows scaling to multiple countries and niches purely through TOML configuration (ADR 0008, ADR 0010).

**Independent Test**: Load a multi-market sample TOML routing table and dispatch synthetic BR, PT, EU, and US offers; assert each offer reaches only matching `(Market, Niche, Kind)` destinations rendered in the destination's locale.

---

### User Story 3 — Non-Telegram Publisher Adapters for US & EU Ecosystems (Priority: P2)
As a US/EU deal publisher, I want `Publisher` adapters for non-Telegram dominant ecosystems (supporting Two-Phase Publication `publish` + `edit`, or clean no-op `edit` where a platform disallows edits) so `uirasu` can serve Discord/social audiences alongside Telegram.

**Why this priority**: US and several EU deal communities rely heavily on Discord and social feeds rather than Telegram (ADR 0010).

**Independent Test**: Run contract tests for each new `Publisher` adapter against local mock endpoints verifying Phase 1 `publish`, Phase 2 `edit` (or graceful no-op), and rate-limit compliance via the Egress HTTP Gateway.

### Edge Cases
- Cross-currency offers MUST never be merged into the same historical baseline or margin calculation.
- Platforms that do not support message editing (e.g., free-tier X) MUST implement `Publisher.edit` as a documented graceful no-op (ADR 0008).
- Regional sources MUST obey ADR 0003 (permitted APIs/feeds/channels only; zero storefront anti-bot circumvention).

## Requirements

### Functional Requirements
- **FR-001**: System MUST support `PT` (`EUR`, `pt-PT`), `EU` (`EUR`/`GBP`), and `US` (`USD`, `en-US`) `Market` profiles, locale price parsing, and retailer native-ID canonicalization.
- **FR-002**: System MUST provide permitted regional `Source` adapters (official APIs/public feeds) routed via the Egress HTTP Gateway with offline fixtures.
- **FR-003**: System MUST support multi-handle `(Market, Niche, Kind)` TOML routing and localized `Formatter` templates without modifying core domain rules.
- **FR-004**: System MUST provide non-Telegram `Publisher` adapter(s) conforming to the `Publisher` port (`publish` + `edit`).

### Clarifications Resolved & Open Architectural Decisions
- **Resolved via ADRs**: Target markets & benchmark retailers (ADR 0010), permitted sources only (ADR 0003), TOML-only routing config (ADR 0001, ADR 0010), `Publisher` Two-Phase contract (ADR 0008).
- **Open Architectural Decisions (require owner `decision:` issues)**:
  1. `decision: Non-Telegram Publisher platforms and delivery SDKs for US/EU markets (v0.5.0)` — blocks non-Telegram `Publisher` adapter implementation.

## Success Criteria
- **SC-001**: Multi-market end-to-end integration test routes BR, PT, EU, and US synthetic offers cleanly with zero currency leakage and zero core domain changes.
- **SC-002**: All new regional `Source` and `Publisher` adapters pass port contract tests 100% offline.
