# Architecture Decision Records

Every architectural decision in **Uirasu** — library choices, domain boundaries, data formats, compliance invariants, storage strategies, and AI/ML integrations — is evaluated with viable alternatives, decided by the repository owner, and recorded here in English ([ADR 0009](0009-english-ubiquitous-language-and-uirasu-brand.md)).

## Core Domain & Boundaries (`0001–0010`)

| ADR | Decision | Date | Status |
| --- | --- | --- | --- |
| [0001](0001-public-private-boundary-and-entry-points.md) | Public-Private Repository Boundary, Entry Points, and Local Agent Rules | 2026-12-09 | Accepted |
| [0002](0002-all-rights-reserved-source-available-license.md) | All Rights Reserved (Source-Available) Public Repository | 2026-12-09 | Accepted |
| [0003](0003-permitted-sources-and-legitimate-egress-gateway.md) | Permitted Sources Only and Legitimate Egress HTTP Gateway | 2026-12-09 | Accepted |
| [0004](0004-resale-before-affiliates-and-hybrid-radar.md) | Resale Radar Before Affiliates and Hybrid Opportunity Detection | 2026-12-09 | Accepted |
| [0005](0005-promotion-vs-price-bug-and-seller-reliability.md) | Promotion vs. Possible Price Bug Classification and Seller Reliability | 2026-12-09 | Accepted |
| [0006](0006-canonical-url-and-affiliator-self-referral-guard.md) | Two-Stage Link Processing: Canonical URL and Self-Referral Compliance Guard | 2026-12-09 | Accepted |
| [0007](0007-cascading-product-key-and-ean-evolution.md) | Cascading Product Key Identity and Planned EAN/GTIN Evolution | 2026-12-09 | Accepted |
| [0008](0008-niches-two-phase-publication-and-ai-training-track.md) | Configurable Niches, Two-Phase Publication, and AI/ML Training Track | 2026-12-09 | Accepted |
| [0009](0009-english-ubiquitous-language-and-uirasu-brand.md) | English Ubiquitous Language and the Uirasu Brand Identity | 2026-12-09 | Accepted |
| [0010](0010-incremental-release-cuts-and-international-expansion.md) | Incremental Release Roadmap (v0.1 to v0.4) and International Expansion | 2026-12-09 | Accepted |

## Toolchain, Storage, AI/ML, Purchasing & Distribution (`0011–0024`)

| ADR | Decision | Date | Status |
| --- | --- | --- | --- |
| [0011](0011-packaging-hatchling-and-uv.md) | Packaging with Hatchling and Dependency Management with uv | 2026-12-09 | Accepted |
| [0012](0012-monthly-dora-metrics-from-github.md) | Monthly DORA Metrics Computed from GitHub by an Owned Script | 2026-12-09 | Accepted |
| [0013](0013-dataclass-core-and-pydantic-at-the-edges.md) | Standard-Library Dataclasses in the Core, Pydantic Only at the Edges | 2026-12-09 | Accepted |
| [0014](0014-sqlite-migrations-with-user-version.md) | SQLite Migrations with Numbered SQL Files and `PRAGMA user_version` | 2026-12-09 | Accepted |
| [0015](0015-aiohttp-and-protego-for-the-egress-gateway.md) | `aiohttp` and `protego` for the Egress HTTP Gateway | 2026-12-09 | Accepted |
| [0016](0016-local-embeddings-as-optional-extra-chosen-by-benchmark.md) | Local Embeddings as an Optional Extra, Stored in SQLite, Model Chosen by Benchmark | 2026-12-10 | Accepted |
| [0017](0017-agentic-purchasing-in-three-levels-through-official-channels.md) | Agentic Purchasing: One Tap First, Autonomy in Three Levels Only Through Official Channels | 2026-12-10 | Accepted |
| [0018](0018-aliexpress-dropshipping-api-as-first-purchasing-channel.md) | AliExpress Dropshipping API as the First Official Purchasing Channel | 2026-12-10 | Accepted |
| [0019](0019-scikit-learn-and-skops-for-supervised-ml.md) | `scikit-learn` and `skops` Serialization as an Optional Extra for Supervised ML | 2026-12-10 | Accepted |
| [0020](0020-provider-agnostic-async-enricher-via-egress-gateway.md) | Provider-Agnostic `AsyncEnricher` and OpenAI-Compatible HTTP Client over the Egress Gateway | 2026-12-10 | Accepted |
| [0021](0021-pure-python-model-router-cache-and-budget-guard.md) | Pure-Python `ModelRouter`, SQLite/In-Memory Cache, and `BudgetGuard` Behind a Port | 2026-12-10 | Accepted |
| [0022](0022-official-mcp-sdk-over-stdio-for-read-only-assistant.md) | Official Python `mcp` SDK over `stdio` for the Read-Only Deal Assistant | 2026-12-10 | Accepted |
| [0023](0023-opentelemetry-telemetry-port-with-langfuse-and-phoenix-exporters.md) | `TelemetryPort` over OpenTelemetry Python SDK with Optional Langfuse and Arize Phoenix Exporters | 2026-12-10 | Accepted |
| [0024](0024-discord-webhooks-first-with-future-bot-and-x-cost-gate.md) | Discord Webhooks First over the Egress HTTP Gateway, with Gated Evolution to Discord Bot and X API v2 | 2026-12-10 | Accepted |
