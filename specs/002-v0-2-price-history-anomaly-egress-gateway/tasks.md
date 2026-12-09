---
description: "Vertical-slice TDD tasks for uirasu v0.2.0"
---

# Tasks: v0.2.0 — Price History, Continuous Product Discovery, Anomaly Detection, and Egress HTTP Gateway

**Input**: `specs/002-v0-2-price-history-anomaly-egress-gateway/{spec.md,plan.md}`  
**Milestone**: `v0.2.0`

## Phase 0: Architectural Decisions (Owner Approval Required)

- [x] D003 [DECISION] Choose async HTTP client library and RFC 9309 `robots.txt` parser for the Egress HTTP Gateway → ADR 0015
- [x] D004 [DECISION] Choose SQLite schema migration strategy for price history persistence → ADR 0014

## Phase 1: SQLite Price History & Continuous Product Discovery

- [ ] T023 [US1] Define `PriceHistoryRepository` port and contract tests (`src/uirasu/ports/price_history.py`, `tests/contract/test_price_history_port.py`)
- [ ] T024 [US1] Implement SQLite schema, migrations, and `SqlitePriceHistoryRepository` recording `DiscoveredProduct`s and isolating `PossiblePriceBug` outliers (`src/uirasu/adapters/sqlite_repository.py`) *(blocked by D004, depends on T023)*

## Phase 2: Historical Price Anomaly Detection (Hybrid Resale Radar)

- [ ] T025 [US2] Implement historical price anomaly detector (clean median baseline, `min_samples` guard, currency isolation, `caution` suppression) (`src/uirasu/domain/anomaly.py`) with unit, `Hypothesis`, and sabotage tests *(depends on T023)*
- [ ] T026 [US2] Wire hybrid resale radar (curated `NetMargin` + historical anomaly detector) into core pipeline and TOML config *(depends on T024, T025)*

## Phase 3: Legitimate Egress HTTP Gateway / Proxy Module

- [ ] T027 [US3] Define `HttpClient` and `UrlResolver` ports and contract tests (`src/uirasu/ports/http_client.py`)
- [ ] T028 [US3] Implement SSRF-safe host/IP validator and bounded redirect policy (`src/uirasu/gateway/ssrf.py`) with unit, `Hypothesis`, and sabotage tests *(depends on T027)*
- [ ] T029 [US3] Implement per-domain rate limiter, `Retry-After` handler, and `ETag`/`If-None-Match` cache (`src/uirasu/gateway/rate_limit.py`, `src/uirasu/gateway/cache.py`) with unit tests *(depends on T027)*
- [ ] T030 [US3] Implement RFC 9309 `robots.txt` policy guard, structured latency/error metrics, and composed `EgressHttpGateway` + shortener-to-`CanonicalUrl` resolver (`src/uirasu/gateway/robots.py`, `src/uirasu/gateway/metrics.py`, `src/uirasu/gateway/client.py`) with local HTTP server integration tests *(blocked by D003, depends on T028, T029)*
- [ ] T031 [US3] Document local `mitmproxy` inspection workflow and gateway observability metrics in MkDocs (`docs/egress-gateway.md`) *(depends on T030)*
