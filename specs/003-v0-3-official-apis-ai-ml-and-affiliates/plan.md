# Implementation Plan: v0.3.0 — Official APIs, EAN/GTIN Identity, AI/ML Track, Two-Phase Enrichment, and Affiliates

**Branch**: `003-v0-3-official-apis-ai-ml-and-affiliates` | **Date**: 2026-12-09 | **Spec**: [spec.md](./spec.md)

## Summary

Integrate official retail API `Source` adapters (Shopee, Awin, Amazon) over the `v0.2.0` Egress HTTP Gateway, add EAN/GTIN cross-store unification to `ProductKey`, implement the supervised ML training track (`NicheClassifier` + comment signals) and asynchronous Phase 2 LLM enrichment (`Publisher.edit`) with a reproducible Rules vs. ML vs. LLM benchmark, and add `third_party`-gated `Affiliator` adapters.

## Technical Context

- **Language/Version**: Python 3.11+
- **Primary Dependencies**: `scikit-learn` + `skops` in optional `[ml]` extra (ADR 0019); provider-agnostic `AsyncEnricher` + OpenAI-compatible HTTP adapter over the `v0.2.0` Egress HTTP Gateway (ADR 0015, ADR 0020); pure-Python `ModelRouter`, SQLite/in-memory cache, and `BudgetGuard` behind a port (ADR 0021); official Python `mcp` SDK over `stdio` in optional `[mcp]` extra (ADR 0022); `TelemetryPort` + OpenTelemetry Python SDK with optional Langfuse and Arize Phoenix OTLP exporters in optional `[observability]` extra (ADR 0023).
- **Storage**: SQLite (`v0.2.0`) + local model artifacts (synthetic in repo tests; real weights in private repo).
- **Testing**: `pytest` (fixture-driven API contract tests, async Phase 2 tests, ML pipeline tests, self-referral sabotage tests), `Hypothesis` (EAN/GTIN check-digit validation), `mutmut`.

## Constitution Check

- [x] Official APIs only via Egress HTTP Gateway; zero scraping or credential leakage (ADR 0001, ADR 0003)
- [x] Self-referral guard enforced across all `Affiliator` adapters (ADR 0006)
- [x] LLM strictly outside Phase 1 critical path (ADR 0008)
- [x] ML library/serialization (`D005`) and LLM provider/SDK (`D006`) deferred to owner `decision:` issues (Principle VI)

## Project Structure

```text
src/uirasu/
├── domain/
│   └── product_key.py         # Extended with validated EAN/GTIN precedence
├── sources/
│   ├── shopee_api.py          # Shopee Affiliate Open API adapter
│   ├── awin_api.py            # Awin Offers API adapter
│   └── amazon_creators_api.py # Amazon Creators API adapter
├── ml/
│   ├── dataset.py             # Synthetic dataset loader & split utilities
│   ├── train.py               # Supervised ML training & evaluation pipeline
│   ├── classifier.py          # ML NicheClassifier & comment-signal adapter
│   └── benchmark.py           # Rules vs. ML vs. LLM reproducible benchmark
├── enrichment/
│   ├── port.py                # AsyncEnricher protocol
│   ├── llm_adapter.py         # Optional async LLM enricher (Phase 2)
│   └── worker.py              # Non-blocking Phase 2 Publisher.edit dispatcher
└── affiliators/
    ├── shopee.py              # Shopee Affiliator adapter
    ├── awin.py                # Awin Affiliator adapter
    └── amazon.py              # Amazon Affiliator adapter

data/synthetic/                # Small synthetic labeled dataset for public ML tests/benchmark
```

## Complexity Tracking

No constitution violations. Optional ML and LLM dependencies will be packaged as extras in `pyproject.toml` so the `v0.1.0` core remains lightweight.
