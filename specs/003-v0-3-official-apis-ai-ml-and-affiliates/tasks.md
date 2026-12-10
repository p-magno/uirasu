---
description: "Vertical-slice TDD tasks for uirasu v0.3.0"
---

# Tasks: v0.3.0 — Official APIs, EAN/GTIN Identity, AI/ML Track, Two-Phase Enrichment, and Affiliates

**Input**: `specs/003-v0-3-official-apis-ai-ml-and-affiliates/{spec.md,plan.md}`  
**Milestone**: `v0.3.0`

## Phase 0: Architectural Decisions (Owner Approval Required)

- [x] D005 [DECISION] Choose supervised ML library and safe model serialization format for `NicheClassifier` and comment-signal classification → ADR 0019
- [x] D006 [DECISION] Choose LLM provider and SDK for asynchronous Phase 2 enrichment and comparative benchmark → ADR 0020

## Phase 1: Cross-Store EAN/GTIN Identity & Official Retail APIs

- [ ] T032 [US1] Extend `ProductKey` with validated EAN-13/GTIN-14 cross-store precedence (`src/uirasu/domain/product_key.py`) with unit and `Hypothesis` check-digit tests
- [ ] T033 [US1] Implement Shopee Affiliate Open API `Source` adapter over `HttpClient` port with structured `SellerReliability` mapping and offline fixtures (`src/uirasu/sources/shopee_api.py`)
- [ ] T034 [US1] Implement Awin Offers API `Source` adapter over `HttpClient` port with offline fixtures (`src/uirasu/sources/awin_api.py`)
- [ ] T035 [US1] Implement Amazon Creators API `Source` adapter (eligibility-gated) over `HttpClient` port with offline fixtures (`src/uirasu/sources/amazon_creators_api.py`)

## Phase 2: Supervised ML Track & Two-Phase Async LLM Enrichment

- [ ] T036 [US2] Create synthetic labeled dataset and training/evaluation pipeline for supervised `NicheClassifier` and comment-signal classification (`data/synthetic/`, `src/uirasu/ml/`) with <5 ms offline inference tests *(blocked by D005)*
- [ ] T037 [US3] Implement `AsyncEnricher` port, optional async Phase 2 LLM enrichment adapter, and non-blocking `Publisher.edit` dispatcher (`src/uirasu/enrichment/`) with latency-isolation and timeout-fallback tests *(blocked by D006)*
- [ ] T038 [US2] Build reproducible benchmark comparing Rules vs. Trained ML vs. LLM (F1-score, confusion matrix, p95 latency, cost) and publish results guide in MkDocs (`src/uirasu/ml/benchmark.py`, `docs/ml-benchmark.md`) *(blocked by D005, D006; depends on T036, T037)*

## Phase 3: Affiliates Strictly Gated to Third-Party Destinations

- [ ] T039 [US4] Implement `Affiliator` adapters (Shopee, Awin, Amazon) and end-to-end `third_party`-only routing integration with self-referral sabotage tests (`src/uirasu/affiliators/`, `tests/sabotage/`)
