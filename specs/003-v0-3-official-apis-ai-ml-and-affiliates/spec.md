# Feature Specification: v0.3.0 — Official APIs, EAN/GTIN Identity, AI/ML Track, Two-Phase Enrichment, and Affiliates

**Feature Branch**: `003-v0-3-official-apis-ai-ml-and-affiliates`  
**Created**: 2026-12-09  
**Status**: Clarified (grounded in `GLOSSARY.md` and ADRs 0006–0008, 0010)  
**Milestone**: `v0.3.0`

## User Scenarios & Testing

### User Story 1 — Official Retail API Source Adapters & EAN/GTIN Cross-Store Identity (Priority: P1)
As an operator moving beyond Telegram-only sources, I want official retail API adapters (Shopee Affiliate Open API, Awin Offers API, and Amazon Creators API once eligible) routed through the `v0.2.0` Egress HTTP Gateway, plus an EAN/GTIN unification layer on `ProductKey` so identical physical products unify across stores with structured `Seller Reliability` metrics.

**Why this priority**: Adds compliant structured retail data, seller scores, and cross-store identity (ADR 0003, ADR 0005, ADR 0007).

**Independent Test**: Run contract and fixture-based integration tests for each API adapter (zero live credentials required) and verify `Offer` normalization, `SellerReliability` (`verified`/`caution`), and EAN/GTIN `ProductKey` precedence over store-native IDs.

**Acceptance Scenarios**:
1. **Given** an API response containing a valid EAN-13/GTIN barcode, **When** `ProductKey` is resolved, **Then** EAN/GTIN takes higher precedence than the store-native ID, unifying identical products across retailers (ADR 0007).
2. **Given** a Shopee API listing with seller rating below configured store thresholds, **When** ingested, **Then** `SellerReliability` is `caution` and automatic resale alerts are suppressed (ADR 0005).

---

### User Story 2 — Supervised ML Niche & Comment-Signal Training Track + Benchmark (Priority: P1)
As a software engineer building practical ML skills, I want a reproducible supervised ML training and evaluation pipeline behind `NicheClassifier` (and comment-signal classification such as out-of-stock vs. sarcasm) using a synthetic public dataset, executing offline in <5 ms with zero API cost, plus a reproducible benchmark comparing **Rules vs. Trained ML vs. LLM** on F1-score, confusion matrix, p95 latency, and cost.

**Why this priority**: Delivers the hands-on ML training and comparative evaluation track defined in ADR 0008.

**Independent Test**: Run the training and evaluation CLI on the bundled synthetic dataset; verify model artifact serialization, <5 ms offline inference, and reproducible benchmark report generation.

**Acceptance Scenarios**:
1. **Given** the synthetic labeled dataset in the public repository, **When** the training pipeline runs, **Then** it outputs evaluation metrics (F1-score, confusion matrix) and loads behind the `NicheClassifier` port without modifying core domain code (ADR 0008).
2. **Given** real private datasets in the companion private repository, **When** trained locally, **Then** private weights remain strictly outside the public repository (ADR 0001, ADR 0008).

---

### User Story 3 — Asynchronous Phase 2 LLM Enrichment via Two-Phase Publication (Priority: P2)
As a deal publisher, I want an optional LLM enrichment adapter executing strictly **outside the critical latency path** to asynchronously refine copy or summarize context and update already-published messages via `Publisher.edit`, adding zero milliseconds to Phase 1 delivery.

**Why this priority**: Adds LLM value while preserving near-zero latency for personal resale and price bugs (ADR 0008).

**Independent Test**: Publish an offer through a mock `Publisher` with an artificial LLM delay; assert Phase 1 `publish` completes immediately (<5 ms) and Phase 2 `edit(publication_id, update)` executes asynchronously afterward (and degrades gracefully if LLM fails or times out).

---

### User Story 4 — Affiliator Adapters Strictly Gated to Third-Party Destinations (Priority: P2)
As a channel operator monetizing public audiences, I want `Affiliator` adapters (Shopee, Awin, Amazon) converting `Canonical URL`s into `Affiliate Link`s exclusively for `third_party` `Destinations`, while structurally guaranteeing `personal` destinations never receive affiliate links.

**Why this priority**: Enables monetization after resale radar maturity while preventing self-referral account suspension (ADR 0004, ADR 0006).

**Independent Test**: Route the same offer simultaneously to a `personal` destination and a `third_party` destination; assert `personal` receives `CanonicalUrl` untouched and `third_party` receives the generated `AffiliateLink`, with sabotage tests verifying the guard cannot be bypassed.

### Edge Cases
- Invalid EAN/GTIN check digits MUST be rejected and fall back to retailer native ID.
- LLM timeouts, rate limits (429), or errors in Phase 2 MUST NEVER fail or roll back Phase 1 publication (and must respect rate limits without circumvention).
- Missing affiliate credentials MUST cleanly disable the specific `Affiliator` adapter without breaking `personal` resale routing.

## Requirements

### Functional Requirements
- **FR-001**: System MUST provide official API `Source` adapters (Shopee Affiliate Open API, Awin Offers API, Amazon Creators API) using the `v0.2.0` `HttpClient` port and offline JSON fixtures for tests.
- **FR-002**: System MUST extend `ProductKey` with validated EAN/GTIN cross-store precedence (ADR 0007).
- **FR-003**: System MUST provide a reproducible supervised ML training/inference pipeline behind `NicheClassifier` (plus comment-signal classification) using synthetic public data (<5 ms inference).
- **FR-004**: System MUST provide an optional async Phase 2 LLM enrichment worker invoking `Publisher.edit` strictly off the Phase 1 latency path.
- **FR-005**: System MUST provide a reproducible benchmark script comparing Rules vs. Trained ML vs. LLM (F1, confusion matrix, p95 latency, cost).
- **FR-006**: System MUST implement `Affiliator` adapters (Shopee, Awin, Amazon) strictly gated to `third_party` destinations (ADR 0006).

### Clarifications Resolved & Open Architectural Decisions
- **Resolved via ADRs**: Official APIs only (ADR 0003), EAN/GTIN precedence (ADR 0007), Three-stage AI/ML architecture & Two-Phase Publication (ADR 0008), Self-referral guard (ADR 0006).
- **Open Architectural Decisions (require owner `decision:` issues)**:
  1. `decision: Supervised ML library and safe model serialization format for NicheClassifier (v0.3.0)` — blocks ML training/inference adapter.
  2. `decision: LLM provider and SDK for asynchronous Phase 2 enrichment and benchmark (v0.3.0)` — blocks LLM enrichment adapter and benchmark LLM runner.

## Success Criteria
- **SC-001**: Phase 1 `publish` latency remains <5 ms even when Phase 2 LLM enrichment takes >2 seconds or fails.
- **SC-002**: Local ML `NicheClassifier` inference executes in <5 ms per offer offline.
- **SC-003**: Sabotage tests confirm `personal` destinations never receive an `AffiliateLink` under any routing combination.
