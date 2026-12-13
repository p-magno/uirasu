# 0010. Incremental Release Roadmap (v0.1 to v0.4) and International Expansion

- **Date:** 2026-12-09
- **Status:** Accepted
- **Amended by:** ADR 0042

## Context

The full scope of `uirasu` spans a pure domain core, resale radar, historical anomaly detection, an egress HTTP gateway, official retail APIs, supervised ML training, asynchronous LLM enrichment, affiliate link generation, and international expansion across Brazil, Portugal, Europe, and the United States — including separate channels/handles per `(Market, Niche)`. Building everything before the first release would stall delivery and obscure incremental engineering discipline. At the same time, hardcoding a single currency (`BRL`) or single destination in `v0.1.0` would force costly refactoring when expanding internationally.

## Decision

Adopt a four-milestone incremental release plan while keeping multi-currency and multi-destination seams cheap and clean from `v0.1.0`:

- **`v0.1.0` — Quality Pipeline, Pure Domain Core, and End-to-End Curated Resale Flow:**
  - Quality pipeline from the first PRs (GitHub Actions CI, Ruff, pytest, coverage.py, SonarQube Cloud quality gate, `pip-audit`, Dependabot, `SECURITY.md`, `AI-USAGE.md`, `CHANGELOG.md`, squash-merge convention).
  - Pure domain model already prepared with **`Money(amount: Decimal, currency: str)`** (ISO 4217) and **`Market` / `Locale`** (country, currency, locale-aware price parsing).
  - Offer normalizer (price, coupon, store, **Canonical URL** stripping), cascading `ProductKey`, deduplication, TOML **Niche** classifier, three-level **Seller Reliability**, **Promotion vs. Possible Price Bug** classification, curated **Net Margin** resale radar, decoupled formatter, `(Market, Niche, Kind)` **Routing Rules**, and ports (`Source`, `Publisher` with `publish` + `edit`, `NicheClassifier`, `OfferRepository`).
  - Runnable out of the box with `ExampleSource` + `TerminalPublisher` and sample TOML configuration.
- **`v0.2.0` — Price History, Continuous Product Discovery, Anomaly Detection, and Egress HTTP Gateway:**
  - SQLite price-history persistence automatically recording **Discovered Products** observed across monitored channels.
  - Historical price anomaly detector (completing the hybrid resale radar of ADR 0004 while excluding **Possible Price Bugs** from historical baselines per ADR 0005).
  - Dedicated legitimate Egress HTTP Gateway / Proxy module (ADR 0003: per-domain rate limiting, `robots.txt`, `ETag` caching, SSRF-safe redirect resolution, observability).
- **`v0.3.0` — Official APIs, EAN/GTIN Identity, AI/ML Track, Two-Phase Enrichment, and Affiliates:**
  - First official retail API adapters (Shopee Affiliate Open API, Awin Offers API, Amazon Creators API once eligible).
  - Cross-store EAN/GTIN unification layer on top of `ProductKey` (ADR 0007).
  - Supervised ML training pipeline (`NicheClassifier` + comment signals) + asynchronous Phase 2 LLM enrichment via `Publisher.edit` + published benchmark (Rules vs. Trained ML vs. LLM) (ADR 0008).
  - `Affiliator` adapters strictly gated to `third_party` destinations (ADR 0006).
- **`v0.4.0` — Multi-Region & International Expansion (PT, EU, US) and Multi-Channel Routing:**
  - Regional source adapters and locale-specific normalizers/templates covering major recurring retailers identified from international benchmarks:
    - **US (`USD`, `en-US`):** Amazon US, Walmart, Target, Best Buy, Newegg, B&H, Costco (benchmarks: Slickdeals, `@Wario64`, `r/buildapcsales`, `r/gamedeals`, real-time Discord servers).
    - **EU (`EUR`/`GBP`):** Amazon ES/DE/FR/UK, MediaMarkt, PcComponentes, Alternate, Currys, Argos, Zalando (benchmarks: Pepper Media ecosystem — Chollometro, mydealz, Dealabs, HotUKDeals — plus niche Telegram channels).
    - **Portugal (`EUR`, `pt-PT`):** Amazon ES, Worten, PCDIGA, Fnac, Globaldata, Radio Popular (benchmarks: Zwame, KuantoKusta, local Telegram deal channels).
  - Additional `Publisher` adapters for non-Telegram dominant ecosystems (such as Discord webhooks and X for the US market).
  - Multi-group / multi-handle routing by `(Market, Niche)` (e.g., `@uirasu_tech`, `@uirasu_us_tech`, `@uirasu_pt_tech`, dedicated bug/resale channels) configured entirely in TOML.

**User rationale:** Ship a clean, runnable, zero-I/O `v0.1.0` core quickly to validate personal resale and showcase engineering quality, while embedding `Money`, `Market`, and `(Market, Niche)` routing upfront so `v0.4.0` international expansion requires adding adapters and configs rather than rewriting the core.

## Considered Options

- **Include SQLite price history and anomaly detection in `v0.1.0`:** Rejected because mixing pure domain rules with database persistence delays the first public milestone and bloats early PRs.
- **Minimal `v0.1.0` without niches, seller reliability, bug separation, or formatting:** Rejected because those rules are central to daily usability and belong in the initial domain model.
- **Hardcode `BRL` / Brazil until `v0.3.0` and refactor later:** Rejected because introducing `Money` and `Market` in `v0.1.0` costs only a few lines and prevents rewriting tests, parsers, and storage schemas before `v0.4.0`.

## Consequences

- Every milestone maps cleanly to a GitHub Milestone populated with small, dependency-ordered issues generated in the next phase (GitHub Spec Kit).
- Each release remains independently verifiable via the quality pipeline (`pytest`, Ruff, coverage, SonarQube Cloud, `mutmut`, Hypothesis, sabotage tests).
