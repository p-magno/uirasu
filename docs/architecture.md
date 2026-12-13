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

Uirasu is structured into five incremental milestones ([ADR 0010](adr/0010-incremental-release-cuts-and-international-expansion.md), [ADR 0042](adr/0042-distribution-in-brazil-becomes-v0-4.md)):

| Milestone | Scope | Status |
| --- | --- | --- |
| **`v0.1.0`** | Engineering quality pipeline, pure domain core (`Money`, `Market`, `CanonicalUrl`, `ProductKey`, `Niche`, `SellerReliability`, `NetMargin` radar, self-referral guard), core ports, `entry_points` discovery, and zero-credential offline demo | Released as `v0.1.0` |
| **`v0.2.0`** | SQLite price history with numbered `PRAGMA user_version` migrations, continuous `Discovered Product` tracking, historical anomaly detection, and legitimate Egress HTTP Gateway (`aiohttp` + `protego`) | Core done (in `v0.1.0`); embeddings and gateway docs pending |
| **`v0.3.0`** | Official retail/affiliate APIs, EAN/GTIN identity, optional local embeddings, supervised ML, async LLM enrichment with model router/cache/budget guard, read-only MCP assistant, OpenTelemetry `TelemetryPort`, and gated `Affiliator` | In progress (EAN/GTIN identity done) |
| **`v0.4.0`** | Distribution in Brazil: more affiliate programs, Telegram sources with provenance, Perks, Storefront and Tracked Links, per-channel commission, private dashboard, Offer Score, Offer Cards, Buffer | Specified & planned |
| **`v0.5.0`** | International expansion (`PT`, `EU`, `US`), non-Telegram publishers starting with Discord webhooks, and multi-handle `(Market, Niche)` routing | In progress (RSS/Atom feed Source done) |

## Engineering Quality Pipeline

Every milestone builds on deterministic automated quality controls:

- **Packaging & tooling:** Python 3.11+, `hatchling`, and `uv` ([ADR 0011](adr/0011-packaging-hatchling-and-uv.md)).
- **Linting, tests & coverage:** `Ruff` (lint + format), `pytest`, `Hypothesis` property tests, `coverage.py` XML reports, and SonarQube Cloud quality gate scoped to `src/uirasu`.
- **Resilience & security:** `pip-audit`, Dependabot, `mutmut` mutation testing (>=70% domain / >=50% non-domain), and hand-crafted sabotage tests on critical financial and compliance invariants.
- **Documentation & delivery metrics:** Strict MkDocs Material site (`mkdocs build --strict`) and monthly GitHub DORA metrics, published on the [DORA Metrics](metrics/dora.md) page ([ADR 0012](adr/0012-monthly-dora-metrics-from-github.md)).
