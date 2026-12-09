# 0008. Configurable Niches, Two-Phase Publication, and AI/ML Training Track

- **Date:** 2026-12-09
- **Status:** Accepted

## Context

The user wants every **Offer** classified into topical **Niches** and cleanly formatted for its destination, while keeping delivery latency as close to zero as possible on personal resale and price-bug alerts (where seconds determine whether stock is still available). At the same time, the user wants hands-on experience training real machine learning models and working with LLMs as a portfolio highlight, and noted that published messages can be edited in place after initial delivery.

## Decision

1. **External niche taxonomy and decoupled formatters (`v0.1.0`):** Define **Niche** rules (keywords, brands, exclusions) in external TOML configuration rather than hardcoding them; keep message rendering inside a dedicated `Formatter` component decoupled from domain rules.
2. **Two-Phase Publication contract on `Publisher` (`publish` + `edit`):** Model the `Publisher` port with two operations from `v0.1.0`:
   - **Phase 1 — Immediate `publish` (milliseconds):** Deliver the deterministic essentials immediately (link, price, coupon, rule/ML niche, **Seller Reliability**, and resale/bug alert) and return a `publication_id`.
   - **Phase 2 — Asynchronous `edit` (seconds later, optional):** Once slower enrichment finishes (such as LLM summary/copy refinement, structured metadata enrichment, or stock/edit signals observed from source channels), update the published message in place via `edit(publication_id, update)` without adding a single millisecond of delay to the initial link drop.
3. **Three-stage AI & ML training track behind the `NicheClassifier` port (`v0.3.0`+):**
   - **Stage 1 (`v0.1.0`):** Deterministic TOML rule classifier (~0 ms latency, 100% predictable).
   - **Stage 2 (`v0.3.0`+):** Locally trained supervised ML classifier (e.g., TF-IDF + linear model via `scikit-learn`) trained on labeled offers (also applicable to comment-signal classification such as out-of-stock vs. sarcasm), executing offline in under 5 ms with zero API cost. Training scripts, evaluation code, and a small synthetic dataset live in the public repository; real collected posts and privately trained weights stay in the private repository.
   - **Stage 3 (`v0.3.0`+):** Optional LLM adapter strictly **outside the critical latency path** — used for asynchronous Phase 2 post edits, copy rewriting for public channels, offline pre-labeling to accelerate ML dataset curation, and comparative evaluation.
   - Publish a reproducible benchmark comparing **Rules vs. Trained ML vs. LLM** on F1-score, confusion matrix, p95 latency, and cost.

**User rationale:** Preserve minimum latency for personal resale and price bugs by publishing the link first and editing asynchronously after LLM analysis, while building genuine supervised ML training and comparative LLM evaluation behind clean ports for learning and portfolio value.

## Considered Options

- **Hardcoded niche list in Python code:** Rejected because it couples personal channel strategy to the public engine and forces code changes for every new niche.
- **Synchronous LLM classification in the critical path from `v0.1.0`:** Rejected because API latency (seconds) causes missed stock on fast resale/bug deals and introduces cost and non-determinism into core tests.
- **LLM only (no supervised ML training):** Rejected because training and evaluating a lightweight local model is a key learning and career differentiator.
- **Supervised ML only (no LLM):** Rejected because asynchronous LLM enrichment and public-channel copywriting add clear value once decoupled via Two-Phase Publication.

## Consequences

- `Publisher` adapters must support returning a publication identifier and gracefully handling or no-oping `edit` when a target platform does not support editing.
- The `v0.1.0` core remains 100% deterministic, offline, and fast, while `v0.3.0`+ adds measurable ML and LLM adapters without altering domain contracts.
