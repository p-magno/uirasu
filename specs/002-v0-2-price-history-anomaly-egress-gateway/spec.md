# Feature Specification: v0.2.0 — Price History, Continuous Product Discovery, Anomaly Detection, and Egress HTTP Gateway

**Feature Branch**: `002-v0-2-price-history-anomaly-egress-gateway`  
**Created**: 2026-12-09  
**Status**: Clarified (grounded in `GLOSSARY.md` and ADRs 0003–0007, 0010)  
**Milestone**: `v0.2.0`

## User Scenarios & Testing

### User Story 1 — SQLite Price History & Continuous Product Discovery (Priority: P1)
As a deal analyst, I want every `Offer` observed from any `Source` automatically recorded in SQLite under its `ProductKey` as a `Discovered Product` (preserving `Money` currency and timestamp), while isolating `Possible Price Bug` records from clean baseline calculations so historical medians stay trustworthy.

**Why this priority**: Unlocks historical reference pricing and continuous discovery without manual curation (ADR 0004, ADR 0005).

**Independent Test**: Persist synthetic multi-store offers (including normal promotions and `Possible Price Bug` outliers) to an ephemeral SQLite database; verify `DiscoveredProduct` registration, deduplication persistence, and that baseline median queries exclude flagged price bugs.

**Acceptance Scenarios**:
1. **Given** an offer for a `ProductKey` never seen before, **When** ingested, **Then** a `Discovered Product` record and its first price observation are persisted in SQLite.
2. **Given** 10 historical observations where 1 is flagged `Possible Price Bug`, **When** computing the product's clean baseline median, **Then** the outlier is excluded (ADR 0005).

---

### User Story 2 — Historical Price Anomaly Detection (Hybrid Resale Radar) (Priority: P1)
As a personal reseller, I want the engine to flag steep statistical price drops below a `Discovered Product`'s clean historical baseline as `Resale Opportunities` (even when not in the curated watchlist), while suppressing `caution` sellers and preserving the physical-receipt warning.

**Why this priority**: Completes the hybrid resale radar defined in ADR 0004.

**Independent Test**: Seed SQLite with clean historical prices for an uncurated product, feed an anomalous low-price offer, and assert `ResaleOpportunity` (or `PossiblePriceBug` for extreme drops) is emitted with reference baseline statistics; verify `caution` sellers are suppressed.

**Acceptance Scenarios**:
1. **Given** a `Discovered Product` with at least `min_samples` clean observations in the same currency, **When** a new offer drops below the configured anomaly threshold, **Then** it is flagged as a `Resale Opportunity` referencing the clean historical baseline.
2. **Given** fewer than `min_samples` observations, **When** evaluated, **Then** anomaly detection abstains gracefully (no false-positive alert).

---

### User Story 3 — Legitimate Egress HTTP Gateway & SSRF-Safe Redirect Resolution (Priority: P1)
As a networking-focused engineer, I want all outbound HTTP requests (public feeds, official APIs, and link-shortener resolution into `CanonicalUrl`) to pass through a modular Egress HTTP Gateway behind an `HttpClient` port that enforces per-domain rate limiting, `robots.txt` (RFC 9309), `Retry-After`, `ETag` caching, SSRF-safe redirect checks, and structured latency/error metrics.

**Why this priority**: Core architectural showcase and compliance boundary required before `v0.3.0` official APIs (ADR 0003, ADR 0006).

**Independent Test**: Run deterministic integration tests against a local mock HTTP server verifying rate-limit throttling, `Retry-After` backoff, `robots.txt` disallow enforcement, `ETag`/`304 Not Modified` caching, SSRF blocking of `127.0.0.1`/`169.254.169.254`/`10.0.0.0/8` redirects, max redirect hops, and structured metrics emission.

**Acceptance Scenarios**:
1. **Given** a shortened URL that redirects to a private IP (`127.0.0.1`, `10.x.x.x`, `169.254.x.x`, `::1`), **When** resolved by the Egress HTTP Gateway, **Then** the request is blocked with an explicit SSRF security error before connecting (ADR 0003).
2. **Given** a target path disallowed by the host's `robots.txt`, **When** requested via the gateway, **Then** the request is denied without fetching the disallowed URL.
3. **Given** a cached `ETag` for a URL and a `304 Not Modified` response, **When** re-requested, **Then** the cached body is returned and cache-hit telemetry is recorded.

### Edge Cases
- DNS rebinding or IPv6-mapped IPv4 loopback (`::ffff:127.0.0.1`) MUST be caught by the SSRF guard.
- Currency changes on the same `ProductKey` MUST NOT be mixed into a single baseline calculation.
- Redirect loops or chains exceeding `max_hops` MUST terminate cleanly with a typed error.
- HTTP 403/CAPTCHA responses MUST NEVER trigger bypass/evasion retries (ADR 0003).

## Requirements

### Functional Requirements
- **FR-001**: System MUST persist `DiscoveredProduct` and price observations in SQLite behind `OfferRepository` / `PriceHistoryRepository` ports.
- **FR-002**: System MUST exclude `PossiblePriceBug` observations from clean historical baseline calculations.
- **FR-003**: System MUST detect historical price anomalies against configurable `min_samples` and drop thresholds in TOML, completing the hybrid resale radar.
- **FR-004**: System MUST define an `HttpClient` / `UrlResolver` port and implement the Egress HTTP Gateway adapter.
- **FR-005**: Egress HTTP Gateway MUST enforce per-domain rate limits, `Retry-After`, `robots.txt` (RFC 9309), `ETag`/`If-None-Match` caching, SSRF IP/CIDR blocking, bounded redirect hops, and structured latency/error metrics.
- **FR-006**: System MUST document local `mitmproxy` inspection setup for development debugging (ADR 0003).

### Clarifications Resolved & Open Architectural Decisions
- **Resolved via ADRs**: Storage engine (`sqlite3`), permitted-sources-only policy (no 403/CAPTCHA evasion), `mitmproxy` for local dev inspection, `PossiblePriceBug` historical isolation.
- **Open Architectural Decisions (require owner `decision:` issues)**:
  1. `decision: Async HTTP client library and RFC 9309 robots.txt parser for the Egress HTTP Gateway (v0.2.0)` — blocks gateway adapter implementation.
  2. `decision: SQLite schema migration strategy for price history persistence (v0.2.0)` — blocks SQLite schema/repository implementation.

## Success Criteria
- **SC-001**: All gateway and SQLite tests run 100% locally with zero live internet calls.
- **SC-002**: SSRF sabotage tests confirm zero private/loopback/link-local requests escape the gateway.
- **SC-003**: Mutation score remains >=70% on anomaly detection and SSRF/baseline domain modules.
