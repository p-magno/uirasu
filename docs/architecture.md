# Architecture & Roadmap

Uirasu follows a hexagonal (ports-and-adapters) architecture designed to keep domain rules pure, deterministic, and independent of external I/O or private operational data.

## Hexagonal Flow

The pure domain core (`src/uirasu/domain/`) uses standard-library `dataclasses`, `Decimal`, and `typing.Protocol` ports, while edge adapters handle TOML configuration validation with Pydantic v2, persistence, HTTP egress, and external plugins ([ADR 0001](adr/0001-public-private-boundary-and-entry-points.md), [ADR 0013](adr/0013-dataclass-core-and-pydantic-at-the-edges.md)):

```text
Permitted Sources (official APIs, ExampleSource, or private entry_points plugins)
        │
        ▼
┌──────────────────────────────────────────────────────────────────────┐
│                         Pure Domain Core                             │
│                                                                      │
│  OfferNormalizer ──► CanonicalUrl + ProductKey ──► Deduplicator      │
│         │                                                            │
│         ├──► NicheClassifier (TOML rules; optional ML in v0.3.0)     │
│         ├──► SellerReliability (verified | caution | unreported)     │
│         ├──► Promotion vs. PossiblePriceBug                          │
│         └──► NetMargin Resale Radar (CuratedItem -> ResaleOpportunity)│
└──────────────────────────────────────────────────────────────────────┘
        │
        ▼
  Routing Rules (Market, Niche, Kind) + Self-Referral Guard (ADR 0006)
        │
        ├──► personal Destination    ──► CanonicalUrl ONLY ──► Publisher (publish / edit)
        └──► third_party Destination ──► Optional Affiliator ─► Publisher (publish / edit)
```

## Key Architectural Boundaries

- **Public/private extension seam:** External sources, publishers, and affiliators register via standard Python `entry_points` groups (`uirasu.sources`, `uirasu.publishers`, `uirasu.affiliators`), keeping private channel identifiers, credentials, and watchlists out of the public engine ([ADR 0001](adr/0001-public-private-boundary-and-entry-points.md)).
- **Compliance & safety invariants:**
  - Only permitted sources and a legitimate Egress HTTP Gateway (`aiohttp` + `protego` `robots.txt` compliance) are allowed — never 403, anti-bot, or CAPTCHA circumvention ([ADR 0003](adr/0003-permitted-sources-and-legitimate-egress-gateway.md), [ADR 0015](adr/0015-aiohttp-and-protego-for-the-egress-gateway.md)).
  - `personal` **Destinations** are structurally blocked from invoking any **Affiliator**, eliminating self-referral violations ([ADR 0006](adr/0006-canonical-url-and-affiliator-self-referral-guard.md)).
  - `Possible Price Bug` offers are isolated from historical baselines and tagged with cancellation/receipt warnings; `caution` sellers are suppressed from resale opportunities ([ADR 0005](adr/0005-promotion-vs-price-bug-and-seller-reliability.md)).
- **Two-Phase Publication:** Immediate deterministic alerts (`Publisher.publish`) followed by asynchronous in-place enrichment (`Publisher.edit`) keep deal alerts low-latency without blocking on slower AI or history lookups ([ADR 0008](adr/0008-niches-two-phase-publication-and-ai-training-track.md)).

## Incremental Release Roadmap

Uirasu is structured into four incremental milestones ([ADR 0010](adr/0010-incremental-release-cuts-and-international-expansion.md)):

| Milestone | Scope | Key Decisions |
| --- | --- | --- |
| **`v0.1.0`** | Engineering quality pipeline, pure domain core (`Money`, `Market`, `CanonicalUrl`, `ProductKey`, `Niche`, `SellerReliability`, `NetMargin` radar, self-referral guard), core ports, `entry_points` discovery, and zero-credential offline demo | [ADR 0001](adr/0001-public-private-boundary-and-entry-points.md) – [ADR 0013](adr/0013-dataclass-core-and-pydantic-at-the-edges.md) |
| **`v0.2.0`** | SQLite price history with numbered `PRAGMA user_version` migrations, continuous `Discovered Product` tracking, historical anomaly detection, and legitimate Egress HTTP Gateway (`aiohttp` + `protego`) | [ADR 0014](adr/0014-sqlite-migrations-with-user-version.md), [ADR 0015](adr/0015-aiohttp-and-protego-for-the-egress-gateway.md) |
| **`v0.3.0`** | Official retail/affiliate APIs, EAN/GTIN identity, optional local embeddings, supervised ML (`scikit-learn` + `skops`), provider-agnostic async LLM enrichment with pure-Python model router/cache/budget guard, read-only MCP assistant (`stdio`), OpenTelemetry `TelemetryPort`, gated `Affiliator`, and three-level agentic purchasing starting with AliExpress Dropshipping API | [ADR 0016](adr/0016-local-embeddings-as-optional-extra-chosen-by-benchmark.md) – [ADR 0023](adr/0023-opentelemetry-telemetry-port-with-langfuse-and-phoenix-exporters.md) |
| **`v0.4.0`** | International expansion (`PT`, `EU`, `US`), non-Telegram publishers starting with Discord webhooks (gated evolution to Discord bot and X API v2), and multi-handle `(Market, Niche)` routing | [ADR 0010](adr/0010-incremental-release-cuts-and-international-expansion.md), [ADR 0024](adr/0024-discord-webhooks-first-with-future-bot-and-x-cost-gate.md) |

## Engineering Quality Pipeline

Every milestone builds on deterministic automated quality controls:

- **Packaging & tooling:** Python 3.11+, `hatchling`, and `uv` ([ADR 0011](adr/0011-packaging-hatchling-and-uv.md)).
- **Linting, tests & coverage:** `Ruff` (lint + format), `pytest`, `Hypothesis` property tests, `coverage.py` XML reports, and SonarQube Cloud quality gate scoped to `src/uirasu`.
- **Resilience & security:** `pip-audit`, Dependabot, `mutmut` mutation testing (>=70% domain / >=50% non-domain), and hand-crafted sabotage tests on critical financial and compliance invariants.
- **Documentation & delivery metrics:** Strict MkDocs Material site (`mkdocs build --strict`) and monthly GitHub DORA metrics ([ADR 0012](adr/0012-monthly-dora-metrics-from-github.md)).
