# Feature Specification: v0.1.0 — Quality Pipeline, Pure Domain Core, and Curated Resale Flow

**Feature Branch**: `001-v0-1-domain-core-and-quality-pipeline`  
**Created**: 2026-12-09  
**Status**: Clarified (grounded in `GLOSSARY.md` and ADRs 0001–0010)  
**Milestone**: `v0.1.0`

## User Scenarios & Testing

### User Story 1 — Quality Pipeline & Repository Governance from Day One (Priority: P1)
As the repository owner and portfolio reviewer, I want every pull request to run automated lint, tests, coverage, dependency audits, SonarQube Cloud quality gate, mutation/sabotage/property checks, security policy, truthful badges, and MkDocs documentation so engineering quality is enforced from the first code PR.

**Why this priority**: Establishes non-negotiable quality gates before any domain code lands (Constitution Principle V & Quality Pipeline).

**Independent Test**: Open a PR with a trivial smoke test and verify GitHub Actions CI (Ruff, pytest, coverage XML, pip-audit), SonarQube quality gate, Dependabot config, MkDocs build, and `SECURITY.md`/`AI-USAGE.md`/`CHANGELOG.md`/`LICENSE` are active and green.

**Acceptance Scenarios**:
1. **Given** a PR touching `src/uirasu`, **When** GitHub Actions runs, **Then** Ruff lint/format, `pytest`, `coverage.py` XML, `pip-audit`, and SonarQube Cloud quality gate all execute and fail the PR on any violation.
2. **Given** the repository root, **When** inspected by a reviewer, **Then** `LICENSE` and `README.md` accurately declare **All Rights Reserved (source-available)** with truthful badges only (ADR 0002).
3. **Given** the manual/scheduled mutation workflow, **When** executed, **Then** `mutmut` enforces >=70% mutation score on domain modules and >=50% on non-domain modules, storing the report as an artifact.

---

### User Story 2 — Deterministic Offer Normalization, Canonical URL, and Cascading Product Key (Priority: P1)
As an operator ingesting raw offers, I want each incoming `Offer` normalized with exact `Money` (`Decimal` + ISO 4217), `Market`/`Locale`-aware price parsing, stripped `Canonical URL`, cascading `Product Key`, and time-window deduplication so downstream pricing and routing operate on clean, unambiguous domain objects.

**Why this priority**: Every classification, margin calculation, and routing decision depends on normalized `Offer`, `Money`, `CanonicalUrl`, and `ProductKey`.

**Independent Test**: Feed raw multi-locale offer payloads (BRL, USD, EUR) with tracking/affiliate query parameters and duplicate entries into the normalizer and deduplicator with zero I/O; assert exact `Decimal` amounts, stripped URLs, native-ID-first `ProductKey`, and deduplication hits.

**Acceptance Scenarios**:
1. **Given** a raw URL containing `utm_*`, `ref`, or third-party affiliate tags (`tag`, `promoter_id`, `awinmid`), **When** canonicalized, **Then** `CanonicalUrl` strips tracking/affiliate parameters and preserves the clean product address (ADR 0006).
2. **Given** an offer with a retailer native ID (e.g., Amazon ASIN, Mercado Livre MLB, Shopee shop/item), **When** `ProductKey` is resolved, **Then** it uses the native ID; otherwise it falls back to a deterministic normalized title signature preserving model/capacity tokens (ADR 0007).
3. **Given** two offers with identical `(ProductKey, Money)` within the configured deduplication window, **When** processed, **Then** the second offer is flagged as a duplicate.

---

### User Story 3 — Niche Classification, Seller Reliability, and Promotion vs. Possible Price Bug (Priority: P1)
As a deal evaluator, I want offers classified into external TOML-configured `Niches`, evaluated into three explicit `Seller Reliability` levels (`verified`, `caution`, `unreported`), and separated into `Promotion` vs. `Possible Price Bug` so risky pricing errors and low-trust sellers are handled explicitly without corrupting data.

**Why this priority**: Core domain intelligence required for daily usability (ADR 0005, ADR 0008, ADR 0010).

**Independent Test**: Evaluate synthetic offers against sample TOML configs covering keyword/brand/exclusion niche rules, first-party vs. low-rated vs. metadata-less sellers, and extreme-discount or `"promobug"` offers; assert exact classifications and flags.

**Acceptance Scenarios**:
1. **Given** an offer whose source provides no seller metadata (e.g., Telegram post), **When** evaluated, **Then** `SellerReliability` is `unreported` (not discarded, carries verification reminder) (ADR 0005).
2. **Given** structured seller metrics below configured per-store thresholds, **When** evaluated, **Then** `SellerReliability` is `caution` with explicit reason and suppresses automatic resale alerts (ADR 0005).
3. **Given** an offer exceeding the extreme-discount threshold or containing explicit pricing-error signals, **When** classified, **Then** it is marked `Possible Price Bug`, flagged for exclusion from future historical baselines, and carries the physical-receipt warning (ADR 0004, ADR 0005).

---

### User Story 4 — Curated Net Margin Resale Radar & Self-Referral-Safe Routing (Priority: P1)
As a personal reseller, I want offers matched against TOML-configured `Curated Items` with exact `Decimal` `Net Margin` calculations (resale price minus purchase, shipping, and marketplace fees) and routed by `(Market, Niche, Kind)` to `personal` or `third_party` `Destinations` while strictly blocking affiliate rewriting on `personal` destinations.

**Why this priority**: Delivers the primary `v0.1.0` business value (resale before affiliates, ADR 0004) and enforces compliance by design (ADR 0006).

**Independent Test**: Run synthetic curated items and offers through the margin calculator, routing engine, decoupled `Formatter`, and `TerminalPublisher`; verify exact `Decimal` net margin, physical-receipt alert text, and structural refusal to pass `personal` destinations through any `Affiliator`.

**Acceptance Scenarios**:
1. **Given** a `Curated Item` with expected resale value, shipping, marketplace fee percentage, and minimum target `Net Margin`, **When** a matching `Offer` beats the threshold (and is not `caution`), **Then** it is flagged as a `Resale Opportunity` with exact `Money` and percentage `Net Margin` (ADR 0004).
2. **Given** a `Destination` of ownership `personal`, **When** routed for publication, **Then** it MUST receive only the `CanonicalUrl` and MUST raise/reject any attempt to apply an `Affiliator` (ADR 0006).
3. **Given** a `Source` not opted in for `third_party` republication in TOML, **When** routed, **Then** it is never dispatched to `third_party` destinations (ADR 0006).

---

### User Story 5 — Ports, Plugin Entry Points, and Zero-Credential Out-of-the-Box Demo (Priority: P2)
As a reviewer or private-repo integrator, I want clean domain ports (`Source`, `Publisher` with `publish` + `edit`, `NicheClassifier`, `OfferRepository`), Python `entry_points` plugin discovery, and a runnable `ExampleSource` + `TerminalPublisher` demo using sample TOML configs so the engine runs locally with zero credentials.

**Why this priority**: Validates the hexagonal architecture and public/private boundary (ADR 0001, ADR 0008).

**Independent Test**: Install `uirasu` in a clean virtualenv and execute the demo command with bundled sample TOML configs; verify end-to-end offer ingestion, evaluation, formatting, Phase 1 `publish`, and Phase 2 `edit` output on stdout with zero network calls or secrets.

### Edge Cases
- Currency mismatch between `Offer.price` and `CuratedItem.expected_resale_price` MUST raise an explicit domain error (never silently add/subtract different currencies).
- Zero or negative prices MUST be rejected during `Offer` normalization.
- Malformed or unsupported URL schemes (non-`http`/`https`) MUST be rejected by `CanonicalUrl`.
- Missing optional TOML sections MUST fail fast with clear validation errors referencing the config key.
- `TerminalPublisher.edit` on an unknown `publication_id` MUST handle gracefully without crashing the pipeline.

## Requirements

### Functional Requirements
- **FR-001**: System MUST model `Money(amount: Decimal, currency: str)` with ISO 4217 validation and currency-safe arithmetic.
- **FR-002**: System MUST model `Market` (country, currency, locale) and support locale-aware price parsing (e.g., `1.299,90` in `pt-BR` and `1,299.90` in `en-US`).
- **FR-003**: System MUST canonicalize URLs by stripping tracking/affiliate parameters and extracting native retailer IDs where recognized.
- **FR-004**: System MUST compute cascading `ProductKey` (native store ID -> normalized title signature preserving model/capacity tokens) and support curated multi-key aliases.
- **FR-005**: System MUST deduplicate offers by `(ProductKey, Money, time_window)`.
- **FR-006**: System MUST load niches, seller thresholds, curated items, routing rules, and per-source republication policies from TOML via stdlib `tomllib`.
- **FR-007**: System MUST classify `SellerReliability` into `verified`, `caution`, or `unreported`.
- **FR-008**: System MUST classify offers as `Promotion` or `PossiblePriceBug` (with historical-baseline exclusion flag and physical-receipt warning).
- **FR-009**: System MUST calculate exact `Decimal` `NetMargin` and flag `ResaleOpportunity` for matching `CuratedItem`s (suppressed when seller is `caution`).
- **FR-010**: System MUST route offers by `(Market, Niche, Kind)` and structurally enforce the self-referral guard (`personal` destinations receive `CanonicalUrl` only).
- **FR-011**: System MUST define ports (`Source`, `Publisher` with `publish` + `edit`, `NicheClassifier`, `OfferRepository`, `Affiliator`) and discover external plugins via Python `entry_points`.
- **FR-012**: System MUST ship `ExampleSource`, `TerminalPublisher`, decoupled `Formatter`, and sample TOML configs runnable offline with zero credentials.

### Clarifications Resolved & Open Architectural Decisions
- **Resolved via ADRs 0001–0010**: Language (English), License (All Rights Reserved), Config format (TOML via `tomllib`), Monetary type (`Decimal`), Plugin mechanism (`entry_points`), Quality toolchain (Ruff, pytest, coverage.py, SonarQube Cloud, mutmut, Hypothesis, pip-audit, Dependabot, MkDocs Material).
- **Open Architectural Decisions (require owner `decision:` issues before implementing dependent tasks)**:
  1. `decision: Python packaging build backend and dependency management (v0.1.0)` — blocks `pyproject.toml` packaging setup and CI install commands.
  2. `decision: Monthly DORA metrics collection and reporting approach (v0.1.0)` — blocks the DORA metrics workflow issue.

## Success Criteria
- **SC-001**: `pytest` passes 100% offline with zero network calls and >=90% line/branch coverage on `src/uirasu/domain`.
- **SC-002**: `mutmut` achieves >=70% mutation score on domain modules and >=50% on remaining modules.
- **SC-003**: 100% of curated sabotage defects in `tests/sabotage/` are caught by the test suite.
- **SC-004**: `Hypothesis` property tests pass across `Money`, `CanonicalUrl`, `ProductKey`, `NetMargin`, and locale price parsing.
- **SC-005**: SonarQube Cloud quality gate passes on `main`; `pip-audit` reports zero known vulnerabilities.
- **SC-006**: Out-of-the-box demo runs cleanly in <1 second with zero secrets.
